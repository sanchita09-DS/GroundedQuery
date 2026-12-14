"""Train and register the best of three reproducible price-forecasting candidates.

Run with ``python -m ml.train`` after the governed gold feature table and MLflow are available.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
from typing import Any

import mlflow
import numpy as np
import pandas as pd
import sklearn
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml.config import (
    CANDIDATE,
    CAT_FEATURES,
    EXPERIMENT,
    FEATURES,
    MIN_TEST_ROWS,
    MIN_TRAIN_ROWS,
    ML_N_JOBS,
    MLFLOW_TRACKING_URI,
    MODEL_NAME,
    NUM_FEATURES,
    RANDOM_STATE,
    TARGET,
    TEST_WEEKS,
)
from ml.data import data_fingerprint, load_features, prepare_X, temporal_split


def _metrics(y_true, y_pred) -> dict[str, float]:
    y = np.asarray(y_true, dtype=float)
    pred = np.asarray(y_pred, dtype=float)
    nonzero = np.abs(y) > np.finfo(float).eps
    mape = (
        float(np.mean(np.abs((y[nonzero] - pred[nonzero]) / y[nonzero]))) if nonzero.any() else 0.0
    )
    return {
        "mae": float(mean_absolute_error(y, pred)),
        "rmse": float(np.sqrt(mean_squared_error(y, pred))),
        "mape": mape,
    }


def make_pipeline(model, scale: bool = False) -> Pipeline:
    numeric_steps = [("impute", SimpleImputer(strategy="median"))]
    if scale:
        numeric_steps.append(("scale", StandardScaler()))
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", Pipeline(numeric_steps), NUM_FEATURES),
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CAT_FEATURES),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )
    return Pipeline([("pre", preprocessor), ("model", model)])


def candidates() -> dict[str, tuple[Pipeline, dict[str, Any]]]:
    """Return fixed-seed candidate models and all their non-default parameters."""
    return {
        "ridge": (make_pipeline(Ridge(alpha=1.0), scale=True), {"alpha": 1.0}),
        "random_forest": (
            make_pipeline(
                RandomForestRegressor(
                    n_estimators=200,
                    max_depth=12,
                    n_jobs=ML_N_JOBS,
                    random_state=RANDOM_STATE,
                ),
            ),
            {
                "n_estimators": 200,
                "max_depth": 12,
                "n_jobs": ML_N_JOBS,
                "random_state": RANDOM_STATE,
            },
        ),
        "hist_gradient_boosting": (
            make_pipeline(
                HistGradientBoostingRegressor(
                    max_iter=300,
                    learning_rate=0.05,
                    random_state=RANDOM_STATE,
                ),
            ),
            {"max_iter": 300, "learning_rate": 0.05, "random_state": RANDOM_STATE},
        ),
    }


def _git_sha() -> str:
    configured = os.getenv("GIT_SHA")
    if configured:
        return configured
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "local"


def train_and_register() -> dict[str, Any]:
    """Train all candidates, log all results and assign the winning version the candidate alias."""
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)
    features = load_features()
    train, test = temporal_split(features, TEST_WEEKS)
    if len(train) < MIN_TRAIN_ROWS or len(test) < MIN_TEST_ROWS:
        raise ValueError(
            f"Not enough labelled data (train={len(train)}, test={len(test)}); "
            f"need at least {MIN_TRAIN_ROWS} training and {MIN_TEST_ROWS} test rows"
        )

    X_train, y_train = prepare_X(train), train[TARGET].astype(float)
    X_test, y_test = prepare_X(test), test[TARGET].astype(float)
    naive = _metrics(y_test, test["price_t"].astype(float))
    fingerprint = data_fingerprint(train)
    git_sha = _git_sha()
    print(f"[train] train rows={len(train)} test rows={len(test)} naive MAE={naive['mae']:.1f}")

    results: list[tuple[str, str, dict[str, float]]] = []
    for name, (pipeline, params) in candidates().items():
        with mlflow.start_run(run_name=name) as run:
            pipeline.fit(X_train, y_train)
            metrics = _metrics(y_test, pipeline.predict(X_test))
            pipeline_params = {
                f"pipeline__{key}": value
                for key, value in pipeline.get_params(deep=True).items()
                if value is None or isinstance(value, str | bool | int | float)
            }
            params_to_log = {
                "model_type": name,
                **params,
                "random_state": RANDOM_STATE,
                "test_weeks": TEST_WEEKS,
                "n_train": len(train),
                "n_test": len(test),
                "train_from": str(train["week_start"].min().date()),
                "train_to": str(train["week_start"].max().date()),
                "python_version": platform.python_version(),
                "sklearn_version": sklearn.__version__,
                "pandas_version": pd.__version__,
                "numpy_version": np.__version__,
                "mlflow_version": mlflow.__version__,
                **pipeline_params,
            }
            mlflow.log_params(params_to_log)
            mlflow.log_metrics(
                {
                    "test_mae": metrics["mae"],
                    "test_rmse": metrics["rmse"],
                    "test_mape": metrics["mape"],
                    "naive_test_mae": naive["mae"],
                    "improvement_vs_naive": 1.0 - metrics["mae"] / naive["mae"]
                    if naive["mae"]
                    else 0.0,
                }
            )
            mlflow.set_tags(
                {
                    "data_fingerprint": fingerprint,
                    "feature_table": "gold.gold_ml_features",
                    "git_sha": git_sha,
                    "target": TARGET,
                }
            )
            signature = infer_signature(X_train, pipeline.predict(X_train))
            mlflow.sklearn.log_model(
                pipeline,
                artifact_path="model",
                signature=signature,
                input_example=X_train.head(3),
            )
            with tempfile.TemporaryDirectory(prefix="groundedquery-reference-") as tmp_dir:
                reference_path = os.path.join(tmp_dir, "reference_features.csv")
                train[FEATURES + ["week_start"]].to_csv(reference_path, index=False)
                mlflow.log_artifact(reference_path, artifact_path="reference")
            results.append((name, run.info.run_id, metrics))
            print(f"[train] {name:24s} MAE={metrics['mae']:.1f} MAPE={metrics['mape']:.3f}")

    best_name, best_run_id, best_metrics = min(results, key=lambda result: result[2]["mae"])
    model_version = mlflow.register_model(f"runs:/{best_run_id}/model", MODEL_NAME)
    client = MlflowClient()
    client.set_registered_model_alias(MODEL_NAME, CANDIDATE, model_version.version)
    client.set_model_version_tag(MODEL_NAME, model_version.version, "model_type", best_name)
    client.set_model_version_tag(
        MODEL_NAME, model_version.version, "test_mae", f"{best_metrics['mae']:.8f}"
    )
    client.set_model_version_tag(MODEL_NAME, model_version.version, "data_fingerprint", fingerprint)
    summary = {
        "registered_version": str(model_version.version),
        "best_model": best_name,
        "test_mae": best_metrics["mae"],
        "test_mape": best_metrics["mape"],
        "naive_mae": naive["mae"],
        "data_fingerprint": fingerprint,
        "git_sha": git_sha,
    }
    print(json.dumps(summary, sort_keys=True))
    return summary


def main() -> int:
    try:
        train_and_register()
    except Exception as exc:
        print(f"[train] failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
