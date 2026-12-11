from fastapi.testclient import TestClient

from agent import app as app_module
from agent.app import app


def test_ask_endpoint_returns_agent_payload(monkeypatch):
    monkeypatch.delenv("AGENT_API_TOKEN", raising=False)
    expected = {"status": "ok", "answer": "grounded", "sql": "SELECT 1 LIMIT 200", "executed": True}
    monkeypatch.setattr(app_module, "answer_question", lambda question: type("Result", (), {})())
    monkeypatch.setattr(app_module, "result_dict", lambda _result: expected)
    response = TestClient(app).post("/ask", json={"question": "hello"})
    assert response.status_code == 200
    assert response.json() == expected


def test_ask_rejects_blank_question():
    response = TestClient(app).post("/ask", json={"question": "  "})
    assert response.status_code == 422


def test_optional_bearer_token_is_enforced_when_configured(monkeypatch):
    monkeypatch.setenv("AGENT_API_TOKEN", "test-only-token")
    client = TestClient(app)
    unauthorized = client.get("/audit")
    authorized = client.get("/audit", headers={"Authorization": "Bearer test-only-token"})
    assert unauthorized.status_code == 401
    assert authorized.status_code == 200


def test_health_reports_dependencies_without_secret_values(monkeypatch):
    monkeypatch.setattr(app_module, "database_available", lambda: True)
    monkeypatch.setattr(
        app_module.llm,
        "health",
        lambda: {"status": "ok", "provider": "ollama", "model_configured": True},
    )
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert "token" not in response.text.lower()
