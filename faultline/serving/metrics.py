"""Prometheus metrics exported by the model server.

Phase 1 exports the standard service metrics plus the raw prediction distribution.
The ML health signals (drift, schema violations, freshness) arrive in Phase 3.
All metrics carry `model_version` so stable and canary pods can be compared.
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

REQUESTS = Counter(
    "faultline_requests_total",
    "Prediction requests by outcome",
    ["model_version", "status"],
)

LATENCY = Histogram(
    "faultline_request_latency_seconds",
    "Time to handle one /predict request",
    ["model_version"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)

PREDICTIONS = Histogram(
    "faultline_prediction_value",
    "Distribution of predicted rider counts",
    ["model_version"],
    buckets=(0, 10, 25, 50, 100, 200, 300, 400, 600, 800, 1000),
)

INSTANCES = Counter(
    "faultline_instances_total",
    "Rows scored (a request can carry several rows)",
    ["model_version"],
)

LABEL_ABS_ERROR = Histogram(
    "faultline_label_abs_error",
    "Absolute error |prediction - label|, recorded when the delayed label arrives",
    ["model_version"],
    buckets=(5, 10, 25, 50, 75, 100, 150, 200, 300, 500, 1000),
)

MODEL_INFO = Gauge(
    "faultline_model_info",
    "1 for the model currently loaded by this pod",
    ["model_version", "model_uri"],
)

MODEL_LOAD_FAILURES = Counter(
    "faultline_model_load_failures_total",
    "Failed attempts to load the model at startup",
)
