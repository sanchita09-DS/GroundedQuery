"""Monitor feature drift and delayed forecast accuracy; print one final JSON decision for Airflow."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import mlflow
import numpy as np
import pandas as pd
from mlflow.tracking import MlflowClient

from common import oplog
from common.db import owner_engine
from ml.config import (
    CHAMPION,
    CURRENT_WEEKS,
    DRIFT_COLUMNS,
    DRIFT_SHARE_THRESHOLD,
    DRIFT_STAT_THRESHOLD,
    MIN_MATCHED_PREDICTIONS,
    MLFLOW_TRACKING_URI,
    PERF_DEGRADATION_LIMIT,
)
from ml.data import load_features
from ml.promote import get_alias

REPORT_DIR = Path(os.getenv("REPORT_DIR", "reports"))


def load_reference(client: MlflowClient, run_id: str) -> pd.DataFrame:
    """Read the reference feature artifact logged during the winning training run."""
    path = mlflow.artifacts.download_artifacts(
        run_id=run_id,
        artifact_path="reference/reference_features.csv",
    )
    reference = pd.read_csv(path)
    missing = sorted(set(DRIFT_COLUMNS) - set(reference.columns))
    if missing:
        raise ValueError(f"Reference artifact lacks drift columns: {missing}")
    return reference


def realised_mae() -> tuple[float | None, int]:
    """Compare the latest prediction per series/target week with complete realised gold prices."""
    query = """
        WITH latest_pred AS (
            SELECT DISTINCT ON (state, commodity, target_week_start)
                   state, commodity, target_week_start, predicted_price
            FROM ops.predictions_log
            ORDER BY state, commodity, target_week_start, predicted_at DESC, id DESC
        )
        SELECT p.predicted_price, w.avg_modal_price AS actual
        FROM latest_pred AS p
        JOIN gold.gold_weekly_prices AS w
          ON w.state = p.state AND w.commodity = p.commodity AND w.week_start = p.target_week_start
        WHERE w.is_complete_week
    """
    try:
        from sqlalchemy import text

        result = pd.read_sql(text(query), owner_engine())
    except Exception as exc:
        raise RuntimeError(
            "Unable to evaluate ops.predictions_log against gold.gold_weekly_prices"
        ) from exc
    if result.empty:
        return None, 0
    errors = (
        (
            pd.to_numeric(result["predicted_price"], errors="coerce")
            - pd.to_numeric(result["actual"], errors="coerce")
        )
        .abs()
        .dropna()
    )
    if errors.empty:
        return None, 0
    return float(errors.mean()), int(errors.size)


def _manual_drift(
    reference: pd.DataFrame, current: pd.DataFrame
) -> tuple[bool, float, int, dict[str, float]]:
    """Fallback normalized Wasserstein check for environments missing Evidently."""
    from scipy.stats import wasserstein_distance

    distances: dict[str, float] = {}
    drifted = 0
    for column in DRIFT_COLUMNS:
        ref = (
            pd.to_numeric(reference[column], errors="coerce")
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .to_numpy()
        )
        cur = (
            pd.to_numeric(current[column], errors="coerce")
            .replace([np.inf, -np.inf], np.nan)
            .dropna()
            .to_numpy()
        )
        if not len(ref) or not len(cur):
            distances[column] = 0.0
            continue
        scale = float(np.std(ref))
        distance = float(wasserstein_distance(ref, cur))
        normalized = (
            distance / scale if scale > 1e-12 else (0.0 if distance <= 1e-12 else float("inf"))
        )
        distances[column] = normalized
        drifted += normalized > DRIFT_STAT_THRESHOLD
    count = len(DRIFT_COLUMNS)
    share = drifted / count if count else 0.0
    return share > DRIFT_SHARE_THRESHOLD, share, drifted, distances


def _evidently_drift(reference: pd.DataFrame, current: pd.DataFrame):
    """Use Evidently's pinned 0.4 API; return None if unavailable/incompatible."""
    try:
        from evidently import ColumnMapping
        from evidently.metrics import DataDriftTable, DatasetDriftMetric
        from evidently.report import Report

        mapping = ColumnMapping(numerical_features=DRIFT_COLUMNS)
        stat = {"num_stattest": "wasserstein", "num_stattest_threshold": DRIFT_STAT_THRESHOLD}
        report = Report(
            metrics=[
                DatasetDriftMetric(drift_share=DRIFT_SHARE_THRESHOLD, **stat),
                DataDriftTable(**stat),
            ]
        )
        report.run(
            reference_data=reference[DRIFT_COLUMNS].copy(),
            current_data=current[DRIFT_COLUMNS].copy(),
            column_mapping=mapping,
        )
        result = report.as_dict()["metrics"][0]["result"]
        return (
            report,
            bool(result["dataset_drift"]),
            float(result["share_of_drifted_columns"]),
            int(result["number_of_drifted_columns"]),
        )
    except ImportError:
        return None
    except Exception as exc:
        print(
            f"[drift] Evidently check failed; using normalized Wasserstein fallback: {exc}",
            file=sys.stderr,
        )
        return None


