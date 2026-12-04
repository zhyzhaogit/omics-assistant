"""Session-scoped Python workers isolated from the executor API process."""

from __future__ import annotations

import contextlib
import io
import multiprocessing
import os
import signal
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

if TYPE_CHECKING:
    from collections.abc import Generator

    from services.executor.app.stop_proofs import StopProofStore

os.environ.setdefault("MPLBACKEND", "Agg")
_WORKER_THREAD_DEFAULTS = {
    "MPLBACKEND": "Agg",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1",
    "VECLIB_MAXIMUM_THREADS": "1",
}
MAX_SESSIONS = 8
MAX_CANCEL_OUTCOMES = 256
WORKER_READY_TIMEOUT_SECONDS = 5


def _worker(connection, identity: tuple[int, int] | None = None) -> None:
    os.setsid()
    if identity:
        # Spawned, with no control-plane descriptors or journal objects. Drop
        # all privileges before readiness and before receiving submitted code.
        os.setgroups([])
        os.setgid(identity[1])
        os.setuid(identity[0])
        os.umask(0o077)
        environment = {
            key: value
            for key, value in os.environ.items()
            if key in {
                "PATH",
                "PYTHONPATH",
                "LANG",
                "LC_ALL",
                "BIOMNI_TOOLUNIVERSE_COMMAND",
                "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS",
                "BIOMNI_MCP_SERVERS",
                "BIOMNI_MCP_CONFIG_PATH",
                *_WORKER_THREAD_DEFAULTS,
            }
        }
        os.environ.clear()
        os.environ.update(environment)
    os.environ.setdefault("PYTHONPATH", str(Path(__file__).resolve().parents[3]))
    for key, default in _WORKER_THREAD_DEFAULTS.items():
        os.environ.setdefault(key, default)
    connection.send({"type": "ready", "pid": os.getpid(), "pgid": os.getpgrp()})
    namespace: dict[str, Any] = {"__name__": "__biomni_session__"}
    while True:
        try:
            command = connection.recv()
        except EOFError:
            break
        if command.get("type") == "close":
            break
        previous_run_id = os.environ.get("BIOMNI_RUN_ID")
        if command.get("run_id"):
            os.environ["BIOMNI_RUN_ID"] = str(command["run_id"])
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = 0
        previous_cwd = os.getcwd()
        try:
            os.chdir(command["workspace"])
            if identity:
                os.environ.update(HOME=command["workspace"], TMPDIR=command["workspace"])
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    exec(command["code"], namespace)
                except Exception as exc:
                    exit_code = 1
                    print(f"{type(exc).__name__}: {exc}", file=stderr)
        finally:
            if previous_run_id is None:
                os.environ.pop("BIOMNI_RUN_ID", None)
            else:
                os.environ["BIOMNI_RUN_ID"] = previous_run_id
            os.chdir(previous_cwd)
        try:
            connection.send({"stdout": stdout.getvalue(), "stderr": stderr.getvalue(), "exit_code": exit_code})
        except (BrokenPipeError, EOFError, OSError):
            break


