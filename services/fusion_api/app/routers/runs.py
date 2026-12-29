"""Plan, tasks, runs, plan-approval, and SSE message streaming routes (/api/v1)."""

import json
import logging
import threading
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future
from contextlib import aclosing
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BeforeValidator
from starlette.concurrency import run_in_threadpool

from omics_assistant.agent.events import AgentEvent, plan_approved, plan_rejected
from omics_assistant.agent.executor_client import tenant_uid_for_user
from omics_assistant.agent.failure_tracker import sanitize_failure_message
from omics_assistant.model_profiles import resolve_model_profile
from services.fusion_api.app.artifact_helpers import prepare_retry_workspace
from services.fusion_api.app.deps import FusionAppDeps
from services.fusion_api.app.file_publication import publication_lock
from services.fusion_api.app.governance_pipeline import (
    prepare_confirmed_design,
)
from services.fusion_api.app.input_protection import protect_run_inputs
from services.fusion_api.app.main_models import (
    ChatSession,
    EventRecord,
    PlanApprovalRecord,
    RunRecord,
    StoredMessage,
)
from services.fusion_api.app.run_context import (
    build_task_context,
    freeze_run_inputs,
    history_digests,
    verify_execution_inputs,
)
from services.fusion_api.app.run_execution import (
    RunStream,
    RunWorker,
    cancel_with_partial_results,
    confirm_runtime_termination,
)
from services.fusion_api.app.run_manager import (
    RunManager,
    format_sse_record,
    resolve_after_sequence,
)
from services.fusion_api.app.schemas import ChatMessageRequest, PlanApprovalDecisionRequest
from services.fusion_api.app.storage import FusionStorage
from services.skill_catalog import load_skill_documents
from services.skill_snapshot import DOCUMENTS_KEY, SkillSnapshotTooLarge, prepare_skills

_logger = logging.getLogger("biomni.fusion")


