# GroundedQuery + MLOps

A local, end-to-end data engineering and MLOps demonstration: an Agmarknet mandi-price medallion lakehouse, weekly price forecasting, a model lifecycle with quality gates and monitoring, and a grounded natural-language-to-SQL assistant.

**Student project:** Sanchita S R · USN 1AT24CD067 · B.E. CSE (Data Science)  
**Course:** Data Engineering & MLOps (BDEMH515A), Semester V, Atria Institute of Technology (VTU)

> **Dataset transparency:** data.gov.in exposes the current daily mandi-price resource; it does not provide two years of history through this endpoint. The project therefore starts with a labelled synthetic history (`_source='synthetic'`) and can append daily real snapshots after a free API key is configured. Treat model metrics as engineering-demo results, not as validated market advice. Replace the sample results/placeholders in the report with actual measurements from your run.

## What the project contains

- **Data engineering:** append-only raw `bronze.mandi_prices_raw`, typed/cleaned silver models, tested gold marts and a leakage-aware weekly feature table; PostgreSQL 16, dbt Core, Python ingestion.
- **Orchestration:** Airflow daily ingestion/transform/forecast DAG and monitoring/retraining DAG, with retries and operational logs.
- **MLOps:** three scikit-learn regressors, chronological holdout evaluation, MLflow tracking and registry, candidate/champion aliases, an explicit promotion gate, batch forecasts, FastAPI online prediction, drift and delayed ground-truth monitoring.
- **Grounded analytics agent:** local Ollama LLM, schema/value grounding, parsed SQL validation, a database-enforced read-only role with access to `gold` only, bounded execution, answer checks, audit log, evaluation and red-team harness.
- **Delivery:** Streamlit ask/forecast/health UI, Docker Compose, pytest, Ruff, GitHub Actions, architecture, governance, risk, report and assignment drafts.

See [the architecture](docs/ARCHITECTURE.md), [operations guide](docs/OPERATIONS.md), [risk register](docs/RISK_REGISTER.md), [governance](docs/GOVERNANCE.md), [report template](docs/REPORT_TEMPLATE.md), and [assignment drafts](docs/ASSIGNMENTS.md).

## Prerequisites

Docker Engine with the Compose plugin, Git, and a terminal. The UI/API and database pipeline can run without downloading a local LLM. Ollama is optional for the Ask tab and can consume several GB of RAM; the sample configuration uses a small 1B model and limits its container memory. On an 8 GB laptop, leave Airflow stopped while testing Ollama. A `data.gov.in` API key is optional; synthetic data is enough to demonstrate the pipeline.

## Quick start

Run commands from the repository root. In PowerShell, use `Copy-Item .env.example .env` instead of `cp`.

```bash
cp .env.example .env
# Local demo only: use simple alphanumeric passwords in .env because Compose builds database URLs.
# Keep INGEST_MODE=skip until a data.gov.in key is configured.
docker compose config
docker compose up -d --build postgres mlflow
# Wait until PostgreSQL is healthy; first startup creates the schemas and read-only roles.
docker compose ps

docker compose --profile tools run --rm tools python -m ingestion.synthetic_backfill --days 730
docker compose --profile tools run --rm dbt seed
docker compose --profile tools run --rm dbt run
docker compose --profile tools run --rm dbt test

docker compose --profile tools run --rm tools python -m ml.train
docker compose --profile tools run --rm tools python -m ml.promote
docker compose --profile tools run --rm tools python -m ml.predict_batch

# Start only the UI and the services it needs; this does not start Airflow.
docker compose up -d --build model_api agent_api ui
docker compose --profile tools run --rm \
  -e UI_URL=http://ui:8501 \
  -e AGENT_API_URL=http://agent_api:8002 \
  -e MODEL_API_URL=http://model_api:8001 \
  tools python scripts/smoke_check.py
```

Open the UI at <http://localhost:8501>. The forecast tab is ready after training and promotion. The agent health should show `database: ok`; it will show the local SQL model as unavailable until you optionally pull the model configured in `.env`. MLflow is at <http://localhost:5000>, the prediction API at <http://localhost:8001/docs>, and the agent API at <http://localhost:8002/docs>. These credentials and passwords are for an isolated local demo only—not for a public deployment.

