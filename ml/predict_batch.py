"""Score the latest feature week with the champion and persist forecasts and audit predictions."""

from __future__ import annotations

import argparse
import sys

import mlflow
import pandas as pd
from mlflow.tracking import MlflowClient

from common import oplog
from common.db import owner_engine
from ml.config import CHAMPION, MLFLOW_TRACKING_URI, MODEL_NAME
from ml.data import load_features, prepare_X
from ml.promote import get_alias


def score_latest() -> int:
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    champion = get_alias(MlflowClient(), CHAMPION)
    if champion is None:
        raise ValueError("No champion model. Train and promote one first.")
    version = str(champion.version)
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@{CHAMPION}")
    frame = load_features()
    if frame.empty:
        raise ValueError("gold.gold_ml_features contains no rows to forecast")
    latest_week = frame["week_start"].max()
    latest = frame.loc[frame["week_start"] == latest_week].copy()
    if latest.empty:
        raise ValueError("No rows available for the latest feature week")
    latest["predicted_price"] = pd.Series(
        model.predict(prepare_X(latest)),
        index=latest.index,
        dtype="float64",
    ).round(2)
    latest["forecast_for_week_start"] = (latest["week_start"] + pd.Timedelta(days=7)).dt.date
    scored_at = pd.Timestamp.now(tz="UTC")

    forecasts = latest[
        ["state", "commodity", "forecast_for_week_start", "predicted_price", "price_t"]
    ].rename(
        columns={"price_t": "latest_week_avg_price"},
    )
    forecasts["model_version"] = version
    forecasts["scored_at"] = scored_at
    engine = owner_engine()
    # This table is a replaceable current snapshot, while the ops table remains append-only history.
    forecasts.to_sql(
        "price_forecasts", engine, schema="gold", if_exists="replace", index=False, method="multi"
    )

    log = pd.DataFrame(
        {
            "source": "batch",
            "model_name": MODEL_NAME,
            "model_version": version,
            "state": latest["state"].to_numpy(),
            "commodity": latest["commodity"].to_numpy(),
            "features_week_start": latest["week_start"].dt.date.to_numpy(),
            "target_week_start": latest["forecast_for_week_start"].to_numpy(),
            "predicted_price": latest["predicted_price"].to_numpy(),
        }
    )
    # ops.insert ensures the canonical ops table exists; insert rows independently for append-only history.
    oplog.ensure_tables()
    log.to_sql(
        "predictions_log", engine, schema="ops", if_exists="append", index=False, method="multi"
    )
    print(
        f"[predict] scored {len(latest)} series with model v{version} for week starting "
        f"{latest['forecast_for_week_start'].iloc[0]}"
    )
    return len(latest)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-if-no-champion", action="store_true")
    args = parser.parse_args(argv)
    try:
        score_latest()
    except ValueError as exc:
        if args.skip_if_no_champion and str(exc).startswith("No champion model"):
            print("[predict] no champion model yet - skipping")
            return 0
        print(f"[predict] failed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[predict] failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
