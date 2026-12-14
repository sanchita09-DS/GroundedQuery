"""FastAPI service for price forecasts from the current MLflow champion.

Run: ``uvicorn serving.app:app --host 0.0.0.0 --port 8001``.
"""

from __future__ import annotations

import math
import sys
from contextlib import asynccontextmanager
from threading import RLock

import mlflow
import pandas as pd
from fastapi import FastAPI, HTTPException
from mlflow.tracking import MlflowClient
from pydantic import BaseModel, Field
from sqlalchemy import text

from common import oplog
from common.db import owner_engine
from ml.config import CHAMPION, MLFLOW_TRACKING_URI, MODEL_NAME
from ml.data import prepare_X

STATE: dict[str, object | None] = {"model": None, "version": None}
_STATE_LOCK = RLock()


def _load_champion() -> str:
    """Load the alias target first; only replace in-memory state after successful deserialization."""
    mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
    client = MlflowClient()
    model_version = client.get_model_version_by_alias(MODEL_NAME, CHAMPION)
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@{CHAMPION}")
    with _STATE_LOCK:
        STATE["model"] = model
        STATE["version"] = str(model_version.version)
    return str(model_version.version)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        _load_champion()
    except Exception as exc:
        # Keep the API process alive for liveness checks and return 503 until a champion is ready.
        print(f"[serving] no champion model loaded: {exc}", file=sys.stderr)
    yield


app = FastAPI(title="GroundedQuery Model API", version="1.0.0", lifespan=lifespan)


class PredictRequest(BaseModel):
    state: str = Field(min_length=1, max_length=120)
    commodity: str = Field(min_length=1, max_length=120)


@app.get("/health")
def health() -> dict[str, object | None]:
    with _STATE_LOCK:
        loaded = STATE["model"] is not None
        return {
            "status": "ok" if loaded else "degraded",
            "model_loaded": loaded,
            "model_version": STATE["version"],
        }


@app.get("/model-info")
def model_info() -> dict[str, object]:
    with _STATE_LOCK:
        if STATE["model"] is None:
            raise HTTPException(status_code=503, detail="No champion model loaded")
        loaded_version = str(STATE["version"])
    try:
        mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
        current = MlflowClient().get_model_version_by_alias(MODEL_NAME, CHAMPION)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"MLflow registry unavailable: {exc}") from exc
    return {
        "name": MODEL_NAME,
        "version": loaded_version,
        "registry_champion_version": str(current.version),
        "run_id": current.run_id,
        "tags": current.tags or {},
    }


@app.post("/reload")
def reload_model() -> dict[str, object]:
    try:
        version = _load_champion()
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"Could not load champion model: {exc}"
        ) from exc
    return {"reloaded": True, "model_version": version}


@app.post("/predict")
def predict(request: PredictRequest) -> dict[str, object]:
    with _STATE_LOCK:
        model = STATE["model"]
        version = STATE["version"]
    if model is None or version is None:
        raise HTTPException(
            status_code=503, detail="No champion model loaded. Train and promote one first."
        )

    query = text("""
        SELECT * FROM gold.gold_ml_features
        WHERE lower(state) = lower(:state) AND lower(commodity) = lower(:commodity)
        ORDER BY week_start DESC LIMIT 26
    """)
    try:
        row = pd.read_sql(
            query, owner_engine(), params={"state": request.state, "commodity": request.commodity}
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Feature database unavailable: {exc}") from exc
    if row.empty:
        raise HTTPException(
            status_code=404, detail=f"No feature data for {request.state} / {request.commodity}"
        )

    latest = row.iloc[[0]]
    try:
        prediction = float(model.predict(prepare_X(latest))[0])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Model prediction failed: {exc}") from exc
    if not math.isfinite(prediction):
        raise HTTPException(status_code=500, detail="Model returned a non-finite prediction")
    latest_price = float(latest["price_t"].iloc[0])
    if not math.isfinite(latest_price):
        raise HTTPException(status_code=500, detail="Latest feature price is non-finite")
    feature_week = pd.Timestamp(latest["week_start"].iloc[0])
    target_week = (feature_week + pd.Timedelta(days=7)).date()
    history_rows = row.sort_values("week_start", ascending=True)
    history = [
        {
            "week_start": str(pd.Timestamp(item["week_start"]).date()),
            "price": round(float(item["price_t"]), 2),
        }
        for _, item in history_rows.iterrows()
        if pd.notna(item["price_t"]) and math.isfinite(float(item["price_t"]))
    ]
    response = {
        "state": str(latest["state"].iloc[0]),
        "commodity": str(latest["commodity"].iloc[0]),
        "features_week_start": str(feature_week.date()),
        "forecast_for_week_start": str(target_week),
        "predicted_price_rs_per_quintal": round(prediction, 2),
        "latest_week_avg_price": latest_price,
        "model_version": str(version),
        "alias": CHAMPION,
        "history": history,
    }
    try:
        oplog.insert(
            "predictions_log",
            {
                "source": "api",
                "model_name": MODEL_NAME,
                "model_version": str(version),
                "state": response["state"],
                "commodity": response["commodity"],
                "features_week_start": feature_week.date(),
                "target_week_start": target_week,
                "predicted_price": response["predicted_price_rs_per_quintal"],
            },
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail=f"Prediction logging unavailable: {exc}"
        ) from exc
    return response
