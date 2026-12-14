# Command cheat sheet

```bash
# Configuration and services
cp .env.example .env
docker compose config
docker compose up -d --build postgres mlflow
docker compose ps
docker compose logs -f airflow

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

# Local LLM
docker compose exec ollama ollama pull llama3.2:3b

# Agent evaluation / API and quality checks
# Check the specific module help (`python -m agent.evaluate --help`) for supported options.
pytest -q
ruff check .
ruff format --check .

# Stop but preserve volumes; `down -v` deletes database, model artifacts, and Ollama weights.
docker compose down
```
