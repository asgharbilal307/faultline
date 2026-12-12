# ADR-002: UCI Bike Sharing (hourly) as the reference workload

- **Status:** Accepted
- **Date:** 2026-12-12

## Context

The benchmark needs a model whose faults are realistic: inputs that can drift, features that
can go stale, and labels that arrive later than predictions. It also has to train in seconds
on a laptop CPU.

## Decision

Use the UCI Bike Sharing hourly dataset (about 17,000 rows, 2011 to 2012): predict `cnt`, the
riders in an hour, from calendar and weather features.

- **Delayed labels are natural:** the true count is known only after the hour ends. The
  traffic generator will replay the `live` split and send each label back after a delay.
- **Drift is easy to make realistic:** weather features are normalised to [0, 1], so a unit
  change (Celsius sent instead of normalised) is a plausible input-drift fault.
- **Time-ordered split:** train on the earliest 60%, validate on the next 10%, replay the last
  30% as production traffic. Never shuffled, so the model never sees the future.
- A synthetic generator with the same schema covers tests and CI without network access.

## Alternatives

- NYC taxi trips: richer, but millions of rows; too slow for repeated benchmark runs.
- The Crime Guard model: kept as a candidate second workload once FaultLine is stable.

## Consequences

- Model: `HistGradientBoostingRegressor` (fast, no preprocessing needed for now).
  The train/serve skew fault (#5) will add a preprocessing step in Phase 2.
- Schema ranges in `faultline/schema.py` follow the dataset documentation, so out-of-range
  inputs are rejected and counted as `status="invalid"`.
