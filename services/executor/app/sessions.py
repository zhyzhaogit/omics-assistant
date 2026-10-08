"""Session-scoped Python workers isolated from the executor API process."""

from __future__ import annotations

import contextlib
import io
import multiprocessing
import os
import signal
import threading
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

os.environ.setdefault("MPLBACKEND", "Agg")
MAX_SESSIONS = 32
WORKER_READY_TIMEOUT_SECONDS = 5


def _worker(connection) -> None:
    os.setsid()
    connection.send({"type": "ready", "pid": os.getpid(), "pgid": os.getpgrp()})
    namespace: dict[str, Any] = {"__name__": "__biomni_session__"}
    while True:
        try:
            command = connection.recv()
        except EOFError:
            break
        if command.get("type") == "close":
            break
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = 0
        previous_cwd = os.getcwd()
        try:
            os.chdir(command["workspace"])
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    exec(command["code"], namespace)
                except Exception as exc:
                    exit_code = 1
                    print(f"{type(exc).__name__}: {exc}", file=stderr)
        finally:
            os.chdir(previous_cwd)
        try:
            connection.send({"stdout": stdout.getvalue(), "stderr": stderr.getvalue(), "exit_code": exit_code})
        except (BrokenPipeError, EOFError, OSError):
            break


class _Session:
    def __init__(self, *, pending_reset_reason: str | None = None) -> None:
        self.execution_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.process: multiprocessing.Process | None = None
        self.connection: Any | None = None
        self.process_group_id: int | None = None
        self.run_id: str | None = None
        self.reset_reason: str | None = None
        self.pending_reset_reason = pending_reset_reason
        self.cancel_event = threading.Event()

    def reserve_run(self, run_id: str | None) -> None:
        with self.state_lock:
            self.run_id = run_id
            self.cancel_event = threading.Event()

    def request_cancel(self) -> dict[str, bool]:
        self.cancel_event.set()
        if self.process is None:
            return {"accepted": True, "terminated": False, "namespace_reset": False}
        terminated = self.terminate("cancelled")
        return {"accepted": True, "terminated": terminated, "namespace_reset": terminated}

    def ensure_worker(self) -> tuple[multiprocessing.Process, Any]:
        with self.state_lock:
            if self.process is None or not self.process.is_alive() or self.connection is None:
                if self.process is not None and not self.process.is_alive() and self.pending_reset_reason is None:
                    self.pending_reset_reason = "worker_terminated"
                if self.connection is not None:
                    self.connection.close()
                parent, child = multiprocessing.Pipe()
                process = multiprocessing.Process(target=_worker, args=(child,), daemon=True)
                process.start()
                child.close()
                if not parent.poll(WORKER_READY_TIMEOUT_SECONDS):
                    process.kill()
                    process.join(timeout=1)
                    parent.close()
                    raise RuntimeError("Session worker did not become ready")
                ready = parent.recv()
                if (
                    ready.get("type") != "ready"
                    or ready.get("pid") != process.pid
                    or ready.get("pgid") != process.pid
                ):
                    process.kill()
                    process.join(timeout=1)
                    parent.close()
                    raise RuntimeError("Session worker reported invalid process-group readiness")
                self.process = process
                self.connection = parent
                self.process_group_id = process.pid
                self.reset_reason = None
            return self.process, self.connection

    def terminate(self, reason: str) -> bool:
        with self.state_lock:
            process = self.process
            connection = self.connection
            process_group_id = self.process_group_id
            if process is None:
                return False
            self.reset_reason = reason
            _kill_process_group(process_group_id)
            if process.is_alive():
                process.join(timeout=0.5)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
            # A descendant can survive the leader briefly. Re-kill the exact,
            # worker-confirmed process group after the fallback leader kill.
            _kill_process_group(process_group_id)
            process_group_gone = _wait_process_group_gone(process_group_id)
            if connection is not None:
                connection.close()
            self.process = None
            self.connection = None
            self.process_group_id = None
            return not process.is_alive() and process_group_gone

    def consume_pending_reset_reason(self) -> str | None:
        with self.state_lock:
            reason = self.pending_reset_reason
            self.pending_reset_reason = None
            return reason


