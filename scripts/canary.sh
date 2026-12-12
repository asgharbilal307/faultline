#!/usr/bin/env bash
# Start a canary release of a registered model version.
# Usage: scripts/canary.sh <version>      e.g. scripts/canary.sh 2
# Then:  kubectl argo rollouts promote model-server -n faultline   (or: make promote)
#        kubectl argo rollouts abort   model-server -n faultline   (roll back)
source "$(dirname "$0")/common.sh"
require kubectl

version="${1:?usage: scripts/canary.sh <model version>}"
[[ "$version" =~ ^[0-9]+$ ]] || { echo "version must be a number" >&2; exit 1; }

log "canary: models:/bike-demand/$version"
kctx -n "$NS" patch rollout model-server --type json -p \
  "[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/env/0/value\",\"value\":\"models:/bike-demand/$version\"}]"

if command -v kubectl-argo-rollouts >/dev/null 2>&1; then
  kubectl argo rollouts --context "kind-${CLUSTER}" -n "$NS" get rollout model-server
else
  echo "tip: install the kubectl argo rollouts plugin to watch and promote (docs/SETUP.md)"
fi
