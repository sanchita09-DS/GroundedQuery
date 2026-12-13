# System architecture

```mermaid
flowchart LR
    API[data.gov.in Agmarknet] -->|daily snapshot| ING[Python ingestion]
    SYN[Synthetic historical backfill] --> ING
    ING --> BR[(PostgreSQL bronze)]
    BR --> DBT[dbt transformations and tests]
    DBT --> SI[(silver)]
    SI --> GO[(gold marts and ML features)]
    AF[Airflow orchestration] -.schedule/retry.-> ING
    AF -.run/test.-> DBT
    GO --> TR[scikit-learn training]
    TR --> MF[MLflow tracking and registry]
    MF --> API2[FastAPI model service]
    API2 --> UI[Streamlit]
    GO --> AG[Text-to-SQL agent]
    LLM[Ollama local LLM] --> AG
    AG -->|read-only SELECT| GO
    AG --> UI
    GO --> MON[Evidently and realised-error monitoring]
    MON --> AF
    CI[GitHub Actions] --> TR
```

Services are loosely coupled through PostgreSQL, HTTP/JSON, and MLflow's registry. Docker Compose supplies a reproducible local runtime. Training and serving read the same dbt-built gold feature table to reduce training/serving skew. The natural-language agent has layered controls: bounded schema context, AST validation, SQL parameterization where applicable, the `agent_ro` database role restricted to `gold`, bounded result sets, answer grounding, audit logs, and red-team tests. The health dashboard uses a separate `ops_ro` role that can read only `ops`; it cannot query `bronze`, `silver`, or `gold`.

Compose starts only services requested by the user plus their dependencies. Start Postgres/dbt/model services first; start Airflow only for orchestration demos. The default Ollama container uses a 3 GB memory cap, one parallel request, and the small `llama3.2:1b` model to reduce pressure on student laptops.

## Service endpoints

| Service | Local URL |
|---|---|
| Airflow | http://localhost:8085 by default; set `AIRFLOW_HOST_PORT` to change it (local demo credentials: admin/admin) |
| MLflow | http://localhost:5000 |
| Forecast API | http://localhost:8001/docs |
| Grounded agent API | http://localhost:8002/docs |
| Streamlit | http://localhost:8501 |
| Ollama | http://localhost:11434 |
| PostgreSQL | localhost:5432 |
