"""Gold-layer feature access and deterministic time-series data utilities."""

from __future__ import annotations

import hashlib

import pandas as pd

from ml.config import CAT_FEATURES, FEATURES, NUM_FEATURES, TARGET

_REQUIRED_COLUMNS = set(FEATURES + [TARGET, "week_start", "is_labelled"])


def load_features() -> pd.DataFrame:
    """Load only the governed model feature table; never fall back to a local CSV."""
    try:
        from common.db import owner_engine

        frame = pd.read_sql(
            "SELECT * FROM gold.gold_ml_features ORDER BY week_start, state, commodity",
            owner_engine(),
        )
    except Exception as exc:
        raise RuntimeError(
            "Unable to load gold.gold_ml_features; verify PostgreSQL is available and the governed dbt pipeline ran"
        ) from exc
    missing = sorted(_REQUIRED_COLUMNS - set(frame.columns))
    if missing:
        raise ValueError(f"gold.gold_ml_features is missing required model columns: {missing}")
    frame["week_start"] = pd.to_datetime(frame["week_start"], errors="coerce")
    if frame["week_start"].isna().any():
        raise ValueError("gold.gold_ml_features contains null or invalid week_start values")
    if frame["is_labelled"].dtype != bool:
        frame["is_labelled"] = frame["is_labelled"].fillna(False).astype(bool)
    return frame


def prepare_X(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a stable model input signature and fail clearly on missing fields."""
    missing = sorted(set(FEATURES) - set(frame.columns))
    if missing:
        raise ValueError(f"Model input is missing required feature columns: {missing}")
    X = frame[FEATURES].copy()
    for column in NUM_FEATURES:
        X[column] = pd.to_numeric(X[column], errors="coerce").astype("float64")
    for column in CAT_FEATURES:
        X[column] = X[column].fillna("__missing__").astype(str)
    return X


def temporal_split(frame: pd.DataFrame, test_weeks: int):
    """Split on the latest *distinct labelled weeks*; never shuffle time-series data."""
    if test_weeks < 1:
        raise ValueError("test_weeks must be at least 1")
    required = {"week_start", "is_labelled"}
    if missing := sorted(required - set(frame.columns)):
        raise ValueError(f"Cannot split frame without columns: {missing}")
    labelled = frame.loc[frame["is_labelled"].fillna(False).astype(bool)].copy()
    if labelled.empty:
        return labelled.copy(), labelled.copy()
    labelled["week_start"] = pd.to_datetime(labelled["week_start"], errors="coerce")
    labelled = labelled.dropna(subset=["week_start"])
    weeks = sorted(labelled["week_start"].drop_duplicates())
    cutoff = weeks[max(0, len(weeks) - test_weeks)]
    train = labelled.loc[labelled["week_start"] < cutoff].copy()
    test = labelled.loc[labelled["week_start"] >= cutoff].copy()
    return train, test


def data_fingerprint(frame: pd.DataFrame) -> str:
    """SHA-256 fingerprint of the exact ordered training inputs, labels and dates."""
    columns = list(dict.fromkeys(["week_start", *FEATURES, TARGET]))
    missing = sorted(set(columns) - set(frame.columns))
    if missing:
        raise ValueError(f"Cannot fingerprint training data without columns: {missing}")
    data = frame[columns].copy()
    data["week_start"] = pd.to_datetime(data["week_start"], errors="coerce").astype("string")
    data = data.sort_values(["week_start", "state", "commodity"], kind="mergesort").reset_index(
        drop=True
    )
    hashed = pd.util.hash_pandas_object(data, index=False, categorize=True).values
    return hashlib.sha256(hashed.tobytes()).hexdigest()
