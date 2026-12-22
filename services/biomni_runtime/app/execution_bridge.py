from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from types import MethodType
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError
from uuid import uuid4

from biomni.agent.context_budget import ExecutionOutcome, format_execution_output_for_context

if TYPE_CHECKING:
    from biomni.agent.events import AgentEvent

_WRAPPED_ATTRIBUTE = "_omics_execution_bridge_wrapper"


def instrument_a1_execution(agent: Any) -> Any:
    """Make the service-owned A1 executor bridge report each action truthfully."""
    if getattr(agent, _WRAPPED_ATTRIBUTE, False):
        return agent
    original = getattr(agent, "_delegating_runner", None)
    if not callable(original):
        return agent

    def delegating_runner(self: Any, language: str, profile_id: str):
        def runner(code: str) -> str:
            run_id = str(getattr(self, "run_id", "") or "")
            if getattr(self, "_omics_execution_bridge_run_id", None) != run_id:
                self._omics_execution_bridge_run_id = run_id
                self._omics_execution_bridge_blocked = False

            action_id = f"action-{uuid4().hex}"
            events: list[dict[str, Any]] = []
            self._pending_executor_events = events
            if getattr(self, "_omics_execution_bridge_blocked", False):
                message = "A previous executor action has no confirmed terminal result; no retry was started."
                events.append(
                    _error_payload(
                        "executor_run_unresolved",
                        message,
                        action_id=action_id,
                        run_id=run_id,
                        language=language,
                        profile_id=profile_id,
                        execution_uncertain=True,
                    )
                )
                return f"ERROR: {message}"

            stdout_parts: list[str] = []
            stderr_parts: list[str] = []
            completion: dict[str, Any] | None = None
            execution_started = False
            explicit_rejection = False
            invalid_terminal = False
            try:
                stream_kwargs: dict[str, Any] = {
                    "language": language,
                    "profile_id": profile_id,
                    "code": code,
                    "workspace_path": getattr(self, "session_workspace_path", "") or "",
                    "timeout_seconds": self.timeout_seconds,
                    "session_key": getattr(self, "session_key", None),
                    "run_id": run_id or None,
                    "env_id": getattr(self, "env_id", None),
                }
                tenant_uid = getattr(self, "tenant_uid", None)
                if isinstance(tenant_uid, int) and not isinstance(tenant_uid, bool):
                    try:
                        params = inspect.signature(self.executor_client.stream_execute).parameters
                        if "tenant_uid" in params or any(
                            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
                        ):
                            stream_kwargs["tenant_uid"] = tenant_uid
                    except (TypeError, ValueError):
                        pass
                stream = self.executor_client.stream_execute(**stream_kwargs)
                for raw in stream:
                    raw_type, raw_metadata = _raw_event_identity(raw)
                    if raw_type == "execution_completed" and not _valid_completion(raw_metadata, run_id):
                        invalid_terminal = True
                        continue
                    payload = _normalize_event(
                        raw,
                        action_id=action_id,
                        run_id=run_id,
                        language=language,
                        profile_id=profile_id,
                    )
                    event_type = payload["type"]
                    if event_type == "execution_completed":
                        payload["metadata"]["ok"] = _completion_succeeded(payload["metadata"])
                    if event_type not in {
                        "execution_started",
                        "execution_stdout",
                        "execution_stderr",
                        "execution_completed",
                        "error",
                    }:
                        continue
                    events.append(payload)
                    content = str(payload.get("content") or "")
                    metadata = payload["metadata"]
                    if event_type == "execution_started":
                        execution_started = True
                    elif event_type == "execution_stdout":
                        stdout_parts.append(content)
                    elif event_type == "execution_stderr":
                        stderr_parts.append(content)
                    elif event_type == "execution_completed":
                        completion = metadata
                    elif metadata.get("error_code") == "executor_execution_rejected":
                        explicit_rejection = True
            except HTTPError as exc:
                if execution_started:
                    return _record_uncertain_failure(
                        self,
                        events,
                        action_id=action_id,
                        run_id=run_id,
                        language=language,
                        profile_id=profile_id,
                    )
                message = f"Executor rejected the request with HTTP {exc.code}."
                events.append(
                    _error_payload(
                        "executor_execution_rejected",
                        message,
                        action_id=action_id,
                        run_id=run_id,
                        language=language,
                        profile_id=profile_id,
                        http_status=exc.code,
                    )
                )
                return f"ERROR: {message}"
            except (OSError, RuntimeError, ValueError):
                return _record_uncertain_failure(
                    self,
                    events,
                    action_id=action_id,
                    run_id=run_id,
                    language=language,
                    profile_id=profile_id,
                )

            if completion is None:
                if explicit_rejection and not execution_started:
                    message = "Executor rejected the request before execution started."
                    return f"ERROR: {message}"
                return _record_uncertain_failure(
                    self,
                    events,
                    action_id=action_id,
                    run_id=run_id,
                    language=language,
                    profile_id=profile_id,
                    reason="invalid_terminal" if invalid_terminal else "missing_terminal",
                )

            ok = _completion_succeeded(completion)
            raw_exit_code = completion.get("exit_code")
            exit_code = (
                int(raw_exit_code)
                if isinstance(raw_exit_code, int) and not isinstance(raw_exit_code, bool)
                else (0 if ok else 1)
            )
            if not ok and exit_code == 0:
                exit_code = 1
            raw_stdout = "".join(stdout_parts)
            raw_stderr = "".join(stderr_parts)
            self._last_execution_outcome = ExecutionOutcome(
                stdout=raw_stdout,
                stderr=raw_stderr,
                exit_code=exit_code,
            )
            return format_execution_output_for_context(
                stdout=raw_stdout,
                stderr=raw_stderr,
                exit_code=exit_code,
                workspace_path=getattr(self, "session_workspace_path", None),
                step_index=max(1, int(getattr(self, "_execution_rounds", 0) or 1)),
                run_id=run_id or None,
            )

        return runner

    agent._delegating_runner = MethodType(delegating_runner, agent)
    setattr(agent, _WRAPPED_ATTRIBUTE, True)
    return agent


def _record_uncertain_failure(
    agent: Any,
    events: list[dict[str, Any]],
    *,
    action_id: str,
    run_id: str,
    language: str,
    profile_id: str,
    reason: str = "transport_interrupted",
) -> str:
    agent._omics_execution_bridge_blocked = True
    message = "Executor stream ended without a confirmed terminal result."
    events.append(
        _error_payload(
            "executor_stream_incomplete",
            message,
            action_id=action_id,
            run_id=run_id,
            language=language,
            profile_id=profile_id,
            execution_uncertain=True,
            reason=reason,
        )
    )
    return f"ERROR: {message} The action was not retried."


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
