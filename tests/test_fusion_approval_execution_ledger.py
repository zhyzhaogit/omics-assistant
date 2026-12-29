import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, PlanApprovalRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


def _completion(action_id, exit_code, run_id="run"):
    return AgentEvent(
        type="execution_completed",
        session_id="session",
        run_id=run_id,
        metadata={
            "run_id": run_id,
            "action_id": action_id,
            "exit_code": exit_code,
            "ok": exit_code == 0,
            "timed_out": False,
            "cancelled": False,
        },
    )


@pytest.mark.parametrize("retry_action", [None, "A", "B", "C"])
def test_restart_requires_new_success_after_preapproval_failure(tmp_path, retry_action):
    db = tmp_path / "approval.sqlite3"
    storage = SQLiteFusionStorage(db)
    storage.save_session(ChatSession(id="session"))
    # C was already used by another run in the same session.
    storage.create_run(RunRecord(id="previous", session_id="session"))
    storage.append_next_event(EventRecord.from_event("session", "previous", _completion("C", 0, "previous")))
    storage.complete_run("session", "previous", status="completed")
    storage.create_run(RunRecord(id="run", session_id="session", status="awaiting_approval"))
    for event in (_completion("A", 0), _completion("B", 1)):
        storage.append_next_event(EventRecord.from_event("session", "run", event))
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="approval", session_id="session", run_id="run", status="pending", summary="Retry"
        )
    )
    storage.save_run_checkpoint("session", "run", {"version": 1, "message": "retry"})

    class Runtime:
        def decide_plan_approval(self, *args, **kwargs):
            return {"accepted": False, "resumed": False}

        def resume_run(self, session_id, run_id, **kwargs):
            if retry_action:
                yield _completion(retry_action, 0)
            yield AgentEvent(type="final_answer", content="Success")
            yield AgentEvent(type="done", metadata={"ok": True})

    app = create_app(runtime_client_factory=Runtime, storage_path=str(db), workspace_root=str(tmp_path))
    with TestClient(app) as client:
        endpoint = "/api/v1/sessions/session/runs/run"
        response = client.post(endpoint + "/plan-approval", json={"approval_id": "approval", "action": "approve"})
        assert response.status_code == 200 and response.json()["resumed"]
        assert client.get(endpoint + "/stream").status_code == 200
        recovered = retry_action == "C"
        events = app.state.storage.list_events("session", "run")
        assert app.state.storage.get_run_status("session", "run") == ("completed" if recovered else "failed")
        assert [event.metadata["ok"] for event in events if event.type == "done"] == [recovered]
        expected_answers = ["Success"] if recovered else []
        assert [event.payload["content"] for event in events if event.type == "final_answer"] == expected_answers
        messages = app.state.storage.get_session("session").messages
        assert [message.content for message in messages if message.role == "assistant"] == expected_answers
