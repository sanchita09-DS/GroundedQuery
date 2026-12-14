"""AST-based SQL guardrail. Generated SQL is never sent to the database before validation."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

MAX_ROWS = 200
MAX_SQL_CHARS = 12_000
MAX_AST_NODES = 1_000
MAX_JOINS = 8
MAX_CTES = 8

# PostgreSQL functions suitable for read-only analytical queries. Unknown and user-defined
# functions are denied so SQL cannot call an unreviewed extension or side-effecting UDF.
SAFE_FUNCTIONS = {
    "abs",
    "avg",
    "ceil",
    "ceiling",
    "coalesce",
    "count",
    "date_part",
    "date_trunc",
    "dense_rank",
    "extract",
    "first_value",
    "greatest",
    "lag",
    "last_value",
    "lead",
    "least",
    "lower",
    "max",
    "min",
    "nullif",
    "percent_rank",
    "rank",
    "round",
    "row_number",
    "stddev",
    "sum",
    "upper",
    "variance",
}
BLOCKED_FUNCTIONS = {
    "pg_sleep",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "lo_import",
    "lo_export",
    "dblink",
    "pg_terminate_backend",
    "set_config",
    "current_setting",
    "pg_reload_conf",
    "pg_logical_emit_message",
    "pg_cancel_backend",
    "pg_create_restore_point",
    "pg_write_file",
    "pg_stat_file",
    "query_to_xml",
    "query_to_xml_and_xmlschema",
    "table_to_xml",
    "load_file",
    "read_csv",
    "read_json",
    "read_parquet",
    "http_get",
    "http_post",
}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    sql: str = ""
    reason: str = ""


def strip_fences(text: str) -> str:
    """Remove one optional SQL markdown fence; do not accept multiple fenced payloads."""
    value = (text or "").strip()
    fences = list(re.finditer(r"```(?:sql)?\s*(.*?)```", value, flags=re.IGNORECASE | re.DOTALL))
    if not fences:
        return value
    if len(fences) != 1 or value[: fences[0].start()].strip() or value[fences[0].end() :].strip():
        return ""
    return fences[0].group(1).strip()


def _fail(reason: str) -> Verdict:
    return Verdict(False, "", reason)


def _identifier_name(identifier: exp.Expression | None) -> str:
    if identifier is None:
        return ""
    value = str(getattr(identifier, "this", identifier))
    return value if getattr(identifier, "args", {}).get("quoted", False) else value.casefold()


def validate(sql: str, allowed_tables: Iterable[str]) -> Verdict:
    """Accept one bounded SELECT over allowlisted tables and return normalized SQL.

    CTEs and set operations are supported. Table names may be unqualified or in the `gold`
    schema only. A missing or excessive LIMIT is replaced with LIMIT 200.
    """
    clean = strip_fences(sql)
    if not clean:
        return _fail("empty or malformed SQL output")
    if len(clean) > MAX_SQL_CHARS:
        return _fail("query exceeds the SQL size limit")
    try:
        statements = [tree for tree in sqlglot.parse(clean, read="postgres") if tree is not None]
    except (sqlglot.errors.ParseError, ValueError):
        return _fail("SQL could not be parsed by the PostgreSQL parser")
    if len(statements) != 1:
        return _fail("exactly one SQL statement is allowed")

    tree = statements[0]
    if not isinstance(tree, exp.Select | exp.Union | exp.Intersect | exp.Except):
        return _fail("only SELECT queries are allowed")

    nodes = list(tree.walk())
    if len(nodes) > MAX_AST_NODES:
        return _fail("query is too complex")
    if len(list(tree.find_all(exp.Join))) > MAX_JOINS:
        return _fail("query has too many joins")
    if len(list(tree.find_all(exp.CTE))) > MAX_CTES:
        return _fail("query has too many common table expressions")
    if any(
        isinstance(node, exp.DDL | exp.DML | exp.Command | exp.Into | exp.Lock | exp.Fetch)
        for node in nodes
    ):
        return _fail("write, DDL, INTO, locking, and FETCH clauses are not allowed")

    cte_names = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.args.get("alias")
        alias_identifier = alias.this if alias is not None else None
        name = _identifier_name(alias_identifier)
        if name:
            cte_names.add(name)
    permitted = {str(name).casefold() for name in allowed_tables}
    for table in tree.find_all(exp.Table):
        name = _identifier_name(table.args.get("this"))
        schema = _identifier_name(table.args.get("db"))
        catalog = _identifier_name(table.args.get("catalog"))
        if name in cte_names:
            continue
        if catalog:
            return _fail("catalog-qualified tables are not allowed")
        if schema not in {"", "gold"}:
            return _fail(f"schema '{schema}' is not allowed")
        if name not in permitted:
            return _fail(f"table '{name or '<unknown>'}' is not in the gold allowlist")
        if not schema:
            # Explicit qualification prevents PostgreSQL search_path from resolving a
            # same-named relation in public or another schema.
            table.set("db", exp.Identifier(this="gold", quoted=False))

    blocked_system_expressions = {
        "CurrentUser",
        "SessionUser",
        "CurrentRole",
        "CurrentDatabase",
        "CurrentSchema",
        "CurrentCatalog",
    }
    if any(node.__class__.__name__ in blocked_system_expressions for node in nodes):
        return _fail("database identity and catalog expressions are not allowed")
    for node in tree.find_all(exp.Func):
        # Logical operators are not SQL function calls.
        if isinstance(node, (exp.And, exp.Or, exp.Not)):
            continue

        function_name = (getattr(node, "name", "") or node.sql_name() or "").casefold()
        function_name = function_name.rsplit(".", 1)[-1]

        if function_name in BLOCKED_FUNCTIONS:
            return _fail(f"function '{function_name}' is forbidden")

        if function_name and function_name not in SAFE_FUNCTIONS:
            return _fail(f"function '{function_name}' is not approved")

    limit = tree.args.get("limit")
    if limit is not None:
        limit_value = limit.expression
        if not isinstance(limit_value, exp.Literal) or not limit_value.is_number:
            return _fail("LIMIT must be a numeric constant")
        try:
            requested_rows = int(limit_value.this)
        except (TypeError, ValueError):
            return _fail("LIMIT must be a non-negative integer")
        if requested_rows < 0:
            return _fail("LIMIT must be non-negative")
        if requested_rows > MAX_ROWS:
            limit.set("expression", exp.Literal.number(MAX_ROWS))
    else:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(MAX_ROWS)))

    normalized = tree.sql(dialect="postgres", pretty=False)
    return Verdict(True, normalized, "")
