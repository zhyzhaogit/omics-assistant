from __future__ import annotations

import pytest
from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, RunRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


class Runtime:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, **kwargs):
        yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_unexpected_runtime_exception_is_failed_and_reported(tmp_path):
    class BrokenRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="trace", session_id=session_id, content="Working")
            raise RuntimeError("unexpected execution failure")

    app = create_app(
        runtime_client_factory=BrokenRuntime,
        workspace_root=str(tmp_path),
        runtime_heartbeat_seconds=0,
        runtime_max_seconds=0,
    )
    client = TestClient(app)
    client.post("/chat/sessions", json={"session_id": "sess-failure"})
    response = client.post("/chat/sessions/sess-failure/messages", json={"message": "inspect"})
    assert response.status_code == 200
    assert "event: error" in response.text
    run = app.state.storage.list_runs("sess-failure")[0]
    assert run.status == "failed"
    assert "unexpected execution failure" in run.error_summary


def test_message_rejected_while_session_has_active_run(tmp_path):
    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/chat/sessions", json={"session_id": "sess-active"})
    app.state.storage.create_run(RunRecord(id="run-first", session_id="sess-active"))
    response = client.post("/chat/sessions/sess-active/messages", json={"message": "second task"})
    assert response.status_code == 409
    assert app.state.storage.get_session("sess-active").messages == []
    assert len(app.state.storage.list_runs("sess-active")) == 1


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_storage_rejects_second_active_run_but_accepts_followup(tmp_path, kind):
    storage = MemoryFusionStorage() if kind == "memory" else SQLiteFusionStorage(str(tmp_path / "test.sqlite3"))
    storage.save_session(ChatSession(id="sess-active"))
    storage.create_run(RunRecord(id="run-first", session_id="sess-active"))
    with pytest.raises(ValueError, match="active run"):
        storage.create_run(RunRecord(id="run-second", session_id="sess-active"))
    storage.complete_run("sess-active", "run-first", status="completed")
    storage.create_run(RunRecord(id="run-second", session_id="sess-active"))
    assert len(storage.list_runs("sess-active")) == 2


def test_failed_executor_probe_does_not_advertise_host_binaries(tmp_path):
    def unavailable():
        raise OSError("executor unavailable")

    client = TestClient(create_app(executor_environments_factory=unavailable, workspace_root=str(tmp_path)))
    executor = client.get("/chat/capabilities").json()["executor"]
    assert all(item["available"] is False for item in executor["languages"])
    assert all(item["available"] is False for item in executor["profiles"])
    assert all(item.get("reason") for item in executor["languages"])


def test_empty_runtime_stream_cannot_be_success(tmp_path):
    class EmptyRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            return iter(())

    app = create_app(
        runtime_client_factory=EmptyRuntime,
        workspace_root=str(tmp_path),
        runtime_heartbeat_seconds=0,
        runtime_max_seconds=0,
    )
    client = TestClient(app)
    client.post("/chat/sessions", json={"session_id": "sess-empty"})
    response = client.post("/chat/sessions/sess-empty/messages", json={"message": "inspect"})
    assert "event: error" in response.text
    assert app.state.storage.list_runs("sess-empty")[0].status == "failed"
