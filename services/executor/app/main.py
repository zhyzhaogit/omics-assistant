from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json as json_module
import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from omics_assistant import __version__
from services.executor.app.budgets import (
    DEFAULT_MAX_CONCURRENT,
    DEFAULT_MIN_FREE_DISK_BYTES,
    ExecutionBudget,
    ExecutionLease,
    configured_nonnegative_int,
    validate_service_resource_environment,
)
from services.executor.app.env_manager import (
    DEFAULT_INSTALL_TIMEOUT_SECONDS,
    EnvLockBusyError,
    EnvQuotaExceededError,
    EnvValidationError,
    ProjectEnvManager,
    clamp_timeout_seconds,
    validate_env_id,
    validate_packages,
)
from services.executor.app.profiles import (
    build_execution_profiles,
    default_profile_id_for_language,
    detect_installed_r_packages,
)
from services.executor.app.sessions import SessionRegistry
from services.executor.app.stop_proofs import StopProofStore

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


_DEFAULT_SINGLE_USER_UID = 1000
_WORKSPACE_SHARED_GID = 1000
_TENANT_UID_MIN = 20000
_TENANT_UID_MAX = 59999
_MAX_NORMALIZE_DEPTH = 128
_STDLIB_URLOPEN = urllib_request.urlopen
_DIRECT_OPENER = urllib_request.build_opener(urllib_request.ProxyHandler({}))
_DEFAULT_NO_PROXY = "localhost,127.0.0.1,executor,executor-r-base,biomni-runtime,fusion-api"


