#!/usr/bin/env bash
# Run a training Job in the cluster; it registers a new version of bike-demand in MLflow.
# Usage: scripts/train.sh [extra faultline-train args...]
#   scripts/train.sh                     # default hyperparameters
#   scripts/train.sh --max-iter 50       # a deliberately weaker model, useful for canary tests
source "$(dirname "$0")/common.sh"
require kubectl

job="train-$(date +%Y%m%d-%H%M%S)"
args=""
for a in "$@"; do args+="\"$a\", "; done
args="${args%, }"

log "starting Job $job ${*:+with: $*}"
sed -e "s|__JOB_NAME__|$job|" -e "s|__TRAIN_ARGS__|$args|" \
  "$REPO_ROOT/deploy/k8s/jobs/train-job.yaml" | kctx apply -f -

if ! kctx -n "$NS" wait --for=condition=complete "job/$job" --timeout=10m; then
  kctx -n "$NS" logs "job/$job" --tail=50 || true
  echo "training job failed" >&2
  exit 1
fi
kctx -n "$NS" logs "job/$job" | tail -n 20
