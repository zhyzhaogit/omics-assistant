from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from biomni.agent.events import AgentEvent, artifact_created, error_event, final_answer, todo_write
from biomni.agent.failure_tracker import sanitize_failure_message

ActionProvider = Callable[[str, dict[str, Any]], Iterable[Mapping[str, Any] | str]]
ToolCallable = Callable[[dict[str, Any], dict[str, Any]], Any]


@dataclass(frozen=True, slots=True)
class ToolExecutionResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class InvalidModelAction(ValueError):
    """Raised when a model-owned loop action is malformed or unsafe."""


class ModelOwnedToolLoop:
    """Execute a minimal model-owned action stream and expose stable agent events.

    The loop is deliberately provider/tool injected: callers own prompting and model
    selection, while this class owns action JSON parsing, validation, tool dispatch,
    event ordering, and sanitized failure behavior.
    """

    def __init__(
        self,
        *,
        action_provider: ActionProvider,
        tools: Mapping[str, ToolCallable] | None = None,
        workspace: str | Path | None = None,
        max_invalid_actions: int = 2,
        max_actions: int = 100,
    ) -> None:
        if max_invalid_actions < 1:
            raise ValueError("max_invalid_actions must be at least 1")
        if max_actions < 1:
            raise ValueError("max_actions must be at least 1")
        self.action_provider = action_provider
        self.tools = dict(tools or {})
        self.workspace = Path(workspace).resolve() if workspace is not None else None
        self.max_invalid_actions = max_invalid_actions
        self.max_actions = max_actions

    def stream_task(
        self,
        message: str,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        files: list[str] | None = None,
    ) -> Iterator[AgentEvent]:
        if not message or not message.strip():
            raise ValueError("message is required")

        context = self._context(message, session_id=session_id, run_id=run_id, files=files)
        invalid_count = 0
        ok = True

        try:
            actions = self.action_provider(message, context)
            action_count = 0
            for raw_action in actions:
                if action_count >= self.max_actions:
                    ok = False
                    yield error_event(
                        "model_action_budget_exceeded",
                        "Model action loop stopped after reaching the configured action budget.",
                        session_id=session_id,
                        run_id=run_id,
                        details={"retryable": False, "max_actions": self.max_actions},
                    )
                    yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
                    return
                action_count += 1
                try:
                    action = self._parse_action(raw_action)
                    yield from self._emit_action(action, context, session_id=session_id, run_id=run_id)
                except InvalidModelAction:
                    invalid_count += 1
                    retryable = invalid_count < self.max_invalid_actions
                    if retryable:
                        yield error_event(
                            "invalid_model_action",
                            "Invalid model action; retrying.",
                            session_id=session_id,
                            run_id=run_id,
                            details={"retryable": True, "invalid_count": invalid_count},
                        )
                        continue
                    ok = False
                    yield error_event(
                        "invalid_model_action",
                        "Model action loop stopped after repeated invalid actions.",
                        session_id=session_id,
                        run_id=run_id,
                        details={"retryable": False, "invalid_count": invalid_count},
                    )
                    yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
                    return
        except Exception as exc:  # pragma: no cover - defensive, behavior covered through public events
            ok = False
            safe_message = sanitize_failure_message(str(exc)) or "Model action loop failed."
            yield error_event(
                "model_action_loop_error",
                safe_message,
                session_id=session_id,
                run_id=run_id,
                details={"retryable": False},
            )

        yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": ok})

    def _context(
        self,
        message: str,
        *,
        session_id: str | None,
        run_id: str | None,
        files: list[str] | None,
    ) -> dict[str, Any]:
        context: dict[str, Any] = {
            "message": message,
            "session_id": session_id,
            "run_id": run_id,
            "files": list(files or []),
        }
        if self.workspace is not None:
            context["workspace"] = str(self.workspace)
        return context

    def _parse_action(self, raw_action: Mapping[str, Any] | str) -> dict[str, Any]:
        if isinstance(raw_action, str):
            try:
                parsed = json.loads(raw_action)
            except json.JSONDecodeError as exc:
                raise InvalidModelAction("action must be valid JSON") from exc
        else:
            parsed = dict(raw_action)
        if not isinstance(parsed, dict):
            raise InvalidModelAction("action must be a JSON object")
        action_type = parsed.get("type")
        if not isinstance(action_type, str) or not action_type:
            raise InvalidModelAction("action type is required")
        return parsed

    def _emit_action(
        self,
        action: dict[str, Any],
        context: dict[str, Any],
        *,
        session_id: str | None,
        run_id: str | None,
    ) -> Iterator[AgentEvent]:
        action_type = action["type"]
        if action_type == "plan":
            yield self._plan_event(action, session_id=session_id, run_id=run_id)
            return
        if action_type == "todo":
            payload = action.get("payload")
            if not isinstance(payload, dict):
                raise InvalidModelAction("todo action requires payload")
            yield todo_write(payload, session_id=session_id, run_id=run_id)
            return
        if action_type == "tool_call":
            yield from self._tool_call_events(action, context, session_id=session_id, run_id=run_id)
            return
        if action_type == "assistant_delta":
            content = action.get("content")
            if not isinstance(content, str):
                raise InvalidModelAction("assistant_delta action requires content")
            yield AgentEvent(type="assistant_delta", session_id=session_id, run_id=run_id, content=content)
            return
        if action_type == "final_answer":
            content = action.get("content")
            if not isinstance(content, str):
                raise InvalidModelAction("final_answer action requires content")
            yield final_answer(content, session_id=session_id, run_id=run_id)
            return
        if action_type == "done":
            yield AgentEvent(
                type="done",
                session_id=session_id,
                run_id=run_id,
                metadata={"ok": bool(action.get("ok", True))},
            )
            return
        raise InvalidModelAction("unsupported action type")

    def _plan_event(
        self,
        action: dict[str, Any],
        *,
        session_id: str | None,
        run_id: str | None,
    ) -> AgentEvent:
        steps = action.get("steps")
        if not isinstance(steps, list):
            raise InvalidModelAction("plan action requires steps")
        content = action.get("summary")
        if content is not None and not isinstance(content, str):
            raise InvalidModelAction("plan summary must be a string")
        return AgentEvent(
            type="plan_created",
            session_id=session_id,
            run_id=run_id,
            content=content,
            metadata={"steps": steps},
        )

    def _tool_call_events(
        self,
        action: dict[str, Any],
        context: dict[str, Any],
        *,
        session_id: str | None,
        run_id: str | None,
    ) -> Iterator[AgentEvent]:
        action_id = action.get("id") or action.get("action_id")
        tool_name = action.get("tool_name")
        arguments = action.get("arguments")
        if not isinstance(action_id, str) or not action_id:
            raise InvalidModelAction("tool_call action requires id")
        if not isinstance(tool_name, str) or not tool_name:
            raise InvalidModelAction("tool_call action requires tool_name")
        if not isinstance(arguments, dict):
            raise InvalidModelAction("tool_call action requires object arguments")
        tool = self.tools.get(tool_name)
        if tool is None:
            raise InvalidModelAction("tool is not available")

        yield AgentEvent(
            type="tool_call_started",
            session_id=session_id,
            run_id=run_id,
            content=action.get("content") if isinstance(action.get("content"), str) else None,
            metadata={"action_id": action_id, "tool_name": tool_name},
        )

        try:
            result = _coerce_tool_result(tool(arguments, context))
        except Exception as exc:
            safe_message = sanitize_failure_message(str(exc)) or "Tool execution failed."
            yield AgentEvent(
                type="execution_stderr",
                session_id=session_id,
                run_id=run_id,
                content=f"{safe_message}\n",
                metadata={"action_id": action_id, "tool_name": tool_name, "stream": "stderr"},
            )
            yield AgentEvent(
                type="execution_completed",
                session_id=session_id,
                run_id=run_id,
                metadata={"action_id": action_id, "tool_name": tool_name, "exit_code": 1, "ok": False},
            )
            yield error_event(
                "tool_execution_error",
                safe_message,
                session_id=session_id,
                run_id=run_id,
                details={"retryable": False, "action_id": action_id, "tool_name": tool_name},
            )
            return

        if result.stdout:
            yield AgentEvent(
                type="execution_stdout",
                session_id=session_id,
                run_id=run_id,
                content=result.stdout,
                metadata={"action_id": action_id, "tool_name": tool_name, "stream": "stdout"},
            )
        if result.stderr:
            yield AgentEvent(
                type="execution_stderr",
                session_id=session_id,
                run_id=run_id,
                content=result.stderr,
                metadata={"action_id": action_id, "tool_name": tool_name, "stream": "stderr"},
            )
        yield AgentEvent(
            type="execution_completed",
            session_id=session_id,
            run_id=run_id,
            metadata={
                "action_id": action_id,
                "tool_name": tool_name,
                "exit_code": result.exit_code,
                "ok": result.ok,
                **result.metadata,
            },
        )
        for artifact in result.artifacts:
            yield self._artifact_event(
                artifact,
                action_id=action_id,
                tool_name=tool_name,
                session_id=session_id,
                run_id=run_id,
            )

    def _artifact_event(
        self,
        artifact: Mapping[str, Any],
        *,
        action_id: str,
        tool_name: str,
        session_id: str | None,
        run_id: str | None,
    ) -> AgentEvent:
        name = artifact.get("name")
        path = artifact.get("path")
        mime_type = artifact.get("mime_type")
        size_bytes = artifact.get("size_bytes")
        if not isinstance(name, str) or not isinstance(path, str) or not isinstance(mime_type, str):
            raise InvalidModelAction("artifact requires name, path, and mime_type")
        if not isinstance(size_bytes, int):
            raise InvalidModelAction("artifact requires integer size_bytes")
        _validate_relative_artifact_path(path)
        event = artifact_created(
            name=name,
            path=path,
            mime_type=mime_type,
            size_bytes=size_bytes,
            session_id=session_id,
            run_id=run_id,
        )
        event.metadata.update({"action_id": action_id, "tool_name": tool_name})
        return event


def _coerce_tool_result(value: Any) -> ToolExecutionResult:
    if isinstance(value, ToolExecutionResult):
        return value
    if isinstance(value, Mapping):
        return ToolExecutionResult(
            stdout=str(value.get("stdout") or ""),
            stderr=str(value.get("stderr") or ""),
            exit_code=int(value.get("exit_code", 0)),
            artifacts=[dict(artifact) for artifact in value.get("artifacts") or []],
            metadata=dict(value.get("metadata") or {}),
        )
    raise InvalidModelAction("tool returned an unsupported result")


def _validate_relative_artifact_path(path: str) -> None:
    normalized = path.replace("\\", "/")
    if not normalized or normalized.startswith("/") or normalized.startswith("~"):
        raise InvalidModelAction("artifact path must be relative")
    if any(part in {"", ".", ".."} for part in normalized.split("/")):
        raise InvalidModelAction("artifact path must be relative")
    if Path(normalized).is_absolute():
        raise InvalidModelAction("artifact path must be relative")
