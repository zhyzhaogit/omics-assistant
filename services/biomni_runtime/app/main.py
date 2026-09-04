from __future__ import annotations

import inspect
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from biomni.agent.events import AgentEvent, error_event
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter, sanitize_error_message
from biomni.agent.runtime_factory import create_a1_factory
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field


class CreateSessionRequest(BaseModel):
    session_id: str | None = None
    workspace_path: str | None = None


class CreateSessionResponse(BaseModel):
    session_id: str
    workspace_path: str | None = None


class StreamMessageRequest(BaseModel):
    message: str = Field(min_length=1)
    files: list[str] = Field(default_factory=list)
    history: list[dict[str, str]] = Field(default_factory=list)


@dataclass(slots=True)
class RuntimeSession:
    session_id: str
    workspace_path: str | None = None
    adapter: Any | None = None


AdapterFactory = Callable[..., Any]


def _default_adapter_factory(
    *,
    session_id: str,
    run_id: str | None = None,
    workspace_path: str | None = None,
) -> BiomniRuntimeAdapter:
    executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
    executor_timeout = int(os.environ.get("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "60"))
    adapter_workspace_path = _resolve_runtime_workspace_path(workspace_path)
    return BiomniRuntimeAdapter(
        a1_factory=create_a1_factory(),
        session_id=session_id,
        run_id=run_id,
        workspace_path=adapter_workspace_path,
        executor_client=ExecutorClient(executor_url) if executor_url else None,
        executor_timeout_seconds=executor_timeout,
    )


def _resolve_runtime_workspace_path(workspace_path: str | None) -> str | None:
    if not workspace_path:
        return workspace_path
    workspace_root = os.environ.get("BIOMNI_WORKSPACE_ROOT")
    if not workspace_root:
        return workspace_path
    root = Path(workspace_root).resolve()
    candidate = Path(workspace_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except (OSError, ValueError):
        raise ValueError("Unsafe workspace path") from None
    return str(resolved)


def _build_adapter(
    make_adapter: AdapterFactory,
    *,
    session_id: str,
    run_id: str | None,
    workspace_path: str | None,
) -> Any:
    try:
        return make_adapter(session_id=session_id, run_id=run_id, workspace_path=workspace_path)
    except TypeError as exc:
        if "workspace_path" not in str(exc):
            raise
        return make_adapter(session_id=session_id, run_id=run_id)


def create_app(adapter_factory: AdapterFactory | None = None) -> FastAPI:
    app = FastAPI(title="Biomni Runtime", version="0.1.0")
    sessions: dict[str, RuntimeSession] = {}
    make_adapter = adapter_factory or _default_adapter_factory

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "biomni-runtime"}

    @app.post("/sessions", response_model=CreateSessionResponse)
    def create_session(request: CreateSessionRequest) -> CreateSessionResponse:
        session_id = request.session_id or f"sess-{uuid4().hex}"
        sessions[session_id] = RuntimeSession(
            session_id=session_id,
            workspace_path=request.workspace_path,
        )
        return CreateSessionResponse(session_id=session_id, workspace_path=request.workspace_path)

    @app.post("/sessions/{session_id}/messages/stream")
    def stream_message(session_id: str, request: StreamMessageRequest) -> StreamingResponse:
        runtime_session = sessions.get(session_id)
        if runtime_session is None:
            raise HTTPException(status_code=404, detail="Session not found")

        run_id = f"run-{uuid4().hex}"

        def generate() -> Iterator[str]:
            ok = True
            done_seen = False
            try:
                adapter = runtime_session.adapter
                if adapter is None:
                    adapter = _build_adapter(
                        make_adapter,
                        session_id=session_id,
                        run_id=run_id,
                        workspace_path=runtime_session.workspace_path,
                    )
                    runtime_session.adapter = adapter
                for event in _stream_adapter_message(adapter, request.message, files=request.files, history=request.history):
                    yield _format_sse(event)
                    if event.type == "error":
                        ok = False
                    if event.type == "done":
                        done_seen = True
                        if event.metadata.get("ok") is False:
                            ok = False
            except Exception as exc:
                ok = False
                yield _format_sse(
                    error_event(
                        "runtime_error",
                        sanitize_error_message(str(exc)) or "Biomni runtime failed.",
                        session_id=session_id,
                        run_id=run_id,
                        details={"retryable": False},
                    )
                )
            finally:
                if not ok and not done_seen:
                    yield _format_sse(
                        AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
                    )

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def _format_sse(event: AgentEvent) -> str:
    import json

    return f"event: {event.type}\ndata: {json.dumps(event.to_dict(), ensure_ascii=False)}\n\n"


app = create_app()


def _stream_adapter_message(
    adapter: Any,
    message: str,
    *,
    files: list[str],
    history: list[dict[str, str]],
) -> Iterator[AgentEvent]:
    """Pass history to current adapters without breaking legacy adapter implementations."""

    stream_message = adapter.stream_message
    try:
        parameters = inspect.signature(stream_message).parameters.values()
        accepts_history = any(
            parameter.name == "history" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
        )
    except (TypeError, ValueError):
        accepts_history = True
    if accepts_history:
        return stream_message(message, files=files, history=history)
    return stream_message(message, files=files)
