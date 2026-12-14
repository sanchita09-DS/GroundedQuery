"""Configurable LLM client supporting Groq Cloud API and optional local Ollama."""

from __future__ import annotations

import os
import time
from typing import Any

import requests

from common.env import load_dotenv

load_dotenv()

# Legacy module-level defaults retained for backwards compatibility; runtime helpers
# below re-read environment variables so tests and dynamic configuration stay accurate.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
OLLAMA_FALLBACK_URL = os.getenv("OLLAMA_FALLBACK_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180"))

GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_TIMEOUT_SECONDS = int(os.getenv("GROQ_TIMEOUT_SECONDS", "30"))
GROQ_MAX_RETRIES = int(os.getenv("GROQ_MAX_RETRIES", "3"))

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class ModelUnavailable(RuntimeError):
    """Raised when the configured LLM provider cannot serve a request."""


def _is_placeholder(value: str) -> bool:
    upper = value.strip().upper()
    return not upper or upper.startswith("PASTE") or upper.startswith("REPLACE")


def provider_name() -> str:
    """Return the configured LLM provider ('groq' or 'ollama')."""
    configured = os.getenv("LLM_PROVIDER", "").strip().lower()
    if configured:
        return configured
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key and not _is_placeholder(groq_key):
        return "groq"
    return "ollama"


def active_model() -> str:
    """Return the configured model identifier for the active provider."""
    provider = provider_name()
    if provider == "groq":
        return _groq_model()
    if provider == "ollama":
        return _ollama_model()
    return "unconfigured"


def _groq_base_url() -> str:
    return os.getenv("GROQ_BASE_URL", GROQ_BASE_URL).rstrip("/")


def _groq_model() -> str:
    return os.getenv("GROQ_MODEL", GROQ_MODEL).strip() or GROQ_MODEL


def _groq_api_key() -> str:
    return os.getenv("GROQ_API_KEY", "").strip()


def _groq_timeout(timeout: int | None) -> int:
    raw = (
        timeout if timeout is not None else os.getenv("GROQ_TIMEOUT_SECONDS", GROQ_TIMEOUT_SECONDS)
    )
    return max(1, int(raw))


def _groq_retries() -> int:
    return max(1, int(os.getenv("GROQ_MAX_RETRIES", GROQ_MAX_RETRIES)))


def _ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", OLLAMA_MODEL).strip() or OLLAMA_MODEL


def _candidate_ollama_urls() -> list[str]:
    primary = os.getenv("OLLAMA_URL", OLLAMA_URL).rstrip("/")
    fallback = os.getenv("OLLAMA_FALLBACK_URL", OLLAMA_FALLBACK_URL).rstrip("/")
    urls = [primary] if primary else []
    if fallback and fallback not in urls:
        urls.append(fallback)
    return urls


def _ollama_health() -> dict[str, Any]:
    model = _ollama_model()
    for base_url in _candidate_ollama_urls():
        try:
            response = requests.get(f"{base_url}/api/tags", timeout=(1.5, 3))
            response.raise_for_status()
            names = [item.get("name", "") for item in response.json().get("models", [])]
            configured = model in names
            return {
                "status": "ok" if configured else "unavailable",
                "provider": "ollama",
                "model": model,
                "model_configured": configured,
            }
        except (requests.RequestException, ValueError, AttributeError):
            continue
    return {
        "status": "unavailable",
        "provider": "ollama",
        "model": model,
        "model_configured": False,
    }


def _groq_health() -> dict[str, Any]:
    model = _groq_model()
    api_key = _groq_api_key()
    if _is_placeholder(api_key):
        return {
            "status": "unavailable",
            "provider": "groq",
            "model": model,
            "model_configured": False,
            "detail": "GROQ_API_KEY is not configured",
        }
    try:
        response = requests.get(
            f"{_groq_base_url()}/models",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=(2, 5),
        )
        if response.status_code in {401, 403}:
            return {
                "status": "unavailable",
                "provider": "groq",
                "model": model,
                "model_configured": False,
                "detail": "Groq authentication failed",
            }
        response.raise_for_status()
        payload = response.json()
        models = payload.get("data", []) if isinstance(payload, dict) else []
        model_ids = {item.get("id", "") for item in models if isinstance(item, dict)}
        configured = model in model_ids if model_ids else True
        return {
            "status": "ok" if configured else "unavailable",
            "provider": "groq",
            "model": model,
            "model_configured": configured,
            **({} if configured else {"detail": "Configured GROQ_MODEL was not found"}),
        }
    except (requests.RequestException, ValueError, AttributeError) as exc:
        return {
            "status": "unavailable",
            "provider": "groq",
            "model": model,
            "model_configured": False,
            "detail": f"Groq health check failed ({type(exc).__name__})",
        }


