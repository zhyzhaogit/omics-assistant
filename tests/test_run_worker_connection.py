from __future__ import annotations

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredMessage
from services.fusion_api.app.run_manager import RunManager
from services.fusion_api.app.storage import SQLiteFusionStorage

if TYPE_CHECKING:
    from pathlib import Path


def test_thread_context_failure_propagates_before_return() -> None:
    failure = RuntimeError("connection unavailable")

    @contextmanager
    def context():
        raise failure
        yield

    manager = RunManager(worker_context=context)
    with pytest.raises(RuntimeError) as caught:
        manager.start_run("session", "run", lambda _: pytest.fail("unexpected worker"))
    assert caught.value is failure
    assert not manager.is_active("run")
    assert manager.active_run_for_session("session") is None


def test_thread_start_waits_for_context_only() -> None:
    entering = threading.Event()
    allow_entry = threading.Event()
    release = threading.Event()

    @contextmanager
    def context():
        entering.set()
        assert allow_entry.wait(timeout=5)
        yield

    manager = RunManager(worker_context=context)
    with ThreadPoolExecutor(max_workers=1) as pool:
        started = pool.submit(manager.start_run, "session", "run", lambda _: release.wait(timeout=5))
        try:
            assert entering.wait(timeout=3)
            assert not started.done()
            allow_entry.set()
            managed = started.result(timeout=3)
            assert not managed.finished
        finally:
            allow_entry.set()
            release.set()
    assert managed.thread is not None
    managed.thread.join(timeout=5)
    assert managed.finished


@pytest.mark.anyio
@pytest.mark.parametrize("phase", ["shutdown", "submit", "enter"])
async def test_start_error_reaches_subscriber_before_finish(
    tmp_path: Path, phase: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = SQLiteFusionStorage(tmp_path / "startup.db")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))
    loop = asyncio.get_running_loop()
    loop_thread = threading.current_thread()
    reporting = asyncio.Event()
    release = threading.Event()
    errors = []
    entries = []

    @contextmanager
    def context():
        entries.append("enter")
        raise RuntimeError("enter failed")
        yield

    def report(exc: Exception) -> None:
        errors.append(exc)
        loop.call_soon_threadsafe(reporting.set)
        assert threading.current_thread() is not loop_thread
        assert release.wait(timeout=5)
        assert manager.is_active("run")
        for kind in ("error", "done"):
            storage.append_next_event(EventRecord(kind, "run", "session", 0, kind, {}))

    manager = RunManager(worker_context=context)
    if phase == "shutdown":
        await loop.shutdown_default_executor()
    elif phase == "submit":
        pool = ThreadPoolExecutor(max_workers=1)
        loop.set_default_executor(pool)
        submit = pool.submit

        def fail_after_queueing(*args, **kwargs):
            submit(*args, **kwargs)
            raise RuntimeError("submit failed")

        monkeypatch.setattr(pool, "submit", fail_after_queueing)
    managed = manager.start_run("session", "run", lambda _: pytest.fail("unexpected worker"), on_start_error=report)
    assert managed.task is not None
    stream = manager.subscribe(storage, "session", "run")
    first = asyncio.create_task(anext(stream))
    try:
        await asyncio.wait_for(reporting.wait(), timeout=3)
        if phase == "submit":
            # Drain the rejected work while the callback still owns the active run.
            await asyncio.wait_for(asyncio.wrap_future(submit(lambda: None)), timeout=3)
        assert not first.done()
        assert manager.is_active("run")
    finally:
        release.set()
    with pytest.raises(RuntimeError, match=phase) as caught:
        await managed.task
    assert errors == [caught.value]
    assert entries == (["enter"] if phase == "enter" else [])
    assert managed.finished
    assert (await asyncio.wait_for(first, timeout=3)).type == "error"
    assert [event.type async for event in stream] == ["done"]


@pytest.mark.anyio
@pytest.mark.parametrize("phase", ["create_task", "cancel", "worker", "exit"])
async def test_only_startup_failures_invoke_callback(phase: str, monkeypatch: pytest.MonkeyPatch) -> None:
    errors = []

    @contextmanager
    def context():
        yield
        if phase == "exit":
            raise RuntimeError("exit")

    def worker(_cancel):
        if phase == "worker":
            raise RuntimeError("worker")

    def fail_create_task(*args, **kwargs):
        raise RuntimeError("create_task")

    manager = RunManager(worker_context=context)
    if phase == "create_task":
        with monkeypatch.context() as patch:
            patch.setattr(asyncio.get_running_loop(), "create_task", fail_create_task)
            with pytest.raises(RuntimeError, match=phase):
                manager.start_run("session", "run", worker, on_start_error=errors.append)
    else:
        managed = manager.start_run("session", "run", worker, on_start_error=errors.append)
        assert managed.task is not None
        if phase == "cancel":
            managed.task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await managed.task
        else:
            with pytest.raises(RuntimeError, match=phase):
                await managed.task
    assert errors == []
    assert manager.active_run_for_session("session") is None


