"""Tests for Track 3: Schema v6, lifespan single-query reconciliation, checkpoint resume, watchdog, and thread-safe SQLite :memory:."""

from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode
from omics_assistant.agent.executor_client import retry_workspace_path
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.agent_runtime.app.main import create_app as create_runtime_app
from services.fusion_api.app.artifact_helpers import _workspace_file_snapshot
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db.migrations import migrate_database_file
from services.fusion_api.app.db.schema import (
    apply_schema_v3,
    apply_schema_v4,
    apply_schema_v5,
    apply_schema_v6,
    create_schema_v2,
)
from services.fusion_api.app.main import create_app as create_fusion_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, PlanApprovalRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage

if TYPE_CHECKING:
    from pathlib import Path


def test_schema_v5_to_v6_migration_and_active_runs_partial_index(tmp_path: Path) -> None:
    db_path = tmp_path / "v5.sqlite3"
    conn = sqlite3.connect(str(db_path))
    create_schema_v2(conn)
    apply_schema_v3(conn)
    apply_schema_v4(conn)
    apply_schema_v5(conn)
    conn.execute(
        "INSERT INTO sessions(id, project_id, owner_user_id, workspace_path, title, created_at, updated_at) "
        "VALUES ('s-v5', 'biomni-general-biology', 'user-local-dev', 's-v5', 'Legacy v5', '2026-01-01', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO runs(id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata) "
        "VALUES ('r-v5', 's-v5', 'user-local-dev', 'completed', '2026-01-01', '2026-01-01', NULL, '{}')"
    )
    conn.execute("PRAGMA user_version = 5")
    conn.commit()
    conn.close()

    result = migrate_database_file(db_path)
    assert result["version"] == FUSION_SCHEMA_VERSION == 7
    assert result["applied"] == ["v6_run_durability_heartbeat_and_checkpoints", "v7_message_run_ownership"]

    with sqlite3.connect(str(db_path)) as check:
        apply_schema_v6(check)  # idempotent
        cols = {row[1] for row in check.execute("PRAGMA table_info(runs)").fetchall()}
        assert {"worker_instance_id", "heartbeat_at", "checkpoint_json"} <= cols
        indexes = {row[1] for row in check.execute("SELECT * FROM sqlite_master WHERE type='index'").fetchall()}
        assert "idx_runs_active_status" in indexes
        # Verify query planner can use the partial index for active runs
        plan_rows = check.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM runs WHERE status IN ('running', 'awaiting_approval', 'queued')"
        ).fetchall()
        assert any("idx_runs_active_status" in str(row) for row in plan_rows), plan_rows

    storage = SQLiteFusionStorage(str(db_path))
    assert storage.get_run("s-v5", "r-v5") is not None
    assert storage.list_active_runs() == []


def test_sqlite_memory_storage_is_thread_safe_under_concurrent_load() -> None:
    storage = SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="sess-conc"))
    storage.create_run(RunRecord(id="run-conc", session_id="sess-conc", worker_instance_id="w-1"))

    def worker(idx: int) -> None:
        storage.touch_run_heartbeat("sess-conc", "run-conc", worker_instance_id=f"w-{idx}")
        storage.save_run_checkpoint("sess-conc", "run-conc", {"step": idx})
        storage.append_next_event(
            EventRecord(
                event_id=f"evt-{idx}",
                run_id="run-conc",
                session_id="sess-conc",
                sequence=0,
                type="trace",
                payload={"type": "trace", "content": f"msg-{idx}"},
            )
        )
        assert storage.get_run("sess-conc", "run-conc") is not None
        assert storage.get_run_checkpoint("sess-conc", "run-conc") is not None

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(40)))

    events = storage.list_events("sess-conc", "run-conc")
    assert [e.sequence for e in events] == list(range(1, 41))


