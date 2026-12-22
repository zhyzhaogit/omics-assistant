from __future__ import annotations

import hashlib
import inspect
import json
import mimetypes
import os
import re
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from biomni.agent.events import (
    AgentEvent,
    artifact_created,
    enter_plan_mode,
    error_event,
    exit_plan_mode,
    final_answer,
    todo_write,
)
from biomni.agent.failure_tracker import FailureTracker, sanitize_failure_message
from biomni.agent.plan_approval import PlanApprovalGate, format_plan_mode_instruction
from biomni.agent.plan_tools import extract_plan_tool_calls, remove_plan_tool_calls
from biomni.agent.response_parser import (
    A1_EXECUTION_NEVER_HAPPENED_MESSAGE,
    A1_REPEATED_PARSING_ERROR_MESSAGE,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from biomni.agent.retrieval_policy import RetrievalPolicy

_SOLUTION_RE = re.compile(r"<solution>(.*?)</solution>", re.IGNORECASE | re.DOTALL)
_EXECUTE_RE = re.compile(r"<execute>(.*?)</execute>", re.IGNORECASE | re.DOTALL)
_OBSERVATION_RE = re.compile(r"^(?:Observation|Output|Result)\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)
_OBSERVATION_TAG_RE = re.compile(r"<observation>(.*?)</observation>", re.IGNORECASE | re.DOTALL)
_AI_MESSAGE_HEADER_RE = re.compile(r"^=+\s*Ai Message\s*=+\s*", re.IGNORECASE)
_HUMAN_MESSAGE_HEADER_RE = re.compile(r"^=+\s*(?:Human|System) Message\s*=+", re.IGNORECASE)
_ARTIFACT_PATH_RE = re.compile(
    r"(?:Saved|Wrote|Generated|Created|Exported)(?:\s+\w+){0,4}\s+(?:to|at)\s+([^\s]+)",
    re.IGNORECASE,
)
_WORKSPACE_PATH_RE = re.compile(r"(?<![\w/.-])([\w.-]+(?:/[\w.-]+)+\.[A-Za-z0-9]{1,12})(?![\w/.-])")
_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret[_-]?key|token|password)\s*=\s*[^\s,;]+")
_EXPLICIT_EXECUTION_REQUEST_RE = re.compile(
    r"(?i)(使用|用|通过|调用|运行|执行|run|execute|use)\s*(python|r语言|r\b|bash|shell|代码|code)"
    r"|(python|r语言|r\b|bash|shell)\s*(计算|运行|执行|run|execute|code)",
)
_WORKSPACE_ARTIFACT_HASH_MAX_BYTES = 16 * 1024 * 1024

_INTERNAL_RETRY_MARKERS = (
    "Each response must include",
    "Please retry with the required format",
    "标签解析失败",
    "format retry",
)

_DEFAULT_EXECUTOR_PROFILES = {
    "python": "python-general",
    "bash": "bash-general",
    "r": "r-base",
}


class _RunCancelled(Exception):
    pass


def is_internal_retry_text(text: str | None) -> bool:
    if not text:
        return False
    return any(marker in text for marker in _INTERNAL_RETRY_MARKERS)


def extract_legacy_solution(text: str | None) -> str | None:
    if not text:
        return None
    matches = _SOLUTION_RE.findall(text)
    for match in reversed(matches):
        cleaned = match.strip()
        if cleaned:
            return cleaned
    return None


def extract_legacy_execute(text: str | None) -> str | None:
    if not text:
        return None
    # Match A1's execution node: only the first action runs before observation.
    match = _EXECUTE_RE.search(text)
    return match.group(1).strip() if match else None


def extract_legacy_observation(text: str | None) -> str | None:
    if not text:
        return None
    tag_matches = _OBSERVATION_TAG_RE.findall(text)
    for match in reversed(tag_matches):
        cleaned = match.strip()
        if cleaned:
            return cleaned
    stripped = text.strip()
    match = _OBSERVATION_RE.match(stripped)
    if match:
        return match.group(1).strip()
    return None


def clean_legacy_console_text(text: str | None) -> str | None:
    if not text:
        return text
    stripped = text.strip()
    if _HUMAN_MESSAGE_HEADER_RE.match(stripped):
        return None
    return _AI_MESSAGE_HEADER_RE.sub("", stripped).strip() or None


def sanitize_error_message(message: str) -> str:
    return sanitize_failure_message(_SECRET_RE.sub("<redacted>", message))


def _mcp_and_tool_availability_note() -> str:
    """Return concise read-only MCP and ToolUniverse availability notes when configured."""
    notes: list[str] = []
    if os.environ.get("BIOMNI_TOOLUNIVERSE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
        notes.append(
            "- 【可选公开知识查询】：管理员已启用固定的 UniProt 查询 helper。Python 执行器中可调用 "
            "`from services.executor.app.tooluniverse import query_uniprot_function`，只接受公开 accession；"
            "不接受文件、矩阵、URL 或任意工具名。返回 `protocol_ok` 只代表 MCP 协议调用成功，"
            "不是科学语义验证，也不能替代本地分析。"
        )
    from services.mcp_registry import describe_mcp_registry_for_prompt

    try:
        mcp_note = describe_mcp_registry_for_prompt().strip()
    except ValueError:
        mcp_note = ""
    if mcp_note:
        notes.append(mcp_note)
    return ("\n\n".join(notes) + "\n\n") if notes else ""


def reinforce_explicit_execution_request(message: str) -> str:
    """Expose executor capability context to A1 without taking over decisions.

    The Fusion runtime must not hard-code user-intent shortcuts such as
    deterministic arithmetic execution. Instead, it gives A1 a concise tool
    availability note; A1 remains responsible for deciding whether to emit
    ``<execute>`` or answer directly.
    """
    extra_mcp_note = _mcp_and_tool_availability_note()
    if not _EXPLICIT_EXECUTION_REQUEST_RE.search(message):
        if extra_mcp_note:
            return f"[可用只读 MCP 工具说明]\n{extra_mcp_note}{message}"
        return message
    return (
        "[可用工具说明与分析规范]\n"
        "- 当前计算环境已挂载 Python/R/Bash 真实代码执行容器；工具可用不代表本轮必须执行。\n"
        "- 本次用户要求计算或检查新数据时，选择合适工具并通过真实执行核对所需依赖、获取结果；"
        "如果用户只讨论、规划、澄清或明确禁止执行，应直接回答，不要重复已有分析。"
        "未验证且不能执行的事实应说明未知，不得编造。\n"
        f"{extra_mcp_note}"
        "- 【执行与自愈】：需要执行时输出代码块运行真实计算并导出产物。若执行遇到报错，请阅读 Traceback 报错原因修正代码后重新执行，切勿在报错后直接放弃或输出中止解答。\n\n"
        "- 【可复现交付】：计算任务完成后保存最终成功版本的可重运行脚本，并简要说明必要参数与环境；不要把失败尝试拼成所谓复现脚本。\n\n"
        f"{message}"
    )


class BiomniRuntimeAdapter:
    """Thin event-stream adapter around legacy Biomni A1.

    The adapter intentionally starts with coarse mapping from A1.go_stream output to
    stable AgentEvent objects. Later phases can replace the internals with richer
    parser/tool/executor events without changing API/UI contracts.
    """

    def __init__(
        self,
        *,
        a1_factory: Callable[[], Any],
        session_id: str,
        run_id: str | None = None,
        workspace_path: str | None = None,
        retrieval_policy: RetrievalPolicy | None = None,
        failure_tracker: FailureTracker | None = None,
        executor_client: Any | None = None,
        executor_language: str = "python",
        executor_profile_id: str | None = None,
        executor_timeout_seconds: int = 60,
    ) -> None:
        if not session_id:
            raise ValueError("session_id is required")
        self._a1_factory = a1_factory
        self._a1: Any | None = None
        self.session_id = session_id
        self.run_id = run_id
        self.workspace_path = workspace_path
        self.retrieval_policy = retrieval_policy
        self.failure_tracker = failure_tracker or FailureTracker()
        self.executor_client = executor_client
        self.executor_language = executor_language
        self.executor_profile_id = executor_profile_id or _DEFAULT_EXECUTOR_PROFILES.get(
            executor_language, executor_language
        )
        self.executor_timeout_seconds = executor_timeout_seconds
        self.env_id: str | None = None
        self.tenant_uid: int | None = None
        self._cancel_event = threading.Event()
        self._cancel_lock = threading.Lock()
        self._cancel_outcome = {"accepted": False, "terminated": False, "namespace_reset": False}
        self._plan_approval_gate: PlanApprovalGate | None = None

    def bind_run(self, run_id: str) -> None:
        self.run_id = run_id
        self._cancel_event = threading.Event()
        self._plan_approval_gate = PlanApprovalGate()
        with self._cancel_lock:
            self._cancel_outcome = {"accepted": False, "terminated": False, "namespace_reset": False}
        if self._a1 is not None:
            self._a1.run_id = run_id

    def decide_plan_approval(
        self,
        run_id: str,
        approval_id: str,
        action: str,
        *,
        feedback: str | None = None,
    ) -> dict[str, Any]:
        if run_id != self.run_id or self._plan_approval_gate is None:
            return {"accepted": False, "resumed": False, "approval_id": approval_id, "action": action}
        if action not in {"approve", "edit_and_resume", "reject"}:
            return {"accepted": False, "resumed": False, "approval_id": approval_id, "action": action}
        accepted = self._plan_approval_gate.resolve(
            approval_id,
            action,  # type: ignore[arg-type]
            feedback=feedback,
        )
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
            downstream = cancel(run_id)
        except (OSError, RuntimeError, ValueError):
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

    def _raise_if_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise _RunCancelled()

    @property
    def a1(self) -> Any:
        if self._a1 is None:
            self._a1 = self._a1_factory()
        return self._a1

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
        normalized_execution_mode = "plan" if str(execution_mode or "").strip().lower() == "plan" else "run"
        if self._plan_approval_gate is None:
            self._plan_approval_gate = PlanApprovalGate()

        workspace_before = self._workspace_file_snapshot()
        emitted_artifact_paths: set[str] = set()
        tool_event_seen = False
        tool_call_count = 0
        MAX_TOOL_CALLS_BEFORE_WARNING = 8
        plan_rejected_terminated = False

        yield AgentEvent(
            type="trace",
            session_id=self.session_id,
            run_id=self.run_id,
            content="Runtime request accepted.",
            metadata={"phase": "runtime_started"},
        )

        if files:
            yield AgentEvent(
                type="trace",
                session_id=self.session_id,
                run_id=self.run_id,
                content="Input files attached.",
                metadata={"files": list(files)},
            )

        ok = True
        failure_converged_seen = False
        last_execution_ok: bool | None = None
        try:
            self._raise_if_cancelled()
            yield AgentEvent(
                type="trace",
                session_id=self.session_id,
                run_id=self.run_id,
                content="Biomni A1 is thinking.",
                metadata={"phase": "model_thinking"},
            )
            yield from self._emit_retrieval_events(message)
            workspace_inventory = self._session_workspace_inventory()
            # Report saved outputs by bare file name; internal absolute paths
            # are server details that must not leak into user-facing replies.
            naming_note = (
                "When you save an output file, refer to it in your reply by its "
                "bare file name only (e.g. analysis_results.csv) — never print absolute "
                "server paths. For a computational task, save the final successful "
                "analysis code as a directly rerunnable script and briefly state its "
                "required parameters and environment; do not present failed attempts "
                "as the reproducible script."
            )
            resource_note = (
                "The current request determines whether new computation or file inspection "
                "is needed; file presence does not authorize execution. For discussion, "
                "planning, clarification, or an explicit no-execution request, answer directly "
                "using previously verified results without repeating analysis. If new file "
                "facts are needed and execution is permitted, inspect them through <execute> "
                "before drawing conclusions. Otherwise explain what remains unknown; "
                "never invent file contents or statistics. "
            )
            mcp_context = _mcp_and_tool_availability_note()
            mcp_prefix = f"[可用只读 MCP 工具说明]\n{mcp_context}" if mcp_context else ""
            if files:
                attached = "\n".join(f"- {name}" for name in files)
                a1_message = (
                    "Execution context: the user attached session files (paths relative to "
                    "the executor workspace root). "
                    f"{resource_note}"
                    f"{naming_note} Attached "
                    f"files:\n{attached}\n\n{mcp_prefix}{message}"
                )
            elif workspace_inventory:
                listing = "\n".join(f"- {name}" for name in workspace_inventory)
                a1_message = (
                    "Execution context: the session workspace contains these files (paths "
                    "relative to the executor workspace root). "
                    f"{resource_note}{naming_note} Session "
                    f"files:\n{listing}\n\n{mcp_prefix}{message}"
                )
            else:
                a1_message = reinforce_explicit_execution_request(message)
            confirmed = (task_context or {}).get("confirmed_design") or {}
            if confirmed.get("modality") == "bulk_rna_seq":
                a1_message = (
                    "For the current confirmed bulk RNA-seq design: If you choose PyDESeq2, "
                    "DeseqDataSet requires counts with samples as rows and genes as columns, "
                    "and counts.index must match metadata.index. Inspect orientation before "
                    "transposing; normalized counts are also samples by genes. This is library "
                    "usage guidance, not a requirement to choose this method.\n\n"
                    f"{a1_message}"
                )
            if task_context:
                context_json = json.dumps(
                    {
                        k: v
                        for k, v in task_context.items()
                        if k
                        not in {
                            "custom_skills",
                            "disabled_builtin_skill_ids",
                            "user_preferences",
                            "custom_instructions",
                            "selected_skill_ids",
                            "recalled_memories",
                            "model_profile_id",
                            "model_profile_model",
                        }
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
                a1_message = (
                    "[已记录任务上下文]\n"
                    f"{context_json}\n"
                    "其中 modality_hint/comparison_hint 只是待核对提示，不是已确认的实验设计。"
                    "confirmed_design 若非空，是用户通过界面确认且已绑定当前输入哈希的列角色与对比方向；"
                    "执行时仍须读取文件核对，不能把用户确认等同于统计门禁通过或生物学独立性证明。"
                    "只补问会影响分析正确性的关键缺失项，不要猜测分组、配对或批次，"
                    "不要套用 RNA 分析流程。\n\n"
                    f"{a1_message}"
                )
            if normalized_execution_mode == "plan":
                a1_message = f"{format_plan_mode_instruction()}\n{a1_message}"
            raw_env_id = (task_context or {}).get("env_id") or (task_context or {}).get("project_id")
            env_id = str(raw_env_id).strip() if raw_env_id else None
            self.env_id = env_id
            raw_tenant_uid = (task_context or {}).get("tenant_uid")
            tenant_uid = (
                int(raw_tenant_uid)
                if isinstance(raw_tenant_uid, int) and not isinstance(raw_tenant_uid, bool)
                else None
            )
            self.tenant_uid = tenant_uid
            project_env_note = self._project_env_context_note(env_id)
            if project_env_note:
                a1_message = f"{project_env_note}\n\n{a1_message}"
            # File presence and lexical hints are not trusted current intent.
            # Reset reused A1 instances; the model decides from the current request.
            self.a1.require_execution = False
            self.a1.execution_mode = normalized_execution_mode
            self.a1.env_id = env_id
            self.a1.tenant_uid = tenant_uid
            self.a1._plan_approval_gate = self._plan_approval_gate
            self.a1._cancel_event = self._cancel_event
            on_project_env_changed = getattr(self, "_on_project_env_changed", None)
            if callable(on_project_env_changed):
                self.a1._on_project_env_changed = on_project_env_changed
            else:
                self.a1._on_project_env_changed = None
            if self.workspace_path:
                self.a1.session_workspace_path = self.workspace_path
            if self.executor_client is not None and hasattr(self.a1, "_delegating_runner"):
                # Only the real A1 knows how to delegate; test doubles keep
                # the adapter-side execution path.
                self.a1.executor_client = self.executor_client
                self.a1.session_key = self.session_id
                self.a1.run_id = self.run_id
                self.a1.delegate_execution = True
                self.a1.timeout_seconds = self.executor_timeout_seconds
            # Apply per-run model profile selection against server allowlist
            self._apply_run_model_profile(task_context)
            # Apply per-run skill filtering BEFORE formatting the prompt note so
            # disabled built-in skills stay out of non-retriever system prompts
            # and selected/custom SKILL.md bodies are reliably injected.
            selected_skill_docs = self._apply_run_skill_filter(task_context)
            if task_context:
                prefs_note = self._format_user_preferences_note(task_context, selected_skill_docs)
                if prefs_note:
                    a1_message = f"{prefs_note}\n\n{a1_message}"
            a1_steps = iter(self._stream_a1_steps(a1_message, history=history))
            while True:
                self._raise_if_cancelled()
                try:
                    step = next(a1_steps)
                except StopIteration:
                    break
                pending = getattr(self.a1, "_pending_executor_events", None)
                if pending:
                    # The execute node delegated this round to the executor
                    # service; surface its events instead of re-running code.
                    self.a1._pending_executor_events = None
                    for payload in pending:
                        mapped = self._map_structured_step(payload)
                        if mapped is None:
                            continue
                        if mapped.type in {
                            "tool_call_started",
                            "tool_result",
                            "execution_started",
                            "execution_stdout",
                            "execution_stderr",
                            "execution_completed",
                        }:
                            tool_event_seen = True
                        if mapped.type == "failure_converged":
                            failure_converged_seen = True
                            ok = False
                        elif mapped.type == "error":
                            ok = False
                        if mapped.type == "execution_completed":
                            self._record_execution_cancellation(mapped.metadata)
                            if mapped.metadata.get("ok") is False:
                                last_execution_ok = False
                                ok = False
                            else:
                                last_execution_ok = True
                                ok = True
                        yield mapped
                        self._raise_if_cancelled()
                structured_event = self._map_structured_step(step)
                if structured_event is not None:
                    if structured_event.type in {
                        "tool_call_started",
                        "tool_result",
                        "execution_started",
                        "execution_stdout",
                        "execution_stderr",
                        "execution_completed",
                    }:
                        tool_event_seen = True
                        if structured_event.type == "tool_call_started":
                            tool_call_count += 1
                            if tool_call_count == MAX_TOOL_CALLS_BEFORE_WARNING:
                                yield AgentEvent(
                                    type="trace",
                                    session_id=self.session_id,
                                    run_id=self.run_id,
                                    content=f"Agent has made {tool_call_count} tool calls. Consider providing your best answer with uncertainty caveats.",
                                    metadata={"phase": "tool_loop_warning", "count": tool_call_count},
                                )
                    if (
                        structured_event.type == "trace"
                        and structured_event.metadata.get("phase") == "plan_rejected_terminated"
                    ):
                        plan_rejected_terminated = True
                        ok = False
                    if structured_event.type == "failure_converged":
                        failure_converged_seen = True
                        ok = False
                    elif structured_event.type == "error":
                        ok = False
                    if structured_event.type == "final_answer":
                        if failure_converged_seen or last_execution_ok is False:
                            ok = False
                        elif last_execution_ok is True:
                            ok = True
                    if structured_event.type == "execution_completed":
                        self._record_execution_cancellation(structured_event.metadata)
                    if structured_event.type == "final_answer" and not tool_event_seen:
                        yield AgentEvent(
                            type="trace",
                            session_id=self.session_id,
                            run_id=self.run_id,
                            content="No tool call was needed before the final answer.",
                            metadata={"phase": "no_tool_needed"},
                        )
                    yield structured_event
                    self._raise_if_cancelled()
                    if (
                        structured_event.type == "tool_call_started"
                        and self.executor_client is not None
                        and not getattr(self.a1, "delegate_execution", False)
                    ):
                        for executor_event in self._emit_executor_events(
                            structured_event.content or "",
                            tool_metadata=structured_event.metadata,
                        ):
                            if executor_event.type == "execution_completed":
                                self._record_execution_cancellation(executor_event.metadata)
                                if executor_event.metadata.get("ok") is False:
                                    last_execution_ok = False
                                    ok = False
                                else:
                                    last_execution_ok = True
                            elif executor_event.type == "error":
                                last_execution_ok = False
                                ok = False
                            yield executor_event
                    continue

                text = clean_legacy_console_text(self._extract_output_text(step))
                if not text or is_internal_retry_text(text):
                    continue

                plan_tool_events, text = self._map_plan_tool_call_outputs(text)
                yield from plan_tool_events
                if not text:
                    continue

                event = self._map_legacy_output(text)
                if event is not None:
                    if event.type in {"tool_call_started", "tool_result", "execution_started", "execution_completed"}:
                        tool_event_seen = True
                    if event.type == "failure_converged":
                        failure_converged_seen = True
                        ok = False
                    elif event.type == "error":
                        ok = False
                    if event.type == "final_answer":
                        if failure_converged_seen or last_execution_ok is False:
                            ok = False
                        elif last_execution_ok is True:
                            ok = True
                    if event.type == "execution_completed":
                        self._record_execution_cancellation(event.metadata)
                    if event.type == "final_answer" and not tool_event_seen:
                        yield AgentEvent(
                            type="trace",
                            session_id=self.session_id,
                            run_id=self.run_id,
                            content="No tool call was needed before the final answer.",
                            metadata={"phase": "no_tool_needed"},
                        )
                    yield event
                    self._raise_if_cancelled()
                    if (
                        event.type == "tool_call_started"
                        and self.executor_client is not None
                        and not getattr(self.a1, "delegate_execution", False)
                    ):
                        for executor_event in self._emit_executor_events(event.content or ""):
                            if executor_event.type == "execution_completed":
                                self._record_execution_cancellation(executor_event.metadata)
                                if executor_event.metadata.get("ok") is False:
                                    last_execution_ok = False
                                    ok = False
                                else:
                                    last_execution_ok = True
                            elif executor_event.type == "error":
                                last_execution_ok = False
                                ok = False
                            yield executor_event
                artifact_event = self._map_artifact_output(text)
                if artifact_event is not None:
                    emitted_artifact_paths.add(str(artifact_event.metadata.get("path") or ""))
                    yield artifact_event
        except _RunCancelled:
            ok = False
            yield error_event(
                "run_cancelled",
                "Run cancelled.",
                session_id=self.session_id,
                run_id=self.run_id,
                details={"retryable": False},
            )
        except Exception as exc:  # pragma: no cover - covered by behavior tests
            ok = False
            if self._cancel_event.is_set():
                yield error_event(
                    "run_cancelled",
                    "Run cancelled.",
                    session_id=self.session_id,
                    run_id=self.run_id,
                    details={"retryable": False},
                )
            else:
                print(
                    f"[runtime-adapter] unhandled {type(exc).__name__}: {str(exc)[:240]} "
                    f"(cause={type(exc.__cause__).__name__ if exc.__cause__ else None})",
                    flush=True,
                )
                safe_message = sanitize_error_message(str(exc)) or "Biomni runtime failed."
                yield error_event(
                    "runtime_error",
                    safe_message,
                    session_id=self.session_id,
                    run_id=self.run_id,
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
                        run_id=self.run_id,
                        content=f"Repeated {failure.error_code} occurred {failure.count} times.",
                        metadata={
                            "error_code": failure.error_code,
                            "fingerprint": failure.fingerprint,
                            "count": failure.count,
                            "recommendation": "Stop retrying this exact path; inspect configuration, credentials, network, or tool availability.",
                        },
                    )
        finally:
            self._restore_know_how_docs()
            if sys.exc_info()[0] is not GeneratorExit:
                for artifact_event in self._discover_workspace_artifacts(workspace_before, emitted_artifact_paths):
                    yield artifact_event
                if ok:
                    self.failure_tracker.reset(scope=self.session_id)
                done_metadata: dict[str, Any] = {"ok": ok}
                if plan_rejected_terminated:
                    done_metadata["rejected"] = True
                run_usage = getattr(self.a1, "_last_run_usage", None)
                if isinstance(run_usage, dict) and run_usage:
                    done_metadata["usage"] = dict(run_usage)
                yield AgentEvent(
                    type="done",
                    session_id=self.session_id,
                    run_id=self.run_id,
                    metadata=done_metadata,
                )

    def _apply_run_model_profile(self, task_context: dict[str, Any] | None) -> None:
        from biomni.model_profiles import resolve_model_profile

        raw_pid = (task_context or {}).get("model_profile_id")
        pid = str(raw_pid).strip() if raw_pid else None
        if not hasattr(self, "_profile_llms"):
            self._profile_llms: dict[str, Any] = {}
        if hasattr(self.a1, "llm") and not hasattr(self, "_default_a1_llm"):
            self._default_a1_llm = self.a1.llm

        if not pid:
            self.a1.active_model_profile_id = None
            if hasattr(self, "_default_a1_llm") and hasattr(self.a1, "llm"):
                self.a1.llm = self._default_a1_llm
            return

        profile = resolve_model_profile(pid)
        self.a1.active_model_profile_id = profile.id
        if not hasattr(self.a1, "llm"):
            return
        if profile.default and pid == "default" and hasattr(self, "_default_a1_llm"):
            self.a1.llm = self._default_a1_llm
            return
        cached = self._profile_llms.get(profile.id)
        if cached is None:
            from biomni.llm import get_llm

            cached = get_llm(
                model=profile.model,
                temperature=profile.temperature if profile.temperature is not None else 0.7,
                source=profile.source,
                base_url=profile.base_url,
                api_key=profile.api_key or "EMPTY",
            )
            self._profile_llms[profile.id] = cached
        self.a1.llm = cached

    def _format_user_preferences_note(
        self,
        task_context: dict[str, Any],
        active_skill_docs: list[dict[str, Any]] | None = None,
    ) -> str:
        lines: list[str] = []
        prefs = task_context.get("user_preferences")
        if isinstance(prefs, dict):
            lang = str(prefs.get("preferred_language") or "auto").strip().lower()
            if lang in {"python", "r"}:
                lines.append(f"- Preferred analysis language (when scientifically appropriate): {lang.upper()}")
            plot_fmt = str(prefs.get("plot_format") or "png").strip().lower()
            if plot_fmt in {"svg", "pdf"}:
                lines.append(f"- Preferred figure output format: {plot_fmt.upper()}")
        instructions = task_context.get("custom_instructions")
        if isinstance(instructions, list):
            for item in instructions:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                content = str(item.get("content") or "").strip()
                if content:
                    lines.append(f"- {title}: {content}" if title else f"- {content}")
        selected_skills = task_context.get("selected_skill_ids")
        if isinstance(selected_skills, list):
            cleaned = [str(s).strip() for s in selected_skills if str(s).strip()]
            if cleaned:
                lines.append(f"- User-selected skills for this run: {', '.join(cleaned)}")
        sections: list[str] = []
        if lines:
            sections.append(
                "[用户偏好与自定义指令]\n"
                + "\n".join(lines)
                + "\n(Note: Scientific validity, input verification, and governance checks take priority over preferences.)"
            )
        recalled_memories = task_context.get("recalled_memories")
        if isinstance(recalled_memories, list) and recalled_memories:
            mem_lines: list[str] = []
            for mem in recalled_memories[:8]:
                if not isinstance(mem, dict):
                    continue
                stmt = str(mem.get("statement") or "").strip()
                if not stmt:
                    continue
                m_type = str(mem.get("memory_type") or "semantic").strip()
                conf = str(mem.get("confidence") or "medium").strip()
                mem_lines.append(f"- [{m_type}, confidence={conf}] {stmt}")
            if mem_lines:
                sections.append(
                    "[已批准的课题科研记忆 (Approved Scientific Memories)]\n"
                    + "\n".join(mem_lines)
                    + "\n(Cross-check current cohort results against these prior verified project findings and known confounders; never override empirical observations in the current dataset.)"
                )
        if active_skill_docs:
            skill_blocks: list[str] = []
            remaining = 64_000
            for doc in active_skill_docs:
                if remaining <= 0:
                    break
                name = str(doc.get("name") or doc.get("id") or "skill").strip()
                body = str(doc.get("content_without_metadata") or doc.get("content") or "").strip()
                if not body:
                    continue
                cap = min(32_000, remaining)
                if len(body) > cap:
                    body = body[:cap] + "\n... [truncated]"
                remaining -= len(body)
                skill_blocks.append(f"### {name} ({doc.get('id')})\n{body}")
            if skill_blocks:
                sections.append("[启用与所选技能 (SKILL.md)]\n" + "\n\n".join(skill_blocks))
        return "\n\n".join(sections)

    def _rebuild_system_prompt_know_how(self, filtered_docs: dict[str, dict[str, Any]]) -> None:
        if getattr(self.a1, "use_tool_retriever", True):
            return
        sys_prompt = getattr(self.a1, "system_prompt", None)
        if not isinstance(sys_prompt, str):
            return
        if not hasattr(self, "_base_system_prompt"):
            self._base_system_prompt: str = sys_prompt
        base_prompt = self._base_system_prompt
        header = "\n📚 KNOW-HOW DOCUMENTS (BEST PRACTICES & PROTOCOLS - ALREADY LOADED):\n"
        footer_marker = "offer troubleshooting guidance.\n\n"
        start = base_prompt.find(header)
        end = base_prompt.find(footer_marker, start) if start >= 0 else -1
        if start >= 0 and end >= 0:
            end += len(footer_marker)
            from biomni.agent.prompt_resources import (
                _escape_format_braces,
                build_configure_know_how_docs,
                format_know_how_documents,
            )

            if filtered_docs:
                formatted = format_know_how_documents(build_configure_know_how_docs(filtered_docs))
                know_how_text = "\n\n".join(_escape_format_braces(item) for item in formatted)
                replacement = (
                    f"{header}{know_how_text}\n\n"
                    "IMPORTANT: These documents are ALREADY AVAILABLE in your context. You do NOT need to\n"
                    'retrieve them or "review" them as a separate step. You can DIRECTLY reference and use\n'
                    "the information from these documents to answer questions, provide protocols, suggest\n"
                    "parameters, and offer troubleshooting guidance.\n\n"
                )
            else:
                replacement = ""
            self.a1.system_prompt = base_prompt[:start] + replacement + base_prompt[end:]
            self._system_prompt_overridden = True
        else:
            # Minimal/custom A1 system prompt without the standard know-how section:
            # strip any disabled document bodies verbatim so disabled skills never leak.
            updated = base_prompt
            changed = False
            for doc_id, doc in getattr(self, "_base_know_how_docs", {}).items():
                if doc_id in filtered_docs:
                    continue
                for key in ("content_without_metadata", "content"):
                    snippet = str(doc.get(key) or "").strip()
                    if snippet and snippet in updated:
                        updated = updated.replace(snippet, "")
                        changed = True
            if changed:
                self.a1.system_prompt = updated
                self._system_prompt_overridden = True

    def _apply_run_skill_filter(self, task_context: dict[str, Any] | None) -> list[dict[str, Any]]:
        if not task_context:
            return []
        loader = getattr(self.a1, "know_how_loader", None)
        has_loader = loader is not None and isinstance(getattr(loader, "documents", None), dict)
        disabled = {
            str(item).strip() for item in (task_context.get("disabled_builtin_skill_ids") or []) if str(item).strip()
        }
        custom_skills = [
            item
            for item in (task_context.get("custom_skills") or [])
            if isinstance(item, dict) and str(item.get("id") or "").strip() and str(item.get("content") or "").strip()
        ]
        selected_order: list[str] = []
        seen_selected: set[str] = set()
        for item in task_context.get("selected_skill_ids") or []:
            sid = str(item).strip()
            if sid and sid not in seen_selected:
                seen_selected.add(sid)
                selected_order.append(sid)
        selected = set(selected_order)
        if not disabled and not custom_skills and not selected:
            return []
        if has_loader:
            if not hasattr(self, "_base_know_how_docs"):
                self._base_know_how_docs: dict[str, dict[str, Any]] = dict(loader.documents)
            base_docs = self._base_know_how_docs
        else:
            base_docs = {}
        filtered = {doc_id: doc for doc_id, doc in base_docs.items() if doc_id not in disabled}
        custom_docs: dict[str, dict[str, Any]] = {}
        for skill in custom_skills:
            sid = str(skill["id"]).strip()
            name = str(skill.get("name") or sid).strip()
            desc = str(skill.get("description") or "").strip()
            content = str(skill["content"])
            doc_entry = {
                "id": sid,
                "name": name,
                "description": desc,
                "content": content,
                "content_without_metadata": content,
                "filepath": None,
                "metadata": {"source": "custom"},
            }
            filtered[sid] = doc_entry
            custom_docs[sid] = doc_entry
        if selected:
            filtered = {doc_id: doc for doc_id, doc in filtered.items() if doc_id in selected}
        if has_loader:
            loader.documents = filtered
        self._rebuild_system_prompt_know_how(filtered)
        if selected_order:
            return [filtered[sid] for sid in selected_order if sid in filtered]
        if not getattr(self.a1, "use_tool_retriever", True) or not has_loader:
            return list(custom_docs.values())
        return []

    def _restore_know_how_docs(self) -> None:
        if hasattr(self, "_base_know_how_docs"):
            loader = getattr(self.a1, "know_how_loader", None)
            if loader is not None and isinstance(getattr(loader, "documents", None), dict):
                loader.documents = dict(self._base_know_how_docs)
        if getattr(self, "_system_prompt_overridden", False) and hasattr(self, "_base_system_prompt"):
            self.a1.system_prompt = self._base_system_prompt
            self._system_prompt_overridden = False

    def _stream_a1_steps(self, message: str, history: list[dict[str, str]] | None = None) -> Iterator[Any]:
        event_stream = getattr(self.a1, "go_stream_events", None)
        if callable(event_stream):
            yield from _call_stream_with_optional_history(event_stream, message, history)
            return
        yield from _call_stream_with_optional_history(self.a1.go_stream, message, history)

    def _map_structured_step(self, step: Any) -> AgentEvent | None:
        if not isinstance(step, dict) or "type" not in step:
            return None
        event_type = step.get("type")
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
        content = step.get("content")
        metadata = step.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        if event_type == "todo_write":
            payload = metadata.get("payload") if isinstance(metadata.get("payload"), dict) else metadata
            return todo_write(dict(payload), session_id=self.session_id, run_id=self.run_id)
        if event_type == "enter_plan_mode":
            steps = metadata.get("steps") if isinstance(metadata.get("steps"), list) else []
            approval_id = str(metadata.get("approval_id") or "")
            plan_id = metadata.get("plan_id")
            inspected_context = (
                metadata.get("inspected_context") if isinstance(metadata.get("inspected_context"), dict) else None
            )
            execution_mode = metadata.get("execution_mode")
            approval_kind = str(metadata.get("approval_kind") or "plan")
            package_request = (
                metadata.get("package_request") if isinstance(metadata.get("package_request"), dict) else None
            )
            return enter_plan_mode(
                summary=str(content or metadata.get("summary") or "Review the proposed plan before continuing."),
                steps=steps,
                approval_id=approval_id,
                plan_id=str(plan_id) if plan_id else None,
                inspected_context=inspected_context,
                execution_mode=str(execution_mode) if execution_mode else None,
                approval_kind=approval_kind,
                package_request=package_request,
                session_id=self.session_id,
                run_id=self.run_id,
            )
        if event_type == "exit_plan_mode":
            return exit_plan_mode(
                str(metadata.get("approval_id") or ""),
                session_id=self.session_id,
                run_id=self.run_id,
            )
        if event_type == "final_answer":
            return final_answer(str(content or ""), session_id=self.session_id, run_id=self.run_id)
        if event_type == "error":
            error_code = str(metadata.get("error_code") or "runtime_error")
            return error_event(
                error_code,
                sanitize_error_message(str(content or "Biomni runtime failed.")),
                session_id=self.session_id,
                run_id=self.run_id,
                details=metadata,
            )
        return AgentEvent(
            type=event_type,
            session_id=self.session_id,
            run_id=self.run_id,
            content=str(content) if content is not None else None,
            metadata=metadata,
        )

    def _emit_executor_events(self, code: str, *, tool_metadata: dict[str, Any] | None = None) -> Iterator[AgentEvent]:
        action_id = f"action-{uuid4().hex}"
        language, profile_id = self._executor_config_for_tool(tool_metadata)
        if not self.workspace_path:
            yield AgentEvent(
                type="trace",
                session_id=self.session_id,
                run_id=self.run_id,
                content="External executor skipped because no workspace path is configured.",
                metadata={
                    "phase": "executor_skipped",
                    "reason": "workspace_path_missing",
                    "action_id": action_id,
                    "run_id": self.run_id,
                    "retryable": False,
                },
            )
            return

        stream_execute = getattr(self.executor_client, "stream_execute", None)
        if callable(stream_execute):
            yield from self._emit_streaming_executor_events(code, action_id, language=language, profile_id=profile_id)
            return

        yield AgentEvent(
            type="execution_started",
            session_id=self.session_id,
            run_id=self.run_id,
            content=code,
            metadata={
                "action_id": action_id,
                "run_id": self.run_id,
                "language": language,
                "profile_id": profile_id,
                "workspace_path": self.workspace_path,
                "timeout_seconds": self.executor_timeout_seconds,
            },
        )
        result = self._execute_code(code, language=language, profile_id=profile_id)
        ok = result.exit_code == 0 and not result.timed_out
        result_profile_id = getattr(result, "profile_id", None) or profile_id
        stdout = self._sanitize_executor_text(result.stdout)
        stderr = self._sanitize_executor_text(result.stderr)
        completed_metadata = {
            "action_id": action_id,
            "run_id": self.run_id,
            "language": result.language,
            "profile_id": result_profile_id,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "ok": ok,
            "stdout_truncated": getattr(result, "stdout_truncated", False),
            "stderr_truncated": getattr(result, "stderr_truncated", False),
            "cancelled": getattr(result, "cancelled", False),
            "namespace_reset": getattr(result, "namespace_reset", False),
        }
        self._record_execution_cancellation(completed_metadata)
        yield AgentEvent(
            type="execution_completed",
            session_id=self.session_id,
            run_id=self.run_id,
            metadata=completed_metadata,
        )
        yield AgentEvent(
            type="tool_result",
            session_id=self.session_id,
            run_id=self.run_id,
            content=stdout if ok or stdout else stderr,
            metadata={
                **completed_metadata,
                "tool_name": "executor",
                "stderr": stderr,
            },
        )

    def _emit_streaming_executor_events(
        self,
        code: str,
        action_id: str,
        *,
        language: str,
        profile_id: str,
    ) -> Iterator[AgentEvent]:
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        completed_metadata: dict[str, Any] | None = None
        saw_started = False
        saw_error = False
        terminal_rejection = False
        stream_kwargs = {
            "language": language,
            "profile_id": profile_id,
            "code": code,
            "workspace_path": self.workspace_path,
            "timeout_seconds": self.executor_timeout_seconds,
            "session_key": self.session_id,
            "run_id": self.run_id,
            "env_id": self.env_id,
            "tenant_uid": self.tenant_uid,
        }
        stream_execute = self.executor_client.stream_execute
        try:
            parameters = inspect.signature(stream_execute).parameters
            accepts_kwargs = any(item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values())
            if not accepts_kwargs:
                stream_kwargs = {key: value for key, value in stream_kwargs.items() if key in parameters}
        except (TypeError, ValueError):
            pass
        try:
            executor_events = iter(stream_execute(**stream_kwargs))
        except (OSError, RuntimeError, ValueError):
            yield error_event(
                "executor_stream_incomplete",
                "Executor stream was interrupted before a terminal execution result.",
                session_id=self.session_id,
                run_id=self.run_id,
                details={"action_id": action_id, "retryable": True},
            )
            self.cancel_run(self.run_id)
            self._raise_if_cancelled()
            return
        while True:
            try:
                raw_event = next(executor_events)
            except StopIteration:
                break
            except (OSError, RuntimeError, ValueError):
                yield error_event(
                    "executor_stream_incomplete",
                    "Executor stream was interrupted before a terminal execution result.",
                    session_id=self.session_id,
                    run_id=self.run_id,
                    details={"action_id": action_id, "retryable": True},
                )
                self.cancel_run(self.run_id)
                self._raise_if_cancelled()
                return
            event_type = str(
                getattr(raw_event, "type", "") if not isinstance(raw_event, dict) else raw_event.get("type", "")
            )
            if event_type not in {
                "execution_started",
                "execution_stdout",
                "execution_stderr",
                "execution_completed",
                "error",
            }:
                continue
            content = (
                getattr(raw_event, "content", None) if not isinstance(raw_event, dict) else raw_event.get("content")
            )
            raw_metadata = (
                getattr(raw_event, "metadata", None) if not isinstance(raw_event, dict) else raw_event.get("metadata")
            )
            metadata = dict(raw_metadata) if isinstance(raw_metadata, dict) else {}
            metadata.update(
                {
                    "action_id": action_id,
                    "run_id": self.run_id,
                    "language": metadata.get("language") or language,
                    "profile_id": metadata.get("profile_id") or profile_id,
                }
            )
            metadata = self._sanitize_metadata(metadata)
            if event_type == "execution_started":
                if saw_started:
                    continue
                saw_started = True
                yield AgentEvent(
                    type="execution_started",
                    session_id=self.session_id,
                    run_id=self.run_id,
                    content=str(content) if content is not None else code,
                    metadata={
                        **metadata,
                        "workspace_path": self.workspace_path,
                        "timeout_seconds": self.executor_timeout_seconds,
                    },
                )
                continue
            if event_type == "error":
                saw_error = True
                terminal_rejection = metadata.get("error_code") == "executor_execution_rejected"
                yield error_event(
                    str(metadata.get("error_code") or "executor_error"),
                    sanitize_error_message(str(content or "Executor stream failed.")),
                    session_id=self.session_id,
                    run_id=self.run_id,
                    details=metadata,
                )
                continue
            if event_type == "execution_stdout":
                if content:
                    content = sanitize_error_message(str(content))
                    stdout_parts.append(str(content))
                metadata["stream"] = "stdout"
            if event_type == "execution_stderr":
                if content:
                    content = sanitize_error_message(str(content))
                    stderr_parts.append(str(content))
                metadata["stream"] = "stderr"
            if event_type == "execution_completed":
                completed_metadata = metadata
                self._record_execution_cancellation(metadata)
            yield AgentEvent(
                type=event_type,
                session_id=self.session_id,
                run_id=self.run_id,
                content=str(content) if content is not None else None,
                metadata=metadata,
            )
        if completed_metadata is None:
            if not saw_error:
                yield error_event(
                    "executor_stream_incomplete",
                    "Executor stream ended without a terminal execution result.",
                    session_id=self.session_id,
                    run_id=self.run_id,
                    details={
                        "action_id": action_id,
                        "language": language,
                        "profile_id": profile_id,
                        "retryable": True,
                    },
                )
            if saw_started or not terminal_rejection:
                # Once execution may have started, an unterminated stream is
                # cancellation, not completion. Retry the exact downstream run
                # and let the runtime retain it until termination is proved.
                self.cancel_run(self.run_id)
                self._raise_if_cancelled()
            return
        ok = bool(
            completed_metadata.get(
                "ok", completed_metadata.get("exit_code") == 0 and not completed_metadata.get("timed_out")
            )
        )
        yield AgentEvent(
            type="tool_result",
            session_id=self.session_id,
            run_id=self.run_id,
            content="".join(stdout_parts) if ok or stdout_parts else "".join(stderr_parts),
            metadata={
                **completed_metadata,
                "tool_name": "executor",
                "stderr": "".join(stderr_parts),
                "ok": ok,
            },
        )

    def _executor_config_for_tool(self, tool_metadata: dict[str, Any] | None = None) -> tuple[str, str]:
        tool_name = ""
        if isinstance(tool_metadata, dict):
            tool_name = str(tool_metadata.get("tool_name") or tool_metadata.get("name") or "")
        normalized = tool_name.replace("-", "_").lower()
        if normalized in {"execute_python", "python"}:
            language = "python"
        elif normalized in {"execute_bash", "bash", "execute_shell", "shell"}:
            language = "bash"
        elif normalized in {"execute_r", "r"}:
            language = "r"
        else:
            language = self.executor_language
        profile_id = _DEFAULT_EXECUTOR_PROFILES.get(language, language)
        if language == self.executor_language:
            profile_id = self.executor_profile_id
        return language, profile_id

    def _sanitize_metadata(self, metadata: dict[str, Any]) -> dict[str, Any]:
        sanitized: dict[str, Any] = {}
        for key, value in metadata.items():
            if isinstance(value, str):
                if re.search(r"(?i)(api[_-]?key|secret[_-]?key|token|password)", str(key)):
                    sanitized[key] = "<redacted>"
                else:
                    sanitized[key] = sanitize_error_message(value)
                continue
            sanitized[key] = value
        return sanitized

    def _sanitize_executor_text(self, text: str | None) -> str:
        if not text:
            return ""
        return sanitize_error_message(text)

    def _map_plan_tool_call_outputs(self, text: str) -> tuple[list[AgentEvent], str]:
        events: list[AgentEvent] = []
        for plan_call in extract_plan_tool_calls(text):
            name = plan_call.name
            normalized_name = name.replace("_", "").replace("-", "").lower()
            arguments = plan_call.arguments
            if normalized_name == "todowrite":
                todo_payload = arguments.get("payload") if isinstance(arguments.get("payload"), dict) else arguments
                events.append(todo_write(dict(todo_payload), session_id=self.session_id, run_id=self.run_id))
                continue
            if normalized_name in {"enterplanmode", "planmode"}:
                steps = arguments.get("steps") if isinstance(arguments.get("steps"), list) else []
                approval_id = str(arguments.get("approval_id") or arguments.get("approvalId") or "")
                plan_id = arguments.get("plan_id") or arguments.get("planId")
                approval_kind = str(arguments.get("approval_kind") or "plan")
                package_request = (
                    arguments.get("package_request") if isinstance(arguments.get("package_request"), dict) else None
                )
                events.append(
                    enter_plan_mode(
                        summary=str(
                            arguments.get("summary")
                            or arguments.get("content")
                            or "Review the proposed plan before continuing."
                        ),
                        steps=steps,
                        approval_id=approval_id,
                        plan_id=str(plan_id) if plan_id else None,
                        approval_kind=approval_kind,
                        package_request=package_request,
                        session_id=self.session_id,
                        run_id=self.run_id,
                    )
                )
                continue
            if normalized_name == "exitplanmode":
                approval_id = str(arguments.get("approval_id") or arguments.get("approvalId") or "")
                events.append(exit_plan_mode(approval_id, session_id=self.session_id, run_id=self.run_id))
        return events, remove_plan_tool_calls(text)

    def _execute_code(self, code: str, *, language: str, profile_id: str) -> Any:
        kwargs = {
            "language": language,
            "profile_id": profile_id,
            "code": code,
            "workspace_path": self.workspace_path,
            "timeout_seconds": self.executor_timeout_seconds,
            "session_key": self.session_id,
            "run_id": self.run_id,
            "env_id": self.env_id,
            "tenant_uid": self.tenant_uid,
        }
        try:
            parameters = inspect.signature(self.executor_client.execute).parameters
            accepts_kwargs = any(item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values())
            if not accepts_kwargs:
                kwargs = {key: value for key, value in kwargs.items() if key in parameters}
        except (TypeError, ValueError):
            pass
        return self.executor_client.execute(**kwargs)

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
            if not formatted:
                continue
            suffix = f" (+{len(packages) - 50} more)" if len(packages) > 50 else ""
            sections.append(f"- {label}: {', '.join(formatted)}{suffix}")
        if not sections:
            return ""
        return (
            "[Project Overlay Packages]\n"
            "The following extra packages are already installed in this project's isolated environment:\n"
            + "\n".join(sections)
            + "\nIf another Python or R package is missing, use RequestPackageInstall instead of running pip/install.packages inside <execute>."
        )

    def _extract_output_text(self, step: Any) -> str:
        if isinstance(step, dict):
            value = step.get("output") or step.get("content") or step.get("message") or ""
            return str(value)
        return str(step)

    def _emit_retrieval_events(self, message: str) -> Iterator[AgentEvent]:
        if self.retrieval_policy is None:
            return
        for kind, method_name in (("tools", "retrieve_tools"), ("data_lake", "retrieve_data_lake")):
            retriever = getattr(self.a1, method_name, None)
            if not callable(retriever):
                continue
            yield AgentEvent(
                type="retrieval_started",
                session_id=self.session_id,
                run_id=self.run_id,
                content=f"Retrieving {kind}.",
                metadata={"kind": kind},
            )
            result = self.retrieval_policy.get_or_load(
                kind, query=message, loader=lambda retriever=retriever: retriever(message)
            )
            yield AgentEvent(
                type="retrieval_completed",
                session_id=self.session_id,
                run_id=self.run_id,
                content=f"Retrieved {len(result.items)} {kind} item(s).",
                metadata={
                    "kind": kind,
                    "count": len(result.items),
                    "cache_hit": result.cache_hit,
                    "cache_key": result.key,
                },
            )

    def _map_artifact_output(self, text: str) -> AgentEvent | None:
        if not self.workspace_path:
            return None
        candidate = self._extract_artifact_candidate(text)
        if not candidate:
            return None
        candidate = candidate.strip().strip("'\".,;:)")
        workspace = Path(self.workspace_path).resolve()
        candidate_path = Path(candidate)
        if not candidate_path.is_absolute():
            candidate_path = workspace / candidate_path
        try:
            candidate_parts = candidate_path.relative_to(workspace).parts
            if candidate_parts and candidate_parts[0] in {"uploads", ".artifacts", ".scratch"}:
                return None
            resolved = candidate_path.resolve()
            resolved.relative_to(workspace)
        except (OSError, ValueError):
            return None
        if not resolved.is_file():
            return None
        relative_path = resolved.relative_to(workspace)
        if relative_path.parts and relative_path.parts[0] in {"uploads", ".artifacts", ".scratch"}:
            return None
        relative = relative_path.as_posix()
        mime_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        return artifact_created(
            name=resolved.name,
            path=relative,
            mime_type=mime_type,
            size_bytes=resolved.stat().st_size,
            session_id=self.session_id,
            run_id=self.run_id,
        )

    def _extract_artifact_candidate(self, text: str) -> str | None:
        match = _ARTIFACT_PATH_RE.search(text)
        if match:
            return match.group(1)
        solution = extract_legacy_solution(text)
        search_text = solution or text
        path_match = _WORKSPACE_PATH_RE.search(search_text)
        return path_match.group(1) if path_match else None

    def _workspace_file_snapshot(self) -> dict[str, tuple[int, int, str | None]]:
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
    ) -> Iterator[AgentEvent]:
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

    def _workspace_file_signature(self, path: Path) -> tuple[int, int, str | None]:
        stat = path.stat()
        digest = None
        if stat.st_size <= _WORKSPACE_ARTIFACT_HASH_MAX_BYTES:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return stat.st_size, stat.st_mtime_ns, digest

    def _iter_workspace_artifact_files(self, workspace: Path) -> Iterator[Path]:
        for path in workspace.rglob("*"):
            try:
                if path.relative_to(workspace).parts[0] in {"uploads", ".artifacts", ".scratch"}:
                    continue
                if not path.is_file():
                    continue
                relative = path.resolve().relative_to(workspace)
                if relative.parts and relative.parts[0] in {"uploads", ".artifacts", ".scratch"}:
                    continue
            except (OSError, ValueError):
                continue
            yield path

    def _resolved_workspace(self) -> Path | None:
        if not self.workspace_path:
            return None
        try:
            workspace = Path(self.workspace_path).resolve()
        except OSError:
            return None
        if not workspace.is_dir():
            return None
        return workspace

    def _session_workspace_inventory(self, *, max_depth: int = 2, max_entries: int = 30) -> list[str]:
        """Relative paths of files currently in the session workspace.

        This is what the model needs to reference user data that was uploaded
        in earlier turns without being attached to the current message. Depth
        and count are capped so a cluttered workspace cannot flood the prompt.
        """
        workspace = self._resolved_workspace()
        if workspace is None:
            return []
        names: list[str] = []
        try:
            for path in sorted(workspace.rglob("*")):
                relative = path.relative_to(workspace)
                if (
                    len(relative.parts) > max_depth
                    or (relative.parts and relative.parts[0] in {".artifacts", ".scratch"})
                    or not path.is_file()
                ):
                    continue
                try:
                    resolved_relative = path.resolve().relative_to(workspace)
                except (OSError, ValueError):
                    continue
                if resolved_relative.parts[0] in {".artifacts", ".scratch"}:
                    continue
                names.append(relative.as_posix())
                if len(names) >= max_entries:
                    break
        except OSError:
            return []
        return names

    def _map_legacy_output(self, text: str) -> AgentEvent | None:
        if A1_EXECUTION_NEVER_HAPPENED_MESSAGE in text:
            return error_event(
                "a1_execution_skipped",
                sanitize_error_message(text),
                session_id=self.session_id,
                run_id=self.run_id,
                details={"retryable": True},
            )
        if A1_REPEATED_PARSING_ERROR_MESSAGE in text:
            return error_event(
                "a1_parsing_error",
                sanitize_error_message(text),
                session_id=self.session_id,
                run_id=self.run_id,
                details={"retryable": False},
            )

        observation = extract_legacy_observation(text)
        if observation is not None:
            return AgentEvent(
                type="tool_result",
                session_id=self.session_id,
                run_id=self.run_id,
                content=observation,
                metadata={"tool_name": "legacy_execute", "ok": True},
            )

        solution = extract_legacy_solution(text)
        if solution is not None:
            return final_answer(solution, session_id=self.session_id, run_id=self.run_id)

        execute = extract_legacy_execute(text)
        if execute is not None:
            return AgentEvent(
                type="tool_call_started",
                session_id=self.session_id,
                run_id=self.run_id,
                content=execute,
                metadata={"tool_name": "legacy_execute", "legacy_protocol": "xml_execute"},
            )

        return AgentEvent(
            type="assistant_delta",
            session_id=self.session_id,
            run_id=self.run_id,
            content=text,
        )


def _call_stream_with_optional_history(
    stream: Any, message: str, history: list[dict[str, str]] | None
) -> Iterator[Any]:
    """Use conversation history when the installed A1 stream API supports it."""

    try:
        parameters = inspect.signature(stream).parameters.values()
        accepts_history = any(
            parameter.name == "history" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
        )
    except (TypeError, ValueError):
        accepts_history = True
    if accepts_history:
        return stream(message, history=history)
    return stream(message)
