# ADR-003: One image for training and serving; models stored with skops

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

A scikit-learn model must be loaded with the same scikit-learn version that saved it.
Training on the laptop's virtualenv and serving from a Docker image lets those versions drift
apart silently, which is itself a train/serve skew bug.

## Decision

1. Training runs as a Kubernetes Job using the model-server image (`serving/Dockerfile`).
   Whatever library versions write the model are the versions that read it.
2. Models are logged to MLflow in **skops** format, not pickle. Loading a pickle can run
   arbitrary code; skops only loads types it is told to trust. Our model needs one trusted
   type (`TreePredictor`), listed in `faultline/train.py`.
3. The MLflow server image is built locally with the same MLflow version as the client.

## Consequences

- `make train` needs the cluster running. For quick local experiments,
  `faultline train --synthetic` still works in the virtualenv without MLflow.
- Changing the model class may need new skops trusted types; loading fails loudly if so.
- MLflow 3 rejects unknown `Host` headers. The server allows the in-cluster service names with
  a `:*` port wildcard (`deploy/mlflow/Dockerfile`); without the wildcard it answers 403.