def test_thread_start_failure_releases_session(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = RunManager()
    calls = []

    def fail_start(_thread):
        raise RuntimeError("thread unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail_start)
        with pytest.raises(RuntimeError, match="thread unavailable"):
            manager.start_run("session", "run", lambda _: calls.append("failed"))
    assert not manager.is_active("run")
    assert manager.active_run_for_session("session") is None
    retry = manager.start_run("session", "retry", lambda _: calls.append("retry"))
    assert retry.thread is not None
    retry.thread.join(timeout=5)
    assert retry.finished
    assert calls == ["retry"]


@pytest.mark.anyio
async def test_executor_start_failure_discards_queued_work(monkeypatch: pytest.MonkeyPatch) -> None:
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
    manager = RunManager()
    calls = []

    def fail_start(_thread):
        raise RuntimeError("executor unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail_start)
        managed = manager.start_run("session", "run", lambda _: calls.append("failed"))
        assert managed.task is not None
        with pytest.raises(RuntimeError, match="executor unavailable"):
            await managed.task
    assert managed.finished
    assert not manager.is_active("run")
    assert manager.active_run_for_session("session") is None
    # The executor queues work before starting a thread. Reuse the same run ID on resume.
    retry = manager.start_run("session", "run", lambda _: calls.append("retry"))
    assert retry.task is not None
    await retry.task
    assert calls == ["retry"]


@pytest.mark.anyio
async def test_task_creation_failure_releases_session(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = RunManager()

    def fail_create_task(*args, **kwargs):
        raise RuntimeError("task unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(asyncio.get_running_loop(), "create_task", fail_create_task)
        with pytest.raises(RuntimeError, match="task unavailable"):
            manager.start_run("session", "run", lambda _: pytest.fail("unexpected worker"))
    assert not manager.is_active("run")
    assert manager.active_run_for_session("session") is None


@pytest.mark.anyio
async def test_task_cancel_before_dispatch_releases_session() -> None:
    manager = RunManager()
    managed = manager.start_run("session", "run", lambda _: pytest.fail("unexpected worker"))
    assert managed.task is not None
    managed.task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await managed.task
    assert managed.finished
    assert manager.active_run_for_session("session") is None


@pytest.mark.anyio
async def test_task_cancel_keeps_session_until_worker_exits() -> None:
    manager = RunManager()
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))

    def worker(_cancel: threading.Event) -> None:
        loop.call_soon_threadsafe(started.set)
        release.wait(timeout=5)

    managed = manager.start_run("session", "run", worker)
    assert managed.task is not None
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        managed.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await managed.task
        assert manager.active_run_for_session("session") == "run"
        assert manager.request_cancel("run")
        assert managed.cancel_event.is_set()
    finally:
        release.set()
    # Wait for the single executor thread to finish the wrapper.
    await asyncio.to_thread(lambda: None)
    assert managed.finished
    assert manager.active_run_for_session("session") is None


@pytest.mark.anyio
@pytest.mark.parametrize("phase", ["enter", "exit"])
async def test_worker_context_failure_releases_session(phase: str) -> None:
    @contextmanager
    def context():
        if phase == "enter":
            raise RuntimeError("enter failed")
        yield
        raise RuntimeError("exit failed")

    manager = RunManager(worker_context=context)
    calls = []
    managed = manager.start_run("session", "run", lambda _: calls.append("worker"))
    assert managed.task is not None
    with pytest.raises(RuntimeError, match=f"{phase} failed"):
        await managed.task
    assert calls == ([] if phase == "enter" else ["worker"])
    assert managed.finished
    assert not manager.is_active("run")
    assert manager.active_run_for_session("session") is None


def test_worker_reuses_one_connection_and_recovers_from_failed_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    app = create_app(storage_path=str(tmp_path / "worker.db"), workspace_root=str(tmp_path / "ws"))
    storage = app.state.storage
    manager = app.state.run_manager
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))
    connect = sqlite3.connect
    opened = []

    def track_connect(*args, **kwargs):
        conn = connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", track_connect)

    def worker(_cancel: threading.Event) -> None:
        for index in range(100):
            event = EventRecord(str(index), "run", "session", 0, "assistant_delta", {"content": str(index)})
            storage.append_next_event(event)
            if index == 0:
                with pytest.raises(ValueError, match="already exists"):
                    storage.append_next_event(event)
        raise RuntimeError("worker failed")

    def check_cleanup() -> None:
        assert len(opened) == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            opened[0].execute("SELECT 1")
        events = storage.list_events_after("session", "run", 0)
        assert [event.sequence for event in events] == list(range(1, 101))
        assert len(opened) == 2

    async def run() -> None:
        # Reuse the same pool thread after failure to detect leaked thread-local state.
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=1))
        managed = manager.start_run("session", "run", worker)
        assert managed.task is not None
        with pytest.raises(RuntimeError, match="worker failed"):
            await managed.task
        assert not manager.is_active("run")
        await asyncio.to_thread(check_cleanup)

    asyncio.run(run())