def test_startup_reconciliation_runs_in_lifespan_not_create_app_and_preserves_checkpointed_approval(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "lifespan.sqlite3"
    storage = SQLiteFusionStorage(str(db_path))
    storage.save_session(ChatSession(id="s-running", workspace_path="s-running"))
    storage.create_run(RunRecord(id="r-running", session_id="s-running", status="running"))

    storage.save_session(ChatSession(id="s-ckpt", workspace_path="s-ckpt"))
    storage.create_run(RunRecord(id="r-ckpt", session_id="s-ckpt", status="awaiting_approval"))
    storage.save_run_checkpoint(
        "s-ckpt",
        "r-ckpt",
        {"version": 1, "approval_id": "appr-ckpt", "message": "Analyze GSE12345", "summary": "Plan"},
    )
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="appr-ckpt",
            session_id="s-ckpt",
            run_id="r-ckpt",
            status="pending",
            summary="Plan",
            steps=[{"id": "step-1", "title": "QC"}],
        )
    )

    cancel_calls: list[tuple[str, str, bool]] = []

    class TrackingRuntime:
        def cancel_run(self, session_id: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
            cancel_calls.append((session_id, run_id, fence))
            return {"accepted": True, "terminated": True, "namespace_reset": False}

    # create_app() must NOT perform startup reconciliation or HTTP calls at module import time.
    app = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(tmp_path / "ws"),
        runtime_client_factory=lambda: TrackingRuntime(),
        run_watchdog_interval_seconds=0,
    )
    assert cancel_calls == []
    assert app.state.storage.get_run("s-running", "r-running").status == "running"

    # Entering lifespan executes single-query reconciliation immediately before any request.
    with TestClient(app):
        assert cancel_calls == [("s-running", "r-running", True)]
        assert app.state.storage.get_run("s-running", "r-running").status == "cancelled"
        # Checkpointed awaiting_approval run is preserved across restart!
        ckpt_run = app.state.storage.get_run("s-ckpt", "r-ckpt")
        assert ckpt_run is not None
        assert ckpt_run.status == "awaiting_approval"
        assert app.state.storage.get_plan_approval("s-ckpt").status == "pending"


