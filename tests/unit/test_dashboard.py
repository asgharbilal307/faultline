"""Keep the Grafana dashboard in step with the metrics the server really exports.

A panel that queries a misspelled metric shows "No data" instead of failing, so this
test is the only place such a mistake gets caught.
"""

import json
import re
from pathlib import Path

import yaml

from faultline.serving import metrics

ROOT = Path(__file__).resolve().parents[2]
DASHBOARDS = sorted((ROOT / "deploy" / "grafana").glob("*.json"))
GRAFANA_VALUES = ROOT / "deploy" / "helm" / "values" / "grafana.yaml"

SUFFIXES = {"counter": ["_total"], "histogram": ["_bucket", "_sum", "_count"], "gauge": [""]}


def exported_series() -> set[str]:
    names = set()
    for obj in vars(metrics).values():
        if hasattr(obj, "describe") and not isinstance(obj, type):
            for family in obj.describe():
                names.update(family.name + s for s in SUFFIXES[family.type])
    return names


def exprs(dashboard: dict) -> list[str]:
    return [t["expr"] for p in dashboard["panels"] for t in p.get("targets", [])]


def provisioned_datasource_uids() -> set[str]:
    values = yaml.safe_load(GRAFANA_VALUES.read_text())
    sources = values["datasources"]["datasources.yaml"]["datasources"]
    return {s["uid"] for s in sources}


def test_there_is_a_dashboard():
    assert DASHBOARDS


def test_queries_only_use_exported_metrics():
    known = exported_series()
    for path in DASHBOARDS:
        for expr in exprs(json.loads(path.read_text())):
            for name in re.findall(r"faultline_[a-z_]+", expr):
                assert name in known, f"{path.name}: {name} is not an exported metric"


def test_panels_use_the_provisioned_datasource():
    uids = provisioned_datasource_uids()
    for path in DASHBOARDS:
        dashboard = json.loads(path.read_text())
        for panel in dashboard["panels"]:
            assert panel["datasource"]["uid"] in uids, f"{path.name}: panel {panel['title']}"


def test_dashboard_has_fixed_uid_and_no_instance_id():
    for path in DASHBOARDS:
        dashboard = json.loads(path.read_text())
        assert dashboard.get("uid"), f"{path.name} needs a fixed uid"
        assert "id" not in dashboard, f"{path.name}: remove the instance-specific id"


def test_counters_are_never_plotted_raw():
    # A raw counter only ever goes up; it needs rate() or increase() to mean anything.
    counters = {n for n in exported_series() if n.endswith("_total")}
    for path in DASHBOARDS:
        for expr in exprs(json.loads(path.read_text())):
            for name in counters & set(re.findall(r"faultline_[a-z_]+", expr)):
                assert re.search(rf"(rate|increase)\(\s*{name}", expr), f"{path.name}: {expr}"
