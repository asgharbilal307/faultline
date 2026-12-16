"""Which faults are active, and a timestamped log of every inject and clear.

Two files in one folder (default `runs/`):
- active.json   current faults and their parameters; the traffic generator re-reads it every second
- events.jsonl  one line per inject/clear, append-only; Phase 4 computes detection and
                recovery times from these timestamps

Files keep this dependency-free and easy to inspect. When the generator moves into the
cluster, the same interface can be backed by a ConfigMap instead.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class FaultStateError(RuntimeError):
    pass


class FaultStore:
    def __init__(self, root: Path, clock: Clock = utc_now) -> None:
        self.root = Path(root)
        self.active_path = self.root / "active.json"
        self.events_path = self.root / "events.jsonl"
        self.clock = clock

    def active(self) -> dict[str, dict[str, Any]]:
        """Active faults: name -> {"params": {...}, "since": iso timestamp}."""
        try:
            return json.loads(self.active_path.read_text())
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError as exc:
            raise FaultStateError(f"{self.active_path} is corrupt: {exc}") from exc

    def activate(self, name: str, params: dict[str, Any]) -> dict[str, Any]:
        active = self.active()
        if name in active:
            raise FaultStateError(f"fault '{name}' is already active; clear it first")

        event = self._event("inject", name, params)
        active[name] = {"params": params, "since": event["ts"]}

        self._write_active(active)
        try:
            self._append(event)
        except Exception:
            # Restore the previous active state if event logging fails.
            self._write_active({key: value for key, value in active.items() if key != name})
            raise

        return event

    def deactivate(self, name: str) -> dict[str, Any]:
        active = self.active()
        if name not in active:
            raise FaultStateError(f"fault '{name}' is not active")

        previous = dict(active)
        params = active.pop(name)["params"]
        event = self._event("clear", name, params)

        self._write_active(active)
        try:
            self._append(event)
        except Exception:
            # Restore the fault if event logging fails.
            self._write_active(previous)
            raise

        return event

    def events(self) -> list[dict[str, Any]]:
        try:
            lines = self.events_path.read_text().splitlines()
        except FileNotFoundError:
            return []
        return [json.loads(line) for line in lines if line.strip()]

    def _event(self, kind: str, name: str, params: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        return {
            "ts": now.isoformat(timespec="milliseconds"),
            "unix": round(now.timestamp(), 3),
            "event": kind,
            "fault": name,
            "params": params,
        }

    def _write_active(self, active: dict[str, Any]) -> None:
        # Write to a temp file and rename, so a reader never sees half a file.
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.active_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(active, indent=2, sort_keys=True))
        os.replace(tmp, self.active_path)

    def _append(self, event: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.events_path.open("a") as file:
            file.write(json.dumps(event, sort_keys=True) + "\n")
