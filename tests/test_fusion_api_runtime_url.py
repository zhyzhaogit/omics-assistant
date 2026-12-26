from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app import main


def test_fusion_api_default_runtime_url_can_come_from_environment(monkeypatch):
    seen = []

    class FakeRuntimeClient:
        def __init__(self, base_url):
            seen.append(base_url)

        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-env", "workspace_path": workspace_path}

    monkeypatch.setenv("BIOMNI_RUNTIME_URL", "http://biomni-runtime:8001")
    monkeypatch.setattr(main, "AgentRuntimeClient", FakeRuntimeClient)
    app = main.create_app()

    # Trigger client creation through the route rather than inspecting internals.
    client = TestClient(app)
    response = client.post("/api/v1/sessions", json={"session_id": "sess-env"})

    assert response.status_code == 200
    assert seen == ["http://biomni-runtime:8001"]


def test_fusion_api_passes_runtime_stream_timeout_from_environment(monkeypatch):
    created = []

    class CapturingRuntimeClient:
        def __init__(self, base_url, **kwargs):
            created.append((base_url, kwargs))

        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-timeout", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    monkeypatch.setenv("BIOMNI_RUNTIME_URL", "http://biomni-runtime:8001")
    monkeypatch.setenv("BIOMNI_RUNTIME_STREAM_TIMEOUT_SECONDS", "7")
    monkeypatch.setattr(main, "AgentRuntimeClient", CapturingRuntimeClient)
    client = TestClient(main.create_app())

    client.post("/api/v1/sessions", json={"session_id": "sess-timeout"})
    client.post("/api/v1/sessions/sess-timeout/messages", json={"message": "hello"})

    assert created[0] == ("http://biomni-runtime:8001", {"stream_timeout_seconds": 7})