def test_checkpointed_awaiting_approval_resumes_across_api_and_runtime_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "resume.sqlite3"
    ws_root = tmp_path / "ws"
    resumed_calls: list[dict] = []

    class PreRestartRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s-res", "workspace_path": workspace_path}

        def stream_message(
            self, session_id, message, *, files=None, history=None, run_id=None, task_context=None, execution_mode="run"
        ):
            yield enter_plan_mode(
                summary="Run differential expression on counts.csv",
                steps=[{"id": "s1", "title": "Normalize"}, {"id": "s2", "title": "DESeq2"}],
                approval_id="appr-survive",
                session_id=session_id,
                run_id=run_id,
            )
            # Simulate API/runtime crash while awaiting approval by holding briefly until test inspects
            time.sleep(0.05)

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            return {"accepted": False, "resumed": False}

    class PostRestartRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s-res", "workspace_path": workspace_path}

        def cancel_run(self, session_id, run_id, *, fence=False):
            return {"accepted": True, "terminated": True, "namespace_reset": False}

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            # Runtime restarted, so in-memory approval gate is gone.
            return {"accepted": False, "resumed": False}

        def resume_run(self, session_id, run_id, *, approval_id, action, feedback=None, checkpoint=None):
            resumed_calls.append(
                {
                    "session_id": session_id,
                    "run_id": run_id,
                    "approval_id": approval_id,
                    "action": action,
                    "feedback": feedback,
                    "checkpoint": checkpoint,
                }
            )
            yield AgentEvent(
                type="trace",
                session_id=session_id,
                run_id=run_id,
                content="Resumed from checkpoint",
                metadata={"phase": "plan_resumed", "resumed_from_checkpoint": True},
            )
            yield AgentEvent(
                type="final_answer",
                session_id=session_id,
                run_id=run_id,
                content="DE analysis completed after restart: TP53 log2FC=2.4",
            )
            yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": True})

    # Seed durable awaiting_approval run with checkpoint (as saved on enter_plan_mode before crash)
    app1 = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(ws_root),
        runtime_client_factory=lambda: PreRestartRuntime(),
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app1) as client1:
        assert client1.post("/api/v1/sessions", json={"session_id": "s-res"}).status_code == 200
        storage1 = app1.state.storage
        storage1.create_run(RunRecord(id="run-res-1", session_id="s-res", status="awaiting_approval"))
        storage1.append_next_event(
            EventRecord(
                event_id="evt-enter-plan",
                run_id="run-res-1",
                session_id="s-res",
                sequence=0,
                type="enter_plan_mode",
                payload=enter_plan_mode(
                    summary="Run differential expression",
                    steps=[{"id": "s1", "title": "Normalize"}],
                    approval_id="appr-survive",
                    session_id="s-res",
                    run_id="run-res-1",
                ).to_dict(),
            )
        )
        storage1.save_plan_approval(
            PlanApprovalRecord(
                approval_id="appr-survive",
                session_id="s-res",
                run_id="run-res-1",
                status="pending",
                summary="Run differential expression",
                steps=[{"id": "s1", "title": "Normalize"}],
            )
        )
        storage1.save_run_checkpoint(
            "s-res",
            "run-res-1",
            {
                "version": 1,
                "run_id": "run-res-1",
                "session_id": "s-res",
                "workspace_path": "s-res",
                "approval_id": "appr-survive",
                "summary": "Run differential expression",
                "steps": [{"id": "s1", "title": "Normalize"}],
                "message": "Run DE on counts.csv",
                "files": [],
                "history": [],
                "task_context": {"project_id": "biomni-general-biology"},
                "execution_mode": "plan",
            },
        )

    # Restart API against the same SQLite database
    app2 = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(ws_root),
        runtime_client_factory=lambda: PostRestartRuntime(),
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app2) as client2:
        # Run survives restart in awaiting_approval
        before = client2.get("/api/v1/sessions/s-res/runs/run-res-1").json()
        assert before["run"]["status"] == "awaiting_approval"

        # User approves after restart -> triggers checkpoint resume on the SAME run_id
        approve_resp = client2.post(
            "/api/v1/sessions/s-res/runs/run-res-1/plan-approval",
            json={"approval_id": "appr-survive", "action": "edit_and_resume", "feedback": "Use FDR < 0.01"},
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["resumed"] is True

        # Wait briefly for background resume worker to finish
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            detail = client2.get("/api/v1/sessions/s-res/runs/run-res-1").json()
            if detail["run"]["status"] == "completed":
                break
            time.sleep(0.02)

        detail = client2.get("/api/v1/sessions/s-res/runs/run-res-1").json()
        assert detail["run"]["status"] == "completed"
        events = detail["events"]
        # Strictly monotonic sequence numbers across restart boundary on the SAME run_id
        assert [e["sequence"] for e in events] == list(range(1, len(events) + 1))
        types = [e["type"] for e in events]
        assert "enter_plan_mode" in types
        assert "plan_approved" in types
        assert "final_answer" in types
        assert types[-1] == "done"
        assert len(resumed_calls) == 1
        assert resumed_calls[0]["run_id"] == "run-res-1"
        assert resumed_calls[0]["feedback"] == "Use FDR < 0.01"

        # Assistant message persisted to session
        sess = client2.get("/api/v1/sessions/s-res").json()
        assert any("TP53 log2FC=2.4" in m["content"] for m in sess["messages"])

        # Resumable SSE tail after sequence 1 returns all resumed events cleanly
        stream_resp = client2.get("/api/v1/sessions/s-res/runs/run-res-1/stream?after_sequence=1")
        assert stream_resp.status_code == 200
        assert "event: plan_approved" in stream_resp.text
        assert "event: final_answer" in stream_resp.text
        assert "event: done" in stream_resp.text


def test_heartbeat_watchdog_fences_stale_running_run(tmp_path: Path) -> None:
    db_path = tmp_path / "watchdog.sqlite3"
    ws_root = tmp_path / "ws"
    fenced_calls: list[tuple[str, str, bool]] = []
    fenced_event = threading.Event()

    class WatchdogRuntime:
        def cancel_run(self, session_id: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
            fenced_calls.append((session_id, run_id, fence))
            fenced_event.set()
            return {"accepted": True, "terminated": True, "namespace_reset": False}

    app = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(ws_root),
        runtime_client_factory=lambda: WatchdogRuntime(),
        run_watchdog_interval_seconds=0.05,
        run_heartbeat_stale_seconds=1.0,
    )
    with TestClient(app):
        # Insert a running run AFTER startup with an expired heartbeat (simulating runtime OOM / hung worker)
        stale_ts = (datetime.now(UTC) - timedelta(seconds=120)).isoformat()
        app.state.storage.save_session(ChatSession(id="s-stale", workspace_path="s-stale"))
        app.state.storage.create_run(
            RunRecord(
                id="r-stale",
                session_id="s-stale",
                status="running",
                started_at=stale_ts,
                heartbeat_at=stale_ts,
                worker_instance_id="dead-worker-999",
            )
        )
        assert fenced_event.wait(timeout=3.0), "Watchdog did not fence stale run"
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            run = app.state.storage.get_run("s-stale", "r-stale")
            if run and run.status == "cancelled":
                break
            time.sleep(0.02)
        run = app.state.storage.get_run("s-stale", "r-stale")
        assert run is not None
        assert run.status == "cancelled"
        assert ("s-stale", "r-stale", True) in fenced_calls


def test_runtime_resume_endpoint_recreates_session_and_streams_on_same_run_id() -> None:
    captured: list[dict] = []

    class FakeAdapter:
        def bind_run(self, _run_id: str) -> None:
            pass

        def stream_message(self, message: str, *, files=None, history=None, task_context=None, execution_mode="run"):
            captured.append({"message": message, "execution_mode": execution_mode, "task_context": task_context})
            yield AgentEvent(type="final_answer", content="Resumed execution result")
            yield AgentEvent(type="done", metadata={"ok": True})

    app = create_runtime_app(adapter_factory=lambda **_kw: FakeAdapter())
    with TestClient(app) as client:
        resp = client.post(
            "/sessions/sess-cold/runs/run-same-42/resume",
            json={
                "approval_id": "appr-42",
                "action": "edit_and_resume",
                "feedback": "Add volcano plot",
                "checkpoint": {
                    "message": "Analyze counts",
                    "summary": "DESeq2 workflow",
                    "steps": [{"title": "QC"}, {"title": "DE"}],
                    "task_context": {"project_id": "proj-x", "tenant_uid": 21234},
                },
            },
        )
        assert resp.status_code == 200
        assert "event: trace" in resp.text
        assert "resumed_from_checkpoint" in resp.text
        assert "event: final_answer" in resp.text
        assert "run-same-42" in resp.text
        assert len(captured) == 1
        assert captured[0]["execution_mode"] == "run"
        assert "Add volcano plot" in captured[0]["message"]
        assert captured[0]["task_context"]["tenant_uid"] == 21234


def test_concurrent_post_restart_plan_approvals_do_not_cancel_winner(tmp_path: Path) -> None:
    """Two simultaneous approve requests after restart must let exactly one win and never cancel it."""
    db_path = tmp_path / "race.sqlite3"
    ws_root = tmp_path / "ws"
    resume_started = threading.Event()
    allow_resume_finish = threading.Event()
    decide_barrier = threading.Barrier(2)
    resume_count = 0
    resume_lock = threading.Lock()

    class RaceRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s-race", "workspace_path": workspace_path}

        def cancel_run(self, session_id, run_id, *, fence=False):
            return {"accepted": True, "terminated": True, "namespace_reset": False}

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            # Force both requests past initial pending check before either decides.
            decide_barrier.wait(timeout=3.0)
            return {"accepted": False, "resumed": False}

        def resume_run(self, session_id, run_id, *, approval_id, action, feedback=None, checkpoint=None):
            nonlocal resume_count
            with resume_lock:
                resume_count += 1
            resume_started.set()
            assert allow_resume_finish.wait(timeout=3.0)
            yield AgentEvent(type="final_answer", session_id=session_id, run_id=run_id, content="Winner completed")
            yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": True})

    storage = SQLiteFusionStorage(str(db_path))
    storage.save_session(ChatSession(id="s-race", workspace_path="s-race"))
    storage.create_run(RunRecord(id="run-race", session_id="s-race", status="awaiting_approval"))
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="appr-race",
            session_id="s-race",
            run_id="run-race",
            status="pending",
            summary="Plan",
            steps=[{"id": "s1", "title": "Step 1"}],
        )
    )
    storage.save_run_checkpoint(
        "s-race",
        "run-race",
        {"version": 1, "run_id": "run-race", "session_id": "s-race", "message": "Run", "summary": "Plan"},
    )

    app = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(ws_root),
        runtime_client_factory=lambda: RaceRuntime(),
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app) as client:

        def _post():
            return client.post(
                "/api/v1/sessions/s-race/runs/run-race/plan-approval",
                json={"approval_id": "appr-race", "action": "approve"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_post)
            f2 = pool.submit(_post)
            r1 = f1.result(timeout=5.0)
            r2 = f2.result(timeout=5.0)

        statuses = sorted([r1.status_code, r2.status_code])
        assert statuses == [200, 409]
        assert resume_started.wait(timeout=3.0)
        allow_resume_finish.set()

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            detail = client.get("/api/v1/sessions/s-race/runs/run-race").json()
            if detail["run"]["status"] in {"completed", "cancelled", "failed"}:
                break
            time.sleep(0.02)

        detail = client.get("/api/v1/sessions/s-race/runs/run-race").json()
        assert detail["run"]["status"] == "completed"
        assert resume_count == 1


@pytest.mark.parametrize(
    ("kind", "archive_fails"),
    [
        ("retry", False),
        ("retry", True),
        ("missing_inputs", False),
        ("chat", False),
        ("chat", True),
        ("invalid_snapshot", False),
        ("empty", False),
        ("legacy", False),
    ],
)
def test_post_restart_reject_emits_terminal_done_and_orphaned_checkpoint_is_fenced(
    tmp_path: Path, monkeypatch, kind: str, archive_fails: bool
) -> None:
    db_path = tmp_path / "reject_and_orphan.sqlite3"
    ws_root = tmp_path / "ws"

    class RejectRuntime:
        def cancel_run(self, session_id, run_id, *, fence=False):
            return {"accepted": True, "terminated": True, "namespace_reset": False}

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            return {"accepted": False, "resumed": False}

    storage = SQLiteFusionStorage(str(db_path))
    # 1. Valid checkpointed awaiting_approval run with matching pending approval
    session = ChatSession(id="s-rej", workspace_path="s-rej")
    storage.save_session(session)
    workspace = ws_root / session.id
    workspace.mkdir(parents=True)
    original = workspace / ("uploads/input.csv" if kind == "empty" else "input.csv")
    original.parent.mkdir(exist_ok=True)
    original.write_text("session file")
    metadata = {}
    working = workspace
    if kind in {"retry", "missing_inputs"}:
        working = retry_workspace_path(workspace, "run-rej")
        working.mkdir(parents=True)
        (working / "input.csv").write_text("frozen copy")
        metadata = {"retry_run_id": "source"}
        if kind == "retry":
            metadata["input_context"] = {"inputs": [{"path": "input.csv"}]}
    elif kind in {"chat", "empty"}:
        metadata = {"workspace_snapshot": _workspace_file_snapshot(ws_root, session)}
    elif kind == "invalid_snapshot":
        metadata = {"workspace_snapshot": {"input.csv": {}}}
    storage.create_run(RunRecord(id="run-rej", session_id="s-rej", status="awaiting_approval", metadata=metadata))
    partial = working / "results/partial.csv"
    partial.parent.mkdir()
    partial.write_text("saved before approval")
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="appr-rej",
            session_id="s-rej",
            run_id="run-rej",
            status="pending",
            summary="Plan",
            steps=[],
        )
    )
    storage.save_run_checkpoint("s-rej", "run-rej", {"version": 1, "message": "Analyze"})

    # 2. Orphaned checkpointed awaiting_approval run with NO matching pending approval -> must be fenced
    storage.save_session(ChatSession(id="s-orphan", workspace_path="s-orphan"))
    storage.create_run(RunRecord(id="run-orphan", session_id="s-orphan", status="awaiting_approval"))
    storage.save_run_checkpoint("s-orphan", "run-orphan", {"version": 1, "message": "Orphan"})

    app = create_fusion_app(
        storage_path=str(db_path),
        workspace_root=str(ws_root),
        runtime_client_factory=lambda: RejectRuntime(),
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app) as client:
        # Orphaned checkpoint run was fenced on startup instead of wedging the session
        assert app.state.storage.get_run("s-orphan", "run-orphan").status == "cancelled"
        if kind == "retry":
            file = {"name": "partial.csv", "path": "results/partial.csv", "mime_type": "text/csv", "size_bytes": 1}
            assert client.post("/api/v1/sessions/s-rej/files", json=file).is_success

        # Valid checkpoint run survived; rejecting after restart appends plan_rejected + terminal done
        if archive_fails:

            def fail_archive(*args, **kwargs):
                raise OSError("archive unavailable")

            monkeypatch.setattr(app.state.deps, "reconcile_workspace_artifacts", fail_archive)
        resp = client.post(
            "/api/v1/sessions/s-rej/runs/run-rej/plan-approval",
            json={"approval_id": "appr-rej", "action": "reject", "feedback": "Stop here"},
        )
        assert resp.status_code == 200
        detail = client.get("/api/v1/sessions/s-rej/runs/run-rej").json()
        assert detail["run"]["status"] == "cancelled"
        event_types = [e["type"] for e in detail["events"]]
        assert event_types[-2:] == ["plan_rejected", "done"]
        assert detail["events"][-1]["metadata"]["rejected"] is True
        assert detail["events"][-1]["metadata"]["ok"] is False
        if archive_fails or kind in {"missing_inputs", "invalid_snapshot"}:
            assert event_types[0] == "error"
            assert detail["events"][0]["metadata"]["error_code"] == "finalization_failed"
        elif kind == "legacy":
            assert event_types == ["plan_rejected", "done"]
            assert client.get("/api/v1/sessions/s-rej/artifacts").json()["artifacts"] == []
        else:
            assert event_types == ["artifact_created", "plan_rejected", "done"]
            [item] = client.get("/api/v1/sessions/s-rej/artifacts").json()["artifacts"]
            assert item["path"].startswith(".artifacts/run-rej/")
            assert (ws_root / "s-rej" / item["path"]).read_text() == "saved before approval"
        if kind == "retry" and not archive_fails:
            assert not working.exists()
        else:
            assert partial.read_text() == "saved before approval"
        assert original.read_text() == "session file"


