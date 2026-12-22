"""Session-scoped Python workers isolated from the executor API process."""

from __future__ import annotations

import multiprocessing
import os
import signal
import threading
import time
import uuid
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

from services.executor.app.python_worker import WORKER_THREAD_DEFAULTS, _worker

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from services.executor.app.stop_proofs import StopProofStore

os.environ.setdefault("MPLBACKEND", WORKER_THREAD_DEFAULTS["MPLBACKEND"])
MAX_SESSIONS = 8
MAX_CANCEL_OUTCOMES = 256
MAX_RESET_TOMBSTONES = 256
WORKER_READY_TIMEOUT_SECONDS = 5
_TRUNCATION_MARKER = "\n[truncated]\n"

SessionPoolKey = tuple[str, str, str | None, int, int | None]


def _configured_max_sessions(max_sessions: int | None) -> int:
    if max_sessions is not None:
        return max(1, int(max_sessions))
    raw = os.environ.get("BIOMNI_EXECUTOR_MAX_SESSIONS", "").strip()
    if raw:
        parsed = int(raw)
        if parsed < 1:
            raise ValueError("BIOMNI_EXECUTOR_MAX_SESSIONS must be >= 1")
        return parsed
    return MAX_SESSIONS


def _bound_chunk(chunk: str, emitted_bytes: int, max_bytes: int) -> tuple[str, int, bool]:
    encoded = chunk.encode("utf-8")
    remaining = max_bytes - emitted_bytes
    if remaining <= 0:
        return "", emitted_bytes, True
    if len(encoded) <= remaining:
        return chunk, emitted_bytes + len(encoded), False
    partial = encoded[:remaining].decode("utf-8", errors="ignore")
    return partial, max_bytes, True


def _pool_key(
    session_key: str,
    workspace: Path | None = None,
    env_id: str | None = None,
    env_generation: int = 0,
    tenant_uid: int | None = None,
) -> SessionPoolKey:
    return (
        session_key,
        str(workspace) if workspace is not None else "",
        env_id,
        int(env_generation),
        int(tenant_uid) if tenant_uid is not None else None,
    )


def _effective_worker_identity(
    base_identity: tuple[int, int] | None,
    tenant_uid: int | None,
) -> tuple[int, int] | None:
    if base_identity is None:
        return None
    if tenant_uid is not None:
        uid = int(tenant_uid)
        return (uid, uid)
    return base_identity


