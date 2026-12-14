FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    HOME=/home/appuser

WORKDIR /app

RUN groupadd --system appuser && useradd --system --gid appuser --create-home appuser

COPY requirements.txt requirements-aws.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-aws.txt

COPY common ./common
COPY agent ./agent
COPY serving ./serving
COPY ml ./ml
COPY ingestion ./ingestion
COPY ui ./ui
COPY scripts ./scripts

RUN mkdir -p /app/reports /tmp/groundedquery && chown -R appuser:appuser /app /tmp/groundedquery

USER appuser

# Default command runs Agent API; ECS task definitions override command per service.
CMD ["uvicorn", "agent.app:app", "--host", "0.0.0.0", "--port", "8002"]