def _deliver_decision(
    decide: Callable[..., Any] | None,
    session_id: str,
    run_id: str,
    approval_id: str,
    action: str,
    feedback: str | None,
) -> dict[str, bool]:
    if not callable(decide):
        return {"accepted": False, "resumed": False}
    try:
        ack = decide(session_id, run_id, approval_id, action, feedback=feedback)
        if not isinstance(ack, dict) or any(type(ack.get(key)) is not bool for key in ("accepted", "resumed")):
            raise ValueError("Invalid plan approval receipt")
        if ack["resumed"] and (not ack["accepted"] or action in {"release", "reject"}):
            raise ValueError("Contradictory plan approval receipt")
        return ack
    except Exception as exc:
        _logger.exception("Unable to confirm %s on run %s", action, run_id)
        raise HTTPException(status_code=503, detail="Runtime decision unconfirmed. Retry the approval.") from exc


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
    settle_requested_cancellations: Callable[[ChatSession], None],
    request_interrupted_run_cancellation: Callable[[str, str, str, str], None],
    deps: FusionAppDeps,
    worker_instance_id: str | None = None,
) -> APIRouter:
    router = APIRouter(tags=["runs"])
    _current_user = deps.current_user
    _get_session_or_404 = deps.get_session_or_404
    _get_session_meta_or_404 = deps.get_session_meta_or_404
    _append_control_event = deps.append_control_event
    _has_cancellation_request = deps.has_cancellation_request
    _ensure_workspace_dir = deps.ensure_workspace_dir
    _use_fusion_orchestrator = deps.use_fusion_orchestrator
    _use_model_tool_loop = deps.use_model_tool_loop
    _suppress_lifecycle_noise = deps.suppress_lifecycle_noise
    _active_plan_steps = deps.active_plan_steps
    _plan_to_dict = deps.plan_to_dict
    _stream_runtime_events_with_recovery = deps.stream_runtime_events_with_recovery
    _title_from_message = deps.title_from_message
    _workspace_file_snapshot = deps.workspace_file_snapshot

    async def _stream_run_sse(
        session_id: str,
        run_id: str,
        *,
        owner_user_id: str,
        after_sequence: int = 0,
    ) -> AsyncIterator[str]:
        subscription = run_manager.subscribe(
            storage,
            session_id,
            run_id,
            after_sequence=after_sequence,
            owner_user_id=owner_user_id,
        )
        async with aclosing(subscription):
            async for record in subscription:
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
                current = storage.get_session_meta_for_user(session.id, session.owner_user_id)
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

    def _make_worker(
        session: ChatSession,
        run_id: str,
        workspace_before: dict[str, dict[str, int]],
        open_stream: Callable[[], RunStream],
        *,
        resumed: bool = False,
    ) -> RunWorker:
        return RunWorker(
            storage=storage,
            manager=run_manager,
            deps=deps,
            workspace_root=artifact_workspace_root,
            heartbeat_seconds=heartbeat_seconds,
            runtime_budget_seconds=runtime_budget_seconds,
            worker_instance_id=worker_instance_id,
            cancel_runtime=cancel_active_runtime_stream,
            request_interruption=request_interrupted_run_cancellation,
            session=session,
            run_id=run_id,
            workspace_before=workspace_before,
            open_stream=open_stream,
            resumed=resumed,
        )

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
        if run is None or run.status not in {"queued", "running", "awaiting_approval"}:
            raise HTTPException(status_code=404, detail="Running run not found")
        requested_event = AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Cancellation requested; waiting for execution termination.",
            metadata={"cancelled_by": "user", "phase": "cancellation_requested"},
        )
        if run.metadata.get("protocol_id"):
            with run_manager.cancel_guard(run_id):
                if storage.get_run_status(session_id, run_id) not in {"queued", "running"}:
                    raise HTTPException(status_code=404, detail="Running run not found")
                if not _has_cancellation_request(storage, session_id, run_id):
                    _append_control_event(storage, session_id, run_id, requested_event)
                    run_manager.notify(run_id)
            settle_requested_cancellations(session)
            current = storage.get_run(session_id, run_id) or run
            terminated = current.status == "cancelled"
            event_data = requested_event.to_dict()
            if terminated:
                event_data = next(
                    record.payload
                    for record in storage.list_events(session_id, run_id)
                    if record.type == "run_cancelled"
                )
            return {
                "run": current.to_dict(),
                "event": event_data,
                "runtime_terminated": terminated,
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": event_data["metadata"].get("namespace_reset", False),
            }
        with run_manager.cancel_guard(run_id):
            if storage.get_run_status(session_id, run_id) not in {"queued", "running", "awaiting_approval"}:
                raise HTTPException(status_code=404, detail="Running run not found")
            pending = storage.cancellation_request(session_id, run_id)
            if pending is None:
                _append_control_event(storage, session_id, run_id, requested_event)
                run_manager.notify(run_id)
            acknowledgement = cancel_active_runtime_stream(session_id, run_id, fence=run.status == "queued")
            if not acknowledgement["accepted"]:
                if pending is None and not acknowledgement.get("unconfirmed"):
                    rejected = AgentEvent(
                        type="trace",
                        session_id=session_id,
                        run_id=run_id,
                        content="Runtime declined cancellation; the run remains active.",
                        metadata={"cancelled_by": "user", "phase": "cancellation_rejected", **acknowledgement},
                    )
                    _append_control_event(storage, session_id, run_id, rejected)
                    run_manager.notify(run_id)
                raise HTTPException(
                    status_code=503, detail="Runtime did not confirm cancellation; the run remains active."
                )
            confirmed = confirm_runtime_termination(
                storage, run_manager, deps, artifact_workspace_root, session, run, acknowledgement
            )
            event = confirmed or requested_event
            current = storage.get_run(session_id, run_id) or run
            return {
                "run": current.to_dict(),
                "event": {**event.to_dict(), "metadata": {**event.metadata, **acknowledgement}},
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

    def _parse_stream_cursor(value: str | None) -> int | None:
        if value is None:
            return None
        try:
            return int(value)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="after_sequence must be a non-negative integer") from exc

    @router.get(
        "/api/v1/sessions/{session_id}/runs/{run_id}/stream",
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    def stream_run(
        session_id: str,
        run_id: str,
        request: Request,
        after_sequence: Annotated[int | None, BeforeValidator(_parse_stream_cursor)] = None,
    ) -> StreamingResponse:
        owner_user_id = _current_user().id
        session = _get_session_meta_or_404(storage, session_id)
        settle_requested_cancellations(session)
        run = storage.get_run_for_user(session_id, run_id, owner_user_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        try:
            cursor = resolve_after_sequence(after_sequence, request.headers.get("last-event-id"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return StreamingResponse(
            _stream_run_sse(session_id, run_id, owner_user_id=owner_user_id, after_sequence=cursor),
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
        # The request and its checkpoint are published atomically. Read the
        # checkpoint only after observing the exact pending request.
        pending = storage.get_plan_approval(session_id)
        if pending is None or pending.run_id != run_id or pending.approval_id != request.approval_id:
            raise HTTPException(status_code=404, detail="Plan approval not found")
        if pending.status != "pending":
            raise HTTPException(status_code=409, detail="Plan approval is not pending")
        run = storage.get_run_for_user(session_id, run_id, _current_user())
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if storage.has_cancellation_request(session_id, run_id):
            raise HTTPException(status_code=409, detail="Cancellation is pending.")
        action = request.action
        decision = "approved" if action in {"approve", "edit_and_resume"} else "rejected"
        feedback = (
            sanitize_failure_message(request.feedback.strip())
            if request.feedback and request.feedback.strip()
            else None
        )
        try:
            client = make_runtime_client()
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Unable to contact the runtime. Retry the decision.") from exc
        decide = getattr(client, "decide_plan_approval", None)
        resume = getattr(client, "resume_run", None)
        if decision == "approved" and run.checkpoint_json:
            try:
                checkpoint = json.loads(run.checkpoint_json)
                if not isinstance(checkpoint, dict):
                    raise ValueError("Invalid checkpoint")
                identity = {"session_id": session_id, "run_id": run_id, "approval_id": request.approval_id}
                for key, value in identity.items():
                    if (key in checkpoint or checkpoint.get("version") == 2) and checkpoint.get(key) != value:
                        raise HTTPException(status_code=409, detail="Checkpoint does not belong to this approval.")
                documents = None
                if "skill_snapshot" in checkpoint or checkpoint.get("version") == 2:
                    binding = checkpoint["skill_snapshot"]
                    if not isinstance(binding, dict) or not isinstance(checkpoint.get("task_context"), dict):
                        raise ValueError("Invalid skill binding")
                    _, documents = prepare_skills(checkpoint["task_context"], binding)
            except SkillSnapshotTooLarge as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except (KeyError, TypeError, ValueError, OSError) as exc:
                raise HTTPException(
                    status_code=409, detail="Skill version conflict. Restore the original catalog and retry approval."
                ) from exc
            try:
                if checkpoint.get("version") == 2:
                    context = checkpoint["task_context"]
                    if context.get("inputs") != run.metadata["input_context"]["inputs"] or context.get(
                        "retry_run_id"
                    ) != run.metadata.get("retry_run_id"):
                        raise ValueError("Checkpoint input mismatch")
                verify_execution_inputs(deps, artifact_workspace_root, session, run)
            except (KeyError, TypeError, ValueError, OSError, HTTPException) as exc:
                raise HTTPException(
                    status_code=409, detail="Run inputs changed. Restore the inputs or reject this request."
                ) from exc
            if callable(resume) and not run_manager.is_active(run_id):
                if run.metadata.get("execution_mode") == "plan":
                    checkpoint["execution_mode"] = "plan"
                return _start_checkpoint_resume(
                    session=session,
                    pending=pending,
                    decide=decide,
                    action=action,
                    feedback=feedback,
                    checkpoint=checkpoint,
                    expected_checkpoint_json=run.checkpoint_json,
                    documents=documents,
                    resume_fn=resume,
                )
        with run_manager.cancel_guard(run_id):
            if storage.has_cancellation_request(session_id, run_id):
                raise HTTPException(status_code=409, detail="Cancellation is pending.")
            current = storage.get_plan_approval(session_id)
            if (
                current is None
                or current.run_id != run_id
                or current.approval_id != request.approval_id
                or current.status != "pending"
            ):
                raise HTTPException(status_code=409, detail="Plan approval is not pending")
            current_run = storage.get_run_for_user(session_id, run_id, _current_user())
            if current_run is None or current_run.checkpoint_json != run.checkpoint_json:
                raise HTTPException(status_code=409, detail="Approval checkpoint changed. Retry the decision.")
            runtime_ack = _deliver_decision(decide, session_id, run_id, request.approval_id, action, feedback)
            if decision == "approved" and callable(decide) and not runtime_ack["accepted"]:
                # A suspended runtime can release its gate before the stream worker retires.
                if run.checkpoint_json and callable(resume):
                    raise HTTPException(
                        status_code=409, detail="Approval checkpoint retained. Retry after stream closure."
                    )
                storage.decide_plan_approval(
                    session_id,
                    request.approval_id,
                    status="expired",
                    reason="Runtime is no longer awaiting this approval.",
                )
                _cancel_approval_run(session, current_run, "Approval gate expired on runtime; please retry.")
                run_manager.notify(run_id)
                raise HTTPException(
                    status_code=409,
                    detail="Runtime is no longer awaiting this approval; the session has been unlocked for retry.",
                )
            return _record_decision(session, run, request, decision, feedback, runtime_ack["resumed"])

    def _cancel_approval_run(
        session: ChatSession, run: RunRecord, reason: str, rejection: EventRecord | None = None
    ) -> None:
        records = (rejection,) if rejection else ()
        if not run_manager.is_active(run.id):
            done = AgentEvent(
                type="done",
                session_id=session.id,
                run_id=run.id,
                metadata={"ok": False, "rejected": rejection is not None},
            )
            records += (EventRecord.from_event(session.id, run.id, done),)
        # An empty baseline is valid. A missing baseline cannot establish ownership.
        if run.metadata.get("retry_run_id") or isinstance(run.metadata.get("workspace_snapshot"), dict):
            cancelled = cancel_with_partial_results(
                storage, deps, artifact_workspace_root, session, run, reason, records
            )
        else:
            cancelled = storage.cancel_run(session.id, run.id, error_summary=reason, terminal_events=records)
        if cancelled is None:
            raise HTTPException(status_code=409, detail="Approval run already closed.")

    def _commit_approval(
        session_id: str,
        run_id: str,
        approval_id: str,
        action: str,
        feedback: str | None,
        resumed: bool,
        expected_checkpoint_json: str | None,
    ) -> tuple[PlanApprovalRecord, EventRecord]:
        event = plan_approved(
            approval_id, action=action, feedback=feedback, resumed=resumed, session_id=session_id, run_id=run_id
        )
        record = EventRecord.from_event(session_id, run_id, event)
        approval = storage.claim_checkpoint(
            approval_id,
            record,
            feedback=feedback,
            worker_instance_id=worker_instance_id,
            expected_checkpoint_json=expected_checkpoint_json,
        )
        if approval is None:
            raise HTTPException(status_code=409, detail="Approval or checkpoint changed. Refresh and retry.")
        return approval, record

    def _record_decision(
        session: ChatSession,
        run: RunRecord,
        request: PlanApprovalDecisionRequest,
        decision: str,
        feedback: str | None,
        resumed: bool,
    ) -> dict[str, Any]:
        session_id, run_id = run.session_id, run.id
        action = request.action
        if decision == "approved":
            approval, record = _commit_approval(
                session_id, run_id, request.approval_id, action, feedback, resumed, run.checkpoint_json
            )
        else:
            approval = storage.decide_plan_approval(session_id, request.approval_id, status=decision, reason=feedback)
            if approval is None:
                current = storage.get_plan_approval(session_id)
                if current is not None and current.approval_id == request.approval_id:
                    raise HTTPException(status_code=409, detail="Plan approval is not pending")
                raise HTTPException(status_code=404, detail="Plan approval not found")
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
                record = EventRecord.from_event(session_id, run_id, event)
                _cancel_approval_run(session, current_run, feedback or default_reject_reason, record)
            else:
                record = _append_control_event(storage, session_id, run_id, event)
        run_manager.notify(run_id)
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
        pending: PlanApprovalRecord,
        decide: Callable[..., Any] | None,
        action: str,
        feedback: str | None,
        checkpoint: dict[str, Any],
        expected_checkpoint_json: str,
        documents: dict | None,
        resume_fn: Callable[..., Any],
    ) -> dict[str, Any]:
        session_id = session.id
        run_id, approval_id = pending.run_id, pending.approval_id
        if not isinstance(pending.metadata, dict):
            raise HTTPException(status_code=409, detail="Invalid pending approval.")
        kind = pending.metadata.get("approval_kind", "plan")
        package = pending.metadata.get("package_request")
        if (
            kind not in ("plan", "package_install")
            or checkpoint.get("approval_kind", "plan") != kind
            or checkpoint.get("package_request") != package
            or (kind == "plan" and package is not None)
            or checkpoint.get("summary", pending.summary) != pending.summary
            or checkpoint.get("steps", pending.steps) != pending.steps
        ):
            raise HTTPException(status_code=409, detail="Checkpoint differs from the pending approval.")
        # Older checkpoints omitted the proposal shown to the user.
        checkpoint.update(summary=pending.summary, steps=pending.steps)
        raw_tc = checkpoint.get("task_context")
        context = dict(raw_tc) if isinstance(raw_tc, dict) else {}
        context.update(
            tenant_uid=tenant_uid_for_user(session.owner_user_id),
            project_id=session.project_id,
            env_id=session.project_id,
        )
        checkpoint = {**checkpoint, "workspace_path": session.workspace_path or session_id, "task_context": context}
        # Read before claiming the current request. Only committed decisions on this run
        # may affect the recovered plan, including those made on a live stream.
        previous = []
        for item in storage.approved_requests(session_id, run_id):
            # Keep edits with missing kind, but never infer plan permission.
            if not isinstance(item.metadata, dict):
                raise HTTPException(status_code=409, detail="Inconsistent approval history.")
            prior_kind = item.metadata.get("approval_kind")
            if (
                prior_kind not in (None, "plan", "package_install")
                or (prior_kind == "plan" and item.metadata.get("package_request") is not None)
                or not isinstance(item.summary, str)
                or not item.summary.strip()
                or not isinstance(item.steps, list)
            ):
                raise HTTPException(status_code=409, detail="Inconsistent approval history.")
            previous.append(
                {"approval_kind": prior_kind, "proposal": item.summary, "steps": item.steps, "feedback": item.reason}
            )
        # Retire a surviving gate only after checking the saved request.
        _deliver_decision(decide, session_id, run_id, approval_id, "release", None)
        workspace_before = (
            dict(checkpoint["workspace_before"])
            if isinstance(checkpoint.get("workspace_before"), dict)
            else _workspace_file_snapshot(artifact_workspace_root, session)
        )

        def open_stream() -> RunStream:
            runtime_checkpoint = {**checkpoint, "previous_approvals": previous}
            if documents is not None:
                runtime_checkpoint["task_context"] = {**context, DOCUMENTS_KEY: documents}
            events = resume_fn(
                session_id,
                run_id,
                approval_id=approval_id,
                action=action,
                feedback=feedback,
                checkpoint=runtime_checkpoint,
            )
            return RunStream(events=events, checkpoint=checkpoint)

        worker = _make_worker(session, run_id, workspace_before, open_stream, resumed=True)
        release = Future[bool]()

        def resume_after_claim(cancel: threading.Event) -> None:
            if release.result():
                worker(cancel)

        with run_manager.cancel_guard(run_id):
            if run_manager.is_active(run_id) or storage.has_cancellation_request(session_id, run_id):
                raise HTTPException(status_code=409, detail="Run is already active or cancellation is pending.")
            try:
                run_manager.start_run(session_id, run_id, resume_after_claim)
            except Exception as exc:
                raise HTTPException(status_code=503, detail="Unable to start recovery. Retry the approval.") from exc
            approval = None
            try:
                approval, record = _commit_approval(
                    session_id, run_id, approval_id, action, feedback, True, expected_checkpoint_json
                )
            finally:
                release.set_result(approval is not None)
        run_manager.notify(run_id)
        updated_run = storage.get_run(session_id, run_id)
        return {
            "approval": approval.to_dict(),
            "event": record.to_dict(),
            "run": updated_run.to_dict() if updated_run else None,
            "action": action,
            "resumed": True,
        }

    def _restore_request(
        session: ChatSession, request: ChatMessageRequest
    ) -> tuple[ChatMessageRequest, dict[str, Any], list[StoredMessage], str]:
        """Reconstruct a terminal chat request from the owning session, never from the current draft."""
        if request.files or request.model_fields_set - {"message", "files", "retry_run_id"}:
            raise HTTPException(status_code=422, detail="A retry cannot override the original inputs or options.")
        source = storage.get_run(session.id, request.retry_run_id)
        if source is None or source.owner_user_id != session.owner_user_id:
            raise HTTPException(status_code=404, detail="Run not found.")
        if not source.can_retry():
            raise HTTPException(status_code=409, detail="This run has no reusable chat request.")
        original = next((m for m in session.messages if m.run_id == source.id and m.role == "user"), None)
        if original is None or original.content != request.message:
            raise HTTPException(status_code=409, detail="The original request is unavailable or does not match.")
        # Retrying a retry must see the same conversation prefix, not the
        # intervening answers or an unrelated subsequent analysis.
        anchor = source.metadata.get("history_anchor", source.id)
        cutoff = next((i for i, m in enumerate(session.messages) if m.run_id == anchor and m.role == "user"), None)
        if cutoff is None or history_digests(session.messages[:cutoff])[-1] != source.metadata.get("history_sha256"):
            raise HTTPException(status_code=409, detail="The original conversation has been compacted.")
        context = source.metadata["input_context"]
        registered = {item.id: item.path for item in (*session.files, *session.artifacts)}
        files = []
        for item in context["inputs"]:
            path = registered.get(item.get("id"))
            if not path or path != item.get("path"):
                raise HTTPException(status_code=409, detail="Original file is missing. Select inputs for a new run.")
            absolute = deps.safe_artifact_file(artifact_workspace_root, session.workspace_path or session.id, path)
            if deps.compute_file_sha256(absolute) != item["sha256"]:
                raise HTTPException(status_code=409, detail="Original file changed. Select inputs for a new run.")
            files.append(path)
        restored = ChatMessageRequest(
            message=original.content, files=files, retry_run_id=source.id, **source.metadata["request_options"]
        )
        return restored, context, session.messages[:cutoff], anchor

    def _prepare_message(session_id: str, request: ChatMessageRequest) -> RunWorker:
        session = _get_session_or_404(storage, session_id)
        reusable_input_context = None
        history_messages = session.messages
        retry_metadata = {}
        if request.retry_run_id:
            request, reusable_input_context, history_messages, anchor = _restore_request(session, request)
            retry_metadata = {"retry_run_id": request.retry_run_id, "history_anchor": anchor}
        elif not request.files and request.design_context is None:
            reusable_input_context = storage.latest_input_context(session_id)
        # A reference is pinned to the session's original archive. Never resolve
        # a bare filename to the most recent result or add unrelated archives.
        selected_paths = set(request.files)
        prior_ids_by_path = {item["path"]: item["id"] for item in (reusable_input_context or {}).get("inputs", [])}
        available_by_path = {item.path: item for item in session.files if not item.path.startswith(".artifacts/")}
        for item in session.artifacts:
            if item.path not in selected_paths and prior_ids_by_path.get(item.path) != item.id:
                continue
            parts = item.path.split("/", 3)
            if (
                len(parts) != 4
                or parts[0] != ".artifacts"
                or parts[2] != item.sha256
                or not deps.is_safe_relative_path(item.path)
            ):
                raise HTTPException(status_code=409, detail="Select a verified archived result.")
            if not request.retry_run_id:
                path = deps.safe_artifact_file(artifact_workspace_root, session.workspace_path or session.id, item.path)
                if deps.compute_file_sha256(path) != item.sha256:
                    raise HTTPException(status_code=409, detail="The referenced result is missing or has changed.")
            available_by_path[item.path] = item
        if len(selected_paths) != len(request.files) or not selected_paths.issubset(available_by_path):
            raise HTTPException(status_code=422, detail="Every message attachment must belong to this session.")
        resolved_profile = None
        if request.model_profile_id is not None:
            try:
                resolved_profile = resolve_model_profile(request.model_profile_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        request_inputs = [available_by_path[path] for path in request.files]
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
        workspace_before = {} if request.retry_run_id else _workspace_file_snapshot(artifact_workspace_root, session)
        if request_inputs:
            bound_inputs = tuple(request_inputs)
        elif reusable_input_context is not None:
            bound_inputs = tuple(
                item for path, item in available_by_path.items() if prior_ids_by_path.get(path) == item.id
            )
        else:
            bound_inputs = tuple(available_by_path.values())
        reservation = RunRecord(
            id=run_id,
            session_id=session_id,
            worker_instance_id=worker_instance_id,
            metadata={
                "files": [item.path for item in bound_inputs],
                "workspace_snapshot": workspace_before,
                "execution_mode": request.execution_mode,
                "history_sha256": history_digests(history_messages)[-1],
                "request_options": request.model_dump(
                    include={
                        "execution_mode",
                        "mode",
                        "tool_loop",
                        "orchestrator",
                        "model_profile_id",
                        "selected_skills",
                        "selected_custom_skill_ids",
                    }
                ),
                **retry_metadata,
            },
        )
        try:
            with publication_lock:
                storage.create_run(
                    reservation,
                    expected_session=session,
                    expected_inputs=bound_inputs,
                    workspace_root=artifact_workspace_root,
                )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            if request.retry_run_id:
                contract = reusable_input_context["contract"]
            else:
                contract = deps.ensure_session_contract(
                    storage, session, request.message, confirmed_design=confirmed_design
                )
            if not session.messages and not session.title:
                initial_title = _deduplicate_session_title(session, _title_from_message(request.message))
                storage.update_session_title(session_id, initial_title)
                _schedule_async_title_generation(session, request.message, initial_title)
            history = [{"role": message.role, "content": message.content} for message in history_messages]
            storage.add_message(session_id, StoredMessage(role="user", content=request.message, run_id=run_id))
        except Exception as exc:
            summary = sanitize_failure_message(str(exc)) or "Run preparation failed."
            storage.complete_run(session_id, run_id, status="failed", error_summary=summary)
            raise HTTPException(status_code=500, detail=summary) from exc

        def open_stream() -> RunStream:
            suppress_lifecycle_noise = _suppress_lifecycle_noise(request)
            workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
            input_context = freeze_run_inputs(
                storage,
                deps,
                workspace_root=artifact_workspace_root,
                workspace=workspace,
                session=replace(
                    session, files=request_inputs if request.retry_run_id else list(available_by_path.values())
                ),
                run_id=run_id,
                bound_inputs=bound_inputs,
                request_inputs=request_inputs,
                contract=contract,
                confirmed_design=confirmed_design,
                prior_context=reusable_input_context,
            )
            if request.retry_run_id:
                if input_context["validation_context_invalidated"]:
                    raise ValueError("Original inputs changed while starting the retry.")
                workspace = prepare_retry_workspace(artifact_workspace_root, session, run_id, input_context["inputs"])
            else:
                protect_run_inputs(storage, session, workspace, run_id, input_context["inputs"])
            orchestrated = _use_fusion_orchestrator(request)
            catalog = None
            if not orchestrated:
                try:
                    catalog = load_skill_documents()
                except (ValueError, OSError):
                    catalog = {}
                    warning = AgentEvent(
                        type="trace",
                        session_id=session_id,
                        run_id=run_id,
                        content="内置技能目录加载失败，本轮仅可使用已启用的个人技能。",
                        metadata={"phase": "skill_catalog_error"},
                    )
                    _append_control_event(storage, session_id, run_id, warning)
            task_context = build_task_context(
                storage,
                session,
                request,
                input_context,
                resolved_profile,
                builtin_ids=set(catalog) if catalog is not None else None,
            )
            if request.retry_run_id:
                task_context["retry_run_id"] = request.retry_run_id
            checkpoint_fields: dict[str, Any] = {"version": 1}
            if catalog is not None:
                try:
                    manifest, documents = prepare_skills(task_context, catalog=catalog)
                except SkillSnapshotTooLarge:
                    raise
                except (OSError, ValueError) as exc:
                    raise ValueError("Could not freeze the skill catalog. Check the installed resources.") from exc
                checkpoint_fields = {"version": 2, "skill_snapshot": manifest}
            if not suppress_lifecycle_noise:
                event_task_context = {
                    **task_context,
                    "custom_skills": [
                        {"id": item["id"], "name": item["name"]} for item in task_context["custom_skills"]
                    ],
                    "recalled_memories": [
                        {"memory_id": item.get("memory_id"), "memory_type": item.get("memory_type")}
                        for item in task_context["recalled_memories"]
                    ],
                }
                started = AgentEvent(
                    type="trace",
                    session_id=session_id,
                    run_id=run_id,
                    content="Runtime request started.",
                    metadata={"phase": "runtime_started", "task_context": event_task_context},
                )
                _append_control_event(storage, session_id, run_id, started)
                run_manager.notify(run_id)
            if catalog is None:
                if _use_model_tool_loop(request):
                    orchestrator_tools = make_orchestrator_tools(session)
                    try:
                        orchestrator = deps.orchestrator_cls(
                            workspace=workspace,
                            tools=orchestrator_tools,
                        )
                    except TypeError as exc:
                        if "tools" not in str(exc):
                            raise
                        orchestrator = deps.orchestrator_cls(workspace=workspace)
                else:
                    orchestrator = deps.orchestrator_cls(workspace=workspace)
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
                    task_context={**task_context, DOCUMENTS_KEY: documents},
                    execution_mode=request.execution_mode,
                )
            return RunStream(
                events=runtime_events,
                checkpoint={
                    **checkpoint_fields,
                    "run_id": run_id,
                    "session_id": session_id,
                    "workspace_path": session.workspace_path or session.id,
                    "message": request.message,
                    "files": list(request.files),
                    "history": history,
                    "task_context": task_context,
                    "execution_mode": request.execution_mode,
                    "workspace_before": workspace_before,
                    "suppress_lifecycle_noise": suppress_lifecycle_noise,
                },
            )

        return _make_worker(session, run_id, workspace_before, open_stream)

    @router.post("/api/v1/sessions/{session_id}/messages", responses={200: {"content": {"text/event-stream": {}}}})
    async def stream_message(session_id: str, request: ChatMessageRequest) -> StreamingResponse:
        # Filesystem reads, design validation and database writes can all block.
        worker = await run_in_threadpool(_prepare_message, session_id, request)
        owner_user_id = worker.session.owner_user_id
        run_id = worker.run_id
        try:
            run_manager.start_run(session_id, run_id, worker, on_start_error=worker.fail_start)
        except Exception as exc:
            await run_in_threadpool(worker.fail_start, exc)
            if isinstance(exc, ValueError):
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            raise HTTPException(status_code=503, detail="Unable to start run worker.") from exc

        return StreamingResponse(
            _stream_run_sse(session_id, run_id, owner_user_id=owner_user_id, after_sequence=0),
            media_type="text/event-stream",
            headers=_sse_headers(run_id),
        )

    return router
