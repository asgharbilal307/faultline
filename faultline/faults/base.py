"""Base classes for faults and their parameters."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

Target = Literal["traffic", "registry", "cluster"]

REQUIRED = object()  # Param default meaning "must be given with -p"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class Param:
    type: type
    default: Any
    help: str
    choices: tuple[Any, ...] | None = None

    def parse(self, name: str, raw: str) -> Any:
        try:
            if self.type is bool:
                low = raw.strip().lower()
                if low not in _TRUE | _FALSE:
                    raise ValueError(raw)
                value: Any = low in _TRUE
            else:
                value = self.type(raw)
                if self.type is float and not math.isfinite(value):
                    raise ValueError(raw)
        except ValueError as exc:
            raise ValueError(f"{name}: cannot read {raw!r} as {self.type.__name__}") from exc
        if self.choices is not None and value not in self.choices:
            raise ValueError(f"{name}: {value!r} is not one of {list(self.choices)}")
        return value


class Fault(ABC):
    """One injectable failure. Subclasses set the class attributes and override hooks."""

    number: ClassVar[int]
    name: ClassVar[str]
    summary: ClassVar[str]
    target: ClassVar[Target]
    params: ClassVar[dict[str, Param]] = {}
    implemented: ClassVar[bool] = True

    def resolve(self, raw: dict[str, str]) -> dict[str, Any]:
        """Parse key=value strings, fill defaults, reject unknown keys."""
        unknown = set(raw) - set(self.params)
        if unknown:
            known = ", ".join(sorted(self.params)) or "none"
            raise ValueError(f"unknown parameter(s) {sorted(unknown)}; known: {known}")
        resolved = {k: p.default for k, p in self.params.items()}
        for key, value in raw.items():
            resolved[key] = self.params[key].parse(key, value)
        missing = sorted(k for k, v in resolved.items() if v is REQUIRED)
        if missing:
            raise ValueError(
                f"missing required parameter(s) {missing}; pass them with -p key=value"
            )
        self.check(resolved)
        return resolved

    def check(self, params: dict[str, Any]) -> None:  # noqa: B027 (optional hook)
        """Cross-parameter validation; raise ValueError on bad combinations."""

    # Shown by `faultline faults`: what to run before this fault can be injected.
    prepare_hint: ClassVar[str] = ""

    def on_inject(self, params: dict[str, Any]) -> dict[str, Any] | None:  # noqa: B027
        """Side effects when the fault starts (cluster and registry faults).

        May return extra state (e.g. what to restore) that is stored with the fault and
        passed back to on_clear."""

    def on_clear(self, params: dict[str, Any]) -> None:  # noqa: B027
        """Undo the side effects of on_inject."""


class TrafficFault(Fault):
    """A fault applied by the traffic generator to each outgoing row."""

    target: ClassVar[Target] = "traffic"
    # Lower runs first. Value changes (drift) come before format changes (rename), so a
    # drifted column is shifted before it is renamed.
    apply_order: ClassVar[int] = 50

    @abstractmethod
    def transform(self, row: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        """Return the row as the faulty client would send it. Must not modify `row`."""


class PlannedFault(Fault):
    """Placeholder for a catalog entry not built yet."""

    implemented: ClassVar[bool] = False
