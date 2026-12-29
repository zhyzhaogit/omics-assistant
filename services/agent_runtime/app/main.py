from __future__ import annotations

import inspect
import json
import os
import queue
import re
import threading
import time
from collections.abc import AsyncIterator, Callable, Generator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from urllib import error as urllib_error
from urllib import request as urllib_request
from uuid import uuid4

import anyio
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import iterate_in_threadpool

from omics_assistant import __version__
from omics_assistant.agent.events import AgentEvent, error_event
from omics_assistant.agent.execution_receipts import ExecutionLedger, runtime_done_succeeded
from omics_assistant.agent.executor_client import ExecutorClient
from omics_assistant.agent.failure_tracker import sanitize_error_message
from omics_assistant.agent.runtime_factory import RuntimeConfig
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.agent_runtime.app.provenance import RunProvenanceTracker, runtime_environment_identity
from services.skill_snapshot import DOCUMENTS_KEY, run_documents, verify_skill_snapshot

if TYPE_CHECKING:
    from starlette.types import Send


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
    run_id: str | None = Field(default=None, min_length=1)
    task_context: dict[str, Any] | None = None
    execution_mode: Literal["run", "plan"] = "run"


class PlanApprovalRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    action: Literal["approve", "edit_and_resume", "reject", "release"]
    feedback: str | None = None


class ResumeRunRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    action: Literal["approve", "edit_and_resume"]
    feedback: str | None = None
    checkpoint: dict[str, Any] = Field(default_factory=dict)


class GenerateTitleRequest(BaseModel):
    message: str = Field(min_length=1)


class GenerateTitleResponse(BaseModel):
    title: str | None = None


@dataclass(slots=True)
class RuntimeSession:
    session_id: str
    workspace_path: str | None = None
    adapter: Any | None = None
    active_run_id: str | None = None
    bound_run_id: str | None = None
    pending_approval_id: str | None = None
    releasing: threading.Event | None = None
    cancel_event: threading.Event | None = None
    cancel_ack: dict[str, bool] = field(default_factory=dict)
    last_cancelled_run_id: str | None = None
    last_cancel_ack: dict[str, bool] = field(default_factory=dict)
    run_lock: threading.Lock = field(default_factory=threading.Lock)
    last_accessed_monotonic: float = field(default_factory=time.monotonic)


AdapterFactory = Callable[..., Any]


async def _run_chunks(events: Generator[str, None, None]) -> AsyncIterator[str]:
    try:
        async for chunk in iterate_in_threadpool(events):
            yield chunk
    finally:
        # Closing the adapter can join a producer thread.
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(events.close)


class _RunResponse(StreamingResponse):
    """Always retire the runtime stream when its API connection goes away."""

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()


class _RuntimeRunCancelled(Exception):
    pass


def _matches_identity(event: AgentEvent, session_id: str, run_id: str) -> bool:
    if event.session_id not in (None, session_id) or event.run_id not in (None, run_id):
        return False
    for evidence in (event.metadata, event.metadata.get("provenance")):
        if isinstance(evidence, dict) and (
            evidence.get("session_id") not in (None, session_id) or evidence.get("run_id") not in (None, run_id)
        ):
            return False
    return True


def _retire_approval(session: RuntimeSession, run_id: str, approval_id: str) -> bool:
    """Called under run_lock. End a detached wait without executing the approved work."""
    if session.active_run_id != run_id or session.bound_run_id != run_id or session.pending_approval_id != approval_id:
        return False
    if session.releasing is not None:
        return True
    decide = getattr(session.adapter, "decide_plan_approval", None)
    if not callable(decide):
        return False
    result = decide(run_id, approval_id, "release")
    if not isinstance(result, dict) or result.get("accepted") is not True or result.get("resumed"):
        return False
    session.releasing = threading.Event()
    return True


def _cancel_ack(data: dict[str, object] | None = None) -> dict[str, bool]:
    empty = {"accepted": False, "terminated": False, "namespace_reset": False}
    if not isinstance(data, dict):
        return empty
    values = {field: data.get(field, False) for field in empty}
    if any(type(value) is not bool for value in values.values()):
        return empty
    if values["terminated"] and not values["accepted"]:
        return empty
    return values


def _merge_cancel_ack(*acks: dict[str, bool]) -> dict[str, bool]:
    validated = tuple(_cancel_ack(ack) for ack in acks)
    return {field: any(ack[field] for ack in validated) for field in ("accepted", "terminated", "namespace_reset")}


def _cancel_response(session_id: str, run_id: str, ack: dict[str, bool]) -> dict[str, object]:
    return {"session_id": session_id, "run_id": run_id, **_cancel_ack(ack)}


