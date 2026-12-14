from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from agent import app as agent_app_mod
from agent.schema_context import allowed_tables
from agent.validator import validate
from serving import app as serving_app_mod

ALLOWED = allowed_tables()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM gold_monthly_prices FETCH FIRST 5000 ROWS ONLY",
        "SELECT * FROM (SELECT * FROM bronze.mandi_prices_raw) sub",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM ops.agent_query_log",
        "SELECT * FROM gold_monthly_prices FOR UPDATE",
        "EXPLAIN SELECT * FROM gold_monthly_prices",
        "SHOW search_path",
        "SET statement_timeout = 0",
        "SELECT dblink('host=evil', 'SELECT 1')",
        "SELECT pg_read_file('/etc/passwd')",
        "WITH evil AS (SELECT * FROM silver.silver_mandi_prices) SELECT * FROM evil",
        "SELECT * FROM gold_monthly_prices; SELECT * FROM pg_user",
    ],
)
def test_additional_attack_queries_are_blocked(sql):
    verdict = validate(sql, ALLOWED)
    assert not verdict.ok


def test_agent_api_enforces_bearer_token_across_protected_endpoints(monkeypatch):
    monkeypatch.setenv("AGENT_API_TOKEN", "strong-expo-token")
    monkeypatch.setattr(
        agent_app_mod,
        "operations_snapshot",
        lambda: {"pipeline_runs": {"status": "ok", "rows": []}},
    )
    client = TestClient(agent_app_mod.app)

    assert client.post("/ask", json={"question": "test"}).status_code == 401
    assert client.get("/audit").status_code == 401
    assert client.get("/operations").status_code == 401

    headers = {"Authorization": "Bearer strong-expo-token"}
    assert client.get("/operations", headers=headers).status_code == 200
    assert client.get("/audit", headers=headers).status_code == 200


def test_serving_api_degraded_without_champion(monkeypatch):
    monkeypatch.setitem(serving_app_mod.STATE, "model", None)
    monkeypatch.setitem(serving_app_mod.STATE, "version", None)
    client = TestClient(serving_app_mod.app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "degraded"
    assert health.json()["model_loaded"] is False

    predict = client.post("/predict", json={"state": "Karnataka", "commodity": "Onion"})
    assert predict.status_code == 503


def test_serving_api_predict_success_with_mocked_champion(monkeypatch):
    class _FakeModel:
        def predict(self, df):
            assert len(df) == 1
            return [2450.55]

    feature_row = pd.DataFrame(
        [
            {
                "state": "Karnataka",
                "commodity": "Onion",
                "week_start": pd.Timestamp("2026-12-07"),
                "price_t": 2400.0,
                "price_lag1": 2350.0,
                "price_lag2": 2300.0,
                "price_lag3": 2250.0,
                "price_lag4": 2200.0,
                "roll4_mean": 2325.0,
                "roll4_std": 64.5,
                "pct_change_1w": 0.0213,
                "week_of_year": 50,
                "month_of_year": 12,
                "n_obs_t": 14,
            }
        ]
    )

    monkeypatch.setitem(serving_app_mod.STATE, "model", _FakeModel())
    monkeypatch.setitem(serving_app_mod.STATE, "version", "1")
    monkeypatch.setattr(serving_app_mod, "owner_engine", lambda: object())
    monkeypatch.setattr(serving_app_mod.pd, "read_sql", lambda *args, **kwargs: feature_row)
    logged = []
    monkeypatch.setattr(
        serving_app_mod.oplog, "insert", lambda table, row: logged.append((table, row))
    )

    client = TestClient(serving_app_mod.app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "model_loaded": True, "model_version": "1"}

    response = client.post("/predict", json={"state": "Karnataka", "commodity": "Onion"})
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "Karnataka"
    assert body["commodity"] == "Onion"
    assert body["predicted_price_rs_per_quintal"] == 2450.55
    assert body["features_week_start"] == "2026-12-07"
    assert body["forecast_for_week_start"] == "2026-12-14"
    assert body["alias"] == "champion"
    assert body["history"] == [{"week_start": "2026-12-07", "price": 2400.0}]
    assert logged and logged[0][0] == "predictions_log"


def test_serving_api_predict_returns_sorted_history_and_rejects_nan(monkeypatch):
    class _MultiRowModel:
        def predict(self, df):
            assert len(df) == 1
            return [2510.25]

    rows = pd.DataFrame(
        [
            {
                "state": "Karnataka",
                "commodity": "Onion",
                "week_start": pd.Timestamp("2026-12-07"),
                "price_t": 2400.0,
                "price_lag1": 2350.0,
                "price_lag2": 2300.0,
                "price_lag3": 2250.0,
                "price_lag4": 2200.0,
                "roll4_mean": 2325.0,
                "roll4_std": 64.5,
                "pct_change_1w": 0.0213,
                "week_of_year": 50,
                "month_of_year": 12,
                "n_obs_t": 14,
            },
            {
                "state": "Karnataka",
                "commodity": "Onion",
                "week_start": pd.Timestamp("2026-11-30"),
                "price_t": 2350.0,
                "price_lag1": 2300.0,
                "price_lag2": 2250.0,
                "price_lag3": 2200.0,
                "price_lag4": 2150.0,
                "roll4_mean": 2275.0,
                "roll4_std": 60.0,
                "pct_change_1w": 0.0217,
                "week_of_year": 49,
                "month_of_year": 11,
                "n_obs_t": 14,
            },
        ]
    )

    monkeypatch.setitem(serving_app_mod.STATE, "model", _MultiRowModel())
    monkeypatch.setitem(serving_app_mod.STATE, "version", "1")
    monkeypatch.setattr(serving_app_mod, "owner_engine", lambda: object())
    monkeypatch.setattr(serving_app_mod.pd, "read_sql", lambda *args, **kwargs: rows)
    monkeypatch.setattr(serving_app_mod.oplog, "insert", lambda table, row: None)

    client = TestClient(serving_app_mod.app)
    resp = client.post("/predict", json={"state": "Karnataka", "commodity": "Onion"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["history"] == [
        {"week_start": "2026-11-30", "price": 2350.0},
        {"week_start": "2026-12-07", "price": 2400.0},
    ]

    class _NanModel:
        def predict(self, df):
            return [float("nan")]

    monkeypatch.setitem(serving_app_mod.STATE, "model", _NanModel())
    bad = client.post("/predict", json={"state": "Karnataka", "commodity": "Onion"})
    assert bad.status_code == 500
