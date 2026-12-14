# GroundedQuery â€” End-to-End MLOps, Price Forecasting & Governed Text-to-SQL Platform

An end-to-end Data Engineering, MLOps, and Cloud-LLM Text-to-SQL analytics platform for Indian agricultural market (**mandi**) prices. It pairs a medallion PostgreSQL + dbt lakehouse with leakage-safe scikit-learn weekly price forecasting, MLflow model lifecycle governance, drift monitoring, a security-hardened natural-language-to-SQL agent (Groq Cloud API or optional local Ollama), a Streamlit UI, and production AWS ECS Fargate deployment templates.

**Student project:** Sanchita S R Â· USN `1AT24CD067` Â· B.E. CSE (Data Science)
**Course:** Data Engineering & MLOps (`BDEMH515A`), Semester V, Atria Institute of Technology (VTU)

> **Dataset transparency:** `data.gov.in` exposes current daily mandi snapshots rather than multi-year historical series. GroundedQuery starts with a deterministic, labelled synthetic backfill (`_source='synthetic'`) and supports appending real daily snapshots when a `DATA_GOV_API_KEY` is configured. All model outputs are advisory engineering demonstrations, not trading advice.

---

## 1. Project Overview

GroundedQuery solves two practical problems on curated market-price data:
1. **Weekly Price Forecasting (MLOps):** Forecast next week's average modal price (`â‚¹/quintal`) per state and commodity while preventing training-serving skew, tracking experiments in MLflow, gating promotion against a naive persistence baseline, and monitoring feature/accuracy drift.
2. **Governed Analytics Q&A (Text-to-SQL Agent):** Let non-technical users ask plain-English questions while enforcing strict SQL securityâ€”no destructive queries, no unauthorized schema access, and no hallucinated numbers.

---

## 2. Architecture

```mermaid
flowchart LR
    API[data.gov.in / Synthetic Backfill] --> ING[Python Ingestion]
    ING --> BR[(PostgreSQL bronze)]
    BR --> DBT[dbt Core Transformations & Tests]
    DBT --> SI[(PostgreSQL silver)]
    SI --> GO[(PostgreSQL gold & ML features)]
    GO --> TR[ml.train: Ridge / RF / HistGB]
    TR --> MF[MLflow Tracking & Registry]
    MF -->|champion alias| MAPI[FastAPI Model API :8001]
    GO --> MAPI
    GO -->|agent_ro SELECT only| AAPI[FastAPI Agent API :8002]
    LLM[Groq Cloud API / Ollama] <--> AAPI
    MAPI --> UI[Streamlit Dashboard :8501]
    AAPI --> UI
    GO --> DRIFT[ml.drift: Evidently + Realised MAE]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for both the local architecture and AWS production diagram.

---

## 3. Technology Stack

| Layer | Technology |
|---|---|
| Storage / Warehouse | PostgreSQL 16/17 (`bronze`, `silver`, `gold`, `ops`, `mlflow`) |
| Ingestion | Python (`requests`, `pandas`, `sqlalchemy`, `psycopg2-binary`) |
| Transformations & Data Quality | dbt Core (`dbt-core`, `dbt-postgres`), `seeds/state_aliases.csv`, custom SQL tests |
| ML & Experiment Tracking | `scikit-learn` (Ridge, RandomForest, HistGradientBoosting), MLflow 2.14 Registry |
| Drift & Delayed Feedback | Evidently 0.4 (`wasserstein`) + SciPy fallback + `ops.predictions_log` MAE join |
| Serving & APIs | FastAPI + Uvicorn (`serving/app.py` on `:8001`, `agent/app.py` on `:8002`) |
| LLM Providers | Groq Cloud OpenAI-compatible API (low-RAM default) or optional local Ollama |
| SQL Guardrails | `sqlglot` PostgreSQL AST parser + `agent_ro` database role + numeric grounding check |
| Frontend | Streamlit (`ui/streamlit_app.py` on `:8501`) |
| Orchestration (Docker/Linux) | Apache Airflow (`airflow/dags/pipeline_dag.py`, `retrain_dag.py`) |
| Quality & CI | `pytest`, `ruff`, GitHub Actions (`.github/workflows/ci.yml`) |
| Cloud Deployment | AWS ECR, ECS Fargate, private RDS PostgreSQL, S3, Secrets Manager, CloudWatch, ALB |

---

## 4. Data Pipeline & MLOps Component Explanations

### Medallion Data Pipeline
1. **Ingestion (`ingestion/synthetic_backfill.py`, `ingestion/fetch_agmarknet.py`, `ingestion/bronze.py`):** Appends raw text rows into `bronze.mandi_prices_raw` tagged with `_source`, `_batch_id`, and `_ingested_at`.
2. **Silver (`dbt_project/models/silver/silver_mandi_prices.sql`):** Cleans date formats, trims/parses numeric prices, maps dirty state spellings (`KARNATAKA`, `Tamilnadu`) via `state_aliases.csv`, and deduplicates per `(arrival_date, state, market, commodity, variety, grade)`.
3. **Gold Marts (`dbt_project/models/gold/`):**
   - `gold_monthly_prices`: Monthly averages, MoM % change, and `is_complete_month`.
   - `gold_weekly_prices`: Monday-start weekly averages and `is_complete_week`.
   - `gold_price_movers`: Ranked risers and fallers for the latest complete month.
   - `gold_ml_features`: Continuous weekly spine with lags (`price_lag1..4`), rolling stats (`roll4_mean`, `roll4_std`), `pct_change_1w`, calendar features, and `target_next_week`.

### MLOps Component Summary
- **Training (`ml/train.py`):** Uses `temporal_split()` (chronological holdout, zero shuffling) on `gold.gold_ml_features`. Trains Ridge, Random Forest, and HistGradientBoosting; logs params, metrics, input signatures, reference features, Git SHA, and SHA-256 data fingerprint to MLflow; tags the lowest-MAE model as `@candidate`.
- **Quality Gate & Promotion (`ml/promote.py`):** Evaluates `@candidate` on the recent holdout. Promotes to `@champion` **only** if it beats the naive persistence baseline (`price_t`), stays below `MAX_MAPE` (`0.20`), and beats or equals the current `@champion`. Records every decision in `ops.model_promotion_log`.
- **Batch & Online Serving (`ml/predict_batch.py`, `serving/app.py`):** Both consume the `@champion` model and shared `prepare_X()` contract from `gold.gold_ml_features`â€”eliminating training-serving skew. Batch predictions update `gold.price_forecasts` and append to `ops.predictions_log`.
- **Drift & Delayed Ground Truth (`ml/drift.py`):** Compares recent features against the MLflow training reference artifact via Wasserstein distance, and joins `ops.predictions_log` against realised complete weekly prices in `gold.gold_weekly_prices` to compute realised MAE.

---

## 5. Text-to-SQL Agent Workflow & SQL Security

```text
Question -> Schema & Live Value Grounding -> LLM (Groq/Ollama) -> sqlglot AST Validator
         -> Read-Only DB Execution (agent_ro, gold-only, 10s timeout, LIMIT 200)
         -> LLM Answer Draft -> Numeric Grounding Check -> Verified Answer + JSONL Audit Log
