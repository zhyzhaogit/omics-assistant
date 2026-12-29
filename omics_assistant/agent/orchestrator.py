from __future__ import annotations

import csv
import inspect
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from collections.abc import Iterator

from omics_assistant.agent.events import AgentEvent, artifact_created, error_event
from omics_assistant.agent.execution_receipts import completion_succeeded, valid_completion
from omics_assistant.agent.executor_client import ExecutionStreamEvent
from omics_assistant.agent.failure_tracker import sanitize_failure_message


@dataclass(frozen=True, slots=True)
class FusionOrchestratorArtifact:
    name: str
    path: str
    mime_type: str
    size_bytes: int


class FusionAgentOrchestrator:
    """Minimal opt-in controller-owned loop for Fusion product runs.

    When tool adapters are injected, route through the executor-backed public
    orchestrator stream so product runs exercise the same boundary as smoke and
    integration tests. Without injected tools, preserve the deterministic local
    artifact writer used by legacy tests and rollback paths.
    """

    def __init__(
        self,
        *,
        workspace: Path,
        artifact_path: str = "results/orchestrator_summary.csv",
        tools: dict[str, Any] | None = None,
    ) -> None:
        self.workspace = workspace.resolve()
        self.artifact_path = artifact_path
        self.tools = tools

    def stream_task(
        self,
        message: str,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        files: list[str] | None = None,
        tenant_uid: int | None = None,
    ) -> Iterator[AgentEvent]:
        if self.tools is not None:
            yield from stream_task(
                message,
                workspace=self.workspace,
                tools=self.tools,
                session_id=session_id,
                run_id=run_id,
                files=files,
                tenant_uid=tenant_uid,
            )
            return

        del files
        target = self._safe_artifact_target(self.artifact_path)
        run_id = run_id or uuid4().hex
        step_id = "orchestrator-step-1"
        execution = {
            "run_id": run_id,
            "action_id": uuid4().hex,
            "step_id": step_id,
            "source": "fusion_orchestrator",
        }
        yield AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Fusion Agent Orchestrator selected.",
            metadata={"phase": "fusion_orchestrator_started", "source": "fusion_orchestrator"},
        )
        yield AgentEvent(
            type="plan_created",
            session_id=session_id,
            run_id=run_id,
            content="Fusion Agent Orchestrator plan created.",
            metadata={
                "source": "fusion_orchestrator",
                "steps": [
                    {
                        "id": step_id,
                        "title": "Create deterministic CSV artifact",
                        "status": "pending",
                    }
                ],
            },
        )
        yield AgentEvent(
            type="plan_step_started",
            session_id=session_id,
            run_id=run_id,
            content="Creating deterministic CSV artifact.",
            metadata=execution.copy(),
        )
        yield AgentEvent(
            type="tool_call_started",
            session_id=session_id,
            run_id=run_id,
            content="execute_python: write orchestrator summary CSV",
            metadata={**execution, "tool_name": "execute_python"},
        )
        yield AgentEvent(
            type="execution_stdout",
            session_id=session_id,
            run_id=run_id,
            content="Writing orchestrator_summary.csv\n",
            metadata={**execution, "stream": "stdout"},
        )

        try:
            before = _output_version(target)
            artifact = self._write_summary_artifact(message)
            after = _output_version(target)
            if artifact.path != self.artifact_path or after is None or after == before:
                raise ValueError("Summary CSV was not created by this action.")
            if not artifact.size_bytes or after[2] != artifact.size_bytes:
                raise ValueError("Invalid summary CSV size.")
            artifact_payload = {**asdict(artifact), "action_id": execution["action_id"]}
        except Exception as exc:
            safe_message = sanitize_failure_message(str(exc)) or "Fusion orchestrator execution failed."
            yield AgentEvent(
                type="execution_stderr",
                session_id=session_id,
                run_id=run_id,
                content=f"{safe_message}\n",
                metadata={**execution, "stream": "stderr"},
            )
            yield AgentEvent(
                type="execution_completed",
                session_id=session_id,
                run_id=run_id,
                content="Python execution failed.",
                metadata={
                    **execution,
                    "tool_name": "execute_python",
                    "cancelled": False,
                    "timed_out": False,
                    "exit_code": 1,
                    "ok": False,
                },
            )
            yield AgentEvent(
                type="plan_step_failed",
                session_id=session_id,
                run_id=run_id,
                content=safe_message,
                metadata={**execution, "error": safe_message},
            )
            yield AgentEvent(
                type="error",
                session_id=session_id,
                run_id=run_id,
                content=safe_message,
                metadata={**execution, "error_code": "orchestrator_execution_failed", "retryable": False},
            )
            yield AgentEvent(
                type="done",
                session_id=session_id,
                run_id=run_id,
                metadata={"ok": False, "source": "fusion_orchestrator"},
            )
            return

        yield AgentEvent(
            type="execution_completed",
            session_id=session_id,
            run_id=run_id,
            content="Python execution completed.",
            metadata={
                **execution,
                "tool_name": "execute_python",
                "cancelled": False,
                "timed_out": False,
                "exit_code": 0,
                "ok": True,
                "artifacts": [artifact_payload],
            },
        )
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            run_id=run_id,
            metadata={**artifact_payload, "step_id": step_id, "source": "fusion_orchestrator"},
        )
        yield AgentEvent(
            type="plan_step_completed",
            session_id=session_id,
            run_id=run_id,
            content="CSV artifact created.",
            metadata=execution,
        )
        yield AgentEvent(
            type="final_answer",
            session_id=session_id,
            run_id=run_id,
            content=(
                "Fusion Agent Orchestrator completed one controlled step and created "
                f"`{artifact.path}` for replayable inspection."
            ),
            metadata={"source": "fusion_orchestrator", "artifact_path": artifact.path},
        )
        yield AgentEvent(
            type="done",
            session_id=session_id,
            run_id=run_id,
            metadata={"ok": True, "source": "fusion_orchestrator"},
        )

    def _write_summary_artifact(self, message: str) -> FusionOrchestratorArtifact:
        target = self._safe_artifact_target(self.artifact_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        rows: list[dict[str, Any]] = [
            {"metric": "controller", "value": "fusion_agent_orchestrator"},
            {"metric": "step_count", "value": "1"},
            {"metric": "message_character_count", "value": str(len(message))},
        ]
        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["metric", "value"])
            writer.writeheader()
            writer.writerows(rows)
        with target.open(newline="", encoding="utf-8") as handle:
            if list(csv.DictReader(handle)) != rows:
                raise ValueError("Invalid summary CSV.")
        return FusionOrchestratorArtifact(
            name=target.name,
            path=self.artifact_path,
            mime_type="text/csv",
            size_bytes=target.stat().st_size,
        )

    def _safe_artifact_target(self, relative_path: str) -> Path:
        normalized = relative_path.replace("\\", "/")
        if not normalized or normalized.startswith("/") or normalized.startswith("~"):
            raise ValueError("artifact path must be a safe relative path")
        if any(part in {"", ".", ".."} for part in normalized.split("/")):
            raise ValueError("artifact path must be a safe relative path")
        path = Path(normalized)
        if path.is_absolute():
            raise ValueError("artifact path must be a safe relative path")
        target = self.workspace / path
        resolved_parent = target.parent.resolve()
        resolved_parent.relative_to(self.workspace)
        if target.is_symlink():
            raise ValueError("artifact target must not be a symlink")
        return target


