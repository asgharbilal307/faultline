"""Minimal kubectl wrapper for the model-server Rollout.

Uses the kubectl binary (no Python Kubernetes client) so it behaves exactly like the
scripts in scripts/, and so tests can swap in a fake runner.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str]], str]


class K8sError(RuntimeError):
    pass


def kubectl_runner(args: list[str]) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=60, check=False)
    except FileNotFoundError as exc:
        raise K8sError("kubectl not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise K8sError(f"timed out: {' '.join(args)}") from exc
    if done.returncode != 0:
        raise K8sError(done.stderr.strip() or f"kubectl exited with {done.returncode}")
    return done.stdout


class RolloutClient:
    def __init__(
        self,
        name: str = "model-server",
        namespace: str | None = None,
        context: str | None = None,
        runner: Runner = kubectl_runner,
    ) -> None:
        self.name = name
        self.namespace = namespace or os.environ.get("FAULTLINE_NAMESPACE", "faultline")
        self.context = context or os.environ.get("FAULTLINE_KUBE_CONTEXT", "kind-faultline")
        self.runner = runner

    def _kubectl(self, *args: str) -> str:
        return self.runner(["kubectl", "--context", self.context, "-n", self.namespace, *args])

    def get(self) -> dict[str, Any]:
        return json.loads(self._kubectl("get", "rollout", self.name, "-o", "json"))

    @staticmethod
    def phase(rollout: dict[str, Any]) -> str:
        """Healthy, Progressing, Paused, Degraded, or Unknown."""
        return rollout.get("status", {}).get("phase", "Unknown")

    @staticmethod
    def _env_index(rollout: dict[str, Any]) -> tuple[int, str]:
        env = rollout["spec"]["template"]["spec"]["containers"][0].get("env", [])
        for i, var in enumerate(env):
            if var.get("name") == "MODEL_URI":
                return i, var["value"]
        raise K8sError("the model-server container has no MODEL_URI variable")

    def model_uri(self, rollout: dict[str, Any] | None = None) -> str:
        return self._env_index(rollout or self.get())[1]

    def set_model_uri(self, uri: str) -> None:
        """Change the model version. Argo Rollouts treats this as a new release (canary),
        or, when `uri` is the stable version, as a rollback to stable."""
        index, _ = self._env_index(self.get())
        path = f"/spec/template/spec/containers/0/env/{index}/value"
        patch = json.dumps([{"op": "replace", "path": path, "value": uri}])
        self._kubectl("patch", "rollout", self.name, "--type", "json", "-p", patch)
