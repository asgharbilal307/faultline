"""The fault catalog and the inject/clear operations.

Numbers match the fault catalog in the project definition doc.
"""

from __future__ import annotations

from typing import Any

from faultline.faults.base import Fault, Param, PlannedFault, TrafficFault
from faultline.faults.registry import BadModel, CorruptModel
from faultline.faults.state import FaultStateError, FaultStore
from faultline.faults.traffic import InputDrift, SchemaChange


def _planned(number: int, name: str, summary: str, target: str) -> type[PlannedFault]:
    attrs: dict[str, Any] = {
        "number": number,
        "name": name,
        "summary": summary,
        "target": target,
    }
    return type(f"Planned_{name.replace('-', '_')}", (PlannedFault,), attrs)


_CLASSES: list[type[Fault]] = [
    BadModel,
    SchemaChange,
    _planned(3, "stale-features", "Stop the feature updater job", "cluster"),
    InputDrift,
    _planned(5, "train-serve-skew", "Serve with a different preprocessing step", "registry"),
    _planned(6, "memory-leak", "Leak memory slowly in the model server", "cluster"),
    CorruptModel,
    _planned(8, "slow-dependency", "Delay network traffic with Chaos Mesh (control)", "cluster"),
]

CATALOG: dict[str, Fault] = {cls.name: cls() for cls in _CLASSES}


def get(name: str) -> Fault:
    try:
        return CATALOG[name]
    except KeyError:
        raise ValueError(f"unknown fault '{name}'; known: {', '.join(CATALOG)}") from None


def inject(store: FaultStore, name: str, raw_params: dict[str, str]) -> dict[str, Any]:
    fault = get(name)
    if not fault.implemented:
        raise ValueError(f"fault '{name}' is planned but not implemented yet")

    params = fault.resolve(raw_params)

    if name in store.active():
        raise FaultStateError(f"fault '{name}' is already active; clear it first")

    state = fault.on_inject(params) or {}
    stored_params = {**params, **state}

    try:
        return store.activate(name, stored_params)
    except Exception as activation_error:
        try:
            # Compensate for external changes made during fault injection.
            fault.on_clear(stored_params)
        except Exception as rollback_error:
            raise FaultStateError(
                f"Failed to record fault '{name}' and rollback also failed. "
                f"Activation error: {activation_error}. "
                f"Rollback error: {rollback_error}. "
                "Manual recovery may be required."
            ) from rollback_error

        raise


def clear(store: FaultStore, name: str) -> dict[str, Any]:
    fault = get(name)
    active = store.active()

    if name not in active:
        raise FaultStateError(f"fault '{name}' is not active")

    fault.on_clear(active[name]["params"])
    return store.deactivate(name)


def clear_all(store: FaultStore) -> list[dict[str, Any]]:
    return [clear(store, name) for name in list(store.active())]


def active_traffic_faults(store: FaultStore) -> list[tuple[TrafficFault, dict[str, Any]]]:
    """Active faults the traffic generator must apply, in catalog order."""
    active = store.active()
    out = []

    for name, fault in CATALOG.items():
        if name in active and isinstance(fault, TrafficFault):
            out.append((fault, active[name]["params"]))

    return sorted(out, key=lambda pair: pair[0].apply_order)


__all__ = [
    "CATALOG",
    "Fault",
    "FaultStateError",
    "FaultStore",
    "Param",
    "TrafficFault",
    "active_traffic_faults",
    "clear",
    "clear_all",
    "get",
    "inject",
]
