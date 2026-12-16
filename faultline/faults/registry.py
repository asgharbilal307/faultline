"""Faults delivered through the model registry: a bad version goes out as a canary.

Both faults are prepared ahead of time (a registered model version exists), so the inject
timestamp marks the moment the bad version starts rolling out, not the minutes of training
or uploading before it.

inject  checks the Rollout is Healthy (fully promoted), remembers the stable MODEL_URI and
        switches MODEL_URI to the bad version. With the canary steps in
        deploy/k8s/model-server.yaml, 1 of 4 pods takes it and the rollout pauses at 25%.
clear   switches MODEL_URI back. Argo Rollouts sees the stable version again and returns
        to it without running the canary steps.
"""

from __future__ import annotations

from typing import Any, ClassVar

from faultline.faults.base import REQUIRED, Fault, Param, Target
from faultline.faults.state import FaultStateError
from faultline.k8s import RolloutClient

MODEL_NAME = "bike-demand"  # same as faultline.train.REGISTERED_MODEL_NAME


def model_uri(version: int) -> str:
    return f"models:/{MODEL_NAME}/{version}"


class CanaryModelFault(Fault):
    target: ClassVar[Target] = "registry"
    params: ClassVar[dict[str, Param]] = {
        "version": Param(int, REQUIRED, f"registered {MODEL_NAME} version to roll out"),
    }

    def __init__(self, rollout: RolloutClient | None = None) -> None:
        self.rollout = rollout or RolloutClient()

    def check(self, params: dict[str, Any]) -> None:
        if params["version"] < 1:
            raise ValueError("version must be >= 1")

    def on_inject(self, params: dict[str, Any]) -> dict[str, Any]:
        rollout = self.rollout.get()
        phase = RolloutClient.phase(rollout)
        if phase != "Healthy":
            raise FaultStateError(
                f"the model-server rollout is {phase}; wait until it is Healthy "
                "(fully promoted) so the stable version is known"
            )
        stable = self.rollout.model_uri(rollout)
        target = model_uri(params["version"])
        if stable == target:
            raise ValueError(f"version {params['version']} is already the stable version")
        self.rollout.set_model_uri(target)
        return {"restore_model_uri": stable}

    def on_clear(self, params: dict[str, Any]) -> None:
        self.rollout.set_model_uri(params["restore_model_uri"])


class BadModel(CanaryModelFault):
    """#1: a model trained on shuffled labels. It loads, answers every request with HTTP 200
    and passes every health check; it is just wrong. Only delayed labels reveal it."""

    number: ClassVar[int] = 1
    name: ClassVar[str] = "bad-model"
    summary: ClassVar[str] = "Canary a model trained on shuffled labels"
    prepare_hint: ClassVar[str] = 'make train ARGS="--shuffle-labels"   (note the version)'


class CorruptModel(CanaryModelFault):
    """#7 (control): a version whose model file is truncated. The canary pod cannot load it,
    stays unready, and the Service never sends it traffic. Kubernetes readiness already
    catches this one, which is why it is a control case."""

    number: ClassVar[int] = 7
    name: ClassVar[str] = "corrupt-model"
    summary: ClassVar[str] = "Canary a version whose model file is truncated (control)"
    prepare_hint: ClassVar[str] = "faultline prepare corrupt-model --from-version N"
