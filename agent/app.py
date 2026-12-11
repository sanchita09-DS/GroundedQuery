"""HTTP API for the GroundedQuery agent. Run with: uvicorn agent.app:app --port 8002."""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from agent import llm
from agent.agent import answer_question, result_dict
from agent.audit import recent_events
from agent.db import database_available
from agent.operations import operations_snapshot

app = FastAPI(
    title="GroundedQuery Agent API",
    version="1.0.0",
    description="Read-only, allowlisted natural-language access to governed gold data.",
    docs_url="/docs",
    redoc_url=None,
)


class AskRequest(BaseModel):
    question: str = Field(
        min_length=1, max_length=500, description="A plain-English question about the gold data"
    )

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("question must not be blank")
        return cleaned


def _optional_auth(authorization: str | None = Header(default=None)) -> None:
    """Enforce a configured shared token; unset token means private-network deployment mode."""
    expected = os.getenv("AGENT_API_TOKEN", "")
    if not expected:
        return
    supplied = authorization.removeprefix("Bearer ") if authorization else ""
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
def health() -> dict[str, Any]:
    database = database_available()
    model = llm.health()
    return {
        "status": "ok" if database and model["status"] == "ok" else "degraded",
        "service": "groundedquery-agent",
        "database": "ok" if database else "unavailable",
        "sql_model": model,
        "allowed_tables": 4,
    }


@app.post("/ask", dependencies=[Depends(_optional_auth)])
def ask(body: AskRequest) -> dict[str, Any]:
    return result_dict(answer_question(body.question))


@app.get("/audit", dependencies=[Depends(_optional_auth)])
def audit(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"events": recent_events(limit)}


@app.get("/operations", dependencies=[Depends(_optional_auth)])
def operations() -> dict[str, Any]:
    """Return pipeline/model operations when a separate read-only ops URL is configured."""
    return operations_snapshot()
