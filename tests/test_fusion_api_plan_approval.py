from __future__ import annotations

import sqlite3

from biomni.agent.events import AgentEvent, enter_plan_mode, todo_write
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, PlanApprovalRecord, RunRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


class PlanApprovalRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-plan", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield todo_write(
            {
                "mode": "create",
                "steps": [
                    {"title": "Inspect input matrix", "status": "completed"},
                    {"title": "Run DESeq2 model", "status": "pending"},
                ],
            },
            session_id=session_id,
        )
        yield enter_plan_mode(
            summary="Approve the reproducible DESeq2 plan before execution.",
            steps=[
                {"id": "todo-1", "title": "Inspect input matrix", "status": "completed"},
                {"id": "todo-2", "title": "Run DESeq2 model", "status": "pending"},
            ],
            approval_id="approval-fixed",
            plan_id="plan-fixed",
            session_id=session_id,
        )
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(db_path=None):
    kwargs = {"runtime_client_factory": lambda: PlanApprovalRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    return TestClient(create_app(**kwargs))


def _create_and_stream(client: TestClient) -> str:
    assert client.post("/api/v1/sessions", json={"session_id": "sess-plan"}).status_code == 200
    response = client.post("/api/v1/sessions/sess-plan/messages", json={"message": "plan first"})
    assert response.status_code == 200
    assert "event: enter_plan_mode" in response.text
    run = client.get("/api/v1/sessions/sess-plan/runs").json()["runs"][0]
    return run["id"]


def test_fusion_api_persists_todo_write_and_pending_plan_approval():
    client = _client()
    run_id = _create_and_stream(client)

    plan = client.get("/api/v1/sessions/sess-plan/plan").json()["steps"]
    assert [step["title"] for step in plan] == ["Inspect input matrix", "Run DESeq2 model"]
    assert [step["status"] for step in plan] == ["completed", "pending"]

    approval = client.get("/api/v1/sessions/sess-plan/plan-approval").json()["approval"]
    assert approval["status"] == "pending"
    assert approval["approval_id"] == "approval-fixed"
    assert approval["run_id"] == run_id
    assert approval["plan_id"] == "plan-fixed"
    assert approval["summary"] == "Approve the reproducible DESeq2 plan before execution."
    assert approval["steps"][1]["title"] == "Run DESeq2 model"


def test_fusion_api_approve_and_reject_plan_approval_append_ordered_events():
    client = _client()
    run_id = _create_and_stream(client)

    response = client.post(
        f"/api/v1/sessions/sess-plan/runs/{run_id}/plan-approval",
        json={"approval_id": "approval-fixed", "action": "approve"},
    )

    assert response.status_code == 200
    assert response.json()["approval"]["status"] == "approved"
    assert response.json()["action"] == "approve"
    assert response.json()["event"]["type"] == "plan_approved"
    events = client.get(f"/api/v1/sessions/sess-plan/runs/{run_id}").json()["events"]
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert events[-1]["type"] == "plan_approved"
    assert events[-1]["payload"]["metadata"]["approval_id"] == "approval-fixed"
    assert events[-1]["payload"]["metadata"]["action"] == "approve"

    repeated = client.post(
        f"/api/v1/sessions/sess-plan/runs/{run_id}/plan-approval",
        json={"approval_id": "approval-fixed", "action": "reject", "feedback": "too broad"},
    )
    assert repeated.status_code == 409


def test_fusion_api_reject_plan_approval_persists_reason_across_sqlite_restart(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path)
    run_id = _create_and_stream(client)

    response = client.post(
        f"/api/v1/sessions/sess-plan/runs/{run_id}/plan-approval",
        json={"approval_id": "approval-fixed", "action": "reject", "feedback": "needs narrower scope"},
    )

    assert response.status_code == 200
    restarted = _client(db_path)
    approval = restarted.get("/api/v1/sessions/sess-plan/plan-approval").json()["approval"]
    assert approval["status"] == "rejected"
    assert approval["reason"] == "needs narrower scope"
    assert approval["feedback"] == "needs narrower scope"

    replay = restarted.post("/api/v1/sessions/sess-plan/replay").json()
    snapshot = restarted.get(f"/api/v1/replays/{replay['id']}").json()
    assert snapshot["plan_approval"]["status"] == "rejected"
    serialized = str(snapshot)
    assert "api_key" not in serialized.lower()
    assert "token=" not in serialized.lower()
    assert "password" not in serialized.lower()

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM plan_approvals WHERE session_id = 'sess-plan'").fetchone()[0] == 1


def test_fusion_api_plan_approval_rejects_missing_or_stale_requests():
    client = _client()
    assert client.post("/api/v1/sessions", json={"session_id": "sess-plan"}).status_code == 200

    missing = client.post(
        "/api/v1/sessions/sess-plan/runs/run-missing/plan-approval",
        json={"approval_id": "approval-fixed", "action": "approve"},
    )
    assert missing.status_code == 404

    blank_edit = client.post(
        "/api/v1/sessions/sess-plan/runs/run-missing/plan-approval",
        json={"approval_id": "approval-fixed", "action": "edit_and_resume", "feedback": "   "},
    )
    assert blank_edit.status_code == 422


def test_memory_storage_cancel_run_marks_pending_plan_approval_cancelled():
    storage = MemoryFusionStorage()
    storage.save_session(ChatSession(id="sess-plan"))
    storage.create_run(RunRecord(id="run-plan", session_id="sess-plan"))
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="approval-fixed",
            session_id="sess-plan",
            run_id="run-plan",
            status="pending",
            summary="Approve plan",
        )
    )

    assert storage.cancel_run("sess-plan", "run-plan", error_summary="Cancelled by user.") is not None

    approval = storage.get_plan_approval("sess-plan")
    assert approval is not None
    assert approval.status == "cancelled"
    assert approval.reason == "Cancelled by user."
    assert approval.decided_at is not None


def test_sqlite_storage_cancel_run_marks_pending_plan_approval_cancelled(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "fusion.sqlite3")
    storage.save_session(ChatSession(id="sess-plan"))
    storage.create_run(RunRecord(id="run-plan", session_id="sess-plan"))
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="approval-fixed",
            session_id="sess-plan",
            run_id="run-plan",
            status="pending",
            summary="Approve plan",
        )
    )

    assert storage.cancel_run("sess-plan", "run-plan", error_summary="Cancelled by user.") is not None

    approval = storage.get_plan_approval("sess-plan")
    assert approval is not None
    assert approval.status == "cancelled"
    assert approval.reason == "Cancelled by user."
    assert approval.decided_at is not None
