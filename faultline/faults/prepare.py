"""Preparation steps for registry faults, run before `faultline inject`."""

from __future__ import annotations

import tempfile
from pathlib import Path

from faultline.faults.registry import MODEL_NAME


def truncate_largest_file(model_dir: Path, keep_fraction: float = 0.5) -> Path:
    """Cut the largest file in model_dir (the serialized model) to keep_fraction of its size."""
    if not 0 <= keep_fraction < 1:
        raise ValueError("keep_fraction must be in [0, 1)")
    files = [p for p in Path(model_dir).rglob("*") if p.is_file()]
    if not files:
        raise ValueError(f"no files in {model_dir}")
    target = max(files, key=lambda p: p.stat().st_size)
    data = target.read_bytes()
    target.write_bytes(data[: int(len(data) * keep_fraction)])
    return target


def make_corrupt_version(
    tracking_uri: str,
    from_version: int,
    model_name: str = MODEL_NAME,
    keep_fraction: float = 0.5,
) -> str:
    """Copy a registered version, truncate its model file, register the copy.

    Returns the new version number. The MLmodel metadata stays intact, so MLflow accepts
    the version; only loading the model fails.
    """
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient()
    with tempfile.TemporaryDirectory() as tmp:
        src = mlflow.artifacts.download_artifacts(
            artifact_uri=f"models:/{model_name}/{from_version}", dst_path=tmp
        )
        broken = truncate_largest_file(Path(src), keep_fraction)
        tags = {"faultline_fault": "corrupt-model", "corrupted_from_version": str(from_version)}
        mlflow.set_experiment("faultline-faults")
        with mlflow.start_run(tags=tags) as run:
            mlflow.log_artifacts(src, artifact_path="model")
            source = f"{run.info.artifact_uri}/model"
        version = client.create_model_version(
            model_name,
            source=source,
            run_id=run.info.run_id,
            tags=tags,
            description=(
                f"FaultLine fault #7: copy of version {from_version} with {broken.name} "
                f"truncated to {keep_fraction:.0%}. Do not promote."
            ),
        )
    return str(version.version)
