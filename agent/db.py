"""Read-only database access for agent queries and schema grounding."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine


@lru_cache(maxsize=1)
def readonly_engine() -> Engine:
    """Build an engine from an explicitly read-only URL when available.

    DATABASE_URL is supported for local stacks that grant the app a read-only role. Every
    transaction is still marked read-only and has a server-side timeout as a second control.
    """
    url = os.getenv("READONLY_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("READONLY_DATABASE_URL or DATABASE_URL is required")
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5, pool_recycle=1800)


def execute_readonly(
    sql: str, params: dict[str, Any] | None = None
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Execute a query in a read-only transaction with a 10-second statement timeout."""
    engine = readonly_engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            if engine.dialect.name == "postgresql":
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql("SET LOCAL statement_timeout = '10000ms'")
            elif engine.dialect.name == "sqlite":
                connection.exec_driver_sql("PRAGMA query_only = ON")
            else:
                raise RuntimeError("Only PostgreSQL or SQLite read-only connections are supported")
            result = connection.execute(text(sql), params or {})
            columns = list(result.keys())
            rows = [tuple(row) for row in result.fetchmany(201)]
            if len(rows) > 200:
                rows = rows[:200]
            transaction.rollback()
            return columns, rows
        except Exception:
            transaction.rollback()
            raise


def database_available() -> bool:
    try:
        execute_readonly("SELECT 1")
        return True
    except Exception:
        return False
