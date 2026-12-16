import json
from datetime import UTC, datetime, timedelta

import pytest

from faultline import faults
from faultline.faults.base import Param
from faultline.faults.state import FaultStateError, FaultStore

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


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 12, 14, 9, 0, 0, tzinfo=UTC)

    def __call__(self):
        self.now += timedelta(seconds=1.5)
        return self.now


@pytest.fixture
def store(tmp_path):
    return FaultStore(tmp_path / "runs", clock=FakeClock())


# --- state store and event log ---------------------------------------------------------


def test_inject_and_clear_are_logged_with_timestamps(store):
    faults.inject(store, "input-drift", {"factor": "0.3"})
    assert set(store.active()) == {"input-drift"}
    faults.clear(store, "input-drift")
    assert store.active() == {}

    events = store.events()
    assert [e["event"] for e in events] == ["inject", "clear"]
    assert events[0]["ts"] == "2026-12-14T09:00:01.500+00:00"
    assert events[1]["unix"] - events[0]["unix"] == pytest.approx(1.5)
    assert events[0]["params"]["factor"] == 0.3


def test_double_inject_and_clearing_inactive_fault_fail(store):
    faults.inject(store, "schema-change", {})
    with pytest.raises(FaultStateError, match="already active"):
        faults.inject(store, "schema-change", {})
    with pytest.raises(FaultStateError, match="not active"):
        faults.clear(store, "input-drift")
    assert len(store.events()) == 1


def test_clear_all(store):
    faults.inject(store, "schema-change", {})
    faults.inject(store, "input-drift", {})
    events = faults.clear_all(store)
    assert {e["fault"] for e in events} == {"schema-change", "input-drift"}
    assert store.active() == {}
    assert faults.clear_all(store) == []


def test_activate_rolls_back_when_event_logging_fails(store, monkeypatch):
    def fail_append(event):
        raise OSError("simulated event log failure")

    monkeypatch.setattr(store, "_append", fail_append)

    with pytest.raises(OSError, match="event log failure"):
        faults.inject(store, "input-drift", {})

    assert store.active() == {}
    assert store.events() == []


def test_deactivate_rolls_back_when_event_logging_fails(store, monkeypatch):
    faults.inject(store, "input-drift", {})
    original_active = store.active()

    def fail_append(event):
        raise OSError("simulated event log failure")

    monkeypatch.setattr(store, "_append", fail_append)

    with pytest.raises(OSError, match="event log failure"):
        faults.clear(store, "input-drift")

    assert store.active() == original_active
    assert [event["event"] for event in store.events()] == ["inject"]


def test_corrupt_state_file_is_reported(store):
    store.root.mkdir(parents=True)
    store.active_path.write_text("{not json")
    with pytest.raises(FaultStateError, match="corrupt"):
        store.active()


def test_event_log_is_one_json_object_per_line(store):
    faults.inject(store, "input-drift", {})
    faults.clear(store, "input-drift")
    lines = store.events_path.read_text().splitlines()
    assert len(lines) == 2
    assert all(json.loads(line)["fault"] == "input-drift" for line in lines)


# --- catalog and parameters --------------------------------------------------------------


def test_catalog_has_all_eight_faults_numbered_in_order():
    assert [f.number for f in faults.CATALOG.values()] == list(range(1, 9))
    assert {n for n, f in faults.CATALOG.items() if f.implemented} == {
        "bad-model",
        "schema-change",
        "input-drift",
        "corrupt-model",
    }


def test_planned_and_unknown_faults_are_rejected(store):
    with pytest.raises(ValueError, match="not implemented"):
        faults.inject(store, "stale-features", {})
    with pytest.raises(ValueError, match="unknown fault"):
        faults.inject(store, "nope", {})


@pytest.mark.parametrize(
    "raw,message",
    [
        ({"factr": "0.5"}, "unknown parameter"),
        ({"factor": "half"}, "cannot read"),
        ({"feature": "hr"}, "not one of"),
        ({"clip": "maybe"}, "cannot read"),
    ],
)
def test_bad_parameters_are_rejected(store, raw, message):
    with pytest.raises(ValueError, match=message):
        faults.inject(store, "input-drift", raw)


def test_rename_to_an_existing_feature_is_rejected(store):
    with pytest.raises(ValueError, match="existing feature"):
        faults.inject(store, "schema-change", {"new_name": "temp"})


@pytest.mark.parametrize("raw,expected", [("true", True), ("0", False), ("Yes", True)])
def test_bool_parsing(raw, expected):
    assert Param(bool, True, "").parse("clip", raw) is expected


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf"])
def test_non_finite_float_parameters_are_rejected(raw):
    with pytest.raises(ValueError, match="cannot read"):
        Param(float, 0.5, "").parse("factor", raw)


# --- transforms --------------------------------------------------------------------------


def transform(name, row=ROW, **raw):
    fault = faults.get(name)
    return fault.transform(row, fault.resolve({k: str(v) for k, v in raw.items()}))


def test_schema_rename_moves_the_value():
    out = transform("schema-change")
    assert "hum" not in out and out["humidity"] == 0.5


def test_schema_retype_sends_strings():
    assert transform("schema-change", mode="retype", column="hr")["hr"] == "8"


def test_drift_scales_and_clips():
    assert transform("input-drift", factor=0.5)["temp"] == pytest.approx(0.35)
    assert transform("input-drift", factor=3)["temp"] == 1.0
    assert transform("input-drift", factor=3, clip="false")["temp"] == pytest.approx(2.1)


def test_transforms_do_not_modify_the_input_row():
    original = dict(ROW)
    transform("schema-change")
    transform("input-drift", factor=0)
    assert ROW == original


def test_drift_runs_before_rename_on_the_same_column(store):
    faults.inject(store, "schema-change", {"column": "temp", "new_name": "temperature"})
    faults.inject(store, "input-drift", {"feature": "temp", "factor": "0"})
    row = dict(ROW)
    for fault, params in faults.active_traffic_faults(store):
        row = fault.transform(row, params)
    assert row["temperature"] == 0.0 and "temp" not in row
