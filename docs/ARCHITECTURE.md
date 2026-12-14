# System architecture

## Local & Low-RAM Architecture

```mermaid
flowchart LR
    API[data.gov.in Agmarknet] -->|daily snapshot| ING[Python ingestion]
    SYN[Synthetic historical backfill] --> ING
    ING --> BR[(PostgreSQL bronze)]
    BR --> DBT[dbt transformations and tests]
    DBT --> SI[(silver)]
    SI --> GO[(gold marts and ML features)]
    AF[Airflow orchestration<br/>optional on Docker/Linux] -.schedule/retry.-> ING
    AF -.run/test.-> DBT
    GO --> TR[scikit-learn training]
    TR --> MF[MLflow tracking and registry]
    MF --> API2[FastAPI Model API :8001]
    API2 --> UI[Streamlit UI :8501]
    GO --> AG[Text-to-SQL Agent API :8002]
    LLM[Groq Cloud API or local Ollama] --> AG
    AG -->|read-only SELECT via agent_ro| GO
    AG --> UI
    GO --> MON[Evidently & realised-error monitoring]
    MON --> AF
    CI[GitHub Actions] --> TR
```

Services are loosely coupled through PostgreSQL, HTTP/JSON, and MLflow's registry. On low-RAM Windows machines (4 GB), PostgreSQL 17 runs natively alongside lightweight FastAPI/Streamlit/MLflow processes while `LLM_PROVIDER=groq` offloads LLM inference from local RAM to Groq Cloud, and Airflow/Ollama are skipped. Docker Compose remains available for full multi-container environments.

## AWS Production Architecture

```mermaid
flowchart LR
    User[Browser] -->|HTTP/HTTPS| ALB[Application Load Balancer]
    ALB -->|:8501| UI[ECS Fargate: Streamlit UI]
    UI -->|Cloud Map :8002 + Bearer Token| Agent[ECS Fargate: Agent API]
    UI -->|Cloud Map :8001| Model[ECS Fargate: Model API]
    Agent -->|HTTPS via NAT| Groq[Groq Cloud LLM]
    Agent -->|agent_ro / ops_ro| RDS[(Private RDS PostgreSQL 16)]
    Model -->|gq| RDS
    Model -->|Cloud Map :5000| MLflow[ECS Fargate: MLflow]
    MLflow -->|mlflow DB| RDS
    MLflow -->|Artifacts| S3[(Encrypted S3 Bucket)]
    SM[AWS Secrets Manager] -.-> Agent
    SM -.-> Model
    SM -.-> MLflow
    SM -.-> UI
```

## Service endpoints (Local)

| Service | Local URL | Notes |
|---|---|---|
| Streamlit UI | http://127.0.0.1:8501 | Ask data, forecasts, and system health |
| Model API | http://127.0.0.1:8001/docs | Champion model forecast serving |
| Agent API | http://127.0.0.1:8002/docs | Governed Text-to-SQL & audit endpoints |
| MLflow | http://127.0.0.1:5000 | Experiment tracking & Model Registry |
| PostgreSQL | localhost:5432 | `grounded` (bronze/silver/gold/ops) & `mlflow` |
| Airflow (Docker/Linux only) | http://localhost:8085 | Optional orchestration (skipped in 4 GB low-RAM mode) |
| Ollama (optional local LLM) | http://localhost:11434 | Optional local fallback when `LLM_PROVIDER=ollama` |
