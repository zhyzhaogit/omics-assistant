"""Plan, TodoWrite, and approval state synchronization helpers for Fusion API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from services.fusion_api.app.main_models import ChatSession, EventRecord, PlanApprovalRecord, StoredPlanStep

if TYPE_CHECKING:
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.storage import FusionStorage


def _plan_to_dict(session: ChatSession) -> dict[str, Any]:
    return {"steps": [step.to_dict() for step in _active_plan_steps(session)]}


def _active_plan_steps(session: ChatSession) -> list[StoredPlanStep]:
    return [step for step in session.plan_steps if step.archived_at is None]


def _apply_plan_event(
    storage: FusionStorage, session_id: str, event: AgentEvent, *, checkpoint: dict[str, Any] | None = None
) -> None:
    if event.type == "todo_write":
        _apply_todo_write_event(storage, session_id, event)
        return
    if event.type == "plan_created":
        steps = event.metadata.get("steps") if isinstance(event.metadata, dict) else None
        if not isinstance(steps, list):
            return
        storage.replace_plan_steps(session_id, _steps_from_metadata(steps))
        return
    if event.type == "plan_step_started":
        _update_plan_step_from_event(storage, session_id, event, status="running")
        return
    if event.type == "plan_step_completed":
        _update_plan_step_from_event(storage, session_id, event, status="completed")
        return
    if event.type == "plan_step_failed":
        error = event.metadata.get("error") if isinstance(event.metadata, dict) else None
        _update_plan_step_from_event(storage, session_id, event, status="failed", error=str(error) if error else None)
        return
    if event.type == "done":
        metadata = event.metadata if isinstance(event.metadata, dict) else {}
        if metadata.get("ok") is True:
            _complete_run_plan_steps(storage, session_id, event.run_id)
        return
    if event.type == "enter_plan_mode":
        approval = _approval_from_event(session_id, event)
        if checkpoint is not None:
            if approval is None:
                raise ValueError("Missing approval or run ID")
            record = EventRecord.from_event(session_id, approval.run_id, event)
            storage.request_plan_approval(approval, record, checkpoint)
        elif approval is not None:
            storage.save_plan_approval(approval)


def _apply_todo_write_event(storage: FusionStorage, session_id: str, event: AgentEvent) -> None:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    payload = metadata.get("payload") if isinstance(metadata.get("payload"), dict) else metadata
    if not isinstance(payload, dict):
        return
    if payload.get("mode") == "create":
        steps = payload.get("steps")
        if isinstance(steps, list):
            session = storage.get_session(session_id, include_traces=False)
            if session is None:
                return
            run_prefix = _todo_run_prefix(event.run_id)
            preserved = [step for step in session.plan_steps if not step.id.startswith(run_prefix)]
            current = _steps_from_todo_payload(steps, event.run_id)
            combined = [*preserved, *current]
            for order_index, step in enumerate(combined):
                step.order_index = order_index
            storage.replace_plan_steps(session_id, combined)
        return
    if payload.get("mode") == "update_step":
        try:
            index = int(payload.get("step_num")) - 1
        except (TypeError, ValueError):
            return
        session = storage.get_session(session_id, include_traces=False)
        if session is None or index < 0:
            return
        step_id = f"{_todo_run_prefix(event.run_id)}{index + 1}"
        target = next((step for step in session.plan_steps if step.id == step_id), None)
        if target is None:
            return
        status = _normalize_plan_status(payload.get("status"))
        error = payload.get("error")
        storage.update_plan_step(
            session_id,
            target.id,
            status=status,
            error=str(error) if error else None,
        )


def _steps_from_metadata(steps: list[Any]) -> list[StoredPlanStep]:
    stored: list[StoredPlanStep] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        step_id = str(step.get("id") or f"step-{index + 1}")
        title = str(step.get("title") or step_id)
        status = str(step.get("status") or "pending")
        stored.append(StoredPlanStep(id=step_id, title=title, status=status, order_index=index))
    return stored


def _todo_run_prefix(run_id: str | None) -> str:
    return f"todo-{run_id or 'unscoped'}-"


def _steps_from_todo_payload(steps: list[Any], run_id: str | None) -> list[StoredPlanStep]:
    stored: list[StoredPlanStep] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        step_id = f"{_todo_run_prefix(run_id)}{index + 1}"
        title = str(step.get("title") or step.get("description") or step_id)
        stored.append(
            StoredPlanStep(
                id=step_id,
                title=title,
                status=_normalize_plan_status(step.get("status")),
                order_index=index,
                error=str(step["error"]) if step.get("error") else None,
            )
        )
    return stored


def _normalize_plan_status(value: Any) -> str:
    status = str(value or "pending")
    if status == "running":
        return "in_progress"
    if status == "error":
        return "failed"
    if status in {"pending", "in_progress", "completed", "failed"}:
        return status
    return "pending"


def _complete_run_plan_steps(storage: FusionStorage, session_id: str, run_id: str | None) -> None:
    session = storage.get_session(session_id, include_traces=False)
    if session is None:
        return
    active_steps = _active_plan_steps(session)
    scoped_steps = [step for step in active_steps if step.id.startswith(_todo_run_prefix(run_id))]
    for step in scoped_steps:
        if step.status in {"running", "in_progress"}:
            storage.update_plan_step(session_id, step.id, status="completed", error=None)


def _approval_from_event(session_id: str, event: AgentEvent) -> PlanApprovalRecord | None:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    approval_id = metadata.get("approval_id")
    if not approval_id or not event.run_id:
        return None
    steps = metadata.get("steps")
    plan_id = metadata.get("plan_id")
    approval_kind = metadata.get("approval_kind")
    approval_metadata: dict[str, Any] = {
        "approval_kind": str(approval_kind) if isinstance(approval_kind, str) and approval_kind else "plan",
    }
    package_request = metadata.get("package_request")
    if isinstance(package_request, dict):
        approval_metadata["package_request"] = dict(package_request)
    return PlanApprovalRecord(
        approval_id=str(approval_id),
        session_id=session_id,
        run_id=event.run_id,
        plan_id=str(plan_id) if plan_id else None,
        status="pending",
        summary=event.content or "Review the proposed plan before continuing.",
        steps=steps if isinstance(steps, list) else [],
        metadata=approval_metadata,
        created_at=event.timestamp,
        updated_at=event.timestamp,
    )


def _update_plan_step_from_event(
    storage: FusionStorage,
    session_id: str,
    event: AgentEvent,
    *,
    status: str,
    error: str | None = None,
) -> None:
    step_id = event.metadata.get("step_id") if isinstance(event.metadata, dict) else None
    if not step_id:
        return
    storage.update_plan_step(session_id, str(step_id), status=status, error=error)
