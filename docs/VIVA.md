# Viva preparation: GroundedQuery + MLOps

### Why bronze, silver, and gold?
Bronze preserves append-only source records for reprocessing. Silver standardizes, types, validates, and deduplicates. Gold contains curated analytics marts and ML features shaped for consumers. Separating the layers isolates changes and makes transformation defects recoverable without re-fetching the source.

### Where are the stages of the data engineering lifecycle?
Agmarknet/data.gov.in and a clearly tagged synthetic backfill are the sources; Python and Airflow ingest; PostgreSQL stores bronze/silver/gold/ops; dbt transforms and tests; FastAPI, Streamlit, and the agent serve results. Security is supported by a restricted database role, DataOps by CI/tests, and Airflow provides orchestration.

### How is training-serving skew reduced?
Training, batch scoring, and online inference consume the same engineered gold feature table (with consistent feature names and types). This avoids implementing feature calculations in two independent code paths.

### Why use a temporal split?
Random shuffling can expose future observations during training. Training on earlier weeks and evaluating on the most recent weeks approximates the production forecasting direction and reduces leakage.

### How is a model accepted for production?
The candidate must beat the persistence baseline, satisfy the configured MAPE threshold, and match or improve on the current champion on a comparable holdout. The promotion decision is logged; serving follows the champion alias, which supports rollback.

### How are drift and model degradation detected?
Evidently compares the recent feature window against reference features from training. Logged forecasts are later joined to actual prices for realised error once the target period has elapsed. Significant drift or degraded error recommends retraining, but it does not bypass the quality gate.

### What is ground-truth evaluation?
A forecast is recorded with its feature week, target week, model version, and prediction. When actual observations for the target week arrive, they are aggregated and joined to the forecast so real-world error can be computed. This is delayed feedback, not an immediate label.

### How do you roll back?
Point the MLflow `champion` alias to a previously approved version and call the model API reload endpoint. The old model artifact remains available; serving code need not be redeployed.

### How does the agent avoid hallucinating or unsafe SQL?
The LLM only proposes SQL. The system grounds schema and values, parses and restricts the query to a single read-only SELECT over allowlisted gold tables, executes using a database-enforced read-only account with a timeout, and constructs the answer only from returned rows. A number check rejects unsupported numeric claims; audit and red-team tests provide evidence.

### What is the difference between batch and online serving?
Batch scoring predicts for the current feature horizon and stores results as a table for analysis and agent queries. Online serving answers an individual request through the model API. Both use the registered champion.

### What are the principal limitations?
The initial multi-year history is synthetic and must be labelled as such; genuine history accrues over time or can be loaded from a historical export. A small local LLM has limited accuracy, and drift thresholds need more real observations. This is a demonstration, not a validated financial/market oracle.

### What would change at larger scale?
Move to a managed analytical warehouse, incremental transformations, governed feature storage, stronger auth/rate limits, container orchestration, shadow/canary rollout, explicit model cards and approvals, and larger-scale monitoring—while preserving lineage and access boundaries.
