.PHONY: help dev test lint cluster train deploy canary promote abort status dashboards ram ui down

help:            ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

dev:             ## install the package and dev tools into the active virtualenv
	pip install -e ".[dev]"

test:            ## run unit tests
	pytest -q

lint:            ## ruff lint + format check
	ruff check . && ruff format --check .

cluster:         ## create kind cluster, install Prometheus, Grafana, Argo Rollouts, MLflow
	bash scripts/setup_cluster.sh

train:           ## train in the cluster and register a model version (ARGS="--max-iter 50")
	bash scripts/train.sh $(ARGS)

deploy:          ## deploy the model server Rollout (needs version 1 registered)
	bash scripts/deploy.sh

canary:          ## start a canary release: make canary V=2
	bash scripts/canary.sh $(V)

promote:         ## promote the paused canary
	kubectl argo rollouts --context kind-faultline -n faultline promote model-server

abort:           ## abort the canary and return to the stable version
	kubectl argo rollouts --context kind-faultline -n faultline abort model-server

status:          ## show rollout status
	kubectl argo rollouts --context kind-faultline -n faultline get rollout model-server

dashboards:      ## reload Grafana dashboards from deploy/grafana/*.json
	bash scripts/load_dashboards.sh

ram:             ## record memory use into reports/
	bash scripts/measure_ram.sh

ui:              ## print port-forward commands for the web UIs
	@echo "MLflow:        kubectl --context kind-faultline -n faultline port-forward svc/mlflow 5000:5000"
	@echo "Model server:  kubectl --context kind-faultline -n faultline port-forward svc/model-server 8080:80"
	@echo "Prometheus:    kubectl --context kind-faultline -n monitoring port-forward svc/prometheus-server 9090:80"
	@echo "Grafana:       kubectl --context kind-faultline -n monitoring port-forward svc/grafana 3000:80   (admin / faultline)"
	@echo "Argo Rollouts: kubectl --context kind-faultline -n argo-rollouts port-forward svc/argo-rollouts-dashboard 3100:3100"

down:            ## delete the cluster
	bash scripts/teardown.sh
