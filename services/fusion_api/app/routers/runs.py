"""Plan, tasks, runs, plan-approval, and SSE message streaming routes (/api/v1)."""

import logging
import threading
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from biomni.agent.events import AgentEvent, error_event, plan_approved, plan_rejected
from biomni.agent.executor_client import tenant_uid_for_user
from biomni.agent.failure_tracker import sanitize_failure_message
from biomni.governance.contract import StudyDesign
from biomni.memory import GovernedMemoryService, MemoryRecallQuery
from biomni.model_profiles import resolve_model_profile
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from services.fusion_api.app.governance_pipeline import (
    persist_session_evidence,
    prepare_confirmed_design,
)
from services.fusion_api.app.main_models import (
    ChatSession,
    EventRecord,
    RunRecord,
    StoredMessage,
)
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.run_evidence import latest_analysis_run
from services.fusion_api.app.run_manager import (
    RunManager,
    format_sse_record,
    resolve_after_sequence,
)
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance
from services.fusion_api.app.schemas import ChatMessageRequest, PlanApprovalDecisionRequest
from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")


def build_runs_router(
    *,
    storage: FusionStorage,
    run_manager: RunManager,
    artifact_workspace_root: Path,
    runtime_budget_seconds: float,
    heartbeat_seconds: float,
    make_runtime_client: Callable[[], Any],
    make_orchestrator_tools: Callable[[ChatSession], dict[str, Any]],
    cancel_active_runtime_stream: Callable[[str, str], dict[str, bool]],
    decide_active_runtime_plan_approval: Callable[..., dict[str, Any]],
    settle_requested_cancellations: Callable[[ChatSession], None],
    request_interrupted_run_cancellation: Callable[[str, str, str, str], None],
    main_helpers: dict[str, Any],
    worker_instance_id: str | None = None,
) -> APIRouter:
    router = APIRouter(tags=["runs"])
    _current_user = main_helpers["_current_user"]
    _get_session_or_404 = main_helpers["_get_session_or_404"]
    _get_session_meta_or_404 = main_helpers["_get_session_meta_or_404"]
    _append_control_event = main_helpers["_append_control_event"]
    _has_cancellation_request = main_helpers["_has_cancellation_request"]
    _ensure_workspace_dir = main_helpers["_ensure_workspace_dir"]
    _use_fusion_orchestrator = main_helpers["_use_fusion_orchestrator"]
    _use_model_tool_loop = main_helpers["_use_model_tool_loop"]
    _suppress_lifecycle_noise = main_helpers["_suppress_lifecycle_noise"]
    _active_plan_steps = main_helpers["_active_plan_steps"]
    _artifact_from_event = main_helpers["_artifact_from_event"]
    _event_with_run_id = main_helpers["_event_with_run_id"]
    _has_analysis_evidence = main_helpers["_has_analysis_evidence"]
    _is_lifecycle_noise_event = main_helpers["_is_lifecycle_noise_event"]
    _is_registered_input_artifact = main_helpers["_is_registered_input_artifact"]
    _is_runtime_provenance_event = main_helpers["_is_runtime_provenance_event"]
    _plan_to_dict = main_helpers["_plan_to_dict"]
    _safe_artifact_file = main_helpers["_safe_artifact_file"]
    _sanitize_runtime_event = main_helpers["_sanitize_runtime_event"]
    _stream_runtime_events_with_recovery = main_helpers["_stream_runtime_events_with_recovery"]
    _stream_with_runtime_heartbeats = main_helpers["_stream_with_runtime_heartbeats"]
    _title_from_message = main_helpers["_title_from_message"]
    _workspace_file_snapshot = main_helpers["_workspace_file_snapshot"]
    _run_workspace_snapshot = main_helpers["_run_workspace_snapshot"]

    async def _stream_run_sse(
        session_id: str,
        run_id: str,
        *,
        after_sequence: int = 0,
    ) -> AsyncIterator[str]:
        async for record in run_manager.subscribe(
            storage,
            session_id,
            run_id,
            after_sequence=after_sequence,
        ):
            yield format_sse_record(record)

    def _deduplicate_session_title(session: ChatSession, candidate: str) -> str:
        base = candidate.strip() or "Untitled session"
        try:
            siblings = (
                storage.list_sessions_for_user(session.owner_user_id, project_id=session.project_id)
                if session.owner_user_id
                else storage.list_sessions(project_id=session.project_id)
            )
        except Exception:
            siblings = []
        taken = {item.title.strip() for item in siblings if item.id != session.id and item.title and item.title.strip()}
        if base not in taken:
            return base
        index = 2
        while f"{base} ({index})" in taken:
            index += 1
        return f"{base} ({index})"

    def _schedule_async_title_generation(session: ChatSession, prompt: str, initial_title: str) -> None:
        try:
            runtime_client = make_runtime_client()
        except Exception:
            return
        generate_title = getattr(runtime_client, "generate_title", None)
        if not callable(generate_title):
            return

        def _worker() -> None:
            try:
                generated = generate_title(prompt)
                if not isinstance(generated, str) or not generated.strip():
                    return
                current = storage.get_session(session.id)
                if current is None or current.title != initial_title:
                    return
                unique_title = _deduplicate_session_title(current, generated.strip())
                storage.update_session_title(session.id, unique_title)
            except Exception:
                return

        threading.Thread(
            target=_worker,
            name=f"session-title-{session.id[:12]}",
            daemon=True,
        ).start()

    def _sse_headers(run_id: str) -> dict[str, str]:
        return {
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Run-Id": run_id,
        }

    def _commit_terminal_state(
        session_id: str,
        run_id: str,
        *,
        ok: bool,
        error_summary: str | None,
        interrupted: bool,
        plan_rejected_run: bool,
        cancellation_requested: bool,
        final_cancellation_ack: dict[str, Any] | None,
        finalization_error: AgentEvent | None,
        pending_done: AgentEvent | None,
        resumed: bool = False,
    ) -> None:
        """Persist terminal events before flipping run status so readers never see a terminal run without `done`."""
        with run_manager.cancel_guard(run_id):
            current_run = storage.get_run(session_id, run_id)
            transition: tuple[str, str, str | None] | None = None
            cancellation_event: AgentEvent | None = None
            cache_warning: AgentEvent | None = None

            if current_run and current_run.status in {"running", "awaiting_approval"}:
                if plan_rejected_run:
                    transition = ("cancel", "cancelled", error_summary or "Plan rejected by user.")
                elif cancellation_requested and final_cancellation_ack is not None:
                    if final_cancellation_ack["terminated"]:
                        cancellation_summary = error_summary if interrupted else "Cancelled by user."
                        transition = ("cancel", "cancelled", cancellation_summary)
                        cancellation_event = AgentEvent(
                            type="run_cancelled",
                            session_id=session_id,
                            run_id=run_id,
                            content=cancellation_summary,
                            metadata={
                                "cancelled_by": "runtime_interruption" if interrupted else "user",
                                **final_cancellation_ack,
                            },
                        )
                    elif not final_cancellation_ack["accepted"] and not interrupted:
                        transition = ("complete", "completed" if ok else "failed", error_summary)
                else:
                    transition = ("complete", "completed" if ok else "failed", error_summary)

            if (
                transition is not None
                and transition[1] == "completed"
                and current_run is not None
                and "governance" in current_run.metadata
            ):
                try:
                    persist_session_evidence(storage, session_id, current_run.metadata["governance"])
                except Exception:
                    label = "resumed run" if resumed else "run"
                    _logger.exception("Secondary session summary sync failed for %s %s", label, run_id)
                    cache_warning = AgentEvent(
                        type="trace",
                        session_id=session_id,
                        run_id=run_id,
                        content="Analysis completed; session summary sync failed. Frozen run evidence remains available.",
                        metadata={"phase": "session_cache_sync_failed", "non_authoritative": True},
                    )

            final_status: str | None = (
                transition[1]
                if transition is not None
                else (
                    current_run.status
                    if current_run is not None and current_run.status not in {"running", "awaiting_approval"}
                    else None
                )
            )

            terminal_events: list[AgentEvent] = []
            if finalization_error is not None:
                terminal_events.append(finalization_error)
            if cancellation_event is not None:
                terminal_events.append(cancellation_event)
            if cache_warning is not None:
                terminal_events.append(cache_warning)
            if (pending_done is not None or not ok) and final_status is not None:
                done_meta: dict[str, Any] = {
                    **(pending_done.metadata if pending_done else {}),
                    "ok": bool(final_status == "completed" and ok),
                }
                if plan_rejected_run:
                    done_meta["rejected"] = True
                terminal_events.append(
                    AgentEvent(
                        type="done",
                        session_id=session_id,
                        run_id=run_id,
                        metadata=done_meta,
                    )
                )

            for event in terminal_events:
                _apply_plan_event(storage, session_id, event)
                _append_control_event(storage, session_id, run_id, event)

            if transition is not None:
                kind, target_status, target_summary = transition
                if kind == "cancel":
                    storage.cancel_run(session_id, run_id, error_summary=target_summary)
                else:
                    storage.complete_run(
                        session_id,
                        run_id,
                        status=target_status,
                        error_summary=target_summary,
                    )

            if terminal_events or transition is not None:
                run_manager.notify(run_id)

    def _record_fallback_cancelled_event_if_missing(
        session_id: str,
        run_id: str,
        error_summary: str,
    ) -> None:
        if _has_cancellation_request(storage, session_id, run_id):
            return
        if any(existing.type == "run_cancelled" for existing in storage.list_events(session_id, run_id)):
            return
        fallback = AgentEvent(
            type="run_cancelled",
            session_id=session_id,
            run_id=run_id,
            content=error_summary,
            metadata={"cancelled_by": "user"},
        )
        _append_control_event(storage, session_id, run_id, fallback)
        run_manager.notify(run_id)

    @router.get("/api/v1/sessions/{session_id}/plan")
    def get_plan(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return _plan_to_dict(session)

    @router.get("/api/v1/sessions/{session_id}/tasks")
    def get_tasks(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"tasks": [step.to_dict() for step in _active_plan_steps(session)]}

    @router.delete("/api/v1/sessions/{session_id}/tasks/{task_id}", status_code=204)
    def archive_task(session_id: str, task_id: str) -> Response:
        _get_session_meta_or_404(storage, session_id)
        if not storage.archive_task_for_user(session_id, task_id, _current_user()):
            raise HTTPException(status_code=404, detail="Task not found")
        return Response(status_code=204)

    @router.get("/api/v1/sessions/{session_id}/runs")
    def list_runs(session_id: str) -> dict[str, Any]:
        settle_requested_cancellations(_get_session_meta_or_404(storage, session_id))
        return {"runs": [run.to_dict() for run in storage.list_runs(session_id)]}

    @router.post("/api/v1/sessions/{session_id}/runs/{run_id}/cancel", status_code=202)
    def cancel_run(session_id: str, run_id: str) -> dict[str, Any]:
        session = _get_session_meta_or_404(storage, session_id)
        run = storage.get_run(session_id, run_id)
        if run is None or run.status not in {"running", "awaiting_approval"}:
            raise HTTPException(status_code=404, detail="Running run not found")
        requested_event = AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Cancellation requested; waiting for execution termination.",
            metadata={"cancelled_by": "user", "phase": "cancellation_requested"},
        )
        _append_control_event(storage, session_id, run_id, requested_event)
        run_manager.notify(run_id)
        acknowledgement = cancel_active_runtime_stream(session_id, run_id)
        if not acknowledgement["accepted"]:
            rejected_event = AgentEvent(
                type="trace",
                session_id=session_id,
                run_id=run_id,
                content="Runtime did not confirm cancellation; the run remains active.",
                metadata={"cancelled_by": "user", "phase": "cancellation_rejected", **acknowledgement},
            )
            _append_control_event(storage, session_id, run_id, rejected_event)
            run_manager.notify(run_id)
            raise HTTPException(status_code=503, detail="Runtime did not confirm cancellation; the run remains active.")
        if acknowledgement["terminated"]:
            with run_manager.cancel_guard(run_id):
                cancelled = storage.cancel_run(session_id, run_id, error_summary="Cancelled by user.")
                run = cancelled or storage.get_run(session_id, run_id) or run
                event = AgentEvent(
                    type="run_cancelled",
                    session_id=session_id,
                    run_id=run_id,
                    content="Run cancelled by user.",
                    metadata={"cancelled_by": "user", **acknowledgement},
                )
                if cancelled is not None:
                    main_helpers["_reconcile_workspace_artifacts"](
                        storage,
                        session,
                        artifact_workspace_root,
                        _run_workspace_snapshot(run.metadata),
                        run_id=run_id,
                    )
                    _append_control_event(storage, session_id, run_id, event)
                run_manager.request_cancel(run_id)
        else:
            event = AgentEvent(
                type=requested_event.type,
                session_id=session_id,
                run_id=run_id,
                content=requested_event.content,
                metadata={**requested_event.metadata, **acknowledgement},
            )
            run_manager.notify(run_id)
        return {
            "run": run.to_dict(),
            "event": event.to_dict(),
            "runtime_terminated": acknowledgement["terminated"],
            **acknowledgement,
        }

    @router.get("/api/v1/sessions/{session_id}/runs/{run_id}")
    def get_run(session_id: str, run_id: str) -> dict[str, Any]:
        settle_requested_cancellations(_get_session_meta_or_404(storage, session_id))
        run = storage.get_run_for_user(session_id, run_id, _current_user())
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return {
            "run": run.to_dict(),
            "events": [event.to_dict() for event in storage.list_events_for_user(session_id, _current_user(), run_id)],
        }

    @router.get(
        "/api/v1/sessions/{session_id}/runs/{run_id}/stream",
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    async def stream_run(
        session_id: str,
        run_id: str,
        request: Request,
        after_sequence: int | None = None,
    ) -> StreamingResponse:
        session = _get_session_meta_or_404(storage, session_id)
        settle_requested_cancellations(session)
        run = storage.get_run_for_user(session_id, run_id, _current_user())
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        try:
            cursor = resolve_after_sequence(after_sequence, request.headers.get("last-event-id"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return StreamingResponse(
            _stream_run_sse(session_id, run_id, after_sequence=cursor),
            media_type="text/event-stream",
            headers=_sse_headers(run_id),
        )

    @router.get("/api/v1/sessions/{session_id}/plan-approval")
    def get_plan_approval(session_id: str) -> dict[str, Any]:
        _get_session_meta_or_404(storage, session_id)
        approval = storage.get_plan_approval(session_id)
        return {"approval": approval.to_dict() if approval is not None else {"status": "idle"}}

    @router.post("/api/v1/sessions/{session_id}/runs/{run_id}/plan-approval")
    def decide_plan_approval(session_id: str, run_id: str, request: PlanApprovalDecisionRequest) -> dict[str, Any]:
        session = _get_session_meta_or_404(storage, session_id)
        run = storage.get_run_for_user(session_id, run_id, _current_user())
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        action = request.action
        decision = "approved" if action in {"approve", "edit_and_resume"} else "rejected"
        feedback = (
            sanitize_failure_message(request.feedback.strip())
            if request.feedback and request.feedback.strip()
            else None
        )
        pending = storage.get_plan_approval(session_id)
        if pending is None or pending.approval_id != request.approval_id:
            raise HTTPException(status_code=404, detail="Plan approval not found")
        if pending.status != "pending":
            raise HTTPException(status_code=409, detail="Plan approval is not pending")
        has_live_decide = False
        resume_fn = None
        try:
            rt_client = make_runtime_client()
            has_live_decide = callable(getattr(rt_client, "decide_plan_approval", None))
            candidate_resume = getattr(rt_client, "resume_run", None)
            if callable(candidate_resume):
                resume_fn = candidate_resume
        except Exception:
            has_live_decide = False
            resume_fn = None
        runtime_ack = decide_active_runtime_plan_approval(
            session_id,
            run_id,
            request.approval_id,
            action,
            feedback=feedback,
        )
        checkpoint_to_resume: dict[str, Any] | None = None
        if (
            decision == "approved"
            and has_live_decide
            and run.status == "awaiting_approval"
            and not runtime_ack.get("accepted")
        ):
            saved_checkpoint = storage.get_run_checkpoint(session_id, run_id)
            if saved_checkpoint is not None and resume_fn is not None and not run_manager.is_active(run_id):
                checkpoint_to_resume = saved_checkpoint
            else:
                expired = storage.decide_plan_approval(
                    session_id,
                    request.approval_id,
                    status="expired",
                    reason="Runtime is no longer awaiting this approval.",
                )
                if expired is None:
                    raise HTTPException(status_code=409, detail="Plan approval is not pending")
                storage.cancel_run(
                    session_id,
                    run_id,
                    error_summary="Approval gate expired on runtime; please retry.",
                )
                run_manager.notify(run_id)
                raise HTTPException(
                    status_code=409,
                    detail="Runtime is no longer awaiting this approval; the session has been unlocked for retry.",
                )
        approval = storage.decide_plan_approval(
            session_id,
            request.approval_id,
            status=decision,
            reason=feedback,
        )
        if approval is None:
            current = storage.get_plan_approval(session_id)
            if current is not None and current.approval_id == request.approval_id:
                raise HTTPException(status_code=409, detail="Plan approval is not pending")
            raise HTTPException(status_code=404, detail="Plan approval not found")
        resumed = bool(runtime_ack.get("resumed")) or checkpoint_to_resume is not None
        emit_post_restart_rejected_done = False
        if decision == "approved":
            storage.update_run_status(session_id, run_id, status="running")
            storage.touch_run_heartbeat(session_id, run_id, worker_instance_id=worker_instance_id)
            if checkpoint_to_resume is not None:
                storage.save_run_checkpoint(session_id, run_id, None)
            event = plan_approved(
                request.approval_id,
                action=action,
                feedback=feedback,
                resumed=resumed,
                session_id=session_id,
                run_id=run_id,
            )
        else:
            event = plan_rejected(
                request.approval_id,
                reason=feedback,
                feedback=feedback,
                session_id=session_id,
                run_id=run_id,
            )
            current_run = storage.get_run(session_id, run_id)
            if current_run is not None and current_run.status == "awaiting_approval":
                default_reject_reason = (
                    "Package installation rejected by user."
                    if approval.metadata.get("approval_kind") == "package_install"
                    else "Plan rejected by user."
                )
                cancelled_run = storage.cancel_run(
                    session_id,
                    run_id,
                    error_summary=feedback or default_reject_reason,
                )
                if cancelled_run is not None and not run_manager.is_active(run_id):
                    emit_post_restart_rejected_done = True
        record = _append_control_event(storage, session_id, run_id, event)
        if emit_post_restart_rejected_done:
            _append_control_event(
                storage,
                session_id,
                run_id,
                AgentEvent(
                    type="done",
                    session_id=session_id,
                    run_id=run_id,
                    metadata={"ok": False, "rejected": True},
                ),
            )
        run_manager.notify(run_id)
        if checkpoint_to_resume is not None and resume_fn is not None:
            normalized_checkpoint = dict(checkpoint_to_resume)
            raw_tc = normalized_checkpoint.get("task_context")
            tc = dict(raw_tc) if isinstance(raw_tc, dict) else {}
            tc.setdefault("tenant_uid", tenant_uid_for_user(session.owner_user_id))
            normalized_checkpoint["task_context"] = tc
            _start_checkpoint_resume(
                session=session,
                run_id=run_id,
                approval_id=request.approval_id,
                action=action,
                feedback=feedback,
                checkpoint=normalized_checkpoint,
                resume_fn=resume_fn,
            )
        updated_run = storage.get_run(session_id, run_id)
        return {
            "approval": approval.to_dict(),
            "event": record.to_dict(),
            "run": updated_run.to_dict() if updated_run is not None else None,
            "action": action,
            "resumed": resumed,
        }

    def _start_checkpoint_resume(
        *,
        session: ChatSession,
        run_id: str,
        approval_id: str,
        action: str,
        feedback: str | None,
        checkpoint: dict[str, Any],
        resume_fn: Callable[..., Any],
    ) -> None:
        session_id = session.id
        workspace_before = (
            dict(checkpoint["workspace_before"])
            if isinstance(checkpoint.get("workspace_before"), dict)
            else _workspace_file_snapshot(artifact_workspace_root, session)
        )
        suppress_lifecycle_noise = bool(checkpoint.get("suppress_lifecycle_noise", False))

        def resume_worker(cancel_event: threading.Event) -> None:
            final_content: str | None = None
            assistant_delta_parts: list[str] = []
            ok = True
            error_summary: str | None = None
            pending_done: AgentEvent | None = None
            finalization_error: AgentEvent | None = None
            interrupted = False
            plan_rejected_run = False
            last_heartbeat_mono = 0.0

            def _maybe_touch_heartbeat(*, force: bool = False) -> None:
                nonlocal last_heartbeat_mono
                now_mono = time.monotonic()
                if force or (now_mono - last_heartbeat_mono) >= 2.0:
                    storage.touch_run_heartbeat(session_id, run_id, worker_instance_id=worker_instance_id)
                    last_heartbeat_mono = now_mono

            try:
                _maybe_touch_heartbeat(force=True)
                runtime_events = resume_fn(
                    session_id,
                    run_id,
                    approval_id=approval_id,
                    action=action,
                    feedback=feedback,
                    checkpoint=checkpoint,
                )
                for event in _stream_with_runtime_heartbeats(
                    runtime_events,
                    session_id=session_id,
                    run_id=run_id,
                    heartbeat_seconds=heartbeat_seconds,
                    max_seconds=runtime_budget_seconds,
                    cancel_event=cancel_event,
                    is_paused=lambda: (
                        (active_run := storage.get_run(session_id, run_id)) is not None
                        and active_run.status == "awaiting_approval"
                    ),
                ):
                    _maybe_touch_heartbeat(force=event.type in {"heartbeat", "enter_plan_mode"})
                    if _has_cancellation_request(storage, session_id, run_id):
                        acknowledgement = cancel_active_runtime_stream(session_id, run_id)
                        if acknowledgement["terminated"]:
                            with run_manager.cancel_guard(run_id):
                                cancelled = storage.cancel_run(session_id, run_id, error_summary="Cancelled by user.")
                                if cancelled is not None:
                                    cancelled_event = AgentEvent(
                                        type="run_cancelled",
                                        session_id=session_id,
                                        run_id=run_id,
                                        content="Run cancelled by user.",
                                        metadata={"cancelled_by": "user", **acknowledgement},
                                    )
                                    _append_control_event(storage, session_id, run_id, cancelled_event)
                                    run_manager.notify(run_id)
                    current_run = storage.get_run(session_id, run_id)
                    if current_run and current_run.status == "cancelled":
                        ok = False
                        error_summary = current_run.error_summary or "Run cancelled by user."
                        approval_state = storage.get_plan_approval(session_id)
                        if (
                            approval_state is not None
                            and approval_state.run_id == run_id
                            and approval_state.status == "rejected"
                        ):
                            plan_rejected_run = True
                            break
                        cancel_active_runtime_stream(session_id, run_id)
                        _record_fallback_cancelled_event_if_missing(session_id, run_id, error_summary)
                        break
                    event = _sanitize_runtime_event(event)
                    event = _event_with_run_id(event, run_id)
                    if _is_runtime_provenance_event(event):
                        provenance = normalize_runtime_provenance(event.metadata.get("provenance"), run_id=run_id)
                        event_metadata = dict(event.metadata)
                        if provenance is None:
                            event_metadata.pop("provenance", None)
                            event_metadata["provenance_status"] = "not_reported"
                        else:
                            event_metadata["provenance"] = provenance
                        event = AgentEvent(
                            type=event.type,
                            session_id=event.session_id,
                            run_id=event.run_id,
                            content=event.content,
                            metadata=event_metadata,
                            timestamp=event.timestamp,
                        )
                        current_run = storage.get_run(session_id, run_id)
                        if (
                            provenance is not None
                            and current_run is not None
                            and "provenance" not in current_run.metadata
                        ):
                            storage.save_run_snapshot(session_id, run_id, key="provenance", snapshot=provenance)
                    if suppress_lifecycle_noise and _is_lifecycle_noise_event(event):
                        continue
                    event_metadata = event.metadata or {}
                    error_code = event_metadata.get("error_code")
                    if event.type == "done":
                        pending_done = event
                        if event.metadata.get("rejected") is True:
                            plan_rejected_run = True
                            ok = False
                        elif event.metadata.get("ok") is False:
                            ok = False
                        continue
                    _apply_plan_event(storage, session_id, event)
                    if event.type == "enter_plan_mode":
                        storage.update_run_status(session_id, run_id, status="awaiting_approval")
                        nested_checkpoint = {
                            **checkpoint,
                            "approval_id": event_metadata.get("approval_id"),
                            "approval_kind": event_metadata.get("approval_kind") or "plan",
                            "plan_id": event_metadata.get("plan_id"),
                            "summary": event.content or "",
                            "steps": event_metadata.get("steps") or [],
                            "package_request": event_metadata.get("package_request"),
                        }
                        storage.save_run_checkpoint(session_id, run_id, nested_checkpoint)
                    elif event.type == "trace" and event_metadata.get("phase") == "plan_rejected_terminated":
                        plan_rejected_run = True
                        ok = False
                        error_summary = str(event_metadata.get("feedback") or "Plan rejected by user.")
                    elif event.type == "error" and error_code == "plan_approval_timeout":
                        timeout_approval_id = str(event_metadata.get("approval_id") or "")
                        if timeout_approval_id:
                            storage.decide_plan_approval(
                                session_id,
                                timeout_approval_id,
                                status="expired",
                                reason="Plan approval timed out.",
                            )
                    if event.type == "artifact_created":
                        stored_session = storage.get_session(session_id) or session
                        if _is_registered_input_artifact(event, stored_session):
                            continue
                        artifact = _artifact_from_event(event)
                        if artifact is not None:
                            source_path = artifact.path
                            artifact = main_helpers["_snapshot_run_artifact"](
                                artifact_workspace_root,
                                session,
                                artifact,
                                run_id,
                            )
                            if artifact is None:
                                continue
                            existing = next(
                                (item for item in stored_session.artifacts if item.path == artifact.path), None
                            )
                            if existing is not None:
                                continue
                            storage.add_file(session_id, artifact, kind="artifact")
                            event = AgentEvent(
                                type=event.type,
                                session_id=event.session_id,
                                run_id=run_id,
                                content=event.content,
                                metadata={**(event.metadata or {}), **artifact.to_dict(), "source_path": source_path},
                                timestamp=event.timestamp,
                            )
                    payload = event.to_dict()
                    if event.type in {"error", "failure_converged"}:
                        ok = False
                        error_summary = (
                            event.content or event.metadata.get("error_code")
                            if isinstance(event.metadata, dict)
                            else event.content
                        )
                        if error_code in {
                            "runtime_unavailable",
                            "protocol_error",
                            "runtime_stream_timeout",
                            "executor_stream_incomplete",
                            "executor_execution_failed",
                            "executor_profile_runner_unavailable",
                        }:
                            interrupted = True
                            request_interrupted_run_cancellation(
                                session_id,
                                run_id,
                                error_summary or "Runtime stream interrupted.",
                                "runtime_interruption",
                            )
                            run_manager.notify(run_id)
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=event.type,
                            payload=payload,
                            error_summary=error_summary if event.type in {"error", "failure_converged"} else None,
                            metadata=dict(event.metadata or {}),
                            created_at=event.timestamp,
                        )
                    )
                    if event.type == "final_answer" and event.content:
                        final_content = event.content
                    if event.type == "assistant_delta" and event.content:
                        assistant_delta_parts.append(event.content)
                    run_manager.notify(run_id)

                current_run = storage.get_run(session_id, run_id)
                if plan_rejected_run:
                    ok = False
                    error_summary = (
                        error_summary
                        or (current_run.error_summary if current_run else None)
                        or "Plan rejected by user."
                    )
                elif cancel_event.is_set() or (current_run is not None and current_run.status == "cancelled"):
                    ok = False
                    error_summary = (current_run.error_summary if current_run else None) or "Run cancelled by user."
                    _record_fallback_cancelled_event_if_missing(session_id, run_id, error_summary)
                elif ok and not final_content and not assistant_delta_parts:
                    raise RuntimeError("Runtime ended without an answer.")
            except Exception as exc:
                ok = False
                error_summary = sanitize_failure_message(str(exc)) or "Resumed runtime execution failed."
                interrupted = True
                request_interrupted_run_cancellation(session_id, run_id, error_summary, "runtime_interruption")
                _logger.exception("Resumed runtime failed for run %s", run_id)
                failed = error_event("runtime_exception", error_summary, session_id=session_id, run_id=run_id)
                storage.append_next_event(
                    EventRecord(
                        event_id=f"event-{uuid4().hex}",
                        run_id=run_id,
                        session_id=session_id,
                        sequence=0,
                        type=failed.type,
                        payload=failed.to_dict(),
                        error_summary=error_summary,
                        metadata=dict(failed.metadata or {}),
                        created_at=failed.timestamp,
                    )
                )
                run_manager.notify(run_id)
            finally:
                run_before_finalize = storage.get_run(session_id, run_id)
                already_cancelled = run_before_finalize is not None and run_before_finalize.status == "cancelled"
                cancellation_requested = _has_cancellation_request(storage, session_id, run_id)
                final_cancellation_ack = (
                    cancel_active_runtime_stream(session_id, run_id)
                    if cancellation_requested and not already_cancelled
                    else None
                )
                try:
                    assistant_content = final_content or ("".join(assistant_delta_parts) if ok else "")
                    if assistant_content:
                        storage.add_message(session_id, StoredMessage(role="assistant", content=assistant_content))
                    main_helpers["_reconcile_workspace_artifacts"](
                        storage,
                        session,
                        artifact_workspace_root,
                        workspace_before,
                        run_id=run_id,
                    )
                    if ok and not cancellation_requested:
                        workspace_dir = _ensure_workspace_dir(
                            artifact_workspace_root,
                            session.workspace_path or session.id,
                        )
                        cur_run = storage.get_run(session_id, run_id)
                        if (
                            cur_run is not None
                            and cur_run.status != "cancelled"
                            and "input_context" in cur_run.metadata
                            and "governance" not in cur_run.metadata
                            and _has_analysis_evidence(storage, session_id, run_id)
                        ):
                            evidence = main_helpers["finalize_session_governance"](
                                storage,
                                session_id,
                                workspace_dir=workspace_dir,
                                run_id=run_id,
                                input_context=cur_run.metadata["input_context"],
                                persist=False,
                            )
                            storage.save_run_snapshot(session_id, run_id, key="governance", snapshot=evidence)
                except Exception as exc:
                    ok = False
                    error_summary = sanitize_failure_message(str(exc)) or "Result finalization failed."
                    _logger.exception("Failed to finalize resumed run %s", run_id)
                    finalization_error = error_event(
                        "finalization_failed",
                        error_summary,
                        session_id=session_id,
                        run_id=run_id,
                    )
                finally:
                    _commit_terminal_state(
                        session_id,
                        run_id,
                        ok=ok,
                        error_summary=error_summary,
                        interrupted=interrupted,
                        plan_rejected_run=plan_rejected_run,
                        cancellation_requested=cancellation_requested,
                        final_cancellation_ack=final_cancellation_ack,
                        finalization_error=finalization_error,
                        pending_done=pending_done,
                        resumed=True,
                    )

        run_manager.start_run(session_id, run_id, resume_worker)

    @router.post("/api/v1/sessions/{session_id}/messages", responses={200: {"content": {"text/event-stream": {}}}})
    async def stream_message(session_id: str, request: ChatMessageRequest) -> StreamingResponse:
        session = _get_session_or_404(storage, session_id)
        available_by_path = {item.path: item for item in session.files}
        if len(set(request.files)) != len(request.files) or any(
            path not in available_by_path for path in request.files
        ):
            raise HTTPException(status_code=422, detail="Every message attachment must belong to this session.")
        resolved_profile = None
        if request.model_profile_id is not None:
            try:
                resolved_profile = resolve_model_profile(request.model_profile_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        request_inputs = [available_by_path[path] for path in request.files]
        reusable_input_context = None
        if not request_inputs and request.design_context is None:
            reusable_input_context = next(
                (
                    run.metadata["input_context"]
                    for run in reversed(storage.list_runs(session_id))
                    if isinstance(run.metadata.get("input_context"), dict)
                ),
                None,
            )
        confirmed_design = None
        if request.design_context is not None:
            workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
            try:
                confirmed_design = prepare_confirmed_design(
                    request.design_context,
                    session,
                    workspace,
                    user_id=_current_user().id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if request_inputs:
                selected_ids = {item.id for item in request_inputs}
                design_ids = {confirmed_design["matrix_file_id"], confirmed_design["metadata_file_id"]}
                if not design_ids.issubset(selected_ids):
                    raise HTTPException(
                        status_code=422,
                        detail="An explicit design must bind the inputs attached to this message.",
                    )
        settle_requested_cancellations(session)
        run_id = f"run-{uuid4().hex}"
        workspace_before = _workspace_file_snapshot(artifact_workspace_root, session)
        try:
            storage.create_run(
                RunRecord(
                    id=run_id,
                    session_id=session_id,
                    worker_instance_id=worker_instance_id,
                    metadata={
                        "files": list(request.files),
                        "workspace_snapshot": workspace_before,
                        "execution_mode": request.execution_mode,
                    },
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            contract = main_helpers["ensure_session_contract"](
                storage,
                session,
                request.message,
                confirmed_design=confirmed_design,
            )
            if not session.messages and not session.title:
                initial_title = _deduplicate_session_title(session, _title_from_message(request.message))
                storage.update_session_title(session_id, initial_title)
                _schedule_async_title_generation(session, request.message, initial_title)
            history = [{"role": message.role, "content": message.content} for message in session.messages]
            storage.add_message(session_id, StoredMessage(role="user", content=request.message))
        except Exception as exc:
            summary = sanitize_failure_message(str(exc)) or "Run preparation failed."
            storage.complete_run(session_id, run_id, status="failed", error_summary=summary)
            raise HTTPException(status_code=500, detail=summary) from exc

        def execute_run(cancel_event: threading.Event) -> None:
            final_content: str | None = None
            assistant_delta_parts: list[str] = []
            ok = True
            error_summary: str | None = None
            pending_done: AgentEvent | None = None
            finalization_error: AgentEvent | None = None
            interrupted = False
            plan_rejected_run = False
            rejected_executor_action_ids: set[str] = set()
            executor_recovery_confirmed = False
            executor_recovery_blocked = False
            suppress_lifecycle_noise = _suppress_lifecycle_noise(request)
            try:
                workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
                # Reuse server-owned digests within this request, not client hashes or a cross-run cache.
                prepared_hashes = (confirmed_design or {}).get("design_input_hashes", {})
                validation_inputs = request_inputs or list(session.files)
                input_hashes = {
                    item.id: prepared_hashes.get(item.id)
                    or main_helpers["compute_file_sha256"](
                        _safe_artifact_file(artifact_workspace_root, session.workspace_path or session.id, item.path)
                    )
                    for item in validation_inputs
                }
                run_contract = dict(contract)
                expected_design = (
                    {key: value for key, value in confirmed_design.items() if key != "design_confirmed_by"}
                    if confirmed_design is not None
                    else None
                )
                admission_context = None
                validation_context_invalidated = False
                if reusable_input_context is not None:
                    prior_items = reusable_input_context.get("inputs") or []
                    current_by_id = {item.id: item for item in session.files}
                    reusable_inputs = [current_by_id.get(item.get("id")) for item in prior_items]
                    context_matches = len(reusable_inputs) == len(prior_items) and all(
                        current is not None
                        and current.path == prior.get("path")
                        and input_hashes.get(current.id) == prior.get("sha256")
                        for current, prior in zip(reusable_inputs, prior_items, strict=True)
                    )
                    validation_inputs = [
                        current
                        for current, prior in zip(reusable_inputs, prior_items, strict=True)
                        if current is not None
                        and current.path == prior.get("path")
                        and bool(input_hashes.get(current.id))
                    ]
                    input_hashes = {item.id: input_hashes[item.id] for item in validation_inputs}
                    run_contract = dict(reusable_input_context.get("contract") or contract)
                    if context_matches:
                        expected_design = reusable_input_context.get("confirmed_design")
                    else:
                        expected_design = None
                        validation_context_invalidated = True
                        run_contract["comparison"] = "unspecified"
                    admission_context = {
                        "contract": run_contract,
                        "confirmed_design": expected_design,
                        "inputs": [{**item.to_dict(), "sha256": input_hashes[item.id]} for item in validation_inputs],
                    }
                elif request_inputs:
                    if confirmed_design is None:
                        for key in (
                            *StudyDesign.model_fields,
                            "design_input_hashes",
                            "design_input_paths",
                            "design_confirmed_at",
                            "design_confirmed_by",
                        ):
                            if key not in ("modality", "organism"):
                                run_contract.pop(key, None)
                        run_contract["comparison"] = "unspecified"
                    admission_context = {
                        "contract": run_contract,
                        "confirmed_design": expected_design,
                        "inputs": [{**item.to_dict(), "sha256": input_hashes[item.id]} for item in validation_inputs],
                    }
                admission = main_helpers["finalize_session_governance"](
                    storage,
                    session_id,
                    workspace_dir=workspace,
                    run_id=run_id,
                    input_hashes=input_hashes,
                    input_context=admission_context,
                    persist=latest_analysis_run(storage, session_id) is None,
                )
                current_design = admission["confirmed_design"]
                available_inputs = []
                for item in session.files:
                    digest = input_hashes.get(item.id)
                    if digest is None:
                        digest = main_helpers["compute_file_sha256"](
                            _safe_artifact_file(
                                artifact_workspace_root,
                                session.workspace_path or session.id,
                                item.path,
                            )
                        )
                    available_inputs.append({**item.to_dict(), "sha256": digest})
                input_context = {
                    "contract": {
                        **run_contract,
                        "comparison": (
                            f"{current_design['contrast'][0]}_vs_{current_design['contrast'][1]}"
                            if current_design
                            else "unspecified"
                        ),
                    },
                    "confirmed_design": current_design,
                    "inputs": [{**item.to_dict(), "sha256": input_hashes[item.id]} for item in validation_inputs],
                    "available_inputs": available_inputs,
                    "validation_context_invalidated": validation_context_invalidated,
                    "manifest": admission["manifest"],
                    "validation_results": admission["validation_results"],
                }
                storage.save_run_snapshot(session_id, run_id, key="input_context", snapshot=input_context)
                owner_scope = session.owner_user_id or _current_user()
                user_prefs = storage.get_user_preferences(owner_scope)
                enabled_instructions = [
                    {"title": item["title"], "content": item["content"]}
                    for item in storage.list_custom_instructions(owner_scope)
                    if item.get("enabled")
                ]
                skill_overrides = storage.get_user_skill_overrides(owner_scope)
                disabled_builtin_skill_ids = sorted(sid for sid, enabled in skill_overrides.items() if not enabled)
                all_user_skills = storage.list_user_skills(owner_scope)
                requested_skill_ids = [
                    str(sid).strip() for sid in (getattr(request, "selected_skills", None) or []) if str(sid).strip()
                ]
                enabled_custom_skills = [
                    {
                        "id": f"custom:{item['slug']}",
                        "name": item["name"],
                        "description": item["description"],
                        "content": item["content"],
                    }
                    for item in all_user_skills
                    if item.get("enabled")
                ]
                valid_selected_ids = list(
                    dict.fromkeys(
                        sid
                        for sid in requested_skill_ids
                        if sid not in disabled_builtin_skill_ids
                        and (not sid.startswith("custom:") or any(c["id"] == sid for c in enabled_custom_skills))
                    )
                )
                recalled_memories: list[dict[str, Any]] = []
                try:
                    owned_project_ids = {p.id for p in storage.list_projects_for_user(owner_scope)}
                    raw_recalled = GovernedMemoryService(storage).recall_memories(
                        MemoryRecallQuery(
                            project_id=session.project_id,
                            session_id=session_id,
                            target_organism=contract.get("organism") or "unspecified",
                            target_assay=(
                                contract.get("modality")
                                if contract.get("modality") and contract.get("modality") != "unspecified"
                                else None
                            ),
                            target_condition=contract.get("comparison"),
                            approved_only=True,
                            limit=8,
                        )
                    )
                    for mem in raw_recalled:
                        md = mem.to_dict()
                        m_proj = md.get("project_id")
                        m_sess = md.get("session_id")
                        visible = False
                        if m_proj and str(m_proj) in owned_project_ids:
                            visible = True
                        elif (
                            not m_proj and m_sess and storage.get_session_for_user(str(m_sess), owner_scope) is not None
                        ):
                            visible = True
                        if visible:
                            recalled_memories.append(
                                {
                                    "memory_id": md.get("memory_id"),
                                    "memory_type": md.get("memory_type"),
                                    "statement": md.get("statement"),
                                    "confidence": md.get("confidence"),
                                    "organism": md.get("organism"),
                                    "assay": md.get("assay"),
                                    "condition": md.get("condition"),
                                    "approved_by": md.get("approved_by"),
                                }
                            )
                except Exception:
                    recalled_memories = []
                task_context = {
                    "project_id": session.project_id,
                    "env_id": session.project_id,
                    "tenant_uid": tenant_uid_for_user(session.owner_user_id),
                    "modality_hint": contract.get("modality", "unspecified"),
                    "comparison_hint": (
                        f"{current_design['contrast'][0]}_vs_{current_design['contrast'][1]}"
                        if current_design
                        else "unspecified"
                    ),
                    "hint_source": "keyword_hint_not_confirmed_design",
                    "confirmed_design": current_design,
                    "inputs": input_context["inputs"],
                    "input_validation": input_context["validation_results"],
                    "execution_mode": request.execution_mode,
                    "user_preferences": {
                        "preferred_language": user_prefs.get("preferred_language", "auto"),
                        "plot_format": user_prefs.get("plot_format", "png"),
                    },
                    "custom_instructions": enabled_instructions,
                    "disabled_builtin_skill_ids": disabled_builtin_skill_ids,
                    "custom_skills": enabled_custom_skills,
                    "selected_skill_ids": valid_selected_ids,
                    "recalled_memories": recalled_memories,
                    **(
                        {
                            "model_profile_id": resolved_profile.id,
                            "model_profile_model": resolved_profile.model,
                        }
                        if resolved_profile is not None
                        else {}
                    ),
                }
                if not suppress_lifecycle_noise:
                    event_task_context = {
                        **task_context,
                        "custom_skills": [{"id": item["id"], "name": item["name"]} for item in enabled_custom_skills],
                        "recalled_memories": [
                            {"memory_id": item.get("memory_id"), "memory_type": item.get("memory_type")}
                            for item in recalled_memories
                        ],
                    }
                    started = AgentEvent(
                        type="trace",
                        session_id=session_id,
                        run_id=run_id,
                        content="Runtime request started.",
                        metadata={"phase": "runtime_started", "task_context": event_task_context},
                    )
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=started.type,
                            payload=started.to_dict(),
                            metadata=dict(started.metadata or {}),
                            created_at=started.timestamp,
                        )
                    )
                    run_manager.notify(run_id)
                current_run = storage.get_run(session_id, run_id)
                if cancel_event.is_set() or (current_run is not None and current_run.status == "cancelled"):
                    ok = False
                    error_summary = (current_run.error_summary if current_run else None) or "Run cancelled by user."
                    _record_fallback_cancelled_event_if_missing(session_id, run_id, error_summary)
                    return
                if _use_fusion_orchestrator(request):
                    workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
                    if _use_model_tool_loop(request):
                        orchestrator_tools = make_orchestrator_tools(session)
                        try:
                            orchestrator = main_helpers["FusionAgentOrchestrator"](
                                workspace=workspace,
                                tools=orchestrator_tools,
                            )
                        except TypeError as exc:
                            if "tools" not in str(exc):
                                raise
                            orchestrator = main_helpers["FusionAgentOrchestrator"](workspace=workspace)
                    else:
                        orchestrator = main_helpers["FusionAgentOrchestrator"](workspace=workspace)
                    orch_kwargs: dict[str, Any] = {
                        "session_id": session_id,
                        "run_id": run_id,
                        "files": request.files,
                    }
                    try:
                        import inspect as _inspect

                        _orch_params = _inspect.signature(orchestrator.stream_task).parameters
                        if "tenant_uid" in _orch_params:
                            orch_kwargs["tenant_uid"] = tenant_uid_for_user(session.owner_user_id)
                    except (TypeError, ValueError):
                        pass
                    runtime_events = orchestrator.stream_task(
                        request.message,
                        **orch_kwargs,
                    )
                else:
                    runtime_client = make_runtime_client()
                    runtime_events = _stream_runtime_events_with_recovery(
                        runtime_client,
                        session=session,
                        message=request.message,
                        files=request.files,
                        history=history,
                        run_id=run_id,
                        task_context=task_context,
                        execution_mode=request.execution_mode,
                    )
                last_heartbeat_mono = 0.0
                for event in _stream_with_runtime_heartbeats(
                    runtime_events,
                    session_id=session_id,
                    run_id=run_id,
                    heartbeat_seconds=heartbeat_seconds,
                    max_seconds=runtime_budget_seconds,
                    cancel_event=cancel_event,
                    is_paused=lambda: (
                        (active_run := storage.get_run(session_id, run_id)) is not None
                        and active_run.status == "awaiting_approval"
                    ),
                ):
                    now_mono = time.monotonic()
                    if event.type in {"heartbeat", "enter_plan_mode"} or (now_mono - last_heartbeat_mono) >= 2.0:
                        storage.touch_run_heartbeat(session_id, run_id, worker_instance_id=worker_instance_id)
                        last_heartbeat_mono = now_mono
                    if _has_cancellation_request(storage, session_id, run_id):
                        acknowledgement = cancel_active_runtime_stream(session_id, run_id)
                        if acknowledgement["terminated"]:
                            with run_manager.cancel_guard(run_id):
                                cancelled = storage.cancel_run(session_id, run_id, error_summary="Cancelled by user.")
                                if cancelled is not None:
                                    cancelled_event = AgentEvent(
                                        type="run_cancelled",
                                        session_id=session_id,
                                        run_id=run_id,
                                        content="Run cancelled by user.",
                                        metadata={"cancelled_by": "user", **acknowledgement},
                                    )
                                    _append_control_event(storage, session_id, run_id, cancelled_event)
                                    run_manager.notify(run_id)
                    current_run = storage.get_run(session_id, run_id)
                    if current_run and current_run.status == "cancelled":
                        ok = False
                        error_summary = current_run.error_summary or "Run cancelled by user."
                        approval = storage.get_plan_approval(session_id)
                        if approval is not None and approval.run_id == run_id and approval.status == "rejected":
                            plan_rejected_run = True
                            break
                        cancel_active_runtime_stream(session_id, run_id)
                        _record_fallback_cancelled_event_if_missing(session_id, run_id, error_summary)
                        break
                    runtime_metadata_run_id = event.metadata.get("run_id")
                    event = _sanitize_runtime_event(event)
                    event = _event_with_run_id(event, run_id)
                    if _is_runtime_provenance_event(event):
                        provenance = normalize_runtime_provenance(event.metadata.get("provenance"), run_id=run_id)
                        event_metadata = dict(event.metadata)
                        if provenance is None:
                            event_metadata.pop("provenance", None)
                            event_metadata["provenance_status"] = "not_reported"
                        else:
                            event_metadata["provenance"] = provenance
                        event = AgentEvent(
                            type=event.type,
                            session_id=event.session_id,
                            run_id=event.run_id,
                            content=event.content,
                            metadata=event_metadata,
                            timestamp=event.timestamp,
                        )
                        current_run = storage.get_run(session_id, run_id)
                        if (
                            provenance is not None
                            and current_run is not None
                            and "provenance" not in current_run.metadata
                        ):
                            storage.save_run_snapshot(
                                session_id,
                                run_id,
                                key="provenance",
                                snapshot=provenance,
                            )
                    if suppress_lifecycle_noise and _is_lifecycle_noise_event(event):
                        continue
                    event_metadata = event.metadata or {}
                    error_code = event_metadata.get("error_code")
                    if event.type == "error" and error_code == "executor_execution_rejected":
                        rejected_action_id = event_metadata.get("action_id")
                        if isinstance(rejected_action_id, str) and rejected_action_id.strip():
                            rejected_executor_action_ids.add(rejected_action_id)
                        else:
                            executor_recovery_blocked = True
                        executor_recovery_confirmed = False
                    elif event.type in {"error", "failure_converged"}:
                        executor_recovery_blocked = True
                    elif event.type == "execution_completed" and rejected_executor_action_ids:
                        completed_action_id = event_metadata.get("action_id")
                        executor_recovery_confirmed = bool(
                            runtime_metadata_run_id == run_id
                            and isinstance(completed_action_id, str)
                            and completed_action_id.strip()
                            and completed_action_id not in rejected_executor_action_ids
                            and type(event_metadata.get("exit_code")) is int
                            and event_metadata.get("exit_code") == 0
                            and event_metadata.get("timed_out") is False
                            and event_metadata.get("cancelled") is False
                        )
                    if event.type == "done":
                        pending_done = event
                        if event.metadata.get("rejected") is True:
                            plan_rejected_run = True
                            ok = False
                        elif event.metadata.get("ok") is False:
                            ok = False
                        elif (
                            event.metadata.get("ok") is True
                            and rejected_executor_action_ids
                            and executor_recovery_confirmed
                            and not executor_recovery_blocked
                            and not interrupted
                            and not _has_cancellation_request(storage, session_id, run_id)
                        ):
                            ok = True
                            error_summary = None
                        continue
                    _apply_plan_event(storage, session_id, event)
                    if event.type == "enter_plan_mode":
                        storage.update_run_status(session_id, run_id, status="awaiting_approval")
                        storage.save_run_checkpoint(
                            session_id,
                            run_id,
                            {
                                "version": 1,
                                "run_id": run_id,
                                "session_id": session_id,
                                "workspace_path": session.workspace_path or session.id,
                                "approval_id": event_metadata.get("approval_id"),
                                "approval_kind": event_metadata.get("approval_kind") or "plan",
                                "plan_id": event_metadata.get("plan_id"),
                                "summary": event.content or "",
                                "steps": event_metadata.get("steps") or [],
                                "package_request": event_metadata.get("package_request"),
                                "message": request.message,
                                "files": list(request.files),
                                "history": history,
                                "task_context": task_context,
                                "execution_mode": request.execution_mode,
                                "workspace_before": workspace_before,
                                "suppress_lifecycle_noise": suppress_lifecycle_noise,
                            },
                        )
                    elif event.type == "trace" and event_metadata.get("phase") == "plan_rejected_terminated":
                        plan_rejected_run = True
                        ok = False
                        error_summary = str(event_metadata.get("feedback") or "Plan rejected by user.")
                    elif event.type == "error" and error_code == "plan_approval_timeout":
                        timeout_approval_id = str(event_metadata.get("approval_id") or "")
                        if timeout_approval_id:
                            storage.decide_plan_approval(
                                session_id,
                                timeout_approval_id,
                                status="expired",
                                reason="Plan approval timed out.",
                            )
                    if event.type == "artifact_created":
                        stored_session = storage.get_session(session_id) or session
                        if _is_registered_input_artifact(event, stored_session):
                            continue
                        artifact = _artifact_from_event(event)
                        if artifact is None:
                            executor_recovery_blocked = True
                            unsafe = error_event(
                                "unsafe_artifact_path",
                                "Runtime produced an unsafe artifact path.",
                                session_id=session_id,
                                run_id=run_id,
                                details={"retryable": False},
                            )
                            unsafe = _event_with_run_id(_sanitize_runtime_event(unsafe), run_id)
                            ok = False
                            error_summary = unsafe.content
                            storage.append_next_event(
                                EventRecord(
                                    event_id=f"event-{uuid4().hex}",
                                    run_id=run_id,
                                    session_id=session_id,
                                    sequence=0,
                                    type=unsafe.type,
                                    payload=unsafe.to_dict(),
                                    error_summary=error_summary,
                                    metadata=dict(unsafe.metadata or {}),
                                    created_at=unsafe.timestamp,
                                )
                            )
                            run_manager.notify(run_id)
                            continue
                        source_path = artifact.path
                        artifact = main_helpers["_snapshot_run_artifact"](
                            artifact_workspace_root,
                            session,
                            artifact,
                            run_id,
                        )
                        if artifact is None:
                            # Reconciliation can register an early announcement once the bytes exist.
                            continue
                        existing = next((item for item in stored_session.artifacts if item.path == artifact.path), None)
                        if existing is not None:
                            continue
                        storage.add_file(session_id, artifact, kind="artifact")
                        event = AgentEvent(
                            type=event.type,
                            session_id=event.session_id,
                            run_id=run_id,
                            content=event.content,
                            metadata={**(event.metadata or {}), **artifact.to_dict(), "source_path": source_path},
                            timestamp=event.timestamp,
                        )
                    payload = event.to_dict()
                    if event.type in {"error", "failure_converged"}:
                        ok = False
                        error_summary = (
                            event.content or event.metadata.get("error_code")
                            if isinstance(event.metadata, dict)
                            else event.content
                        )
                        if event.metadata.get("error_code") in {
                            "runtime_unavailable",
                            "protocol_error",
                            "runtime_stream_timeout",
                            "executor_stream_incomplete",
                            "executor_execution_failed",
                            "executor_profile_runner_unavailable",
                        } or (
                            event.metadata.get("error_code") == "run_cancelled"
                            and not _has_cancellation_request(storage, session_id, run_id)
                        ):
                            interrupted = True
                            request_interrupted_run_cancellation(
                                session_id,
                                run_id,
                                error_summary or "Runtime stream interrupted.",
                                "runtime_interruption",
                            )
                            run_manager.notify(run_id)
                    if event.type == "done" and event.metadata.get("ok") is False:
                        ok = False
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=event.type,
                            payload=payload,
                            error_summary=error_summary if event.type in {"error", "failure_converged"} else None,
                            metadata=dict(event.metadata or {}),
                            created_at=event.timestamp,
                        )
                    )
                    if event.type == "final_answer" and event.content:
                        final_content = event.content
                    if event.type == "assistant_delta" and event.content:
                        assistant_delta_parts.append(event.content)
                    run_manager.notify(run_id)

                current_run = storage.get_run(session_id, run_id)
                if plan_rejected_run:
                    ok = False
                    error_summary = (
                        error_summary
                        or (current_run.error_summary if current_run else None)
                        or "Plan rejected by user."
                    )
                elif cancel_event.is_set() or (current_run is not None and current_run.status == "cancelled"):
                    ok = False
                    error_summary = (current_run.error_summary if current_run else None) or "Run cancelled by user."
                    _record_fallback_cancelled_event_if_missing(session_id, run_id, error_summary)
                elif ok and not final_content and not assistant_delta_parts:
                    raise RuntimeError("Runtime ended without an answer.")
            except Exception as exc:
                ok = False
                error_summary = sanitize_failure_message(str(exc)) or "Runtime execution failed."
                interrupted = True
                request_interrupted_run_cancellation(session_id, run_id, error_summary, "runtime_interruption")
                _logger.exception("Runtime failed for run %s", run_id)
                failed = error_event("runtime_exception", error_summary, session_id=session_id, run_id=run_id)
                storage.append_next_event(
                    EventRecord(
                        event_id=f"event-{uuid4().hex}",
                        run_id=run_id,
                        session_id=session_id,
                        sequence=0,
                        type=failed.type,
                        payload=failed.to_dict(),
                        error_summary=error_summary,
                        metadata=dict(failed.metadata or {}),
                        created_at=failed.timestamp,
                    )
                )
                run_manager.notify(run_id)
            finally:
                run_before_finalize = storage.get_run(session_id, run_id)
                already_cancelled = run_before_finalize is not None and run_before_finalize.status == "cancelled"
                preliminary_ack = (
                    cancel_active_runtime_stream(session_id, run_id)
                    if not ok and not already_cancelled and not plan_rejected_run
                    else None
                )
                cancellation_requested = _has_cancellation_request(storage, session_id, run_id)
                final_cancellation_ack = (
                    cancel_active_runtime_stream(session_id, run_id)
                    if cancellation_requested and not already_cancelled
                    else None
                )
                if final_cancellation_ack is not None and preliminary_ack is not None:
                    # A later registry miss cannot erase an earlier exact-run
                    # termination proof (e.g. the Executor removed its entry).
                    final_cancellation_ack = {
                        key: final_cancellation_ack[key] or preliminary_ack[key] for key in final_cancellation_ack
                    }
                try:
                    assistant_content = final_content or ("".join(assistant_delta_parts) if ok else "")
                    if assistant_content:
                        storage.add_message(session_id, StoredMessage(role="assistant", content=assistant_content))
                    main_helpers["_reconcile_workspace_artifacts"](
                        storage,
                        session,
                        artifact_workspace_root,
                        workspace_before,
                        run_id=run_id,
                    )
                    cancellation_rejected = bool(
                        final_cancellation_ack is not None
                        and not final_cancellation_ack["accepted"]
                        and not final_cancellation_ack["terminated"]
                    )
                    if ok and (not cancellation_requested or cancellation_rejected):
                        workspace_dir = _ensure_workspace_dir(
                            artifact_workspace_root,
                            session.workspace_path or session.id,
                        )
                        if storage.get_run(session_id, run_id).status != "cancelled" and _has_analysis_evidence(
                            storage,
                            session_id,
                            run_id,
                        ):
                            evidence = main_helpers["finalize_session_governance"](
                                storage,
                                session_id,
                                workspace_dir=workspace_dir,
                                run_id=run_id,
                                input_context=storage.get_run(session_id, run_id).metadata["input_context"],
                                persist=False,
                            )
                            storage.save_run_snapshot(session_id, run_id, key="governance", snapshot=evidence)
                except Exception as exc:
                    ok = False
                    error_summary = sanitize_failure_message(str(exc)) or "Result finalization failed."
                    _logger.exception("Failed to finalize run %s", run_id)
                    finalization_error = error_event(
                        "finalization_failed",
                        error_summary,
                        session_id=session_id,
                        run_id=run_id,
                    )
                finally:
                    _commit_terminal_state(
                        session_id,
                        run_id,
                        ok=ok,
                        error_summary=error_summary,
                        interrupted=interrupted,
                        plan_rejected_run=plan_rejected_run,
                        cancellation_requested=cancellation_requested,
                        final_cancellation_ack=final_cancellation_ack,
                        finalization_error=finalization_error,
                        pending_done=pending_done,
                        resumed=False,
                    )

        try:
            run_manager.start_run(session_id, run_id, execute_run)
        except ValueError as exc:
            storage.complete_run(session_id, run_id, status="failed", error_summary=str(exc))
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        return StreamingResponse(
            _stream_run_sse(session_id, run_id, after_sequence=0),
            media_type="text/event-stream",
            headers=_sse_headers(run_id),
        )

    return router
