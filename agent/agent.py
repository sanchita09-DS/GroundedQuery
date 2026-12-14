"""Grounded Text-to-SQL orchestration: generate, validate, execute, verify, answer."""

from __future__ import annotations

import math
import re
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from agent import llm
from agent.audit import digest, write_event
from agent.db import execute_readonly
from agent.prompt import answer_prompt, sql_system_prompt
from agent.schema_context import allowed_tables, dataset_facts, schema_text
from agent.validator import validate

MAX_ATTEMPTS = 2
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?%?(?![\w.])")


@dataclass
class AgentResult:
    question: str
    status: str
    answer: str
    sql: str = ""
    executed_sql: str = ""
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    attempts: int = 0
    grounded_check_passed: bool | None = None
    executed: bool = False
    detail: str = ""
    latency_ms: int = 0


def _as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | Decimal):
        try:
            number = Decimal(str(value))
            return number if number.is_finite() else None
        except (InvalidOperation, ValueError):
            return None
    if isinstance(value, str):
        candidate = value.strip().replace(",", "")
        if candidate.endswith("%"):
            candidate = candidate[:-1]
        try:
            number = Decimal(candidate)
            return number if number.is_finite() else None
        except InvalidOperation:
            return None
    return None


def _numbers_in_text(text: str) -> list[tuple[Decimal, int]]:
    found: list[tuple[Decimal, int]] = []
    for match in _NUMBER.finditer(text or ""):
        token = match.group(0).replace(",", "").rstrip("%")
        try:
            number = Decimal(token)
            places = max(0, len(token.partition(".")[2]))
            if number.is_finite():
                found.append((number, places))
        except InvalidOperation:
            continue
    return found


def numbers_grounded(answer: str, question: str, rows: list[tuple[Any, ...]]) -> bool:
    """Check every numeric token in the answer against the question or returned result values."""
    allowed: list[Decimal] = [number for number, _places in _numbers_in_text(question)]
    for row in rows:
        for value in row:
            parsed = _as_decimal(value)
            if parsed is not None:
                allowed.append(parsed)
    for number, places in _numbers_in_text(answer):
        if not any(round(candidate, places) == round(number, places) for candidate in allowed):
            return False
    return True


