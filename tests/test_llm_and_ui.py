from streamlit.testing.v1 import AppTest

from agent import llm


def test_ollama_chat_sends_bounded_generation_options(monkeypatch):
    sent = {}

    class Response:
        def raise_for_status(self):
            return None

        @staticmethod
        def json():
            return {"message": {"content": "SELECT 1"}}

    def fake_post(url, json, timeout):
        sent.update(url=url, payload=json, timeout=timeout)
        return Response()

    monkeypatch.setattr(llm, "_candidate_urls", lambda: ["http://ollama:11434"])
    monkeypatch.setattr(llm.requests, "post", fake_post)

    assert llm.chat([{"role": "user", "content": "Return a query"}]) == "SELECT 1"
    assert sent["url"] == "http://ollama:11434/api/chat"
    assert sent["payload"]["options"]["num_ctx"] == llm.OLLAMA_NUM_CTX
    assert sent["payload"]["options"]["num_predict"] == llm.OLLAMA_NUM_PREDICT
    assert sent["payload"]["stream"] is False


def test_streamlit_ui_renders_without_live_services():
    app = AppTest.from_file("ui/streamlit_app.py", default_timeout=10).run()
    assert not app.exception