class _Session:
    def __init__(
        self, *, pending_reset_reason: str | None = None, proofs: StopProofStore | None = None,
        identity: tuple[int, int] | None = None,
    ) -> None:
        self.execution_lock = threading.Lock()
        self.state_lock = threading.RLock()
        self.process: multiprocessing.Process | None = None
        self.connection: Any | None = None
        self.process_group_id: int | None = None
        self.run_id: str | None = None
        self.reset_reason: str | None = None
        self.pending_reset_reason = pending_reset_reason
        self.cancel_event = threading.Event()
        self.proofs = proofs
        self.identity = identity
        self.worker_token: str | None = None
        self.verified_stopped: multiprocessing.Process | None = None

    def reserve_run(self, run_id: str | None) -> None:
        with self.state_lock:
            self.run_id = run_id
            self.cancel_event = threading.Event()

    def request_cancel(self) -> dict[str, bool]:
        self.cancel_event.set()
        with self.state_lock:
            has_process = self.process is not None
            already_terminated = self.reset_reason is not None
        if not has_process:
            return {
                "accepted": True,
                "terminated": already_terminated,
                "namespace_reset": already_terminated,
            }
        terminated = self.terminate("cancelled")
        if not terminated:
            with self.state_lock:
                terminated = self.reset_reason is not None
        return {"accepted": True, "terminated": terminated, "namespace_reset": terminated}

    def prepare_worker(self) -> tuple[multiprocessing.Process, Any, bool]:
        with self.state_lock:
            reusable = self.process is not None and self.process.is_alive() and self.connection is not None
            existing_process = self.process
            orphan_connection = self.connection if self.process is None else None
        if reusable:
            assert existing_process is not None
            if self.proofs:
                self.proofs.admit(self.run_id, "session:" + self.worker_token, namespace_reset=True)
            return existing_process, self.connection, False
        if existing_process is not None:
            if not self.terminate("worker_terminated"):
                with self.state_lock:
                    if self.cancel_event.is_set() and self.reset_reason == "cancelled":
                        raise _WorkerStartCancelled
                raise RuntimeError("Previous session worker termination is unconfirmed")
            with self.state_lock:
                if self.pending_reset_reason is None:
                    self.pending_reset_reason = "worker_terminated"
        elif orphan_connection is not None:
            orphan_connection.close()
        with self.state_lock:
            if self.cancel_event.is_set():
                raise _WorkerStartCancelled
            context = multiprocessing.get_context("spawn") if self.proofs else multiprocessing
            self.worker_token = uuid.uuid4().hex
            self.verified_stopped = None
            if self.proofs:
                self.proofs.admit(self.run_id, "session:" + self.worker_token, namespace_reset=True)
            try:
                parent, child = context.Pipe()
                process = context.Process(target=_worker, args=(child, self.identity), daemon=True)
            except Exception:
                # Pipe/Process construction cannot start a worker.
                if self.proofs:
                    self.proofs.quiesce_target("session:" + self.worker_token)
                raise
            # Publish the exact handles before waiting for readiness. Cancellation
            # and shutdown can now stop the worker without waiting on execution.
            self.process = process
            self.connection = parent
            self.reset_reason = None
            try:
                process.start()
            except Exception:
                # The published handle covers even a partially started child.
                # Code cannot run before readiness and a command; retire only
                # after exact termination (or the native never-started handle).
                self.terminate("worker_terminated")
                raise
            finally:
                child.close()
            return process, parent, True

    def await_worker_ready(self, process: multiprocessing.Process, connection: Any) -> None:
        try:
            if not connection.poll(WORKER_READY_TIMEOUT_SECONDS):
                if self.cancel_event.is_set():
                    raise _WorkerStartCancelled
                self.terminate("worker_terminated")
                raise RuntimeError("Session worker did not become ready")
            ready = connection.recv()
        except (EOFError, OSError):
            if self.cancel_event.is_set():
                raise _WorkerStartCancelled from None
            raise RuntimeError("Session worker stopped before readiness") from None
        if (
            ready.get("type") != "ready"
            or ready.get("pid") != process.pid
            or ready.get("pgid") != process.pid
        ):
            self.terminate("worker_terminated")
            raise RuntimeError("Session worker reported invalid process-group readiness")
        with self.state_lock:
            if self.process is process and self.connection is connection:
                self.process_group_id = process.pid
        if self.cancel_event.is_set():
            raise _WorkerStartCancelled

    def terminate(self, reason: str) -> bool:
        with self.state_lock:
            process = self.process
            connection = self.connection
            process_group_id = self.process_group_id
            if process is None:
                return False
            terminated = self.verified_stopped is process
            if not terminated:
                _kill_process_group(process_group_id)
                if process.is_alive():
                    process.join(timeout=0.5)
                if process.is_alive():
                    process.kill()
                    process.join(timeout=1)
                # A descendant can survive the leader briefly. Re-kill the
                # exact group after the fallback leader kill.
                _kill_process_group(process_group_id)
                process_group_gone = _wait_process_group_gone(process_group_id)
                terminated = not process.is_alive() and process_group_gone
            if terminated:
                # Retry a failed receipt write without re-signalling a PID/PGID
                # that could since have been recycled. Lost on crash: unproven.
                self.verified_stopped = process
                if self.proofs and self.worker_token:
                    self.proofs.quiesce_target("session:" + self.worker_token)
                self.reset_reason = reason
                if connection is not None:
                    connection.close()
                self.process = None
                self.connection = None
                self.process_group_id = None
            return terminated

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


