import json

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import _is_registered_input_artifact, create_app
from services.fusion_api.app.main_models import ChatSession, StoredFile


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-1", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "plot.png",
                "path": "artifacts/plot.png",
                "mime_type": "image/png",
                "size_bytes": 8,
            },
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_fusion_api_registers_uploaded_file_metadata_with_session():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/chat/sessions/sess-1/files",
        json={"name": "input.csv", "path": "uploads/input.csv", "mime_type": "text/csv", "size_bytes": 42},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"].startswith("file-")
    assert body["name"] == "input.csv"
    assert body["path"] == "uploads/input.csv"

    files = client.get("/chat/sessions/sess-1/files").json()["files"]
    assert len(files) == 1
    assert files[0]["name"] == "input.csv"


def test_fusion_api_rejects_path_traversal_file_metadata():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/chat/sessions/sess-1/files",
        json={"name": "bad.csv", "path": "../bad.csv", "mime_type": "text/csv", "size_bytes": 1},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe path"


def test_fusion_api_persists_artifact_events_and_lists_artifacts():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    stream_response = client.post("/chat/sessions/sess-1/messages", json={"message": "make plot"})

    assert stream_response.status_code == 200
    assert "event: artifact_created" in stream_response.text
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    assert len(artifacts) == 1
    assert artifacts[0]["name"] == "plot.png"
    assert artifacts[0]["path"] == "artifacts/plot.png"
    assert artifacts[0]["mime_type"] == "image/png"




def test_fusion_api_deduplicates_artifacts_by_session_path():
    class DuplicateArtifactRuntimeClient(FakeRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            for _ in range(2):
                yield AgentEvent(
                    type="artifact_created",
                    session_id=session_id,
                    metadata={
                        "name": "markers.csv",
                        "path": "results/markers.csv",
                        "mime_type": "text/csv",
                        "size_bytes": 42,
                    },
                )
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: DuplicateArtifactRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "make markers"})

    assert response.status_code == 200
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    assert [artifact["path"] for artifact in artifacts] == ["results/markers.csv"]


def test_fusion_api_does_not_promote_registered_input_to_artifact():
    session = ChatSession(
        id="sess-1",
        files=[
            StoredFile(
                id="file-1",
                name="input.csv",
                path="uploads/input.csv",
                mime_type="text/csv",
                size_bytes=42,
            )
        ],
    )
    event = AgentEvent(
        type="artifact_created",
        session_id=session.id,
        metadata={
            "name": "input.csv",
            "path": "uploads/input.csv",
            "mime_type": "text/csv",
            "size_bytes": 42,
        },
    )

    assert _is_registered_input_artifact(event, session) is True

def test_fusion_api_rejects_unsafe_artifact_event_from_runtime():
    class UnsafeRuntimeClient(FakeRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(
                type="artifact_created",
                session_id=session_id,
                metadata={"name": "secret", "path": "/etc/passwd", "mime_type": "text/plain", "size_bytes": 1},
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    client = TestClient(create_app(runtime_client_factory=lambda: UnsafeRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "bad artifact"})

    assert response.status_code == 200
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    assert artifacts == []
    traces = client.get("/chat/sessions/sess-1/traces").json()["traces"]
    assert traces[0]["type"] == "error"
    assert traces[0]["payload"]["metadata"]["error_code"] == "unsafe_artifact_path"


def test_fusion_api_artifact_sse_includes_persisted_artifact_id_for_ui_preview():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/chat/sessions", json={"session_id": "sess-1"})

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "make plot"})

    payloads = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]
    artifact_events = [payload for payload in payloads if payload["type"] == "artifact_created"]
    assert len(artifact_events) == 1
    assert artifact_events[0]["metadata"]["id"].startswith("artifact-")
