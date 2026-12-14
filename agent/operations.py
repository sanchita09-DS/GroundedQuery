"""Optional read-only snapshot of operational tables for the health dashboard.

The agent's normal database identity remains restricted to gold. Set a separate
OPS_READONLY_DATABASE_URL only when a dedicated read-only ops role is available.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text

from common.env import load_dotenv

load_dotenv()


@lru_cache(maxsize=1)
def _ops_engine():
    url = os.getenv("OPS_READONLY_DATABASE_URL")
    if not url:
        return None
    return create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=1, pool_recycle=1800)


def _read_rows(query: str) -> list[dict[str, Any]]:
    engine = _ops_engine()
    if engine is None:
        raise RuntimeError("operations read-only connection is not configured")
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            if engine.dialect.name != "postgresql":
                raise RuntimeError("operations snapshot requires PostgreSQL")
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5000ms'")
            result = connection.execute(text(query))
            rows = [dict(row._mapping) for row in result.fetchmany(30)]
            transaction.rollback()
            return rows
        except Exception:
            transaction.rollback()
            raise


def _safe_values(rows: list[dict[str, Any]], columns: tuple[str, ...]) -> list[dict[str, Any]]:
    output = []
    for row in rows:
        item = {}
        for column in columns:
            value = row.get(column)
            item[column] = value.isoformat() if hasattr(value, "isoformat") else value
        output.append(item)
    return output


def operations_snapshot() -> dict[str, Any]:
    """Return supported ops records, or an explicit unavailable state per section."""
    definitions = {
        "pipeline_runs": (
            "SELECT logged_at, dag_id, task_id, status, duration_sec "
            "FROM ops.pipeline_run_log ORDER BY logged_at DESC LIMIT 30",
            ("logged_at", "dag_id", "task_id", "status", "duration_sec"),
        ),
        "promotions": (
            "SELECT decided_at, candidate_version, champion_version, candidate_mae, "
            "champion_mae, naive_mae, promoted, reason "
            "FROM ops.model_promotion_log ORDER BY decided_at DESC LIMIT 10",
            (
                "decided_at",
                "candidate_version",
                "champion_version",
                "candidate_mae",
                "champion_mae",
                "naive_mae",
                "promoted",
                "reason",
            ),
        ),
        "drift_checks": (
            "SELECT checked_at, model_version, dataset_drift, share_drifted, realised_mae, retrain_recommended "
            "FROM ops.drift_log ORDER BY checked_at DESC LIMIT 10",
            (
                "checked_at",
                "model_version",
                "dataset_drift",
                "share_drifted",
                "realised_mae",
                "retrain_recommended",
            ),
        ),
    }
    response: dict[str, Any] = {}
    for name, (query, columns) in definitions.items():
        try:
            response[name] = {"status": "ok", "rows": _safe_values(_read_rows(query), columns)}
        except Exception as exc:
            reason = "not configured" if "not configured" in str(exc) else "unavailable"
            response[name] = {"status": reason, "rows": []}
    return response
