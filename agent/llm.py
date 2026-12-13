"""Small local-model client. No hosted LLM or credential is required."""

from __future__ import annotations

import os
from typing import Any

import requests

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_FALLBACK_URL = os.getenv("OLLAMA_FALLBACK_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180"))
OLLAMA_NUM_CTX = max(256, int(os.getenv("OLLAMA_NUM_CTX", "2048")))
OLLAMA_NUM_PREDICT = max(32, int(os.getenv("OLLAMA_NUM_PREDICT", "512")))


class ModelUnavailable(RuntimeError):
    """Raised when no configured local Ollama endpoint can serve a request."""


def _candidate_urls() -> list[str]:
    urls = [OLLAMA_URL]
    if OLLAMA_FALLBACK_URL and OLLAMA_FALLBACK_URL not in urls:
        urls.append(OLLAMA_FALLBACK_URL)
    return urls


def health() -> dict[str, Any]:
    """Return local model connectivity without exposing environment values or credentials."""
    for base_url in _candidate_urls():
        try:
            response = requests.get(f"{base_url}/api/tags", timeout=(1.5, 3))
            response.raise_for_status()
            names = [item.get("name", "") for item in response.json().get("models", [])]
            configured = OLLAMA_MODEL in names
            return {
                "status": "ok" if configured else "unavailable",
                "provider": "ollama",
                "model_configured": configured,
            }
        except requests.RequestException:
            continue
        except (ValueError, AttributeError):
            continue
    return {"status": "unavailable", "provider": "ollama", "model_configured": False}


def chat(
    messages: list[dict[str, str]], temperature: float = 0.0, timeout: int | None = None
) -> str:
    """Call Ollama's /api/chat endpoint, falling back only when connection setup fails."""
    last_error: Exception | None = None
    request_timeout = max(1, int(timeout or OLLAMA_TIMEOUT_SECONDS))
    for base_url in _candidate_urls():
        try:
            response = requests.post(
                f"{base_url}/api/chat",
                json={
                    "model": OLLAMA_MODEL,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": temperature,
                        "num_ctx": OLLAMA_NUM_CTX,
                        "num_predict": OLLAMA_NUM_PREDICT,
                    },
                },
                timeout=(3, request_timeout),
            )
            response.raise_for_status()
            payload = response.json()
            content = payload.get("message", {}).get("content")
            if not isinstance(content, str) or not content.strip():
                raise ModelUnavailable("local model returned an empty response")
            return content.strip()
        except requests.exceptions.ConnectTimeout as exc:
            last_error = exc
        except requests.ConnectionError as exc:
            last_error = exc
        except requests.Timeout as exc:
            raise ModelUnavailable(
                "local Ollama generation exceeded its configured timeout"
            ) from exc
        except requests.RequestException as exc:
            last_error = exc
            break
        except (ValueError, AttributeError, ModelUnavailable) as exc:
            last_error = exc
            break
    raise ModelUnavailable(
        "local Ollama service is unavailable or the configured model is not ready"
    ) from last_error
