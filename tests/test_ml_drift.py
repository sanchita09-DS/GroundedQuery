from __future__ import annotations

import numpy as np
import pandas as pd

from ml.config import DRIFT_COLUMNS
from ml.drift import _manual_drift


def test_manual_drift_detects_large_shift_in_majority_of_monitored_features():
    reference = pd.DataFrame({column: np.linspace(10, 20, 100) for column in DRIFT_COLUMNS})
    current = reference.copy()
    for column in DRIFT_COLUMNS[:6]:
        current[column] = current[column] + 100
    drift, share, count, distances = _manual_drift(reference, current)
    assert drift is True
    assert share > 0.5
    assert count >= 6
    assert all(distances[column] > 0.4 for column in DRIFT_COLUMNS[:6])


def test_manual_drift_does_not_flag_identical_distributions():
    reference = pd.DataFrame({column: np.linspace(1, 5, 40) for column in DRIFT_COLUMNS})
    drift, share, count, _ = _manual_drift(reference, reference.copy())
    assert drift is False
    assert share == 0
    assert count == 0
