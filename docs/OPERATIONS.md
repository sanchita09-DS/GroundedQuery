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

On a fresh volume, Postgres runs `docker/postgres-init/01_init.sh` and `02_ops_reader.sh`. They create the `airflow` and `mlflow` metadata databases and schemas, `agent_ro` (read-only on `gold`), and `ops_ro` (read-only on `ops` only). Never grant the agent role access to operational tables or grant the operations role access to market data. If the volume already existed before the ops-reader script was added, apply it idempotently and recreate the agent API:

```bash
docker compose exec postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
docker compose up -d --force-recreate agent_api
```

The agent API receives `READONLY_DATABASE_URL` for `agent_ro` and `OPS_READONLY_DATABASE_URL` for `ops_ro` from Compose. Do not set these to the owner credentials. Changing init scripts does not rerun them automatically on an existing volume. `docker compose down -v` resets the local database **and deletes its data**; make a backup first and use that only for a deliberate clean reset.

## Start all services and train

```bash
docker compose up -d --build model_api agent_api ui
docker compose ps

docker compose run --rm tools python -m ml.train
docker compose run --rm tools python -m ml.promote
docker compose run --rm tools python -m ml.predict_batch
```

Service URLs: Airflow `:8085` by default (`AIRFLOW_HOST_PORT`); MLflow `:5000`; forecast Swagger `:8001/docs`; grounded agent Swagger `:8002/docs`; Streamlit `:8501`. The Airflow local demo login is `admin` / `admin` and must be changed outside the isolated demo environment. Starting the UI and APIs does not start Airflow; start it only when demonstrating orchestration.

The Ask tab's local LLM is optional. The sample `.env` configures `llama3.2:1b`, a 3 GB container memory cap, one parallel request, and a bounded context. After confirming available memory, optionally run:

```bash
docker compose stop airflow
docker compose exec ollama ollama pull llama3.2:1b
```

The UI and forecasting tab can be tested before pulling a model; the agent API health will report the SQL model as unavailable until the model is pulled. On an 8 GB laptop, stop the Ollama container immediately if the machine becomes unresponsive.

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
- **Port conflict:** set `UI_HOST_PORT=8502` for Streamlit or `AIRFLOW_HOST_PORT=8090` for Airflow in `.env`; set `POSTGRES_EXPOSE_PORT=5433` for host Postgres. Other ports can be changed on the left side of their Compose mappings. Container-to-container Postgres still uses `postgres:5432`.
- **System health says operations are not configured:** confirm `OPS_READONLY_DATABASE_URL` is set in `agent_api`, apply `02_ops_reader.sh` on an existing volume, and recreate the service. Confirm `ops_ro` can select from `ops` but not from `gold`.
- **Agent health says database unavailable:** confirm `READONLY_DATABASE_URL` is set in `agent_api` and points to `agent_ro`, then recreate `agent_api`. The `agent_ro` role must be read-only and restricted to `gold`.
- **No model registered/champion missing:** train first, inspect the MLflow UI, and only promote if the holdout/naive-baseline quality gate passes.
- **Ollama returns model not found:** pull the configured model with `docker compose exec ollama ollama pull "$OLLAMA_MODEL"` (PowerShell: use the model value from `.env`); ensure its tag matches `.env`.
- **Memory pressure:** do not start the local LLM until core services work; use smaller/better-supported models only after checking local capacity.
- **Airflow DB/DAG import errors:** inspect `docker compose logs airflow`, verify Postgres health and DAG Python imports, then restart the service.
- **No real API rows:** validate the API key, network access, resource ID, and rate limits; keep `INGEST_MODE=skip` if credentials are unavailable.
