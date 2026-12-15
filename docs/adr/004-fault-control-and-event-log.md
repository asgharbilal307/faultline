# ADR-004: Fault control through a state folder and an append-only event log

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

Phase 4 measures time to detect and time to recover from the moment a fault starts. That
needs one trustworthy record of when each fault was injected and cleared. Faults are also
applied by different actors: traffic faults by the traffic generator, registry and cluster
faults by the CLI itself.

## Decision

- `faultline inject` and `faultline clear` are the only way faults start and stop.
- They write two files in a state folder (default `runs/`, or `FAULTLINE_STATE_DIR`):
  - `active.json`: the faults active now, written atomically (temp file + rename).
  - `events.jsonl`: one JSON line per inject or clear with an ISO timestamp (UTC,
    milliseconds) and a Unix time. Never rewritten, only appended.
- The traffic generator re-reads `active.json` every second and applies traffic faults to
  each outgoing row. Value faults (drift) run before format faults (rename).
- Each fault declares typed parameters with defaults, so a run records exactly what was
  injected (`factor: 0.3`, not the string `"0.3"`).

## Delayed labels

The generator sends each true label to `/feedback` after `label_delay` seconds, with the
model version that answered. The server records `faultline_label_abs_error` per version.
Trusting the client's version is a lab simplification; production systems join a
prediction log with a label store.

Feedback retries are at-least-once. If the server processes feedback but its response is
lost, a retry can record the same label more than once. Idempotency keys are a future
improvement.

## Consequences

- The generator and the CLI must share the state folder, so for now both run on the laptop
  (the generator reaches the cluster through a port-forward). Moving the generator into
  the cluster later means backing `FaultStore` with a ConfigMap; the interface stays the same.
- Up to one second passes between `inject` and the first faulty request. The event log
  records the inject time, so measured detection times include that second; Phase 4 should
  report it as a known offset.
- Updating `active.json` and appending to `events.jsonl` are separate operations. A crash
  between them can leave active state without a corresponding event. This is an accepted
  limitation of the current single-controller lab implementation; a transactional store
  would be needed for stronger consistency.
