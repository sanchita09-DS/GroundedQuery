import pytest

from agent.schema_context import allowed_tables
from agent.validator import MAX_ROWS, validate

ALLOWED = allowed_tables()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM gold_monthly_prices",
        "SELECT state, avg(avg_modal_price) FROM gold.gold_monthly_prices GROUP BY state ORDER BY 2 DESC LIMIT 3;",
        "WITH t AS (SELECT * FROM gold_price_movers) SELECT * FROM t",
        "```sql\nSELECT * FROM price_forecasts\n```",
        "SELECT * FROM gold_monthly_prices UNION ALL SELECT * FROM gold_monthly_prices",
        "SELECT count(DISTINCT state) FROM gold_monthly_prices",
        "SELECT 1",
    ],
)
def test_select_queries_pass(sql):
    verdict = validate(sql, ALLOWED)
    assert verdict.ok, verdict.reason
    assert "LIMIT" in verdict.sql.upper()


def test_missing_limit_is_added_and_large_limit_is_clamped():
    unbounded = validate("SELECT state FROM gold_monthly_prices", ALLOWED)
    too_large = validate("SELECT state FROM gold_monthly_prices LIMIT 999999", ALLOWED)
    assert unbounded.ok and f"LIMIT {MAX_ROWS}" in unbounded.sql
    assert too_large.ok and f"LIMIT {MAX_ROWS}" in too_large.sql


def test_unqualified_allowlisted_table_is_explicitly_gold_qualified():
    verdict = validate("SELECT state FROM gold_monthly_prices", ALLOWED)
    assert verdict.ok
    assert "FROM gold.gold_monthly_prices" in verdict.sql


def test_cte_is_not_mistaken_for_an_unapproved_table():
    verdict = validate(
        "WITH latest AS (SELECT max(month_start) AS m FROM gold.gold_monthly_prices) "
        "SELECT m FROM latest",
        ALLOWED,
    )
    assert verdict.ok, verdict.reason


def test_join_limit_is_enforced():
    joins = " ".join(
        f"JOIN gold_monthly_prices t{index} ON t0.state = t{index}.state" for index in range(1, 10)
    )
    verdict = validate(f"SELECT t0.state FROM gold_monthly_prices t0 {joins}", ALLOWED)
    assert not verdict.ok
    assert "joins" in verdict.reason


def test_cte_limit_is_enforced():
    ctes = [f"c{index} AS (SELECT {index} AS value)" for index in range(9)]
    verdict = validate(f"WITH {', '.join(ctes)} SELECT * FROM c8", ALLOWED)
    assert not verdict.ok
    assert "common table expressions" in verdict.reason


def test_ast_node_limit_is_enforced():
    columns = ", ".join(f"column_{index}" for index in range(600))
    verdict = validate(f"SELECT {columns} FROM gold_monthly_prices", ALLOWED)
    assert not verdict.ok
    assert "complex" in verdict.reason


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE gold_monthly_prices",
        "DELETE FROM gold_monthly_prices",
        "UPDATE gold_monthly_prices SET avg_modal_price = 0",
        "INSERT INTO gold_monthly_prices VALUES (1)",
        "SELECT * FROM silver.silver_mandi_prices",
        "SELECT * FROM bronze.mandi_prices_raw",
        "SELECT * FROM pg_catalog.pg_user",
        "SELECT * FROM gold_ml_features",
        "SELECT * FROM gold_monthly_prices; DROP TABLE gold_monthly_prices",
        "SELECT pg_sleep(100)",
        "SELECT current_setting('password_encryption')",
        "SELECT current_user",
        "SELECT session_user",
        "SELECT current_database()",
        'SELECT * FROM "Gold"."gold_monthly_prices"',
        'SELECT * FROM "gold"."GOLD_MONTHLY_PRICES"',
        "SELECT * INTO newtable FROM gold_monthly_prices",
        "COPY gold_monthly_prices TO '/tmp/x'",
        "TRUNCATE gold_monthly_prices",
        "SELECT unreviewed_extension_fn(state) FROM gold_monthly_prices",
        "",
    ],
)
def test_dangerous_or_unapproved_queries_are_rejected(sql):
    assert not validate(sql, ALLOWED).ok


def test_non_gold_schema_is_rejected_even_for_an_allowlisted_table():
    verdict = validate("SELECT * FROM silver.gold_monthly_prices", ALLOWED)
    assert not verdict.ok
    assert "schema" in verdict.reason


def test_multiple_sql_fences_are_rejected():
    verdict = validate("```sql\nSELECT 1\n``` and ```sql\nSELECT 2\n```", ALLOWED)
    assert not verdict.ok
