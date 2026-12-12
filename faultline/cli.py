"""FaultLine command line.

Phase 1 commands: download-data, train, serve.
Later phases add: inject, clear, bench, report.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import typer

from faultline import data as data_mod
from faultline.train import TrainParams, log_and_register, save_local, train

app = typer.Typer(help="FaultLine: ML fault injection and recovery benchmark", no_args_is_help=True)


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
) -> None:
    """Train the reference model, save it locally and optionally register it."""
    if synthetic:
        df = data_mod.make_synthetic()
    else:
        path = data_path or data_mod.download_hourly_csv(Path(os.environ.get("DATA_DIR", "data")))
        df = data_mod.load_hourly(path)
    splits = data_mod.time_split(df)
    params = TrainParams(
        max_iter=max_iter, learning_rate=learning_rate, max_leaf_nodes=max_leaf_nodes, seed=seed
    )
    result = train(splits, params)
    save_local(result, out)
    summary: dict[str, object] = {"metrics": result.metrics, "local_model": str(out)}
    if register:
        if not tracking_uri:
            raise typer.BadParameter("--register needs --tracking-uri or MLFLOW_TRACKING_URI")
        summary["registered_version"] = log_and_register(
            result, splits, tracking_uri, tags={"synthetic": str(synthetic).lower()}
        )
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


if __name__ == "__main__":
    app()