```

### Multi-Layer SQL Security Controls
1. **Curated Allowlist (`agent/schema_context.py`):** Only 4 tables (`gold_monthly_prices`, `gold_weekly_prices`, `gold_price_movers`, `price_forecasts`) are exposed. `bronze`, `silver`, `ops`, `pg_catalog`, and `gold_ml_features` are excluded.
2. **AST Validation (`agent/validator.py`):** Uses `sqlglot` (`read="postgres"`) to allow exactly one `SELECT` / `UNION` / `INTERSECT` / `EXCEPT` statement; rejects DDL/DML/locking/`INTO`/`FETCH`, non-`gold` schemas, catalog references, system expressions (`current_user`, `current_database`), and unapproved functions (`pg_sleep`, `pg_read_file`, `dblink`, etc.); qualifies tables with `gold.` and clamps `LIMIT` to `200`.
3. **Database Role Isolation (`scripts/init_db.py`, `docker/postgres-init/01_init.sh`):** Executes as `agent_ro`, which has `SELECT` **only** on `gold`, `default_transaction_read_only = on`, and `statement_timeout = '10s'`.
4. **Transaction & Timeout Defense (`agent/db.py`):** Explicitly runs `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout = '10000ms'` per query.
5. **Answer Number Grounding (`agent/agent.py`):** `numbers_grounded()` verifies every number in the final answer exists in the question or SQL result rows; otherwise a deterministic row summary is returned.
6. **Audit & Auth (`agent/audit.py`, `agent/app.py`):** Logs SHA-256 hashes of questions/SQL and outcomes (never raw secrets or full rows) to JSONL, and enforces Bearer token authentication when `AGENT_API_TOKEN` is set.

---

## 6. Local Setup on Windows (Low-RAM 4 GB Mode â€” No Docker Required)

> **Important:** `pyproject.toml` requires **Python 3.11** (`>=3.11,<3.12`). On this machine, use `.venv` (Python 3.11.9). Do not use `.venv-1` if it points to Python 3.14.

### Prerequisites
- Python **3.11.9** (`.venv`)
- PostgreSQL **16 or 17** running locally on `localhost:5432`
- Free **Groq API Key** from <https://console.groq.com> (avoids running multi-GB local Ollama models on 4 GB RAM)

### Configure Groq in `.env`
Copy `.env.example` to `.env` (never commit `.env`) and set:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL=llama-3.3-70b-versatile
POSTGRES_HOST=localhost
MLFLOW_TRACKING_URI=http://127.0.0.1:5000
AGENT_API_URL=http://127.0.0.1:8002
MODEL_API_URL=http://127.0.0.1:8001
LOW_MEMORY_MODE=1
```

