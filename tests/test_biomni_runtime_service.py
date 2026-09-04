from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.biomni_runtime.app.main import create_app


def test_health_does_not_initialize_adapter():
    called = []

    def factory(*, session_id, run_id=None):
        called.append((session_id, run_id))
        raise AssertionError("adapter factory should not be called by health")

    client = TestClient(create_app(adapter_factory=factory))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "biomni-runtime"}
    assert called == []


def test_create_session_returns_session_id():
    client = TestClient(create_app())

    response = client.post("/sessions", json={"workspace_path": "workspace/sess-1"})

    assert response.status_code == 200
    body = response.json()
    assert body["session_id"]
    assert body["workspace_path"] == "workspace/sess-1"


def test_stream_message_emits_sse_events_from_adapter():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            assert message == "hello"
            assert files == ["workspace/input.csv"]
            yield AgentEvent(type="assistant_delta", session_id="sess-1", content="working")
            yield AgentEvent(type="final_answer", session_id="sess-1", content="done")
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": True})

    def factory(*, session_id, run_id=None):
        assert session_id == "sess-1"
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "hello", "files": ["workspace/input.csv"]},
    )

    assert response.status_code == 200
    text = response.text
    assert "event: assistant_delta" in text
    assert '"content": "working"' in text
    assert "event: final_answer" in text
    assert "event: done" in text


def test_stream_message_unknown_session_returns_404():
    client = TestClient(create_app())

    response = client.post("/sessions/missing/messages/stream", json={"message": "hello"})

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_stream_message_passes_history_to_current_adapter():
    class HistoryAdapter:
        def __init__(self):
            self.histories = []

        def stream_message(self, message, *, files=None, history=None):
            self.histories.append(history)
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": True})

    adapter = HistoryAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "follow-up", "history": [{"role": "user", "content": "earlier"}]},
    )

    assert response.status_code == 200
    assert adapter.histories == [[{"role": "user", "content": "earlier"}]]


def test_stream_message_adapter_exception_becomes_sanitized_error_sse_event():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            raise RuntimeError("boom OPENAI_API_KEY=secret-value")
            yield  # pragma: no cover

    def factory(*, session_id, run_id=None):
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "runtime_error" in response.text
    assert "OPENAI_API_KEY" not in response.text
    assert "secret-value" not in response.text
    assert "event: done" in response.text


def test_stream_message_does_not_duplicate_failed_done_from_adapter():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(
                type="error",
                session_id="sess-1",
                content="failed",
                metadata={"error_code": "runtime_error", "retryable": False},
            )
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": False})

    def factory(*, session_id, run_id=None):
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert response.text.count("event: error") == 1
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text
