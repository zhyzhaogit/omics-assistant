from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class _Runtime:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None, run_id=None):
        yield AgentEvent(
            type="trace",
            session_id=session_id,
            content="Runtime provenance recorded.",
            metadata={
                "phase": "runtime_provenance",
                "provenance": {
                    "schema_version": 1,
                    "run_id": run_id,
                    "retrieval": {"status": "known", "skills": []},
                    "environment": {"model": {"provider": "OpenAI", "model": "gpt-4o"}},
                },
            },
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_fusion_persists_runtime_provenance_in_run_snapshot_and_refreshes_from_sqlite(tmp_path):
    db = tmp_path / "fusion.sqlite3"
    client = TestClient(create_app(runtime_client_factory=_Runtime, storage_path=str(db), workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-provenance"})
    response = client.post("/api/v1/sessions/sess-provenance/messages", json={"message": "hello"})
    assert response.status_code == 200
    run = client.get("/api/v1/sessions/sess-provenance/runs").json()["runs"][0]
    assert run["metadata"]["provenance"]["run_id"] == run["id"]
    assert run["metadata"]["provenance"]["environment"]["model"] == {
        "provider": "OpenAI",
        "model": "gpt-4o",
    }
    assert "provenance" not in run["metadata"]["input_context"]

    refreshed = TestClient(
        create_app(runtime_client_factory=_Runtime, storage_path=str(db), workspace_root=str(tmp_path))
    )
    persisted = refreshed.get(f"/api/v1/sessions/sess-provenance/runs/{run['id']}").json()["run"]
    assert persisted["metadata"]["provenance"] == run["metadata"]["provenance"]


def test_fusion_rejects_foreign_provenance_before_normalizing_public_ids(tmp_path):
    class MismatchedRuntime(_Runtime):
        def stream_message(self, session_id, message, *, run_id, **kwargs):
            for event in super().stream_message(session_id, message, run_id="another-run"):
                event.run_id = run_id
                yield event

    client = TestClient(create_app(runtime_client_factory=MismatchedRuntime, workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "mismatch"})
    client.post("/api/v1/sessions/mismatch/messages", json={"message": "hello"})
    run = client.get("/api/v1/sessions/mismatch/runs").json()["runs"][0]
    assert run["status"] == "failed"
    assert "provenance" not in run["metadata"]
    events = client.get(f"/api/v1/sessions/mismatch/runs/{run['id']}").json()["events"]
    assert any(e["metadata"].get("error_code") == "runtime_evidence_identity_mismatch" for e in events)
    assert "another-run" not in str(events)


def test_fusion_rejects_duplicate_runtime_provenance_without_overwriting_snapshot(tmp_path):
    class DuplicateRuntime(_Runtime):
        def stream_message(self, session_id, message, *, files=None):
            for model in ("first", "second"):
                yield AgentEvent(
                    type="trace",
                    session_id=session_id,
                    metadata={
                        "phase": "runtime_provenance",
                        "provenance": {
                            "schema_version": 1,
                            "retrieval": {"status": "not_reported", "skills": []},
                            "environment": {"model": {"provider": "test", "model": model}},
                        },
                    },
                )
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=DuplicateRuntime, workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-duplicate"})
    response = client.post("/api/v1/sessions/sess-duplicate/messages", json={"message": "hello"})
    assert response.status_code == 200
    run = client.get("/api/v1/sessions/sess-duplicate/runs").json()["runs"][0]
    assert run["metadata"]["provenance"]["environment"]["model"]["model"] == "first"


def test_fusion_whitelists_runtime_provenance_fields(tmp_path):
    class SecretRuntime(_Runtime):
        def stream_message(self, session_id, message, *, files=None):
            event = next(super().stream_message(session_id, message, files=files))
            event.metadata["provenance"]["prompt"] = "must-not-leak"
            event.metadata["provenance"]["environment"]["api_key"] = "must-not-leak"
            yield event
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=SecretRuntime, workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-secret"})
    client.post("/api/v1/sessions/sess-secret/messages", json={"message": "hello"})
    run = client.get("/api/v1/sessions/sess-secret/runs").json()["runs"][0]
    assert "must-not-leak" not in str(run["metadata"]["provenance"])
    detail = client.get(f"/api/v1/sessions/sess-secret/runs/{run['id']}").json()
    assert "must-not-leak" not in str(detail)
