"""Registry faults (#1 bad-model, #7 corrupt-model) against a fake kubectl."""

import copy
import json

import pytest

from faultline import data, faults
from faultline.faults.prepare import truncate_largest_file
from faultline.faults.registry import MODEL_NAME
from faultline.faults.state import FaultStateError, FaultStore
from faultline.k8s import K8sError, RolloutClient, kubectl_runner
from faultline.train import REGISTERED_MODEL_NAME, TrainParams, train

ROLLOUT = {
    "spec": {
        "template": {
            "spec": {
                "containers": [
                    {
                        "name": "model-server",
                        "env": [
                            {"name": "MLFLOW_TRACKING_URI", "value": "http://mlflow:5000"},
                            {"name": "MODEL_URI", "value": "models:/bike-demand/2"},
                        ],
                    }
                ]
            }
        }
    },
    "status": {"phase": "Healthy"},
}


class FakeKubectl:
    """Understands `get rollout -o json` and `patch rollout --type json`."""

    def __init__(self, rollout=None, fail=False):
        self.rollout = copy.deepcopy(rollout or ROLLOUT)
        self.fail = fail
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        assert args[:5] == ["kubectl", "--context", "kind-faultline", "-n", "faultline"]
        if self.fail:
            raise K8sError("connection refused")
        verb = args[5]
        if verb == "get":
            return json.dumps(self.rollout)
        if verb == "patch":
            for op in json.loads(args[args.index("-p") + 1]):
                assert op["op"] == "replace"
                *path, last = [p for p in op["path"].split("/") if p]
                node = self.rollout
                for part in path:
                    node = node[int(part)] if part.isdigit() else node[part]
                node[int(last) if last.isdigit() else last] = op["value"]
            return ""
        raise AssertionError(f"unexpected kubectl call {args}")

    def model_uri(self):
        env = self.rollout["spec"]["template"]["spec"]["containers"][0]["env"]
        return next(v["value"] for v in env if v["name"] == "MODEL_URI")

    def patches(self):
        return [c for c in self.calls if c[5] == "patch"]


@pytest.fixture
def kube(monkeypatch):
    fake = FakeKubectl()
    client = RolloutClient(context="kind-faultline", namespace="faultline", runner=fake)
    for name in ("bad-model", "corrupt-model"):
        monkeypatch.setattr(faults.CATALOG[name], "rollout", client)
    return fake


@pytest.fixture
def store(tmp_path):
    return FaultStore(tmp_path / "runs")


@pytest.mark.parametrize("name", ["bad-model", "corrupt-model"])
def test_inject_canaries_the_version_and_clear_restores_stable(kube, store, name):
    event = faults.inject(store, name, {"version": "5"})
    assert kube.model_uri() == "models:/bike-demand/5"
    assert event["params"] == {"version": 5, "restore_model_uri": "models:/bike-demand/2"}

    faults.clear(store, name)
    assert kube.model_uri() == "models:/bike-demand/2"
    assert [e["event"] for e in store.events()] == ["inject", "clear"]


@pytest.mark.parametrize("phase", ["Paused", "Progressing", "Degraded"])
def test_inject_refuses_while_a_rollout_is_in_progress(kube, store, phase):
    kube.rollout["status"]["phase"] = phase
    with pytest.raises(FaultStateError, match=phase):
        faults.inject(store, "bad-model", {"version": "5"})
    assert kube.patches() == [] and store.events() == []


def test_inject_refuses_the_current_stable_version(kube, store):
    with pytest.raises(ValueError, match="already the stable"):
        faults.inject(store, "bad-model", {"version": "2"})


@pytest.mark.parametrize(
    "raw,message",
    [({}, "missing required"), ({"version": "0"}, ">= 1"), ({"version": "x"}, "cannot read")],
)
def test_version_parameter_is_validated(kube, store, raw, message):
    with pytest.raises(ValueError, match=message):
        faults.inject(store, "bad-model", raw)
    assert kube.calls == []


def test_kubectl_failure_records_no_event(store, monkeypatch):
    client = RolloutClient(runner=FakeKubectl(fail=True), context="kind-faultline")
    monkeypatch.setattr(faults.CATALOG["bad-model"], "rollout", client)
    with pytest.raises(K8sError, match="connection refused"):
        faults.inject(store, "bad-model", {"version": "5"})
    assert store.active() == {} and store.events() == []


def test_inject_restores_model_uri_when_state_recording_fails(kube, store, monkeypatch):
    def fail_activate(name, params):
        raise OSError("simulated state recording failure")

    monkeypatch.setattr(store, "activate", fail_activate)

    with pytest.raises(OSError, match="state recording failure"):
        faults.inject(store, "bad-model", {"version": "5"})

    assert kube.model_uri() == "models:/bike-demand/2"
    assert len(kube.patches()) == 2
    assert store.active() == {}
    assert store.events() == []


def test_inject_reports_manual_recovery_if_rollback_fails(kube, store, monkeypatch):
    fault = faults.CATALOG["bad-model"]

    def fail_activate(name, params):
        raise OSError("simulated state recording failure")

    def fail_clear(params):
        raise K8sError("simulated rollback failure")

    monkeypatch.setattr(store, "activate", fail_activate)
    monkeypatch.setattr(fault, "on_clear", fail_clear)

    with pytest.raises(FaultStateError, match="Manual recovery may be required"):
        faults.inject(store, "bad-model", {"version": "5"})

    assert kube.model_uri() == "models:/bike-demand/5"
    assert store.active() == {}
    assert store.events() == []


def test_model_uri_is_found_by_name_not_position(kube):
    # MODEL_URI is the second variable in the fake; the patch must target index 1.
    client = RolloutClient(context="kind-faultline", namespace="faultline", runner=kube)
    client.set_model_uri("models:/bike-demand/9")
    patch = json.loads(kube.patches()[0][kube.patches()[0].index("-p") + 1])
    assert patch[0]["path"].endswith("/env/1/value")


def test_missing_kubectl_is_a_clear_error():
    with pytest.raises(K8sError, match="not found"):
        kubectl_runner(["definitely-not-kubectl-faultline", "version"])


def test_truncate_largest_file(tmp_path):
    (tmp_path / "MLmodel").write_text("flavor: sklearn\n")
    (tmp_path / "model.skops").write_bytes(b"x" * 1000)
    target = truncate_largest_file(tmp_path, keep_fraction=0.5)
    assert target.name == "model.skops" and target.stat().st_size == 500
    assert (tmp_path / "MLmodel").read_text() == "flavor: sklearn\n"


def test_shuffled_labels_make_a_useless_model():
    splits = data.time_split(data.make_synthetic(1500))
    good = train(splits, TrainParams(max_iter=100))
    bad = train(splits, TrainParams(max_iter=100), shuffle_labels=True)
    assert bad.params["shuffle_labels"] is True
    assert bad.metrics["valid_mae"] > 3 * good.metrics["valid_mae"]
    assert bad.metrics["valid_mae"] > 0.8 * bad.metrics["baseline_mae"]


def test_model_name_matches_training():
    assert MODEL_NAME == REGISTERED_MODEL_NAME