*(To use a local Ollama model on a higher-RAM machine instead, set `LLM_PROVIDER=ollama`, `OLLAMA_URL=http://localhost:11434`, and `OLLAMA_MODEL=llama3.2:3b`.)*

### Bootstrap & Run Locally (PowerShell)

```powershell
# 1. Initialize DB schemas/roles, load synthetic history, run dbt, train & promote champion model
.\scripts\setup_local.ps1

# 2. Start MLflow (:5000), Model API (:8001), Agent API (:8002), and Streamlit UI (:8501)
.\scripts\run_local.ps1

# 3. Stop all local services when done
.\scripts\stop_local.ps1
```

Airflow is intentionally skipped in Windows low-RAM mode because `apache-airflow` does not run natively on Windows and is unnecessary for local API/UI demonstrations. Full Docker Compose support remains available via `docker-compose.yml` and `scripts/bootstrap.ps1`.

---

## 7. API Endpoints

| Service | Method & Path | Purpose |
|---|---|---|
| Agent API (`:8002`) | `GET /health` | Database & LLM provider (`groq`/`ollama`) connectivity |
| Agent API (`:8002`) | `POST /ask` | Grounded Text-to-SQL query (`{"question": "..."}`) |
| Agent API (`:8002`) | `GET /audit?limit=20` | Recent sanitized JSONL audit events |
| Agent API (`:8002`) | `GET /operations` | Pipeline, promotion, and drift snapshot via `ops_ro` |
| Model API (`:8001`) | `GET /health` | Model readiness and loaded champion version |
| Model API (`:8001`) | `GET /model-info` | Active MLflow registry champion metadata |
| Model API (`:8001`) | `POST /predict` | Next-week forecast (`{"state": "...", "commodity": "..."}`) |
| Model API (`:8001`) | `POST /reload` | Reload `@champion` model from MLflow without restart |

---

## 8. Testing & Quality Checks

```powershell
# Activate or call Python 3.11 venv directly
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .

# Run dbt tests (inside dbt_project with PostgreSQL running)
cd dbt_project
..\.venv\Scripts\dbt.exe test --profiles-dir .
```

---

## 9. AWS Architecture & Deployment Instructions

Production AWS deployment templates live in [deploy/aws/cloudformation.yaml](deploy/aws/cloudformation.yaml), `deploy/aws/ecs/`, `docker/Dockerfile.prod.*`, and [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md):
- **Amazon ECR:** Separate images for `groundedquery-app`, `groundedquery-mlflow`, and `groundedquery-dbt`.
- **Amazon ECS Fargate:** Separate services for Streamlit UI, Agent API, Model API, and MLflow, plus one-off tasks for ingestion/training/dbt.
- **Amazon RDS PostgreSQL:** Encrypted, `PubliclyAccessible: false`, in isolated private subnets (accessible only from ECS tasks).
- **Amazon S3:** Persistent, encrypted artifact storage for MLflow models and reference datasets.
- **AWS Secrets Manager & IAM:** Least-privilege roles injecting `GROQ_API_KEY`, `AGENT_API_TOKEN`, and DB passwords at runtime.
- **ALB & CloudWatch:** Public ALB routing to Streamlit UI, internal Cloud Map DNS (`*.groundedquery.local`) for backend APIs, CloudWatch log groups, and ALB 5xx alarm.

See [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md) for exact build, deploy, and teardown commands.

---

## 10. Expo Demonstration & Viva Material

- **Demo sequence & example questions:** [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md)
- **Viva questions & answers:** [docs/VIVA.md](docs/VIVA.md)
- **Governance & risk register:** [docs/GOVERNANCE.md](docs/GOVERNANCE.md), [docs/RISK_REGISTER.md](docs/RISK_REGISTER.md)

---

## 11. Known Limitations

1. **Synthetic historical baseline:** Multi-year training data starts synthetic (`_source='synthetic'`); live `data.gov.in` snapshots accumulate forward once `DATA_GOV_API_KEY` is configured.
2. **Advisory forecasts:** Forecasts are educational MLOps outputs and must not drive automated financial or procurement decisions.
3. **LLM semantic ambiguity:** SQL validation guarantees read-only safety and table allowlisting, not 100% semantic perfection on ambiguous phrasing.
4. **Windows orchestration:** Airflow DAGs (`airflow/dags/`) target Linux/Docker environments and are not started natively on Windows.
