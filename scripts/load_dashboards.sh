#!/usr/bin/env bash
# Put every deploy/grafana/*.json into the ConfigMap that Grafana reads dashboards from.
# Grafana picks up changes within about a minute; no restart needed.
source "$(dirname "$0")/common.sh"
require kubectl

kctx create namespace monitoring --dry-run=client -o yaml | kctx apply -f - >/dev/null
kctx -n monitoring create configmap grafana-dashboards-faultline \
  --from-file="$REPO_ROOT/deploy/grafana" --dry-run=client -o yaml | kctx apply -f -
