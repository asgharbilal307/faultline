"""Faults injected through the traffic generator: the client sends different data."""

from __future__ import annotations

from typing import Any, ClassVar

from faultline.data import FEATURES
from faultline.faults.base import Param, TrafficFault

NUMERIC_FEATURES = ("temp", "atemp", "hum", "windspeed")


class SchemaChange(TrafficFault):
    """#2: an upstream client changes its payload format.

    mode=rename  the column arrives under a new name. The strict schema rejects the
                 request (HTTP 422), so it shows up as status="invalid", but HTTP-level
                 health checks that only watch 5xx errors stay green.
    mode=retype  numbers arrive as strings ("8" instead of 8). Pydantic's default lax mode
                 converts them back, so this one is accepted silently. It is here to show
                 which schema changes a validator does NOT catch.
    """

    number: ClassVar[int] = 2
    name: ClassVar[str] = "schema-change"
    summary: ClassVar[str] = "Client renames or retypes an input column"
    apply_order: ClassVar[int] = 90
    params: ClassVar[dict[str, Param]] = {
        "mode": Param(str, "rename", "rename or retype", ("rename", "retype")),
        "column": Param(str, "hum", "column to change", tuple(FEATURES)),
        "new_name": Param(str, "humidity", "new column name (mode=rename)"),
    }

    def check(self, params: dict[str, Any]) -> None:
        if params["mode"] == "rename" and params["new_name"] in FEATURES:
            raise ValueError("new_name must not be an existing feature name")

    def transform(self, row: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        column = params["column"]
        if params["mode"] == "rename":
            out[params["new_name"]] = out.pop(column)
        else:
            out[column] = str(out[column])
        return out


class InputDrift(TrafficFault):
    """#4: a feature's distribution shifts: value * factor + offset.

    clip=true keeps values inside the schema's [0, 1] range, so every request is accepted
    and the drift is silent; only the predictions (and later the error on delayed labels)
    change. clip=false lets values leave the range, and the schema validator catches them.
    Default: temperature halved, as if summer readings arrived on a winter scale.
    """

    number: ClassVar[int] = 4
    name: ClassVar[str] = "input-drift"
    summary: ClassVar[str] = "A feature's values shift (e.g. a unit change upstream)"
    apply_order: ClassVar[int] = 10
    params: ClassVar[dict[str, Param]] = {
        "feature": Param(str, "temp", "feature to shift", NUMERIC_FEATURES),
        "factor": Param(float, 0.5, "multiply by"),
        "offset": Param(float, 0.0, "then add"),
        "clip": Param(bool, True, "clip to the valid range [0, 1]"),
    }

    def transform(self, row: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        if params["feature"] not in out:  # already renamed by another fault
            return out
        value = float(out[params["feature"]]) * params["factor"] + params["offset"]
        if params["clip"]:
            value = min(max(value, 0.0), 1.0)
        out[params["feature"]] = value
        return out
