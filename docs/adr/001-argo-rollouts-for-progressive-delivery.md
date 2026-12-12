# ADR-001: Argo Rollouts for progressive delivery

- **Status:** Proposed. Confirm after reading the Flagger docs (week-1 task).
- **Date:** 2026-12-12

## Context

FaultLine needs canary releases that can be promoted or rolled back automatically based on
Prometheus metrics, on a one-node kind cluster with no service mesh.

## Decision

Use Argo Rollouts.

- Canary releases work without a service mesh or ingress: the traffic share comes from the
  ratio of canary to stable pods (1 of 4 pods = 25%).
- AnalysisTemplates query Prometheus directly, which is exactly where FaultLine's ML signals
  will live in Phase 3.
- A small controller (one pod) plus an optional dashboard fits the memory budget.

## Alternatives

- **Flagger:** also metric-driven. To verify: whether its canary mode needs a mesh or an ingress
  controller for traffic shifting, which would add memory and setup.
- **Plain Deployments + scripts:** no standard analysis or rollback model; reinventing it is
  out of scope.

## Consequences

- Traffic split is coarse (steps of 25% with 4 replicas). Fine for the benchmark.
- The model server is a `Rollout`, not a `Deployment`; `kubectl rollout` commands don't
  apply, use the `kubectl argo rollouts` plugin.
