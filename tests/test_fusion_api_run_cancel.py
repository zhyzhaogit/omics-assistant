import pytest
from fastapi.testclient import TestClient

from biomni.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


class EmptyRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-cancel", "workspace_path": workspace_path}


def _client():
    return TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient()))


def test_fusion_api_cancels_running_run_and_records_ordered_event():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-cancel"})
    # Create a running run through the public storage-backed streaming entry point shape by direct API fixture.
    app_storage = client.app.state.fusion_storage
    app_storage.create_run(RunRecord(id="run-cancel", session_id="sess-cancel"))
    app_storage.append_event(
        EventRecord(
            event_id="event-1",
            run_id="run-cancel",
            session_id="sess-cancel",
            sequence=1,
            type="trace",
            payload=AgentEvent(type="trace", session_id="sess-cancel", run_id="run-cancel", content="started").to_dict(),
        )
    )

    response = client.post("/chat/sessions/sess-cancel/runs/run-cancel/cancel")

    assert response.status_code == 202
    body = response.json()
    assert body["run"]["status"] == "cancelled"
    assert body["run"]["ended_at"] is not None
    detail = client.get("/chat/sessions/sess-cancel/runs/run-cancel").json()
    assert [event["type"] for event in detail["events"]] == ["trace", "run_cancelled"]
    assert [event["sequence"] for event in detail["events"]] == [1, 2]
    assert detail["events"][1]["payload"]["metadata"] == {"cancelled_by": "user"}

    repeated = client.post("/chat/sessions/sess-cancel/runs/run-cancel/cancel")
    assert repeated.status_code == 404


def test_fusion_api_cancel_missing_or_completed_run_returns_404():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-cancel"})

    missing = client.post("/chat/sessions/sess-cancel/runs/missing/cancel")

    assert missing.status_code == 404
    storage = client.app.state.fusion_storage
    storage.create_run(RunRecord(id="run-done", session_id="sess-cancel"))
    storage.complete_run("sess-cancel", "run-done", status="completed")

    completed = client.post("/chat/sessions/sess-cancel/runs/run-done/cancel")

    assert completed.status_code == 404


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_storage_cancel_run_is_idempotent_for_running_only(tmp_path, storage_kind):
    storage = MemoryFusionStorage() if storage_kind == "memory" else SQLiteFusionStorage(str(tmp_path / "cancel.sqlite3"))
    storage.save_session(ChatSession(id="sess-cancel"))
    storage.create_run(RunRecord(id="run-cancel", session_id="sess-cancel"))

    cancelled = storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.")

    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.ended_at is not None
    assert cancelled.error_summary == "Cancelled by user."
    assert storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.") is None


def test_fusion_api_marks_stale_running_runs_failed_after_sqlite_restart(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))
    first.post("/chat/sessions", json={"session_id": "sess-stale"})
    first.app.state.fusion_storage.create_run(RunRecord(id="run-stale", session_id="sess-stale"))
    assert first.get("/chat/sessions/sess-stale/runs").json()["runs"][0]["status"] == "running"

    restarted = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))

    runs = restarted.get("/chat/sessions/sess-stale/runs").json()["runs"]
    assert runs[0]["status"] == "failed"
    assert runs[0]["ended_at"] is not None
    assert "restarted" in runs[0]["error_summary"].lower()
