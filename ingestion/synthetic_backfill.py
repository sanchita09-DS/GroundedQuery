"""Generate realistic-but-messy synthetic mandi history and load it into bronze.

The public API contains only current snapshots, so the synthetic backfill makes
all transformations and model workflows usable on day one. Rows are tagged
``_source='synthetic'`` and can be removed with a targeted DELETE if desired.
"""

import argparse
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ingestion.bronze import append_to_bronze

# base price (Rs/quintal), seasonal amplitude, day-of-year peak
COMMODITIES = {
    "Onion": (2200, 0.35, 300),
    "Tomato": (2600, 0.45, 180),
    "Potato": (1800, 0.20, 90),
    "Wheat": (2300, 0.06, 120),
    "Rice": (3400, 0.05, 250),
    "Cabbage": (1500, 0.30, 330),
    "Brinjal": (2400, 0.28, 200),
    "Green Chilli": (4200, 0.32, 150),
}
STATES = {
    "Karnataka": (1.00, ["Bangalore", "Hubli"]),
    "Maharashtra": (0.95, ["Pune", "Nashik"]),
    "Tamil Nadu": (1.05, ["Chennai", "Coimbatore"]),
    "Uttar Pradesh": (0.92, ["Lucknow", "Agra"]),
    "Gujarat": (0.97, ["Ahmedabad", "Rajkot"]),
    "West Bengal": (1.08, ["Kolkata", "Siliguri"]),
}
DIRTY_STATE = {
    "Karnataka": ["Karnataka", "KARNATAKA", "karnataka "],
    "Tamil Nadu": ["Tamil Nadu", "Tamilnadu", "TAMIL NADU"],
    "West Bengal": ["West Bengal", "West bengal", "WEST BENGAL"],
}


def build(days: int = 730, seed: int = 42, *, end_date: date | None = None) -> pd.DataFrame:
    """Build a reproducible history frame (no database I/O)."""
    if days < 1:
        raise ValueError("days must be at least 1")
    rng = np.random.default_rng(seed)
    last_day = end_date or (date.today() - timedelta(days=1))
    start_day = last_day - timedelta(days=days - 1)
    rows: list[tuple[str, str, str, date, float, int]] = []
    month_indexes: set[int] = set()

    for day_offset in range(days):
        current = start_day + timedelta(days=day_offset)
        day_of_year = current.timetuple().tm_yday
        month_index = current.year * 12 + current.month
        month_indexes.add(month_index)
        for commodity, (base, amplitude, peak_day) in COMMODITIES.items():
            season = 1 + amplitude * np.cos(2 * np.pi * (day_of_year - peak_day) / 365)
            for state, (state_factor, markets) in STATES.items():
                for market in markets:
                    if rng.random() < 0.08:  # realistic missing market-day observations
                        continue
                    modal = base * season * state_factor * rng.normal(1.0, 0.025)
                    rows.append((state, market, commodity, current, float(modal), month_index))

    if not rows:
        return pd.DataFrame(
            columns=[
                "state",
                "district",
                "market",
                "commodity",
                "variety",
                "grade",
                "arrival_date",
                "min_price",
                "max_price",
                "modal_price",
            ]
        )
    raw = pd.DataFrame(rows, columns=["state", "market", "commodity", "day", "modal", "month_idx"])

    # Shared month-to-month random walk by state/commodity, producing momentum.
    months = sorted(month_indexes)
    month_to_position = {month: index for index, month in enumerate(months)}
    groups = raw[["state", "commodity"]].drop_duplicates()
    shock_map: dict[tuple[str, str], np.ndarray] = {}
    for state, commodity in groups.itertuples(index=False, name=None):
        shock_map[(state, commodity)] = np.cumsum(rng.normal(0, 0.03, size=len(months)))
    shock = np.fromiter(
        (
            shock_map[(state, commodity)][month_to_position[month]]
            for state, commodity, month in raw[["state", "commodity", "month_idx"]].itertuples(
                index=False, name=None
            )
        ),
        dtype=float,
        count=len(raw),
    )
    modal = raw["modal"].to_numpy() * np.exp(shock)
    out = pd.DataFrame(
        {
            "state": raw["state"],
            "district": raw["market"],
            "market": raw["market"],
            "commodity": raw["commodity"],
            "variety": "Other",
            "grade": "FAQ",
            "arrival_date": raw["day"].map(lambda day: day.strftime("%d/%m/%Y")),
            "modal_price": np.rint(modal).astype(np.int64).astype(str),
            "min_price": np.rint(modal * 0.92).astype(np.int64).astype(str),
            "max_price": np.rint(modal * 1.08).astype(np.int64).astype(str),
        }
    )

    # Add plausible label variation, exact duplicate rows, and corrupt values.
    for canonical, variants in DIRTY_STATE.items():
        mask = out["state"].eq(canonical)
        out.loc[mask, "state"] = rng.choice(variants, size=int(mask.sum()))
    out = pd.concat([out, out.sample(frac=0.015, random_state=seed)], ignore_index=True)
    n_bad = max(1, int(len(out) * 0.002)) if len(out) else 0
    bad_rows = rng.choice(out.index.to_numpy(), size=n_bad, replace=False)
    half = n_bad // 2
    out.loc[bad_rows[:half], "modal_price"] = "0"
    out.loc[bad_rows[half:], "modal_price"] = "NA"
    upper = rng.random(len(out)) < 0.01
    out.loc[upper, "commodity"] = out.loc[upper, "commodity"].str.upper()
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--seed", type=int, default=42, help="random seed for repeatable backfills")
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")
    frame = build(args.days, seed=args.seed)
    count = append_to_bronze(frame, source="synthetic")
    print(f"[bronze] appended {count} synthetic rows covering the last {args.days} days")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
