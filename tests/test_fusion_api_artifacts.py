import hashlib
import json

import pytest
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


def _write_output(tmp_path, relative_path, content):
    path = tmp_path / "workspace/sess-1" / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _expected_snapshot_path(run_id, relative_path, content):
    return f".artifacts/{run_id}/{hashlib.sha256(content).hexdigest()}/{relative_path}"


def test_fusion_api_persists_artifact_events_and_lists_artifacts(tmp_path):
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/chat/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})
    _write_output(tmp_path, "artifacts/plot.png", b"plotdata")

    stream_response = client.post("/chat/sessions/sess-1/messages", json={"message": "make plot"})

    assert stream_response.status_code == 200
    assert "event: artifact_created" in stream_response.text
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    assert len(artifacts) == 1
    assert artifacts[0]["name"] == "plot.png"
    run_id = client.get("/chat/sessions/sess-1/runs").json()["runs"][0]["id"]
    assert artifacts[0]["path"] == _expected_snapshot_path(run_id, "artifacts/plot.png", b"plotdata")
    assert artifacts[0]["mime_type"] == "image/png"


def test_fusion_api_deduplicates_identical_artifacts_within_run(tmp_path):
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

    client = TestClient(
        create_app(runtime_client_factory=lambda: DuplicateArtifactRuntimeClient(), workspace_root=str(tmp_path))
    )
    client.post("/chat/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})
    _write_output(tmp_path, "results/markers.csv", b"gene,score\nA,1\n")

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "make markers"})

    assert response.status_code == 200
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    run_id = client.get("/chat/sessions/sess-1/runs").json()["runs"][0]["id"]
    assert [artifact["path"] for artifact in artifacts] == [
        _expected_snapshot_path(run_id, "results/markers.csv", b"gene,score\nA,1\n")
    ]
    payloads = [
        json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert [payload["type"] for payload in payloads].count("artifact_created") == 1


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


def test_fusion_api_artifact_sse_includes_persisted_artifact_id_for_ui_preview(tmp_path):
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/chat/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})
    _write_output(tmp_path, "artifacts/plot.png", b"plotdata")

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "make plot"})

    payloads = [
        json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    artifact_events = [payload for payload in payloads if payload["type"] == "artifact_created"]
    assert len(artifact_events) == 1
    assert artifact_events[0]["metadata"]["id"].startswith("artifact-")
    assert artifact_events[0]["metadata"]["source_path"] == "artifacts/plot.png"


def test_run_artifact_snapshot_rejects_internal_snapshot_sources(tmp_path):
    from services.fusion_api.app.main import _snapshot_run_artifact

    relative = ".artifacts/run-old/hash/results/result.txt"
    _write_output(tmp_path, relative, b"42")
    session = ChatSession(id="sess-1", workspace_path="workspace/sess-1")
    artifact = StoredFile(
        id="artifact-1", name="result.txt", path=relative,
        mime_type="text/plain", size_bytes=2,
    )

    assert _snapshot_run_artifact(tmp_path, session, artifact, "run-new") is None
    assert not (tmp_path / "workspace/sess-1/.artifacts/run-new").exists()


@pytest.mark.parametrize("internal", [".scratch", ".cache"])
@pytest.mark.parametrize("relative", ["check.csv", "check-link.csv", "result-link.csv"])
def test_fusion_api_rejects_explicit_internal_artifacts_and_aliases(tmp_path, relative, internal):
    relative = relative if relative == "check-link.csv" else f"{internal}/{relative}"
    _write_output(tmp_path, f"{internal}/check.csv", b"temporary")
    _write_output(tmp_path, "results/result.csv", b"deliverable")
    workspace = tmp_path / "workspace/sess-1"
    (workspace / "check-link.csv").symlink_to(workspace / f"{internal}/check.csv")
    (workspace / f"{internal}/result-link.csv").symlink_to(workspace / "results/result.csv")

    class ScratchRuntimeClient(FakeRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="artifact_created", session_id=session_id,
                             metadata={"name": "check.csv", "path": relative, "size_bytes": 9})
            yield AgentEvent(type="final_answer", session_id=session_id, content="Checked")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: ScratchRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/chat/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "check"})

    assert response.status_code == 200
    assert client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"] == []
    assert "event: artifact_created" not in response.text


@pytest.mark.parametrize("internal", [".scratch", ".cache"])
def test_fusion_workspace_reconciliation_excludes_internal_dirs_but_preserves_results_and_inputs(tmp_path, internal):
    from services.fusion_api.app.main import _workspace_file_snapshot

    class ScratchRuntimeClient(FakeRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            for relative in [f"{internal}/check.csv", f"results/{internal}/legitimate.csv", "results/.notes.txt"]:
                _write_output(tmp_path, relative, b"data")
            workspace = tmp_path / "workspace/sess-1"
            (workspace / "check-link.csv").symlink_to(workspace / f"{internal}/check.csv")
            (workspace / f"{internal}/result-link.csv").symlink_to(workspace / "results/.notes.txt")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Created outputs")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: ScratchRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/chat/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})
    _write_output(tmp_path, "uploads/input.csv", b"input")
    registered = client.post("/chat/sessions/sess-1/files", json={
        "name": "input.csv", "path": "uploads/input.csv", "mime_type": "text/csv", "size_bytes": 5,
    })
    assert registered.status_code == 200

    response = client.post("/chat/sessions/sess-1/messages", json={"message": "make output"})

    assert response.status_code == 200
    artifacts = client.get("/chat/sessions/sess-1/artifacts").json()["artifacts"]
    assert sorted(item["name"] for item in artifacts) == [".notes.txt", "legitimate.csv"]
    session = ChatSession(id="sess-1", workspace_path="workspace/sess-1")
    assert sorted(_workspace_file_snapshot(tmp_path, session)) == sorted([
        "results/.notes.txt", f"results/{internal}/legitimate.csv", "uploads/input.csv",
    ])