@pytest.mark.parametrize("context_mode", ["plan", "run"])
def test_runtime_resume_endpoint_preserves_package_install_checkpoint_details(context_mode) -> None:
    captured: list[dict] = []

    class FakeAdapter:
        def bind_run(self, _run_id: str) -> None:
            pass

        def stream_message(self, message: str, *, files=None, history=None, task_context=None, execution_mode="run"):
            captured.append({"message": message, "task_context": task_context})
            yield AgentEvent(type="final_answer", content="Installed and finished")
            yield AgentEvent(type="done", metadata={"ok": True})

    app = create_runtime_app(adapter_factory=lambda **_kw: FakeAdapter())
    with TestClient(app) as client:
        resp = client.post(
            "/sessions/sess-pkg/runs/run-pkg-1/resume",
            json={
                "approval_id": "appr-pkg",
                "action": "approve",
                "checkpoint": {
                    "approval_kind": "package_install",
                    "package_request": {"ecosystem": "python", "packages": ["scanpy", "anndata"]},
                    "message": "Run single-cell clustering",
                    "execution_mode": "run",
                    "task_context": {"project_id": "proj-sc", "execution_mode": context_mode},
                },
            },
        )
        assert resp.status_code == 200
        assert len(captured) == 1
        assert "scanpy, anndata" in captured[0]["message"]
        assert captured[0]["task_context"]["execution_mode"] == context_mode
        assert captured[0]["task_context"]["approved_package_request"] == {
            "ecosystem": "python",
            "packages": ["scanpy", "anndata"],
        }


