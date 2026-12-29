from __future__ import annotations

import json

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.governance_pipeline import finalize_session_governance
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


def test_followup_cannot_attribute_previous_result_to_new_run(tmp_path):
    storage = SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="sess-lineage"))
    storage.create_run(RunRecord(id="run-old", session_id="sess-lineage"))
    storage.complete_run("sess-lineage", "run-old", status="completed")
    storage.create_run(RunRecord(id="run-new", session_id="sess-lineage"))
    (tmp_path / "de_results.csv").write_text("gene,log2FoldChange,padj\nOLD,2,0.001\n")
    finalize_session_governance(storage, "sess-lineage", workspace_dir=tmp_path, run_id="run-new")
    assert storage.get_session("sess-lineage").artifacts == []
    assert storage.get_claims("sess-lineage") == []


def test_repeated_output_filename_preserves_previous_download_and_run_lineage(tmp_path):
    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            path = tmp_path / session_id / "results" / "summary.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"feature,value\nM1,{message}\n")
            yield AgentEvent(
                type="artifact_created",
                session_id=session_id,
                metadata={
                    "name": "summary.csv",
                    "path": "results/summary.csv",
                    "mime_type": "text/csv",
                },
            )
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=Runtime, workspace_root=str(tmp_path), runtime_heartbeat_seconds=0, runtime_max_seconds=0
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-lineage"})
    client.post("/api/v1/sessions/sess-lineage/messages", json={"message": "1"})
    first = app.state.storage.get_session("sess-lineage").artifacts[0]
    client.post("/api/v1/sessions/sess-lineage/messages", json={"message": "2"})
    artifacts = app.state.storage.get_session("sess-lineage").artifacts
    assert len(artifacts) == 2
    assert artifacts[0].id != artifacts[1].id
    assert artifacts[0].sha256 != artifacts[1].sha256
    assert "M1,1" in client.get(f"/api/v1/sessions/sess-lineage/artifacts/{first.id}/content").text
    for run in app.state.storage.list_runs("sess-lineage"):
        events = app.state.storage.list_events("sess-lineage", run.id)
        outputs = [event.payload["metadata"] for event in events if event.type == "artifact_created"]
        assert outputs
        assert all(run.id in item["path"] and item["sha256"] for item in outputs)


def test_result_found_without_runtime_artifact_event_is_run_scoped(tmp_path):
    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            path = tmp_path / session_id / "results.csv"
            path.write_text("feature,value\nM1,3\n")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=Runtime, workspace_root=str(tmp_path), runtime_heartbeat_seconds=0, runtime_max_seconds=0
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-reconcile"})
    client.post("/api/v1/sessions/sess-reconcile/messages", json={"message": "inspect"})
    run = app.state.storage.list_runs("sess-reconcile")[0]
    assert run.status == "completed"
    artifact = app.state.storage.get_session("sess-reconcile").artifacts[0]
    assert run.id in artifact.path
    assert artifact.sha256
    assert any(event.type == "artifact_created" for event in app.state.storage.list_events("sess-reconcile", run.id))


def test_tooluniverse_provenance_file_is_frozen_into_run_archive(tmp_path):
    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            run_id = kwargs["run_id"]
            path = tmp_path / session_id / "results" / "tooluniverse" / run_id / "P05067.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"status": "protocol_ok", "run_id": run_id}) + "\n")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=Runtime, workspace_root=str(tmp_path), runtime_heartbeat_seconds=0, runtime_max_seconds=0
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-tooluniverse"})
    response = client.post("/api/v1/sessions/sess-tooluniverse/messages", json={"message": "query"})

    assert response.status_code == 200
    run = app.state.storage.list_runs("sess-tooluniverse")[0]
    artifact = next(
        item for item in app.state.storage.get_session("sess-tooluniverse").artifacts if item.name == "P05067.json"
    )
    assert artifact.path.startswith(f".artifacts/{run.id}/")
    assert artifact.sha256
    archived = tmp_path / "sess-tooluniverse" / artifact.path
    assert archived.is_file()
    assert json.loads(archived.read_text())["status"] == "protocol_ok"
    assert any(
        event.type == "artifact_created" and event.metadata.get("sha256") == artifact.sha256
        for event in app.state.storage.list_events("sess-tooluniverse", run.id)
    )


def test_early_artifact_event_is_not_registered_until_file_exists(tmp_path):
    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(
                type="artifact_created",
                session_id=session_id,
                metadata={
                    "name": "late.csv",
                    "path": "results/late.csv",
                    "mime_type": "text/csv",
                },
            )
            path = tmp_path / session_id / "results" / "late.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("feature,value\nM1,5\n")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=Runtime, workspace_root=str(tmp_path), runtime_heartbeat_seconds=0, runtime_max_seconds=0
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-late"})
    response = client.post("/api/v1/sessions/sess-late/messages", json={"message": "inspect"})
    artifact = app.state.storage.get_session("sess-late").artifacts[0]
    assert artifact.path.startswith(".artifacts/")
    assert artifact.sha256
    assert (tmp_path / "sess-late" / artifact.path).is_file()
    assert '"path": "results/late.csv"' not in response.text


def test_missing_artifact_never_becomes_downloadable(tmp_path):
    from services.fusion_api.app.main import _snapshot_run_artifact
    from services.fusion_api.app.main_models import StoredFile

    session = ChatSession(id="sess-missing")
    (tmp_path / session.id).mkdir()
    artifact = StoredFile(
        id="artifact-missing", name="missing.csv", path="missing.csv", mime_type="text/csv", size_bytes=1
    )
    assert _snapshot_run_artifact(tmp_path, session, artifact, "run-missing") is None


def test_repeated_filename_within_run_has_immutable_versions(tmp_path):
    from services.fusion_api.app.main import _snapshot_run_artifact
    from services.fusion_api.app.main_models import StoredFile

    session = ChatSession(id="sess-versions")
    workspace = tmp_path / session.id
    workspace.mkdir()
    source = workspace / "summary.csv"
    source.write_text("feature,value\nM1,1\n")
    first = _snapshot_run_artifact(
        tmp_path,
        session,
        StoredFile(
            id="first",
            name=source.name,
            path=source.name,
            mime_type="text/csv",
            size_bytes=0,
        ),
        "run-versions",
    )
    source.write_text("feature,value\nM1,2\n")
    second = _snapshot_run_artifact(
        tmp_path,
        session,
        StoredFile(
            id="second",
            name=source.name,
            path=source.name,
            mime_type="text/csv",
            size_bytes=0,
        ),
        "run-versions",
    )
    assert first.path != second.path
    assert "M1,1" in (workspace / first.path).read_text()
    assert "M1,2" in (workspace / second.path).read_text()