def health() -> dict[str, Any]:
    """Return active LLM connectivity without exposing environment values or credentials."""
    provider = provider_name()
    if provider == "groq":
        return _groq_health()
    if provider == "ollama":
        return _ollama_health()
    return {
        "status": "unavailable",
        "provider": provider,
        "model": "unconfigured",
        "model_configured": False,
        "detail": "unsupported LLM_PROVIDER",
    }


def _ollama_chat(
    messages: list[dict[str, str]], temperature: float = 0.0, timeout: int | None = None
) -> str:
    """Call Ollama's /api/chat endpoint, falling back only when connection setup fails."""
    last_error: Exception | None = None
    default_timeout = os.getenv("OLLAMA_TIMEOUT_SECONDS", OLLAMA_TIMEOUT_SECONDS)
    request_timeout = max(1, int(timeout or default_timeout))
    model = _ollama_model()
    for base_url in _candidate_ollama_urls():
        try:
            response = requests.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "messages": messages,
                    "stream": False,
                    "options": {"temperature": temperature},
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


def _groq_chat(
    messages: list[dict[str, str]], temperature: float = 0.0, timeout: int | None = None
) -> str:
    """Call Groq's OpenAI-compatible chat completions endpoint with retries and safe errors."""
    api_key = _groq_api_key()
    if _is_placeholder(api_key):
        raise ModelUnavailable("GROQ_API_KEY is not configured")

    url = f"{_groq_base_url()}/chat/completions"
    model = _groq_model()
    request_timeout = _groq_timeout(timeout)
    max_attempts = _groq_retries()
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                },
                timeout=(5, request_timeout),
            )
            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
                retry_after = response.headers.get("Retry-After", "")
                delay = (
                    min(float(retry_after), 10.0)
                    if retry_after.replace(".", "", 1).isdigit()
                    else min(2 ** (attempt - 1), 8)
                )
                time.sleep(delay)
                continue
            if response.status_code in {401, 403}:
                raise ModelUnavailable("Groq API authentication failed; verify GROQ_API_KEY")
            if response.status_code == 404:
                raise ModelUnavailable(f"Configured GROQ_MODEL ({model}) was not found on Groq API")
            if response.status_code >= 400:
                raise ModelUnavailable(f"Groq API returned HTTP {response.status_code}")

            payload = response.json()
            choices = payload.get("choices") if isinstance(payload, dict) else None
            if not isinstance(choices, list) or not choices:
                raise ModelUnavailable("Groq API returned no completion choices")
            message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ModelUnavailable("Groq model returned an empty response")
            return content.strip()
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            if attempt < max_attempts:
                time.sleep(min(2 ** (attempt - 1), 8))
                continue
            raise ModelUnavailable(f"Groq API request failed ({type(exc).__name__})") from exc
        except requests.RequestException as exc:
            raise ModelUnavailable(f"Groq API request failed ({type(exc).__name__})") from exc
        except (ValueError, AttributeError, TypeError) as exc:
            raise ModelUnavailable("Groq API returned a malformed response payload") from exc

    raise ModelUnavailable("Groq API is unavailable after retries") from last_error


def chat(
    messages: list[dict[str, str]], temperature: float = 0.0, timeout: int | None = None
) -> str:
    """Generate a completion using the configured provider ('groq' or 'ollama')."""
    provider = provider_name()
    if provider == "groq":
        return _groq_chat(messages, temperature=temperature, timeout=timeout)
    if provider == "ollama":
        return _ollama_chat(messages, temperature=temperature, timeout=timeout)
    raise ModelUnavailable(f"Unsupported LLM_PROVIDER: {provider!r}. Expected 'groq' or 'ollama'.")
