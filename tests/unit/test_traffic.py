"""The traffic generator against the real FastAPI app, in-process (no network, no cluster)."""

import asyncio
import json

import httpx
import numpy as np
import pytest

from faultline import data, faults
from faultline.faults.state import FaultStore
from faultline.serving import metrics
from faultline.serving.app import create_app
from faultline.serving.model_loader import LoadedModel
from faultline.traffic.generator import TrafficConfig, TrafficGenerator, rows_from_frame

ROWS = rows_from_frame(data.time_split(data.make_synthetic(400)).live)


class TempTimes100:
    """Predicts temp * 100, so the effect of input drift is easy to see."""

    def predict(self, X):
        return np.asarray(X["temp"], dtype=float) * 100


def app_with(version: str):
    app = create_app(model_uri="unused", loader=lambda *_: None)
    app.state.model = LoadedModel(predictor=TempTimes100(), uri="test", version=version)
    return app


def run(version, store=None, **cfg):
    async def main():
        transport = httpx.ASGITransport(app=app_with(version))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            config = TrafficConfig(rate=1000, label_delay=0, report_every=60, **cfg)
            gen = TrafficGenerator(ROWS, client, config, store, log=lambda _: None)
            return await gen.run()

    return asyncio.run(main())


def label_count(version: str) -> float:
    for family in metrics.LABEL_ABS_ERROR.collect():
        for s in family.samples:
            if s.name.endswith("_count") and s.labels["model_version"] == version:
                return s.value
    return 0.0


def test_rows_are_json_safe_and_keep_labels():
    row, label = ROWS[0]
    json.dumps(row)
    assert set(row) == set(data.FEATURES)
    assert label >= 0


def test_clean_traffic_gets_answers_and_sends_every_label():
    stats = run("t-clean", max_requests=40)
    assert stats.sent == 40
    assert stats.by_status == {200: 40}
    assert stats.labels_sent == 40
    assert label_count("t-clean") == 40  # the server recorded every label


def test_schema_rename_is_rejected_and_sends_no_labels(tmp_path):
    store = FaultStore(tmp_path)
    faults.inject(store, "schema-change", {})
    stats = run("t-rename", store, max_requests=20)
    assert stats.by_status == {422: 20}
    assert stats.labels_sent == 0


def test_schema_retype_is_accepted_silently(tmp_path):
    store = FaultStore(tmp_path)
    faults.inject(store, "schema-change", {"mode": "retype", "column": "hr"})
    stats = run("t-retype", store, max_requests=20)
    assert stats.by_status == {200: 20}


def test_input_drift_changes_predictions_but_not_status(tmp_path):
    clean = run("t-drift-base", max_requests=30)
    store = FaultStore(tmp_path)
    faults.inject(store, "input-drift", {"feature": "temp", "factor": "0"})
    drifted = run("t-drift", store, max_requests=30)
    assert drifted.by_status == {200: 30}  # every request still "succeeds"
    # With temp forced to 0 the model predicts 0, so the error equals the true count.
    assert drifted.mae("t-drift") > clean.mae("t-drift-base")


def test_duration_limit_stops_the_run():
    stats = run("t-duration", duration=0.3)
    assert 0 < stats.sent <= 1000 * 0.3 + 5


def test_labels_wait_for_their_delay():
    async def main():
        transport = httpx.ASGITransport(app=app_with("t-delay"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            config = TrafficConfig(
                rate=1000, label_delay=60, max_requests=10, flush_labels_on_exit=False
            )
            gen = TrafficGenerator(ROWS, client, config, log=lambda _: None)
            return await gen.run(), len(gen._labels)

    stats, still_waiting = asyncio.run(main())
    assert stats.labels_sent == 0 and still_waiting == 10


def test_shutdown_waits_for_delayed_labels():
    async def main():
        transport = httpx.ASGITransport(app=app_with("t-shutdown"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            config = TrafficConfig(
                rate=1000,
                label_delay=0.1,
                max_requests=1,
                report_every=60,
            )
            gen = TrafficGenerator(ROWS, client, config, log=lambda _: None)

            start = asyncio.get_running_loop().time()
            stats = await gen.run()
            elapsed = asyncio.get_running_loop().time() - start

            return stats, elapsed

    stats, elapsed = asyncio.run(main())

    assert stats.sent == 1
    assert stats.labels_sent == 1
    assert elapsed >= 0.09


def test_server_down_counts_transport_errors():
    def refuse(request):
        raise httpx.ConnectError("refused")

    async def main():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(refuse), base_url="http://test"
        ) as client:
            gen = TrafficGenerator(
                ROWS, client, TrafficConfig(rate=1000, max_requests=5), log=lambda _: None
            )
            return await gen.run()

    stats = asyncio.run(main())
    assert stats.transport_errors == 5 and stats.labels_sent == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"rate": 0},
        {"rate": float("nan")},
        {"rate": float("inf")},
        {"label_delay": -1},
        {"label_delay": float("nan")},
        {"duration": -1},
        {"duration": float("inf")},
        {"max_requests": -1},
        {"report_every": 0},
        {"concurrency": 0},
        {"poll_faults_every": 0},
        {"feedback_retry_delay": 0},
        {"feedback_retry_delay": float("nan")},
        {"feedback_max_retries": -1},
    ],
)
def test_config_validation(bad):
    with pytest.raises(ValueError):
        TrafficConfig(**bad)


def test_feedback_failure_retries_then_drops_labels():
    async def main():
        transport = httpx.ASGITransport(app=app_with("t-feedback"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            gen = TrafficGenerator(
                ROWS,
                client,
                TrafficConfig(
                    rate=1000,
                    label_delay=0,
                    max_requests=5,
                    feedback_retry_delay=0.01,
                    feedback_max_retries=3,
                ),
                log=lambda _: None,
            )

            original_post = client.post

            async def failing_feedback(url, **kwargs):
                if url == "/feedback":
                    raise httpx.ConnectError("feedback unavailable")
                return await original_post(url, **kwargs)

            client.post = failing_feedback
            return await gen.run()

    stats = asyncio.run(main())

    assert stats.sent == 5
    assert stats.feedback_errors == 20
    assert stats.feedback_retries == 15
    assert stats.feedback_dropped == 5
    assert stats.labels_sent == 0


def test_feedback_recovers_after_temporary_failure():
    async def main():
        transport = httpx.ASGITransport(app=app_with("t-recovery"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            gen = TrafficGenerator(
                ROWS,
                client,
                TrafficConfig(
                    rate=1000,
                    label_delay=0,
                    max_requests=5,
                    feedback_retry_delay=0.01,
                    feedback_max_retries=3,
                ),
                log=lambda _: None,
            )

            original_post = client.post
            attempts = 0

            async def temporary_failure(url, **kwargs):
                nonlocal attempts

                if url == "/feedback":
                    attempts += 1
                    if attempts <= 2:
                        raise httpx.ConnectError("temporarily unavailable")

                return await original_post(url, **kwargs)

            client.post = temporary_failure
            return await gen.run()

    stats = asyncio.run(main())

    assert stats.sent == 5
    assert stats.labels_sent == 5
    assert stats.feedback_errors == 10
    assert stats.feedback_retries == 10
    assert stats.feedback_dropped == 0
    assert stats.mae("t-recovery") is not None
