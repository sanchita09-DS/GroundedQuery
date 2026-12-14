import os

from streamlit.testing.v1 import AppTest

from agent import llm


def test_ollama_chat_sends_bounded_generation_options(monkeypatch):
    sent = {}
    messages = [{"role": "user", "content": "Return a query"}]

    class Response:
        def raise_for_status(self):
            return None

        @staticmethod
        def json():
            return {"message": {"content": "SELECT 1"}}

    def fake_post(url, json, timeout):
        sent.update(url=url, payload=json, timeout=timeout)
        return Response()

    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setattr(llm, "_candidate_ollama_urls", lambda: ["http://ollama:11434"])
    monkeypatch.setattr(llm.requests, "post", fake_post)

    expected_timeout = max(1, int(os.getenv("OLLAMA_TIMEOUT_SECONDS", llm.OLLAMA_TIMEOUT_SECONDS)))

    assert llm.chat(messages) == "SELECT 1"
    assert sent["url"] == "http://ollama:11434/api/chat"
    assert sent["payload"]["model"] == llm._ollama_model()
    assert sent["payload"]["messages"] == messages
    assert sent["payload"]["stream"] is False
    assert sent["payload"]["options"] == {"temperature": 0.0}
    assert sent["timeout"] == (3, expected_timeout)


def test_streamlit_ui_renders_without_live_services():
    app = AppTest.from_file("ui/streamlit_app.py", default_timeout=10).run()
    assert not app.exception
