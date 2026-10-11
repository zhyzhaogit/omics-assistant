from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json as json_module
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib import request as urllib_request

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.executor.app.profiles import build_execution_profiles, default_profile_id_for_language
from services.executor.app.sessions import SessionRegistry

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator


class ExecuteRequest(BaseModel):
    language: Literal["python", "bash", "r"]
    profile_id: str | None = None
    code: str = Field(min_length=1)
    workspace_path: str = Field(min_length=1)
    timeout_seconds: int = Field(default=60, ge=1, le=3600)
    session_key: str | None = Field(default=None, min_length=1)
    run_id: str | None = Field(default=None, min_length=1)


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


class LanguageEnvironment(BaseModel):
    id: Literal["python", "bash", "r"]
    available: bool
    command: str | None = None


class EnvironmentsResponse(BaseModel):
    languages: list[LanguageEnvironment]
    max_output_bytes: int


DEFAULT_MAX_OUTPUT_BYTES = 1_000_000
TRUNCATION_MARKER = "\n[truncated]\n"
_r_packages_cache: dict[str, list[str]] = {}
MAX_CANCEL_OUTCOMES = 256


class _LocalExecutions:
    """Own process creation and exact cancellation proof for one app."""

    def __init__(self) -> None:
        self.processes: dict[subprocess.Popen, str | None] = {}
        self.cancel_requested: set[str] = set()
        self.cancel_outcomes: OrderedDict[str, dict[str, bool]] = OrderedDict()
        self.lock = threading.RLock()
        self.closed = False

    def check_admission(self, run_id: str | None) -> None:
        with self.lock:
            if self.closed:
                raise HTTPException(status_code=503, detail="Executor is shut down")
            if run_id and (run_id in self.cancel_requested or run_id in self.cancel_outcomes):
                raise HTTPException(status_code=409, detail="Run was cancelled")

    def spawn(self, request: ExecuteRequest, command: list[str], workspace: Path) -> subprocess.Popen:
        # Admission, spawn, and publication share the shutdown snapshot lock.
        with self.lock:
            self.check_admission(request.run_id)
            if request.run_id and request.run_id in self.processes.values():
                raise HTTPException(status_code=409, detail="Run is already executing")
            process = subprocess.Popen(  # nosec: internal workspace-scoped code execution service
                command, cwd=workspace, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1, env=_execution_environment(workspace), start_new_session=True,
            )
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
            if not _terminate_process(process):
                return False
            run_id = self.processes.pop(process)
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
            for process in list(self.processes):
                self.finish(process)
            if self.processes:
                raise RuntimeError("Executor shutdown could not confirm process-group termination")


def create_app(*, workspace_root: str | None = None, max_output_bytes: int | None = None) -> FastAPI:
    local = _LocalExecutions()
    sessions = SessionRegistry()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            # Blocking process joins must not hold up the ASGI event loop.
            try:
                await asyncio.to_thread(local.shutdown)
            finally:
                await asyncio.to_thread(sessions.shutdown)

    app = FastAPI(title="Biomni Executor", version="0.1.0", lifespan=lifespan)
    app.state.executor_local = local
    app.state.executor_sessions = sessions

    def check_admission(run_id: str | None) -> None:
        local.check_admission(run_id)
        sessions.check_admission(run_id)
    root = Path(workspace_root or os.environ.get("BIOMNI_WORKSPACE_ROOT", "/tmp/biomni-workspaces")).resolve()
    output_limit = _max_output_bytes(max_output_bytes)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "biomni-executor"}

    @app.get("/environments", response_model=EnvironmentsResponse)
    def environments() -> EnvironmentsResponse:
        return EnvironmentsResponse(
            languages=_language_environments(),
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
            {distribution.metadata["Name"].lower() for distribution in importlib.metadata.distributions()
             if distribution.metadata.get("Name")}
        )
        r_packages = _r_packages_probe()
        return {"python": python_packages, "r": r_packages, "r_available": r_packages is not None}

    def _r_packages_probe() -> list[str] | None:
        """List R packages via the r-base runner, cached process-wide."""
        cached = _r_packages_cache.get("value")
        if cached is not None:
            return cached
        runner_url = next(
            (profile.runner_url for profile in _execution_profiles() if profile.runner_url), None
        )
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
        if result.exit_code != 0:
            return None
        packages = sorted({line.strip().lower() for line in result.stdout.splitlines() if line.strip()})
        _r_packages_cache["value"] = packages
        return packages

    @app.post("/execute", response_model=ExecuteResponse)
    def execute(request: ExecuteRequest) -> ExecuteResponse:
        check_admission(request.run_id)
        profile = _validate_profile(request.language, request.profile_id)
        if profile.runner_url:
            return _forward_execute(profile.runner_url, request, profile.id, check_admission)
        workspace = _safe_workspace_path(root, request.workspace_path)
        if request.language == "python" and request.session_key:
            result = sessions.execute(
                request.session_key,
                request.code,
                workspace,
                request.timeout_seconds,
                output_limit,
                _truncate_output,
                run_id=request.run_id,
            )
            return ExecuteResponse(**result)
        command = _command_for(request.language, request.code)
        process = local.spawn(request, command, workspace)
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
            if not _terminate_process(process):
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
            if not local.finish(process):
                raise HTTPException(status_code=503, detail="Execution termination is unconfirmed")

    @app.post("/execute/stream", responses={200: {"content": {"text/event-stream": {}}}})
    def execute_stream(request: ExecuteRequest) -> StreamingResponse:
        check_admission(request.run_id)
        profile = _validate_profile(request.language, request.profile_id)
        if profile.runner_url:
            return StreamingResponse(
                _forward_execute_stream(profile.runner_url, request, profile.id, check_admission),
                media_type="text/event-stream",
            )
        workspace = _safe_workspace_path(root, request.workspace_path)
        if request.language == "python" and request.session_key:
            return StreamingResponse(
                _stream_session_execute(
                    sessions=sessions,
                    check_admission=check_admission,
                    request=request,
                    profile_id=profile.id,
                    workspace=workspace,
                    output_limit=output_limit,
                ),
                media_type="text/event-stream",
            )
        command = _command_for(request.language, request.code)
        return StreamingResponse(
            _stream_local_execute(
                local=local,
                request=request,
                profile_id=profile.id,
                workspace=workspace,
                command=command,
                output_limit=output_limit,
            ),
            media_type="text/event-stream",
        )

    @app.post("/runs/{run_id}/cancel")
    def cancel_run(run_id: str) -> dict[str, object]:
        ack = _merge_cancel_ack(sessions.cancel_run(run_id), local.cancel(run_id))
        for runner_url in {profile.runner_url for profile in _execution_profiles() if profile.runner_url}:
            ack = _merge_cancel_ack(ack, _forward_cancel(str(runner_url), run_id))
        local.remember_cancel(run_id, ack)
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


