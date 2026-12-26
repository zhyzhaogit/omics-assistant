from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-1", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="error", session_id=session_id, content="Runtime failed", metadata={"error_code": "runtime_error"}
        )
        yield AgentEvent(
            type="failure_converged",
            session_id=session_id,
            content="Repeated runtime error",
            metadata={
                "error_code": "runtime_error",
                "fingerprint": "fp-1",
                "count": 3,
                "recommendation": "Stop retrying this exact path; inspect configuration, credentials, network, or tool availability.",
            },
        )
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})


def test_fusion_api_forwards_and_persists_failure_converged_trace():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    response = client.post("/api/v1/sessions/sess-1/messages", json={"message": "hello"})

    assert response.status_code == 200
    assert "event: failure_converged" in response.text
    assert "Stop retrying" in response.text
    traces = client.get("/api/v1/sessions/sess-1/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == ["error", "failure_converged", "done"]
    failure_trace = traces[1]["payload"]
    assert failure_trace["type"] == "failure_converged"
    assert failure_trace["metadata"]["error_code"] == "runtime_error"
    assert failure_trace["metadata"]["count"] == 3


def test_fusion_api_redacts_secrets_in_failure_sse_and_trace():
    class SecretRuntimeClient(FakeRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(
                type="failure_converged",
                session_id=session_id,
                content="failed with password=hunter2",
                metadata={"error_code": "runtime_error", "fingerprint": "api_key=sk-secret", "count": 3},
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    client = TestClient(create_app(runtime_client_factory=lambda: SecretRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    response = client.post("/api/v1/sessions/sess-1/messages", json={"message": "hello"})
    traces = client.get("/api/v1/sessions/sess-1/traces").json()["traces"]
    serialized = response.text + repr(traces)

    assert "hunter2" not in serialized
    assert "sk-secret" not in serialized
    assert "password=" not in serialized.lower()
    assert "api_key=" not in serialized.lower()
