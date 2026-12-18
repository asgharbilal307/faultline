# FaultLine

FaultLine is a fault-injection and recovery lab for machine learning services running on Kubernetes.

It tests what happens when an ML service encounters failures that ordinary infrastructure health checks may miss: a model that loads successfully but predicts badly, a corrupted model artifact, or unexpected changes in incoming data.

**Status:** Phase 1 complete. Phase 2 implemented with four fault types, including two registry-fault experiments successfully demonstrated on the live Kubernetes cluster. Automated detection-time (TTD) and recovery-time (TTR) benchmarking is the next milestone.

Phase 1 provides an MLflow model registry, FastAPI model serving, Kubernetes deployment, Prometheus metrics, Grafana dashboards, and Argo Rollouts canary releases.

Phase 2 adds:
- A traffic generator with delayed ground-truth labels.
- Per-model-version prediction quality evaluation.
- Fault injection and event logging.
- Four implemented faults: bad model, schema change, input drift, and corrupt model.
- Registry-based fault injection through Kubernetes canaries.
- Recovery by clearing injected faults and restoring the stable model version.

## Experimental results

Two registry faults have been tested against the live Kubernetes cluster:

| Experiment | Observation |
|---|---|
| Bad model | Version 3 produced MAE 190.8 versus 48.7 for stable version 2 over 100 requests per version. |
| Corrupt model | MLflow registered version 4 as READY, but the serving container could not load its model artifact. |
| Readiness detection | The corrupt canary remained unready while its liveness endpoint continued returning HTTP 200. |
| Recovery | Clearing both faults restored the stable version 2 rollout to Healthy with 4/4 replicas ready. |

These are controlled lab experiments, not production-scale benchmarks.

See [Phase 2 Experimental Results](docs/PHASE-2-RESULTS.md) for the methodology, observations, and limitations.

## What runs where

| Component | Tool |
|---|---|
| Cluster | kind (one node) |
| Model registry | MLflow, in-cluster, SQLite + local artifacts |
| Model server | FastAPI (`faultline/serving`), deployed as an Argo Rollout |
| Training | Kubernetes Job using the same image as the server |
| Metrics | Prometheus + Grafana |
| Progressive delivery | Argo Rollouts |
| Workload | UCI Bike Sharing (hourly): predict riders per hour |
| Fault control | Python CLI, state folder, append-only event log |
| Traffic generation | Python async traffic generator with delayed labels |

## Quick start

Full instructions are in [docs/SETUP.md](docs/SETUP.md).

```bash
python -m venv .venv && source .venv/bin/activate
make dev test        # install and run unit tests
make cluster         # kind + Prometheus + Grafana + Argo Rollouts + MLflow
make train           # registers bike-demand version 1
make deploy          # 4 model-server pods
make train ARGS="--max-iter 50" && make canary V=2
make ram             # record memory use in reports/
```

## Design decisions

See [docs/adr](docs/adr) for architecture decisions.

## Project roadmap

- [x] Phase 1: ML serving and monitoring platform.
- [x] Phase 2: Fault injection, traffic generation, delayed-label evaluation, and registry faults.
- [x] Live bad-model and corrupt-model fault experiments.
- [x] Fault clearing and stable-version recovery.
- [ ] Automated detection-time (TTD) measurement.
- [ ] Automated recovery-time (TTR) measurement.
- [ ] Additional ML and infrastructure fault scenarios.
- [ ] Comparative fault-detection and recovery benchmarks.
