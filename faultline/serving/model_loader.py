"""Load a model from the MLflow registry or a local joblib file."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import joblib
import numpy as np
import pandas as pd


class Predictor(Protocol):
    def predict(self, X: pd.DataFrame) -> np.ndarray: ...


@dataclass
class LoadedModel:
    predictor: Predictor
    uri: str
    version: str


_REGISTRY_URI = re.compile(r"^models:/(?P<name>[^/@]+)(?:/(?P<version>\d+)|@(?P<alias>[\w-]+))$")


def version_from_uri(uri: str) -> str:
    """`models:/bike-demand/3` -> "3", `models:/bike-demand@champion` -> "champion",
    anything else -> the file name without extension."""
    m = _REGISTRY_URI.match(uri)
    if m:
        return m.group("version") or m.group("alias")
    return Path(uri).stem or "unknown"


def load_model(uri: str, tracking_uri: str | None = None) -> LoadedModel:
    if uri.startswith(("models:/", "runs:/")):
        import mlflow
        import mlflow.sklearn

        if tracking_uri:
            mlflow.set_tracking_uri(tracking_uri)
        predictor = mlflow.sklearn.load_model(uri)
    else:
        path = Path(uri)
        if not path.is_file():
            raise FileNotFoundError(f"model file not found: {path}")
        predictor = joblib.load(path)
    return LoadedModel(predictor=predictor, uri=uri, version=version_from_uri(uri))
