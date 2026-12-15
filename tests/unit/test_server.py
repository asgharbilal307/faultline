import numpy as np
import pytest
from fastapi.testclient import TestClient

from faultline import data
from faultline.serving.app import create_app
from faultline.serving.model_loader import LoadedModel, version_from_uri
from faultline.train import TrainParams, train

ROW = {
    "season": 3,
    "yr": 1,
    "mnth": 7,
    "hr": 8,
    "holiday": 0,
    "weekday": 2,
    "workingday": 1,
    "weathersit": 1,
    "temp": 0.7,
    "atemp": 0.65,
    "hum": 0.5,
    "windspeed": 0.2,
}


@pytest.fixture(scope="module")
def pipeline():
    splits = data.time_split(data.make_synthetic(800))
    return train(splits, TrainParams(max_iter=30)).pipeline


def client_with(predictor, version="7"):
    def loader(uri, tracking_uri):
        return LoadedModel(predictor=predictor, uri=uri, version=version)

    return TestClient(create_app(model_uri="models:/bike-demand/7", loader=loader))


def test_predict_returns_one_value_per_row(pipeline):
    with client_with(pipeline) as c:
        r = c.post("/predict", json={"instances": [ROW, {**ROW, "hr": 3}]})
    assert r.status_code == 200
    body = r.json()
    assert body["model_version"] == "7"
    assert len(body["predictions"]) == 2
    assert all(p >= 0 for p in body["predictions"])


def test_ready_and_live(pipeline):
    with client_with(pipeline) as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").json() == {"status": "ready", "model_version": "7"}


@pytest.mark.parametrize(
    "bad",
    [
        {**ROW, "hr": 25},
        {**ROW, "temp": 1.5},
        {k: v for k, v in ROW.items() if k != "hum"},
        {**ROW, "extra": 1},
    ],
)
def test_invalid_rows_are_rejected_and_counted(pipeline, bad):
    with client_with(pipeline, version="inv") as c:
        r = c.post("/predict", json={"instances": [bad]})
        assert r.status_code == 422
        text = c.get("/metrics").text
    assert 'faultline_requests_total{model_version="inv",status="invalid"}' in text


def test_negative_predictions_are_clipped():
    class Negative:
        def predict(self, X):
            return np.full(len(X), -5.0)

    with client_with(Negative()) as c:
        assert c.post("/predict", json={"instances": [ROW]}).json()["predictions"] == [0.0]


def test_metrics_endpoint_answers_without_redirect(pipeline):
    with client_with(pipeline, version="m1") as c:
        c.post("/predict", json={"instances": [ROW]})
        r = c.get("/metrics", follow_redirects=False)
    assert r.status_code == 200
    assert 'faultline_requests_total{model_version="m1",status="ok"}' in r.text
    assert (
        'faultline_model_info{model_uri="models:/bike-demand/7",model_version="m1"} 1.0' in r.text
    )


def test_failed_load_leaves_pod_unready():
    def broken(uri, tracking_uri):
        raise RuntimeError("registry unreachable")

    with TestClient(create_app(model_uri="models:/bike-demand/1", loader=broken)) as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").status_code == 503
        assert c.post("/predict", json={"instances": [ROW]}).status_code == 503
        assert "faultline_model_load_failures_total" in c.get("/metrics").text


def test_model_errors_return_500():
    class Exploding:
        def predict(self, X):
            raise ValueError("boom")

    with client_with(Exploding(), version="err") as c:
        assert c.post("/predict", json={"instances": [ROW]}).status_code == 500
        assert 'status="error"' in c.get("/metrics").text


def test_feedback_records_error_by_reported_version(pipeline):
    items = [
        {"model_version": "fb1", "prediction": 100.0, "label": 80.0},
        {"model_version": "fb1", "prediction": 10.0, "label": 40.0},
    ]
    with client_with(pipeline) as c:
        assert c.post("/feedback", json={"items": items}).status_code == 204
        text = c.get("/metrics").text
    assert 'faultline_label_abs_error_count{model_version="fb1"} 2.0' in text
    assert 'faultline_label_abs_error_sum{model_version="fb1"} 50.0' in text


@pytest.mark.parametrize(
    "item",
    [
        {"model_version": "x", "prediction": -1.0, "label": 1.0},
        {"model_version": "", "prediction": 1.0, "label": 1.0},
        {"model_version": "x", "prediction": 1.0},
    ],
)
def test_bad_feedback_is_rejected(pipeline, item):
    with client_with(pipeline) as c:
        assert c.post("/feedback", json={"items": [item]}).status_code == 422


@pytest.mark.parametrize(
    "uri,expected",
    [
        ("models:/bike-demand/3", "3"),
        ("models:/bike-demand@champion", "champion"),
        ("artifacts/model.joblib", "model"),
    ],
)
def test_version_from_uri(uri, expected):
    assert version_from_uri(uri) == expected
