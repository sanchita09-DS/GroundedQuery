"""Schema and value grounding for the Text-to-SQL prompt."""

from __future__ import annotations

from agent.db import execute_readonly

# This is intentionally a curated allowlist, not whatever happens to exist in the database.
# Hidden model-feature, bronze, silver, and system tables are never disclosed to the LLM.
GOLD_TABLES: dict[str, tuple[str, str]] = {
    "gold_monthly_prices": (
        "Monthly state/commodity price observations. Filter to is_complete_month for complete-month questions.",
        "state, commodity, month_start, avg_modal_price, mom_pct_change, is_complete_month",
    ),
    "gold_weekly_prices": (
        "Weekly state/commodity price observations. Filter to is_complete_week for complete-week questions.",
        "state, commodity, week_start, avg_modal_price, is_complete_week",
    ),
    "gold_price_movers": (
        "Month-over-month state and commodity movers. Lower rank_rise means a larger rise; lower rank_fall means a larger fall.",
        "state, commodity, mom_pct_change, rank_rise, rank_fall",
    ),
    "price_forecasts": (
        "Forecast output for state and commodity. Use predicted_price for the next forecast value.",
        "state, commodity, predicted_price, forecast_for_week_start",
    ),
}

DESCRIPTIONS = {table: description for table, (description, _columns) in GOLD_TABLES.items()}


def allowed_tables() -> set[str]:
    return set(GOLD_TABLES)


def schema_text() -> str:
    lines = ["Only these curated gold tables may be queried:"]
    for table, (description, columns) in GOLD_TABLES.items():
        lines.append(f"- gold.{table}({columns}): {description}")
    lines.append(
        "Do not invent table names or columns. Never query system, bronze, silver, or feature tables."
    )
    return "\n".join(lines)


def dataset_facts() -> str:
    """Fetch current spellings and latest complete periods without failing the whole prompt."""
    try:
        _, states = execute_readonly(
            "SELECT DISTINCT state FROM gold.gold_monthly_prices WHERE state IS NOT NULL ORDER BY state LIMIT 40"
        )
        _, commodities = execute_readonly(
            "SELECT DISTINCT commodity FROM gold.gold_monthly_prices WHERE commodity IS NOT NULL ORDER BY commodity LIMIT 60"
        )
        _, latest_month = execute_readonly(
            "SELECT max(month_start) FROM gold.gold_monthly_prices WHERE is_complete_month"
        )
        _, latest_week = execute_readonly(
            "SELECT max(week_start) FROM gold.gold_weekly_prices WHERE is_complete_week"
        )
        state_values = ", ".join(str(row[0]) for row in states) or "none available"
        commodity_values = ", ".join(str(row[0]) for row in commodities) or "none available"
        month_value = latest_month[0][0] if latest_month and latest_month[0][0] else "not available"
        week_value = latest_week[0][0] if latest_week and latest_week[0][0] else "not available"
        return (
            f"Live database values (use exact spelling): states={state_values}; commodities={commodity_values}. "
            f"Latest complete month={month_value}; latest complete week={week_value}."
        )
    except Exception:
        return (
            "Live values could not be read while building the prompt. Do not guess state or commodity spellings. "
            "For latest complete periods, derive them from the allowlisted tables with MAX(month_start) WHERE "
            "is_complete_month or MAX(week_start) WHERE is_complete_week."
        )
