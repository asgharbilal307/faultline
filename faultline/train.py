"""Train the reference model and optionally register it in MLflow."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline

from faultline.data import FEATURES, TARGET, Splits

REGISTERED_MODEL_NAME = "bike-demand"

# MLflow stores sklearn models with skops (not pickle). skops refuses types it cannot
# verify; this one comes from our own training code, so we trust it explicitly.
SKOPS_TRUSTED_TYPES = ["sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor"]


@dataclass
class TrainParams:
    max_iter: int = 300
    learning_rate: float = 0.08
    max_leaf_nodes: int = 31
    seed: int = 42

    def as_dict(self) -> dict[str, float | int]:
        return {
            "max_iter": self.max_iter,
            "learning_rate": self.learning_rate,
            "max_leaf_nodes": self.max_leaf_nodes,
            "seed": self.seed,
        }


@dataclass
class TrainResult:
    pipeline: Pipeline
    metrics: dict[str, float]
    params: dict[str, float | int] = field(default_factory=dict)


def build_pipeline(params: TrainParams) -> Pipeline:
    model = HistGradientBoostingRegressor(
        max_iter=params.max_iter,
        learning_rate=params.learning_rate,
        max_leaf_nodes=params.max_leaf_nodes,
        random_state=params.seed,
    )
    return Pipeline([("model", model)])


def train(
    splits: Splits, params: TrainParams | None = None, shuffle_labels: bool = False
) -> TrainResult:
    """Fit and evaluate. shuffle_labels=True prepares fault #1 (bad-model): the labels are
    permuted, so the model learns nothing real, but it still loads and serves normally.
    Validation always uses the true labels."""
    params = params or TrainParams()
    pipe = build_pipeline(params)
    y_train = splits.train[TARGET].to_numpy()
    if shuffle_labels:
        y_train = np.random.default_rng(params.seed).permutation(y_train)
    pipe.fit(splits.train[FEATURES], y_train)

    y_valid = splits.valid[TARGET].to_numpy()
    pred = np.clip(pipe.predict(splits.valid[FEATURES]), 0, None)
    baseline = np.full_like(y_valid, splits.train[TARGET].mean(), dtype=float)
    metrics = {
        "valid_mae": float(mean_absolute_error(y_valid, pred)),
        "valid_rmse": float(np.sqrt(mean_squared_error(y_valid, pred))),
        "baseline_mae": float(mean_absolute_error(y_valid, baseline)),
        "n_train": float(len(splits.train)),
        "n_valid": float(len(splits.valid)),
    }
    run_params = {**params.as_dict(), "shuffle_labels": shuffle_labels}
    return TrainResult(pipeline=pipe, metrics=metrics, params=run_params)


def save_local(result: TrainResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(result.pipeline, path)
    return path


def log_and_register(
    result: TrainResult,
    splits: Splits,
    tracking_uri: str,
    experiment: str = "faultline",
    model_name: str = REGISTERED_MODEL_NAME,
    tags: dict[str, str] | None = None,
) -> str:
    """Log params, metrics and the model to MLflow and register a new version.

    Returns the registered model version as a string.
    """
    import mlflow
    import mlflow.sklearn
    from mlflow.models import infer_signature

    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)
    example = splits.valid[FEATURES].head(5)
    signature = infer_signature(example, result.pipeline.predict(example))
    run_tags = {"git_sha": os.environ.get("GIT_SHA", "unknown"), **(tags or {})}

    with mlflow.start_run(tags=run_tags):
        mlflow.log_params(result.params)
        mlflow.log_metrics(result.metrics)
        info = mlflow.sklearn.log_model(
            result.pipeline,
            name="model",
            signature=signature,
            input_example=example,
            registered_model_name=model_name,
            serialization_format="skops",
            skops_trusted_types=SKOPS_TRUSTED_TYPES,
        )
    version = getattr(info, "registered_model_version", None)
    if version is None:  # older MLflow clients do not return it; look it up
        client = mlflow.MlflowClient()
        versions = client.search_model_versions(f"name='{model_name}'")
        version = max(int(v.version) for v in versions)
    # Mark fault versions on the version itself, so the registry UI shows them as bad.
    fault = run_tags.get("faultline_fault")
    if fault:
        client = mlflow.MlflowClient()
        client.set_model_version_tag(model_name, str(version), "faultline_fault", fault)
        client.update_model_version(
            model_name, str(version), description=f"FaultLine fault: {fault}. Do not promote."
        )
    return str(version)
