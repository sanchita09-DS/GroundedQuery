"""Single source of truth for model features, registry aliases and operational thresholds."""

from __future__ import annotations

import os

from common.env import load_dotenv

load_dotenv()

MODEL_NAME = os.getenv("MODEL_NAME", "mandi-price-forecaster")
EXPERIMENT = "mandi-price-forecast"
MLFLOW_TRACKING_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
ML_N_JOBS = int(os.getenv("ML_N_JOBS", "1" if os.getenv("LOW_MEMORY_MODE", "0") == "1" else "-1"))

NUM_FEATURES = [
    "price_t",
    "price_lag1",
    "price_lag2",
    "price_lag3",
    "price_lag4",
    "roll4_mean",
    "roll4_std",
    "pct_change_1w",
    "week_of_year",
    "month_of_year",
    "n_obs_t",
]
CAT_FEATURES = ["state", "commodity"]
FEATURES = NUM_FEATURES + CAT_FEATURES
TARGET = "target_next_week"
IDENTIFIER_COLUMNS = ["week_start", "state", "commodity"]
DRIFT_COLUMNS = [
    "price_t",
    "price_lag1",
    "price_lag2",
    "price_lag3",
    "price_lag4",
    "roll4_mean",
    "roll4_std",
    "pct_change_1w",
    "n_obs_t",
]

TEST_WEEKS = 12
CURRENT_WEEKS = 8
CHAMPION = "champion"
CANDIDATE = "candidate"

MAX_MAPE = 0.20
MUST_BEAT_NAIVE_BY = 0.00
DRIFT_SHARE_THRESHOLD = 0.5
DRIFT_STAT_THRESHOLD = 0.4
PERF_DEGRADATION_LIMIT = 0.25
MIN_MATCHED_PREDICTIONS = 20
RANDOM_STATE = 42
MIN_TRAIN_ROWS = 200
MIN_TEST_ROWS = 20