@pytest.mark.parametrize(
    "checkpoint",
    [
        {"approval_kind": "other"},
        {"approval_id": "another"},
        {"approval_kind": "plan", "package_request": {"packages": ["example"]}},
        {"approval_kind": "package_install", "previous_approvals": ["broken"]},
        {"approval_kind": "package_install", "previous_approvals": [{"approval_kind": "plan"}]},
    ],
)
def test_runtime_rejects_inconsistent_recovery_before_dispatch(checkpoint):
    calls = []
    app = create_runtime_app(adapter_factory=lambda **kwargs: calls.append(kwargs))
    with TestClient(app) as client:
        response = client.post(
            "/sessions/session/runs/run/resume",
            json={
                "approval_id": "current",
                "action": "approve",
                "checkpoint": {"execution_mode": "plan", **checkpoint},
            },
        )
    assert response.status_code == 409
    assert not calls


@pytest.mark.parametrize(
    ("saved", "checkpoint", "earlier"),
    [
        ({}, {"approval_kind": "package_install", "package_request": {"packages": ["example"]}}, None),
        ({"approval_kind": "package_install"}, {"approval_kind": "plan"}, None),
        (
            {"approval_kind": "package_install", "package_request": {"packages": ["one"]}},
            {"approval_kind": "package_install", "package_request": {"packages": ["two"]}},
            None,
        ),
        ({}, {"steps": [{"title": "Different action"}]}, None),
        ({}, {}, {"approval_kind": "unknown"}),
        (
            {"approval_kind": "package_install"},
            {"approval_kind": "package_install", "execution_mode": "plan"},
            {"approval_kind": "plan", "package_request": {"packages": ["example"]}},
        ),
    ],
)
def test_cold_resume_requires_the_saved_request_before_release_or_claim(tmp_path, saved, checkpoint, earlier):
    calls = []

    class Runtime:
        def decide_plan_approval(self, *args, **kwargs):
            calls.append("release")
            return {"accepted": False, "resumed": False}

        def resume_run(self, *args, **kwargs):
            calls.append("resume")
            yield AgentEvent(type="done", metadata={"ok": True})

    app = create_fusion_app(
        storage_path=str(tmp_path / "requests.db"),
        workspace_root=str(tmp_path),
        runtime_client_factory=Runtime,
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app) as client:
        storage = app.state.storage
        storage.save_session(ChatSession(id="session"))
        storage.create_run(RunRecord(id="run", session_id="session", status="awaiting_approval"))
        if earlier:
            storage.save_plan_approval(
                PlanApprovalRecord(
                    approval_id="previous",
                    session_id="session",
                    run_id="run",
                    status="approved",
                    summary="Review earlier request",
                    metadata=earlier,
                )
            )
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="current",
                session_id="session",
                run_id="run",
                status="pending",
                summary="Review totals",
                metadata=saved,
            )
        )
        storage.save_run_checkpoint("session", "run", {"version": 1, "approval_id": "current", **checkpoint})
        response = client.post(
            "/api/v1/sessions/session/runs/run/plan-approval", json={"approval_id": "current", "action": "approve"}
        )
        assert response.status_code == 409
        assert storage.get_plan_approval("session").status == "pending"
        assert not calls