def _validate_tenant_uid(value: int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("tenant_uid must be an integer")
    if value == _DEFAULT_SINGLE_USER_UID or (_TENANT_UID_MIN <= value <= _TENANT_UID_MAX):
        return value
    raise ValueError(f"tenant_uid must be {_DEFAULT_SINGLE_USER_UID} or in {_TENANT_UID_MIN}..{_TENANT_UID_MAX}")


def _resolve_tenant_identity(
    base_identity: tuple[int, int] | None,
    tenant_uid: int | None,
) -> tuple[int, int] | None:
    if base_identity is None:
        return None
    if tenant_uid is not None:
        uid = int(tenant_uid)
        return (uid, uid)
    return base_identity


def _direct_urlopen(request: urllib_request.Request, *, timeout: float):
    """Bypass HTTP(S)_PROXY for internal executor-to-runner calls while preserving test monkeypatches."""
    if urllib_request.urlopen is not _STDLIB_URLOPEN:
        return urllib_request.urlopen(request, timeout=timeout)
    return _DIRECT_OPENER.open(request, timeout=timeout)


class ExecuteRequest(BaseModel):
    language: Literal["python", "bash", "r"]
    profile_id: str | None = None
    code: str = Field(min_length=1)
    workspace_path: str = Field(min_length=1)
    timeout_seconds: int = Field(default=60, ge=1, le=3600)
    session_key: str | None = Field(default=None, min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    env_id: str | None = Field(default=None, min_length=1, max_length=128)
    tenant_uid: int | None = None

    @field_validator("env_id")
    @classmethod
    def _check_env_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_env_id(value)

    @field_validator("tenant_uid")
    @classmethod
    def _check_tenant_uid(cls, value: int | None) -> int | None:
        return _validate_tenant_uid(value)


class InstallPackagesRequest(BaseModel):
    ecosystem: Literal["python", "r"]
    packages: list[str]
    source: Literal["pypi", "cran", "bioconductor"] | None = None
    timeout_seconds: int = DEFAULT_INSTALL_TIMEOUT_SECONDS
    tenant_uid: int | None = None

    @field_validator("tenant_uid")
    @classmethod
    def _check_tenant_uid(cls, value: int | None) -> int | None:
        return _validate_tenant_uid(value)


class ExecuteResponse(BaseModel):
    language: str
    profile_id: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    cancelled: bool = False
    namespace_reset: bool = False
    reset_reason: str | None = None
    ok: bool = True

    @model_validator(mode="after")
    def check_outcome(self):
        self.ok = self.ok and self.exit_code == 0 and not self.timed_out and not self.cancelled
        return self


class LanguageEnvironment(BaseModel):
    id: Literal["python", "bash", "r"]
    available: bool
    command: str | None = None


class EnvironmentsResponse(BaseModel):
    python_package_install_available: bool
    languages: list[LanguageEnvironment]
    max_output_bytes: int


DEFAULT_MAX_OUTPUT_BYTES = 1_000_000
TRUNCATION_MARKER = "\n[truncated]\n"
_r_packages_cache: dict[str, list[str]] = {}
MAX_CANCEL_OUTCOMES = 256
_LARGE_CODE_ARG_THRESHOLD = 65_536


class _LocalExecutions:
    """Own process creation and exact cancellation proof for one app."""

    def __init__(self, *, proofs: StopProofStore | None = None, identity: tuple[int, int] | None = None) -> None:
        self.processes: dict[subprocess.Popen, str | None] = {}
        self.cancel_requested: set[str] = set()
        self.cancel_outcomes: OrderedDict[str, dict[str, bool]] = OrderedDict()
        self.lock = threading.RLock()
        self.closed = False
        self.proofs = proofs
        self.identity = identity
        self.verified_stopped: set[subprocess.Popen] = set()

    def check_admission(self, run_id: str | None) -> None:
        with self.lock:
            if self.closed:
                raise HTTPException(status_code=503, detail="Executor is shut down")
            if self.proofs:
                self.proofs.check_admission(run_id)
            if run_id and (run_id in self.cancel_requested or run_id in self.cancel_outcomes):
                raise HTTPException(status_code=409, detail="Run was cancelled")

    def spawn(
        self,
        request: ExecuteRequest,
        command: list[str],
        workspace: Path,
        *,
        r_lib_dir: Path | None = None,
    ) -> subprocess.Popen:
        # Admission, spawn, and publication share the shutdown snapshot lock.
        with self.lock:
            self.check_admission(request.run_id)
            if request.run_id and request.run_id in self.processes.values():
                raise HTTPException(status_code=409, detail="Run is already executing")
            if self.proofs:
                self.proofs.admit(request.run_id, "local")
            credentials = {}
            exec_identity = _resolve_tenant_identity(self.identity, request.tenant_uid)
            if exec_identity:
                credentials = {
                    "user": exec_identity[0],
                    "group": exec_identity[1],
                    "extra_groups": [],
                    "umask": 0o007,
                }
            try:
                process = subprocess.Popen(  # nosec: internal workspace-scoped code execution service
                    command,
                    cwd=workspace,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                    env=_execution_environment(workspace, request.run_id, r_lib_dir=r_lib_dir),
                    start_new_session=True,
                    **credentials,
                )
            except (OSError, ValueError):
                # Popen validates arguments/reaps a failed exec before raising.
                # No submitted process was admitted; retain that fact for stop.
                if self.proofs:
                    self.proofs.finish_local(request.run_id)
                raise
            self.processes[process] = request.run_id
            return process

    def remember_cancel(self, run_id: str, ack: dict[str, bool]) -> None:
        if not ack["terminated"]:
            return
        with self.lock:
            self._remember_cancel(run_id, ack)

    def _remember_cancel(self, run_id: str, ack: dict[str, bool] | None = None) -> None:
        self.cancel_outcomes[run_id] = ack or _cancel_ack({"accepted": True, "terminated": True})
        self.cancel_outcomes.move_to_end(run_id)
        self.cancel_requested.discard(run_id)
        while len(self.cancel_outcomes) > MAX_CANCEL_OUTCOMES:
            self.cancel_outcomes.popitem(last=False)

    def finish(self, process: subprocess.Popen) -> bool:
        with self.lock:
            if process not in self.processes:
                return True
            # The leader exiting does not prove its descendants are gone.
            if process not in self.verified_stopped:
                if not _terminate_process(process):
                    return False
                self.verified_stopped.add(process)
            if self.proofs:
                self.proofs.finish_local(self.processes[process])
            run_id = self.processes.pop(process)
            self.verified_stopped.discard(process)
            if run_id and run_id in self.cancel_requested:
                self._remember_cancel(run_id)
            return True

    def cancel(self, run_id: str) -> dict[str, bool]:
        with self.lock:
            if run_id in self.cancel_outcomes:
                return dict(self.cancel_outcomes[run_id])
            process = next((p for p, key in self.processes.items() if key == run_id), None)
            if process is None:
                return _cancel_ack()
            self.cancel_requested.add(run_id)
            terminated = self.finish(process)
            return _cancel_ack({"accepted": True, "terminated": terminated})

    def was_cancelled(self, run_id: str | None) -> bool:
        with self.lock:
            return bool(run_id and run_id in self.cancel_outcomes)

    def shutdown(self) -> None:
        with self.lock:
            self.closed = True
            failures = []
            for process in list(self.processes):
                try:
                    self.finish(process)
                except Exception as exc:
                    failures.append(exc)
            if failures:
                raise ExceptionGroup("Executor shutdown proof failed", failures)
            if self.processes:
                raise RuntimeError("Executor shutdown could not confirm process-group termination")


def _durable_execution_identity(state_root: Path, workspace_root: Path) -> tuple[int, int]:
    """A private path is not a trust boundary if submitted code is also root."""
    if os.geteuid() != 0:
        raise ValueError("Durable executor proof requires a root control plane")
    if state_root != state_root.resolve():
        raise ValueError("Executor state path must not contain symlinks")
    if state_root.is_relative_to(workspace_root) or workspace_root.is_relative_to(state_root):
        raise ValueError("Executor state must be outside the workspace")
    for parent in (state_root, *state_root.parents):
        if parent.exists():
            info = parent.stat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError("Executor state ancestry must be root-owned and not writable by analysis code")
    if "NoNewPrivs:\t1" not in Path("/proc/self/status").read_text():
        raise ValueError("Durable executor proof requires no-new-privileges")
    return (1000, 1000)


def create_app(
    *,
    workspace_root: str | None = None,
    max_output_bytes: int | None = None,
    state_root: str | None = None,
    execution_concurrency: int | None = None,
    min_free_disk_bytes: int | None = None,
    envs_root: str | None = None,
    max_env_bytes: int | None = None,
) -> FastAPI:
    validate_service_resource_environment()
    root = Path(workspace_root or os.environ.get("BIOMNI_WORKSPACE_ROOT", "/tmp/biomni-workspaces")).resolve()
    configured_state = state_root or os.environ.get("BIOMNI_EXECUTOR_STATE_ROOT")
    proofs = None
    identity = None
    if configured_state:
        private = Path(configured_state).expanduser().absolute()
        identity = _durable_execution_identity(private, root)
        proofs = StopProofStore(private)
        proofs.prune_terminated()
    if root.is_dir():
        try:
            if identity and os.geteuid() == 0 and root.stat().st_uid == 0:
                os.chown(root, _WORKSPACE_SHARED_GID, _WORKSPACE_SHARED_GID)
            os.chmod(root, 0o711)
        except PermissionError:
            if identity:
                raise
    rscript = shutil.which("Rscript")
    if rscript:
        detect_installed_r_packages(rscript)
    local = _LocalExecutions(proofs=proofs, identity=identity)
    sessions = SessionRegistry(proofs=proofs, identity=identity)
    env_manager = ProjectEnvManager(envs_root=envs_root, max_env_bytes=max_env_bytes, identity=identity)
    budget = ExecutionBudget(
        configured_nonnegative_int(
            "BIOMNI_EXECUTOR_MAX_CONCURRENT",
            execution_concurrency,
            DEFAULT_MAX_CONCURRENT,
            positive=True,
        ),
        configured_nonnegative_int(
            "BIOMNI_EXECUTOR_MIN_FREE_DISK_BYTES",
            min_free_disk_bytes,
            DEFAULT_MIN_FREE_DISK_BYTES,
        ),
        lambda workspace: shutil.disk_usage(workspace),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            # Blocking process joins must not hold up the ASGI event loop.
            try:
                try:
                    await asyncio.to_thread(local.shutdown)
                finally:
                    await asyncio.to_thread(sessions.shutdown)
                # No receipt for a partial/failed cleanup, nor for remote work.
                if proofs:
                    proofs.confirm_shutdown()
            finally:
                if proofs:
                    proofs.close()

    app = FastAPI(title="Omics Assistant Executor", version=__version__, lifespan=lifespan)
    app.state.executor_local = local
    app.state.executor_sessions = sessions
    app.state.executor_proofs = proofs
    app.state.executor_budget = budget
    app.state.executor_envs = env_manager
    remote_targets: dict[str, set[str]] = {}
    remote_lock = threading.Lock()

    def check_admission(run_id: str | None) -> None:
        local.check_admission(run_id)
        sessions.check_admission(run_id)

    output_limit = _max_output_bytes(max_output_bytes)
    started_monotonic = time.monotonic()

    def prepare_workspace(request: ExecuteRequest) -> Path:
        workspace = _safe_workspace_path(root, request.workspace_path)
        if identity:
            uid = request.tenant_uid if request.tenant_uid is not None else identity[0]
            relative = workspace.relative_to(root)
            if ".scratch" in relative.parts and (uid != _DEFAULT_SINGLE_USER_UID or relative.parts[0] == "users"):
                _prepare_tenant_retry(root, relative, request, uid)
                return workspace
            existing_uid = workspace.stat().st_uid
            if _TENANT_UID_MIN <= existing_uid <= _TENANT_UID_MAX and existing_uid != uid:
                raise HTTPException(status_code=403, detail="Workspace is owned by a different tenant")
            # Session-root output remains supported. Ownership is tenant_uid:1000
            # with SGID 0o2770 so fusion-api (gid=1000) can read/archive outputs
            # while other tenants are isolated at the kernel UID/GID boundary.
            os.chown(workspace, uid, _WORKSPACE_SHARED_GID)
            os.chmod(workspace, 0o2770)
            for name in ("results", ".scratch"):
                directory = workspace / name
                if directory.is_symlink():
                    raise HTTPException(status_code=400, detail="Reserved output directory must not be a symlink")
                if directory.is_dir():
                    os.chown(directory, uid, _WORKSPACE_SHARED_GID, follow_symlinks=False)
                    os.chmod(directory, 0o2770)
        return workspace

    def normalize_workspace(workspace: Path, *, tenant_uid: int | None = None) -> None:
        if identity:
            uid = int(tenant_uid) if tenant_uid is not None else identity[0]
            _normalize_workspace_shared_group(workspace, tenant_uid=uid)

    def admit_remote(request: ExecuteRequest, runner_url: str) -> Callable[[], None]:
        def admit() -> None:
            if proofs:
                destination = runner_url.rstrip("/")
                proofs.admit(request.run_id, "remote:" + destination)
                if request.run_id:
                    with remote_lock:
                        remote_targets.setdefault(request.run_id, set()).add(destination)

        return admit

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "omics-assistant-executor"}

    @app.get("/metrics")
    def metrics() -> dict[str, object]:
        """Read-only compute resource and worker lease telemetry."""
        cpu_count = os.cpu_count() or 1
        try:
            load_1, load_5, _load_15 = os.getloadavg()
        except OSError:
            load_1, load_5 = 0.0, 0.0
        mem_total = 0
        mem_avail = 0
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
            for line in meminfo.splitlines():
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) * 1024
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        mem_used_pct = (
            round(((mem_total - mem_avail) / float(mem_total)) * 100.0, 1)
            if mem_total > 0 and mem_avail <= mem_total
            else 0.0
        )
        try:
            usage = budget._disk_usage(root)
            disk_total = int(getattr(usage, "total", 0))
            disk_free = int(getattr(usage, "free", 0))
        except Exception:
            disk_total, disk_free = 0, 0
        s_stats = sessions.pool_stats()
        return {
            "status": "ok",
            "service": "omics-assistant-executor",
            "cpu_count": cpu_count,
            "load_avg_1m": round(float(load_1), 2),
            "load_avg_5m": round(float(load_5), 2),
            "memory_total_bytes": mem_total,
            "memory_available_bytes": mem_avail,
            "memory_used_pct": mem_used_pct,
            "disk_total_bytes": disk_total,
            "disk_free_bytes": disk_free,
            "active_leases": budget.active_count,
            "max_concurrent_leases": budget.max_concurrent,
            "active_sessions": s_stats["active_sessions"],
            "max_sessions": s_stats["max_sessions"],
            "uptime_seconds": round(max(0.0, time.monotonic() - started_monotonic), 1),
        }

    @app.get("/environments", response_model=EnvironmentsResponse)
    def environments() -> EnvironmentsResponse:
        return EnvironmentsResponse(
            languages=_language_environments(),
            python_package_install_available=shutil.which("uv") is not None,
            max_output_bytes=output_limit,
        )

    @app.get("/profiles")
    def profiles() -> dict[str, object]:
        return {
            "profiles": [profile.public_dict() for profile in _execution_profiles()],
            "max_output_bytes": output_limit,
        }

    @app.get("/environment")
    def environment() -> dict[str, object]:
        """Self-describe the executors' real package inventory.

        The agent's system prompt filters its library catalog against this, so
        the model never steers toward packages the environment cannot provide.
        """
        python_packages = sorted(
            {
                distribution.metadata["Name"].lower()
                for distribution in importlib.metadata.distributions()
                if distribution.metadata.get("Name")
            }
        )
        r_packages = _r_packages_probe()
        return {"python": python_packages, "r": r_packages, "r_available": r_packages is not None}

    def _r_packages_probe() -> list[str] | None:
        """List R packages via the r-base runner, cached process-wide."""
        cached = _r_packages_cache.get("value")
        if cached is not None:
            return cached
        runner_url = next((profile.runner_url for profile in _execution_profiles() if profile.runner_url), None)
        if not runner_url:
            return None
        probe_workspace = root / "environment-probe"
        probe_workspace.mkdir(parents=True, exist_ok=True)
        probe_request = ExecuteRequest(
            language="r",
            code="cat(paste(sort(rownames(installed.packages())), collapse='\\n'))",
            workspace_path=str(probe_workspace),
            timeout_seconds=300,
        )
        try:
            result = _forward_execute(runner_url, probe_request, "r-base", check_admission)
        except Exception:
            return None
        if not result.ok:
            return None
        packages = sorted({line.strip().lower() for line in result.stdout.splitlines() if line.strip()})
        _r_packages_cache["value"] = packages
        return packages

    @app.post("/execute", response_model=ExecuteResponse)
    def execute(request: ExecuteRequest) -> ExecuteResponse:
        check_admission(request.run_id)
        profile = _validate_profile(request.language, request.profile_id)
        workspace = root if profile.runner_url else prepare_workspace(request)
        lease = budget.acquire(workspace, request.run_id)
        if profile.runner_url:
            try:
                result = _forward_execute(
                    profile.runner_url,
                    request,
                    profile.id,
                    check_admission,
                    admit_remote(request, profile.runner_url),
                )
            except HTTPException as exc:
                # Admission/proof rejection happens before the runner request.
                if exc.status_code != 502:
                    lease.release()
                raise
            except Exception:
                # A transport failure cannot prove that remote work stopped.
                raise
            lease.release()
            return result
        if request.language == "python" and request.session_key:
            overlay = env_manager.runtime_env_overlay(request.env_id)
            try:
                result = sessions.execute(
                    request.session_key,
                    request.code,
                    workspace,
                    request.timeout_seconds,
                    output_limit,
                    _truncate_output,
                    run_id=request.run_id,
                    env_id=request.env_id,
                    env_generation=overlay["python_generation"] if overlay else 0,
                    overlay_venv=overlay["python_venv"] if overlay else None,
                    overlay_site_packages=overlay["python_site_packages"] if overlay else None,
                    tenant_uid=request.tenant_uid,
                )
            except HTTPException as exc:
                if "termination is unconfirmed" not in str(exc.detail).lower():
                    lease.release()
                raise
            finally:
                normalize_workspace(workspace, tenant_uid=request.tenant_uid)
            lease.release()
            return ExecuteResponse(**result)
        r_lib_dir = env_manager.r_lib_dir(request.env_id) if request.language == "r" and request.env_id else None
        python_executable = (
            _overlay_python_executable(env_manager, request.env_id) if request.language == "python" else None
        )
        script_path: Path | None = None
        exec_identity = _resolve_tenant_identity(identity, request.tenant_uid)
        try:
            script_path = _maybe_write_temp_script(request.language, request.code, workspace, identity=exec_identity)
            command = _command_for(
                request.language,
                request.code,
                python_executable=python_executable,
                script_path=script_path,
            )
            process = local.spawn(request, command, workspace, r_lib_dir=r_lib_dir)
        except Exception:
            if script_path is not None:
                script_path.unlink(missing_ok=True)
            # spawn() publishes only successful processes and rolls back its proof.
            lease.release()
            raise
        try:
            stdout_text, stderr_text = process.communicate(timeout=request.timeout_seconds)
            if not local.finish(process):
                raise HTTPException(status_code=503, detail="Execution termination is unconfirmed")
            stdout, stdout_truncated = _truncate_output(stdout_text, output_limit)
            stderr, stderr_truncated = _truncate_output(stderr_text, output_limit)
            return ExecuteResponse(
                language=request.language,
                profile_id=profile.id,
                stdout=stdout,
                stderr=stderr,
                exit_code=process.returncode,
                timed_out=False,
                stdout_truncated=stdout_truncated,
                stderr_truncated=stderr_truncated,
                cancelled=local.was_cancelled(request.run_id),
            )
        except subprocess.TimeoutExpired:
            if not local.finish(process):
                raise HTTPException(status_code=503, detail="Execution termination is unconfirmed") from None
            stdout_text, stderr_text = process.communicate()
            stdout = stdout_text or ""
            stderr = stderr_text or ""
            if stderr and not stderr.endswith("\n"):
                stderr += "\n"
            stderr += f"Execution timed out after {request.timeout_seconds} second(s)."
            stdout, stdout_truncated = _truncate_output(stdout, output_limit)
            stderr, stderr_truncated = _truncate_output(stderr, output_limit)
            return ExecuteResponse(
                language=request.language,
                profile_id=profile.id,
                stdout=stdout,
                stderr=stderr,
                exit_code=-1,
                timed_out=True,
                stdout_truncated=stdout_truncated,
                stderr_truncated=stderr_truncated,
            )
        finally:
            if script_path is not None:
                script_path.unlink(missing_ok=True)
            if local.finish(process):
                normalize_workspace(workspace, tenant_uid=request.tenant_uid)
                lease.release()
            else:
                raise HTTPException(status_code=503, detail="Execution termination is unconfirmed")

    @app.post("/execute/stream", responses={200: {"content": {"text/event-stream": {}}}})
    def execute_stream(request: ExecuteRequest) -> StreamingResponse:
        check_admission(request.run_id)
        profile = _validate_profile(request.language, request.profile_id)
        workspace = root if profile.runner_url else prepare_workspace(request)
        lease = budget.acquire(workspace, request.run_id)
        if profile.runner_url:
            return StreamingResponse(
                _forward_execute_stream(
                    profile.runner_url,
                    request,
                    profile.id,
                    check_admission,
                    admit_remote(request, profile.runner_url),
                    lease,
                ),
                media_type="text/event-stream",
            )
        if request.language == "python" and request.session_key:
            overlay = env_manager.runtime_env_overlay(request.env_id)
            return StreamingResponse(
                _stream_session_execute(
                    sessions=sessions,
                    check_admission=check_admission,
                    request=request,
                    profile_id=profile.id,
                    workspace=workspace,
                    output_limit=output_limit,
                    lease=lease,
                    overlay=overlay,
                    on_after_execute=lambda: normalize_workspace(workspace, tenant_uid=request.tenant_uid),
                ),
                media_type="text/event-stream",
            )
        r_lib_dir = env_manager.r_lib_dir(request.env_id) if request.language == "r" and request.env_id else None
        python_executable = (
            _overlay_python_executable(env_manager, request.env_id) if request.language == "python" else None
        )
        script_path: Path | None = None
        exec_identity = _resolve_tenant_identity(identity, request.tenant_uid)
        try:
            script_path = _maybe_write_temp_script(request.language, request.code, workspace, identity=exec_identity)
            command = _command_for(
                request.language,
                request.code,
                python_executable=python_executable,
                script_path=script_path,
            )
        except Exception:
            if script_path is not None:
                script_path.unlink(missing_ok=True)
            lease.release()
            raise
        return StreamingResponse(
            _stream_local_execute(
                local=local,
                request=request,
                profile_id=profile.id,
                workspace=workspace,
                command=command,
                output_limit=output_limit,
                lease=lease,
                r_lib_dir=r_lib_dir,
                cleanup_path=script_path,
                on_after_execute=lambda: normalize_workspace(workspace, tenant_uid=request.tenant_uid),
            ),
            media_type="text/event-stream",
        )

    @app.get("/envs/{env_id}/packages")
    def list_env_packages(env_id: str) -> dict[str, object]:
        try:
            return env_manager.get_packages(env_id)
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/envs/{env_id}/packages")
    def install_env_packages(env_id: str, request: InstallPackagesRequest) -> dict[str, object]:
        try:
            validated_env_id = validate_env_id(env_id)
            validated_packages = validate_packages(request.ecosystem, request.packages, source=request.source)
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        clamped_timeout = clamp_timeout_seconds(request.timeout_seconds)
        if request.ecosystem == "r":
            r_runner_url = _r_runner_url()
            if r_runner_url:
                forward_payload: dict[str, object] = {
                    "ecosystem": request.ecosystem,
                    "packages": validated_packages,
                    "source": request.source,
                    "timeout_seconds": clamped_timeout,
                }
                if request.tenant_uid is not None:
                    forward_payload["tenant_uid"] = request.tenant_uid
                return _forward_env_request(
                    r_runner_url,
                    f"/envs/{urllib_parse.quote(validated_env_id, safe='')}/packages",
                    method="POST",
                    payload=forward_payload,
                    timeout_seconds=clamped_timeout + 30,
                )
        try:
            return env_manager.install_packages(
                validated_env_id,
                ecosystem=request.ecosystem,
                packages=validated_packages,
                source=request.source,
                timeout_seconds=clamped_timeout,
                recycle_fn=sessions.recycle_env if request.ecosystem == "python" else None,
                tenant_uid=request.tenant_uid,
            )
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except EnvLockBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except EnvQuotaExceededError as exc:
            raise HTTPException(status_code=507, detail=str(exc)) from exc

    @app.post("/envs/{env_id}/packages/stream")
    def stream_install_env_packages(env_id: str, request: InstallPackagesRequest) -> StreamingResponse:
        try:
            validated_env_id = validate_env_id(env_id)
            validated_packages = validate_packages(request.ecosystem, request.packages, source=request.source)
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        clamped_timeout = clamp_timeout_seconds(request.timeout_seconds)
        sse_headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        if request.ecosystem == "r":
            r_runner_url = _r_runner_url()
            if r_runner_url:
                stream_payload: dict[str, object] = {
                    "ecosystem": request.ecosystem,
                    "packages": validated_packages,
                    "source": request.source,
                    "timeout_seconds": clamped_timeout,
                }
                if request.tenant_uid is not None:
                    stream_payload["tenant_uid"] = request.tenant_uid
                stream = _stream_forward_env_install(
                    r_runner_url,
                    f"/envs/{urllib_parse.quote(validated_env_id, safe='')}/packages/stream",
                    payload=stream_payload,
                    timeout_seconds=clamped_timeout + 30,
                )
                return StreamingResponse(stream, media_type="text/event-stream", headers=sse_headers)
        try:
            event_stream = env_manager.install_packages_stream(
                validated_env_id,
                ecosystem=request.ecosystem,
                packages=validated_packages,
                source=request.source,
                timeout_seconds=clamped_timeout,
                recycle_fn=sessions.recycle_env if request.ecosystem == "python" else None,
                tenant_uid=request.tenant_uid,
            )
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except EnvLockBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except EnvQuotaExceededError as exc:
            raise HTTPException(status_code=507, detail=str(exc)) from exc

        def _sse() -> Iterator[str]:
            for event in event_stream:
                yield _format_sse(str(event.get("type") or "install_stdout"), event)

        return StreamingResponse(_sse(), media_type="text/event-stream", headers=sse_headers)

    @app.delete("/envs/{env_id}/packages")
    def delete_env_packages(
        env_id: str,
        ecosystem: Literal["all", "python", "r"] = Query(default="all"),
    ) -> dict[str, object]:
        try:
            validated_env_id = validate_env_id(env_id)
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        r_runner_url = _r_runner_url()
        if r_runner_url and ecosystem in {"all", "r"}:
            encoded_env_id = urllib_parse.quote(validated_env_id, safe="")
            if ecosystem == "r":
                return _forward_env_request(
                    r_runner_url,
                    f"/envs/{encoded_env_id}/packages?ecosystem=r",
                    method="DELETE",
                    timeout_seconds=60,
                )
            try:
                py_result = env_manager.reset_packages(
                    validated_env_id,
                    ecosystem="python",
                    recycle_fn=sessions.recycle_env,
                )
            except EnvValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except EnvLockBusyError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            r_result = _forward_env_request(
                r_runner_url,
                f"/envs/{encoded_env_id}/packages?ecosystem=r",
                method="DELETE",
                timeout_seconds=60,
            )
            return {
                "env_id": validated_env_id,
                "ecosystem": "all",
                "cleared": bool(py_result.get("cleared")) and bool(r_result.get("cleared")),
                "workers_recycled": int(py_result.get("workers_recycled", 0))
                + int(r_result.get("workers_recycled", 0)),
            }
        try:
            return env_manager.reset_packages(
                validated_env_id,
                ecosystem=ecosystem,
                recycle_fn=sessions.recycle_env,
            )
        except EnvValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except EnvLockBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/runs/{run_id}/cancel")
    def cancel_run(run_id: str, fence: bool = Query(default=False)) -> dict[str, object]:
        if proofs:
            failures = []
            try:
                proofs.request_cancel(run_id)
            except Exception as exc:
                failures.append(exc)
            try:
                targets = proofs.targets(run_id)
            except Exception as exc:
                failures.append(exc)
                # Store unreadable: attempt current exact handles, but do not
                # pretend that these cover old persisted ownership.
                with remote_lock:
                    destinations = set(remote_targets.get(run_id, ()))
                targets = {"local": {}, **{"remote:" + url: {} for url in destinations}}
                try:
                    sessions.cancel_run(run_id)
                except Exception as session_exc:
                    failures.append(session_exc)
            if fence and not targets and not failures:
                proofs.fence_unadmitted(run_id)
                targets = proofs.targets(run_id)
            # A local admission fence says nothing about the remote fence.
            # Recheck it on retries, including after a gateway restart.
            if set(targets) == {"fence"} and not failures:
                runners = {profile.runner_url for profile in _execution_profiles() if profile.runner_url}
                replies = [_forward_cancel(str(url), run_id, fence=True) for url in runners]
                stopped = all(reply["terminated"] for reply in replies)
                if stopped:
                    budget.confirm_terminated(run_id)
                return {
                    "run_id": run_id,
                    "accepted": True,
                    "terminated": stopped,
                    "namespace_reset": any(reply["namespace_reset"] for reply in replies),
                    "cancelled": stopped,
                }
            for target, receipt in targets.items():
                if receipt.get("terminated"):
                    continue
                try:
                    if target == "local":
                        local.cancel(run_id)
                    elif target.startswith("session:"):
                        sessions.cancel_worker(run_id, target.removeprefix("session:"))
                    elif target.startswith("remote:"):
                        remote_url = target.removeprefix("remote:")
                        ack = (
                            _forward_cancel(remote_url, run_id, fence=True)
                            if fence
                            else _forward_cancel(remote_url, run_id)
                        )
                        if ack["terminated"]:
                            proofs.confirm(run_id, target, namespace_reset=ack["namespace_reset"])
                except Exception as exc:
                    failures.append(exc)
            try:
                proofs.confirm_quiescent(run_id)
            except Exception as exc:
                failures.append(exc)
            if failures:
                raise ExceptionGroup("Executor cancellation proof failed", failures)
            receipts = list(proofs.targets(run_id).values())
            ack = {
                "accepted": bool(receipts),
                "terminated": bool(receipts) and all(row["terminated"] for row in receipts),
                "namespace_reset": any(row["terminated"] and row["namespace_reset"] for row in receipts),
            }
            if ack["terminated"]:
                budget.confirm_terminated(run_id)
            return {"run_id": run_id, **ack, "cancelled": ack["terminated"]}
        replies = [sessions.cancel_run(run_id), local.cancel(run_id)]
        for runner_url in {profile.runner_url for profile in _execution_profiles() if profile.runner_url}:
            remote = (
                _forward_cancel(str(runner_url), run_id, fence=True)
                if fence
                else _forward_cancel(str(runner_url), run_id)
            )
            replies.append(remote)
        ack = _merge_cancel_ack(*replies)
        local.remember_cancel(run_id, ack)
        if ack["terminated"]:
            budget.confirm_terminated(run_id)
        return {"run_id": run_id, **ack, "cancelled": ack["terminated"]}

    return app


def _max_output_bytes(configured: int | None) -> int:
    if configured is not None:
        return max(1, int(configured))
    raw = os.environ.get("BIOMNI_EXECUTOR_MAX_OUTPUT_BYTES")
    if not raw:
        return DEFAULT_MAX_OUTPUT_BYTES
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_MAX_OUTPUT_BYTES


def _execution_environment(
    workspace: Path,
    run_id: str | None = None,
    *,
    r_lib_dir: Path | None = None,
) -> dict[str, str]:
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(workspace),
        "TMPDIR": str(workspace),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
        "BIOMNI_EXECUTION_WORKSPACE": str(workspace),
        "MPLBACKEND": os.environ.get("MPLBACKEND", "Agg"),
        "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS", "1"),
        "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS", "1"),
        "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS", "1"),
        "NUMEXPR_NUM_THREADS": os.environ.get("NUMEXPR_NUM_THREADS", "1"),
        "VECLIB_MAXIMUM_THREADS": os.environ.get("VECLIB_MAXIMUM_THREADS", "1"),
    }
    python_path = os.environ.get("PYTHONPATH") or str(Path(__file__).resolve().parents[3])
    if python_path:
        env["PYTHONPATH"] = python_path
    if run_id:
        env["BIOMNI_RUN_ID"] = run_id
    if r_lib_dir is not None:
        env["R_LIBS_USER"] = str(r_lib_dir)
    # Optional public-science provider configuration is administrator-owned.
    # It is copied only when explicitly set; user code never supplies it.
    for key in (
        "BIOMNI_TOOLUNIVERSE_ENABLED",
        "BIOMNI_TOOLUNIVERSE_COMMAND",
        "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS",
        "BIOMNI_MCP_SERVERS",
        "BIOMNI_MCP_CONFIG_PATH",
    ):
        value = os.environ.get(key)
        if value:
            env[key] = value
    if os.environ.get("BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS", "").strip().lower() in {"1", "true", "yes", "on"}:
        egress_proxy_url = os.environ.get("BIOMNI_EGRESS_PROXY_URL", "").strip()
        http_proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or egress_proxy_url
        https_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or egress_proxy_url
        no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or _DEFAULT_NO_PROXY
        if http_proxy:
            env["HTTP_PROXY"] = http_proxy
            env["http_proxy"] = http_proxy
        if https_proxy:
            env["HTTPS_PROXY"] = https_proxy
            env["https_proxy"] = https_proxy
        if http_proxy or https_proxy:
            env["NO_PROXY"] = no_proxy
            env["no_proxy"] = no_proxy
    return env


