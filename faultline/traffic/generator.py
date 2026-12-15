"""Traffic generator: replays the `live` split as production requests.

For each row it
1. applies any active traffic faults (re-read from the fault store every second),
2. POSTs the row to /predict at a steady rate,
3. remembers the prediction and, `label_delay` seconds later, POSTs the true rider count
   to /feedback, the way real labels arrive after the hour is over.

Labels always come from the original row: a fault changes what the client sends, never
what really happened.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pandas as pd

from faultline.data import FEATURES, TARGET
from faultline.faults import FaultStateError, FaultStore, TrafficFault, active_traffic_faults

FLOAT_FEATURES = {"temp", "atemp", "hum", "windspeed"}


@dataclass
class TrafficConfig:
    rate: float = 5.0
    label_delay: float = 30.0
    duration: float | None = None
    max_requests: int | None = None
    report_every: float = 10.0
    concurrency: int = 16
    poll_faults_every: float = 1.0
    flush_labels_on_exit: bool = True
    feedback_retry_delay: float = 1.0
    feedback_max_retries: int = 3

    def __post_init__(self) -> None:
        if not math.isfinite(self.rate) or self.rate <= 0:
            raise ValueError("rate must be finite and > 0")

        if not math.isfinite(self.label_delay) or self.label_delay < 0:
            raise ValueError("label_delay must be finite and >= 0")

        if self.duration is not None:
            if not math.isfinite(self.duration) or self.duration < 0:
                raise ValueError("duration must be finite and >= 0")

        if self.max_requests is not None and self.max_requests < 0:
            raise ValueError("max_requests must be >= 0")

        if not math.isfinite(self.report_every) or self.report_every <= 0:
            raise ValueError("report_every must be finite and > 0")

        if self.concurrency <= 0:
            raise ValueError("concurrency must be > 0")

        if not math.isfinite(self.poll_faults_every) or self.poll_faults_every <= 0:
            raise ValueError("poll_faults_every must be finite and > 0")

        if not math.isfinite(self.feedback_retry_delay) or self.feedback_retry_delay <= 0:
            raise ValueError("feedback_retry_delay must be finite and > 0")

        if self.feedback_max_retries < 0:
            raise ValueError("feedback_max_retries must be >= 0")


@dataclass
class TrafficStats:
    sent: int = 0
    by_status: Counter = field(default_factory=Counter)
    ok_by_version: Counter = field(default_factory=Counter)
    transport_errors: int = 0
    fault_errors: int = 0
    labels_sent: int = 0
    feedback_errors: int = 0
    feedback_retries: int = 0
    feedback_dropped: int = 0
    abs_error_sum: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    abs_error_n: Counter = field(default_factory=Counter)

    def mae(self, version: str) -> float | None:
        n = self.abs_error_n[version]
        return self.abs_error_sum[version] / n if n else None

    def summary(self, elapsed: float, faults: list[str]) -> str:
        statuses = " ".join(f"{code}={n}" for code, n in sorted(self.by_status.items()))
        versions = []

        for version in sorted(self.ok_by_version):
            mae = self.mae(version)
            mae_txt = f"{mae:.1f}" if mae is not None else "-"
            versions.append(f"version {version}: n={self.ok_by_version[version]} mae={mae_txt}")

        return (
            f"t={elapsed:6.0f}s sent={self.sent} [{statuses or 'none'}]"
            f" net_err={self.transport_errors} labels={self.labels_sent}"
            f" feedback_errors={self.feedback_errors}"
            f" retries={self.feedback_retries}"
            f" dropped={self.feedback_dropped}"
            f" | {' | '.join(versions) or 'no answers yet'}"
            f" | faults: {', '.join(faults) or 'none'}"
        )


def rows_from_frame(df: pd.DataFrame) -> list[tuple[dict[str, Any], float]]:
    """(request row with JSON-safe types, label) pairs in time order."""
    out = []

    for rec in df[[*FEATURES, TARGET]].to_dict(orient="records"):
        row = {key: float(rec[key]) if key in FLOAT_FEATURES else int(rec[key]) for key in FEATURES}
        out.append((row, float(rec[TARGET])))

    if not out:
        raise ValueError("no rows to replay")

    return out


class TrafficGenerator:
    def __init__(
        self,
        rows: list[tuple[dict[str, Any], float]],
        client: httpx.AsyncClient,
        config: TrafficConfig | None = None,
        store: FaultStore | None = None,
        log: Callable[[str], None] = print,
    ) -> None:
        self.rows = rows
        self.client = client
        self.config = config or TrafficConfig()
        self.store = store
        self.log = log
        self.stats = TrafficStats()
        self._faults: list[tuple[TrafficFault, dict[str, Any]]] = []

        # Each entry: (due_time, feedback_item, retry_count)
        self._labels: deque[tuple[float, dict[str, Any], int]] = deque()
        self._sem = asyncio.Semaphore(self.config.concurrency)

    def _row_iter(self) -> Iterator[tuple[dict[str, Any], float]]:
        while True:
            yield from self.rows

    def _refresh_faults(self) -> None:
        if self.store is None:
            return

        try:
            self._faults = active_traffic_faults(self.store)
        except FaultStateError as exc:
            self.log(f"warning: keeping previous fault state: {exc}")

    def fault_names(self) -> list[str]:
        return [fault.name for fault, _ in self._faults]

    async def _send(self, row: dict[str, Any], label: float) -> None:
        async with self._sem:
            payload = row

            try:
                for fault, params in self._faults:
                    payload = fault.transform(payload, params)
            except Exception as exc:
                self.stats.fault_errors += 1

                if self.stats.fault_errors == 1:
                    self.log(f"warning: fault transform failed, row sent unchanged: {exc!r}")

                payload = row

            try:
                response = await self.client.post(
                    "/predict",
                    json={"instances": [payload]},
                )
            except httpx.HTTPError:
                self.stats.transport_errors += 1
                return

            self.stats.by_status[response.status_code] += 1

            if response.status_code != 200:
                return

            body = response.json()
            version = str(body["model_version"])
            prediction = float(body["predictions"][0])

            self.stats.ok_by_version[version] += 1

            due = time.monotonic() + self.config.label_delay
            item = {
                "model_version": version,
                "prediction": prediction,
                "label": label,
            }

            self._labels.append((due, item, 0))

    async def _flush_labels(self, now: float) -> None:
        """Send due labels and reschedule failed feedback with bounded retries."""
        due_items = []
        pending = deque()

        # Scan the whole queue: a future retry must not block other due labels.
        while self._labels:
            due, item, retries = self._labels.popleft()

            if due <= now and len(due_items) < 1000:
                due_items.append((item, retries))
            else:
                pending.append((due, item, retries))

        self._labels = pending

        if not due_items:
            return

        items = [item for item, _ in due_items]

        try:
            response = await self.client.post(
                "/feedback",
                json={"items": items},
            )
            response.raise_for_status()

        except httpx.HTTPError:
            self.stats.feedback_errors += len(items)

            for item, retries in due_items:
                if retries < self.config.feedback_max_retries:
                    next_due = time.monotonic() + self.config.feedback_retry_delay
                    self._labels.append((next_due, item, retries + 1))
                    self.stats.feedback_retries += 1
                else:
                    self.stats.feedback_dropped += 1

            return

        self.stats.labels_sent += len(items)

        for item in items:
            version = item["model_version"]

            self.stats.abs_error_sum[version] += abs(item["prediction"] - item["label"])
            self.stats.abs_error_n[version] += 1

    def _done(self, start: float, now: float) -> bool:
        config = self.config

        if config.max_requests is not None and self.stats.sent >= config.max_requests:
            return True

        return config.duration is not None and now - start >= config.duration

    async def run(self) -> TrafficStats:
        config = self.config
        interval = 1.0 / config.rate
        rows = self._row_iter()

        tasks: set[asyncio.Task] = set()

        start = time.monotonic()
        next_send = start
        next_poll = start
        next_report = start + config.report_every

        try:
            while True:
                now = time.monotonic()

                if self._done(start, now):
                    break

                if now >= next_poll:
                    self._refresh_faults()
                    next_poll = now + config.poll_faults_every

                await self._flush_labels(now)

                while now >= next_send and not self._done(start, now):
                    row, label = next(rows)

                    task = asyncio.create_task(self._send(row, label))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)

                    self.stats.sent += 1
                    next_send += interval

                if now >= next_report:
                    self.log(
                        self.stats.summary(
                            now - start,
                            self.fault_names(),
                        )
                    )
                    next_report = now + config.report_every

                wake = min(next_send, next_poll, next_report)

                if self._labels:
                    wake = min(
                        wake,
                        min(due for due, _, _ in self._labels),
                    )

                await asyncio.sleep(min(max(wake - time.monotonic(), 0.0), 0.2))

        finally:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

            if config.flush_labels_on_exit:
                while self._labels:
                    now = time.monotonic()
                    await self._flush_labels(now)

                    if self._labels:
                        next_due = min(due for due, _, _ in self._labels)
                        delay = max(
                            0.0,
                            next_due - time.monotonic(),
                        )
                        await asyncio.sleep(min(delay, 0.2))

            self.log(
                self.stats.summary(
                    time.monotonic() - start,
                    self.fault_names(),
                )
            )

        return self.stats
