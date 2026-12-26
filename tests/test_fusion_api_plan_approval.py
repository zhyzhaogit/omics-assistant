from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode, todo_write
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, PlanApprovalRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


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


def test_pending_approval_is_bound_to_the_run_in_the_request_path(monkeypatch):
    client = _client()
    storage = client.app.state.storage
    assert client.post("/api/v1/sessions", json={"session_id": "sess-plan"}).status_code == 200
    storage.create_run(RunRecord(id="previous", session_id="sess-plan"))
    storage.complete_run("sess-plan", "previous", status="completed")
    assert client.post("/api/v1/sessions/sess-plan/messages", json={"message": "plan first"}).status_code == 200
    approval = storage.get_plan_approval("sess-plan")
    assert approval.run_id != "previous" and approval.status == "pending"
    calls = []
    monkeypatch.setattr(
        PlanApprovalRuntimeClient, "decide_plan_approval", lambda *args, **kwargs: calls.append(args), raising=False
    )
    response = client.post(
        "/api/v1/sessions/sess-plan/runs/previous/plan-approval",
        json={"approval_id": approval.approval_id, "action": "approve"},
    )
    assert response.status_code == 404
    assert calls == []
    assert storage.get_plan_approval("sess-plan").status == "pending"
    assert storage.list_events("sess-plan", "previous") == []


def test_memory_storage_cancel_run_marks_pending_plan_approval_cancelled():
    storage = SQLiteFusionStorage(":memory:")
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


def test_save_plan_approval_rejects_cross_session_or_run_id_collision(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "collision.sqlite3")
    storage.save_session(ChatSession(id="sess-a"))
    storage.save_session(ChatSession(id="sess-b"))
    storage.create_run(RunRecord(id="run-a1", session_id="sess-a"))
    storage.complete_run("sess-a", "run-a1", status="completed")
    storage.create_run(RunRecord(id="run-a2", session_id="sess-a"))
    storage.create_run(RunRecord(id="run-b1", session_id="sess-b"))

    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="approval-shared",
            session_id="sess-a",
            run_id="run-a1",
            plan_id="plan-1",
            status="pending",
            summary="Original approval",
        )
    )

    # Same (approval_id, session_id, run_id) update succeeds including plan_id.
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="approval-shared",
            session_id="sess-a",
            run_id="run-a1",
            plan_id="plan-2",
            status="pending",
            summary="Updated approval",
        )
    )
    updated = storage.get_plan_approval("sess-a")
    assert updated is not None
    assert updated.plan_id == "plan-2"
    assert updated.summary == "Updated approval"

    # Cross-session collision fails and preserves original row.
    with pytest.raises(ValueError, match="different session or run"):
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="approval-shared",
                session_id="sess-b",
                run_id="run-b1",
                status="pending",
                summary="Hijack attempt",
            )
        )
    assert storage.get_plan_approval("sess-b") is None
    assert storage.get_plan_approval("sess-a").summary == "Updated approval"

    # Cross-run collision within the same session fails and preserves original row.
    with pytest.raises(ValueError, match="different session or run"):
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="approval-shared",
                session_id="sess-a",
                run_id="run-a2",
                status="pending",
                summary="Run hijack attempt",
            )
        )
    preserved = storage.get_plan_approval("sess-a")
    assert preserved is not None
    assert preserved.run_id == "run-a1"
    assert preserved.summary == "Updated approval"


def test_save_plan_approval_rejects_toctou_race_between_select_and_insert(tmp_path):
    """Even if a competing SQLite connection inserts after SELECT, rowcount==0 must raise and not touch sess-b."""
    import sqlite3
    from contextlib import contextmanager

    db_path = tmp_path / "race.sqlite3"
    storage = SQLiteFusionStorage(db_path)
    storage.save_session(ChatSession(id="sess-a"))
    storage.save_session(ChatSession(id="sess-b"))
    storage.create_run(RunRecord(id="run-a1", session_id="sess-a"))
    storage.create_run(RunRecord(id="run-b1", session_id="sess-b"))
    sess_b_before = storage.get_session("sess-b").updated_at

    original_ctx = storage._connection_context
    injected = False

    class RacingConn:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        @property
        def in_transaction(self) -> bool:
            return self._inner.in_transaction

        def __enter__(self) -> sqlite3.Connection:
            return self._inner.__enter__()

        def __exit__(self, exc_type, exc_val, exc_tb):
            return self._inner.__exit__(exc_type, exc_val, exc_tb)

        def execute(self, sql: str, params=()):
            nonlocal injected
            cur = self._inner.execute(sql, params)
            if not injected and "FROM plan_approvals" in sql:
                injected = True
                # Simulate another process/connection winning the insert while our DEFERRED tx saw None.
                with sqlite3.connect(db_path, timeout=5.0) as racer:
                    racer.execute(
                        """
                        INSERT INTO plan_approvals(
                            approval_id, session_id, run_id, plan_id, status, summary,
                            steps, reason, metadata, created_at, updated_at, decided_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "approval-race",
                            "sess-a",
                            "run-a1",
                            "plan-a",
                            "pending",
                            "Winner approval",
                            "[]",
                            None,
                            "{}",
                            "2026-01-01T00:00:00+00:00",
                            "2026-01-01T00:00:00+00:00",
                            None,
                        ),
                    )
                    racer.commit()
            return cur

    @contextmanager
    def racing_ctx():
        with original_ctx() as conn:
            yield RacingConn(conn)

    storage._connection_context = racing_ctx  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="different session or run"):
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="approval-race",
                session_id="sess-b",
                run_id="run-b1",
                status="pending",
                summary="Loser hijack attempt",
                updated_at="2099-01-01T00:00:00+00:00",
            )
        )

    assert injected is True
    assert storage.get_plan_approval("sess-b") is None
    assert storage.get_session("sess-b").updated_at == sess_b_before
    winner = storage.get_plan_approval("sess-a")
    assert winner is not None
    assert winner.summary == "Winner approval"
