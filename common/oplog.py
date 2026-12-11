"""Observability tables (schema ``ops``) and small parameterized write helpers."""

import sys
from collections.abc import Mapping
from typing import Any

from sqlalchemy import text

from common.db import owner_engine

DDL = """
CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.pipeline_run_log (
    id BIGSERIAL PRIMARY KEY, logged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    dag_id TEXT, task_id TEXT, run_id TEXT, status TEXT,
    duration_sec NUMERIC, detail TEXT
);
CREATE TABLE IF NOT EXISTS ops.predictions_log (
    id BIGSERIAL PRIMARY KEY, predicted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source TEXT, model_name TEXT, model_version TEXT,
    state TEXT, commodity TEXT, features_week_start DATE, target_week_start DATE,
    predicted_price NUMERIC
);
CREATE TABLE IF NOT EXISTS ops.drift_log (
    id BIGSERIAL PRIMARY KEY, checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    model_version TEXT, dataset_drift BOOLEAN, share_drifted NUMERIC, n_drifted INT,
    realised_mae NUMERIC, train_test_mae NUMERIC, perf_degradation NUMERIC,
    n_matched_predictions INT, retrain_recommended BOOLEAN, report_path TEXT
);
CREATE TABLE IF NOT EXISTS ops.model_promotion_log (
    id BIGSERIAL PRIMARY KEY, decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    candidate_version TEXT, champion_version TEXT, candidate_mae NUMERIC,
    champion_mae NUMERIC, naive_mae NUMERIC, promoted BOOLEAN, reason TEXT
);
CREATE TABLE IF NOT EXISTS ops.agent_query_log (
    id BIGSERIAL PRIMARY KEY, asked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    question TEXT, generated_sql TEXT, final_sql TEXT, status TEXT,
    rejected_reason TEXT, row_count INT, answer TEXT,
    grounded_check_passed BOOLEAN, attempts INT, latency_ms INT, llm_model TEXT
);
"""

_ALLOWED_COLUMNS = {
    "pipeline_run_log": {"dag_id", "task_id", "run_id", "status", "duration_sec", "detail"},
    "predictions_log": {
        "source",
        "model_name",
        "model_version",
        "state",
        "commodity",
        "features_week_start",
        "target_week_start",
        "predicted_price",
    },
    "drift_log": {
        "model_version",
        "dataset_drift",
        "share_drifted",
        "n_drifted",
        "realised_mae",
        "train_test_mae",
        "perf_degradation",
        "n_matched_predictions",
        "retrain_recommended",
        "report_path",
    },
    "model_promotion_log": {
        "candidate_version",
        "champion_version",
        "candidate_mae",
        "champion_mae",
        "naive_mae",
        "promoted",
        "reason",
    },
    "agent_query_log": {
        "question",
        "generated_sql",
        "final_sql",
        "status",
        "rejected_reason",
        "row_count",
        "answer",
        "grounded_check_passed",
        "attempts",
        "latency_ms",
        "llm_model",
    },
}


def ensure_tables() -> None:
    """Create the ops schema/tables, safely on every application startup/write."""
    with owner_engine().begin() as conn:
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(text(statement))


def insert(table: str, row: Mapping[str, Any]) -> None:
    """Insert one row into an allowlisted ops table using bound values."""
    allowed = _ALLOWED_COLUMNS.get(table)
    if allowed is None:
        raise ValueError(f"Unsupported ops table: {table!r}")
    if not row:
        raise ValueError("Cannot insert an empty ops row")
    columns = list(row)
    unknown = set(columns) - allowed
    if unknown:
        raise ValueError(f"Unsupported columns for ops.{table}: {sorted(unknown)}")
    ensure_tables()
    col_sql = ", ".join(f'"{column}"' for column in columns)
    bind_sql = ", ".join(f":{column}" for column in columns)
    statement = text(f"INSERT INTO ops.{table} ({col_sql}) VALUES ({bind_sql})")
    with owner_engine().begin() as conn:
        conn.execute(statement, dict(row))


def log_task(
    dag_id: str,
    task_id: str,
    run_id: str,
    status: str,
    duration_sec: float | None = None,
    detail: str = "",
) -> None:
    insert(
        "pipeline_run_log",
        {
            "dag_id": dag_id,
            "task_id": task_id,
            "run_id": run_id,
            "status": status,
            "duration_sec": duration_sec,
            "detail": str(detail)[:2000],
        },
    )


def _main(argv: list[str]) -> int:
    if len(argv) < 4:
        print(
            "usage: python -m common.oplog DAG TASK RUN STATUS [DURATION] [DETAIL]", file=sys.stderr
        )
        return 2
    duration = float(argv[4]) if len(argv) > 4 and argv[4] else None
    log_task(argv[0], argv[1], argv[2], argv[3], duration, " ".join(argv[5:]))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
