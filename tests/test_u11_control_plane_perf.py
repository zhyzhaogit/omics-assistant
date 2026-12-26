from __future__ import annotations

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import aclosing
from typing import Any

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    ChatSession,
    EventRecord,
    PlanApprovalRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    StoredTrace,
    UserScope,
)
from services.fusion_api.app.projections import build_session_projection
from services.fusion_api.app.run_manager import RunManager
from services.fusion_api.app.storage import SQLiteFusionStorage


def _make_storage(tmp_path: Any, kind: str) -> SQLiteFusionStorage:
    if kind == "sqlite":
        return SQLiteFusionStorage(str(tmp_path / "u11.sqlite3"))
    return SQLiteFusionStorage(":memory:")


def _seed_event(
    storage: SQLiteFusionStorage,
    *,
    event_id: str,
    session_id: str,
    run_id: str,
    sequence: int,
    event_type: str = "trace",
    metadata: dict[str, Any] | None = None,
) -> EventRecord:
    record = EventRecord(
        event_id=event_id,
        run_id=run_id,
        session_id=session_id,
        sequence=sequence,
        type=event_type,
        payload={"type": event_type, "metadata": dict(metadata or {})},
        metadata=dict(metadata or {}),
    )
    storage.append_event(record)
    return record


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_list_events_after_returns_only_delta_in_sequence_order(tmp_path: Any, kind: str) -> None:
    storage = _make_storage(tmp_path, kind)
    storage.save_session(ChatSession(id="sess-a"))
    storage.save_session(ChatSession(id="sess-b"))
    storage.create_run(RunRecord(id="run-a1", session_id="sess-a"))
    storage.complete_run("sess-a", "run-a1", status="completed")
    storage.create_run(RunRecord(id="run-a2", session_id="sess-a"))
    storage.create_run(RunRecord(id="run-b1", session_id="sess-b"))

    for seq in range(1, 6):
        _seed_event(storage, event_id=f"ev-a1-{seq}", session_id="sess-a", run_id="run-a1", sequence=seq)
    _seed_event(storage, event_id="ev-a2-1", session_id="sess-a", run_id="run-a2", sequence=1)
    _seed_event(storage, event_id="ev-b1-1", session_id="sess-b", run_id="run-b1", sequence=1)

    assert [e.sequence for e in storage.list_events_after("sess-a", "run-a1", 0)] == [1, 2, 3, 4, 5]
    assert [e.sequence for e in storage.list_events_after("sess-a", "run-a1", 3)] == [4, 5]
    assert storage.list_events_after("sess-a", "run-a1", 5) == []
    assert storage.list_events_after("sess-b", "run-a1", 0) == []

    if kind == "sqlite":
        with sqlite3.connect(tmp_path / "u11.sqlite3") as conn:
            plan_rows = conn.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT event_id, run_id, session_id, owner_user_id, sequence, type, payload, error_summary, metadata, created_at
                FROM events
                WHERE session_id = ? AND run_id = ? AND sequence > ?
                ORDER BY sequence ASC
                """,
                ("sess-a", "run-a1", 3),
            ).fetchall()
        plan_text = " ".join(str(row) for row in plan_rows)
        assert "idx_events_session_run" in plan_text


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_has_cancellation_request_tracks_latest_trace_phase(tmp_path: Any, kind: str) -> None:
    storage = _make_storage(tmp_path, kind)
    storage.save_session(ChatSession(id="sess-cancel"))
    storage.create_run(RunRecord(id="run-1", session_id="sess-cancel"))
    storage.save_session(ChatSession(id="sess-other"))
    storage.create_run(RunRecord(id="run-2", session_id="sess-other"))

    assert storage.has_cancellation_request("sess-cancel", "run-1") is False

    # Non-trace event with cancellation metadata is ignored.
    _seed_event(
        storage,
        event_id="ev-1",
        session_id="sess-cancel",
        run_id="run-1",
        sequence=1,
        event_type="assistant_delta",
        metadata={"phase": "cancellation_requested"},
    )
    assert storage.has_cancellation_request("sess-cancel", "run-1") is False

    # Other run/session does not leak.
    _seed_event(
        storage,
        event_id="ev-other",
        session_id="sess-other",
        run_id="run-2",
        sequence=1,
        event_type="trace",
        metadata={"phase": "cancellation_requested"},
    )
    assert storage.has_cancellation_request("sess-cancel", "run-1") is False

    _seed_event(
        storage,
        event_id="ev-2",
        session_id="sess-cancel",
        run_id="run-1",
        sequence=2,
        event_type="trace",
        metadata={"phase": "cancellation_requested"},
    )
    assert storage.has_cancellation_request("sess-cancel", "run-1") is True

    _seed_event(
        storage,
        event_id="ev-3",
        session_id="sess-cancel",
        run_id="run-1",
        sequence=3,
        event_type="trace",
        metadata={"phase": "cancellation_rejected"},
    )
    assert storage.has_cancellation_request("sess-cancel", "run-1") is False

    _seed_event(
        storage,
        event_id="ev-4",
        session_id="sess-cancel",
        run_id="run-1",
        sequence=4,
        event_type="trace",
        metadata={"phase": "cancellation_requested"},
    )
    assert storage.has_cancellation_request("sess-cancel", "run-1") is True


def test_get_event_summary_parity_and_projection_avoids_full_event_scan(tmp_path: Any, monkeypatch: Any) -> None:
    mem = _make_storage(tmp_path, "memory")
    sql = _make_storage(tmp_path, "sqlite")

    for storage in (mem, sql):
        storage.save_session(ChatSession(id="sess-sum"))
        storage.save_session(ChatSession(id="sess-empty"))
        storage.create_run(RunRecord(id="run-1", session_id="sess-sum"))
        for seq in range(1, 4):
            _seed_event(storage, event_id=f"r1-{seq}", session_id="sess-sum", run_id="run-1", sequence=seq)
        storage.complete_run("sess-sum", "run-1", status="completed")
        storage.create_run(RunRecord(id="run-2", session_id="sess-sum"))
        for seq in range(1, 6):
            _seed_event(storage, event_id=f"r2-{seq}", session_id="sess-sum", run_id="run-2", sequence=seq)
        # Another session must not affect sess-sum.
        storage.save_session(ChatSession(id="sess-other"))
        storage.create_run(RunRecord(id="run-other", session_id="sess-other"))
        _seed_event(storage, event_id="ro-1", session_id="sess-other", run_id="run-other", sequence=1)

    assert sql.get_event_summary("sess-empty") == mem.get_event_summary("sess-empty") == ({}, 0)
    assert sql.get_event_summary("sess-sum") == mem.get_event_summary("sess-sum") == ({"run-1": 3, "run-2": 5}, 8)

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("build_session_projection must not call list_events")

    monkeypatch.setattr(sql, "list_events", _boom)
    list_runs = sql.list_runs
    run_reads = []

    def count_runs(session_id):
        run_reads.append(session_id)
        return list_runs(session_id)

    monkeypatch.setattr(sql, "list_runs", count_runs)
    session = sql.get_session("sess-sum")
    assert session is not None
    session.messages.append(StoredMessage("assistant", "Finished."))
    projection = build_session_projection(sql, session)
    assert run_reads == ["sess-sum"]
    assert projection["events"] == {"latest_sequence_by_run": {"run-1": 3, "run-2": 5}, "count": 8}


def test_list_sessions_avoids_cartesian_product_counts(tmp_path: Any) -> None:
    storage = SQLiteFusionStorage(str(tmp_path / "counts.sqlite3"))
    user = UserScope(user_id=DEFAULT_DISABLED_USER_ID)
    storage.save_session_for_user(ChatSession(id="sess-multi", title="Multi"), user)
    storage.save_session_for_user(ChatSession(id="sess-empty", title="Empty"), user)

    for idx in range(5):
        storage.add_message("sess-multi", StoredMessage(role="user", content=f"msg-{idx}"))
    for idx in range(4):
        storage.add_file(
            "sess-multi",
            StoredFile(
                id=f"f-{idx}", name=f"in{idx}.csv", path=f"uploads/in{idx}.csv", mime_type="text/csv", size_bytes=1
            ),
            kind="file",
        )
    for idx in range(3):
        storage.add_file(
            "sess-multi",
            StoredFile(
                id=f"a-{idx}",
                name=f"out{idx}.csv",
                path=f"artifacts/out{idx}.csv",
                mime_type="text/csv",
                size_bytes=2,
            ),
            kind="artifact",
        )

    for items in (storage.list_sessions(), storage.list_sessions_for_user(user)):
        by_id = {s.id: s for s in items}
        assert len(by_id["sess-multi"].messages) == 5
        assert len(by_id["sess-multi"].files) == 4
        assert len(by_id["sess-multi"].artifacts) == 3
        assert len(by_id["sess-empty"].messages) == 0
        assert len(by_id["sess-empty"].files) == 0
        assert len(by_id["sess-empty"].artifacts) == 0


def test_latest_run_statuses_parity(tmp_path: Any) -> None:
    mem = _make_storage(tmp_path, "memory")
    sql = _make_storage(tmp_path, "sqlite")
    ids = [
        "s-none",
        "s-running",
        "s-approval",
        "s-approved",
        "s-stale-approval",
        "s-failed",
        "s-completed",
        "s-cancelled",
    ]

    for storage in (mem, sql):
        for sid in ids:
            storage.save_session(ChatSession(id=sid))
        storage.create_run(RunRecord(id="r-run", session_id="s-running", status="running"))
        storage.create_run(RunRecord(id="r-apr", session_id="s-approval", status="running"))
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="a-1", session_id="s-approval", run_id="r-apr", status="pending", summary="s", steps=[]
            )
        )
        storage.create_run(RunRecord(id="r-aprd", session_id="s-approved", status="running"))
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="a-2", session_id="s-approved", run_id="r-aprd", status="pending", summary="s", steps=[]
            )
        )
        storage.decide_plan_approval("s-approved", "a-2", status="approved")

        storage.create_run(RunRecord(id="r-old", session_id="s-stale-approval", status="running"))
        storage.complete_run("s-stale-approval", "r-old", status="completed")
        storage.create_run(RunRecord(id="r-new", session_id="s-stale-approval", status="running"))
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="a-3",
                session_id="s-stale-approval",
                run_id="r-old",
                status="pending",
                summary="s",
                steps=[],
            )
        )

        storage.create_run(RunRecord(id="r-fail", session_id="s-failed", status="running"))
        storage.complete_run("s-failed", "r-fail", status="failed")
        storage.create_run(RunRecord(id="r-ok", session_id="s-completed", status="running"))
        storage.complete_run("s-completed", "r-ok", status="completed")
        storage.create_run(RunRecord(id="r-can", session_id="s-cancelled", status="running"))
        storage.cancel_run("s-cancelled", "r-can")

    expected = {
        "s-none": None,
        "s-running": "running",
        "s-approval": "awaiting_approval",
        "s-approved": "running",
        "s-stale-approval": "running",
        "s-failed": "failed",
        "s-completed": "completed",
        "s-cancelled": "cancelled",
    }
    assert mem.latest_run_statuses([]) == sql.latest_run_statuses([]) == {}
    assert mem.latest_run_statuses(ids) == expected
    assert sql.latest_run_statuses(ids) == expected


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_get_session_meta_for_user_is_lightweight_and_owner_scoped(tmp_path: Any, kind: str) -> None:
    storage = _make_storage(tmp_path, kind)
    owner = UserScope(user_id="user-owner")
    other = UserScope(user_id="user-other")
    storage.save_session_for_user(ChatSession(id="sess-meta", title="Meta", workspace_path="ws/meta"), owner)
    storage.add_message("sess-meta", StoredMessage(role="user", content="hello"))
    storage.add_trace("sess-meta", StoredTrace(type="trace", payload={"type": "trace"}))
    storage.add_file(
        "sess-meta",
        StoredFile(id="f-1", name="a.csv", path="uploads/a.csv", mime_type="text/csv", size_bytes=1),
        kind="file",
    )
    storage.replace_plan_steps("sess-meta", [StoredPlanStep(id="step-1", title="Step 1")])

    assert storage.get_session_meta_for_user("sess-meta", other) is None
    assert storage.get_session_meta_for_user("missing", owner) is None

    meta = storage.get_session_meta_for_user("sess-meta", owner)
    assert meta is not None
    assert meta.id == "sess-meta"
    assert meta.title == "Meta"
    assert meta.workspace_path == "ws/meta"
    assert meta.owner_user_id == "user-owner"
    assert meta.messages == []
    assert meta.traces == []
    assert meta.files == []
    assert meta.artifacts == []
    assert meta.plan_steps == []


def test_delete_session_calls_runtime_delete_session_best_effort(tmp_path: Any) -> None:
    deleted: list[str] = []

    class DeletingRuntime:
        def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
            return {"session_id": session_id, "workspace_path": workspace_path}

        def delete_session(self, session_id: str) -> None:
            deleted.append(session_id)

    client = TestClient(
        create_app(
            runtime_client_factory=DeletingRuntime,
            storage_path=str(tmp_path / "del.sqlite3"),
            workspace_root=str(tmp_path / "ws"),
        )
    )
    assert client.post("/api/v1/sessions", json={"session_id": "sess-rt-del"}).status_code == 200
    assert client.delete("/api/v1/sessions/sess-rt-del").status_code == 204
    assert deleted == ["sess-rt-del"]

    class FailingDeleteRuntime:
        def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
            return {"session_id": session_id, "workspace_path": workspace_path}

        def delete_session(self, session_id: str) -> None:
            raise RuntimeError("runtime offline")

    failing_client = TestClient(
        create_app(
            runtime_client_factory=FailingDeleteRuntime,
            storage_path=str(tmp_path / "del-fail.sqlite3"),
            workspace_root=str(tmp_path / "ws-fail"),
        )
    )
    assert failing_client.post("/api/v1/sessions", json={"session_id": "sess-rt-fail"}).status_code == 200
    assert failing_client.delete("/api/v1/sessions/sess-rt-fail").status_code == 204
    assert failing_client.get("/api/v1/sessions/sess-rt-fail").status_code == 404


def test_subscribe_delivers_event_while_worker_occupies_default_pool(tmp_path: Any) -> None:
    storage = _make_storage(tmp_path, "sqlite")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="previous", session_id="session"))
    _seed_event(storage, event_id="last", session_id="session", run_id="previous", sequence=1)
    storage.complete_run("session", "previous", status="completed")
    storage.create_run(RunRecord(id="run", session_id="session"))
    manager = RunManager()
    release = threading.Event()

    async def run() -> None:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        ready = asyncio.Event()

        def worker(_cancel: threading.Event) -> None:
            _seed_event(storage, event_id="first", session_id="session", run_id="run", sequence=1)
            loop.call_soon_threadsafe(ready.set)
            release.wait(timeout=2)

        managed = manager.start_run("session", "run", worker)
        assert managed.task is not None
        try:
            await asyncio.wait_for(ready.wait(), timeout=3)
            async with aclosing(manager.subscribe(storage, "session", "run")) as stream:
                first = await asyncio.wait_for(anext(stream), timeout=3)
                assert first.event_id == "first"
                assert manager.is_active("run")
            assert managed.waiters == []
            assert not managed.cancel_event.is_set()

            # Completed replay must finish its final read even while the new run is busy.
            async with asyncio.timeout(3):
                replay = manager.subscribe(storage, "session", "previous")
                assert [event.event_id async for event in replay] == ["last"]
            assert manager.is_active("run")
        finally:
            release.set()
            await asyncio.wait_for(managed.task, timeout=3)

    asyncio.run(run())


@pytest.mark.anyio
async def test_subscribe_drains_backlog_and_multi_batch_final_read(tmp_path: Any) -> None:
    storage = _make_storage(tmp_path, "memory")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))

    def append(start: int, stop: int) -> None:
        for seq in range(start, stop):
            _seed_event(storage, event_id=str(seq), session_id="session", run_id="run", sequence=seq)

    append(1, 514)
    manager = RunManager()
    release = threading.Event()
    managed = manager.start_run("session", "run", lambda _cancel: release.wait(timeout=10))
    assert managed.task is not None
    try:
        async with asyncio.timeout(3), aclosing(manager.subscribe(storage, "session", "run")) as stream:
            assert [(await anext(stream)).sequence for _ in range(513)] == list(range(1, 514))
            assert manager.is_active("run")
            # Finish while the subscriber is yielding the last row of a short batch.
            append(514, 1027)
            release.set()
            await managed.task
            assert [event.sequence async for event in stream] == list(range(514, 1027))
    finally:
        release.set()
        await managed.task


def test_run_manager_subscribe_uses_incremental_list_events_after_off_loop(tmp_path: Any) -> None:
    base_storage = SQLiteFusionStorage(str(tmp_path / "sub.sqlite3"))
    base_storage.save_session(ChatSession(id="sess-sub"))
    base_storage.create_run(RunRecord(id="run-sub", session_id="sess-sub"))
    calls: list[tuple[str, str, int, int]] = []
    event_loop_thread_id: list[int] = []

    class SpyStorage:
        def list_events_after(
            self, session_id: str, run_id: str, after_sequence: int, *, limit: int, owner_user_id: str | None
        ) -> list[EventRecord]:
            assert 128 <= limit <= 256
            calls.append((session_id, run_id, after_sequence, threading.get_ident()))
            return base_storage.list_events_after(
                session_id, run_id, after_sequence, limit=limit, owner_user_id=owner_user_id
            )

        def list_events(self, *_args: Any, **_kwargs: Any) -> list[EventRecord]:
            raise AssertionError("RunManager.subscribe must not call list_events")

    async def _run() -> list[int]:
        event_loop_thread_id.append(threading.get_ident())
        manager = RunManager()
        first_seen = threading.Event()
        allow_second = threading.Event()
        allow_finish = threading.Event()

        def worker(_cancel: threading.Event) -> None:
            _seed_event(base_storage, event_id="s-1", session_id="sess-sub", run_id="run-sub", sequence=1)
            manager.notify("run-sub")
            assert allow_second.wait(timeout=5)
            _seed_event(base_storage, event_id="s-2", session_id="sess-sub", run_id="run-sub", sequence=2)
            manager.notify("run-sub")
            assert allow_finish.wait(timeout=5)
            _seed_event(base_storage, event_id="s-3", session_id="sess-sub", run_id="run-sub", sequence=3)

        manager.start_run("sess-sub", "run-sub", worker)
        received: list[int] = []
        async for record in manager.subscribe(SpyStorage(), "sess-sub", "run-sub", after_sequence=0):  # type: ignore[arg-type]
            received.append(record.sequence)
            if record.sequence == 1:
                first_seen.set()
                allow_second.set()
            elif record.sequence == 2:
                allow_finish.set()
        assert first_seen.is_set()
        return received

    seqs = asyncio.run(_run())
    assert seqs == [1, 2, 3]
    cursors = [after for _, _, after, _ in calls]
    assert cursors[0] == 0
    assert 1 in cursors
    assert 2 in cursors
    assert cursors[-1] == 3
    assert all(tid != event_loop_thread_id[0] for _, _, _, tid in calls)


def test_run_events_do_not_double_write_traces_and_get_session_skips_traces_table(tmp_path: Any) -> None:
    db_path = tmp_path / "nodup.sqlite3"

    class StreamingRuntime:
        def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id: str, message: str, *, files: list[str] | None = None):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="chunk-1")
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="chunk-2")
            yield AgentEvent(type="final_answer", session_id=session_id, content="done text")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(
        create_app(
            runtime_client_factory=StreamingRuntime,
            storage_path=str(db_path),
            workspace_root=str(tmp_path / "ws"),
        )
    )
    assert client.post("/api/v1/sessions", json={"session_id": "sess-nodup"}).status_code == 200
    response = client.post("/api/v1/sessions/sess-nodup/messages", json={"message": "hi"})
    assert response.status_code == 200

    with sqlite3.connect(db_path) as conn:
        event_count = conn.execute("SELECT COUNT(*) FROM events WHERE session_id = 'sess-nodup'").fetchone()[0]
        trace_count = conn.execute("SELECT COUNT(*) FROM traces WHERE session_id = 'sess-nodup'").fetchone()[0]
    assert event_count == 5
    assert trace_count == 0

    # GET /traces still serves the run events cleanly without rows in traces table.
    traces = client.get("/api/v1/sessions/sess-nodup/traces").json()["traces"]
    assert [t["type"] for t in traces] == ["assistant_delta", "assistant_delta", "final_answer", "done"]

    # Verify get_session skips querying the traces table when events has rows.
    executed_sql: list[str] = []

    class TracingSQLiteStorage(SQLiteFusionStorage):
        def _connection_context(self):
            ctx = super()._connection_context()

            class Wrapper:
                def __enter__(self_inner):
                    conn = ctx.__enter__()
                    conn.set_trace_callback(executed_sql.append)
                    return conn

                def __exit__(self_inner, exc_type, exc_val, exc_tb):
                    return ctx.__exit__(exc_type, exc_val, exc_tb)

            return Wrapper()

    spy = TracingSQLiteStorage(str(db_path))
    hydrated = spy.get_session("sess-nodup")
    assert hydrated is not None
    assert [t.type for t in hydrated.traces] == ["assistant_delta", "assistant_delta", "final_answer", "done"]
    assert not any("FROM traces" in sql for sql in executed_sql)
