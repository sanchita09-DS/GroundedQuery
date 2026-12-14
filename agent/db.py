"""Read-only database access for agent queries and schema grounding."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Engine

from common.env import load_dotenv

load_dotenv()


@lru_cache(maxsize=1)
def readonly_engine() -> Engine:
    """Build an engine from an explicitly read-only URL when available.

    DATABASE_URL is supported for local stacks that grant the app a read-only role. When
    neither is set, falls back to building an ``agent_ro`` URL from POSTGRES_* env vars.
    Every transaction is still marked read-only and has a server-side timeout as a second control.
    """
    url: str | URL | None = os.getenv("READONLY_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        url = URL.create(
            drivername="postgresql+psycopg2",
            username="agent_ro",
            password=os.getenv("AGENT_RO_PASSWORD", "agentro"),
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.getenv("POSTGRES_DB", "grounded"),
        )
    low_mem = os.getenv("LOW_MEMORY_MODE", "0") == "1"
    pool_size = max(1, int(os.getenv("DB_POOL_SIZE", "2" if low_mem else "5")))
    max_overflow = max(0, int(os.getenv("DB_MAX_OVERFLOW", "2" if low_mem else "5")))
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=1800,
    )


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
