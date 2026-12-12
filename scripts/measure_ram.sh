#!/usr/bin/env bash
# Record real memory use of the cluster and each component (week-1 task).
# Writes reports/ram-<timestamp>.md. Let the stack idle a few minutes first.
source "$(dirname "$0")/common.sh"
require docker kubectl

out="$REPO_ROOT/reports/ram-$(date +%Y%m%d-%H%M).md"
{
  echo "# FaultLine memory baseline, $(date '+%Y-%m-%d %H:%M')"
  echo
  echo "## Whole kind node (Docker container)"
  echo '```'
  docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' "${CLUSTER}-control-plane"
  echo '```'
  echo
  echo "## Pods, sorted by memory"
  echo '```'
  kctx top pods -A --sort-by=memory
  echo '```'
  echo
  echo "## Host"
  echo '```'
  free -h 2>/dev/null || echo "free not available"
  echo '```'
} > "$out"
cat "$out"
echo "saved to $out"
