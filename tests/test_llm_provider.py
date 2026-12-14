from __future__ import annotations

import requests

from agent import agent as agent_mod
from agent import llm


class _FakeResponse:
    def __init__(
        self, status_code: int = 200, payload: dict | None = None, headers: dict | None = None
    ):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)

    def json(self) -> dict:
        return self._payload


def test_groq_chat_success_sends_bearer_and_returns_content(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_test_token_123")
    monkeypatch.setenv("GROQ_MODEL", "llama-3.3-70b-versatile")

    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return _FakeResponse(
            200,
            {
                "choices": [
                    {"message": {"content": "  SELECT state FROM gold_monthly_prices LIMIT 5  "}}
                ]
            },
        )

    monkeypatch.setattr(llm.requests, "post", fake_post)
    reply = llm.chat([{"role": "user", "content": "list states"}], temperature=0.0, timeout=15)

    assert reply == "SELECT state FROM gold_monthly_prices LIMIT 5"
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer gsk_secret_test_token_123"
    assert captured["json"]["model"] == "llama-3.3-70b-versatile"
    assert captured["timeout"] == (5, 15)


def test_groq_chat_retries_transient_429_and_succeeds(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_test_token_123")
    monkeypatch.setenv("GROQ_MAX_RETRIES", "3")
    monkeypatch.setattr(llm.time, "sleep", lambda _secs: None)

    responses = iter(
        [
            _FakeResponse(429, headers={"Retry-After": "0"}),
            _FakeResponse(503),
            _FakeResponse(200, {"choices": [{"message": {"content": "SELECT 1"}}]}),
        ]
    )
    monkeypatch.setattr(llm.requests, "post", lambda *args, **kwargs: next(responses))

    assert llm.chat([{"role": "user", "content": "hi"}]) == "SELECT 1"


def test_groq_auth_error_never_leaks_api_key(monkeypatch):
    secret = "gsk_super_secret_do_not_leak_999"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", secret)
    monkeypatch.setattr(llm.requests, "post", lambda *args, **kwargs: _FakeResponse(401))

    try:
        llm.chat([{"role": "user", "content": "hi"}])
    except llm.ModelUnavailable as exc:
        assert secret not in str(exc)
        assert "authentication failed" in str(exc).lower()
    else:
        raise AssertionError("Expected ModelUnavailable for 401 response")


def test_groq_missing_key_fails_cleanly(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "PASTE_YOUR_GROQ_API_KEY_HERE")

    health = llm.health()
    assert health["status"] == "unavailable"
    assert health["provider"] == "groq"
    assert health["model_configured"] is False

    try:
        llm.chat([{"role": "user", "content": "hi"}])
    except llm.ModelUnavailable as exc:
        assert "GROQ_API_KEY" in str(exc)
    else:
        raise AssertionError("Expected ModelUnavailable when GROQ_API_KEY is placeholder")


def test_groq_health_checks_models_endpoint_safely(monkeypatch):
    secret = "gsk_health_secret_abc"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", secret)
    monkeypatch.setenv("GROQ_MODEL", "llama-3.3-70b-versatile")

    monkeypatch.setattr(
        llm.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(
            200, {"data": [{"id": "llama-3.3-70b-versatile"}, {"id": "llama-3.1-8b-instant"}]}
        ),
    )
    health = llm.health()
    assert health["status"] == "ok"
    assert health["provider"] == "groq"
    assert health["model"] == "llama-3.3-70b-versatile"
    assert health["model_configured"] is True
    assert secret not in str(health)


def test_groq_timeout_raises_model_unavailable(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_timeout_secret")
    monkeypatch.setenv("GROQ_MAX_RETRIES", "2")
    monkeypatch.setattr(llm.time, "sleep", lambda _secs: None)

    def raise_timeout(*args, **kwargs):
        raise requests.Timeout("timed out")

    monkeypatch.setattr(llm.requests, "post", raise_timeout)

    try:
        llm.chat([{"role": "user", "content": "hi"}])
    except llm.ModelUnavailable as exc:
        assert "gsk_timeout_secret" not in str(exc)
        assert "Timeout" in str(exc)
    else:
        raise AssertionError("Expected ModelUnavailable on timeout")


def test_unsupported_provider_reports_unavailable(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "unknown_provider")
    health = llm.health()
    assert health["status"] == "unavailable"
    assert health["provider"] == "unknown_provider"


def test_groq_still_enforces_sql_validation_in_agent(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_agent_test_key")

    monkeypatch.setattr(agent_mod, "dataset_facts", lambda: "states=Karnataka; commodities=Onion")
    monkeypatch.setattr(agent_mod, "write_event", lambda event: None)
    executed_queries = []
    monkeypatch.setattr(
        agent_mod,
        "_query",
        lambda sql: (executed_queries.append(sql), (["state"], [("Karnataka",)]))[1],
    )
    monkeypatch.setattr(
        llm.requests,
        "post",
        lambda *args, **kwargs: _FakeResponse(
            200, {"choices": [{"message": {"content": "DELETE FROM gold.gold_monthly_prices"}}]}
        ),
    )

    result = agent_mod.answer_question("Delete everything", max_attempts=1)
    assert result.status == "rejected"
    assert result.executed is False
    assert executed_queries == []