@pytest.mark.parametrize("mode_in_checkpoint", [True, False])
@pytest.mark.parametrize("prior_kind", ["package_install", "plan", None])
@pytest.mark.parametrize("action", ["approve", "edit_and_resume"])
def test_package_recovery_preserves_plan_mode_and_earlier_user_edits(tmp_path, prior_kind, action, mode_in_checkpoint):
    db = tmp_path / "package-approval.db"
    storage = SQLiteFusionStorage(db)
    sid, rid = "session", "run"
    storage.save_session(ChatSession(id=sid, workspace_path=sid))
    storage.create_run(RunRecord(id="other", session_id=sid, status="completed"))
    storage.create_run(
        RunRecord(id=rid, session_id=sid, status="awaiting_approval", metadata={"execution_mode": "plan"})
    )
    for previous, kind, feedback in [
        ("other", "plan", "Unrelated approval"),
        (rid, prior_kind, "Return totals only. Skip plotting."),
        (rid, "package_install", "Preserve leading zeros."),
    ]:
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id=f"earlier-{previous}-{feedback[:3]}",
                session_id=sid,
                run_id=previous,
                status="approved",
                summary="Earlier request",
                reason=feedback,
                metadata={"approval_kind": kind} if kind else {},
            )
        )
    package = {"ecosystem": "python", "packages": ["example"]}
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="current",
            session_id=sid,
            run_id=rid,
            status="pending",
            summary="Install package",
            metadata={"approval_kind": "package_install", "package_request": package},
        )
    )
    storage.save_run_checkpoint(
        sid,
        rid,
        {
            "version": 1,
            "message": "Calculate totals and plot",
            "approval_id": "current",
            "approval_kind": "package_install",
            "package_request": package,
            **({"execution_mode": "plan"} if mode_in_checkpoint else {}),
        },
    )
    captured = []

    class Adapter:
        def bind_run(self, run_id):
            assert run_id == rid

        def stream_message(self, message, *, task_context, execution_mode, **kwargs):
            captured.append((message, task_context, execution_mode))
            yield AgentEvent(type="final_answer", content="Resumed")
            yield AgentEvent(type="done", metadata={"ok": True})

    with TestClient(create_runtime_app(adapter_factory=lambda **kwargs: Adapter())) as runtime:

        def transport(method, url, *, json, stream):
            response = runtime.request(method, url, json=json)
            response.raise_for_status()
            return response.text.splitlines(keepends=True) if stream else response.json()

        app = create_fusion_app(
            storage_path=str(db),
            workspace_root=str(tmp_path),
            runtime_client_factory=lambda: AgentRuntimeClient("http://testserver", transport=transport),
            run_watchdog_interval_seconds=0,
        )
        with TestClient(app) as client:
            path = f"/api/v1/sessions/{sid}/runs/{rid}"
            decision = {"approval_id": "current", "action": action}
            if action == "edit_and_resume":
                decision["feedback"] = "Use existing packages."
            response = client.post(f"{path}/plan-approval", json=decision)
            assert response.status_code == 200, response.text
            assert "Resumed" in client.get(f"{path}/stream").text
    ((message, context, mode),) = captured
    assert mode == context["execution_mode"] == ("run" if prior_kind == "plan" else "plan")
    assert "Unrelated approval" not in message
    assert message.index("Return totals only. Skip plotting.") < message.index("Preserve leading zeros.")
    if action == "approve":
        assert context["approved_package_request"] == package
    else:
        assert "approved_package_request" not in context
        assert message.index("Preserve leading zeros.") < message.index("Use existing packages.")


