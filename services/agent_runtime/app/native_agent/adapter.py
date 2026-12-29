"""Native agent session and control-plane integration."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import queue
import sys
import threading
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

from omics_assistant.agent.events import (
    AgentEvent,
    artifact_created,
    enter_plan_mode,
    error_event,
    exit_plan_mode,
    final_answer,
    todo_write,
)
from omics_assistant.agent.executor_client import ExecutorClient, retry_workspace_path
from omics_assistant.agent.failure_tracker import FailureTracker, sanitize_error_message
from omics_assistant.agent.plan_approval import GateAction, PlanApprovalGate
from omics_assistant.agent.runtime_factory import RuntimeConfig
from services.agent_runtime.app.native_agent.checkpointer import SqliteCheckpointSaver
from services.agent_runtime.app.native_agent.engine import RunUsageTracker, stream_native_agent_events
from services.agent_runtime.app.native_agent.mcp_tools import build_mcp_tools
from services.agent_runtime.app.native_agent.prompts import build_system_prompt
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.native_agent.tools import (
    RunCancelledSignal,
    RunToolContext,
    _run_install_packages,
    build_core_tools,
    validate_package_install_request,
)
from services.agent_runtime.app.provenance import RunProvenanceTracker

_WORKSPACE_ARTIFACT_HASH_MAX_BYTES = 16 * 1024 * 1024


def _default_llm_factory() -> Any:
    from omics_assistant.llm import get_llm

    cfg = RuntimeConfig.from_env()
    kwargs: dict[str, Any] = {
        "model": cfg.llm,
        "temperature": 0.2,
        "source": cfg.source,
        "base_url": cfg.base_url,
        "api_key": cfg.api_key,
    }
    raw_temp = os.environ.get("BIOMNI_TEMPERATURE", "").strip()
    if raw_temp:
        try:
            kwargs["temperature"] = float(raw_temp)
        except ValueError:
            pass
    llm = get_llm(**kwargs)
    if hasattr(llm, "stream_usage") and getattr(llm, "stream_usage", None) is None:
        try:
            llm.stream_usage = True
        except (AttributeError, TypeError, ValueError):
            pass
    return llm


class NativeAgentAdapter:
    """Stream structured tool calls, approvals and results for one runtime session."""

    supports_native_provenance = True

    def __init__(
        self,
        *,
        session_id: str,
        run_id: str | None = None,
        workspace_path: str | None = None,
        llm_factory: Callable[[], Any] | None = None,
        skill_registry: SkillRegistry | None = None,
        checkpointer: SqliteCheckpointSaver | None = None,
        executor_client: Any | None = None,
        executor_timeout_seconds: int = 60,
        failure_tracker: FailureTracker | None = None,
        mcp_tools_builder: Callable[..., tuple[list[Any], list[str]]] | None = None,
    ) -> None:
        if not session_id:
            raise ValueError("session_id is required")
        self.session_id = session_id
        self.run_id = run_id
        self.workspace_path = workspace_path
        self._llm_factory = llm_factory or _default_llm_factory
        self._default_llm: Any | None = None
        self._profile_llms: dict[str, Any] = {}
        self.skill_registry = skill_registry or SkillRegistry()
        self._checkpointer = checkpointer or SqliteCheckpointSaver(
            os.environ.get("BIOMNI_CHECKPOINT_DB_PATH") or ":memory:"
        )
        self._owns_checkpointer = checkpointer is None
        self.executor_client = executor_client
        self.executor_timeout_seconds = executor_timeout_seconds
        self.failure_tracker = failure_tracker or FailureTracker()
        self._mcp_tools_builder = mcp_tools_builder or build_mcp_tools
        self.env_id: str | None = None
        self.tenant_uid: int | None = None
        self._cancel_event = threading.Event()
        self._cancel_lock = threading.Lock()
        self._cancel_outcome = {"accepted": False, "terminated": False, "namespace_reset": False}
        self._plan_approval_gate: PlanApprovalGate | None = None
        self._runtime_provenance_tracker: RunProvenanceTracker | None = None
        self._on_project_env_changed: Callable[[str | None], None] | None = None
        self._last_run_usage: dict[str, int | bool] = {}

    def bind_run(self, run_id: str) -> None:
        self.run_id = run_id
        self._cancel_event = threading.Event()
        self._plan_approval_gate = PlanApprovalGate()
        with self._cancel_lock:
            self._cancel_outcome = {"accepted": False, "terminated": False, "namespace_reset": False}

    def decide_plan_approval(
        self,
        run_id: str,
        approval_id: str,
        action: GateAction,
        *,
        feedback: str | None = None,
    ) -> dict[str, Any]:
        if run_id != self.run_id or self._plan_approval_gate is None:
            return {"accepted": False, "resumed": False, "approval_id": approval_id, "action": action}
        accepted = self._plan_approval_gate.resolve(approval_id, action, feedback=feedback)
        return {
            "accepted": accepted,
            "resumed": accepted and action in {"approve", "edit_and_resume"},
            "approval_id": approval_id,
            "action": action,
        }

    def cancel_run(self, run_id: str) -> dict[str, bool]:
        if run_id != self.run_id:
            return {"accepted": False, "terminated": False, "namespace_reset": False}
        self._cancel_event.set()
        if self._plan_approval_gate is not None:
            self._plan_approval_gate.cancel()
        cancel = getattr(self.executor_client, "cancel_run", None)
        if not callable(cancel):
            outcome = {"accepted": True, "terminated": False, "namespace_reset": False}
            self._merge_cancel_outcome(outcome)
            return outcome
        try:
            downstream = cancel(run_id, fence=True)
        except (HTTPException, EOFError, OSError, RuntimeError, ValueError):
            downstream = {}
        validated = self._validated_cancel_outcome(downstream)
        outcome = {
            "accepted": True,
            "terminated": validated["terminated"],
            "namespace_reset": validated["namespace_reset"],
        }
        self._merge_cancel_outcome(outcome)
        return outcome

    def cancellation_outcome(self, run_id: str) -> dict[str, bool]:
        if run_id != self.run_id:
            return {"accepted": False, "terminated": False, "namespace_reset": False}
        with self._cancel_lock:
            return dict(self._cancel_outcome)

    def _merge_cancel_outcome(self, outcome: dict[str, Any]) -> None:
        with self._cancel_lock:
            current = self._validated_cancel_outcome(self._cancel_outcome)
            incoming = self._validated_cancel_outcome(outcome)
            self._cancel_outcome = {
                field: current[field] or incoming[field] for field in ("accepted", "terminated", "namespace_reset")
            }

    @staticmethod
    def _validated_cancel_outcome(outcome: Any) -> dict[str, bool]:
        empty = {"accepted": False, "terminated": False, "namespace_reset": False}
        if not isinstance(outcome, dict):
            return empty
        values = {field: outcome.get(field, False) for field in empty}
        if any(type(value) is not bool for value in values.values()):
            return empty
        if values["terminated"] and not values["accepted"]:
            return empty
        return values

    def _begin_execution(self) -> None:
        # The tool producer dispatches sequentially. Its queued events can arrive
        # after the next dispatch, so only the producer owns action receipts.
        with self._cancel_lock:
            if self._cancel_event.is_set():
                raise RunCancelledSignal()
            self._cancel_outcome = {"accepted": False, "terminated": False, "namespace_reset": False}

    def _record_execution_cancellation(self, metadata: dict[str, Any]) -> None:
        cancelled = metadata.get("cancelled") is True
        namespace_reset = metadata.get("namespace_reset") is True
        if not (cancelled or namespace_reset):
            return
        self._merge_cancel_outcome(
            {
                "accepted": cancelled or self._cancel_event.is_set(),
                "terminated": cancelled,
                "namespace_reset": namespace_reset,
            }
        )

    def _resolve_llm_for_run(self, task_context: dict[str, Any] | None) -> Any:
        from omics_assistant.model_profiles import resolve_model_profile

        raw_pid = (task_context or {}).get("model_profile_id")
        pid = str(raw_pid).strip() if raw_pid else None
        if not pid:
            if self._default_llm is None:
                self._default_llm = self._llm_factory()
            return self._default_llm
        profile = resolve_model_profile(pid)
        if profile.default and pid == "default":
            if self._default_llm is None:
                self._default_llm = self._llm_factory()
            return self._default_llm
        cached = self._profile_llms.get(profile.id)
        if cached is None:
            from omics_assistant.llm import get_llm

            cached = get_llm(
                model=profile.model,
                temperature=profile.temperature if profile.temperature is not None else 0.7,
                source=profile.source,
                base_url=profile.base_url,
                api_key=profile.api_key or "EMPTY",
            )
            if hasattr(cached, "stream_usage") and getattr(cached, "stream_usage", None) is None:
                try:
                    cached.stream_usage = True
                except (AttributeError, TypeError, ValueError):
                    pass
            self._profile_llms[profile.id] = cached
        return cached

    def _stream_resumed_package_install(
        self,
        tool_ctx: RunToolContext,
        *,
        task_context: dict[str, Any],
        run_id: str,
    ) -> Iterator[AgentEvent]:
        raw_req = task_context.get("approved_package_request")
        if not isinstance(raw_req, dict):
            return False, "PACKAGE_INSTALL_FAILED: Invalid approved package install payload.", True
        approval_id = str(task_context.get("approval_id") or "").strip() or f"pkg-resume-{run_id}"
        tool_ctx.used_approval_ids.add(approval_id)
        try:
            validated = validate_package_install_request(
                ecosystem=str(raw_req.get("ecosystem") or ""),
                packages=raw_req.get("packages"),  # type: ignore[arg-type]
                source=raw_req.get("source"),
                reason=raw_req.get("reason"),
            )
        except ValueError as exc:
            err_msg = f"Invalid approved package install request: {exc}"
            event = self._map_payload(
                {
                    "type": "trace",
                    "content": err_msg,
                    "metadata": {
                        "phase": "package_install_completed",
                        "approval_id": approval_id,
                        "ecosystem": str(raw_req.get("ecosystem") or ""),
                        "packages": raw_req.get("packages") if isinstance(raw_req.get("packages"), list) else [],
                        "env_id": tool_ctx.env_id,
                        "ok": False,
                        "installed": [],
                        "duration_seconds": 0.0,
                        "error": err_msg,
                    },
                },
                run_id=run_id,
            )
            if event is not None:
                yield event
            return False, f"PACKAGE_INSTALL_FAILED: {err_msg}", True

        req_env_id = str(raw_req.get("env_id") or "").strip() or None
        if tool_ctx.env_id and req_env_id and req_env_id != tool_ctx.env_id:
            err_msg = (
                f"Approved package request env_id ({req_env_id!r}) does not match "
                f"session env_id ({tool_ctx.env_id!r}); refusing installation."
            )
            event = self._map_payload(
                {
                    "type": "trace",
                    "content": err_msg,
                    "metadata": {
                        "phase": "package_install_completed",
                        "approval_id": approval_id,
                        "ecosystem": validated["ecosystem"],
                        "packages": validated["packages"],
                        "env_id": tool_ctx.env_id,
                        "ok": False,
                        "installed": [],
                        "duration_seconds": 0.0,
                        "error": err_msg,
                    },
                },
                run_id=run_id,
            )
            if event is not None:
                yield event
            return False, f"PACKAGE_INSTALL_FAILED: {err_msg}", True

        if not tool_ctx.env_id and req_env_id:
            tool_ctx.env_id = req_env_id
            self.env_id = req_env_id
        validated["env_id"] = req_env_id or tool_ctx.env_id

        event_queue: queue.Queue[Any] = queue.Queue()
        done_sentinel = object()
        result_box: list[str] = []
        error_box: list[BaseException] = []
        original_emit = tool_ctx.emit_event
        tool_ctx.emit_event = event_queue.put

        def _install_worker() -> None:
            try:
                result_box.append(_run_install_packages(tool_ctx, approval_id=approval_id, package_request=validated))
            except BaseException as exc:
                error_box.append(exc)
            finally:
                event_queue.put(done_sentinel)

        worker = threading.Thread(
            target=_install_worker,
            name=f"native-pkg-install-{run_id[:12]}",
            daemon=True,
        )
        worker.start()
        finished = False
        try:
            while True:
                item = event_queue.get()
                if item is done_sentinel:
                    finished = True
                    break
                event = self._map_payload(item, run_id=run_id)
                if event is not None:
                    yield event
        finally:
            worker.join(timeout=5.0 if finished else 0.5)
            if not worker.is_alive():
                tool_ctx.emit_event = original_emit

        if error_box:
            raise error_box[0]
        result_text = result_box[0] if result_box else "PACKAGE_INSTALL_FAILED: Installation produced no result."
        return result_text.startswith("PACKAGE_INSTALL_SUCCEEDED"), result_text, False

    def _project_env_context_note(self, env_id: str | None) -> str:
        if not env_id or self.executor_client is None:
            return ""
        list_packages = getattr(self.executor_client, "list_project_packages", None)
        if not callable(list_packages):
            return ""
        try:
            report = list_packages(env_id)
        except Exception:
            return ""
        if not isinstance(report, dict):
            return ""
        sections: list[str] = []
        for ecosystem, label in (("python", "Python"), ("r", "R")):
            eco_data = report.get(ecosystem)
            packages = eco_data.get("packages") if isinstance(eco_data, dict) else None
            if not isinstance(packages, list) or not packages:
                continue
            formatted = [
                f"{item.get('name')}=={item.get('version')}"
                if ecosystem == "python" and item.get("version")
                else f"{item.get('name')} ({item.get('version')})"
                if item.get("version")
                else str(item.get("name"))
                for item in packages[:50]
                if isinstance(item, dict) and item.get("name")
            ]
            if formatted:
                suffix = f" (+{len(packages) - 50} more)" if len(packages) > 50 else ""
                sections.append(f"- {label}: {', '.join(formatted)}{suffix}")
        if not sections:
            return ""
        return (
            "[Project Overlay Packages]\n"
            "Already installed in this project's isolated environment:\n"
            + "\n".join(sections)
            + "\nUse `request_package_install` if another package is missing."
        )

    def stream_message(
        self,
        message: str,
        *,
        files: Sequence[str] | None = None,
        history: list[dict[str, str]] | None = None,
        task_context: dict[str, Any] | None = None,
        execution_mode: str = "run",
    ) -> Iterator[AgentEvent]:
        if not message or not message.strip():
            raise ValueError("message is required")
        normalized_mode = "plan" if str(execution_mode or "").strip().lower() == "plan" else "run"
        task_context = dict(task_context or {})
        retry_run_id = task_context.pop("retry_run_id", None)
        approved_plan = task_context.pop("approved_plan", None)
        if self._plan_approval_gate is None:
            self._plan_approval_gate = PlanApprovalGate()
        run_id = self.run_id or "run-native"
        workspace_path = self.workspace_path
        workspace_before = None
        scan_options: dict[str, Path] = {}
        emitted_artifact_paths: set[str] = set()
        # A cold resume cannot attest to the calls before the saved approval.
        usage = RunUsageTracker(token_usage_complete=not task_context.get("resumed_from_checkpoint"))
        ok = True
        non_exec_error = False
        plan_rejected_terminated = False
        tool_event_seen = False

        yield AgentEvent(
            type="trace",
            session_id=self.session_id,
            run_id=run_id,
            content="Runtime request accepted.",
            metadata={"phase": "runtime_started", "engine": "native_tool_calling"},
        )
        if files:
            yield AgentEvent(
                type="trace",
                session_id=self.session_id,
                run_id=run_id,
                content="Input files attached.",
                metadata={"files": list(files)},
            )

        try:
            if retry_run_id:
                session_workspace = self._resolved_workspace()
                if session_workspace is None or not self.run_id:
                    raise ValueError("Retry requires a session workspace and a bound run ID.")
                retry_workspace = retry_workspace_path(session_workspace, run_id)
                if not retry_workspace.is_dir() or retry_workspace.resolve() != retry_workspace:
                    raise ValueError("Retry workspace is missing or invalid.")
                workspace_path = str(retry_workspace)
                scan_options["workspace"] = retry_workspace
            workspace_before = self._workspace_file_snapshot(**scan_options)
            if self._cancel_event.is_set():
                raise RunCancelledSignal()
            yield AgentEvent(
                type="trace",
                session_id=self.session_id,
                run_id=run_id,
                content="Omics Assistant (native tool-calling) is thinking.",
                metadata={"phase": "model_thinking", "engine": "native_tool_calling"},
            )
            raw_env_id = (task_context or {}).get("env_id") or (task_context or {}).get("project_id")
            self.env_id = str(raw_env_id).strip() if raw_env_id else None
            raw_tenant_uid = (task_context or {}).get("tenant_uid")
            self.tenant_uid = (
                int(raw_tenant_uid)
                if isinstance(raw_tenant_uid, int) and not isinstance(raw_tenant_uid, bool)
                else None
            )

            skill_view, preloaded_skills = self.skill_registry.build_run_view(task_context)
            tracker = self._runtime_provenance_tracker
            # Bind tools (core + MCP). Event queue emitter is attached by engine.py.
            tool_ctx = RunToolContext(
                session_id=self.session_id,
                run_id=run_id,
                workspace_path=workspace_path,
                executor_client=self.executor_client,
                executor_timeout_seconds=self.executor_timeout_seconds,
                env_id=self.env_id,
                tenant_uid=self.tenant_uid,
                execution_mode=normalized_mode,
                plan_approval_gate=self._plan_approval_gate,
                cancel_event=self._cancel_event,
                skill_view=skill_view,
                provenance_tracker=tracker,
                emit_event=lambda _payload: None,
                on_project_env_changed=self._on_project_env_changed,
                on_execution_dispatch=self._begin_execution,
                on_execution_cancel_meta=self._record_execution_cancellation,
            )
            core_tools = build_core_tools(tool_ctx)
            mcp_tools, mcp_warnings = self._mcp_tools_builder(
                emit_event=lambda payload: tool_ctx.emit_event(payload),
            )
            all_tools = [*core_tools, *mcp_tools]
            effective_message = message
            if (
                isinstance(task_context, dict)
                and task_context.get("resumed_from_checkpoint") is True
                and isinstance(task_context.get("approved_package_request"), dict)
            ):
                if self._cancel_event.is_set():
                    raise RunCancelledSignal()
                install_ok, install_result, install_validation_failed = yield from (
                    self._stream_resumed_package_install(tool_ctx, task_context=task_context, run_id=run_id)
                )
                if self._cancel_event.is_set():
                    raise RunCancelledSignal()
                if install_ok:
                    next_step = (
                        "Obtain plan approval before running the analysis."
                        if normalized_mode == "plan"
                        else "Proceed with the approved task."
                    )
                    effective_message = (
                        f"{message}\n\n[Pre-executed approved package installation result]\n{install_result}\n"
                        "The approved packages are now installed in this project environment. Do NOT call "
                        f"`request_package_install` again for these packages. {next_step}"
                    )
                else:
                    ok = False
                    if install_validation_failed:
                        non_exec_error = True
                    effective_message = (
                        f"{message}\n\n[Pre-executed approved package installation result]\n{install_result}\n"
                        "The approved package installation failed (see error above). Do NOT silently retry "
                        "`request_package_install` for the same packages; explain the installation failure clearly "
                        "or continue with already-installed alternatives if scientifically valid."
                    )
            deliveries: list[dict[str, Any]] = []
            system_prompt = build_system_prompt(
                skill_deliveries=deliveries,
                skill_view=skill_view,
                preloaded_skills=preloaded_skills,
                task_context=task_context,
                execution_mode=normalized_mode,
                files=list(files) if files else None,
                # Fusion restores the complete input list for a retry, including an empty list.
                workspace_inventory=None if retry_run_id else self._session_workspace_inventory(),
                project_env_note=self._project_env_context_note(self.env_id),
                mcp_warnings=mcp_warnings,
            )
            llm = self._resolve_llm_for_run(task_context)
            if tracker is not None:
                tracker.record_loaded_skills(deliveries, skill_view.documents, skill_view.know_how_dir, replace=True)

            for payload in stream_native_agent_events(
                llm=llm,
                tools=all_tools,
                system_prompt=system_prompt,
                user_message=effective_message,
                history=history,
                approved_plan=approved_plan if task_context.get("resumed_from_checkpoint") is True else None,
                ctx=tool_ctx,
                checkpointer=self._checkpointer,
                usage_out=usage,
            ):
                event = self._map_payload(payload, run_id=run_id)
                if event is None:
                    continue
                if event.type in {
                    "tool_call_started",
                    "tool_result",
                    "execution_started",
                    "execution_stdout",
                    "execution_stderr",
                    "execution_completed",
                }:
                    tool_event_seen = True
                if event.type == "trace" and event.metadata.get("phase") == "plan_rejected_terminated":
                    plan_rejected_terminated = True
                    non_exec_error = True
                    ok = False
                if event.type == "error":
                    err_code = str(event.metadata.get("error_code") or "")
                    if not err_code.startswith("executor_") or err_code in {
                        "executor_stream_incomplete",
                        "executor_run_unresolved",
                    }:
                        non_exec_error = True
                    ok = False
                if event.type == "execution_completed":
                    if event.metadata.get("ok") is False:
                        ok = False
                    elif not non_exec_error and not plan_rejected_terminated:
                        ok = True
                if event.type == "final_answer":
                    if tool_ctx.last_execution_ok is False:
                        ok = False
                    if not tool_event_seen:
                        yield AgentEvent(
                            type="trace",
                            session_id=self.session_id,
                            run_id=run_id,
                            content="No tool call was needed before the final answer.",
                            metadata={"phase": "no_tool_needed"},
                        )
                yield event
                if event.type == "error" and event.metadata.get("execution_uncertain") is True:
                    raise RunCancelledSignal()
            if tool_ctx.terminate_run:
                plan_rejected_terminated = tool_ctx.plan_rejected
                ok = False
        except RunCancelledSignal:
            ok = False
            yield error_event(
                "run_cancelled",
                "Run cancelled.",
                session_id=self.session_id,
                run_id=run_id,
                details={"retryable": False},
            )
        except Exception as exc:
            ok = False
            if self._cancel_event.is_set():
                yield error_event(
                    "run_cancelled",
                    "Run cancelled.",
                    session_id=self.session_id,
                    run_id=run_id,
                    details={"retryable": False},
                )
            else:
                safe_message = sanitize_error_message(str(exc)) or "Native agent runtime failed."
                yield error_event(
                    "runtime_error",
                    safe_message,
                    session_id=self.session_id,
                    run_id=run_id,
                    details={"retryable": False},
                )
                failure = self.failure_tracker.record(
                    "runtime_error",
                    safe_message,
                    context={"scope": self.session_id},
                )
                if failure.converged:
                    yield AgentEvent(
                        type="failure_converged",
                        session_id=self.session_id,
                        run_id=run_id,
                        content=f"Repeated {failure.error_code} occurred {failure.count} times.",
                        metadata={
                            "error_code": failure.error_code,
                            "fingerprint": failure.fingerprint,
                            "count": failure.count,
                            "recommendation": "Stop retrying this exact path; inspect configuration, credentials, network, or tool availability.",
                        },
                    )
        finally:
            self._last_run_usage = usage.to_dict()
            if sys.exc_info()[0] is not GeneratorExit:
                if workspace_before is not None:
                    yield from self._discover_workspace_artifacts(
                        workspace_before, emitted_artifact_paths, **scan_options
                    )
                if ok:
                    self.failure_tracker.reset(scope=self.session_id)
                done_metadata: dict[str, Any] = {"ok": ok, "engine": "native_tool_calling"}
                if plan_rejected_terminated:
                    done_metadata["rejected"] = True
                if self._last_run_usage:
                    done_metadata["usage"] = dict(self._last_run_usage)
                yield AgentEvent(
                    type="done",
                    session_id=self.session_id,
                    run_id=run_id,
                    metadata=done_metadata,
                )

    def _map_payload(self, payload: dict[str, Any], *, run_id: str) -> AgentEvent | None:
        event_type = payload.get("type")
        if event_type not in {
            "assistant_delta",
            "todo_write",
            "enter_plan_mode",
            "exit_plan_mode",
            "tool_call_started",
            "tool_result",
            "execution_started",
            "execution_stdout",
            "execution_stderr",
            "execution_completed",
            "artifact_created",
            "trace",
            "final_answer",
            "error",
            "failure_converged",
        }:
            return None
        content = payload.get("content")
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        if event_type == "tool_result" and metadata.get("tool_name") == "read_skill" and metadata.get("ok"):
            content = "Skill text retrieved."
        if event_type == "todo_write":
            todo_payload = metadata.get("payload") if isinstance(metadata.get("payload"), dict) else metadata
            return todo_write(dict(todo_payload), session_id=self.session_id, run_id=run_id)
        if event_type == "enter_plan_mode":
            return enter_plan_mode(
                summary=str(content or metadata.get("summary") or "Review the proposed plan before continuing."),
                steps=metadata.get("steps") if isinstance(metadata.get("steps"), list) else [],
                approval_id=str(metadata.get("approval_id") or ""),
                plan_id=str(metadata["plan_id"]) if metadata.get("plan_id") else None,
                inspected_context=(
                    metadata.get("inspected_context") if isinstance(metadata.get("inspected_context"), dict) else None
                ),
                execution_mode=str(metadata["execution_mode"]) if metadata.get("execution_mode") else None,
                approval_kind=str(metadata.get("approval_kind") or "plan"),
                package_request=(
                    metadata.get("package_request") if isinstance(metadata.get("package_request"), dict) else None
                ),
                session_id=self.session_id,
                run_id=run_id,
            )
        if event_type == "exit_plan_mode":
            return exit_plan_mode(str(metadata.get("approval_id") or ""), session_id=self.session_id, run_id=run_id)
        if event_type == "final_answer":
            return final_answer(str(content or ""), session_id=self.session_id, run_id=run_id)
        if event_type == "error":
            return error_event(
                str(metadata.get("error_code") or "runtime_error"),
                sanitize_error_message(str(content or "Native agent runtime failed.")),
                session_id=self.session_id,
                run_id=run_id,
                details=metadata,
            )
        return AgentEvent(
            type=event_type,
            session_id=self.session_id,
            run_id=run_id,
            content=str(content) if content is not None else None,
            metadata=metadata,
        )

    def _resolved_workspace(self) -> Path | None:
        if not self.workspace_path:
            return None
        try:
            workspace = Path(self.workspace_path).resolve()
        except OSError:
            return None
        return workspace if workspace.is_dir() else None

    def _workspace_file_signature(self, path: Path) -> tuple[int, int, str | None]:
        stat = path.stat()
        digest = None
        if stat.st_size <= _WORKSPACE_ARTIFACT_HASH_MAX_BYTES:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return stat.st_size, stat.st_mtime_ns, digest

    def _iter_workspace_artifact_files(self, workspace: Path) -> Iterator[Path]:
        for path in workspace.rglob("*"):
            try:
                rel_parts = path.relative_to(workspace).parts
                if "__pycache__" in rel_parts or rel_parts[0] in {"uploads", ".artifacts", ".scratch"}:
                    continue
                if not path.is_file():
                    continue
                resolved_rel = path.resolve().relative_to(workspace)
                if "__pycache__" in resolved_rel.parts or resolved_rel.parts[0] in {
                    "uploads",
                    ".artifacts",
                    ".scratch",
                }:
                    continue
            except (OSError, ValueError):
                continue
            yield path

    def _workspace_file_snapshot(self, *, workspace: Path | None = None) -> dict[str, tuple[int, int, str | None]]:
        if workspace is None:
            workspace = self._resolved_workspace()
        if workspace is None:
            return {}
        return {
            path.relative_to(workspace).as_posix(): self._workspace_file_signature(path)
            for path in self._iter_workspace_artifact_files(workspace)
        }

    def _discover_workspace_artifacts(
        self,
        before: dict[str, tuple[int, int, str | None]],
        emitted_artifact_paths: set[str],
        *,
        workspace: Path | None = None,
    ) -> Iterator[AgentEvent]:
        if workspace is None:
            workspace = self._resolved_workspace()
        if workspace is None:
            return
        current = {
            path.relative_to(workspace).as_posix(): path for path in self._iter_workspace_artifact_files(workspace)
        }
        changed_paths = {
            relative
            for relative, path in current.items()
            if relative not in before or self._workspace_file_signature(path) != before[relative]
        }
        for relative in sorted(changed_paths - emitted_artifact_paths):
            path = current[relative]
            mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            yield artifact_created(
                name=path.name,
                path=relative,
                mime_type=mime_type,
                size_bytes=path.stat().st_size,
                session_id=self.session_id,
                run_id=self.run_id,
            )

    def _session_workspace_inventory(self, *, max_depth: int = 2, max_entries: int = 30) -> list[str]:
        workspace = self._resolved_workspace()
        if workspace is None:
            return []
        names: list[str] = []
        for path in sorted(workspace.rglob("*")):
            try:
                rel = path.relative_to(workspace)
                if (
                    len(rel.parts) > max_depth
                    or "__pycache__" in rel.parts
                    or rel.parts[0] in {".artifacts", ".scratch"}
                ):
                    continue
                if not path.is_file() or path.is_symlink():
                    continue
                names.append(rel.as_posix())
                if len(names) >= max_entries:
                    break
            except (OSError, ValueError):
                continue
        return names

    def close(self) -> None:
        if self._owns_checkpointer:
            self._checkpointer.close()


def create_native_adapter_factory(
    *,
    llm_factory: Callable[[], Any] | None = None,
    skill_registry: SkillRegistry | None = None,
) -> Callable[..., NativeAgentAdapter]:
    """Build a factory compatible with ``services.agent_runtime.app.main.create_app``."""
    shared_skills = skill_registry or SkillRegistry()

    def factory(
        *,
        session_id: str,
        run_id: str | None = None,
        workspace_path: str | None = None,
    ) -> NativeAgentAdapter:
        executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
        executor_timeout = int(os.environ.get("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "60"))
        tracker = RunProvenanceTracker()
        adapter = NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            llm_factory=llm_factory,
            skill_registry=shared_skills,
            executor_client=ExecutorClient(executor_url) if executor_url else None,
            executor_timeout_seconds=executor_timeout,
        )
        adapter._runtime_provenance_tracker = tracker
        return adapter

    return factory
