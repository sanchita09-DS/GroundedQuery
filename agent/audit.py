"""Minimal JSONL audit logging with data minimization."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()


def _default_audit_path() -> Path:
    return Path(tempfile.gettempdir()) / "groundedquery" / "agent-audit.jsonl"


def digest(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8", errors="replace")).hexdigest()


def write_event(event: dict[str, Any]) -> None:
    """Append one event. Raw question text, result rows, and credentials are never recorded."""
    configured = os.getenv("AGENT_AUDIT_LOG", "").strip()
    path = Path(configured) if configured else _default_audit_path()
    record = {"timestamp": datetime.now(UTC).isoformat(), **event}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except OSError:
        # Logging must not convert a completed safe query into an API failure. The API logger
        # records a terse error without request content as a last-resort operational signal.
        import logging

        logging.getLogger("groundedquery.audit").exception("Could not append agent audit event")


def recent_events(limit: int = 20) -> list[dict[str, Any]]:
    configured = os.getenv("AGENT_AUDIT_LOG", "").strip()
    path = Path(configured) if configured else _default_audit_path()
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 100)) :]
        events = [json.loads(line) for line in lines if line.strip()]
        return list(reversed(events))
    except (OSError, json.JSONDecodeError):
        return []
