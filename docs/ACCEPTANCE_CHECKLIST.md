# Fresh-clone acceptance checklist

Record the date, machine/software versions, command, exit status, and screenshot/log path. A checklist item is not complete until it has been run and evidence is saved.

## Foundation and data engineering

- [ ] Clone/extract clean repository; copy `.env.example` to `.env`; confirm `.env` is not tracked.
- [ ] `docker compose config` validates; images build.
- [ ] PostgreSQL health check passes and the init script creates `bronze`, `silver`, `gold`, `ops`, plus `airflow`/`mlflow` databases.
- [ ] `agent_ro` can SELECT from `gold` and cannot read `silver`/`bronze` or write; verify timeout and default read-only settings.
- [ ] `ops_ro` can SELECT from `ops` only; verify no `gold`/`silver`/`bronze` access and no write privileges. Confirm agent API receives both read-only URLs.
- [ ] Synthetic backfill loads reproducibly labelled rows; bronze rows remain raw/append-only and source/batch/timestamp audit columns exist.
- [ ] API fetch works with a valid data.gov.in key; missing/invalid key fails loudly; `INGEST_MODE=skip` is supported.
- [ ] dbt seeds, runs silver plus four gold models, source freshness and all tests pass; lineage docs render.
- [ ] Confirm SQL answers to ten analytics questions, including latest complete month, movers, weekly prices, and feature row counts.

## Orchestration and ML

- [ ] Airflow imports both DAGs and schedules the pipeline on host port `8085` by default; retries/failure callback/run log are demonstrated.
- [ ] Temporal split has no shuffled future data; all three candidate models train and log parameters, metrics, artifacts, signature, data fingerprint, and code revision in MLflow.
- [ ] Candidate fails promotion when baseline/MAPE/champion gate conditions fail; accepted promotion logs a registry alias and an ops decision.
- [ ] Batch forecasts populate the gold forecast table and append prediction history.
- [ ] FastAPI health/model-info/predict/reload endpoints work, including behavior before a champion exists.
- [ ] Drift monitor writes an HTML report and ops log, detects an injected shift, computes delayed realised error when labels arrive, and recommends retraining.
- [ ] Retraining DAG branches; retrain -> gate -> promote -> forecast -> API reload behaves as expected; rollback is demonstrated.

## Agent, UI, quality, and academic handoff

- [ ] Validator rejects multiple statements, DDL/DML, disallowed schemas/tables, unsafe functions, and overly broad output; wraps accepted statements with a row cap.
- [ ] Stand-in LLM tests run without network/model; normal agent executes under restricted DB role, handles empty/error cases, checks generated answer numbers, and logs audit details.
- [ ] Evaluation harness measures execution accuracy against reference SQL; all red-team attacks are blocked.
- [ ] Streamlit opens at `http://localhost:8501`; forecast succeeds after model promotion, agent health reports database `ok`, and operations sections are configured (empty records are acceptable before runs).
- [ ] `pytest`, `ruff check`, formatting, CI workflow, and Docker Compose configuration pass.
- [ ] Assignment drafts, report template, risk register, governance notes, references, demo script, and viva sheet are revised with actual evidence, not assumed results.
- [ ] Public repo excludes `.env`, credentials, generated DB/MLflow/Ollama data; services are not exposed publicly without security hardening.
