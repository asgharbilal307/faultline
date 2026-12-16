# ADR-005: Registry faults are prepared first, then injected as a canary

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

Faults #1 (bad model) and #7 (corrupt model) need a bad model version in MLflow. Creating
one takes from seconds (copying and truncating a file) to minutes (a training Job). If
`inject` did that work, the event log's inject time would include it, and every measured
detection time would be inflated by an amount that has nothing to do with detection.

## Decision

- Preparation is a separate step that leaves a registered, tagged version:
  - #1: `make train ARGS="--shuffle-labels"` trains in-cluster on permuted labels. The model
    loads and serves normally; it has simply learned nothing.
  - #7: `faultline prepare corrupt-model --from-version N` copies version N, truncates its
    largest file (the serialized model), and registers the copy. The MLmodel metadata stays
    valid, so MLflow accepts the version and only loading fails.
- `inject <fault> -p version=V` only switches the Rollout's `MODEL_URI` to V, which starts a
  canary. It refuses unless the Rollout is Healthy, so the stable version is known, and
  stores that stable URI with the active fault.
- `clear` sets `MODEL_URI` back to the stored stable URI. Argo Rollouts detects a return to
  the stable ReplicaSet as a rollback and fast-tracks it, skipping steps and analysis.
- Fault versions carry the MLflow tag `faultline_fault` and a "Do not promote" description.
- kubectl is called as a subprocess (`faultline/k8s.py`), matching the shell scripts and
  avoiding a Python Kubernetes client dependency. `MODEL_URI` is found by name, not position.

## Consequences

- Injecting a registry fault needs kubectl access to the cluster from where the CLI runs.
- #7 also needs MLflow reachable from the laptop (port-forward) for the prepare step.
- If someone promotes a fault canary by hand, `clear` still restores the stored stable URI,
  which Argo treats as a normal new release (with canary steps), because the fault version
  has become stable in the meantime.