def _kill_process_group(process_group_id: int | None) -> None:
    if process_group_id is None:
        return
    try:
        os.killpg(process_group_id, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _wait_process_group_gone(process_group_id: int | None, timeout_seconds: float = 1.0) -> bool:
    if process_group_id is None:
        return True
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            os.killpg(process_group_id, 0)
        except ProcessLookupError:
            return True
        if time.monotonic() >= deadline:
            return False
        _kill_process_group(process_group_id)
        time.sleep(0.01)


_sessions: OrderedDict[str, _Session] = OrderedDict()
_registry_lock = threading.Lock()
_run_sessions: dict[str, _Session] = {}
_session_reset_tombstones: dict[str, str] = {}


def _acquire(session_key: str) -> _Session:
    with _registry_lock:
        session = _sessions.get(session_key)
        if session is None:
            pending_reset_reason = _session_reset_tombstones.pop(session_key, None)
            if len(_sessions) >= MAX_SESSIONS:
                evicted_key, evicted = _sessions.popitem(last=False)
                _session_reset_tombstones[evicted_key] = "evicted"
                evicted.terminate("evicted")
            session = _Session(pending_reset_reason=pending_reset_reason)
            _sessions[session_key] = session
        else:
            _sessions.move_to_end(session_key)
        return session


def cancel_run(run_id: str) -> dict[str, bool]:
    with _registry_lock:
        session = _run_sessions.get(run_id)
    if session is None:
        return {"accepted": False, "terminated": False, "namespace_reset": False}
    return session.request_cancel()


def _reserve_run(session: _Session, run_id: str | None) -> None:
    with _registry_lock:
        session.reserve_run(run_id)
        if run_id:
            _run_sessions[run_id] = session


def execute_in_session(
    session_key: str,
    code: str,
    workspace: Path,
    timeout_seconds: int,
    output_limit: int,
    truncate,
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    session = _acquire(session_key)
    with session.execution_lock:
        _reserve_run(session, run_id)
        try:
            process, connection = session.ensure_worker()
            pending_reset_reason = session.consume_pending_reset_reason()
            if session.cancel_event.is_set():
                session.terminate("cancelled")
                return _result(
                    "",
                    "Execution cancelled before code started. Python namespace was reset.",
                    -1,
                    False,
                    output_limit,
                    truncate,
                    namespace_reset=True,
                    cancelled=True,
                    reset_reason="cancelled",
                )
            connection.send({"type": "execute", "code": code, "workspace": str(workspace)})
            if not connection.poll(timeout_seconds):
                session.terminate("timeout")
                return _result(
                    "",
                    f"Execution timed out after {timeout_seconds} second(s). Python namespace was reset.",
                    -1,
                    True,
                    output_limit,
                    truncate,
                    namespace_reset=True,
                    reset_reason="timeout",
                )
            try:
                outcome = connection.recv()
            except (EOFError, OSError):
                reason = session.reset_reason or "worker_terminated"
                return _result(
                    "",
                    f"Execution {reason}. Python namespace was reset.",
                    -1,
                    False,
                    output_limit,
                    truncate,
                    namespace_reset=True,
                    cancelled=reason == "cancelled",
                    reset_reason=reason,
                )
            return _result(
                outcome.get("stdout", ""),
                outcome.get("stderr", ""),
                int(outcome.get("exit_code", 1)),
                False,
                output_limit,
                truncate,
                namespace_reset=pending_reset_reason is not None,
                reset_reason=pending_reset_reason,
            )
        finally:
            if run_id:
                with _registry_lock:
                    if _run_sessions.get(run_id) is session:
                        _run_sessions.pop(run_id, None)
            with session.state_lock:
                if session.run_id == run_id:
                    session.run_id = None


def _result(
    stdout: str,
    stderr: str,
    exit_code: int,
    timed_out: bool,
    output_limit: int,
    truncate,
    *,
    namespace_reset: bool = False,
    cancelled: bool = False,
    reset_reason: str | None = None,
) -> dict[str, Any]:
    stdout, stdout_truncated = truncate(stdout, output_limit)
    stderr, stderr_truncated = truncate(stderr, output_limit)
    return {
        "language": "python",
        "profile_id": "python-general",
        "stdout": stdout,
        "stderr": stderr,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "cancelled": cancelled,
        "namespace_reset": namespace_reset,
        "reset_reason": reset_reason,
        "stdout_truncated": stdout_truncated,
        "stderr_truncated": stderr_truncated,
    }
