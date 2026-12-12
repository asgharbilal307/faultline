"""Dataset loading for the FaultLine reference workload: UCI Bike Sharing (hourly).

The model predicts `cnt` (riders in an hour) from calendar and weather features.
Labels arrive after the hour ends, which makes this dataset a natural fit for
delayed-label monitoring.
"""

from __future__ import annotations

import io
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

UCI_URL = "https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip"

FEATURES: list[str] = [
    "season",
    "yr",
    "mnth",
    "hr",
    "holiday",
    "weekday",
    "workingday",
    "weathersit",
    "temp",
    "atemp",
    "hum",
    "windspeed",
]
TARGET = "cnt"
TIMESTAMP = "ts"


@dataclass(frozen=True)
class Splits:
    """Time-ordered splits. `live` is replayed as production traffic later."""

    train: pd.DataFrame
    valid: pd.DataFrame
    live: pd.DataFrame


def download_hourly_csv(dest_dir: Path, url: str = UCI_URL, timeout: float = 60.0) -> Path:
    """Download the UCI zip and extract `hour.csv` into dest_dir. Returns the csv path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = dest_dir / "hour.csv"
    if out.exists():
        return out
    with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 (fixed https URL)
        payload = resp.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        out.write_bytes(zf.read("hour.csv"))
    return out


def load_hourly(path: Path) -> pd.DataFrame:
    """Load UCI `hour.csv`, add a timestamp column, and sort by time."""
    df = pd.read_csv(path)
    missing = set(FEATURES + [TARGET, "dteday"]) - set(df.columns)
    if missing:
        raise ValueError(f"{path} is missing columns: {sorted(missing)}")
    df[TIMESTAMP] = pd.to_datetime(df["dteday"]) + pd.to_timedelta(df["hr"], unit="h")
    df = df.sort_values(TIMESTAMP).reset_index(drop=True)
    return df[[TIMESTAMP, *FEATURES, TARGET]]


def make_synthetic(n_hours: int = 2000, seed: int = 0) -> pd.DataFrame:
    """Synthetic data with the same schema, for tests and CI (no network needed)."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2011-01-01", periods=n_hours, freq="h")
    hr = ts.hour.to_numpy()
    mnth = ts.month.to_numpy()
    weekday = ts.day_of_week.to_numpy()  # Monday=0; UCI uses Sunday=0, fine for synthetic data
    workingday = (weekday < 5).astype(int)
    temp = np.clip(
        0.5 + 0.3 * np.sin((mnth - 4) / 12 * 2 * np.pi) + rng.normal(0, 0.05, n_hours), 0, 1
    )
    hum = np.clip(rng.normal(0.6, 0.15, n_hours), 0, 1)
    windspeed = np.clip(rng.gamma(2.0, 0.1, n_hours), 0, 1)
    weathersit = rng.choice([1, 2, 3, 4], size=n_hours, p=[0.65, 0.26, 0.085, 0.005])
    rush = np.exp(-((hr - 8) ** 2) / 4) + np.exp(-((hr - 17.5) ** 2) / 5)
    base = 20 + 250 * rush * (0.5 + workingday) + 150 * temp - 40 * (weathersit - 1)
    cnt = np.clip(rng.poisson(np.clip(base, 1, None)), 0, None)
    df = pd.DataFrame(
        {
            TIMESTAMP: ts,
            "season": (mnth % 12) // 3 + 1,
            "yr": (ts.year - 2011).to_numpy(),
            "mnth": mnth,
            "hr": hr,
            "holiday": 0,
            "weekday": weekday,
            "workingday": workingday,
            "weathersit": weathersit,
            "temp": temp,
            "atemp": np.clip(temp + rng.normal(0, 0.02, n_hours), 0, 1),
            "hum": hum,
            "windspeed": windspeed,
            TARGET: cnt,
        }
    )
    return df


def time_split(df: pd.DataFrame, train_frac: float = 0.6, valid_frac: float = 0.1) -> Splits:
    """Split by time, never shuffled, so validation and live data are strictly later."""
    if not 0 < train_frac < 1 or not 0 < valid_frac < 1 or train_frac + valid_frac >= 1:
        raise ValueError("need 0 < train_frac, valid_frac and train_frac + valid_frac < 1")
    df = df.sort_values(TIMESTAMP).reset_index(drop=True)
    n = len(df)
    i_train = int(n * train_frac)
    i_valid = int(n * (train_frac + valid_frac))
    return Splits(
        train=df.iloc[:i_train].reset_index(drop=True),
        valid=df.iloc[i_train:i_valid].reset_index(drop=True),
        live=df.iloc[i_valid:].reset_index(drop=True),
    )
