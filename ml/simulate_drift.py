"""Inject or remove tagged synthetic market-shock rows for an end-to-end drift demonstration."""

from __future__ import annotations

import argparse
import sys

import pandas as pd
from sqlalchemy import text

from common.db import owner_engine


def simulate(multiplier: float = 1.5, weeks: int = 8, undo: bool = False) -> int:
    if multiplier <= 0:
        raise ValueError("multiplier must be positive")
    if weeks < 1:
        raise ValueError("weeks must be at least 1")
    engine = owner_engine()
    if undo:
        with engine.begin() as connection:
            result = connection.execute(
                text("DELETE FROM bronze.mandi_prices_raw WHERE _source = :source"),
                {"source": "drift_sim"},
            )
        return int(result.rowcount or 0)

    from ingestion.bronze import RAW_COLUMNS, append_to_bronze

    query = text("""
        SELECT * FROM silver.silver_mandi_prices
        WHERE arrival_date >= (
            SELECT max(arrival_date) - make_interval(days => :days) FROM silver.silver_mandi_prices
        )
        ORDER BY arrival_date, market, commodity
    """)
    frame = pd.read_sql(query, engine, params={"days": weeks * 7})
    if frame.empty:
        raise ValueError("No recent silver.silver_mandi_prices rows available to simulate a shock")
    for column in ("min_price", "max_price", "modal_price"):
        if column in frame.columns:
            frame[column] = (pd.to_numeric(frame[column], errors="coerce") * multiplier).round(2)
    if "arrival_date" in frame.columns:
        frame["arrival_date"] = pd.to_datetime(frame["arrival_date"], errors="coerce").dt.strftime(
            "%Y-%m-%d"
        )
    missing = sorted(set(RAW_COLUMNS) - set(frame.columns))
    if missing:
        raise ValueError(
            f"Silver source cannot be copied to bronze; missing raw columns: {missing}"
        )
    inserted = append_to_bronze(frame[RAW_COLUMNS], source="drift_sim")
    return int(inserted)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--multiplier", type=float, default=1.5)
    parser.add_argument("--weeks", type=int, default=8)
    parser.add_argument(
        "--undo", action="store_true", help="remove all rows tagged source=drift_sim"
    )
    args = parser.parse_args(argv)
    try:
        affected = simulate(args.multiplier, args.weeks, args.undo)
    except Exception as exc:
        print(f"[simulate-drift] failed: {exc}", file=sys.stderr)
        return 1
    action = "removed" if args.undo else "injected"
    print(
        f"[simulate-drift] {action} {affected} rows"
        + ("" if args.undo else f" (multiplier={args.multiplier})")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
