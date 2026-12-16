# FaultLine

FaultLine measures how fast an ML service on Kubernetes notices and recovers from ML-specific
failures (the kind where the service stays up but predicts wrong) and automates the recovery.

**Status:** Phase 2 in progress. Phase 1 platform is done: a model trained in-cluster is
registered in MLflow, served by FastAPI, scraped by Prometheus, and released as an Argo
Rollouts canary. Phase 2 adds a traffic generator with delayed labels and the first four
faults, controlled by `faultline inject` and `clear`: schema change and input drift
(through the traffic) and a bad or corrupt model version (through the registry and a canary).

## What runs where

| Component | Tool |
| --- | --- |
| Cluster | kind (one node) |
| Model registry | MLflow, in-cluster, SQLite + local artifacts |
| Model server | FastAPI (`faultline/serving`), deployed as an Argo Rollout |
| Training | Kubernetes Job using the same image as the server |
| Metrics | Prometheus + Grafana |
| Workload | UCI Bike Sharing (hourly): predict riders per hour |

## Quick start

Full instructions, including WSL2 notes, are in [docs/SETUP.md](docs/SETUP.md).

```bash
python -m venv .venv && source .venv/bin/activate
make dev test        # install and run unit tests
make cluster         # kind + Prometheus + Grafana + Argo Rollouts + MLflow
make train           # registers bike-demand version 1
make deploy          # 4 model-server pods
make train ARGS="--max-iter 50" && make canary V=2   # canary a second version
make ram             # record memory use in reports/
```

## Design decisions

See [docs/adr](docs/adr).
