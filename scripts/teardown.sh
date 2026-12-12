#!/usr/bin/env bash
# Delete the kind cluster and everything in it (MLflow data included).
source "$(dirname "$0")/common.sh"
require kind
kind delete cluster --name "$CLUSTER"
