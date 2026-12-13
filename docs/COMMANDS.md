# Command cheat sheet

```bash
# Configuration and services
cp .env.example .env
docker compose config
docker compose up -d --build postgres mlflow
docker compose ps

# If the Postgres volume predates ops_ro, apply grants and recreate the agent API
docker compose exec postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
docker compose up -d --force-recreate agent_api

# Synthetic and real ingestion
docker compose --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730
docker compose --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500

# dbt
docker compose --profile tools run --rm dbt seed
docker compose --profile tools run --rm dbt run
docker compose --profile tools run --rm dbt test
docker compose --profile tools run --rm dbt docs generate

# Model lifecycle
docker compose run --rm tools python -m ml.train
docker compose run --rm tools python -m ml.promote
docker compose run --rm tools python -m ml.predict_batch
docker compose run --rm tools python -m ml.drift
docker compose run --rm tools python -m ml.simulate_drift

# UI and API services (starts their dependencies, not Airflow)
docker compose up -d --build model_api agent_api ui
# Open http://localhost:8501; Airflow is optional at http://localhost:8085
docker compose up -d --build airflow

# Local LLM
docker compose stop airflow
docker compose exec ollama ollama pull llama3.2:1b

# Agent evaluation / API and quality checks
# Check the specific module help (`python -m agent.evaluate --help`) for supported options.
pytest -q
ruff check .
ruff format --check .

# Stop but preserve volumes; `down -v` deletes database, model artifacts, and Ollama weights.
docker compose down
```
