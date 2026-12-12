# One image for both training jobs and the model server, so the scikit-learn
# version that writes a model is always the version that reads it (ADR-003).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MLFLOW_DISABLE_AGENT_HINT=1

WORKDIR /app
COPY pyproject.toml README.md ./
COPY faultline ./faultline
RUN pip install . \
    && useradd --create-home --uid 10001 app

USER app
EXPOSE 8080
# Override the command for training jobs: ["faultline", "train", ...]
CMD ["uvicorn", "faultline.serving.app:app", "--host", "0.0.0.0", "--port", "8080"]
