from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

EventType = Literal[
    "session_created",
    "user_message",
    "assistant_delta",
    "assistant_message",
    "plan_created",
    "plan_step_started",
    "plan_step_completed",
    "plan_step_failed",
    "todo_write",
    "enter_plan_mode",
    "exit_plan_mode",
    "plan_approved",
    "plan_rejected",
    "run_cancelled",
    "retrieval_started",
    "retrieval_completed",
    "tool_call_started",
    "tool_call_delta",
    "tool_call_completed",
    "tool_result",
    "execution_started",
    "execution_stdout",
    "execution_stderr",
    "execution_completed",
    "artifact_created",
    "report_generated",
    "trace",
    "final_answer",
    "done",
    "error",
    "failure_converged",
]

_INTERNAL_TEXT_MARKERS = (
    "Each response must include",
    "标签解析失败",
    "format retry",
    "Please retry with the required format",
)


@dataclass(slots=True)
class AgentEvent:
    type: EventType
    session_id: str | None = None
    run_id: str | None = None
    content: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def error_event(
    error_code: str,
    message: str,
    *,
    session_id: str | None = None,
    run_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AgentEvent:
    if not error_code:
        raise ValueError("error_code is required")
    if not message:
        raise ValueError("message is required")
    metadata = {"error_code": error_code}
    if details:
        metadata.update(details)
    return AgentEvent(
        type="error",
        session_id=session_id,
        run_id=run_id,
        content=message,
        metadata=metadata,
    )


def artifact_created(
    *,
    name: str,
    path: str,
    mime_type: str,
    size_bytes: int,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not name:
        raise ValueError("artifact name is required")
    if not path:
        raise ValueError("artifact path is required")
    if not mime_type:
        raise ValueError("artifact mime_type is required")
    if size_bytes < 0:
        raise ValueError("artifact size_bytes must be non-negative")
    return AgentEvent(
        type="artifact_created",
        session_id=session_id,
        run_id=run_id,
        metadata={
            "name": name,
            "path": path,
            "mime_type": mime_type,
            "size_bytes": size_bytes,
        },
    )


def final_answer(
    content: str,
    *,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not content or not content.strip():
        raise ValueError("final answer content is required")
    if any(marker in content for marker in _INTERNAL_TEXT_MARKERS):
        raise ValueError("final answer contains internal retry/parser text")
    return AgentEvent(
        type="final_answer",
        session_id=session_id,
        run_id=run_id,
        content=content,
    )


def todo_write(
    payload: dict[str, Any],
    *,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not isinstance(payload, dict):
        raise ValueError("todo_write payload must be a mapping")
    mode = payload.get("mode")
    if mode not in {"create", "update_step"}:
        raise ValueError("todo_write payload mode must be create or update_step")
    if mode == "create" and not isinstance(payload.get("steps"), list):
        raise ValueError("todo_write create payload requires steps")
    if mode == "update_step" and "step_num" not in payload:
        raise ValueError("todo_write update_step payload requires step_num")
    return AgentEvent(
        type="todo_write",
        session_id=session_id,
        run_id=run_id,
        metadata={"payload": payload},
    )


def enter_plan_mode(
    *,
    summary: str,
    steps: list[dict[str, Any]],
    approval_id: str,
    plan_id: str | None = None,
    inspected_context: dict[str, Any] | None = None,
    execution_mode: str | None = None,
    approval_kind: str = "plan",
    package_request: dict[str, Any] | None = None,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not summary or not summary.strip():
        raise ValueError("plan summary is required")
    if not approval_id:
        raise ValueError("approval_id is required")
    if not isinstance(steps, list):
        raise ValueError("plan steps must be a list")
    if approval_kind not in {"plan", "package_install"}:
        raise ValueError("approval_kind must be 'plan' or 'package_install'")
    metadata: dict[str, Any] = {
        "approval_id": approval_id,
        "approval_kind": approval_kind,
        "steps": steps,
        "phase": "plan_approval_requested",
    }
    if isinstance(package_request, dict) and package_request:
        metadata["package_request"] = dict(package_request)
    if plan_id:
        metadata["plan_id"] = plan_id
    if isinstance(inspected_context, dict) and inspected_context:
        metadata["inspected_context"] = inspected_context
    if execution_mode:
        metadata["execution_mode"] = execution_mode
    return AgentEvent(
        type="enter_plan_mode",
        session_id=session_id,
        run_id=run_id,
        content=summary,
        metadata=metadata,
    )


def exit_plan_mode(
    approval_id: str,
    *,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not approval_id:
        raise ValueError("approval_id is required")
    return AgentEvent(
        type="exit_plan_mode",
        session_id=session_id,
        run_id=run_id,
        metadata={"approval_id": approval_id},
    )


def plan_approved(
    approval_id: str,
    *,
    action: str = "approve",
    feedback: str | None = None,
    resumed: bool = False,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not approval_id:
        raise ValueError("approval_id is required")
    metadata: dict[str, Any] = {
        "approval_id": approval_id,
        "action": action,
        "decision": "approved",
        "resumed": resumed,
        "phase": "plan_resumed",
    }
    if feedback:
        metadata["feedback"] = feedback
    return AgentEvent(
        type="plan_approved",
        session_id=session_id,
        run_id=run_id,
        metadata=metadata,
    )


def plan_rejected(
    approval_id: str,
    *,
    reason: str | None = None,
    feedback: str | None = None,
    session_id: str | None = None,
    run_id: str | None = None,
) -> AgentEvent:
    if not approval_id:
        raise ValueError("approval_id is required")
    resolved_feedback = feedback if feedback is not None else reason
    metadata: dict[str, Any] = {
        "approval_id": approval_id,
        "action": "reject",
        "decision": "rejected",
    }
    if resolved_feedback:
        metadata["reason"] = resolved_feedback
        metadata["feedback"] = resolved_feedback
    return AgentEvent(
        type="plan_rejected",
        session_id=session_id,
        run_id=run_id,
        metadata=metadata,
    )