def _json_value(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except (TypeError, ValueError):
            pass
    return str(value)


def fallback_answer(columns: list[str], rows: list[tuple[Any, ...]]) -> str:
    """Deterministically render returned data when model wording fails grounding."""
    if not rows:
        return "The query returned no matching data."
    labels = columns or [f"column_{index + 1}" for index in range(len(rows[0]))]
    rendered: list[str] = []
    for row in rows[:5]:
        rendered.append(
            ", ".join(
                f"{label}: {_json_value(value)}" for label, value in zip(labels, row, strict=False)
            )
        )
    suffix = "\nAdditional rows were omitted from this summary." if len(rows) > 5 else ""
    return "Result: " + "; ".join(rendered) + suffix


def _query(sql: str) -> tuple[list[str], list[tuple[Any, ...]]]:
    return execute_readonly(sql)


def _audit(question: str, result: AgentResult) -> None:
    write_event(
        {
            "event": "agent_query",
            "question_sha256": digest(question),
            "sql_sha256": digest(result.executed_sql or result.sql),
            "status": result.status,
            "executed": result.executed,
            "row_count": len(result.rows),
            "attempts": result.attempts,
            "grounded_check_passed": result.grounded_check_passed,
            "latency_ms": result.latency_ms,
            "llm_provider": llm.provider_name(),
            "llm_model": llm.active_model(),
            "detail": result.detail[:240],
        }
    )


def answer_question(question: str, max_attempts: int = MAX_ATTEMPTS) -> AgentResult:
    """Answer only with information derived from query results.

    SQL candidates are parsed before execution. Each execution runs in a read-only transaction.
    A failed SQL candidate receives one bounded repair attempt; untrusted database errors are
    not included in the retry prompt.
    """
    started = time.monotonic()
    question = (question or "").strip()
    result = AgentResult(
        question=question, status="error", answer="I could not complete this request."
    )
    if not question:
        result.status, result.answer, result.detail = (
            "rejected",
            "Please enter a question.",
            "question is empty",
        )
        result.latency_ms = int((time.monotonic() - started) * 1000)
        _audit(question, result)
        return result
    if len(question) > 500:
        result.status, result.answer, result.detail = (
            "rejected",
            "Please shorten your question to 500 characters or fewer.",
            "question exceeds the input limit",
        )
        result.latency_ms = int((time.monotonic() - started) * 1000)
        _audit(question, result)
        return result

    tables = allowed_tables()
    system_prompt = sql_system_prompt(schema_text(), dataset_facts())
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": question}]
    attempt_limit = max(1, min(int(max_attempts), 3))
    last_reason = ""

    for attempt in range(1, attempt_limit + 1):
        result.attempts = attempt
        try:
            candidate = llm.chat(messages)
        except llm.ModelUnavailable as exc:
            result.status = "error"
            result.detail = str(exc)
            result.answer = f"I could not create a query because the configured {llm.provider_name()} model is unavailable."
            break
        except Exception as exc:
            result.status = "error"
            result.detail = f"SQL model ({llm.provider_name()}) failed ({type(exc).__name__})."
            result.answer = f"I could not create a query because the configured {llm.provider_name()} model is unavailable."
            break

        verdict = validate(candidate, tables)
        if not verdict.ok:
            last_reason = verdict.reason
            result.sql = candidate[:12_000]
            result.status = "rejected"
            result.detail = verdict.reason
            result.answer = "The proposed query was blocked before database access."
            if attempt < attempt_limit:
                messages.extend(
                    [
                        {"role": "assistant", "content": candidate[:12_000]},
                        {
                            "role": "user",
                            "content": f"That query was rejected: {verdict.reason}. Return one corrected SELECT only.",
                        },
                    ]
                )
                continue
            break

        result.sql = verdict.sql
        result.executed = True
        result.executed_sql = verdict.sql
        try:
            columns, raw_rows = _query(verdict.sql)
            result.columns = columns
            result.rows = [[_json_value(value) for value in row] for row in raw_rows]
        except Exception as exc:
            last_reason = f"read-only query failed ({type(exc).__name__})"
            result.detail = last_reason
            result.status = "error"
            result.answer = (
                "The validated query could not be completed against the read-only database."
            )
            if attempt < attempt_limit:
                messages.extend(
                    [
                        {"role": "assistant", "content": candidate[:12_000]},
                        {
                            "role": "user",
                            "content": f"The read-only database rejected the query ({type(exc).__name__}). Revise it using only the documented schema.",
                        },
                    ]
                )
                continue
            break

        if not raw_rows:
            result.status = "no_data"
            result.answer = "The query ran successfully but returned no matching data."
            result.detail = "query returned zero rows"
            break

        try:
            draft = llm.chat(
                [
                    {"role": "system", "content": "Answer only from the supplied query results."},
                    {"role": "user", "content": answer_prompt(question, columns, raw_rows)},
                ]
            )
        except Exception:
            draft = ""
        grounded = bool(draft) and numbers_grounded(draft, question, raw_rows)
        result.grounded_check_passed = grounded
        result.status = "ok"
        if grounded:
            result.answer = draft.strip()
            result.detail = "verified against returned rows"
        else:
            result.answer = fallback_answer(columns, raw_rows)
            result.detail = "model wording was unavailable or included an unsupported number; rendered returned rows instead"
        break

    if result.status == "rejected" and last_reason:
        result.detail = last_reason
    result.latency_ms = int((time.monotonic() - started) * 1000)
    _audit(question, result)
    return result


def result_dict(result: AgentResult) -> dict[str, Any]:
    """Stable API payload serializer."""
    return asdict(result)