class _WorkerStartCancelled(Exception):
    pass


class SessionRegistry:
    """Own all persistent Python workers for exactly one executor app."""

    def __init__(
        self,
        *,
        max_sessions: int | None = None,
        max_cancel_outcomes: int = MAX_CANCEL_OUTCOMES,
        proofs: StopProofStore | None = None,
        identity: tuple[int, int] | None = None,
    ) -> None:
        self.sessions: OrderedDict[str, _Session] = OrderedDict()
        self.run_sessions: dict[str, _Session] = {}
        self.session_reset_tombstones: dict[str, str] = {}
        self._cancel_outcomes: OrderedDict[str, dict[str, bool]] = OrderedDict()
        self._lock = threading.Lock()
        self._shutdown = False
        self._max_sessions = MAX_SESSIONS if max_sessions is None else max_sessions
        self._max_cancel_outcomes = max(1, max_cancel_outcomes)
        self.proofs = proofs
        self.identity = identity

    def _ensure_accepting(self) -> None:
        if self._shutdown:
            raise HTTPException(status_code=503, detail="Executor session registry is shut down")

    def _acquire_locked(self, session_key: str) -> _Session:
        session = self.sessions.get(session_key)
        if session is not None:
            self.sessions.move_to_end(session_key)
            return session
        pending_reset_reason = self.session_reset_tombstones.pop(session_key, None)
        if len(self.sessions) >= self._max_sessions:
            evicted_key, evicted = next(iter(self.sessions.items()))
            if not evicted.terminate("evicted"):
                raise HTTPException(status_code=503, detail="Unable to confirm session worker eviction")
            self.sessions.pop(evicted_key)
            self.session_reset_tombstones[evicted_key] = "evicted"
        session = _Session(pending_reset_reason=pending_reset_reason, proofs=self.proofs, identity=self.identity)
        self.sessions[session_key] = session
        return session

    def _acquire(self, session_key: str) -> _Session:
        with self._lock:
            self._ensure_accepting()
            return self._acquire_locked(session_key)

    def _remember_cancel_locked(self, run_id: str, ack: dict[str, bool]) -> None:
        self._cancel_outcomes[run_id] = ack
        self._cancel_outcomes.move_to_end(run_id)
        while len(self._cancel_outcomes) > self._max_cancel_outcomes:
            self._cancel_outcomes.popitem(last=False)

    def cancel_run(self, run_id: str) -> dict[str, bool]:
        with self._lock:
            cached = self._cancel_outcomes.get(run_id)
            session = self.run_sessions.get(run_id)
            if session is None:
                if cached is not None:
                    return dict(cached)
                return {"accepted": False, "terminated": False, "namespace_reset": False}
            if cached is not None and cached["terminated"]:
                return dict(cached)
            self._remember_cancel_locked(
                run_id,
                {"accepted": True, "terminated": False, "namespace_reset": False},
            )
        ack = session.request_cancel()
        with self._lock:
            self._remember_cancel_locked(run_id, ack)
            if ack["terminated"] and self.run_sessions.get(run_id) is session:
                self.run_sessions.pop(run_id, None)
        return dict(ack)

    def check_admission(self, run_id: str | None) -> None:
        """Reject work after shutdown or an explicit cancellation, without mutation."""
        with self._lock:
            self._ensure_accepting()
            if self.proofs:
                self.proofs.check_admission(run_id)
            if run_id and (
                run_id in self._cancel_outcomes
                or (
                    (session := self.run_sessions.get(run_id)) is not None
                    and session.cancel_event.is_set()
                )
            ):
                raise HTTPException(status_code=409, detail=f"Run {run_id!r} was cancelled")

    def execute(
        self,
        session_key: str,
        code: str,
        workspace: Path,
        timeout_seconds: int,
        output_limit: int,
        truncate,
        *,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        steps = self.execute_steps(
            session_key, code, workspace, timeout_seconds, output_limit, truncate, run_id=run_id,
        )
        try:
            while True:
                next(steps)
        except StopIteration as stopped:
            return stopped.value
        finally:
            steps.close()

    def execute_steps(
        self,
        session_key: str,
        code: str,
        workspace: Path,
        timeout_seconds: int,
        output_limit: int,
        truncate,
        *,
        run_id: str | None = None,
    ) -> Generator[None, None, dict[str, Any]]:
        # The first phase owns/publishes the worker and run before a stream
        # announces admission. Code starts only when the caller resumes it.
        session = self._acquire(session_key)
        with session.execution_lock:
            retain_run = False
            worker_prepared = False
            with self._lock:
                self._ensure_accepting()
                if self.proofs:
                    self.proofs.check_admission(run_id)
                if run_id and (
                    run_id in self._cancel_outcomes
                    or (
                        (active := self.run_sessions.get(run_id)) is not None
                        and active.cancel_event.is_set()
                    )
                ):
                    raise HTTPException(status_code=409, detail=f"Run {run_id!r} was cancelled")
                if session.run_id and self.run_sessions.get(session.run_id) is session:
                    raise HTTPException(status_code=503, detail="Previous session execution termination is unconfirmed")
                if run_id and run_id in self.run_sessions:
                    raise HTTPException(status_code=409, detail="Run is already executing")
                session.reserve_run(run_id)
                if run_id:
                    self.run_sessions[run_id] = session
            try:
                with self._lock:
                    # Worker creation is admitted while shutdown is excluded. Its
                    # handles are published before this lock is released.
                    self._ensure_accepting()
                    process, connection, needs_ready = session.prepare_worker()
                    worker_prepared = True
                yield
                if needs_ready:
                    session.await_worker_ready(process, connection)
                pending_reset_reason = session.consume_pending_reset_reason()
                if session.cancel_event.is_set():
                    retain_run = True
                    result = self._cancelled_result(session, output_limit, truncate)
                    retain_run = not result["cancelled"]
                    return result
                connection.send({
                    "type": "execute",
                    "code": code,
                    "workspace": str(workspace),
                    "run_id": run_id,
                })
                if not connection.poll(timeout_seconds):
                    if session.cancel_event.is_set():
                        retain_run = True
                        result = self._cancelled_result(session, output_limit, truncate)
                        retain_run = not result["cancelled"]
                        return result
                    proof = session.terminate("timeout")
                    if not proof and session.cancel_event.is_set():
                        retain_run = True
                        result = self._cancelled_result(session, output_limit, truncate)
                        retain_run = not result["cancelled"]
                        return result
                    retain_run = not proof
                    if not proof:
                        raise HTTPException(status_code=503, detail="Execution termination is unconfirmed") from None
                    return _result(
                        "",
                        f"Execution timed out after {timeout_seconds} second(s). Python namespace was reset.",
                        -1,
                        True,
                        output_limit,
                        truncate,
                        namespace_reset=proof,
                        reset_reason="timeout" if proof else None,
                    )
                try:
                    outcome = connection.recv()
                except (EOFError, OSError):
                    if session.cancel_event.is_set():
                        retain_run = True
                        result = self._cancelled_result(session, output_limit, truncate)
                        retain_run = not result["cancelled"]
                        return result
                    proof = session.terminate("worker_terminated")
                    retain_run = not proof
                    if not proof:
                        raise HTTPException(status_code=503, detail="Execution termination is unconfirmed") from None
                    return _result(
                        "",
                        "Execution worker terminated. Python namespace was reset.",
                        -1,
                        False,
                        output_limit,
                        truncate,
                        namespace_reset=proof,
                        reset_reason="worker_terminated" if proof else None,
                    )
                if session.cancel_event.is_set():
                    retain_run = True
                    result = self._cancelled_result(session, output_limit, truncate)
                    retain_run = not result["cancelled"]
                    return result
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
            except GeneratorExit:
                ack = self.cancel_run(run_id) if run_id else session.request_cancel()
                retain_run = not ack["terminated"]
                raise
            except _WorkerStartCancelled:
                retain_run = True
                result = self._cancelled_result(session, output_limit, truncate)
                retain_run = not result["cancelled"]
                return result
            except Exception:
                with session.state_lock:
                    retain_run = retain_run or (worker_prepared and session.process is not None)
                raise
            finally:
                if run_id:
                    with self._lock:
                        if not retain_run and self.run_sessions.get(run_id) is session:
                            self.run_sessions.pop(run_id, None)
                        cached = self._cancel_outcomes.get(run_id)
                        if cached is not None and session.reset_reason == "cancelled":
                            self._remember_cancel_locked(
                                run_id,
                                {"accepted": True, "terminated": True, "namespace_reset": True},
                            )
                with session.state_lock:
                    if not retain_run and session.run_id == run_id:
                        session.run_id = None

    def _cancelled_result(self, session: _Session, output_limit: int, truncate) -> dict[str, Any]:
        proof = session.reset_reason == "cancelled" or session.terminate("cancelled")
        if not proof:
            # A concurrent canceller may have completed termination between the
            # first reason check and our retry observing the cleared handles.
            with session.state_lock:
                proof = session.reset_reason == "cancelled"
        if not proof:
            raise HTTPException(status_code=503, detail="Execution termination is unconfirmed") from None
        return _result(
            "",
            "Execution cancelled."
            + (" Python namespace was reset." if proof else " Worker termination is unconfirmed."),
            -1,
            False,
            output_limit,
            truncate,
            namespace_reset=proof,
            cancelled=proof,
            reset_reason="cancelled" if proof else None,
        )

    def cancel_worker(self, run_id: str, worker_token: str) -> None:
        """Stop only the journal-bound worker, never a recycled session key."""
        with self._lock:
            session = next((item for item in self.sessions.values() if item.worker_token == worker_token), None)
            if session is None:
                return
            active_run = session.run_id
            if active_run is not None and active_run != run_id:
                return  # A different current task must not be interrupted.
            if active_run is None:
                # Exclude new admission while resetting this idle worker.
                ack = session.request_cancel()
                if ack["terminated"]:
                    session.pending_reset_reason = "cancelled"
                return
        self.cancel_run(run_id)

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            snapshot = list(self.sessions.items())
            for _key, session in snapshot:
                session.cancel_event.set()
        terminated_keys = []
        unconfirmed_keys = []
        failures = []
        for key, session in snapshot:
            with session.state_lock:
                has_worker = session.process is not None
            try:
                if not has_worker or session.terminate("cancelled"):
                    terminated_keys.append((key, session))
                else:
                    unconfirmed_keys.append(key)
            except Exception as exc:
                failures.append(exc)
                unconfirmed_keys.append(key)
        with self._lock:
            for key, session in terminated_keys:
                if self.sessions.get(key) is session:
                    self.sessions.pop(key, None)
            for run_id, session in list(self.run_sessions.items()):
                if session.reset_reason == "cancelled":
                    if run_id in self._cancel_outcomes:
                        self._remember_cancel_locked(
                            run_id,
                            {"accepted": True, "terminated": True, "namespace_reset": True},
                        )
                    self.run_sessions.pop(run_id, None)
        if failures:
            raise ExceptionGroup("Session shutdown proof failed", failures)
        if unconfirmed_keys:
            joined = ", ".join(sorted(unconfirmed_keys))
            raise RuntimeError(f"Session worker termination is unconfirmed: {joined}")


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