def _window(features: pd.DataFrame) -> pd.DataFrame:
    if features.empty:
        raise ValueError("gold.gold_ml_features contains no rows for drift monitoring")
    weeks = sorted(pd.to_datetime(features["week_start"]).drop_duplicates())
    selected = set(weeks[-CURRENT_WEEKS:])
    current = features.loc[pd.to_datetime(features["week_start"]).isin(selected)].copy()
    missing = sorted(set(DRIFT_COLUMNS) - set(current.columns))
    if missing:
        raise ValueError(f"Current feature data lacks drift columns: {missing}")
    return current


def _write_report(
    report,
    reference: pd.DataFrame,
    current: pd.DataFrame,
    distances: dict[str, float] | None,
    drifted: int,
    share: float,
) -> str:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    path = REPORT_DIR / f"drift_report_{timestamp}.html"
    if report is not None:
        report.save_html(str(path))
    else:
        rows = []
        for column in DRIFT_COLUMNS:
            distance = distances.get(column, 0.0) if distances else float("nan")
            rows.append(
                f"<tr><td>{column}</td><td>{distance:.4f}</td><td>{distance > DRIFT_STAT_THRESHOLD}</td></tr>"
            )
        path.write_text(
            "<!doctype html><meta charset='utf-8'><title>GroundedQuery drift report</title>"
            f"<h1>Feature drift</h1><p>Drifted: {drifted}/{len(DRIFT_COLUMNS)}; share={share:.3f}</p>"
            "<p>Normalized Wasserstein distances (fallback report).</p><table border='1'>"
            "<tr><th>Feature</th><th>Distance</th><th>Drifted</th></tr>"
            + "".join(rows)
            + "</table>",
            encoding="utf-8",
        )
    return str(path)


def _log(summary: dict[str, Any]) -> None:
    oplog.insert(
        "drift_log",
        {
            "model_version": summary.get("model_version"),
            "dataset_drift": summary.get("dataset_drift"),
            "share_drifted": summary.get("share_drifted"),
            "n_drifted": summary.get("n_drifted"),
            "realised_mae": summary.get("realised_mae"),
            "train_test_mae": summary.get("train_test_mae"),
            "perf_degradation": summary.get("perf_degradation"),
            "n_matched_predictions": summary.get("n_matched_predictions", 0),
            "retrain_recommended": summary.get("retrain", False),
            "report_path": summary.get("report"),
        },
    )


def check_drift() -> dict[str, Any]:
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    client = MlflowClient()
    champion = get_alias(client, CHAMPION)
    if champion is None:
        return {"retrain": True, "reason": "no champion model exists yet"}

    run = client.get_run(champion.run_id)
    training_mae = run.data.metrics.get("test_mae")
    reference = load_reference(client, champion.run_id)
    current = _window(load_features())
    evidently_result = _evidently_drift(reference, current)
    distances = None
    if evidently_result is None:
        dataset_drift, share_drifted, n_drifted, distances = _manual_drift(reference, current)
        report = None
    else:
        report, dataset_drift, share_drifted, n_drifted = evidently_result
    report_path = _write_report(report, reference, current, distances, n_drifted, share_drifted)

    try:
        mae, matched = realised_mae()
    except RuntimeError as exc:
        print(f"[drift] delayed ground-truth check unavailable: {exc}", file=sys.stderr)
        mae, matched = None, 0
    degradation = None
    if (
        mae is not None
        and training_mae is not None
        and training_mae > 0
        and matched >= MIN_MATCHED_PREDICTIONS
    ):
        degradation = mae / training_mae - 1.0
    performance_bad = degradation is not None and degradation > PERF_DEGRADATION_LIMIT
    forced = os.getenv("FORCE_RETRAIN", "0") == "1"
    retrain = bool(dataset_drift or performance_bad or forced)
    summary = {
        "retrain": retrain,
        "model_version": str(champion.version),
        "dataset_drift": bool(dataset_drift),
        "share_drifted": float(share_drifted),
        "n_drifted": int(n_drifted),
        "realised_mae": mae,
        "train_test_mae": training_mae,
        "perf_degradation": degradation,
        "n_matched_predictions": matched,
        "report": report_path,
        "forced": forced,
    }
    try:
        _log(summary)
    except Exception as exc:
        print(f"[drift] warning: could not write ops.drift_log: {exc}", file=sys.stderr)
    return summary


def main() -> int:
    try:
        summary = check_drift()
    except Exception as exc:
        # Keep Airflow's branch contract intact on transient service outages; don't fabricate a retrain signal.
        summary = {"retrain": False, "error": str(exc), "reason": "drift check unavailable"}
        print(f"[drift] check unavailable: {exc}", file=sys.stderr)
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