def _output_version(target: Path) -> tuple[int, int, int] | None:
    try:
        info = target.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Expected a regular CSV file.")
    return info.st_ino, info.st_mtime_ns, info.st_size


def stream_task(
    message: str,
    *,
    workspace: Path,
    tools: dict[str, Any] | None = None,
    session_id: str | None = None,
    run_id: str | None = None,
    files: list[str] | None = None,
    tenant_uid: int | None = None,
) -> Iterator[AgentEvent]:
    """Run the legacy controlled Python CSV task used by backend smoke tests."""
    del files
    run_id = run_id or uuid4().hex
    action_id = uuid4().hex
    tool_map = tools or {}
    step_id = "controlled-python-csv"
    artifact_path = "results/synthetic_task.csv"
    expected = "feature,value\nsynthetic_count,3\n"
    code = (
        "from pathlib import Path\n"
        f"path = Path({artifact_path!r})\n"
        "path.parent.mkdir(parents=True, exist_ok=True)\n"
        f"path.write_text({expected!r}, encoding='utf-8')\n"
        f"print('wrote {artifact_path}')\n"
    )
    yield AgentEvent(
        type="plan_created",
        session_id=session_id,
        run_id=run_id,
        metadata={
            "available_tools": sorted(tool_map),
            "steps": [{"id": step_id, "title": "Create controlled synthetic CSV", "status": "pending"}],
        },
    )
    yield AgentEvent(
        type="plan_step_started",
        session_id=session_id,
        run_id=run_id,
        content="Creating controlled synthetic CSV.",
        metadata={"step_id": step_id, "action_id": action_id},
    )
    yield AgentEvent(
        type="tool_call_started",
        session_id=session_id,
        run_id=run_id,
        content=code,
        metadata={"step_id": step_id, "tool_name": "execute_python", "action_id": action_id},
    )

    executor = tool_map.get("execute_python")
    completed = None
    try:
        if executor is None or not hasattr(executor, "stream_execute"):
            raise ValueError("execute_python tool is not available.")
        artifact_file = workspace / artifact_path
        artifact_file.parent.resolve().relative_to(workspace.resolve())
        before = _output_version(artifact_file)
        exec_kwargs: dict[str, Any] = {
            "language": "python",
            "profile_id": "python-general",
            "code": code,
            "workspace_path": str(workspace),
            "timeout_seconds": 60,
        }
        try:
            params = inspect.signature(executor.stream_execute).parameters
        except (TypeError, ValueError):
            params = {}
        accepts_kwargs = any(param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values())
        identity: dict[str, Any] = {"run_id": run_id, "session_key": session_id}
        if type(tenant_uid) is int:
            identity["tenant_uid"] = tenant_uid
        for key, value in identity.items():
            if value is not None and (accepts_kwargs or key in params):
                exec_kwargs[key] = value

        started = False
        for raw_event in executor.stream_execute(**exec_kwargs):
            if completed is not None:
                raise ValueError("Executor sent events after completion.")
            event = _event_from_executor_payload(raw_event, session_id=session_id, run_id=run_id, action_id=action_id)
            if event.type == "execution_started":
                if started:
                    raise ValueError("Executor sent duplicate execution starts.")
                started = True
            if event.type == "execution_completed":
                completed = event
                if isinstance(raw_event, dict):
                    # Mapping tools may omit cancellation. ExecutorClient receipts must be complete.
                    completed.metadata.setdefault("cancelled", False)
            else:
                yield event
        if completed is None:
            raise ValueError("Executor stream ended without a completion receipt.")
        receipt = completed.metadata
        if receipt.get("ok") is not True or not valid_completion(receipt, run_id) or not completion_succeeded(receipt):
            raise ValueError("Executor did not report successful execution.")

        artifact_file.parent.resolve().relative_to(workspace.resolve())
        after = _output_version(artifact_file)
        if after is None or after == before:
            raise ValueError("Executor did not create a fresh CSV.")
        if after[2] != len(expected) or artifact_file.read_bytes() != expected.encode():
            raise ValueError("Executor produced an invalid CSV.")
    except Exception as exc:
        if completed is not None:
            completed.metadata["ok"] = False
            yield completed
        safe_message = sanitize_failure_message(str(exc)) or "Controlled Python execution failed."
        yield AgentEvent(
            type="plan_step_failed",
            session_id=session_id,
            run_id=run_id,
            content=safe_message,
            metadata={"step_id": step_id, "error": safe_message, "action_id": action_id},
        )
        yield error_event(
            "orchestrator_execution_error",
            safe_message,
            session_id=session_id,
            run_id=run_id,
            details={"retryable": False, "action_id": action_id},
        )
        yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
        return

    yield completed
    artifact = artifact_created(
        name=artifact_file.name,
        path=artifact_path,
        mime_type="text/csv",
        size_bytes=after[2],
        session_id=session_id,
        run_id=run_id,
    )
    artifact.metadata["action_id"] = action_id
    yield artifact
    yield AgentEvent(
        type="plan_step_completed",
        session_id=session_id,
        run_id=run_id,
        content="CSV artifact created.",
        metadata={"step_id": step_id, "action_id": action_id},
    )
    yield AgentEvent(
        type="final_answer",
        session_id=session_id,
        run_id=run_id,
        content="Created results/synthetic_task.csv with deterministic synthetic results.",
    )
    yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": True})


def _event_from_executor_payload(
    payload: dict[str, Any] | ExecutionStreamEvent,
    *,
    session_id: str | None,
    run_id: str,
    action_id: str,
) -> AgentEvent:
    if isinstance(payload, ExecutionStreamEvent):
        payload = {"type": payload.type, "content": payload.content, "metadata": payload.metadata}
    if not isinstance(payload, dict):
        raise ValueError("Invalid executor stream event.")
    event_type = payload.get("type")
    if event_type not in {"execution_started", "execution_stdout", "execution_stderr", "execution_completed"}:
        raise ValueError("Unexpected executor stream event.")
    metadata = dict(payload.get("metadata") or {})
    # Only the controller publishes the validated CSV.
    metadata.pop("artifacts", None)
    expected = {"run_id": run_id, "session_id": session_id, "session_key": session_id, "action_id": action_id}
    for source in (payload, metadata):
        for field, value in expected.items():
            if field in source and source[field] != value:
                raise ValueError(f"Executor response {field} does not match request.")
    return AgentEvent(
        type=event_type,
        session_id=session_id,
        run_id=run_id,
        content=payload.get("content") if isinstance(payload.get("content"), str) else None,
        metadata={**metadata, "run_id": run_id, "action_id": action_id},
    )
