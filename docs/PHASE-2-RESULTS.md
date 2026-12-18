# Phase 2: Fault Injection Experimental Results

## 1. Objective

Phase 2 extends FaultLine from an ML serving platform into a fault-injection lab.

The objective is to deliberately introduce failures into a running ML service and observe whether its monitoring and deployment infrastructure can identify the resulting problems.

The experiments focus on two different categories:

1. **Silent model-quality failures:** The service remains healthy but produces poor predictions.
2. **Model-loading failures:** The registered model cannot be loaded by the serving application.

## 2. Experimental environment

The experiments used the following infrastructure:

| Component | Configuration |
|---|---|
| Kubernetes | kind, single-node cluster |
| Model registry | MLflow |
| Model serving | FastAPI |
| Progressive delivery | Argo Rollouts |
| Monitoring | Prometheus and Grafana |
| Model | Bike Sharing demand prediction |
| Stable model | `bike-demand` version 2 |
| Model replicas | 4 |
| Fault control | FaultLine CLI |

The stable deployment used four model-server replicas.

Argo Rollouts used a canary strategy with progressive steps. Because the experiment uses four replicas without a service mesh or ingress traffic router, the canary percentages represent approximate replica-based traffic distribution rather than precise request-level traffic splitting.

## 3. Experiment A: Bad-model fault

### Objective

Test whether infrastructure health checks can identify a model that loads and serves successfully but produces significantly worse predictions.

### Preparation

A deliberately degraded model was trained using shuffled training labels.

This model was registered in MLflow as version 3 of `bike-demand`.

The model was successfully loaded by the serving application and passed its normal health checks.

### Injection

The fault was activated using:

```bash
faultline inject bad-model -p version=3
```

FaultLine changed the model URI in the Kubernetes Rollout template.

Argo Rollouts created a canary using version 3 while retaining version 2 as the stable model.

### Observations

Both versions remained available and returned successful prediction responses.

A controlled traffic experiment sent 100 requests to each version, using delayed ground-truth labels to evaluate prediction quality.

| Metric | Stable v2 | Bad model v3 |
|---|---:|---:|
| Requests | 100 | 100 |
| Successful predictions | 100 | 100 |
| Feedback errors | 0 | 0 |
| Dropped labels | 0 | 0 |
| Measured MAE | 48.7 | 190.8 |

The bad model produced approximately 3.92 times the MAE of the stable model.

This demonstrates an important failure mode:

**A model can pass application health checks and successfully serve predictions while delivering substantially worse prediction quality.**

Traditional process health and readiness checks alone do not establish model quality.

### Recovery

The fault was cleared:

```bash
faultline clear bad-model
```

FaultLine restored the previously recorded stable model URI.

Argo Rollouts returned to the stable version.

## 4. Experiment B: Corrupt-model fault

### Objective

Test whether Kubernetes readiness checks and Argo Rollouts prevent a model with an invalid serialized artifact from becoming a healthy canary.

### Preparation

A copy of stable model version 2 was prepared using:

```bash
faultline prepare corrupt-model --from-version 2
```

FaultLine deliberately truncated the serialized model artifact while preserving the registered model metadata.

The resulting model was registered as version 4 in MLflow.

MLflow reported the model version as `READY`.

### Injection

The fault was activated:

```bash
faultline inject corrupt-model -p version=4
```

Argo Rollouts created a canary pod configured to load version 4.

### Observations

The model-loading operation failed because the serialized artifact was corrupted.

The serving application could not initialize its model.

However, the process itself remained alive:

| Check | Result |
|---|---|
| MLflow model status | READY |
| Model artifact loading | Failed |
| Liveness endpoint | HTTP 200 |
| Readiness endpoint | HTTP 503 |
| Canary pod | Not Ready |
| Stable replicas | Continued running |

Argo Rollouts detected that the canary was not ready and did not progress normally.

This experiment demonstrates that:

**A model registry's READY status does not guarantee that the model artifact can actually be loaded and served.**

It also demonstrates the importance of separating liveness from readiness checks.

Liveness confirms that the application process is running. Readiness confirms that the application is capable of serving predictions.

### Recovery

The fault was cleared:

```bash
faultline clear corrupt-model
```

FaultLine restored the stable model URI.

Argo Rollouts returned to the stable version 2 ReplicaSet.

The rollout eventually reached:

- Status: Healthy
- Stable model: version 2
- Desired replicas: 4
- Ready replicas: 4
- Available replicas: 4

## 5. Fault event logging

FaultLine maintains two runtime state files:

- `active.json`: records currently active faults.
- `events.jsonl`: records fault injection and clearing events.

The experiments generated the following event sequence:

| Event | Fault | Version |
|---|---|---:|
| Inject | bad-model | 3 |
| Clear | bad-model | 3 |
| Inject | corrupt-model | 4 |
| Clear | corrupt-model | 4 |

Each event includes a timestamp and relevant fault parameters.

This provides a basis for future automated detection-time and recovery-time measurements.

See [ADR-004](adr/004-fault-control-and-event-log.md) and [ADR-005](adr/005-registry-faults-prepared-then-canaried.md).

## 6. Limitations

These experiments validate the fault-injection and recovery workflow, but they do not constitute a complete reliability benchmark.

Known limitations include:

1. The MAE comparison used 100 requests per model. Larger experiments and repeated trials are needed for stronger statistical conclusions.
2. Canary traffic distribution is replica-based and approximate.
3. The bad-model experiment demonstrated degraded quality, but automated quality-based detection has not yet been implemented.
4. The corrupt-model experiment demonstrated readiness-based detection, not a general automated recovery controller.
5. Fault clearing currently initiates recovery through the CLI.
6. Detection-time (TTD) and recovery-time (TTR) have not yet been systematically measured.

## 7. Next steps

The next development milestone is automated reliability benchmarking.

Planned work:

- Record the time of fault injection.
- Detect faults using model-quality and infrastructure signals.
- Record the first successful detection timestamp.
- Measure detection time (TTD).
- Measure recovery time (TTR).
- Compare detection and recovery behavior across different fault types.
- Repeat experiments to evaluate consistency.

## 8. Conclusion

Phase 2 demonstrates that FaultLine can inject ML-specific failures into a Kubernetes-hosted model-serving system, observe their effects, record fault events, and restore the stable deployment.

The two registry experiments demonstrate different reliability challenges:

- A bad model can remain operational while producing substantially worse predictions.
- A corrupt model can be accepted by the registry but fail during application startup.

Together, these experiments establish the foundation for measuring ML-service reliability beyond conventional infrastructure health checks.