def test_api_restart_retires_old_gate_before_sending_approval_on_a_new_stream(tmp_path):
    """The runtime can survive the API process that was consuming its stream."""
    waiting = threading.Event()
    resolved = threading.Event()
    decisions = []
    streams = []
    sid, rid, aid = "session", "run", "approval"

    class Adapter:
        def bind_run(self, run_id):
            assert run_id == rid

        def stream_message(self, message, **kwargs):
            streams.append(message)
            if len(streams) == 1:
                yield enter_plan_mode(summary="Mean", steps=[], session_id=sid, run_id=rid, approval_id=aid)
                waiting.set()
                assert resolved.wait(8)
                yield AgentEvent(type="done", metadata={"ok": False})
                return
            assert kwargs["task_context"]["approved_plan"]["args"]["summary"] == "Mean"
            yield AgentEvent(type="final_answer", content="Recovered result")
            yield AgentEvent(type="done", metadata={"ok": True})

        def decide_plan_approval(self, run_id, approval_id, action, **kwargs):
            assert (run_id, approval_id) == (rid, aid)
            decisions.append(action)
            resolved.set()
            return {"accepted": True, "resumed": action == "approve"}

    with TestClient(create_runtime_app(adapter_factory=lambda **kwargs: Adapter())) as runtime:
        assert runtime.post("/sessions", json={"session_id": sid, "workspace_path": sid}).status_code == 200

        def transport(method, url, *, json, stream):
            response = runtime.request(method, url, json=json)
            response.raise_for_status()
            return response.text.splitlines(keepends=True) if stream else response.json()

        db = tmp_path / "pending.sqlite3"
        storage = SQLiteFusionStorage(db)
        storage.save_session(ChatSession(id=sid, workspace_path=sid))
        storage.create_run(RunRecord(id=rid, session_id=sid, status="awaiting_approval"))
        storage.save_plan_approval(
            PlanApprovalRecord(approval_id=aid, session_id=sid, run_id=rid, status="pending", summary="Mean")
        )
        storage.save_run_checkpoint(sid, rid, {"version": 1, "message": "Summarize", "approval_id": aid})
        with ThreadPoolExecutor(max_workers=1) as pool:
            old_stream = pool.submit(
                runtime.post, f"/sessions/{sid}/messages/stream", json={"message": "Mean", "run_id": rid}
            )
            try:
                assert waiting.wait(3)
                for other_run, other_approval in ((rid, "wrong"), ("wrong", aid)):
                    wrong = runtime.post(
                        f"/sessions/{sid}/runs/{other_run}/plan-approval",
                        json={"approval_id": other_approval, "action": "release"},
                    )
                    assert wrong.status_code == 409
                assert not resolved.is_set()
                app = create_fusion_app(
                    storage_path=str(db),
                    workspace_root=str(tmp_path),
                    runtime_client_factory=lambda: AgentRuntimeClient("http://testserver", transport=transport),
                    run_watchdog_interval_seconds=0,
                )
                with TestClient(app) as client:
                    path = f"/api/v1/sessions/{sid}/runs/{rid}"
                    decision = client.post(f"{path}/plan-approval", json={"approval_id": aid, "action": "approve"})
                    assert decision.status_code == 200, decision.text
                    assert decision.json()["resumed"] is True
                    assert decisions == ["release"]
                    assert old_stream.result(timeout=2).status_code == 200
                    assert "Recovered result" in client.get(f"{path}/stream").text
                    assert len(streams) == 2
                    assert storage.get_run_status(sid, rid) == "completed"
                    assert storage.get_run_checkpoint(sid, rid) is None
                    events = storage.list_events(sid, rid)
                    assert [event.type for event in events].count("plan_approved") == 1
                    assert events[-1].type == "done" and events[-1].metadata["ok"] is True
            finally:
                resolved.set()
