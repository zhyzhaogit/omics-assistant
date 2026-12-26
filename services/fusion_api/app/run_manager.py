from __future__ import annotations

"""App-level background run manager and resumable SSE event subscription."""

import asyncio
import json
import logging
import threading
import weakref
from concurrent.futures import Future
from contextlib import nullcontext
from contextvars import copy_context
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from starlette.concurrency import run_in_threadpool

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from contextlib import AbstractContextManager

    from services.fusion_api.app.main_models import EventRecord
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")


def format_sse_record(record: EventRecord) -> str:
    """Format a persisted EventRecord as a canonical SSE frame with sequence id."""
    payload = dict(record.payload) if isinstance(record.payload, dict) else {}
    payload.setdefault("type", record.type)
    payload.setdefault("session_id", record.session_id)
    payload.setdefault("run_id", record.run_id)
    return f"id: {record.sequence}\nevent: {record.type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def resolve_after_sequence(after_sequence: int | None, last_event_id: str | None) -> int:
    """Resolve effective SSE resume cursor from query param and Last-Event-ID header."""
    query_cursor = 0
    if after_sequence is not None:
        if after_sequence < 0:
            raise ValueError("after_sequence must be a non-negative integer")
        query_cursor = after_sequence

    header_cursor = 0
    if last_event_id is not None and last_event_id.strip():
        try:
            header_cursor = int(last_event_id.strip())
        except ValueError as exc:
            raise ValueError("Last-Event-ID must be a non-negative integer") from exc
        if header_cursor < 0:
            raise ValueError("Last-Event-ID must be a non-negative integer")

    return max(query_cursor, header_cursor)


@dataclass
class ManagedRun:
    session_id: str
    run_id: str
    cancel_event: threading.Event = field(default_factory=threading.Event)
    finished: bool = False
    task: asyncio.Task[Any] | None = None
    thread: threading.Thread | None = None
    waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = field(default_factory=list)


