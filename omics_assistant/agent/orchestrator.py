from __future__ import annotations

import csv
import inspect
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator

from omics_assistant.agent.events import AgentEvent, artifact_created, error_event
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
        step_id = "orchestrator-step-1"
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
            metadata={"step_id": step_id, "source": "fusion_orchestrator"},
        )
        yield AgentEvent(
            type="tool_call_started",
            session_id=session_id,
            run_id=run_id,
            content="execute_python: write orchestrator summary CSV",
            metadata={"step_id": step_id, "tool_name": "execute_python", "source": "fusion_orchestrator"},
        )
        yield AgentEvent(
            type="execution_stdout",
            session_id=session_id,
            run_id=run_id,
            content="Writing orchestrator_summary.csv\n",
            metadata={"step_id": step_id, "stream": "stdout", "source": "fusion_orchestrator"},
        )

        try:
            artifact = self._write_summary_artifact(message)
        except ValueError:
            raise
        except Exception as exc:
            safe_message = sanitize_failure_message(str(exc)) or "Fusion orchestrator execution failed."
            yield AgentEvent(
                type="execution_stderr",
                session_id=session_id,
                run_id=run_id,
                content=f"{safe_message}\n",
                metadata={"step_id": step_id, "stream": "stderr", "source": "fusion_orchestrator"},
            )
            yield AgentEvent(
                type="execution_completed",
                session_id=session_id,
                run_id=run_id,
                content="Python execution failed.",
                metadata={
                    "step_id": step_id,
                    "tool_name": "execute_python",
                    "exit_code": 1,
                    "ok": False,
                    "source": "fusion_orchestrator",
                },
            )
            yield AgentEvent(
                type="plan_step_failed",
                session_id=session_id,
                run_id=run_id,
                content=safe_message,
                metadata={"step_id": step_id, "error": safe_message, "source": "fusion_orchestrator"},
            )
            yield AgentEvent(
                type="error",
                session_id=session_id,
                run_id=run_id,
                content=safe_message,
                metadata={"error_code": "orchestrator_execution_failed", "retryable": False},
            )
            yield AgentEvent(
                type="done",
                session_id=session_id,
                run_id=run_id,
                metadata={"ok": False, "source": "fusion_orchestrator"},
            )
            return

        artifact_payload = asdict(artifact)

        yield AgentEvent(
            type="execution_completed",
            session_id=session_id,
            run_id=run_id,
            content="Python execution completed.",
            metadata={
                "step_id": step_id,
                "tool_name": "execute_python",
                "exit_code": 0,
                "ok": True,
                "artifacts": [artifact_payload],
                "source": "fusion_orchestrator",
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
            metadata={"step_id": step_id, "source": "fusion_orchestrator"},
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
        if target.exists() and target.is_symlink():
            raise ValueError("artifact target must not be a symlink")
        return target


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
    tool_map = tools or {}
    step_id = "controlled-python-csv"
    artifact_path = "results/synthetic_task.csv"
    code = (
        "from pathlib import Path\n"
        f"path = Path({artifact_path!r})\n"
        "path.parent.mkdir(parents=True, exist_ok=True)\n"
        "path.write_text('feature,value\\nsynthetic_count,3\\n', encoding='utf-8')\n"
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
        metadata={"step_id": step_id},
    )
    yield AgentEvent(
        type="tool_call_started",
        session_id=session_id,
        run_id=run_id,
        content=code,
        metadata={"step_id": step_id, "tool_name": "execute_python"},
    )

    executor = tool_map.get("execute_python")
    if executor is None or not hasattr(executor, "stream_execute"):
        safe_message = "execute_python tool is not available."
        yield AgentEvent(
            type="plan_step_failed",
            session_id=session_id,
            run_id=run_id,
            content=safe_message,
            metadata={"step_id": step_id, "error": safe_message},
        )
        yield error_event(
            "orchestrator_execution_error",
            safe_message,
            session_id=session_id,
            run_id=run_id,
            details={"retryable": False},
        )
        yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
        return

    try:
        exec_kwargs: dict[str, Any] = {
            "language": "python",
            "profile_id": "python-general",
            "code": code,
            "workspace_path": str(workspace),
            "timeout_seconds": 60,
        }
        if isinstance(tenant_uid, int) and not isinstance(tenant_uid, bool):
            try:
                params = inspect.signature(executor.stream_execute).parameters
                if "tenant_uid" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
                    exec_kwargs["tenant_uid"] = tenant_uid
            except (TypeError, ValueError):
                pass
        for raw_event in executor.stream_execute(**exec_kwargs):
            yield _event_from_executor_payload(raw_event, session_id=session_id, run_id=run_id)
    except Exception as exc:
        safe_message = sanitize_failure_message(str(exc)) or "Controlled Python execution failed."
        yield AgentEvent(
            type="plan_step_failed",
            session_id=session_id,
            run_id=run_id,
            content=safe_message,
            metadata={"step_id": step_id, "error": safe_message},
        )
        yield error_event(
            "orchestrator_execution_error",
            safe_message,
            session_id=session_id,
            run_id=run_id,
            details={"retryable": False},
        )
        yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": False})
        return

    artifact_file = workspace / artifact_path
    if artifact_file.exists():
        yield artifact_created(
            name=artifact_file.name,
            path=artifact_path,
            mime_type="text/csv",
            size_bytes=artifact_file.stat().st_size,
            session_id=session_id,
            run_id=run_id,
        )
    yield AgentEvent(
        type="plan_step_completed",
        session_id=session_id,
        run_id=run_id,
        content="CSV artifact created.",
        metadata={"step_id": step_id},
    )
    yield AgentEvent(
        type="final_answer",
        session_id=session_id,
        run_id=run_id,
        content="Created results/synthetic_task.csv with deterministic synthetic results.",
    )
    yield AgentEvent(type="done", session_id=session_id, run_id=run_id, metadata={"ok": True})


def _event_from_executor_payload(
    payload: dict[str, Any],
    *,
    session_id: str | None,
    run_id: str | None,
) -> AgentEvent:
    if not isinstance(payload, dict):
        raise ValueError("executor stream payload must be a mapping")
    event_type = payload.get("type")
    if not isinstance(event_type, str):
        raise ValueError("executor stream payload type is required")
    return AgentEvent(
        type=event_type,  # type: ignore[arg-type]
        session_id=session_id,
        run_id=run_id,
        content=payload.get("content") if isinstance(payload.get("content"), str) else None,
        metadata=dict(payload.get("metadata") or {}),
    )
