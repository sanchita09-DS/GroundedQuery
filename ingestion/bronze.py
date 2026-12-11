"""Bronze-layer helpers: raw-text table and append-only loader.

Bronze is deliberately unopinionated: retain source values as text and attach
load metadata; cleansing and deduplication belong in versioned dbt models.
"""

import uuid

import pandas as pd
from sqlalchemy import text

from common.db import owner_engine

RAW_COLUMNS = [
    "state",
    "district",
    "market",
    "commodity",
    "variety",
    "grade",
    "arrival_date",
    "min_price",
    "max_price",
    "modal_price",
]

DDL = """
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE TABLE IF NOT EXISTS bronze.mandi_prices_raw (
    state TEXT,
    district TEXT,
    market TEXT,
    commodity TEXT,
    variety TEXT,
    grade TEXT,
    arrival_date TEXT,
    min_price TEXT,
    max_price TEXT,
    modal_price TEXT,
    _source TEXT NOT NULL,
    _batch_id TEXT NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def ensure_bronze_table() -> None:
    """Create the bronze table if this is the first load."""
    with owner_engine().begin() as conn:
        for statement in DDL.split(";"):
            if statement.strip():
                conn.execute(text(statement))


def append_to_bronze(df: pd.DataFrame, source: str) -> int:
    """Append a dataframe to bronze and return its row count.

    Only the canonical raw columns are accepted. Missing values stay NULL and
    values are represented as strings; no cleaning/deduplication is performed.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be a non-empty string")
    ensure_bronze_table()
    if df is None:
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        return 0

    out = df.reindex(columns=RAW_COLUMNS).copy()
    for column in RAW_COLUMNS:
        # pandas StringDtype preserves missing values as SQL NULL via to_sql.
        out[column] = out[column].astype("string")
    out["_source"] = source.strip()
    out["_batch_id"] = uuid.uuid4().hex
    out.to_sql(
        "mandi_prices_raw",
        owner_engine(),
        schema="bronze",
        if_exists="append",
        index=False,
        method="multi",
        chunksize=2000,
    )
    return len(out)
