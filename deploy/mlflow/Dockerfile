# MLflow tracking server + model registry for the local cluster.
# Built locally (not pulled) so the server version matches the client in pyproject.toml.
FROM python:3.12-slim

ARG MLFLOW_VERSION=3.18.1
ENV PIP_NO_CACHE_DIR=1 \
    MLFLOW_DISABLE_AGENT_HINT=1 \
    MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false
RUN pip install "mlflow==${MLFLOW_VERSION}" && useradd --create-home --uid 10001 mlflow \
    && mkdir -p /mlflow && chown mlflow /mlflow

USER mlflow
EXPOSE 5000
# --allowed-hosts needs the ":*" port wildcard, otherwise MLflow answers 403 to
# requests that use the in-cluster service names.
CMD ["mlflow", "server", \
     "--backend-store-uri", "sqlite:////mlflow/mlflow.db", \
     "--serve-artifacts", "--artifacts-destination", "/mlflow/artifacts", \
     "--host", "0.0.0.0", "--port", "5000", "--workers", "1", \
     "--allowed-hosts", "mlflow:*,mlflow.faultline:*,mlflow.faultline.svc:*,mlflow.faultline.svc.cluster.local:*,localhost:*,127.0.0.1:*"]
