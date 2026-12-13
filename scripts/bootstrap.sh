#!/usr/bin/env bash
# First-time setup for Linux, macOS, Git Bash, and WSL. Run from the repository root.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

command -v docker >/dev/null || { echo "Docker is required. Install Docker Engine/Desktop and Compose v2." >&2; exit 1; }
docker compose version >/dev/null
if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example; update local passwords and optionally DATA_GOV_API_KEY."
fi

step() { printf '\n== %s\n' "$1"; }
step "Validate Compose configuration"
docker compose config >/dev/null

step "Start PostgreSQL and MLflow"
docker compose up -d --build postgres mlflow
docker compose exec -T postgres bash -c 'for attempt in $(seq 1 60); do pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" && exit 0; sleep 2; done; echo "PostgreSQL did not become ready" >&2; exit 1'
docker compose exec -T postgres bash /docker-entrypoint-initdb.d/01_init.sh
docker compose exec -T postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh

step "Load synthetic mandi history"
docker compose --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730
if grep -Eq '^DATA_GOV_API_KEY=(PASTE_YOUR_KEY_HERE)?$' .env; then
  echo "No data.gov.in API key configured; skipping live API ingestion."
else
  echo "Trying a small live Agmarknet sample..."
  docker compose --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500 || \
    echo "Live API call failed; continuing with synthetic data."
fi

step "Build silver and gold tables and run dbt tests"
docker compose --profile tools run --rm dbt seed
docker compose --profile tools run --rm dbt run
docker compose --profile tools run --rm dbt test

step "Train, quality-gate, and create batch forecasts"
docker compose --profile tools run --rm tools python -m ml.train
docker compose --profile tools run --rm tools python -m ml.promote
docker compose --profile tools run --rm tools python -m ml.predict_batch

step "Build/start the UI and API services (Airflow remains stopped)"
docker compose up -d --build model_api agent_api ui

step "Run UI, agent/ops-role, and forecast smoke checks"
docker compose --profile tools run --rm \
  -e UI_URL=http://ui:8501 \
  -e AGENT_API_URL=http://agent_api:8002 \
  -e MODEL_API_URL=http://model_api:8001 \
  tools python scripts/smoke_check.py

docker compose logs --tail=80 ui
step "Bootstrap complete"
printf 'UI        http://localhost:8501\nAirflow   http://localhost:8085 (local demo login admin/admin; not started)\nMLflow    http://localhost:5000\nModel API http://localhost:8001/docs\nAgent API http://localhost:8002/docs\n'
printf '\nAirflow is not started by this bootstrap; run: docker compose up -d airflow\n'
printf 'Optional local LLM: stop Airflow, then run: docker compose exec ollama ollama pull llama3.2:1b\n'
