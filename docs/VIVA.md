# Viva Preparation: GroundedQuery MLOps & Cloud Agent

### 1. Why use a Medallion Architecture (Bronze, Silver, Gold)?
**Bronze** stores append-only raw text records with `_source`, `_batch_id`, and `_ingested_at` metadata for full reprocessing. **Silver** (`dbt`) cleans, types, standardizes state aliases (`seeds/state_aliases.csv`), and deduplicates rows. **Gold** provides business marts (`gold_monthly_prices`, `gold_weekly_prices`, `gold_price_movers`) and leakage-safe ML features (`gold_ml_features`). Separating layers isolates transformation bugs without re-fetching source data.

### 2. Why keep PostgreSQL instead of swapping in SQLite for low-RAM local mode?
Our dbt models and monitoring SQL rely on PostgreSQL-specific semantics (`date_trunc`, `regexp_replace`, `initcap`, `to_date`, `generate_series`, `make_interval`, `DISTINCT ON`, schema separation `bronze`/`silver`/`gold`/`ops`, and role-level `SET default_transaction_read_only = on`). Running native PostgreSQL 17 locally preserves 100% behavioral parity with production AWS RDS PostgreSQL while using minimal RAM (~50–100 MB).

### 3. How does GroundedQuery run smoothly on a 4 GB RAM laptop?
Local LLMs (Ollama) require 2–4+ GB RAM on their own, and Airflow adds multiple Python worker processes. Low-memory mode sets `LLM_PROVIDER=groq` to offload SQL generation to Groq's cloud API, disables Ollama and Airflow locally, caps DB connection pools (`DB_POOL_SIZE=2`), sets `ML_N_JOBS=1` during scikit-learn training, and runs single-worker Uvicorn/Streamlit/MLflow processes.

### 4. How is training-serving skew prevented?
Training (`ml/train.py`), quality-gate evaluation (`ml/promote.py`), batch scoring (`ml/predict_batch.py`), and real-time online serving (`serving/app.py`) all read from the exact same dbt-built `gold.gold_ml_features` table using the shared `prepare_X()` contract in `ml/data.py`.

### 5. Why use a temporal split instead of random train/test split?
Random splitting leaks future weekly prices into training lags and rolling averages. `temporal_split()` holds out the latest `TEST_WEEKS` distinct labelled weeks chronologically, matching real-world next-week forecasting.

### 6. How does the model promotion quality gate work?
`ml/train.py` trains Ridge, Random Forest, and HistGradientBoosting, logs params/metrics/signatures/data-fingerprints to MLflow, and assigns the `@candidate` alias to the best MAE model. `ml/promote.py` evaluates `@candidate` against: (a) the naive persistence baseline (`price_t`), (b) `MAX_MAPE` (`0.20`), and (c) the current `@champion` on the identical recent holdout, logging the decision to `ops.model_promotion_log`.

### 7. How do you roll back a bad model in production?
Move the MLflow `@champion` alias back to the previous known-good version in the Model Registry and call `POST /reload` on the Model API—no code deployment or container rebuild is required.

### 8. How are drift and delayed ground-truth accuracy monitored?
`ml/drift.py` compares the recent feature window (`CURRENT_WEEKS=8`) against the training reference artifact (`reference/reference_features.csv`) using Evidently's Wasserstein distance test (with a SciPy fallback). Separately, `realised_mae()` joins logged predictions in `ops.predictions_log` with actual complete weekly prices in `gold.gold_weekly_prices` once target weeks finish. Drift recommends retraining, which still must pass the promotion quality gate.

### 9. How does the Text-to-SQL agent prevent SQL injection, data leaks, and hallucinations?
Defense in depth across five layers:
1. **Schema grounding:** The LLM only sees 4 curated `gold` tables (`gold_monthly_prices`, `gold_weekly_prices`, `gold_price_movers`, `price_forecasts`), never `bronze`, `silver`, `ops`, or `gold_ml_features`.
2. **AST validation (`sqlglot`):** `agent/validator.py` parses Postgres SQL, allows a single `SELECT`/`UNION`/`INTERSECT`/`EXCEPT`, blocks DDL/DML/locking/`FETCH`/`INTO`, enforces the 4-table allowlist, explicitly qualifies tables with `gold.`, restricts functions to `SAFE_FUNCTIONS`, and clamps `LIMIT` to `200`.
3. **Database isolation:** Execution uses the `agent_ro` role (SELECT on `gold` only), `SET TRANSACTION READ ONLY`, and a `10s` statement timeout.
4. **Numeric grounding:** `numbers_grounded()` verifies every number in the LLM's natural-language reply against the question and returned SQL rows; ungrounded replies fall back to deterministic row formatting.
5. **Audit & API auth:** SHA-256 hashes and outcomes are logged to JSONL (`agent/audit.py`), and `AGENT_API_TOKEN` enforces Bearer authentication.

### 10. How is the AWS production deployment secured?
RDS PostgreSQL sits in private subnets (`PubliclyAccessible: false`) accepting port `5432` only from `ECSSecurityGroup`. Only the ALB sits in public subnets, routing to Streamlit UI. `agent-api`, `model-api`, and `mlflow` communicate privately via AWS Cloud Map DNS (`*.groundedquery.local`). API keys and DB passwords are stored in AWS Secrets Manager, MLflow artifacts persist in encrypted S3, IAM roles follow least privilege, and CloudWatch collects all container logs and ALB 5xx alarms.
