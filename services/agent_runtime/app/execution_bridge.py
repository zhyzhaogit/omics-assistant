from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from omics_assistant.agent.events import AgentEvent


def _normalize_event(
    raw: Any,
    *,
    action_id: str,
    run_id: str,
    language: str,
    profile_id: str,
) -> dict[str, Any]:
    if isinstance(raw, dict):
        event_type = str(raw.get("type") or "")
        content = raw.get("content")
        raw_metadata = raw.get("metadata")
    else:
        event_type = str(getattr(raw, "type", "") or "")
        content = getattr(raw, "content", None)
        raw_metadata = getattr(raw, "metadata", None)
    metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
    metadata["action_id"] = action_id
    if event_type == "execution_started" and not metadata.get("run_id"):
        # An inferred display ID must not authenticate the original executor receipt.
        metadata["unverified_run_id"] = True
    metadata.setdefault("run_id", run_id)
    metadata["language"] = metadata.get("language") or language
    metadata["profile_id"] = metadata.get("profile_id") or profile_id
    return {"type": event_type, "content": content, "metadata": metadata}


def _raw_event_identity(raw: Any) -> tuple[str, dict[str, Any]]:
    if isinstance(raw, dict):
        event_type = str(raw.get("type") or "")
        raw_metadata = raw.get("metadata")
    else:
        event_type = str(getattr(raw, "type", "") or "")
        raw_metadata = getattr(raw, "metadata", None)
    return event_type, dict(raw_metadata) if isinstance(raw_metadata, dict) else {}


def _valid_completion(metadata: dict[str, Any], run_id: str) -> bool:
    return bool(
        run_id
        and metadata.get("run_id") == run_id
        and type(metadata.get("exit_code")) is int
        and type(metadata.get("timed_out")) is bool
        and type(metadata.get("cancelled")) is bool
    )


def _completion_succeeded(metadata: dict[str, Any]) -> bool:
    return bool(
        metadata.get("exit_code") == 0 and metadata.get("timed_out") is False and metadata.get("cancelled") is False
    )


def _error_payload(
    error_code: str,
    message: str,
    *,
    action_id: str,
    run_id: str,
    language: str,
    profile_id: str,
    **details: Any,
) -> dict[str, Any]:
    return {
        "type": "error",
        "content": message,
        "metadata": {
            "error_code": error_code,
            "retryable": False,
            "action_id": action_id,
            "run_id": run_id,
            "language": language,
            "profile_id": profile_id,
            **details,
        },
    }


@dataclass
class ExecutionLedger:
    """Request-local action state used for success and cancellation decisions."""

    run_id: str
    actions: dict[str, str] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    non_executor_error: bool = False
    _implicit_action: str | None = None
    _sequence: int = 0

    def observe(self, event: AgentEvent) -> None:
        error_code = str(event.metadata.get("error_code") or "")
        executor_event = event.type in {
            "execution_started",
            "execution_stdout",
            "execution_stderr",
            "execution_completed",
        } or (event.type == "error" and error_code.startswith("executor_"))
        if not executor_event:
            if event.type == "error":
                self.non_executor_error = True
            return

        action_id = str(event.metadata.get("action_id") or "") or self._action_for(event.type)
        if action_id not in self.actions:
            self.actions[action_id] = "unresolved"
            self.order.append(action_id)
        self._implicit_action = action_id

        if event.type == "execution_completed":
            exit_code = event.metadata.get("exit_code")
            timed_out = event.metadata.get("timed_out")
            cancelled = event.metadata.get("cancelled")
            if (
                event.metadata.get("run_id") != self.run_id
                or type(exit_code) is not int
                or type(timed_out) is not bool
                or type(cancelled) is not bool
            ):
                self.actions[action_id] = "unresolved"
                return
            succeeded = exit_code == 0 and not timed_out and not cancelled
            self.actions[action_id] = "succeeded" if succeeded else "failed"
            self._implicit_action = None
        elif event.type == "error":
            if error_code == "executor_execution_rejected":
                self.actions[action_id] = "failed"
                self._implicit_action = None
            else:
                self.actions[action_id] = "unresolved"

    def permits_success(self) -> bool:
        if self.non_executor_error or self.has_unresolved:
            return False
        if not self.order:
            return True
        return self.actions[self.order[-1]] == "succeeded"

    @property
    def has_activity(self) -> bool:
        return bool(self.order)

    @property
    def has_unresolved(self) -> bool:
        return any(status == "unresolved" for status in self.actions.values())

    @property
    def all_actions_terminal(self) -> bool:
        return self.has_activity and not self.has_unresolved

    def _action_for(self, event_type: str) -> str:
        if self._implicit_action is not None and event_type != "execution_started":
            return self._implicit_action
        self._sequence += 1
        return f"implicit-action-{self._sequence}"
