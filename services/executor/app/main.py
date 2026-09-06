from __future__ import annotations

import importlib.metadata
import os
import json as json_module
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Iterator, Literal
from urllib import request as urllib_request

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.executor.app.profiles import build_execution_profiles, default_profile_id_for_language
from services.executor.app.sessions import execute_in_session


class ExecuteRequest(BaseModel):
    language: Literal["python", "bash", "r"]
    profile_id: str | None = None
    code: str = Field(min_length=1)
    workspace_path: str = Field(min_length=1)
    timeout_seconds: int = Field(default=60, ge=1, le=3600)
    session_key: str | None = Field(default=None, min_length=1)


class ExecuteResponse(BaseModel):
    language: str
    profile_id: str
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False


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


def create_app(*, workspace_root: str | None = None, max_output_bytes: int | None = None) -> FastAPI:
    app = FastAPI(title="Biomni Executor", version="0.1.0")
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
            result = _forward_execute(runner_url, probe_request, "r-base")
        except Exception:  # noqa: BLE001 - a failed probe just means "unknown R inventory"
            return None
        if result.exit_code != 0:
            return None
        packages = sorted({line.strip().lower() for line in result.stdout.splitlines() if line.strip()})
        _r_packages_cache["value"] = packages
        return packages

    @app.post("/execute", response_model=ExecuteResponse)
    def execute(request: ExecuteRequest) -> ExecuteResponse:
        profile = _validate_profile(request.language, request.profile_id)
        if profile.runner_url:
            return _forward_execute(profile.runner_url, request, profile.id)
        workspace = _safe_workspace_path(root, request.workspace_path)
        if request.language == "python" and request.session_key:
            result = execute_in_session(
                request.session_key,
                request.code,
                workspace,
                request.timeout_seconds,
                output_limit,
                _truncate_output,
            )
            return ExecuteResponse(**result)
        command = _command_for(request.language, request.code)
        try:
            completed = subprocess.run(  # nosec: code execution is this internal service's purpose and is workspace-scoped
                command,
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=request.timeout_seconds,
                check=False,
                env=_execution_environment(workspace),
            )
            stdout, stdout_truncated = _truncate_output(completed.stdout, output_limit)
            stderr, stderr_truncated = _truncate_output(completed.stderr, output_limit)
            return ExecuteResponse(
                language=request.language,
                profile_id=profile.id,
                stdout=stdout,
                stderr=stderr,
                exit_code=completed.returncode,
                timed_out=False,
                stdout_truncated=stdout_truncated,
                stderr_truncated=stderr_truncated,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode("utf-8", errors="replace")
            stderr = exc.stderr if isinstance(exc.stderr, str) else (exc.stderr or b"").decode("utf-8", errors="replace")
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

    @app.post("/execute/stream", responses={200: {"content": {"text/event-stream": {}}}})
    def execute_stream(request: ExecuteRequest) -> StreamingResponse:
        profile = _validate_profile(request.language, request.profile_id)
        if profile.runner_url:
            return StreamingResponse(
                _forward_execute_stream(profile.runner_url, request, profile.id),
                media_type="text/event-stream",
            )
        workspace = _safe_workspace_path(root, request.workspace_path)
        if request.language == "python" and request.session_key:
            return StreamingResponse(
                _stream_session_execute(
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
                request=request,
                profile_id=profile.id,
                workspace=workspace,
                command=command,
                output_limit=output_limit,
            ),
            media_type="text/event-stream",
        )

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


def _forward_execute(runner_url: str, request: ExecuteRequest, profile_id: str) -> ExecuteResponse:
    payload = request.model_dump()
    payload["profile_id"] = profile_id
    data = json_module.dumps(payload).encode("utf-8")
    http_request = urllib_request.Request(
        f"{runner_url.rstrip('/')}/execute",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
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
    )


def _forward_execute_stream(runner_url: str, request: ExecuteRequest, profile_id: str) -> Iterator[str]:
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
        pass

    try:
        result = _forward_execute(runner_url, request, profile_id)
        yield _format_sse(
            "execution_started",
            {
                "type": "execution_started",
                "content": request.code,
                "metadata": _base_execution_metadata(request, profile_id),
            },
        )
        if result.stdout:
            yield _format_sse(
                "execution_stdout",
                {"type": "execution_stdout", "content": result.stdout, "metadata": {"stream": "stdout"}},
            )
        if result.stderr:
            yield _format_sse(
                "execution_stderr",
                {"type": "execution_stderr", "content": result.stderr, "metadata": {"stream": "stderr"}},
            )
        yield _format_sse(
            "execution_completed",
            {
                "type": "execution_completed",
                "metadata": {
                    **_base_execution_metadata(request, profile_id),
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "ok": result.exit_code == 0 and not result.timed_out,
                    "stdout_truncated": result.stdout_truncated,
                    "stderr_truncated": result.stderr_truncated,
                },
            },
        )
    except Exception:
        yield _format_sse(
            "execution_started",
            {
                "type": "execution_started",
                "content": request.code,
                "metadata": _base_execution_metadata(request, profile_id),
            },
        )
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
        yield _format_sse(
            "execution_completed",
            {
                "type": "execution_completed",
                "metadata": {
                    **_base_execution_metadata(request, profile_id),
                    "exit_code": -1,
                    "timed_out": False,
                    "ok": False,
                    "runner_unavailable": True,
                },
            },
        )


def _stream_local_execute(
    *,
    request: ExecuteRequest,
    profile_id: str,
    workspace: Path,
    command: list[str],
    output_limit: int,
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    yield _format_sse(
        "execution_started",
        {"type": "execution_started", "content": request.code, "metadata": metadata},
    )
    process = subprocess.Popen(  # nosec: code execution is this internal service's purpose and is workspace-scoped
        command,
        cwd=workspace,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=_execution_environment(workspace),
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
        if remaining <= 0 and process.poll() is None:
            timed_out = True
            process.kill()
            if not timeout_message_emitted:
                timeout_message_emitted = True
                events.put((time.monotonic(), "stderr", f"Execution timed out after {request.timeout_seconds} second(s).\n"))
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

    for thread in threads:
        thread.join(timeout=0.2)
    exit_code = -1 if timed_out else int(process.wait(timeout=0.1))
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
            },
        },
    )


def _stream_session_execute(
    *,
    request: ExecuteRequest,
    profile_id: str,
    workspace: Path,
    output_limit: int,
) -> Iterator[str]:
    metadata = _base_execution_metadata(request, profile_id)
    yield _format_sse(
        "execution_started",
        {"type": "execution_started", "content": request.code, "metadata": metadata},
    )
    result = execute_in_session(
        request.session_key or "",
        request.code,
        workspace,
        request.timeout_seconds,
        output_limit,
        _truncate_output,
    )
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
            },
        },
    )


def _base_execution_metadata(request: ExecuteRequest, profile_id: str) -> dict[str, object]:
    return {
        "language": request.language,
        "profile_id": profile_id,
        "workspace_path": request.workspace_path,
        "timeout_seconds": request.timeout_seconds,
    }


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