def test_worker_operation_boundaries_and_nested_scopes(tmp_path: Path) -> None:
    storage = SQLiteFusionStorage(tmp_path / "worker.db")
    storage.save_session(ChatSession(id="session", title="initial"))
    with storage.worker_connection():
        with storage._connection_context() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE sessions SET title = 'committed'")
        with ThreadPoolExecutor(max_workers=1) as pool:
            session = pool.submit(storage.get_session, "session").result(timeout=5)
            assert session.title == "committed"

        with pytest.raises(RuntimeError, match="abort"):
            with storage._connection_context() as outer:
                assert outer is conn
                outer.execute("BEGIN IMMEDIATE")
                outer.execute("UPDATE sessions SET title = 'pending'")
                with storage.worker_connection():
                    assert storage.get_session("session").title == "committed"
                assert outer.in_transaction
                raise RuntimeError("abort")

        with storage._connection_context() as recovered:
            assert recovered is conn
            recovered.execute("BEGIN IMMEDIATE")
            assert recovered.execute("SELECT title FROM sessions").fetchone()["title"] == "committed"
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        conn.execute("SELECT 1")


def test_worker_scope_preserves_shared_memory_connection() -> None:
    storage = SQLiteFusionStorage(":memory:")
    with storage.worker_connection():
        storage.save_session(ChatSession(id="session"))
    assert storage.get_session("session") is not None


def test_cancellation_and_terminal_receipts_roll_back_together(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "atomic.db")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))
    first = EventRecord("duplicate", "run", "session", 0, "run_cancelled", {})
    second = EventRecord("duplicate", "run", "session", 0, "done", {})
    with pytest.raises(ValueError, match="already exists"):
        storage.cancel_run("session", "run", terminal_events=(first, second))
    assert storage.get_run_status("session", "run") == "running"
    assert storage.list_events("session", "run") == []
    second.event_id = "final"
    storage.cancel_run("session", "run", terminal_events=(first, second))
    assert storage.get_run_status("session", "run") == "cancelled"
    assert [e.sequence for e in storage.list_events("session", "run")] == [1, 2]


def test_completion_commits_message_and_receipt_once_and_rolls_back_invalid_pair(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "complete.db")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))
    message = StoredMessage("assistant", "verified")
    done = EventRecord("done", "run", "session", 0, "done", {"ok": True})
    with pytest.raises(ValueError, match="already exists"):
        storage.complete_run(
            "session", "run", status="completed", terminal_events=(done, done), assistant_message=message
        )
    assert storage.get_run_status("session", "run") == "running"
    assert not storage.get_session("session").messages
    assert not storage.list_events("session", "run")
    for _ in range(2):
        storage.complete_run("session", "run", status="completed", terminal_events=(done,), assistant_message=message)
    assert storage.get_session("session").messages == [replace(message, run_id="run")]
    assert storage.list_events("session", "run") == [done]


def test_worker_cancel_cursor_sees_other_connections_and_blocks_completion(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "cancel.db")
    storage.save_session(ChatSession(id="session"))
    storage.create_run(RunRecord(id="run", session_id="session"))
    peer = SQLiteFusionStorage(storage.path)
    with storage.worker_connection():
        for seq in range(10):
            storage.append_next_event(EventRecord(str(seq), "run", "session", 0, "assistant_delta", {}))
        assert not storage.has_cancellation_request("session", "run")
        for phase, pending in [("cancellation_requested", True), ("cancellation_rejected", False)]:
            peer.append_next_event(EventRecord(phase, "run", "session", 0, "trace", {}, metadata={"phase": phase}))
            assert storage.has_cancellation_request("session", "run") is pending
            storage.complete_run("session", "run", status="completed")
            assert storage.get_run_status("session", "run") == ("running" if pending else "completed")
