#!/usr/bin/env python3
"""Verify the local UI and its backend contracts after Docker Compose startup."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
UI_URL = os.getenv("UI_URL", "http://localhost:8501").rstrip("/")
AGENT_URL = os.getenv("AGENT_API_URL", "http://localhost:8002").rstrip("/")
MODEL_URL = os.getenv("MODEL_API_URL", "http://localhost:8001").rstrip("/")


def _local_token() -> str:
    token = os.getenv("AGENT_API_TOKEN", "")
    env_file = ROOT / ".env"
    if token or not env_file.is_file():
        return token
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "AGENT_API_TOKEN":
            return value.strip().strip("\"'")
    return ""


def _request(url: str, payload: dict | None = None, token: str = ""):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    with urlopen(request, timeout=8) as response:
        return response.status, response.read().decode("utf-8", errors="replace")


def _wait(url: str, timeout_seconds: int, *, token: str = ""):
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            return _request(url, token=token)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(2)
    raise RuntimeError(f"{url} did not respond within {timeout_seconds}s: {last_error}")


def main() -> int:
    token = _local_token()
    try:
        ui_status, ui_body = _wait(f"{UI_URL}/_stcore/health", 60)
        if ui_status != 200 or "ok" not in ui_body.lower():
            raise RuntimeError(f"Streamlit health check failed: HTTP {ui_status} {ui_body[:200]}")
        print(f"PASS Streamlit UI: {UI_URL}")

        _, agent_body = _wait(f"{AGENT_URL}/health", 60)
        agent = json.loads(agent_body)
        if agent.get("database") != "ok":
            raise RuntimeError(f"Agent read-only DB connection is not healthy: {agent}")
        print("PASS Agent API database: agent_ro connected")

        _, operations_body = _wait(f"{AGENT_URL}/operations", 30, token=token)
        operations = json.loads(operations_body)
        required_sections = {"pipeline_runs", "promotions", "drift_checks"}
        if set(operations) != required_sections:
            raise RuntimeError(f"Unexpected operations sections: {sorted(operations)}")
        unavailable = [name for name, value in operations.items() if value.get("status") != "ok"]
        if unavailable:
            raise RuntimeError(f"Operations read-only connection/queries failed: {unavailable}")
        print("PASS Operations dashboard: ops_ro can query the ops audit sections")

        _, model_body = _wait(f"{MODEL_URL}/health", 60)
        model = json.loads(model_body)
        if model.get("status") != "ok" or not model.get("model_loaded"):
            raise RuntimeError(f"Forecast model is not loaded: {model}")
        _, forecast_body = _request(
            f"{MODEL_URL}/predict", {"state": "Karnataka", "commodity": "Onion"}
        )
        forecast = json.loads(forecast_body)
        if (
            not forecast.get("forecast_for_week_start")
            or forecast.get("predicted_price_rs_per_quintal") is None
        ):
            raise RuntimeError(f"Forecast response is incomplete: {forecast}")
        print(
            "PASS Forecast API: "
            f"{forecast['commodity']} in {forecast['state']} for "
            f"{forecast['forecast_for_week_start']}"
        )
        return 0
    except (HTTPError, URLError, TimeoutError, OSError, RuntimeError, ValueError) as exc:
        print(f"FAIL local smoke check: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