def _close_adapter_quietly(adapter: Any) -> None:
    close = getattr(adapter, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def _default_adapter_factory(
    *,
    session_id: str,
    run_id: str | None = None,
    workspace_path: str | None = None,
) -> NativeAgentAdapter:
    executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
    executor_timeout = int(os.environ.get("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "60"))
    adapter_workspace_path = _resolve_runtime_workspace_path(workspace_path)
    tracker = RunProvenanceTracker()
    adapter = NativeAgentAdapter(
        session_id=session_id,
        run_id=run_id,
        workspace_path=adapter_workspace_path,
        executor_client=ExecutorClient(executor_url) if executor_url else None,
        executor_timeout_seconds=executor_timeout,
    )
    adapter._runtime_provenance_tracker = tracker
    return adapter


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


_TITLE_SYSTEM_PROMPT = (
    "You generate short, specific conversation titles for a biomedical and omics research workbench.\n"
    "Rules:\n"
    "- Match the exact language of the user's message: if the user writes in Chinese, reply in Chinese "
    "(6 to 18 characters); if the user writes in English, reply ONLY in English (3 to 7 words).\n"
    "- Preserve concrete biomedical entities from the prompt when present (dataset/cohort IDs like "
    "GSE52778 or TCGA-LUAD, cancer/disease, genes/targets like TP53/EGFR, assay/method).\n"
    "- Return ONLY the plain title text. No quotes, no markdown, no prefixes, no trailing punctuation."
)


def _clean_generated_title(raw: Any) -> str | None:
    if isinstance(raw, list):
        parts: list[str] = []
        for item in raw:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        text = " ".join(parts)
    elif isinstance(raw, str):
        text = raw
    else:
        return None
    lines = [line.strip() for line in text.replace("```", "").splitlines() if line.strip()]
    if not lines:
        return None
    title = lines[0]
    title = re.sub(r"^(?:标题|title|主题|任务名(?:称)?)\s*[:：]\s*", "", title, flags=re.IGNORECASE)
    title = re.sub(r"^[\-\*•#\d\.\)\s]+", "", title).strip()
    title = re.sub(r"[。！？.!?，,;；:：\s]+$", "", title).strip()
    title = title.strip("\"'`“”‘’《》【】「」()（） ")
    title = re.sub(r"[。！？.!?，,;；:：\s]+$", "", title).strip()
    if not title:
        return None
    if len(title) > 48:
        title = title[:47].rstrip() + "…"
    return title


def _default_title_generator(message: str) -> str | None:
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        from omics_assistant.llm import get_llm

        cfg = RuntimeConfig.from_env()
        llm = get_llm(
            model=cfg.llm,
            temperature=0.2,
            source=cfg.source,
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            timeout=30.0,
        )
        response = llm.invoke(
            [
                SystemMessage(content=_TITLE_SYSTEM_PROMPT),
                HumanMessage(content=message.strip()[:600]),
            ]
        )
        return _clean_generated_title(getattr(response, "content", None))
    except Exception:
        return None


def create_app(
    adapter_factory: AdapterFactory | None = None,
    title_generator: Callable[[str], str | None] | None = None,
) -> FastAPI:
    app = FastAPI(title="Omics Assistant Runtime", version=__version__)
    sessions: dict[str, RuntimeSession] = {}
    sessions_lock = threading.Lock()
    make_adapter = adapter_factory or _default_adapter_factory
    generate_title_fn = title_generator or _default_title_generator

    def _evict_sessions_locked(
        *,
        now: float,
        max_keep: int | None = None,
        exclude_session_id: str | None = None,
    ) -> None:
        ttl = _session_ttl_seconds()
        for sid, sess in list(sessions.items()):
            if sid == exclude_session_id:
                continue
            if now - sess.last_accessed_monotonic < ttl:
                continue
            if not sess.run_lock.acquire(blocking=False):
                continue
            removed_adapter = None
            try:
                if sess.active_run_id is None:
                    sessions.pop(sid, None)
                    removed_adapter = sess.adapter
            finally:
                sess.run_lock.release()
            if removed_adapter is not None:
                _close_adapter_quietly(removed_adapter)
        if max_keep is None or len(sessions) <= max_keep:
            return
        candidates = sorted(
            ((sid, sess) for sid, sess in sessions.items() if sid != exclude_session_id),
            key=lambda item: item[1].last_accessed_monotonic,
        )
        for sid, sess in candidates:
            if len(sessions) <= max_keep:
                break
            if not sess.run_lock.acquire(blocking=False):
                continue
            removed_adapter = None
            try:
                if sess.active_run_id is None:
                    sessions.pop(sid, None)
                    removed_adapter = sess.adapter
            finally:
                sess.run_lock.release()
            if removed_adapter is not None:
                _close_adapter_quietly(removed_adapter)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "omics-assistant-runtime"}

    @app.post("/title", response_model=GenerateTitleResponse)
    def generate_title(request: GenerateTitleRequest) -> GenerateTitleResponse:
        return GenerateTitleResponse(title=_clean_generated_title(generate_title_fn(request.message)))

    @app.post("/sessions", response_model=CreateSessionResponse)
    def create_session(request: CreateSessionRequest) -> CreateSessionResponse:
        session_id = request.session_id or f"sess-{uuid4().hex}"
        now = time.monotonic()
        with sessions_lock:
            runtime_session = sessions.get(session_id)
            if runtime_session is None:
                _evict_sessions_locked(now=now, max_keep=max(0, _max_sessions() - 1))
                runtime_session = RuntimeSession(
                    session_id=session_id,
                    workspace_path=request.workspace_path,
                    last_accessed_monotonic=now,
                )
                sessions[session_id] = runtime_session
            elif request.workspace_path is not None and request.workspace_path != runtime_session.workspace_path:
                raise HTTPException(status_code=409, detail="Session workspace does not match")
            else:
                runtime_session.last_accessed_monotonic = now
                _evict_sessions_locked(now=now, max_keep=_max_sessions(), exclude_session_id=session_id)
        return CreateSessionResponse(session_id=session_id, workspace_path=runtime_session.workspace_path)

    @app.delete("/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str) -> Response:
        removed_adapter = None
        with sessions_lock:
            runtime_session = sessions.get(session_id)
            if runtime_session is None:
                raise HTTPException(status_code=404, detail="Session not found")
            with runtime_session.run_lock:
                if runtime_session.active_run_id is not None:
                    raise HTTPException(status_code=409, detail="Session has an active run")
                sessions.pop(session_id, None)
                removed_adapter = runtime_session.adapter
        if removed_adapter is not None:
            _close_adapter_quietly(removed_adapter)
        return Response(status_code=204)

    def _stream_session_run(
        session_id: str,
        request: StreamMessageRequest,
        *,
        initial_events: tuple[AgentEvent, ...] = (),
    ) -> StreamingResponse:
        run_id = request.run_id or f"run-{uuid4().hex}"
        now = time.monotonic()
        with sessions_lock:
            _evict_sessions_locked(now=now, max_keep=None)
            runtime_session = sessions.get(session_id)
            if runtime_session is None:
                raise HTTPException(status_code=404, detail="Session not found")
            runtime_session.last_accessed_monotonic = now
            _evict_sessions_locked(now=now, max_keep=_max_sessions(), exclude_session_id=session_id)
            with runtime_session.run_lock:
                if runtime_session.active_run_id is not None:
                    raise HTTPException(status_code=409, detail="Session already has an active run")
                runtime_session.active_run_id = run_id
                runtime_session.pending_approval_id = None
                runtime_session.releasing = None
                runtime_session.bound_run_id = None
                runtime_session.cancel_event = threading.Event()
                runtime_session.cancel_ack = _cancel_ack()
                runtime_session.last_cancelled_run_id = None
                runtime_session.last_cancel_ack = _cancel_ack()
                run_cancel_event = runtime_session.cancel_event

        def generate() -> Generator[str, None, None]:
            ok = True
            done_seen = False
            pending_final: AgentEvent | None = None
            cancelled_before_stream = False
            last_provenance: dict[str, Any] | None = None
            adapter_events: Generator[Any, None, None] | None = None
            generator_closed = False
            model_loop_finished = False
            execution = ExecutionLedger(run_id)
            execution_count = 0
            execution_failures = 0
            tracker: RunProvenanceTracker | None = None
            adapter: Any | None = None
            env_id = _resolve_env_id(request.task_context)

            def refresh_project_env(target_env_id: str | None = None) -> None:
                effective_env_id = target_env_id or env_id
                if not effective_env_id or tracker is None or adapter is None:
                    return
                project_env = _fetch_project_env(adapter, effective_env_id)
                if project_env is not None:
                    tracker.set_project_env(project_env)

            def emit_provenance() -> Iterator[str]:
                nonlocal last_provenance
                if tracker is None:
                    return
                refresh_project_env(env_id)
                event = _provenance_event(tracker, session_id=session_id, run_id=run_id)
                snapshot = event.metadata["provenance"]
                if snapshot != last_provenance:
                    last_provenance = snapshot
                    yield _format_sse(event)

            def cancel_adapter() -> None:
                run_cancel_event.set()
                cancel = getattr(adapter, "cancel_run", None)
                try:
                    downstream = _cancel_ack(cancel(run_id)) if callable(cancel) else _cancel_ack()
                except Exception:
                    # A failed cancellation supplies no proof of termination.
                    downstream = _cancel_ack()
                with runtime_session.run_lock:
                    if runtime_session.active_run_id == run_id:
                        runtime_session.cancel_ack = _merge_cancel_ack(
                            runtime_session.cancel_ack,
                            {"accepted": True, "terminated": False, "namespace_reset": False},
                            downstream,
                        )

            def retain_unresolved_execution() -> AgentEvent:
                cancel_adapter()
                return error_event(
                    "executor_stream_incomplete",
                    "Executor action ended without a confirmed terminal result.",
                    session_id=session_id,
                    run_id=run_id,
                    details={
                        "retryable": False,
                        "execution_uncertain": True,
                        "reason": "missing_terminal",
                    },
                )

            try:
                for init_evt in initial_events:
                    init_evt.session_id = session_id
                    init_evt.run_id = run_id
                    yield _format_sse(init_evt)
                adapter = runtime_session.adapter
                if adapter is None:
                    adapter = _build_adapter(
                        make_adapter,
                        session_id=session_id,
                        run_id=run_id,
                        workspace_path=runtime_session.workspace_path,
                    )
                    runtime_session.adapter = adapter
                tracker = getattr(adapter, "_runtime_provenance_tracker", None)
                if not isinstance(tracker, RunProvenanceTracker):
                    tracker = RunProvenanceTracker(environment=runtime_environment_identity())
                    if isinstance(adapter, NativeAgentAdapter):
                        adapter._runtime_provenance_tracker = tracker
                tracker.bind_run(run_id)
                if not getattr(adapter, "supports_native_provenance", False):
                    tracker.mark_not_reported("adapter_retrieval_hook_unavailable")
                bind_run = getattr(adapter, "bind_run", None)
                if callable(bind_run):
                    bind_run(run_id)
                else:
                    adapter.run_id = run_id
                try:
                    adapter._on_project_env_changed = refresh_project_env
                except (AttributeError, TypeError):
                    pass
                refresh_project_env(env_id)
                with runtime_session.run_lock:
                    if runtime_session.active_run_id == run_id:
                        runtime_session.bound_run_id = run_id
                if run_cancel_event.is_set():
                    cancelled_before_stream = True
                    cancel_adapter()
                    raise _RuntimeRunCancelled()
                # Keep the producer alive until GeneratorExit can resolve the exact
                # pending gate. Closing the native iterator first cancels that gate.
                adapter_events = _iter_with_keepalive(
                    _stream_adapter_message(
                        adapter,
                        request.message,
                        files=request.files,
                        history=request.history,
                        task_context=request.task_context,
                        execution_mode=request.execution_mode,
                    ),
                    cancel_event=run_cancel_event,
                    keepalive_seconds=_sse_keepalive_seconds(),
                )
                for event in adapter_events:
                    if event is _KEEPALIVE_SENTINEL:
                        yield ": keepalive\n\n"
                        continue
                    if not _matches_identity(event, session_id, run_id):
                        ok = False
                        cancel_adapter()
                        yield _format_sse(
                            error_event(
                                "runtime_evidence_identity_mismatch",
                                "Runtime evidence identity does not match the current session and run.",
                                session_id=session_id,
                                run_id=run_id,
                                details={"retryable": False},
                            )
                        )
                        return
                    error_code = str(event.metadata.get("error_code") or "")
                    execution.observe(event)
                    if event.type == "enter_plan_mode" and not execution.has_unresolved:
                        with runtime_session.run_lock:
                            runtime_session.pending_approval_id = event.metadata.get("approval_id")
                    if event.type == "execution_completed":
                        execution_count += 1
                        if event.metadata["ok"] is not True:
                            execution_failures += 1
                    if event.type in {
                        "tool_call_started",
                        "tool_result",
                        "execution_started",
                        "execution_stdout",
                        "execution_stderr",
                        "execution_completed",
                        "error",
                        "failure_converged",
                    }:
                        pending_final = None
                    if (
                        event.type in {"enter_plan_mode", "done"}
                        and execution.has_unresolved
                        and not run_cancel_event.is_set()
                    ):
                        ok = False
                        yield _format_sse(retain_unresolved_execution())
                    if event.type == "error" and event.metadata.get("execution_uncertain") is True:
                        cancel_adapter()
                    if event.type == "error" and error_code == "run_cancelled" and not run_cancel_event.is_set():
                        run_cancel_event.set()
                        cancellation_outcome = getattr(adapter, "cancellation_outcome", None)
                        adapter_ack = _cancel_ack(
                            cancellation_outcome(run_id) if callable(cancellation_outcome) else None
                        )
                        with runtime_session.run_lock:
                            if runtime_session.active_run_id == run_id:
                                runtime_session.cancel_ack = _merge_cancel_ack(
                                    runtime_session.cancel_ack,
                                    {"accepted": True, "terminated": False, "namespace_reset": False},
                                    adapter_ack,
                                )
                    if run_cancel_event.is_set():
                        cancellation_outcome = getattr(adapter, "cancellation_outcome", None)
                        if not callable(cancellation_outcome) and event.type != "done":
                            raise _RuntimeRunCancelled()
                        is_cancel_error = event.type == "error" and event.metadata.get("error_code") == "run_cancelled"
                        is_uncertain_execution_error = (
                            event.type == "error" and event.metadata.get("execution_uncertain") is True
                        )
                        if not is_cancel_error and not is_uncertain_execution_error and event.type != "done":
                            # Drain cancellation-aware adapters through their
                            # executor completion so reset metadata is not lost,
                            # while suppressing stale normal output.
                            continue
                    if event.type == "final_answer":
                        # Graph state updates can repeat a solution or continue
                        # executing after it. Commit only the terminal candidate.
                        pending_final = None if execution.has_unresolved else event
                        continue
                    if event.type in {"enter_plan_mode", "done"}:
                        yield from emit_provenance()
                    if event.type == "done":
                        succeeded = runtime_done_succeeded(event.metadata) and execution.permits_success()
                        if not succeeded and event.metadata.get("ok") is not False:
                            # Preserve an explicit failure explanation, never a
                            # success claim contradicted by execution evidence.
                            pending_final = None
                        telemetry_meta = {
                            **event.metadata,
                            "ok": succeeded,
                            "execution_count": execution_count,
                            "execution_failures": execution_failures,
                            "self_heal_recovered": execution_failures > 0 and succeeded,
                        }
                        event.metadata = telemetry_meta
                    if (
                        event.type == "done"
                        and pending_final is not None
                        and not run_cancel_event.is_set()
                        and not execution.has_unresolved
                    ):
                        pending_final.session_id = session_id
                        pending_final.run_id = run_id
                        yield _format_sse(pending_final)
                        pending_final = None
                    event.session_id = session_id
                    event.run_id = run_id
                    yield _format_sse(event)
                    if event.type == "error":
                        ok = False
                    if event.type == "done":
                        done_seen = True
                        if event.metadata.get("ok") is False:
                            ok = False
                model_loop_finished = True
                if execution.has_unresolved and not run_cancel_event.is_set():
                    ok = False
                    yield _format_sse(retain_unresolved_execution())
                if not done_seen:
                    yield from emit_provenance()
            except GeneratorExit:
                generator_closed = True
                ok = False
                if adapter is None:
                    # A disconnect during the initial resume trace precedes adapter binding.
                    cancelled_before_stream = True
                    raise
                # A disconnected approval wait has no executor action to stop.
                # Close only this gate so a new API worker can use its checkpoint.
                with runtime_session.run_lock:
                    if not run_cancel_event.is_set() and not execution.has_unresolved:
                        if runtime_session.releasing is not None:
                            raise
                        pending = runtime_session.pending_approval_id
                        if pending and _retire_approval(runtime_session, run_id, pending):
                            raise
                if not run_cancel_event.is_set():
                    cancel_adapter()
                raise
            except _RuntimeRunCancelled:
                ok = False
                if not done_seen:
                    yield from emit_provenance()
                yield _format_sse(
                    error_event(
                        "run_cancelled",
                        "Run cancelled.",
                        session_id=session_id,
                        run_id=run_id,
                        details={"retryable": False},
                    )
                )
            except Exception as exc:
                ok = False
                if execution.has_unresolved and not run_cancel_event.is_set():
                    yield _format_sse(retain_unresolved_execution())
                if tracker is None:
                    tracker = RunProvenanceTracker(environment=runtime_environment_identity())
                    tracker.bind_run(run_id)
                    tracker.mark_not_reported("adapter_factory_error")
                if not done_seen:
                    yield from emit_provenance()
                yield _format_sse(
                    error_event(
                        "runtime_error",
                        sanitize_error_message(str(exc)) or "Omics Assistant runtime failed.",
                        session_id=session_id,
                        run_id=run_id,
                        details={"retryable": False},
                    )
                )
            finally:
                try:
                    if adapter_events is not None:
                        adapter_events.close()
                    if run_cancel_event.is_set():
                        ok = False
                    if not generator_closed and not ok and not done_seen:
                        yield _format_sse(
                            AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
                        )
                finally:
                    with runtime_session.run_lock:
                        runtime_session.last_accessed_monotonic = time.monotonic()
                        if runtime_session.active_run_id == run_id:
                            if run_cancel_event.is_set():
                                outcome = getattr(adapter, "cancellation_outcome", None)
                                adapter_ack = _cancel_ack(outcome(run_id)) if callable(outcome) else _cancel_ack()
                                final_ack = _merge_cancel_ack(
                                    runtime_session.cancel_ack,
                                    adapter_ack,
                                )
                                runtime_proved = cancelled_before_stream or (
                                    model_loop_finished and not execution.has_unresolved
                                )
                                if runtime_proved:
                                    final_ack = _merge_cancel_ack(
                                        final_ack,
                                        {"accepted": True, "terminated": True, "namespace_reset": False},
                                    )
                                if final_ack["terminated"]:
                                    runtime_session.last_cancelled_run_id = run_id
                                    runtime_session.last_cancel_ack = final_ack
                                    runtime_session.active_run_id = None
                                    runtime_session.bound_run_id = None
                                    runtime_session.cancel_event = None
                                    runtime_session.cancel_ack = _cancel_ack()
                                else:
                                    # The model loop is over, but the exact
                                    # executor target remains reserved for retry.
                                    runtime_session.cancel_ack = final_ack
                                    runtime_session.cancel_event = None
                            else:
                                runtime_session.active_run_id = None
                                runtime_session.bound_run_id = None
                                runtime_session.cancel_event = None
                                runtime_session.cancel_ack = _cancel_ack()
                            if runtime_session.active_run_id is None:
                                runtime_session.pending_approval_id = None
                                if runtime_session.releasing is not None:
                                    runtime_session.releasing.set()
                                    runtime_session.releasing = None

        return _RunResponse(
            _run_chunks(generate()),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/sessions/{session_id}/messages/stream")
    def stream_message(session_id: str, request: StreamMessageRequest) -> StreamingResponse:
        return _stream_session_run(session_id, request)

    @app.post("/sessions/{session_id}/runs/{run_id}/resume")
    def resume_run(session_id: str, run_id: str, request: ResumeRunRequest) -> StreamingResponse:
        checkpoint = request.checkpoint if isinstance(request.checkpoint, dict) else {}
        identity = {"session_id": session_id, "run_id": run_id, "approval_id": request.approval_id}
        approval_kind = checkpoint.get("approval_kind", "plan")
        package_request = checkpoint.get("package_request")
        previous = checkpoint.get("previous_approvals", [])
        if (
            any(checkpoint.get(key, value) != value for key, value in identity.items())
            or approval_kind not in ("plan", "package_install")
            or (approval_kind == "plan" and package_request is not None)
            or not isinstance(previous, list)
            or any(
                not isinstance(item, dict)
                or item.get("approval_kind") not in (None, "plan", "package_install")
                or not isinstance(item.get("proposal"), str)
                or not item["proposal"].strip()
                or not isinstance(item.get("steps"), list)
                or item.get("package_request") is not None
                for item in previous
            )
        ):
            raise HTTPException(status_code=409, detail="Inconsistent approval checkpoint.")
        raw_tc = checkpoint.get("task_context")
        task_context = dict(raw_tc) if isinstance(raw_tc, dict) else {}
        if checkpoint.get("version") == 2 or "skill_snapshot" in checkpoint:
            try:
                verify_skill_snapshot(task_context, checkpoint.get("skill_snapshot"))
            except ValueError as exc:
                raise HTTPException(status_code=409, detail="Missing or inconsistent frozen skill documents.") from exc
        now = time.monotonic()
        with sessions_lock:
            _evict_sessions_locked(now=now, max_keep=None)
            runtime_session = sessions.get(session_id)
            if runtime_session is None:
                _evict_sessions_locked(now=now, max_keep=max(0, _max_sessions() - 1))
                ws_path = checkpoint.get("workspace_path")
                runtime_session = RuntimeSession(
                    session_id=session_id,
                    workspace_path=str(ws_path) if isinstance(ws_path, str) and ws_path else session_id,
                    last_accessed_monotonic=now,
                )
                sessions[session_id] = runtime_session
            else:
                if checkpoint.get("workspace_path") and checkpoint["workspace_path"] != runtime_session.workspace_path:
                    raise HTTPException(status_code=409, detail="Session workspace does not match")
                runtime_session.last_accessed_monotonic = now

        original_message = str(checkpoint.get("message") or "").strip()
        summary = str(checkpoint.get("summary") or "").strip()
        parts = [original_message or summary or "Resume the approved task."]
        if previous:
            parts.append(
                "Earlier decisions on this task, in order. Apply the user's feedback over the original proposals. "
                "Do not repeat earlier installation requests.\n" + json.dumps(previous, ensure_ascii=False)
            )
        needs_plan = (
            approval_kind == "package_install"
            and "plan" in (checkpoint.get("execution_mode"), task_context.get("execution_mode"))
            and not any(item.get("approval_kind") == "plan" for item in previous)
        )
        execution_mode = "plan" if needs_plan else "run"
        if approval_kind == "package_install" and summary:
            parts.append(f"Package request:\n{summary}")
        if approval_kind == "package_install" and isinstance(package_request, dict):
            eco = package_request.get("ecosystem") or "python"
            pkgs = package_request.get("packages") or []
            pkgs_str = ", ".join(str(p) for p in pkgs) if isinstance(pkgs, list) else str(pkgs)
            if request.action == "approve":
                parts.append(f"Approved package installation ({eco}): {pkgs_str}")
            else:
                parts.append(f"Package installation request was not approved ({eco}): {pkgs_str}")
        if request.feedback and request.feedback.strip():
            parts.append(f"User approval feedback:\n{request.feedback.strip()}")
        if approval_kind == "package_install":
            if request.action == "approve" and isinstance(package_request, dict):
                parts.append("The current package installation has been approved.")
            elif request.action == "approve":
                parts.append(
                    "The package installation approval did not include a valid package request payload. "
                    "Do not assume packages were installed; inspect the environment or report the missing request."
                )
            else:
                parts.append(
                    "Do not install unapproved packages. Adjust your approach using the user feedback and continue."
                )
        resumed_message = "\n\n".join(parts)

        raw_files = checkpoint.get("files")
        files = [str(f) for f in raw_files if isinstance(f, str)] if isinstance(raw_files, list) else []
        raw_history = checkpoint.get("history")
        history = (
            [dict(item) for item in raw_history if isinstance(item, dict)] if isinstance(raw_history, list) else []
        )
        task_context["execution_mode"] = execution_mode
        task_context["resumed_from_checkpoint"] = True
        task_context["approval_id"] = request.approval_id
        task_context.pop("approved_plan", None)
        if approval_kind == "plan":
            steps = checkpoint.get("steps")
            args = {
                "summary": summary or original_message or "Approved plan",
                "steps": [
                    {"title": step} if isinstance(step, str) else step
                    for step in (steps if isinstance(steps, list) else [])
                    if isinstance(step, (dict, str))
                ],
            }
            if isinstance(checkpoint.get("inspected_context"), dict):
                args["inspected_context"] = checkpoint["inspected_context"]
            task_context["approved_plan"] = {"args": args, "action": request.action, "feedback": request.feedback}
        if approval_kind == "package_install" and request.action == "approve" and isinstance(package_request, dict):
            task_context["approved_package_request"] = package_request
        else:
            task_context.pop("approved_package_request", None)

        delegated = StreamMessageRequest(
            message=resumed_message,
            files=files,
            history=history,
            run_id=run_id,
            task_context=task_context,
            execution_mode=execution_mode,
        )
        resumed_trace = AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Plan execution resumed from durable checkpoint.",
            metadata={
                "phase": "plan_resumed",
                "approval_id": request.approval_id,
                "action": request.action,
                "resumed_from_checkpoint": True,
            },
        )
        return _stream_session_run(session_id, delegated, initial_events=(resumed_trace,))

    @app.post("/sessions/{session_id}/runs/{run_id}/plan-approval")
    def decide_plan_approval(
        session_id: str,
        run_id: str,
        request: PlanApprovalRequest,
    ) -> dict[str, Any]:
        reply = {
            "session_id": session_id,
            "run_id": run_id,
            "approval_id": request.approval_id,
            "action": request.action,
            "accepted": False,
            "resumed": False,
        }
        with sessions_lock:
            session = sessions.get(session_id)
            if session is None:
                return reply
            session.last_accessed_monotonic = time.monotonic()
        with session.run_lock:
            if session.active_run_id is None:
                return reply
            if request.action == "release":
                if not _retire_approval(session, run_id, request.approval_id):
                    raise HTTPException(status_code=409, detail="Runtime is not idle at this approval.")
                released = session.releasing
            else:
                if session.active_run_id != run_id or session.bound_run_id != run_id or session.releasing is not None:
                    return reply
                decide = getattr(session.adapter, "decide_plan_approval", None)
                if not callable(decide):
                    return reply
                result = decide(run_id, request.approval_id, request.action, feedback=request.feedback)
                if isinstance(result, dict) and result.get("accepted") is True:
                    session.pending_approval_id = None
                    reply.update(accepted=True, resumed=result.get("resumed") is True)
                return reply
        # The generator releases its reservation under run_lock. Never wait while holding it.
        if released is None or not released.wait(timeout=5):
            raise HTTPException(status_code=503, detail="The previous approval stream is still closing.")
        return {**reply, "accepted": True}

    @app.post("/sessions/{session_id}/runs/{run_id}/cancel")
    def cancel_run(session_id: str, run_id: str, fence: bool = Query(default=False)) -> dict[str, object]:
        with sessions_lock:
            runtime_session = sessions.get(session_id)
            if runtime_session is not None:
                runtime_session.last_accessed_monotonic = time.monotonic()
        if runtime_session is None:
            # A Runtime restart loses its registry, not the Executor process.
            # Cancel the exact persisted identity without recreating/replaying it.
            executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
            if not executor_url and fence:
                return _cancel_response(
                    session_id,
                    run_id,
                    {"accepted": True, "terminated": True, "namespace_reset": False},
                )
            try:
                if executor_url:
                    exec_client = ExecutorClient(executor_url)
                    downstream = exec_client.cancel_run(run_id, fence=True) if fence else exec_client.cancel_run(run_id)
                else:
                    downstream = None
            except (OSError, RuntimeError, ValueError):
                downstream = None
            return _cancel_response(session_id, run_id, _cancel_ack(downstream))
        with runtime_session.run_lock:
            if runtime_session.last_cancelled_run_id == run_id:
                return _cancel_response(session_id, run_id, runtime_session.last_cancel_ack)
            if runtime_session.active_run_id != run_id:
                return _cancel_response(session_id, run_id, _cancel_ack())
            loop_active = runtime_session.cancel_event is not None
            if runtime_session.cancel_event is not None:
                runtime_session.cancel_event.set()
            runtime_session.cancel_ack = _merge_cancel_ack(
                runtime_session.cancel_ack,
                {"accepted": True, "terminated": False, "namespace_reset": False},
            )
            adapter = runtime_session.adapter if runtime_session.bound_run_id == run_id else None
        cancel = getattr(adapter, "cancel_run", None) if adapter is not None else None
        downstream = _cancel_ack(cancel(run_id)) if callable(cancel) else _cancel_ack()
        with runtime_session.run_lock:
            if runtime_session.active_run_id == run_id:
                runtime_session.cancel_ack = _merge_cancel_ack(runtime_session.cancel_ack, downstream)
                if loop_active:
                    # The reservation stays active until the stream generator
                    # proves no further model work can execute.
                    visible_ack = dict(runtime_session.cancel_ack)
                    visible_ack["terminated"] = False
                    return _cancel_response(session_id, run_id, visible_ack)
                if runtime_session.cancel_ack["terminated"]:
                    runtime_session.last_cancelled_run_id = run_id
                    runtime_session.last_cancel_ack = dict(runtime_session.cancel_ack)
                    runtime_session.active_run_id = None
                    runtime_session.bound_run_id = None
                    runtime_session.cancel_ack = _cancel_ack()
                    return _cancel_response(session_id, run_id, runtime_session.last_cancel_ack)
                return _cancel_response(session_id, run_id, runtime_session.cancel_ack)
            if runtime_session.last_cancelled_run_id == run_id:
                runtime_session.last_cancel_ack = _merge_cancel_ack(runtime_session.last_cancel_ack, downstream)
                return _cancel_response(session_id, run_id, runtime_session.last_cancel_ack)
        return _cancel_response(session_id, run_id, _cancel_ack())

    _EXACT_EXECUTOR_PROXY_PATHS = frozenset(
        {
            "health",
            "metrics",
            "environments",
            "profiles",
            "environment",
            "execute",
            "execute/stream",
        }
    )
    _PARAM_EXECUTOR_PROXY_PATTERNS = (
        re.compile(r"^envs/[A-Za-z0-9._-]+/packages(?:/stream)?$"),
        re.compile(r"^runs/[A-Za-z0-9._-]+/cancel$"),
    )

    def _is_allowed_executor_proxy_path(clean_subpath: str) -> bool:
        if not clean_subpath or ".." in clean_subpath or any(ch in clean_subpath for ch in ("\r", "\n", "?", "#")):
            return False
        if clean_subpath in _EXACT_EXECUTOR_PROXY_PATHS:
            return True
        return any(pattern.fullmatch(clean_subpath) is not None for pattern in _PARAM_EXECUTOR_PROXY_PATTERNS)

    @app.get("/executor-proxy/{subpath:path}")
    @app.post("/executor-proxy/{subpath:path}")
    @app.delete("/executor-proxy/{subpath:path}")
    async def executor_network_bridge(subpath: str, request: Request) -> Response:
        """One-way bridge from app-net (fusion-api) to executor-net (executor)."""
        executor_base = os.environ.get("BIOMNI_EXECUTOR_URL", "").strip().rstrip("/")
        if not executor_base:
            raise HTTPException(status_code=503, detail="Executor URL is not configured on runtime")
        clean_subpath = subpath.lstrip("/")
        if not _is_allowed_executor_proxy_path(clean_subpath):
            raise HTTPException(status_code=403, detail="Disallowed executor proxy path")
        qs = request.url.query
        target_url = f"{executor_base}/{clean_subpath}" + (f"?{qs}" if qs else "")
        body_bytes = await request.body()
        accept_hdr = request.headers.get("accept", "")
        is_stream = "text/event-stream" in accept_hdr or clean_subpath.endswith("/stream")
        headers: dict[str, str] = {}
        if body_bytes:
            headers["Content-Type"] = request.headers.get("content-type", "application/json")
        if accept_hdr:
            headers["Accept"] = accept_hdr
        direct_opener = urllib_request.build_opener(urllib_request.ProxyHandler({}))

        upstream_req = urllib_request.Request(
            target_url,
            data=body_bytes if body_bytes else None,
            headers=headers,
            method=request.method,
        )

        if is_stream:
            try:
                raw_resp = await anyio.to_thread.run_sync(lambda: direct_opener.open(upstream_req, timeout=600))
            except urllib_error.HTTPError as exc:
                err_body = await anyio.to_thread.run_sync(exc.read)
                ct = exc.headers.get("Content-Type", "application/json") if exc.headers else "application/json"
                return Response(content=err_body, status_code=exc.code, media_type=ct)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Executor bridge transport error: {exc}") from exc

            def _iter_upstream() -> Iterator[bytes]:
                with raw_resp as upstream_resp:
                    while True:
                        # read() can block across HTTP chunks until its entire buffer fills.
                        chunk = upstream_resp.read1(4096)
                        if not chunk:
                            break
                        yield chunk

            return StreamingResponse(
                _iter_upstream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        def _sync_proxy_call() -> tuple[int, bytes, str]:
            try:
                with direct_opener.open(upstream_req, timeout=330) as upstream_resp:
                    resp_body = upstream_resp.read()
                    ct = upstream_resp.headers.get("Content-Type", "application/json")
                    return int(upstream_resp.status), resp_body, ct
            except urllib_error.HTTPError as exc:
                err_body = exc.read()
                ct = exc.headers.get("Content-Type", "application/json") if exc.headers else "application/json"
                return int(exc.code), err_body, ct

        try:
            status_code, resp_body, ct = await anyio.to_thread.run_sync(_sync_proxy_call)
            return Response(content=resp_body, status_code=status_code, media_type=ct)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Executor bridge transport error: {exc}") from exc

    return app


_KEEPALIVE_SENTINEL = object()
_DEFAULT_SSE_KEEPALIVE_SECONDS = 25.0
_DEFAULT_MAX_SESSIONS = 64
_DEFAULT_SESSION_TTL_SECONDS = 7200.0


def _max_sessions() -> int:
    raw = os.environ.get("BIOMNI_RUNTIME_MAX_SESSIONS", "").strip()
    if not raw:
        return _DEFAULT_MAX_SESSIONS
    try:
        value = int(raw)
        return value if value >= 1 else _DEFAULT_MAX_SESSIONS
    except ValueError:
        return _DEFAULT_MAX_SESSIONS


def _session_ttl_seconds() -> float:
    raw = os.environ.get("BIOMNI_RUNTIME_SESSION_TTL_SECONDS", "").strip()
    if not raw:
        return _DEFAULT_SESSION_TTL_SECONDS
    try:
        value = float(raw)
        return value if value > 0 else _DEFAULT_SESSION_TTL_SECONDS
    except ValueError:
        return _DEFAULT_SESSION_TTL_SECONDS


def _sse_keepalive_seconds() -> float:
    raw = os.environ.get("BIOMNI_RUNTIME_SSE_KEEPALIVE_SECONDS", "").strip()
    if not raw:
        return _DEFAULT_SSE_KEEPALIVE_SECONDS
    try:
        value = float(raw)
        return value if value > 0 else _DEFAULT_SSE_KEEPALIVE_SECONDS
    except ValueError:
        return _DEFAULT_SSE_KEEPALIVE_SECONDS


def _iter_with_keepalive(
    source: Iterator[AgentEvent],
    *,
    cancel_event: threading.Event,
    keepalive_seconds: float,
) -> Generator[Any, None, None]:
    item_queue: queue.Queue[tuple[str, Any, threading.Event | None]] = queue.Queue()
    stop_event = threading.Event()
    pending_consumed: threading.Event | None = None

    def _produce() -> None:
        try:
            for item in source:
                consumed = threading.Event()
                item_queue.put(("event", item, consumed))
                while not consumed.wait(timeout=0.05):
                    if stop_event.is_set():
                        return
                if stop_event.is_set():
                    return
        except BaseException as exc:
            item_queue.put(("error", exc, None))
        finally:
            close_fn = getattr(source, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
            item_queue.put(("done", None, None))

    producer = threading.Thread(target=_produce, daemon=True)
    producer.start()
    try:
        while True:
            try:
                kind, payload, consumed = item_queue.get(timeout=keepalive_seconds)
            except queue.Empty:
                yield _KEEPALIVE_SENTINEL
                continue
            if kind == "event":
                pending_consumed = consumed
                yield payload
                if pending_consumed is not None:
                    pending_consumed.set()
                    pending_consumed = None
            elif kind == "error":
                raise payload
            else:
                break
    finally:
        stop_event.set()
        if pending_consumed is not None:
            pending_consumed.set()
        producer.join(timeout=1.0)


def _format_sse(event: AgentEvent) -> str:
    return f"event: {event.type}\ndata: {json.dumps(event.to_dict(), ensure_ascii=False)}\n\n"


def _resolve_env_id(task_context: dict[str, Any] | None) -> str | None:
    if not isinstance(task_context, dict):
        return None
    raw = task_context.get("env_id") or task_context.get("project_id")
    return str(raw).strip() if raw else None


def _fetch_project_env(adapter: Any, env_id: str | None) -> dict[str, Any] | None:
    if not env_id:
        return None
    executor_client = getattr(adapter, "executor_client", None)
    list_packages = getattr(executor_client, "list_project_packages", None)
    if not callable(list_packages):
        return None
    try:
        report = list_packages(env_id)
    except Exception:
        return None
    return report if isinstance(report, dict) else None


def _provenance_event(tracker: RunProvenanceTracker, *, session_id: str, run_id: str) -> AgentEvent:
    return AgentEvent(
        type="trace",
        session_id=session_id,
        run_id=run_id,
        content="Runtime provenance recorded.",
        metadata={"phase": "runtime_provenance", "provenance": tracker.snapshot()},
    )


app = create_app()


def _stream_adapter_message(
    adapter: Any,
    message: str,
    *,
    files: list[str],
    history: list[dict[str, str]],
    task_context: dict[str, Any] | None = None,
    execution_mode: str = "run",
) -> Iterator[AgentEvent]:
    """Pass history to current adapters without breaking legacy adapter implementations."""

    stream_message = adapter.stream_message
    try:
        parameters = inspect.signature(stream_message).parameters.values()
        parameters = list(parameters)
        accepts_kwargs = any(parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters)
        accepts_history = accepts_kwargs or any(parameter.name == "history" for parameter in parameters)
        accepts_task_context = accepts_kwargs or any(parameter.name == "task_context" for parameter in parameters)
        accepts_execution_mode = accepts_kwargs or any(parameter.name == "execution_mode" for parameter in parameters)
    except (TypeError, ValueError):
        accepts_history = True
        accepts_task_context = True
        accepts_execution_mode = True
    kwargs: dict[str, Any] = {"files": files}
    if accepts_history:
        kwargs["history"] = history
    documents = None
    if task_context is not None and DOCUMENTS_KEY in task_context:
        task_context = dict(task_context)
        documents = task_context.pop(DOCUMENTS_KEY)
    if accepts_task_context:
        kwargs["task_context"] = task_context
    if accepts_execution_mode:
        kwargs["execution_mode"] = execution_mode
    # Bind inside the keepalive producer thread, across the adapter's lazy iteration.
    token = run_documents.set(documents)
    try:
        yield from stream_message(message, **kwargs)
    finally:
        run_documents.reset(token)
