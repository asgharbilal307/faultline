#!/usr/bin/env bash
# Build the model-server image, train a synthetic model inside it, serve it, and
# check /health/ready, /predict and /metrics. Used by CI; also works locally.
set -euo pipefail
IMAGE="${IMAGE:-faultline/model-server:dev}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

docker build -t "$IMAGE" -f "$ROOT/serving/Dockerfile" "$ROOT"
cid=$(docker run -d -p 18080:8080 -e MODEL_URI=/tmp/model.joblib "$IMAGE" sh -c \
  "faultline train --synthetic --max-iter 50 --out /tmp/model.joblib && \
   exec uvicorn faultline.serving.app:app --host 0.0.0.0 --port 8080")
trap 'docker logs "$cid" | tail -n 30; docker rm -f "$cid" >/dev/null' EXIT

for _ in $(seq 1 60); do
  curl -fs localhost:18080/health/ready >/dev/null 2>&1 && break
  sleep 2
done
curl -fs localhost:18080/health/ready
echo
curl -fs -X POST localhost:18080/predict -H 'content-type: application/json' -d '{"instances":[{
  "season":3,"yr":1,"mnth":7,"hr":8,"holiday":0,"weekday":2,"workingday":1,
  "weathersit":1,"temp":0.7,"atemp":0.65,"hum":0.5,"windspeed":0.2}]}'
echo
curl -fs localhost:18080/metrics | grep -q 'faultline_requests_total{model_version="model",status="ok"} 1.0'
echo "smoke test passed"
