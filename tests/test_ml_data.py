from __future__ import annotations

import pandas as pd
import pytest

from ml.config import CAT_FEATURES, FEATURES, NUM_FEATURES
from ml.data import data_fingerprint, prepare_X, temporal_split


def feature_frame(weeks: int = 5) -> pd.DataFrame:
    rows = []
    start = pd.Timestamp("2026-01-05")
    for offset in range(weeks):
        row = {name: float(offset + 1) for name in NUM_FEATURES}
        row.update(
            {
                "state": "Karnataka",
                "commodity": "Onion",
                "week_start": start + pd.Timedelta(weeks=offset),
                "is_labelled": True,
                "target_next_week": float(offset + 2),
            }
        )
        rows.append(row)
    frame = pd.DataFrame(rows)
    return frame[[*FEATURES, "week_start", "is_labelled", "target_next_week"]]


def test_temporal_split_uses_most_recent_distinct_labelled_weeks_without_shuffle():
    frame = feature_frame(5)
    frame.loc[4, "is_labelled"] = False
    train, test = temporal_split(frame, test_weeks=2)
    assert train["week_start"].max() == pd.Timestamp("2026-01-12")
    assert set(test["week_start"]) == {pd.Timestamp("2026-01-19"), pd.Timestamp("2026-01-26")}
    assert test["is_labelled"].all()
    assert len(train) == 2


def test_prepare_x_has_stable_numeric_and_categorical_dtypes():
    X = prepare_X(feature_frame(2))
    assert list(X.columns) == FEATURES
    assert all(str(X[column].dtype) == "float64" for column in NUM_FEATURES)
    assert all(str(X[column].dtype) == "object" for column in CAT_FEATURES)


def test_prepare_x_coerces_invalid_numeric_to_missing_and_category_null_to_marker():
    frame = feature_frame(1)
    frame.loc[0, NUM_FEATURES[0]] = "bad"
    frame.loc[0, "commodity"] = None
    X = prepare_X(frame)
    assert pd.isna(X.loc[0, NUM_FEATURES[0]])
    assert X.loc[0, "commodity"] == "__missing__"


def test_fingerprint_is_reproducible_and_independent_of_input_row_order():
    frame = feature_frame(3)
    assert data_fingerprint(frame) == data_fingerprint(frame.sample(frac=1, random_state=12))
    changed = frame.copy()
    changed.loc[0, "target_next_week"] += 1
    assert data_fingerprint(frame) != data_fingerprint(changed)


def test_temporal_split_rejects_invalid_window_and_missing_columns():
    with pytest.raises(ValueError, match="at least 1"):
        temporal_split(feature_frame(), 0)
    with pytest.raises(ValueError, match="week_start"):
        temporal_split(pd.DataFrame({"is_labelled": [True]}), 1)