class _Session:
    def __init__(
        self,
        *,
        pending_reset_reason: str | None = None,
        proofs: StopProofStore | None = None,
        identity: tuple[int, int] | None = None,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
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
        self.overlay_venv = overlay_venv
        self.overlay_site_packages = overlay_site_packages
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
                worker_args: tuple[Any, ...] = (child, self.identity)
                if self.overlay_venv is not None or self.overlay_site_packages is not None:
                    worker_args = (child, self.identity, self.overlay_venv, self.overlay_site_packages)
                process = context.Process(target=_worker, args=worker_args, daemon=True)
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
        if ready.get("type") != "ready" or ready.get("pid") != process.pid or ready.get("pgid") != process.pid:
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
        max_reset_tombstones: int = MAX_RESET_TOMBSTONES,
        proofs: StopProofStore | None = None,
        identity: tuple[int, int] | None = None,
    ) -> None:
        self._pool: OrderedDict[SessionPoolKey, _Session] = OrderedDict()
        self.run_sessions: dict[str, _Session] = {}
        self.session_reset_tombstones: OrderedDict[SessionPoolKey, str] = OrderedDict()
        self._cancel_outcomes: OrderedDict[str, dict[str, bool]] = OrderedDict()
        self._lock = threading.Lock()
        self._shutdown = False
        self._max_sessions = _configured_max_sessions(max_sessions)
        self._max_cancel_outcomes = max(1, max_cancel_outcomes)
        self._max_reset_tombstones = max(1, max_reset_tombstones)
        self.proofs = proofs
        self.identity = identity

    def _remember_tombstone_locked(self, key: SessionPoolKey, reason: str) -> None:
        self.session_reset_tombstones[key] = reason
        self.session_reset_tombstones.move_to_end(key)
        while len(self.session_reset_tombstones) > self._max_reset_tombstones:
            self.session_reset_tombstones.popitem(last=False)

    @property
    def sessions(self) -> dict[str, _Session]:
        with self._lock:
            return {key[0]: session for key, session in self._pool.items()}

    def _ensure_accepting(self) -> None:
        if self._shutdown:
            raise HTTPException(status_code=503, detail="Executor session registry is shut down")

    def _acquire_locked(
        self,
        session_key: str,
        *,
        workspace: Path | None = None,
        env_id: str | None = None,
        env_generation: int = 0,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
        tenant_uid: int | None = None,
    ) -> _Session:
        key = _pool_key(session_key, workspace, env_id, env_generation, tenant_uid)
        session = self._pool.get(key)
        if session is not None:
            self._pool.move_to_end(key)
            return session
        pending_reset_reason = self.session_reset_tombstones.pop(key, None)
        if len(self._pool) >= self._max_sessions:
            evicted_key, evicted = next(iter(self._pool.items()))
            with evicted.state_lock:
                has_process = evicted.process is not None
            if has_process and not evicted.terminate("evicted"):
                raise HTTPException(status_code=503, detail="Unable to confirm session worker eviction")
            self._pool.pop(evicted_key)
            if has_process:
                self._remember_tombstone_locked(evicted_key, "evicted")
        session = _Session(
            pending_reset_reason=pending_reset_reason,
            proofs=self.proofs,
            identity=_effective_worker_identity(self.identity, tenant_uid),
            overlay_venv=overlay_venv,
            overlay_site_packages=overlay_site_packages,
        )
        self._pool[key] = session
        return session

    def _acquire(
        self,
        session_key: str,
        *,
        workspace: Path | None = None,
        env_id: str | None = None,
        env_generation: int = 0,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
        tenant_uid: int | None = None,
    ) -> _Session:
        with self._lock:
            self._ensure_accepting()
            return self._acquire_locked(
                session_key,
                workspace=workspace,
                env_id=env_id,
                env_generation=env_generation,
                overlay_venv=overlay_venv,
                overlay_site_packages=overlay_site_packages,
                tenant_uid=tenant_uid,
            )

    def _remember_cancel_locked(self, run_id: str, ack: dict[str, bool]) -> None:
        self._cancel_outcomes[run_id] = ack
        self._cancel_outcomes.move_to_end(run_id)
        while len(self._cancel_outcomes) > self._max_cancel_outcomes:
            self._cancel_outcomes.popitem(last=False)

    def pool_stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "active_sessions": len(self._pool),
                "max_sessions": self._max_sessions,
            }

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
                or ((session := self.run_sessions.get(run_id)) is not None and session.cancel_event.is_set())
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
        env_id: str | None = None,
        env_generation: int = 0,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
        tenant_uid: int | None = None,
    ) -> dict[str, Any]:
        steps = self.execute_steps(
            session_key,
            code,
            workspace,
            timeout_seconds,
            output_limit,
            truncate,
            run_id=run_id,
            env_id=env_id,
            env_generation=env_generation,
            overlay_venv=overlay_venv,
            overlay_site_packages=overlay_site_packages,
            tenant_uid=tenant_uid,
        )
        try:
            while True:
                next(steps)
        except StopIteration as stopped:
            return stopped.value
        finally:
            steps.close()

    def stream_execute(
        self,
        session_key: str,
        code: str,
        workspace: Path,
        timeout_seconds: int,
        output_limit: int,
        truncate,
        *,
        run_id: str | None = None,
        env_id: str | None = None,
        env_generation: int = 0,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
        tenant_uid: int | None = None,
    ) -> Generator[tuple[str, Any], None, None]:
        """Yield live ('stdout'|'stderr', chunk) tuples followed by ('completed', result_dict)."""
        steps = self.execute_steps(
            session_key,
            code,
            workspace,
            timeout_seconds,
            output_limit,
            truncate,
            run_id=run_id,
            env_id=env_id,
            env_generation=env_generation,
            overlay_venv=overlay_venv,
            overlay_site_packages=overlay_site_packages,
            tenant_uid=tenant_uid,
        )
        try:
            while True:
                event = next(steps)
                if event is not None:
                    yield event
        except StopIteration as stopped:
            yield ("completed", stopped.value)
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
        env_id: str | None = None,
        env_generation: int = 0,
        overlay_venv: str | None = None,
        overlay_site_packages: str | None = None,
        tenant_uid: int | None = None,
    ) -> Generator[tuple[str, str] | None, None, dict[str, Any]]:
        # The first phase owns/publishes the worker and run before a stream
        # announces admission. Code starts only when the caller resumes it.
        session = self._acquire(
            session_key,
            workspace=workspace,
            env_id=env_id,
            env_generation=env_generation,
            overlay_venv=overlay_venv,
            overlay_site_packages=overlay_site_packages,
            tenant_uid=tenant_uid,
        )
        with session.execution_lock:
            retain_run = False
            worker_prepared = False
            with self._lock:
                self._ensure_accepting()
                if self.proofs:
                    self.proofs.check_admission(run_id)
                if run_id and (
                    run_id in self._cancel_outcomes
                    or ((active := self.run_sessions.get(run_id)) is not None and active.cancel_event.is_set())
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
                yield None
                if needs_ready:
                    session.await_worker_ready(process, connection)
                pending_reset_reason = session.consume_pending_reset_reason()
                if session.cancel_event.is_set():
                    retain_run = True
                    result = self._cancelled_result(session, output_limit, truncate)
                    retain_run = not result["cancelled"]
                    return result
                connection.send(
                    {
                        "type": "execute",
                        "code": code,
                        "workspace": str(workspace),
                        "run_id": run_id,
                        "max_output_bytes": output_limit,
                    }
                )
                deadline = time.monotonic() + timeout_seconds
                stdout_parts: list[str] = []
                stderr_parts: list[str] = []
                stdout_bytes = 0
                stderr_bytes = 0
                stdout_truncated = False
                stderr_truncated = False
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not connection.poll(remaining):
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
                            raise HTTPException(
                                status_code=503, detail="Execution termination is unconfirmed"
                            ) from None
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
                            raise HTTPException(
                                status_code=503, detail="Execution termination is unconfirmed"
                            ) from None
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
                    msg_type = outcome.get("type")
                    if msg_type == "stream":
                        stream_name = outcome.get("stream")
                        chunk = outcome.get("content")
                        if stream_name == "stdout" and isinstance(chunk, str) and chunk and not stdout_truncated:
                            emit, stdout_bytes, hit_limit = _bound_chunk(chunk, stdout_bytes, output_limit)
                            if emit:
                                stdout_parts.append(emit)
                                yield ("stdout", emit)
                            if hit_limit:
                                stdout_truncated = True
                                stdout_parts.append(_TRUNCATION_MARKER)
                                yield ("stdout", _TRUNCATION_MARKER)
                        elif stream_name == "stderr" and isinstance(chunk, str) and chunk and not stderr_truncated:
                            emit, stderr_bytes, hit_limit = _bound_chunk(chunk, stderr_bytes, output_limit)
                            if emit:
                                stderr_parts.append(emit)
                                yield ("stderr", emit)
                            if hit_limit:
                                stderr_truncated = True
                                stderr_parts.append(_TRUNCATION_MARKER)
                                yield ("stderr", _TRUNCATION_MARKER)
                        continue
                    if msg_type == "result":
                        if bool(outcome.get("stdout_truncated")) and not stdout_truncated:
                            stdout_truncated = True
                            stdout_parts.append(_TRUNCATION_MARKER)
                            yield ("stdout", _TRUNCATION_MARKER)
                        if bool(outcome.get("stderr_truncated")) and not stderr_truncated:
                            stderr_truncated = True
                            stderr_parts.append(_TRUNCATION_MARKER)
                            yield ("stderr", _TRUNCATION_MARKER)
                        return {
                            "language": "python",
                            "profile_id": "python-general",
                            "stdout": "".join(stdout_parts),
                            "stderr": "".join(stderr_parts),
                            "exit_code": int(outcome.get("exit_code", 1)),
                            "timed_out": False,
                            "cancelled": False,
                            "namespace_reset": pending_reset_reason is not None,
                            "reset_reason": pending_reset_reason,
                            "stdout_truncated": stdout_truncated,
                            "stderr_truncated": stderr_truncated,
                        }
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
            session = next((item for item in self._pool.values() if item.worker_token == worker_token), None)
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

    def recycle_env(self, env_id: str) -> int:
        """Terminate and evict all pooled Python workers bound to env_id."""
        with self._lock:
            snapshot = [(key, session) for key, session in self._pool.items() if key[2] == env_id]
            for _key, session in snapshot:
                session.cancel_event.set()
        terminated_keys: list[tuple[SessionPoolKey, _Session]] = []
        unconfirmed_keys: list[SessionPoolKey] = []
        recycled = 0
        for key, session in snapshot:
            with session.state_lock:
                has_worker = session.process is not None
            if not has_worker:
                terminated_keys.append((key, session))
                continue
            if session.terminate("env_updated"):
                terminated_keys.append((key, session))
                recycled += 1
            else:
                unconfirmed_keys.append(key)
        with self._lock:
            for key, session in terminated_keys:
                if self._pool.get(key) is session:
                    self._pool.pop(key, None)
                if session.reset_reason == "env_updated":
                    for run_id, active_session in list(self.run_sessions.items()):
                        if active_session is session:
                            self.run_sessions.pop(run_id, None)
        if unconfirmed_keys:
            joined = ", ".join(sorted({key[0] for key in unconfirmed_keys}))
            raise RuntimeError(f"Environment worker recycle is unconfirmed: {joined}")
        return recycled

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
            snapshot = list(self._pool.items())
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
                if self._pool.get(key) is session:
                    self._pool.pop(key, None)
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
            joined = ", ".join(sorted({key[0] for key in unconfirmed_keys}))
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
