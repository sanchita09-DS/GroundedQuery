#!/usr/bin/env bash
# First-time setup for Linux, macOS, Git Bash, and WSL. Run from the repository root.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

command -v docker >/dev/null || { echo "Docker is required. Install Docker Engine/Desktop and Compose v2." >&2; exit 1; }
docker compose version >/dev/null
if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example; update passwords and optionally DATA_GOV_API_KEY."
fi

step() { printf '\n== %s\n' "$1"; }
step "Start PostgreSQL and MLflow"
docker compose up -d --build postgres mlflow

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

step "Build/start the application services"
docker compose up -d --build

step "Download configured local Ollama model"
model="$(grep -E '^OLLAMA_MODEL=' .env | tail -1 | cut -d= -f2- | tr -d '\r')"
model="${model:-llama3.2:3b}"
docker compose exec -T ollama ollama pull "$model"

step "Bootstrap complete"
printf 'UI        http://localhost:8501\nAirflow   http://localhost:8085 (local demo login admin/admin)\nMLflow    http://localhost:5000\nModel API http://localhost:8001/docs\nAgent API http://localhost:8002/docs\n'
