"""Execution receipts shared by the runtime and the Fusion stream consumer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from omics_assistant.agent.events import AgentEvent


def execution_stop_uncertain(data: dict[str, Any]) -> bool:
    # A post-start executor error carries no stop proof, unlike a code failure.
    unresolved_codes = ("executor_stream_incomplete", "executor_run_unresolved", "executor_execution_failed")
    return (
        data.get("execution_uncertain", False) is not False
        or data.get("terminated", True) is not True
        or data.get("error_code") in unresolved_codes
        or data.get("reason") == "missing_terminal"
        or any(data.get(key) == "execution_uncertain" for key in ("status", "run_status", "terminal_status"))
    )


def execution_reports_failure(data: dict[str, Any]) -> bool:
    flags = ("failed", "rejected", "interrupted")
    failed_statuses = (*flags, "cancelled", "timed_out", "error")
    return bool(
        data.get("error_code")
        or data.get("error_summary")
        or data.get("error")
        or any(data.get(key, False) is not False for key in flags)
        or any(data.get(key) in failed_statuses for key in ("status", "run_status", "terminal_status"))
    )


def cancellation_receipt(data: Any, run_id: str, session_id: str | None = None) -> dict[str, bool]:
    """Validate the original wire evidence before reducing it to the three acknowledgement flags."""
    if not isinstance(data, dict) or data.get("run_id") != run_id:
        raise ValueError("Cancellation receipt run_id does not match")
    if session_id is not None and data.get("session_id") != session_id:
        raise ValueError("Cancellation receipt session_id does not match")
    ack = {key: data.get(key) for key in ("accepted", "terminated")}
    ack["namespace_reset"] = data.get("namespace_reset", False)
    if any(type(value) is not bool for value in ack.values()) or (ack["terminated"] and not ack["accepted"]):
        raise ValueError("Invalid cancellation acknowledgement")
    for source in (data, data.get("metadata", {})):
        if not isinstance(source, dict):
            raise ValueError("Invalid cancellation metadata")
        for key in ("run_id", "session_id"):
            if key in source and (not isinstance(source[key], str) or source[key] != data.get(key)):
                raise ValueError(f"Invalid cancellation {key}")
        for key, value in {**ack, "cancelled": ack["terminated"]}.items():
            if source.get(key, value) is not value:
                raise ValueError(f"Inconsistent cancellation {key}")
        if source.get("unverified_run_id", False) is not False or (
            ack["terminated"] and (execution_stop_uncertain(source) or source.get("ok", True) is not True)
        ):
            raise ValueError("Unverified cancellation receipt")
    return ack


def valid_completion(metadata: dict[str, Any], run_id: str) -> bool:
    return bool(
        run_id
        and metadata.get("run_id") == run_id
        and not metadata.get("unverified_run_id")
        and not execution_stop_uncertain(metadata)
        and type(metadata.get("exit_code")) is int
        and type(metadata.get("timed_out")) is bool
        and type(metadata.get("cancelled")) is bool
    )


def completion_succeeded(metadata: dict[str, Any]) -> bool:
    return bool(
        metadata.get("ok", True) is True
        and type(metadata.get("exit_code")) is int
        and metadata.get("exit_code") == 0
        and metadata.get("timed_out") is False
        and metadata.get("cancelled") is False
        and not execution_stop_uncertain(metadata)
        and not execution_reports_failure(metadata)
    )


def verified_execution_success(metadata: dict[str, Any], run_id: str) -> bool:
    """Only the executor bridge can infer an absent ok before emitting an action receipt."""
    action = metadata.get("action_id")
    return bool(
        isinstance(action, str)
        and action.strip()
        and metadata.get("ok") is True
        and valid_completion(metadata, run_id)
        and completion_succeeded(metadata)
    )


def runtime_done_succeeded(metadata: dict[str, Any]) -> bool:
    """Chat completion can omit executor fields but must not contradict a success."""
    return (
        metadata.get("ok") is True
        and not metadata.get("unverified_run_id")
        and completion_succeeded({"exit_code": 0, "cancelled": False, "timed_out": False, **metadata})
    )


@dataclass
class ExecutionLedger:
    """Request-local action state used for success and cancellation decisions."""

    run_id: str
    actions: dict[str, str] = field(default_factory=dict)
    non_executor_error: bool = False
    invalid_receipt: bool = False
    stop_uncertain: bool = False
    _implicit_action: str | None = None
    _sequence: int = 0
    _actions_at_last_failure: int = 0

    def observe(self, event: AgentEvent) -> None:
        error_code = str(event.metadata.get("error_code") or "")
        if event.type in {"done", "error", "tool_result", "execution_completed", "execution_started"}:
            self.stop_uncertain |= execution_stop_uncertain(event.metadata)
        executor_event = event.type in {
            "execution_started",
            "execution_stdout",
            "execution_stderr",
            "execution_completed",
        } or (event.type == "error" and error_code.startswith("executor_"))
        if not executor_event:
            if event.type in {"error", "failure_converged"}:
                self.non_executor_error = True
            return

        action_id = event.metadata.get("action_id")
        rejected = event.type == "error" and error_code == "executor_execution_rejected"
        terminal = event.type == "execution_completed" or rejected
        identified = isinstance(action_id, str) and bool(action_id.strip())
        if not identified:
            if terminal:
                self.invalid_receipt = True
            action_id = self._action_for(new_action=terminal or event.type == "execution_started")
        if action_id not in self.actions:
            self.actions[action_id] = "unresolved"
        elif event.type == "execution_started":
            # A reused ID cannot carry the earlier action's stop proof.
            self.invalid_receipt = True
            self.actions[action_id] = "unresolved"
        elif self.actions[action_id] != "unresolved" and (
            terminal or event.type in {"execution_stdout", "execution_stderr"}
        ):
            self.invalid_receipt = True
            if event.type == "execution_completed":
                event.metadata["ok"] = False
            return
        self._implicit_action = action_id

        if event.type == "execution_completed":
            if not valid_completion(event.metadata, self.run_id):
                event.metadata["ok"] = False
                self.invalid_receipt = True
                return
            if type(event.metadata.get("ok")) is not bool:
                self.invalid_receipt = True
            succeeded = identified and event.metadata.get("ok") is True and completion_succeeded(event.metadata)
            event.metadata["ok"] = succeeded
            self.actions[action_id] = "succeeded" if succeeded else "failed"
            self._implicit_action = None
        elif event.type == "error":
            if (
                rejected
                and not event.metadata.get("unverified_run_id")
                and not execution_stop_uncertain(event.metadata)
            ):
                self.actions[action_id] = "failed"
                self._implicit_action = None
            else:
                self.actions[action_id] = "unresolved"

        if self.actions[action_id] == "failed":
            # All actions already observed (including in-flight siblings) predate
            # recovery. Only a new action can cross this boundary.
            self._actions_at_last_failure = len(self.actions)

    def permits_success(self) -> bool:
        if self.non_executor_error or self.invalid_receipt or self.has_unresolved:
            return False
        # With no unresolved actions, any action added since the last failure
        # necessarily has a successful terminal receipt.
        return self._actions_at_last_failure == 0 or len(self.actions) > self._actions_at_last_failure

    @property
    def has_unresolved(self) -> bool:
        return self.stop_uncertain or any(status == "unresolved" for status in self.actions.values())

    def _action_for(self, *, new_action: bool) -> str:
        if self._implicit_action is not None and not new_action:
            return self._implicit_action
        self._sequence += 1
        return f"implicit-action-{self._sequence}"
