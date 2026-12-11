"""Candidate quality gate and champion/challenger promotion.

A candidate is promoted only when it beats the naive forecast, meets the MAPE limit, and is no worse
than the existing champion on the same current temporal holdout.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import mlflow
import numpy as np
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from common import oplog
from ml.config import (
    CANDIDATE,
    CHAMPION,
    MAX_MAPE,
    MLFLOW_TRACKING_URI,
    MODEL_NAME,
    MUST_BEAT_NAIVE_BY,
    TARGET,
    TEST_WEEKS,
)
from ml.data import load_features, prepare_X, temporal_split


def get_alias(client: MlflowClient, alias: str):
    """Return an alias version or None only when the alias is genuinely absent."""
    try:
        return client.get_model_version_by_alias(MODEL_NAME, alias)
    except MlflowException as exc:
        message = str(exc).lower()
        code = getattr(exc, "error_code", "")
        if "not found" in message or code == "RESOURCE_DOES_NOT_EXIST":
            return None
        raise


def _mape(y: np.ndarray, prediction: np.ndarray) -> float:
    valid = np.abs(y) > np.finfo(float).eps
    return float(np.mean(np.abs((y[valid] - prediction[valid]) / y[valid]))) if valid.any() else 0.0


def eval_on_current_holdout(version: str) -> tuple[float, float, float]:
    """Evaluate a registry version and the naive baseline on one identical recent holdout."""
    frame = load_features()
    _, test = temporal_split(frame, TEST_WEEKS)
    if test.empty:
        raise ValueError("No labelled rows in the temporal evaluation holdout")
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}/{version}")
    prediction = np.asarray(model.predict(prepare_X(test)), dtype=float).reshape(-1)
    y = test[TARGET].astype(float).to_numpy()
    naive_prediction = test["price_t"].astype(float).to_numpy()
    return (
        float(np.mean(np.abs(y - prediction))),
        _mape(y, prediction),
        float(np.mean(np.abs(y - naive_prediction))),
    )


def decide_and_promote() -> dict[str, Any]:
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    client = MlflowClient()
    candidate = get_alias(client, CANDIDATE)
    if candidate is None:
        raise ValueError("No candidate model registered. Run `python -m ml.train` first.")
    champion = get_alias(client, CHAMPION)
    candidate_mae, candidate_mape, naive_mae = eval_on_current_holdout(candidate.version)

    reasons: list[str] = []
    accepted = True
    required_mae = naive_mae * (1.0 - MUST_BEAT_NAIVE_BY)
    if candidate_mae >= required_mae:
        accepted = False
        reasons.append(f"does not beat naive baseline ({candidate_mae:.1f} >= {required_mae:.1f})")
    if candidate_mape >= MAX_MAPE:
        accepted = False
        reasons.append(f"MAPE {candidate_mape:.3f} is not below limit {MAX_MAPE:.3f}")

    champion_mae = None
    if champion is not None and str(champion.version) != str(candidate.version):
        champion_mae, _, _ = eval_on_current_holdout(champion.version)
        if candidate_mae > champion_mae:
            accepted = False
            reasons.append(
                f"worse than champion v{champion.version} ({candidate_mae:.1f} > {champion_mae:.1f})"
            )
    if accepted:
        client.set_registered_model_alias(MODEL_NAME, CHAMPION, candidate.version)
        reasons.append("passed all checks")

    decision = {
        "candidate_version": str(candidate.version),
        "champion_version": str(candidate.version)
        if accepted
        else (str(champion.version) if champion else None),
        "candidate_mae": candidate_mae,
        "candidate_mape": candidate_mape,
        "champion_mae": champion_mae,
        "naive_mae": naive_mae,
        "promoted": accepted,
        "reason": "; ".join(reasons),
    }
    try:
        oplog.insert(
            "model_promotion_log",
            {
                "candidate_version": str(candidate.version),
                "champion_version": decision["champion_version"],
                "candidate_mae": candidate_mae,
                "champion_mae": champion_mae,
                "naive_mae": naive_mae,
                "promoted": accepted,
                "reason": decision["reason"],
            },
        )
    except Exception as exc:
        # Registry promotion is authoritative; report the audit-store outage without hiding the decision.
        print(f"[promote] warning: could not write ops.model_promotion_log: {exc}", file=sys.stderr)
    print(json.dumps(decision, sort_keys=True))
    return decision


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fail-on-reject", action="store_true", help="exit nonzero if candidate is rejected"
    )
    args = parser.parse_args(argv)
    try:
        decision = decide_and_promote()
    except Exception as exc:
        print(f"[promote] failed: {exc}", file=sys.stderr)
        return 1
    return 1 if args.fail_on_reject and not decision["promoted"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
