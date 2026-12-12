#!/usr/bin/env bash
# Shared settings and helpers. Sourced by the other scripts.
set -euo pipefail

CLUSTER=faultline
NS=faultline
SERVER_IMAGE=faultline/model-server:dev
MLFLOW_IMAGE=faultline/mlflow:dev
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log() { printf '\n==> %s\n' "$*"; }

require() {
  local missing=0
  for tool in "$@"; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      echo "missing tool: $tool (see docs/SETUP.md)" >&2
      missing=1
    fi
  done
  [ "$missing" -eq 0 ] || exit 1
}

kctx() { kubectl --context "kind-${CLUSTER}" "$@"; }
