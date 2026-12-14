"""Shared PostgreSQL engine factories.

Keep application/ETL work on the owner identity and generated agent SQL on the
separate ``agent_ro`` identity. Credentials are read from the process environment.
"""

import os
from functools import lru_cache

from sqlalchemy import URL, create_engine
from sqlalchemy.engine import Engine

from common.env import load_dotenv

load_dotenv()


def _pool_settings() -> tuple[int, int]:
    low_mem = os.getenv("LOW_MEMORY_MODE", "0") == "1"
    default_size = "2" if low_mem else "5"
    default_overflow = "2" if low_mem else "5"
    pool_size = max(1, int(os.getenv("DB_POOL_SIZE", default_size)))
    max_overflow = max(0, int(os.getenv("DB_MAX_OVERFLOW", default_overflow)))
    return pool_size, max_overflow


def _url(user: str, password: str) -> URL:
    """Build a safely escaped URL from the standard project environment."""
    return URL.create(
        drivername="postgresql+psycopg2",
        username=user,
        password=password,
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "grounded"),
    )


def _engine(user: str, password: str) -> Engine:
    pool_size, max_overflow = _pool_settings()
    return create_engine(
        _url(user, password),
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_recycle=1800,
        future=True,
    )


@lru_cache(maxsize=1)
def owner_engine() -> Engine:
    """Full project DB identity for ingestion, dbt-adjacent jobs and ops logging."""
    return _engine(
        os.getenv("POSTGRES_USER", "gq"),
        os.getenv("POSTGRES_PASSWORD", "gqpass"),
    )


@lru_cache(maxsize=1)
def readonly_engine() -> Engine:
    """Read-only DB identity; intended only for executing validated agent SQL."""
    return _engine("agent_ro", os.getenv("AGENT_RO_PASSWORD", "agentro"))


def dispose_engines() -> None:
    """Dispose cached pools (useful in tests and controlled shutdown hooks)."""
    for factory in (owner_engine, readonly_engine):
        if factory.cache_info().currsize:
            factory().dispose()
        factory.cache_clear()
