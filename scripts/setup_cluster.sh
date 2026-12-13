#!/usr/bin/env bash
# Create the kind cluster and install the platform: metrics-server, Prometheus,
# Grafana, Argo Rollouts and MLflow. Safe to re-run.
source "$(dirname "$0")/common.sh"
require docker kind kubectl helm

if kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  log "cluster $CLUSTER already exists"
else
  log "creating kind cluster $CLUSTER"
  kind create cluster --config "$REPO_ROOT/deploy/kind/kind-config.yaml"
fi

log "adding Helm repositories"
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null
helm repo add metrics-server https://kubernetes-sigs.github.io/metrics-server/ >/dev/null
helm repo update >/dev/null

H="helm --kube-context kind-${CLUSTER} upgrade --install --wait --timeout 10m"
V="$REPO_ROOT/deploy/helm/values"

log "installing metrics-server"
$H metrics-server metrics-server/metrics-server -n kube-system -f "$V/metrics-server.yaml"
log "installing Prometheus"
$H prometheus prometheus-community/prometheus -n monitoring --create-namespace -f "$V/prometheus.yaml"
log "installing Grafana (dashboards from deploy/grafana)"
bash "$REPO_ROOT/scripts/load_dashboards.sh"
$H grafana grafana/grafana -n monitoring -f "$V/grafana.yaml"
log "installing Argo Rollouts"
$H argo-rollouts argo/argo-rollouts -n argo-rollouts --create-namespace -f "$V/argo-rollouts.yaml"

log "building images"
docker build -t "$SERVER_IMAGE" -f "$REPO_ROOT/serving/Dockerfile" "$REPO_ROOT"
docker build -t "$MLFLOW_IMAGE" "$REPO_ROOT/deploy/mlflow"
kind load docker-image --name "$CLUSTER" "$SERVER_IMAGE" "$MLFLOW_IMAGE"

log "deploying MLflow"
kctx apply -k "$REPO_ROOT/deploy/k8s"
kctx -n "$NS" rollout status deployment/mlflow --timeout=5m

log "installed chart versions (pin these in docs/adr once they work)"
helm --kube-context "kind-${CLUSTER}" list -A

log "done. Next: make train"