def _execution_environment(workspace: Path) -> dict[str, str]:
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(workspace),
        "TMPDIR": str(workspace),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
        "BIOMNI_EXECUTION_WORKSPACE": str(workspace),
    }
    python_path = os.environ.get("PYTHONPATH")
    if python_path:
        env["PYTHONPATH"] = python_path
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


def _forward_execute(
    runner_url: str, request: ExecuteRequest, profile_id: str, check_admission: Callable[[str | None], None],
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
    try:
        with urllib_request.urlopen(http_request, timeout=request.timeout_seconds + 5) as response:  # nosec: internal runner URL configured by deployer
            body = json_module.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Executor profile runner unavailable") from exc
    return ExecuteResponse(
        language=str(body.get("language") or request.language),
        profile_id=str(body.get("profile_id") or profile_id),
        stdout=str(body.get("stdout") or ""),
        stderr=str(body.get("stderr") or ""),
        exit_code=int(body.get("exit_code") or 0),
        timed_out=bool(body.get("timed_out")),
        stdout_truncated=bool(body.get("stdout_truncated")),
        stderr_truncated=bool(body.get("stderr_truncated")),
        cancelled=bool(body.get("cancelled")),
        namespace_reset=bool(body.get("namespace_reset")),
        reset_reason=str(body["reset_reason"]) if body.get("reset_reason") else None,
    )


def _forward_cancel(runner_url: str, run_id: str) -> dict[str, bool]:
    request = urllib_request.Request(
        f"{runner_url.rstrip('/')}/runs/{run_id}/cancel",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib_request.urlopen(request, timeout=5) as response:  # nosec: internal runner URL
            body = json_module.loads(response.read().decode("utf-8"))
        return _cancel_ack(body)
    except Exception:
        return _cancel_ack()


def _cancel_ack(data: dict[str, object] | None = None) -> dict[str, bool]:
    data = data or {}
    return {
        "accepted": bool(data.get("accepted")),
        "terminated": bool(data.get("terminated")),
        "namespace_reset": bool(data.get("namespace_reset")),
    }


def _merge_cancel_ack(*acks: dict[str, bool]) -> dict[str, bool]:
    return {
        field: any(bool(ack.get(field)) for ack in acks)
        for field in ("accepted", "terminated", "namespace_reset")
    }


def _forward_execute_stream(
    runner_url: str, request: ExecuteRequest, profile_id: str, check_admission: Callable[[str | None], None],
) -> Iterator[str]:
    try:
        check_admission(request.run_id)
    except HTTPException as exc:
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
        with urllib_request.urlopen(stream_request, timeout=request.timeout_seconds + 5) as response:  # nosec: internal runner URL configured by deployer
            yield from (chunk.decode("utf-8") for chunk in response)
            return
    except Exception:
        # A remote stream failure cannot prove whether code started or stopped.
        # Never retry it or manufacture execution_started/completed evidence.
        yield _format_sse(
            "error",
            {
                "type": "error",
                "content": "Executor profile runner unavailable.",
                "metadata": {
                    **_base_execution_metadata(request, profile_id),
                    "error_code": "executor_profile_runner_unavailable",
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
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    try:
        process = local.spawn(request, command, workspace)
    except HTTPException as exc:
        yield _stream_rejection(request, profile_id, exc)
        return
    try:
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
                if not _terminate_process(process):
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
        exit_code = -1 if timed_out else int(process.wait(timeout=0.1))
        cancelled = local.was_cancelled(request.run_id)
        yield _format_sse(
            "execution_completed",
            {
                "type": "execution_completed",
                "metadata": {
                    **metadata,
                    "exit_code": exit_code,
                    "timed_out": timed_out,
                    "ok": exit_code == 0 and not timed_out,
                    "stdout_truncated": stdout_truncated,
                    "stderr_truncated": stderr_truncated,
                    "cancelled": cancelled,
                    "namespace_reset": False,
                },
            },
        )
    finally:
        # Also covers GeneratorExit immediately after the first stream chunk.
        if not local.finish(process):
            raise RuntimeError("Execution termination is unconfirmed")


def _stream_session_execute(
    *,
    sessions: SessionRegistry,
    check_admission: Callable[[str | None], None],
    request: ExecuteRequest,
    profile_id: str,
    workspace: Path,
    output_limit: int,
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    try:
        check_admission(request.run_id)
    except HTTPException as exc:
        yield _stream_rejection(request, profile_id, exc)
        return
    started = False
    steps = sessions.execute_steps(
        request.session_key or "", request.code, workspace, request.timeout_seconds,
        output_limit, _truncate_output, run_id=request.run_id,
    )
    try:
        try:
            next(steps)
        except StopIteration as stopped:
            result = stopped.value
        else:
            started = True
            yield _format_sse(
                "execution_started",
                {"type": "execution_started", "content": request.code, "metadata": metadata},
            )
            try:
                next(steps)
            except StopIteration as stopped:
                result = stopped.value
    except HTTPException as exc:
        yield _stream_rejection(request, profile_id, exc, started=started)
        return
    finally:
        steps.close()
    for stream_name in ("stdout", "stderr"):
        content = result.get(stream_name) or ""
        if content:
            yield _format_sse(
                f"execution_{stream_name}",
                {
                    "type": f"execution_{stream_name}",
                    "content": content,
                    "metadata": {"stream": stream_name, **metadata},
                },
            )
    yield _format_sse(
        "execution_completed",
        {
            "type": "execution_completed",
            "metadata": {
                **metadata,
                "exit_code": result["exit_code"],
                "timed_out": result["timed_out"],
                "ok": result["exit_code"] == 0 and not result["timed_out"],
                "stdout_truncated": result["stdout_truncated"],
                "stderr_truncated": result["stderr_truncated"],
                "cancelled": result.get("cancelled", False),
                "namespace_reset": result.get("namespace_reset", False),
                "reset_reason": result.get("reset_reason"),
            },
        },
    )


def _stream_rejection(
    request: ExecuteRequest, profile_id: str, error: HTTPException, *, started: bool = False,
) -> str:
    # Headers may already be committed. Report rejection as an error, never
    # pretend code started or manufacture a terminal execution acknowledgement.
    return _format_sse("error", {
        "type": "error", "content": str(error.detail),
        "metadata": {
            **_base_execution_metadata(request, profile_id),
            "error_code": "executor_execution_failed" if started else "executor_execution_rejected",
            "status_code": error.status_code, "retryable": False,
        },
    })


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


def _safe_workspace_path(root: Path, workspace_path: str) -> Path:
    try:
        candidate = Path(workspace_path).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        workspace = candidate.resolve()
        workspace.relative_to(root)
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Unsafe workspace path") from None
    if workspace == root:
        raise HTTPException(status_code=400, detail="Unsafe workspace path")
    if not workspace.is_dir():
        raise HTTPException(status_code=400, detail="Workspace path does not exist")
    return workspace


def _command_for(language: str, code: str) -> list[str]:
    if language == "python":
        return [sys.executable, "-c", code]
    if language == "bash":
        return ["bash", "-lc", code]
    if language == "r":
        rscript = shutil.which("Rscript")
        if rscript is None:
            return ["bash", "-lc", "echo Rscript not found >&2; exit 127"]
        return [rscript, "-e", code]
    raise HTTPException(status_code=422, detail="Unsupported language")


app = create_app()
