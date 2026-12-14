"""Minimal, stdlib-only .env loader for local non-Docker execution."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_LOADED = False


def load_dotenv(path: Path | None = None) -> None:
    """Populate unset environment variables from the repository .env file.

    Skipped under pytest so unit tests always run against explicit test fixtures.
    Existing process environment variables always take precedence.
    """
    global _LOADED
    if _LOADED or "pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST"):
        return
    _LOADED = True

    env_path = path or (Path(__file__).resolve().parent.parent / ".env")
    if not env_path.is_file():
        return

    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)
