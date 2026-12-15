"""FastAPI model server.

Endpoints
- POST /predict       score one or more rows
- POST /feedback      delayed true labels for earlier predictions
- GET  /health/live   process is up
- GET  /health/ready  model is loaded (used by the Kubernetes readiness probe)
- GET  /metrics       Prometheus metrics

Configuration (environment variables)
- MODEL_URI            models:/bike-demand/1, models:/bike-demand@champion, or a .joblib path
- MLFLOW_TRACKING_URI  e.g. http://mlflow.faultline.svc.cluster.local:5000
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from contextlib import asynccontextmanager

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from faultline.data import FEATURES
from faultline.schema import FeedbackRequest, PredictRequest, PredictResponse
from faultline.serving import metrics
from faultline.serving.model_loader import LoadedModel, load_model

log = logging.getLogger("faultline.server")

Loader = Callable[[str, str | None], LoadedModel]


def create_app(
    model_uri: str | None = None,
    tracking_uri: str | None = None,
    loader: Loader = load_model,
) -> FastAPI:
    model_uri = model_uri or os.environ.get("MODEL_URI")
    tracking_uri = tracking_uri or os.environ.get("MLFLOW_TRACKING_URI")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.model = None
        if not model_uri:
            log.error("MODEL_URI is not set; the pod will stay unready")
        else:
            try:
                loaded = loader(model_uri, tracking_uri)
                app.state.model = loaded
                metrics.MODEL_INFO.labels(loaded.version, loaded.uri).set(1)
                log.info("loaded model %s (version %s)", loaded.uri, loaded.version)
            except Exception:
                metrics.MODEL_LOAD_FAILURES.inc()
                log.exception("failed to load model from %s", model_uri)
        yield

    app = FastAPI(title="FaultLine model server", lifespan=lifespan)

    @app.get("/metrics", include_in_schema=False)
    def prometheus_metrics() -> Response:
        # A plain route (not a mounted sub-app) so /metrics answers without a redirect.
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    def current_version(request: Request) -> str:
        model: LoadedModel | None = getattr(request.app.state, "model", None)
        return model.version if model else "none"

    @app.exception_handler(RequestValidationError)
    async def on_invalid(request: Request, exc: RequestValidationError):
        metrics.REQUESTS.labels(current_version(request), "invalid").inc()
        return await request_validation_exception_handler(request, exc)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request) -> dict[str, str]:
        model: LoadedModel | None = request.app.state.model
        if model is None:
            raise HTTPException(status_code=503, detail="model not loaded")
        return {"status": "ready", "model_version": model.version}

    @app.post("/predict", response_model=PredictResponse)
    def predict(body: PredictRequest, request: Request) -> PredictResponse:
        model: LoadedModel | None = request.app.state.model
        if model is None:
            metrics.REQUESTS.labels("none", "unavailable").inc()
            raise HTTPException(status_code=503, detail="model not loaded")

        start = time.perf_counter()
        frame = pd.DataFrame([row.model_dump() for row in body.instances], columns=FEATURES)
        try:
            raw = model.predictor.predict(frame)
        except Exception as exc:
            metrics.REQUESTS.labels(model.version, "error").inc()
            log.exception("prediction failed")
            raise HTTPException(status_code=500, detail="prediction failed") from exc

        preds = np.clip(np.asarray(raw, dtype=float), 0, None)
        for value in preds:
            metrics.PREDICTIONS.labels(model.version).observe(value)
        metrics.INSTANCES.labels(model.version).inc(len(preds))
        metrics.REQUESTS.labels(model.version, "ok").inc()
        metrics.LATENCY.labels(model.version).observe(time.perf_counter() - start)
        return PredictResponse(predictions=preds.round(2).tolist(), model_version=model.version)

    @app.post("/feedback", status_code=204)
    def feedback(body: FeedbackRequest) -> Response:
        """Delayed labels. Any pod can record them: the error is labelled by the version
        that made the prediction, not by the pod that receives the label."""
        for item in body.items:
            error = abs(item.prediction - item.label)
            metrics.LABEL_ABS_ERROR.labels(item.model_version).observe(error)
        return Response(status_code=204)

    return app


# Entry point for `uvicorn faultline.serving.app:app`. Reads the environment at import;
# the model itself is loaded only when the server starts.
app = create_app()