If port 8501 is already occupied, set `UI_HOST_PORT=8502` in `.env`, recreate the UI with `docker compose up -d --force-recreate ui`, and open <http://localhost:8502>.

The smoke-check script verifies that Streamlit answers, the agent reaches PostgreSQL, the `ops_ro` queries work, and the forecast API returns an actual forecast. Run it after initial setup and after changing services; all four lines must print `PASS`.

If this is an existing Postgres volume created before the ops-reader change, apply the idempotent role script once, then recreate the agent API:

```bash
docker compose exec postgres bash /docker-entrypoint-initdb.d/02_ops_reader.sh
docker compose up -d --force-recreate agent_api
```

### Optional local LLM and Airflow

When enough memory is available, download the small configured Ollama model. On an 8 GB machine, stop Airflow first and stop Ollama immediately if the system becomes unresponsive.

```bash
docker compose stop airflow
docker compose exec ollama ollama pull llama3.2:1b
```

Start Airflow only when you want to demonstrate orchestration. It is exposed on host port 8085 by default; change `AIRFLOW_HOST_PORT` in `.env` if that port is occupied.

```bash
docker compose up -d --build airflow
```

Airflow is at <http://localhost:8085> (local demo login `admin` / `admin`).

### Configure real daily ingestion (optional)

Register at <https://data.gov.in>, add the key to `.env` as `DATA_GOV_API_KEY`, and set `INGEST_MODE=api`. The default resource ID is the Agmarknet daily-price resource. Test manually:

```bash
docker compose --profile tools run --rm tools python -m ingestion.fetch_agmarknet --max 500
```

Use `INGEST_MODE=skip` when no API key is available. Do not commit `.env`; it is ignored by Git. Real historical prices can later be loaded into the raw bronze format.

## Development and checks

```bash
python -m pip install -r requirements.txt -r requirements-dbt.txt
pytest
ruff check .
ruff format --check .
```

Local Python commands need a reachable PostgreSQL, and you may need `POSTGRES_HOST=localhost` in your shell. The DB-independent tests should run without Docker; integration tests require their corresponding services. The GitHub Actions workflow runs lint/tests and includes data/model quality checks where its dependencies are available.

To inspect transformations and lineage:

```bash
docker compose --profile tools run --rm dbt docs generate
docker compose --profile tools run --rm dbt docs serve --host 0.0.0.0 --port 8081
```

## Fresh-clone acceptance checklist

1. Copy `.env.example` to `.env`; do not commit it.
2. `docker compose config` succeeds.
3. `docker compose up -d --build postgres mlflow` reaches healthy Postgres and creates `bronze`, `silver`, `gold`, and `ops` schemas.
4. Load synthetic history; run `dbt seed`, `dbt run`, and `dbt test` successfully.
5. Train all candidate estimators and view their parameters/metrics/artifacts in MLflow.
6. Quality gate records a promotion decision; batch predictions are written to the forecast table and prediction log.
7. Model API health/predict endpoints respond; drift check and simulated-shock/retrain loop are demonstrable.
8. Agent validator tests block write statements and access outside allowed gold tables; UI has ask, forecast, and health views.
9. `pytest`, `ruff check .`, and CI are green. Save screenshots and real measured outputs in your final academic report.

## Repository map

```text
docker-compose.yml       all local services
docker/                  app, MLflow, Airflow, dbt images; PostgreSQL init
common/                  shared owner/read-only DB engines and ops audit tables
ingestion/               raw append-only loader, API fetcher, synthetic backfill
dbt_project/             typed/cleaned silver and marts/features in gold
airflow/dags/            daily pipeline and monitoring/retraining
ml/                      training, promotion, batch predictions, drift
serving/                 FastAPI forecast service
agent/                   schema grounding, SQL guardrails, LLM and API
ui/                      Streamlit front end
tests/                   unit and integration tests
.github/workflows/       continuous integration
docs/                     architecture, runbook, governance, academic handoff
```

## Limitations and responsible use

This project is educational. Forecasts are advisory only; synthetic history is not a substitute for market data. The free local LLM has limited capacity and must not be trusted with SQL execution. Defense in depth is required and implemented at the parser, API and database-role layers. No personal data is intended to be collected. Do not expose these demo services to the public internet without authentication, TLS, secret management, access control, rate limits, and security review.
