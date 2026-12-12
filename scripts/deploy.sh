#!/usr/bin/env bash
# Deploy the model server Rollout (needs bike-demand version 1 registered: make train).
source "$(dirname "$0")/common.sh"
require kubectl

log "deploying model server"
kctx apply -f "$REPO_ROOT/deploy/k8s/model-server.yaml"
for _ in $(seq 1 60); do
  ready=$(kctx -n "$NS" get rollout model-server -o jsonpath='{.status.readyReplicas}' 2>/dev/null || true)
  [ "${ready:-0}" -ge 4 ] && break
  sleep 5
done
kctx -n "$NS" get pods -l app=model-server