def _language_environments() -> list[LanguageEnvironment]:
    bash = shutil.which("bash")
    rscript = shutil.which("Rscript")
    return [
        LanguageEnvironment(id="python", available=True, command=sys.executable),
        LanguageEnvironment(id="bash", available=bash is not None, command=bash),
        LanguageEnvironment(id="r", available=rscript is not None, command=rscript),
    ]


def _execution_profiles():
    return build_execution_profiles(which=shutil.which)


def _r_runner_url() -> str | None:
    return next(
        (profile.runner_url for profile in _execution_profiles() if profile.id == "r-base" and profile.runner_url),
        None,
    )


def _overlay_python_executable(env_manager: ProjectEnvManager, env_id: str | None) -> str | None:
    if env_id is None:
        return None
    candidate = env_manager.python_venv_dir(env_id) / "bin" / "python"
    return str(candidate) if candidate.is_file() else None


def _forward_env_request(
    runner_url: str,
    path: str,
    *,
    method: str,
    timeout_seconds: int,
    payload: dict[str, object] | None = None,
) -> dict[str, object]:
    data = json_module.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    http_request = urllib_request.Request(
        f"{runner_url.rstrip('/')}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with _direct_urlopen(http_request, timeout=timeout_seconds) as response:  # nosec: internal runner URL configured by deployer
            return json_module.loads(response.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        if exc.code in {409, 422, 507}:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json_module.loads(raw).get("detail", raw)
            except (TypeError, ValueError):
                detail = raw or exc.reason
            raise HTTPException(status_code=exc.code, detail=detail) from exc
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc


def _validate_profile(language: str, profile_id: str | None):
    requested_profile_id = profile_id or default_profile_id_for_language(language)
    profiles = {profile.id: profile for profile in _execution_profiles()}
    profile = profiles.get(requested_profile_id)
    if profile is None:
        raise HTTPException(status_code=400, detail="Unknown executor profile")
    if profile.language != language:
        raise HTTPException(status_code=400, detail="Executor profile language mismatch")
    if not profile.available:
        raise HTTPException(status_code=400, detail="Executor profile is unavailable")
    return profile


# Standalone runners ship without omics_assistant.agent. Keep these wire checks
# aligned with execution_receipts via the shared proxy/client test cases.
def _unverified_stop(source: dict) -> bool:
    return (
        source.get("unverified_run_id", False) is not False
        or source.get("execution_uncertain", False) is not False
        or source.get("terminated", True) is not True
        or source.get("error_code")
        in ("executor_stream_incomplete", "executor_run_unresolved", "executor_execution_failed")
        or source.get("reason") == "missing_terminal"
        or any(source.get(key) == "execution_uncertain" for key in ("status", "run_status", "terminal_status"))
    )


def _runner_evidence(body: dict, request: ExecuteRequest, profile_id: str, *, stream: bool) -> dict:
    if not isinstance(body, dict) or not isinstance(body.get("metadata", {}), dict):
        raise ValueError("Invalid runner response")
    metadata = body.get("metadata", {})
    expected = {
        "run_id": request.run_id,
        "session_id": request.session_key,
        "session_key": request.session_key,
        "language": request.language,
        "profile_id": profile_id,
    }
    result = dict(metadata if stream else body)
    for source in (body, metadata):
        if not stream and source.get("type", "execution_completed") != "execution_completed":
            raise ValueError("Invalid runner response type")
        if _unverified_stop(source) or any(source.get(k, value) != value for k, value in expected.items()):
            raise ValueError("Unverified runner receipt")
        for key in ("ok", "timed_out", "cancelled", "namespace_reset", "stdout_truncated", "stderr_truncated"):
            if key in source and type(source[key]) is not bool:
                raise ValueError(f"Invalid runner {key}")
        if "exit_code" in source and type(source["exit_code"]) is not int:
            raise ValueError("Invalid runner exit_code")
        if (
            source.get("ok") is False
            or any(source.get(k) for k in ("error_code", "error", "error_summary"))
            or any(source.get(k, False) is not False for k in ("failed", "rejected", "interrupted"))
            or any(
                source.get(k) in ("failed", "rejected", "interrupted", "cancelled", "timed_out", "error")
                for k in ("status", "run_status", "terminal_status")
            )
        ):
            result["ok"] = False
    other = body if stream else metadata
    for key in ("exit_code", "timed_out", "cancelled", "namespace_reset", "status_code", "http_status", "error_code"):
        if key in other:
            if key in result and other[key] != result[key]:
                raise ValueError(f"Conflicting runner {key}")
            result[key] = other[key]
    return result


def _runner_detail(error: urllib_error.HTTPError):
    raw = error.read().decode("utf-8", errors="replace")
    try:
        body = json_module.loads(raw)
    except ValueError:
        return raw or error.reason
    return body.get("detail", raw) if isinstance(body, dict) else raw


def _forward_execute(
    runner_url: str,
    request: ExecuteRequest,
    profile_id: str,
    check_admission: Callable[[str | None], None],
    admit: Callable[[], None] | None = None,
) -> ExecuteResponse:
    payload = request.model_dump()
    payload["profile_id"] = profile_id
    data = json_module.dumps(payload).encode("utf-8")
    http_request = urllib_request.Request(
        f"{runner_url.rstrip('/')}/execute",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    check_admission(request.run_id)
    if admit:
        admit()
    try:
        with _direct_urlopen(http_request, timeout=request.timeout_seconds + 5) as response:  # nosec: internal runner URL configured by deployer
            body = json_module.loads(response.read().decode("utf-8"))
        result = _runner_evidence(body, request, profile_id, stream=False)
        if "exit_code" not in body:
            raise ValueError("Missing runner exit_code")
        return ExecuteResponse.model_validate(
            {"language": request.language, "profile_id": profile_id, "stdout": "", "stderr": "", **result},
            strict=True,
        )
    except urllib_error.HTTPError as exc:
        if exc.code in {400, 403, 409, 422}:
            raise HTTPException(status_code=exc.code, detail=_runner_detail(exc)) from exc
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc


def _stream_forward_env_install(
    runner_url: str,
    path: str,
    *,
    payload: dict[str, object],
    timeout_seconds: int,
) -> Iterator[str]:
    data = json_module.dumps(payload).encode("utf-8")
    http_request = urllib_request.Request(
        f"{runner_url.rstrip('/')}{path}",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    try:
        response = _direct_urlopen(http_request, timeout=timeout_seconds)  # nosec: internal runner URL configured by deployer
    except urllib_error.HTTPError as exc:
        if exc.code in {409, 422, 507}:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json_module.loads(raw).get("detail", raw)
            except (TypeError, ValueError):
                detail = raw or exc.reason
            raise HTTPException(status_code=exc.code, detail=detail) from exc
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc

    def _relay() -> Iterator[str]:
        try:
            for raw_line in response:
                yield raw_line.decode("utf-8", errors="replace")
        finally:
            response.close()

    return _relay()


def _forward_cancel(runner_url: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
    suffix = "?fence=true" if fence else ""
    request = urllib_request.Request(
        f"{runner_url.rstrip('/')}/runs/{run_id}/cancel{suffix}",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    # An invalid reply cannot act as an explicit registry miss when merged
    # with a confirmed local stop.
    invalid = {**_cancel_ack(), "execution_uncertain": True}
    try:
        with _direct_urlopen(request, timeout=5) as response:  # nosec: internal runner URL
            body = json_module.loads(response.read().decode("utf-8"))
    except ValueError:
        return invalid
    except Exception:
        return _cancel_ack()
    if not isinstance(body, dict) or body.get("run_id") != run_id:
        return invalid
    if any(type(body.get(field)) is not bool for field in ("accepted", "terminated")):
        return invalid
    ack = _cancel_ack(body)
    if body["accepted"] != ack["accepted"] or body["terminated"] != ack["terminated"]:
        return invalid
    return ack


def _cancel_ack(data: dict[str, object] | None = None) -> dict[str, bool]:
    empty = {"accepted": False, "terminated": False, "namespace_reset": False}
    if not isinstance(data, dict):
        return empty
    ack = {field: data.get(field, False) for field in empty}
    if any(type(value) is not bool for value in ack.values()) or (ack["terminated"] and not ack["accepted"]):
        return empty
    for source in (data, data.get("metadata", {})):
        if not isinstance(source, dict):
            return empty
        for key in ("run_id", "session_id"):
            if key in source and (not isinstance(source[key], str) or source[key] != data.get(key)):
                return empty
        for key, value in {**ack, "cancelled": ack["terminated"]}.items():
            if source.get(key, value) is not value:
                return empty
        if source.get("unverified_run_id", False) is not False or (
            ack["terminated"] and (_unverified_stop(source) or source.get("ok", True) is not True)
        ):
            return empty
    return ack


def _merge_cancel_ack(*acks: dict[str, bool]) -> dict[str, bool]:
    normalized = [_cancel_ack(ack) for ack in acks]
    accepted = [ack for ack in normalized if ack["accepted"]]
    return {
        "accepted": bool(accepted),
        "terminated": bool(accepted)
        and all(ack["terminated"] for ack in accepted)
        and all(ack.get("execution_uncertain", False) is False for ack in acks),
        "namespace_reset": any(ack["namespace_reset"] for ack in accepted),
    }


def _forward_execute_stream(
    runner_url: str,
    request: ExecuteRequest,
    profile_id: str,
    check_admission: Callable[[str | None], None],
    admit: Callable[[], None] | None = None,
    lease: ExecutionLease | None = None,
) -> Iterator[str]:
    try:
        check_admission(request.run_id)
    except HTTPException as exc:
        if lease:
            lease.release()
        yield _stream_rejection(request, profile_id, exc)
        return
    payload = request.model_dump()
    payload["profile_id"] = profile_id
    data = json_module.dumps(payload).encode("utf-8")
    stream_request = urllib_request.Request(
        f"{runner_url.rstrip('/')}/execute/stream",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    try:
        if admit:
            admit()
    except HTTPException as exc:
        if lease:
            lease.release()
        yield _stream_rejection(request, profile_id, exc)
        return
    received = False
    try:
        with _direct_urlopen(stream_request, timeout=request.timeout_seconds + 5) as response:  # nosec: internal runner URL configured by deployer
            pending = b""
            terminal = None
            for chunk in response:
                pending = (pending + chunk).replace(b"\r\n", b"\n")
                while b"\n\n" in pending:
                    block, pending = pending.split(b"\n\n", 1)
                    event = block.decode("utf-8")
                    if all(not line or line.startswith(":") for line in event.splitlines()):
                        continue
                    if terminal is not None:
                        raise ValueError("Runner event after terminal receipt")
                    frame, confirmed = _runner_frame(event, request, profile_id, received)
                    received = True
                    if confirmed:
                        terminal = frame
                    else:
                        yield frame
            if pending.strip() or terminal is None:
                raise ValueError("Incomplete runner stream")
        # Validate EOF before committing a terminal frame. A close immediately
        # after its delivery must not strand the execution slot.
        if lease:
            lease.release()
        yield terminal
        return
    except urllib_error.HTTPError as exc:
        if not received and exc.code in {400, 403, 409, 422}:
            if lease:
                lease.release()
            yield _stream_rejection(
                request, profile_id, HTTPException(status_code=exc.code, detail=_runner_detail(exc))
            )
            return
    except Exception:
        # A transport or protocol failure cannot prove that remote execution stopped.
        pass
    yield _format_sse(
        "error",
        {
            "type": "error",
            "content": "Executor profile runner unavailable.",
            "metadata": {
                **_base_execution_metadata(request, profile_id),
                "error_code": "executor_profile_runner_unavailable",
                "execution_uncertain": True,
                "retryable": False,
            },
        },
    )


def _stream_local_execute(
    *,
    local: _LocalExecutions,
    request: ExecuteRequest,
    profile_id: str,
    workspace: Path,
    command: list[str],
    output_limit: int,
    lease: ExecutionLease | None = None,
    r_lib_dir: Path | None = None,
    cleanup_path: Path | None = None,
    on_after_execute: Callable[[], None] | None = None,
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    try:
        process = local.spawn(request, command, workspace, r_lib_dir=r_lib_dir)
    except HTTPException as exc:
        if cleanup_path is not None:
            cleanup_path.unlink(missing_ok=True)
        if lease:
            lease.release()
        yield _stream_rejection(request, profile_id, exc)
        return
    except Exception:
        if cleanup_path is not None:
            cleanup_path.unlink(missing_ok=True)
        if lease:
            lease.release()
        raise
    normalized = False
    try:
        started_mono = time.monotonic()
        yield _format_sse(
            "execution_started",
            {"type": "execution_started", "content": request.code, "metadata": metadata},
        )
        events: queue.Queue[tuple[float, str, str | None]] = queue.Queue()
        stdout_bytes = 0
        stderr_bytes = 0
        stdout_truncated = False
        stderr_truncated = False

        def pump(stream, stream_name: str) -> None:
            try:
                for line in iter(stream.readline, ""):
                    events.put((time.monotonic(), stream_name, line))
            finally:
                events.put((time.monotonic(), f"{stream_name}_done", None))
                stream.close()

        threads = [
            threading.Thread(target=pump, args=(process.stdout, "stdout"), daemon=True),
            threading.Thread(target=pump, args=(process.stderr, "stderr"), daemon=True),
        ]
        for thread in threads:
            thread.start()

        done_streams: set[str] = set()
        timed_out = False
        timeout_message_emitted = False
        deadline = time.monotonic() + request.timeout_seconds
        while len(done_streams) < 2:
            remaining = deadline - time.monotonic()
            # A dead leader can leave pipe-holding descendants; clean the
            # exact group rather than wait forever for their inherited stdio.
            if process.poll() is not None:
                local.finish(process)
            if remaining <= 0 and not timed_out:
                timed_out = True
                if not local.finish(process):
                    raise RuntimeError("Execution termination is unconfirmed")
                if not timeout_message_emitted:
                    timeout_message_emitted = True
                    timeout_content = f"Execution timed out after {request.timeout_seconds} second(s).\n"
                    timeout_content, stderr_bytes, stderr_truncated = _truncate_stream_chunk(
                        timeout_content, stderr_bytes, output_limit
                    )
                    if timeout_content:
                        yield _format_sse(
                            "execution_stderr",
                            {"type": "execution_stderr", "content": timeout_content, "metadata": {"stream": "stderr"}},
                        )
            try:
                _, stream_name, content = events.get(timeout=0.05)
            except queue.Empty:
                continue
            if stream_name.endswith("_done"):
                done_streams.add(stream_name.removesuffix("_done"))
                continue
            if not content:
                continue
            if stream_name == "stdout":
                if stdout_truncated:
                    continue
                content, stdout_bytes, stdout_truncated = _truncate_stream_chunk(content, stdout_bytes, output_limit)
            else:
                if stderr_truncated:
                    continue
                content, stderr_bytes, stderr_truncated = _truncate_stream_chunk(content, stderr_bytes, output_limit)
            if not content:
                continue
            yield _format_sse(
                f"execution_{stream_name}",
                {"type": f"execution_{stream_name}", "content": content, "metadata": {"stream": stream_name}},
            )
        if not local.finish(process):
            raise RuntimeError("Execution termination is unconfirmed")

        for thread in threads:
            thread.join(timeout=0.2)
        if on_after_execute is not None:
            on_after_execute()
            normalized = True
        exit_code = -1 if timed_out else int(process.wait(timeout=0.1))
        cancelled = local.was_cancelled(request.run_id)
        duration_ms = max(0, int(round((time.monotonic() - started_mono) * 1000)))
        yield _format_sse(
            "execution_completed",
            {
                "type": "execution_completed",
                "metadata": {
                    **metadata,
                    "exit_code": exit_code,
                    "timed_out": timed_out,
                    "ok": exit_code == 0 and not timed_out and not cancelled,
                    "duration_ms": duration_ms,
                    "stdout_truncated": stdout_truncated,
                    "stderr_truncated": stderr_truncated,
                    "cancelled": cancelled,
                    "namespace_reset": False,
                },
            },
        )
    finally:
        if cleanup_path is not None:
            cleanup_path.unlink(missing_ok=True)
        # Also covers GeneratorExit immediately after the first stream chunk.
        if local.finish(process):
            if not normalized and on_after_execute is not None:
                on_after_execute()
            if lease:
                lease.release()
        else:
            raise RuntimeError("Execution termination is unconfirmed")


def _stream_session_execute(
    *,
    sessions: SessionRegistry,
    check_admission: Callable[[str | None], None],
    request: ExecuteRequest,
    profile_id: str,
    workspace: Path,
    output_limit: int,
    lease: ExecutionLease | None = None,
    overlay: dict[str, object] | None = None,
    on_after_execute: Callable[[], None] | None = None,
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    try:
        check_admission(request.run_id)
    except HTTPException as exc:
        if lease:
            lease.release()
        yield _stream_rejection(request, profile_id, exc)
        return
    started = False
    execution_finished = False
    emitted_stdout = False
    emitted_stderr = False
    started_mono = time.monotonic()
    steps = sessions.execute_steps(
        request.session_key or "",
        request.code,
        workspace,
        request.timeout_seconds,
        output_limit,
        _truncate_output,
        run_id=request.run_id,
        env_id=request.env_id,
        env_generation=int(overlay["python_generation"]) if overlay else 0,
        overlay_venv=str(overlay["python_venv"]) if overlay and overlay.get("python_venv") else None,
        overlay_site_packages=(
            str(overlay["python_site_packages"]) if overlay and overlay.get("python_site_packages") else None
        ),
        tenant_uid=request.tenant_uid,
    )
    try:
        try:
            first = next(steps)
        except StopIteration as stopped:
            result = stopped.value
        else:
            started = True
            started_mono = time.monotonic()
            yield _format_sse(
                "execution_started",
                {"type": "execution_started", "content": request.code, "metadata": metadata},
            )
            if first is not None:
                stream_name, content = first
                if content:
                    if stream_name == "stdout":
                        emitted_stdout = True
                    else:
                        emitted_stderr = True
                    yield _format_sse(
                        f"execution_{stream_name}",
                        {
                            "type": f"execution_{stream_name}",
                            "content": content,
                            "metadata": {"stream": stream_name, **metadata},
                        },
                    )
            try:
                while True:
                    event = next(steps)
                    if event is None:
                        continue
                    stream_name, content = event
                    if not content:
                        continue
                    if stream_name == "stdout":
                        emitted_stdout = True
                    else:
                        emitted_stderr = True
                    yield _format_sse(
                        f"execution_{stream_name}",
                        {
                            "type": f"execution_{stream_name}",
                            "content": content,
                            "metadata": {"stream": stream_name, **metadata},
                        },
                    )
            except StopIteration as stopped:
                result = stopped.value
        execution_finished = True
    except HTTPException as exc:
        if "termination is unconfirmed" not in str(exc.detail).lower():
            if lease:
                lease.release()
        yield _stream_rejection(request, profile_id, exc, started=started)
        return
    finally:
        steps.close()
        if started and not execution_finished and lease and request.run_id:
            # Generator close requests exact session cancellation. Release only
            # when this stream owned the run and the registry can return its
            # confirmed termination receipt. A duplicate run never owns it.
            if sessions.cancel_run(request.run_id)["terminated"]:
                lease.release()
        if (started or execution_finished) and on_after_execute is not None:
            on_after_execute()
    if lease:
        lease.release()
    if not emitted_stdout and result.get("stdout"):
        yield _format_sse(
            "execution_stdout",
            {
                "type": "execution_stdout",
                "content": result["stdout"],
                "metadata": {"stream": "stdout", **metadata},
            },
        )
    if not emitted_stderr and result.get("stderr"):
        yield _format_sse(
            "execution_stderr",
            {
                "type": "execution_stderr",
                "content": result["stderr"],
                "metadata": {"stream": "stderr", **metadata},
            },
        )
    duration_ms = max(0, int(round((time.monotonic() - started_mono) * 1000)))
    yield _format_sse(
        "execution_completed",
        {
            "type": "execution_completed",
            "metadata": {
                **metadata,
                "exit_code": result["exit_code"],
                "timed_out": result["timed_out"],
                "ok": result["exit_code"] == 0 and not result["timed_out"] and not result.get("cancelled", False),
                "duration_ms": duration_ms,
                "stdout_truncated": result["stdout_truncated"],
                "stderr_truncated": result["stderr_truncated"],
                "cancelled": result.get("cancelled", False),
                "namespace_reset": result.get("namespace_reset", False),
                "reset_reason": result.get("reset_reason"),
            },
        },
    )


def _stream_rejection(
    request: ExecuteRequest,
    profile_id: str,
    error: HTTPException,
    *,
    started: bool = False,
) -> str:
    # Headers may already be committed. Report rejection as an error, never
    # pretend code started or manufacture a terminal execution acknowledgement.
    return _format_sse(
        "error",
        {
            "type": "error",
            "content": str(error.detail),
            "metadata": {
                **_base_execution_metadata(request, profile_id),
                "error_code": "executor_execution_failed" if started else "executor_execution_rejected",
                "status_code": error.status_code,
                "retryable": False,
            },
        },
    )


def _runner_frame(event: str, request: ExecuteRequest, profile_id: str, received: bool) -> tuple[str, bool]:
    lines = event.split("\n")
    names = [line[6:].strip() for line in lines if line.startswith("event:")]
    data = [line[5:].lstrip() for line in lines if line.startswith("data:")]
    payload = json_module.loads("\n".join(data))
    if len(names) != 1 or not isinstance(payload, dict) or payload.get("type", names[0]) != names[0]:
        raise ValueError("Invalid runner event")
    kind = names[0]
    metadata = _runner_evidence(payload, request, profile_id, stream=True)
    if kind in ("execution_started", "execution_stdout", "execution_stderr"):
        return event + "\n\n", False
    original = payload.get("metadata", {})
    if payload.get("type") != kind or original.get("run_id") != request.run_id:
        raise ValueError("Unbound runner terminal")
    if kind == "execution_completed":
        if not all(key in original for key in ("exit_code", "timed_out", "cancelled")):
            raise ValueError("Incomplete runner completion")
        if metadata["exit_code"] != 0 or metadata["timed_out"] or metadata["cancelled"]:
            metadata["ok"] = False
        if metadata != original:
            return _format_sse(kind, {**payload, "metadata": metadata}), True
    elif kind == "error" and not received and original.get("error_code") == "executor_execution_rejected":
        for key in ("status_code", "http_status"):
            if key in metadata and (type(metadata[key]) is not int or metadata[key] not in (400, 403, 409, 422)):
                raise ValueError("Invalid runner rejection")
    else:
        raise ValueError("Unconfirmed runner event")
    return event + "\n\n", True


def _base_execution_metadata(request: ExecuteRequest, profile_id: str) -> dict[str, object]:
    return {
        "language": request.language,
        "profile_id": profile_id,
        "workspace_path": request.workspace_path,
        "timeout_seconds": request.timeout_seconds,
        "run_id": request.run_id,
        "code_sha256": hashlib.sha256(request.code.encode("utf-8")).hexdigest(),
        "environment": _execution_environment_label(request.language),
    }


def _execution_environment_label(language: str) -> str:
    if language == "python":
        return f"Python {sys.version.split()[0]}"
    if language == "bash":
        return shutil.which("bash") or "bash unavailable"
    return shutil.which("Rscript") or "Rscript unavailable"


def _format_sse(event_type: str, payload: dict[str, object]) -> str:
    return f"event: {event_type}\ndata: {json_module.dumps(payload, ensure_ascii=False)}\n\n"


def _truncate_stream_chunk(chunk: str, emitted_bytes: int, max_bytes: int) -> tuple[str, int, bool]:
    encoded = chunk.encode("utf-8")
    remaining = max_bytes - emitted_bytes
    if remaining <= 0:
        return "", emitted_bytes, True
    if len(encoded) <= remaining:
        return chunk, emitted_bytes + len(encoded), False
    partial = encoded[:remaining].decode("utf-8", errors="ignore")
    return partial + TRUNCATION_MARKER, max_bytes, True


def _truncate_output(output: str, max_bytes: int) -> tuple[str, bool]:
    payload = output.encode("utf-8")
    if len(payload) <= max_bytes:
        return output, False
    truncated = payload[:max_bytes].decode("utf-8", errors="ignore")
    return truncated + TRUNCATION_MARKER, True


def _terminate_process(process: subprocess.Popen) -> bool:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process.poll() is None:
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=1)
    deadline = time.monotonic() + 1
    while True:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return True
        if time.monotonic() >= deadline:
            return False
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return True
        time.sleep(0.01)


def _normalize_workspace_shared_group(
    workspace: Path,
    *,
    tenant_uid: int,
    shared_gid: int = _WORKSPACE_SHARED_GID,
    max_depth: int = _MAX_NORMALIZE_DEPTH,
) -> None:
    """Normalize tenant-owned files and nested directories inside workspace to shared_gid.

    Uses dir_fd + O_NOFOLLOW + fchown/fchmod so symlinks are never followed and
    symlink-swap TOCTOU races cannot escape the workspace. Only entries owned by
    ``tenant_uid`` are modified so files created by fusion-api or other UIDs
    remain untouched.
    """
    try:
        root_fd = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        root_stat = os.fstat(root_fd)
        if not stat.S_ISDIR(root_stat.st_mode):
            return
        root_dev = root_stat.st_dev
        if root_stat.st_uid == tenant_uid:
            desired_root_mode = (stat.S_IMODE(root_stat.st_mode) & 0o0700) | 0o2070
            need_chown = root_stat.st_gid != shared_gid
            try:
                if need_chown:
                    os.fchown(root_fd, -1, shared_gid)
                if need_chown or stat.S_IMODE(root_stat.st_mode) != desired_root_mode:
                    os.fchmod(root_fd, desired_root_mode)
            except OSError:
                pass

        def _walk_dir(dir_fd: int, depth: int) -> None:
            if depth >= max_depth:
                return
            try:
                names = os.listdir(dir_fd)
            except OSError:
                return
            for name in names:
                try:
                    entry_stat = os.lstat(name, dir_fd=dir_fd)
                except OSError:
                    continue
                mode = entry_stat.st_mode
                if stat.S_ISLNK(mode):
                    continue
                if stat.S_ISDIR(mode):
                    if (
                        depth == 0
                        and name == ".artifacts"
                        and entry_stat.st_uid == shared_gid
                        and entry_stat.st_gid == shared_gid
                    ):
                        continue
                    try:
                        child_fd = os.open(
                            name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=dir_fd,
                        )
                    except OSError:
                        continue
                    try:
                        child_stat = os.fstat(child_fd)
                        if not stat.S_ISDIR(child_stat.st_mode) or child_stat.st_dev != root_dev:
                            continue
                        if child_stat.st_uid == tenant_uid:
                            desired_dir_mode = (stat.S_IMODE(child_stat.st_mode) & 0o0700) | 0o2070
                            need_chown = child_stat.st_gid != shared_gid
                            if need_chown:
                                os.fchown(child_fd, -1, shared_gid)
                            if need_chown or stat.S_IMODE(child_stat.st_mode) != desired_dir_mode:
                                os.fchmod(child_fd, desired_dir_mode)
                        _walk_dir(child_fd, depth + 1)
                    except OSError:
                        continue
                    finally:
                        os.close(child_fd)
                elif stat.S_ISREG(mode):
                    if entry_stat.st_uid != tenant_uid:
                        continue
                    desired_file_mode = (stat.S_IMODE(mode) & 0o0770) | stat.S_IRGRP | stat.S_IWGRP
                    if mode & stat.S_IXUSR:
                        desired_file_mode |= stat.S_IXGRP
                    if entry_stat.st_gid == shared_gid and stat.S_IMODE(mode) == desired_file_mode:
                        continue
                    try:
                        file_fd = os.open(
                            name,
                            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                            dir_fd=dir_fd,
                        )
                    except OSError:
                        continue
                    try:
                        file_stat = os.fstat(file_fd)
                        if (
                            not stat.S_ISREG(file_stat.st_mode)
                            or file_stat.st_dev != root_dev
                            or file_stat.st_uid != tenant_uid
                        ):
                            continue
                        desired_mode = (stat.S_IMODE(file_stat.st_mode) & 0o0770) | stat.S_IRGRP | stat.S_IWGRP
                        if file_stat.st_mode & stat.S_IXUSR:
                            desired_mode |= stat.S_IXGRP
                        need_chown = file_stat.st_gid != shared_gid
                        if need_chown:
                            os.fchown(file_fd, -1, shared_gid)
                        if need_chown or stat.S_IMODE(file_stat.st_mode) != desired_mode:
                            os.fchmod(file_fd, desired_mode)
                    except OSError:
                        continue
                    finally:
                        os.close(file_fd)

        _walk_dir(root_fd, 0)
    finally:
        os.close(root_fd)


def _prepare_tenant_retry(root: Path, relative: Path, request: ExecuteRequest, uid: int) -> None:
    """A retry can be the first execution in a Fusion-owned 0750 session."""
    match relative.parts:
        case ("users", user, "projects", project, "sessions", session, ".scratch", attempt):
            identifiers = (user, project, session, request.run_id or "")
            if (
                session != request.session_key
                or attempt != f"retry-{request.run_id}"
                or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value) for value in identifiers)
            ):
                raise HTTPException(status_code=400, detail="Invalid retry workspace")
        case _:
            raise HTTPException(status_code=400, detail="Invalid retry workspace")

    # Standalone executor images omit omics_assistant.agent. Match tenant_uid_for_user
    # even before any directory has been assigned to a tenant.
    expected_uid = _DEFAULT_SINGLE_USER_UID
    if user != "user-local-dev":
        digest = hashlib.sha256(user.encode()).digest()
        expected_uid = _TENANT_UID_MIN + int.from_bytes(digest[:4], "big") % (_TENANT_UID_MAX - _TENANT_UID_MIN + 1)
    if uid != expected_uid:
        raise HTTPException(status_code=403, detail="Workspace is owned by a different tenant")

    # Pin the entire chain and validate all owners before changing any directory.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:

        def open_dir(name: str | Path, parent: int | None = None) -> int:
            fd = os.open(name, flags, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        try:
            fd = open_dir(root)
            for name in relative.parts[:-3]:
                fd = open_dir(name, fd)
                owner = os.fstat(fd).st_uid
                if _TENANT_UID_MIN <= owner <= _TENANT_UID_MAX and owner != uid:
                    raise HTTPException(status_code=403, detail="Workspace is owned by a different tenant")
            directories = []
            for name in relative.parts[-3:]:
                fd = open_dir(name, fd)
                directories.append(fd)
            for name in ("results", ".scratch"):
                try:
                    directories.append(open_dir(name, fd))
                except FileNotFoundError:
                    continue
        except OSError:
            raise HTTPException(status_code=400, detail="Unsafe retry workspace") from None
        metadata = {directory: os.fstat(directory) for directory in directories}
        if any(info.st_uid not in (_DEFAULT_SINGLE_USER_UID, uid) for info in metadata.values()):
            raise HTTPException(status_code=403, detail="Workspace is owned by a different tenant")
        for directory, info in metadata.items():
            change_owner = (info.st_uid, info.st_gid) != (uid, _WORKSPACE_SHARED_GID)
            if change_owner:
                os.fchown(directory, uid, _WORKSPACE_SHARED_GID)
            if change_owner or stat.S_IMODE(info.st_mode) != 0o2770:
                os.fchmod(directory, 0o2770)


def _safe_workspace_path(root: Path, workspace_path: str) -> Path:
    try:
        candidate = Path(workspace_path).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        workspace = candidate.resolve()
        workspace.relative_to(root)
        if candidate != workspace and (".scratch" in candidate.parts or ".scratch" in workspace.parts):
            raise ValueError("Retry workspace must be canonical")
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(status_code=400, detail="Unsafe workspace path") from None
    if workspace == root:
        raise HTTPException(status_code=400, detail="Unsafe workspace path")
    if not workspace.is_dir():
        raise HTTPException(status_code=400, detail="Workspace path does not exist")
    return workspace


def _maybe_write_temp_script(
    language: str,
    code: str,
    workspace: Path,
    *,
    identity: tuple[int, int] | None = None,
) -> Path | None:
    if len(code.encode("utf-8")) <= _LARGE_CODE_ARG_THRESHOLD:
        return None
    suffix_map = {"python": ".py", "bash": ".sh", "r": ".R"}
    suffix = suffix_map.get(language)
    if suffix is None:
        return None
    if language == "r" and shutil.which("Rscript") is None:
        return None
    fd, raw_path = tempfile.mkstemp(prefix=".biomni-exec-", suffix=suffix, dir=workspace)
    script_path = Path(raw_path)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(code)
        os.chmod(script_path, 0o600)
        if identity is not None:
            os.chown(script_path, *identity)
    except BaseException:
        script_path.unlink(missing_ok=True)
        raise
    return script_path


def _command_for(
    language: str,
    code: str,
    *,
    python_executable: str | None = None,
    script_path: Path | None = None,
) -> list[str]:
    if language == "python":
        executable = python_executable or sys.executable
        return [executable, str(script_path)] if script_path is not None else [executable, "-c", code]
    if language == "bash":
        return ["bash", "-l", str(script_path)] if script_path is not None else ["bash", "-lc", code]
    if language == "r":
        rscript = shutil.which("Rscript")
        if rscript is None:
            return ["bash", "-lc", "echo Rscript not found >&2; exit 127"]
        return [rscript, str(script_path)] if script_path is not None else [rscript, "-e", code]
    raise HTTPException(status_code=422, detail="Unsupported language")


app = create_app()
