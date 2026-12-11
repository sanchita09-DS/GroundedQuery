"""Fetch current Agmarknet mandi price records from data.gov.in into bronze.

Examples::
    python -m ingestion.fetch_agmarknet
    python -m ingestion.fetch_agmarknet --max 500
"""

import argparse
import os
import re
import time
from typing import Any

import pandas as pd
import requests

from ingestion.bronze import RAW_COLUMNS, append_to_bronze

BASE_URL = "https://api.data.gov.in/resource/{rid}"
DEFAULT_RESOURCE_ID = "9ef84268-d588-465a-a308-a864a43d0070"
_PAGE_SIZE = 500

# API headings vary; aliases collapse known spellings to our raw-table contract.
_FIELD_ALIASES = {
    "state_name": "state",
    "district_name": "district",
    "market_name": "market",
    "commodity_name": "commodity",
    "variety_name": "variety",
    "grade_name": "grade",
    "arrival_date": "arrival_date",
    "min_price": "min_price",
    "max_price": "max_price",
    "modal_price": "modal_price",
    "modalprice": "modal_price",
}


def _column_key(column: Any) -> str:
    value = str(column).strip().lower().replace("_x0020_", "_")
    value = re.sub(r"[^a-z0-9]+", "_", value).strip("_")
    return _FIELD_ALIASES.get(value, value)


def normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize API column spelling (spaces, case, encoded spaces, aliases)."""
    result = df.copy()
    result.columns = [_column_key(column) for column in result.columns]
    # If aliases yield repeated canonical names, retain the leftmost non-null value.
    if result.columns.duplicated().any():
        merged: dict[str, pd.Series] = {}
        for column in dict.fromkeys(result.columns):
            matches = result.loc[:, result.columns == column]
            merged[column] = matches.bfill(axis=1).iloc[:, 0]
        result = pd.DataFrame(merged, index=df.index)
    return result


def fetch_page(
    api_key: str, rid: str, offset: int, limit: int, retries: int = 4, timeout: int = 60
) -> dict[str, Any]:
    """Fetch one page, retrying transient HTTP/network/JSON failures."""
    if retries < 1 or limit < 1 or offset < 0:
        raise ValueError("retries and limit must be positive; offset cannot be negative")
    params = {"api-key": api_key, "format": "json", "offset": offset, "limit": limit}
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(BASE_URL.format(rid=rid), params=params, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("API response was not a JSON object")
            if "records" not in payload and payload.get("error"):
                raise RuntimeError(f"data.gov.in API error: {payload['error']}")
            return payload
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < retries:
                wait = min(2**attempt, 30)
                print(f"[fetch] attempt {attempt}/{retries} failed: {exc}; retrying in {wait}s")
                time.sleep(wait)
    raise RuntimeError(f"data.gov.in API unavailable after {retries} attempts") from last_error


def fetch_all(
    api_key: str, rid: str, limit: int = _PAGE_SIZE, max_records: int | None = None
) -> pd.DataFrame:
    """Fetch pages until exhausted, honoring the optional record cap."""
    if max_records is not None and max_records <= 0:
        raise ValueError("max_records must be positive when provided")
    frames: list[pd.DataFrame] = []
    offset = 0
    while max_records is None or offset < max_records:
        page_limit = min(limit, max_records - offset) if max_records is not None else limit
        payload = fetch_page(api_key, rid, offset, page_limit)
        records = payload.get("records") or []
        if not isinstance(records, list):
            raise RuntimeError("data.gov.in response field 'records' is not a list")
        if not records:
            break
        frames.append(pd.DataFrame.from_records(records))
        offset += len(records)
        print(
            f"[fetch] got {offset} records so far (total reported: {payload.get('total', 'unknown')})"
        )
        if len(records) < page_limit:
            break
    if not frames:
        return pd.DataFrame(columns=RAW_COLUMNS)
    frame = normalise_columns(pd.concat(frames, ignore_index=True, sort=False))
    return frame.reindex(columns=RAW_COLUMNS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max",
        dest="max_records",
        type=int,
        default=None,
        help="stop after N records (useful for a quick connectivity test)",
    )
    parser.add_argument("--page-size", type=int, default=_PAGE_SIZE)
    args = parser.parse_args(argv)
    if args.page_size < 1:
        parser.error("--page-size must be positive")

    api_key = os.getenv("DATA_GOV_API_KEY", "").strip()
    if not api_key or api_key.startswith("PASTE"):
        raise SystemExit(
            "Set DATA_GOV_API_KEY in the runtime environment (free key from data.gov.in)."
        )
    rid = os.getenv("MANDI_RESOURCE_ID", DEFAULT_RESOURCE_ID).strip()
    if not rid:
        raise SystemExit("MANDI_RESOURCE_ID cannot be empty")

    frame = fetch_all(api_key, rid, limit=args.page_size, max_records=args.max_records)
    if frame.empty:
        raise SystemExit("API returned 0 rows - failing loudly so Airflow records a failed task.")
    written = append_to_bronze(frame, source="data.gov.in")
    print(f"[bronze] appended {written} rows to bronze.mandi_prices_raw")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
