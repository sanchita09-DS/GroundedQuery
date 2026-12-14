# Operations and demo runbook

All commands are from the project root. First run `cp .env.example .env`. Never commit `.env`.

## Bootstrap the lakehouse

```bash
docker compose up -d --build postgres mlflow
docker compose ps
docker compose exec postgres psql -U gq -d grounded -c '\dn'
docker compose --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730
docker compose --profile tools run --rm dbt seed
docker compose --profile tools run --rm dbt run
docker compose --profile tools run --rm dbt test
```

The first database startup runs `docker/postgres-init/01_init.sh` once on an empty volume. It creates the `airflow` and `mlflow` metadata databases, medallion/ops schemas, and `agent_ro`. That role is read-only, has a 10-second statement timeout, and receives access only to `gold`. If you changed the init script after the initial launch, `docker compose down -v` resets the local database **and deletes its data**; make a backup first.

## Start all services and train

```bash
docker compose up -d --build
docker compose ps
# Optional local LLM, one-time model download (several GB)
docker compose exec ollama ollama pull llama3.2:3b

docker compose run --rm tools python -m ml.train
docker compose run --rm tools python -m ml.promote
docker compose run --rm tools python -m ml.predict_batch
```

Service URLs: Airflow `:8085` (host port; set AIRFLOW_HOST_PORT in .env to change); MLflow `:5000`; forecast Swagger `:8001/docs`; grounded agent Swagger `:8002/docs`; Streamlit `:8501`. The Airflow local demo login is `admin` / `admin` and must be changed outside the isolated demo environment.

## Real API ingestion

Set the data.gov.in key in `.env` and `INGEST_MODE=api` before enabling the ingestion task. Run a small manual fetch first:

```bash
docker compose --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500
```

The synthetic backfill is deliberately tagged `_source='synthetic'`. To remove it after genuine history has accumulated, run `DELETE FROM bronze.mandi_prices_raw WHERE _source = 'synthetic';` and rebuild silver/gold/features before retraining. Real observations should be validated before using model outputs operationally.

## Monitoring and recovery demo

```bash
docker compose run --rm tools python -m ml.simulate_drift
# Run the drift checker and inspect its return/log output.
docker compose run --rm tools python -m ml.drift
# Retrain -> gate -> promote only if the gate passes.
docker compose run --rm tools python -m ml.train
docker compose run --rm tools python -m ml.promote
docker compose exec model_api python -c "import requests; print(requests.post('http://localhost:8001/reload').text)"
```

Exact CLI flags depend on the command help output (`python -m ml.drift --help`, etc.). The retraining DAG coordinates drift/error checks and promotion; inspect `ops.drift_log`, `ops.model_promotion_log`, and Airflow task logs. Roll back by moving the MLflow `champion` alias to the last known-good model version and calling the model API reload endpoint.

## Tests and reset

```bash
pytest -q
ruff check .
ruff format --check .
docker compose config
```

For a clean disposable demo database: stop first, then `docker compose down -v`. This removes database, MLflow artifacts, and Ollama model volumes; use `docker compose down` (without `-v`) when preserving state.

## Troubleshooting

- **Init schemas absent:** init runs only on an empty volume. Confirm script permissions/logs. Reset `pgdata` only if you accept deleting all stored data.
- **Port conflict:** set `POSTGRES_EXPOSE_PORT=5433` (or change the relevant port mapping), then connect from host on that port; containers still use `postgres:5432`.
- **No model registered/champion missing:** train first, inspect the MLflow UI, and only promote if the holdout/naive-baseline quality gate passes.
- **Ollama returns model not found:** pull the configured model with `docker compose exec ollama ollama pull llama3.2:3b`; ensure its tag matches `.env`.
- **Memory pressure:** do not start the local LLM until core services work; use smaller/better-supported models only after checking local capacity.
- **Airflow DB/DAG import errors:** inspect `docker compose logs airflow`, verify Postgres health and DAG Python imports, then restart the service.
- **No real API rows:** validate the API key, network access, resource ID, and rate limits; keep `INGEST_MODE=skip` if credentials are unavailable.

## Existing database: enable the System health page (one-time)

Databases created before the `ops_ro` role existed need it added once (data is kept):

```bash
docker compose up -d postgres          # recreates the container with the new OPS_RO_PASSWORD variable and /scripts mount
docker compose exec postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
docker compose up -d agent_api         # picks up READONLY_DATABASE_URL and OPS_READONLY_DATABASE_URL
```

Pipeline, promotion and drift tables fill as those jobs run (`ml.promote`, `ml.drift`, Airflow DAGs). Until then the page shows empty sections, not "not configured".

## Low-memory Windows laptops (4 GB RAM, no Docker)

1. Use `.venv` (**Python 3.11.9**) rather than any Python 3.14 virtualenv.
2. Configure `.env` with `LLM_PROVIDER=groq`, your `GROQ_API_KEY`, `POSTGRES_HOST=localhost`, `MLFLOW_TRACKING_URI=http://127.0.0.1:5000`, `AGENT_API_URL=http://127.0.0.1:8002`, `MODEL_API_URL=http://127.0.0.1:8001`, and `LOW_MEMORY_MODE=1`.
3. Run `.\scripts\setup_local.ps1` to initialize local PostgreSQL schemas/roles (`grounded`, `mlflow`, `agent_ro`, `ops_ro`), load synthetic data, run `dbt seed/run/test`, train/promote the champion model, generate batch forecasts, and check drift.
4. Run `.\scripts\run_local.ps1` to launch MLflow (`:5000`), Model API (`:8001`), Agent API (`:8002`), and Streamlit (`:8501`) with single-worker, minimal DB pool settings—without Airflow or local Ollama. Stop them with `.\scripts\stop_local.ps1`.

## Low-memory laptops (8 GB, Docker)

Set `OLLAMA_MODEL=llama3.2:1b` (about 1.3 GB) in `.env`, pull it with `docker compose exec ollama ollama pull llama3.2:1b`, and run `docker compose up -d agent_api`. Stop Airflow while demonstrating the agent: `docker compose stop airflow`. If the machine still struggles, switch `LLM_PROVIDER=groq` in `.env` and stop the `ollama` container.
