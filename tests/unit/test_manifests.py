"""Static checks on the Kubernetes manifests, so broken YAML fails in CI, not on the cluster."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
K8S = ROOT / "deploy" / "k8s"


def load_all(path: Path) -> list[dict]:
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def test_all_manifests_parse():
    files = list(K8S.rglob("*.yaml")) + list((ROOT / "deploy" / "helm" / "values").glob("*.yaml"))
    assert files
    for f in files:
        load_all(f)


def test_model_uri_is_first_env_var():
    # scripts/canary.sh patches env[0]; this test keeps that assumption true.
    rollout = next(d for d in load_all(K8S / "model-server.yaml") if d["kind"] == "Rollout")
    env = rollout["spec"]["template"]["spec"]["containers"][0]["env"]
    assert env[0]["name"] == "MODEL_URI"


def test_rollout_pods_are_scraped_and_probed():
    rollout = next(d for d in load_all(K8S / "model-server.yaml") if d["kind"] == "Rollout")
    tmpl = rollout["spec"]["template"]
    assert tmpl["metadata"]["annotations"]["prometheus.io/scrape"] == "true"
    container = tmpl["spec"]["containers"][0]
    assert container["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert "limits" in container["resources"]


def test_train_job_template_renders():
    text = (K8S / "jobs" / "train-job.yaml").read_text()
    rendered = text.replace("__JOB_NAME__", "train-x").replace(
        "__TRAIN_ARGS__", '"--max-iter", "50"'
    )
    job = load_all_from_text(rendered)[0]
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert job["metadata"]["name"] == "train-x"
    assert container["args"] == ["--max-iter", "50"]
    assert "--register" in container["command"]


def load_all_from_text(text: str) -> list[dict]:
    return [d for d in yaml.safe_load_all(text) if d]
