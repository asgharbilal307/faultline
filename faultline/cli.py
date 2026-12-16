"""FaultLine command line.

Phase 1: download-data, train, serve.
Phase 2: traffic, faults, inject, clear, events.
Later: bench, report.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import typer

from faultline import data as data_mod
from faultline import faults as faults_mod
from faultline.faults.base import REQUIRED

app = typer.Typer(help="FaultLine: ML fault injection and recovery benchmark", no_args_is_help=True)

STATE_DIR = typer.Option(
    Path("runs"), envvar="FAULTLINE_STATE_DIR", help="Folder for active faults and the event log"
)


def _load_frame(data_path: Path | None, synthetic: bool):
    if synthetic:
        return data_mod.make_synthetic()
    path = data_path or data_mod.download_hourly_csv(Path(os.environ.get("DATA_DIR", "data")))
    return data_mod.load_hourly(path)


def _parse_params(pairs: list[str]) -> dict[str, str]:
    params = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise typer.BadParameter(f"expected key=value, got {pair!r}")
        params[key.strip()] = value.strip()
    return params


def _fail(exc: Exception) -> None:
    typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)


@app.command("download-data")
def download_data(dest: Path = typer.Option(Path("data"), help="Folder for hour.csv")) -> None:
    """Download the UCI Bike Sharing hourly dataset."""
    path = data_mod.download_hourly_csv(dest)
    df = data_mod.load_hourly(path)
    typer.echo(
        f"{path}: {len(df)} rows, {df[data_mod.TIMESTAMP].min()} to {df[data_mod.TIMESTAMP].max()}"
    )


@app.command("train")
def train_cmd(
    data_path: Path = typer.Option(None, help="hour.csv; downloaded to ./data if omitted"),
    synthetic: bool = typer.Option(False, help="Use synthetic data (tests, smoke runs)"),
    max_iter: int = typer.Option(300),
    learning_rate: float = typer.Option(0.08),
    max_leaf_nodes: int = typer.Option(31),
    seed: int = typer.Option(42),
    register: bool = typer.Option(False, help="Log and register in MLflow"),
    tracking_uri: str = typer.Option(
        None, envvar="MLFLOW_TRACKING_URI", help="MLflow server, required with --register"
    ),
    out: Path = typer.Option(Path("artifacts/model.joblib"), help="Local copy of the model"),
    shuffle_labels: bool = typer.Option(
        False, help="Prepare fault #1: train on shuffled labels (a deliberately bad model)"
    ),
) -> None:
    """Train the reference model, save it locally and optionally register it."""
    # Imported here so fault commands start fast (scikit-learn takes about a second to load).
    from faultline.train import TrainParams, log_and_register, save_local, train

    splits = data_mod.time_split(_load_frame(data_path, synthetic))
    params = TrainParams(
        max_iter=max_iter, learning_rate=learning_rate, max_leaf_nodes=max_leaf_nodes, seed=seed
    )
    result = train(splits, params, shuffle_labels=shuffle_labels)
    save_local(result, out)
    summary: dict[str, object] = {"metrics": result.metrics, "local_model": str(out)}
    tags = {"synthetic": str(synthetic).lower()}
    if shuffle_labels:
        tags["faultline_fault"] = "bad-model"
    if register:
        if not tracking_uri:
            raise typer.BadParameter("--register needs --tracking-uri or MLFLOW_TRACKING_URI")
        summary["registered_version"] = log_and_register(result, splits, tracking_uri, tags=tags)
    typer.echo(json.dumps(summary, indent=2))


@app.command("serve")
def serve(
    model_uri: str = typer.Option(..., envvar="MODEL_URI"),
    host: str = "0.0.0.0",
    port: int = 8080,
) -> None:
    """Run the model server locally (outside Kubernetes)."""
    import uvicorn

    from faultline.serving.app import create_app

    uvicorn.run(create_app(model_uri=model_uri), host=host, port=port)


@app.command("faults")
def list_faults(state_dir: Path = STATE_DIR) -> None:
    """List the fault catalog, which faults are built, and which are active."""
    active = faults_mod.FaultStore(state_dir).active()
    for name, fault in faults_mod.CATALOG.items():
        status = "ACTIVE" if name in active else ("ready" if fault.implemented else "planned")
        typer.echo(f"#{fault.number} {name:<17} {fault.target:<8} {status:<7} {fault.summary}")
        if fault.implemented:
            for pname, p in fault.params.items():
                choices = f" one of {list(p.choices)}" if p.choices else ""
                default = "<required>" if p.default is REQUIRED else p.default
                setting = f"{pname}={default}"
                typer.echo(f"      {setting:<22} {p.help}{choices}")
            if fault.prepare_hint:
                typer.echo(f"      prepare first: {fault.prepare_hint}")


@app.command("inject")
def inject_cmd(
    name: str = typer.Argument(..., help="Fault name, see `faultline faults`"),
    param: list[str] = typer.Option([], "--param", "-p", help="key=value, repeatable"),
    state_dir: Path = STATE_DIR,
) -> None:
    """Start a fault and record the exact time in the event log."""
    try:
        event = faults_mod.inject(faults_mod.FaultStore(state_dir), name, _parse_params(param))
    except (ValueError, RuntimeError) as exc:
        _fail(exc)
    typer.echo(json.dumps(event))


@app.command("clear")
def clear_cmd(
    name: str = typer.Argument(None, help="Fault to clear; omit with --all"),
    all_: bool = typer.Option(False, "--all", help="Clear every active fault"),
    state_dir: Path = STATE_DIR,
) -> None:
    """Stop a fault (or all of them) and record the time."""
    store = faults_mod.FaultStore(state_dir)
    try:
        if all_:
            events = faults_mod.clear_all(store)
        elif name:
            events = [faults_mod.clear(store, name)]
        else:
            raise ValueError("give a fault name or --all")
    except (ValueError, RuntimeError) as exc:
        _fail(exc)
    for event in events:
        typer.echo(json.dumps(event))
    if not events:
        typer.echo("no active faults")


@app.command("prepare")
def prepare_cmd(
    name: str = typer.Argument(..., help="Fault to prepare: corrupt-model"),
    from_version: int = typer.Option(..., help="Registered version to copy and corrupt"),
    tracking_uri: str = typer.Option(
        "http://localhost:5000", envvar="MLFLOW_TRACKING_URI", help="MLflow (port-forward)"
    ),
) -> None:
    """Create what a registry fault needs before it can be injected."""
    if name != "corrupt-model":
        hint = faults_mod.get(name).prepare_hint if name in faults_mod.CATALOG else ""
        _fail(ValueError(f"nothing to prepare for '{name}' here{'; ' + hint if hint else ''}"))
    from faultline.faults.prepare import make_corrupt_version

    try:
        version = make_corrupt_version(tracking_uri, from_version)
    except Exception as exc:  # MLflow raises many types; show the message, not a traceback
        _fail(exc)
    typer.echo(f"registered corrupt version {version} (copy of {from_version})")
    typer.echo(f"inject with: faultline inject corrupt-model -p version={version}")


@app.command("events")
def events_cmd(
    last: int = typer.Option(20, help="Show the last N events"), state_dir: Path = STATE_DIR
) -> None:
    """Show the inject/clear log."""
    for e in faults_mod.FaultStore(state_dir).events()[-last:]:
        params = " ".join(f"{k}={v}" for k, v in sorted(e["params"].items()))
        typer.echo(f"{e['ts']}  {e['event']:<6} {e['fault']:<17} {params}")


@app.command("traffic")
def traffic_cmd(
    url: str = typer.Option("http://localhost:8080", envvar="FAULTLINE_URL"),
    rate: float = typer.Option(5.0, help="Requests per second"),
    label_delay: float = typer.Option(30.0, help="Seconds before each true label is sent"),
    duration: float = typer.Option(None, help="Stop after N seconds (default: run until Ctrl-C)"),
    max_requests: int = typer.Option(None, help="Stop after N requests"),
    report_every: float = typer.Option(10.0, help="Seconds between progress lines"),
    data_path: Path = typer.Option(None, help="hour.csv; downloaded to ./data if omitted"),
    synthetic: bool = typer.Option(False, help="Replay synthetic data instead"),
    state_dir: Path = STATE_DIR,
) -> None:
    """Replay the live split against the model server, with delayed labels."""
    import httpx

    from faultline.traffic.generator import TrafficConfig, TrafficGenerator, rows_from_frame

    rows = rows_from_frame(data_mod.time_split(_load_frame(data_path, synthetic)).live)
    config = TrafficConfig(
        rate=rate,
        label_delay=label_delay,
        duration=duration,
        max_requests=max_requests,
        report_every=report_every,
    )
    typer.echo(f"replaying {len(rows)} rows to {url} at {rate}/s, labels after {label_delay}s")

    async def main() -> None:
        async with httpx.AsyncClient(base_url=url, timeout=5.0) as client:
            gen = TrafficGenerator(rows, client, config, faults_mod.FaultStore(state_dir))
            await gen.run()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        typer.echo("stopped")


if __name__ == "__main__":
    app()