class RunManager:
    """Manages detached background runs and fan-out SSE tailing without client-coupling."""

    def __init__(self, *, worker_context: Callable[[], AbstractContextManager[None]] = nullcontext) -> None:
        self._worker_context = worker_context
        self._lock = threading.RLock()
        self._guards: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()
        self._runs: dict[str, ManagedRun] = {}
        self._session_active_runs: dict[str, str] = {}

    def cancel_guard(self, run_id: str) -> threading.RLock:
        """Serialize decisions even before registration and across worker retirement."""
        with self._lock:
            guard = self._guards.get(run_id)
            if guard is None:
                guard = threading.RLock()
                self._guards[run_id] = guard
            return guard

    def is_active(self, run_id: str) -> bool:
        with self._lock:
            managed = self._runs.get(run_id)
            return managed is not None and not managed.finished

    def active_run_for_session(self, session_id: str) -> str | None:
        with self._lock:
            return self._session_active_runs.get(session_id)

    def start_run(
        self,
        session_id: str,
        run_id: str,
        worker_fn: Callable[[threading.Event], None],
        *,
        on_start_error: Callable[[Exception], None] | None = None,
    ) -> ManagedRun:
        managed = ManagedRun(session_id=session_id, run_id=run_id)
        with self._lock:
            if session_id in self._session_active_runs:
                raise ValueError("session already has an active run")
            self._runs[run_id] = managed
            self._session_active_runs[session_id] = run_id

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        startup_lock = threading.Lock()
        worker_started = False
        submitted = loop is None
        ready: Future[None] = Future()

        def _run_wrapper(start_error: Exception | None = None) -> None:
            nonlocal worker_started
            with startup_lock:
                if managed.finished or (not submitted and start_error is None):
                    return
                worker_started = True
            entry_error = None
            try:
                if start_error is not None:
                    raise start_error
                with self._worker_context():
                    ready.set_result(None)
                    worker_fn(managed.cancel_event)
            except BaseException as exc:
                if ready.done():
                    raise
                if loop is not None:
                    if on_start_error is not None and isinstance(exc, Exception):
                        on_start_error(exc)
                    raise
                entry_error = exc
            finally:
                self.mark_finished(run_id)
                if entry_error is not None:
                    ready.set_exception(entry_error)

        if loop is not None:

            async def _dispatch() -> None:
                nonlocal submitted
                # submit() can queue work before Thread.start() fails. Block worker entry
                # until submission succeeds, even while reporting an error in another pool.
                try:
                    with startup_lock:
                        future = loop.run_in_executor(None, copy_context().run, _run_wrapper)
                        submitted = True
                except Exception as exc:
                    if on_start_error is not None:
                        await run_in_threadpool(_run_wrapper, exc)
                    raise
                await future

            def _on_task_done(done_task: asyncio.Task[Any]) -> None:
                # Cancellation or failed submission can leave no thread to retire the run.
                with startup_lock:
                    if not worker_started and not managed.finished:
                        self.mark_finished(run_id)
                if done_task.cancelled():
                    return
                exc = done_task.exception()
                if exc is not None:
                    _logger.exception("Background run task %s failed unexpectedly", run_id, exc_info=exc)

            dispatch = _dispatch()
            try:
                managed.task = loop.create_task(dispatch, name=f"fusion-run-{run_id}")
            except BaseException:
                dispatch.close()
                self.mark_finished(run_id)
                raise
            managed.task.add_done_callback(_on_task_done)
        else:
            try:
                managed.thread = threading.Thread(target=_run_wrapper, name=f"fusion-run-{run_id}", daemon=True)
                managed.thread.start()
            except BaseException:
                self.mark_finished(run_id)
                raise
            ready.result()

        return managed

    def notify(self, run_id: str) -> None:
        with self._lock:
            managed = self._runs.get(run_id)
            if managed is None:
                return
            waiters = list(managed.waiters)
        self._wake_waiters(waiters)

    def request_cancel(self, run_id: str) -> bool:
        with self._lock:
            managed = self._runs.get(run_id)
            if managed is None:
                return False
            managed.cancel_event.set()
            waiters = list(managed.waiters)
        self._wake_waiters(waiters)
        return True

    def mark_finished(self, run_id: str) -> None:
        with self._lock:
            managed = self._runs.get(run_id)
            if managed is None:
                return
            managed.finished = True
            if self._session_active_runs.get(managed.session_id) == run_id:
                del self._session_active_runs[managed.session_id]
            self._runs.pop(run_id, None)
            waiters = list(managed.waiters)
        self._wake_waiters(waiters)

    def _attach_waiter(
        self,
        run_id: str,
        loop: asyncio.AbstractEventLoop,
        wakeup: asyncio.Event,
    ) -> ManagedRun | None:
        with self._lock:
            managed = self._runs.get(run_id)
            if managed is None or managed.finished:
                return None
            managed.waiters.append((loop, wakeup))
            return managed

    def _detach_waiter(
        self,
        managed: ManagedRun,
        loop: asyncio.AbstractEventLoop,
        wakeup: asyncio.Event,
    ) -> None:
        with self._lock:
            try:
                managed.waiters.remove((loop, wakeup))
            except ValueError:
                pass

    @staticmethod
    def _wake_waiters(waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]) -> None:
        for loop, wakeup in waiters:
            if not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(wakeup.set)
                except RuntimeError:
                    pass

    async def subscribe(
        self,
        storage: FusionStorage,
        session_id: str,
        run_id: str,
        *,
        after_sequence: int = 0,
        owner_user_id: str | None = None,
    ) -> AsyncIterator[EventRecord]:
        """Replay persisted events with sequence > after_sequence and tail live until worker finishes."""
        loop = asyncio.get_running_loop()
        wakeup = asyncio.Event()
        cursor = after_sequence
        batch_size = 256
        final_read = False
        managed = self._attach_waiter(run_id, loop, wakeup)
        try:
            while True:
                wakeup.clear()
                # Long-running workers can occupy every thread in asyncio's default executor.
                events = await run_in_threadpool(
                    storage.list_events_after, session_id, run_id, cursor, limit=batch_size, owner_user_id=owner_user_id
                )
                for event in events:
                    if event.sequence > cursor:
                        cursor = event.sequence
                        yield event
                if len(events) == batch_size:
                    continue
                if final_read:
                    return
                if managed is None or managed.finished:
                    # The worker may have committed its last events during the preceding read.
                    final_read = True
                    continue
                await wakeup.wait()
        finally:
            if managed is not None:
                self._detach_waiter(managed, loop, wakeup)
