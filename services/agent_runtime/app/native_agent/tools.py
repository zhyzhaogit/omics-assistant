"""Native structured LangChain tools for the Omics Assistant runtime engine."""

from __future__ import annotations

import inspect
import json
import math
import re
import time
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import TYPE_CHECKING, Any, Literal
from urllib.error import HTTPError
from uuid import uuid4

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from omics_assistant.agent.context_budget import (
    ExecutionOutcome,
    ExecutionStuckTracker,
    format_execution_output_for_context,
)
from omics_assistant.agent.events import enter_plan_mode as make_enter_plan_mode_event
from omics_assistant.agent.events import exit_plan_mode as make_exit_plan_mode_event
from omics_assistant.agent.events import todo_write as make_todo_write_event
from omics_assistant.agent.execution_receipts import completion_succeeded, execution_stop_uncertain, valid_completion
from omics_assistant.agent.plan_approval import (
    PlanApprovalGate,
    is_readonly_inspection_code,
    resolve_plan_approval_timeout_seconds,
)
from services.agent_runtime.app.execution_bridge import (
    _error_payload,
    _normalize_event,
    _raw_event_identity,
)

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from services.agent_runtime.app.native_agent.skills import RunSkillView
    from services.agent_runtime.app.provenance import RunProvenanceTracker

# Admission failures recognized by the executor profile forwarder.
_PRE_EXECUTION_HTTP_ERRORS = (400, 403, 409, 422)
_EXECUTOR_PROFILES: dict[str, str] = {
    "python": "python-general",
    "r": "r-base",
    "bash": "bash-general",
}
_PLAN_STEP_STATUSES = {"pending", "in_progress", "completed", "failed"}
_PACKAGE_SOURCES_BY_ECOSYSTEM: dict[str, set[str]] = {
    "python": {"pypi"},
    "r": {"cran", "bioconductor"},
}
_MAX_PACKAGE_INSTALL_COUNT = 20
_SCIENTIFIC_FAILURE_MARKERS: tuple[str, ...] = (
    "Insufficient biological replication",
    "fewer than 2 replicates",
    "lacks biological replication",
    "design matrix is singular",
    "has only 1 level",
    "rank-deficient",
    "rank deficient",
    "completely collinear",
    "completely confounded",
    "No residual degrees of freedom",
    "negative values. RNA-seq counts must be non-negative",
)
_PYTHON_PACKAGE_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}"
    r"(\[[A-Za-z0-9._,-]{1,64}\])?"
    r"(([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40}(,([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40})*)?$"
)
_R_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.]{0,99}$")


class RunCancelledSignal(Exception):
    """Raised internally when a run is cancelled mid-tool (e.g., during HITL wait)."""


class ExecuteCodeInput(BaseModel):
    code: str = Field(min_length=1, description="Code snippet to run in the isolated session executor container.")
    language: Literal["python", "r", "bash"] = Field(
        default="python",
        description="Execution runtime language: 'python', 'r', or 'bash'.",
    )


class TodoStepInput(BaseModel):
    title: str = Field(min_length=1, description="Short step title.")
    description: str | None = Field(default=None, description="Optional step details.")
    status: Literal["pending", "in_progress", "completed", "failed"] = Field(default="pending")


class TodoWriteInput(BaseModel):
    mode: Literal["create", "update_step"] = Field(description="Create a new checklist or update one step status.")
    steps: list[TodoStepInput] | None = Field(
        default=None,
        description="Required when mode='create': ordered list of checklist steps.",
    )
    step_num: int | None = Field(
        default=None,
        ge=1,
        description="Required when mode='update_step': 1-based step index.",
    )
    status: Literal["pending", "in_progress", "completed", "failed"] | None = Field(
        default=None,
        description="Required when mode='update_step': new status.",
    )
    description: str | None = Field(default=None, description="Optional updated description.")
    error: str | None = Field(default=None, description="Optional failure reason when status='failed'.")


class EnterPlanModeInput(BaseModel):
    summary: str = Field(min_length=1, description="Concise summary of inspected facts and the proposed plan.")
    steps: list[TodoStepInput] = Field(
        default_factory=list,
        description="Proposed ordered execution steps for human review.",
    )
    approval_id: str | None = Field(default=None, description="Optional stable approval identifier.")
    plan_id: str | None = Field(default=None, description="Optional plan identifier.")
    inspected_context: dict[str, Any] | None = Field(
        default=None,
        description="Optional structured summary of read-only inspection findings.",
    )


class ExitPlanModeInput(BaseModel):
    approval_id: str = Field(min_length=1, description="Approval identifier being closed.")


class RequestPackageInstallInput(BaseModel):
    ecosystem: Literal["python", "r"] = Field(description="Target package ecosystem: 'python' or 'r'.")
    packages: list[str] = Field(
        min_length=1,
        max_length=_MAX_PACKAGE_INSTALL_COUNT,
        description="Validated package specs (PEP 508 for Python; CRAN/Bioconductor names for R).",
    )
    reason: str | None = Field(default=None, description="Why these packages are needed for the analysis.")
    source: Literal["pypi", "cran", "bioconductor"] | None = Field(
        default=None,
        description="Optional package repository ('pypi' for python; 'cran' or 'bioconductor' for r).",
    )


class SearchSkillsInput(BaseModel):
    query: str = Field(default="", description="Search query (keywords, method name, modality, or skill ID).")
    category: str | None = Field(default=None, description="Optional category filter.")
    limit: int = Field(default=8, ge=1, le=25, description="Maximum number of skill matches to return.")


class ReadSkillInput(BaseModel):
    skill_id: str = Field(min_length=1, description="Skill identifier from the L1 index or search_skills.")
    resource_path: str | None = Field(
        default=None,
        description="Optional relative bundle path (e.g. 'references/caveats.md' or 'scripts/check.R') for L3 read.",
    )


def validate_package_install_request(
    *,
    ecosystem: str,
    packages: list[str],
    source: str | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    """Validate package install specs against strict PEP 508 / CRAN-Bioconductor rules."""
    eco = str(ecosystem or "").strip().lower()
    if eco not in _PACKAGE_SOURCES_BY_ECOSYSTEM:
        raise ValueError("ecosystem must be 'python' or 'r'")
    if not isinstance(packages, list) or not packages:
        raise ValueError("packages must be a non-empty list")
    if len(packages) > _MAX_PACKAGE_INSTALL_COUNT:
        raise ValueError(f"packages cannot exceed {_MAX_PACKAGE_INSTALL_COUNT} items per request")
    pattern = _PYTHON_PACKAGE_SPEC_RE if eco == "python" else _R_PACKAGE_NAME_RE
    cleaned_packages: list[str] = []
    for item in packages:
        if not isinstance(item, str) or not pattern.fullmatch(item):
            raise ValueError(f"invalid {eco} package spec: {item!r}")
        cleaned_packages.append(item)
    cleaned_source: str | None = None
    if source is not None and source != "":
        normalized_source = str(source).strip().lower()
        allowed = _PACKAGE_SOURCES_BY_ECOSYSTEM[eco]
        if normalized_source not in allowed:
            raise ValueError(f"source for {eco} must be one of: {', '.join(sorted(allowed))}")
        cleaned_source = normalized_source
    cleaned_reason = str(reason).strip()[:1000] if isinstance(reason, str) and reason.strip() else None
    return {
        "ecosystem": eco,
        "packages": cleaned_packages,
        "source": cleaned_source,
        "reason": cleaned_reason,
    }


def _is_scientific_failure(stdout: str, stderr: str) -> bool:
    combined = f"{stderr}\n{stdout}" if stderr else stdout
    return any(marker in combined for marker in _SCIENTIFIC_FAILURE_MARKERS)


def _enforce_single_in_progress(steps: list[dict[str, str]], *, active_index: int | None = None) -> None:
    if active_index is not None:
        for i, step in enumerate(steps):
            if i != active_index and step.get("status") == "in_progress":
                step["status"] = "pending"
        return
    seen_active = False
    for step in steps:
        if step.get("status") == "in_progress":
            if seen_active:
                step["status"] = "pending"
            else:
                seen_active = True


def _build_native_stuck_directive(decision: Any) -> str | None:
    if decision.action == "none":
        return None
    if decision.action == "scientific_failure":
        return (
            "[SCIENTIFIC STRATEGY FAILURE: The data or study design violates fundamental statistical assumptions "
            "(e.g., no biological replicates, rank deficiency, singular design). Do not retry the same invalid "
            "parametric model; switch to descriptive/exploratory summaries and report the limitation plainly.]"
        )
    if decision.action == "self_heal":
        return (
            "[Self-Healing Guidance: Execution returned an error. Read the traceback carefully, diagnose the root "
            "cause (file schema, columns, index alignment, package API), fix the code, and call `execute_code` again.]"
        )
    if decision.action == "change_strategy":
        return (
            f"[Strategy Pivot Guidance: Repeated failures detected (consecutive={decision.consecutive_failures}, "
            f"same_error={decision.consecutive_same_error}). Stop repeating the same snippet; inspect the actual "
            "environment/schema or switch to an alternative library or method.]"
        )
    return (
        "[Wrap-Up Guidance: Multiple attempts hit an unresolvable technical or data constraint. Stop calling "
        "`execute_code` and deliver a clear final answer summarizing verified findings and objective limitations.]"
    )


@dataclass
class RunToolContext:
    """Per-run execution state shared by native structured tools."""

    session_id: str
    run_id: str
    workspace_path: str | None
    executor_client: Any | None
    executor_timeout_seconds: int
    env_id: str | None
    tenant_uid: int | None
    execution_mode: str
    plan_approval_gate: PlanApprovalGate
    cancel_event: threading.Event
    skill_view: RunSkillView
    provenance_tracker: RunProvenanceTracker | None
    emit_event: Callable[[dict[str, Any]], None]
    on_project_env_changed: Callable[[str | None], None] | None = None
    on_execution_dispatch: Callable[[], None] | None = None
    on_execution_cancel_meta: Callable[[dict[str, Any]], None] | None = None
    stuck_tracker: ExecutionStuckTracker = field(default_factory=ExecutionStuckTracker)
    execution_rounds: int = 0
    execution_blocked: bool = False
    plan_approved_in_run: bool = False
    terminate_run: bool = False
    plan_rejected: bool = False
    terminal_error: dict[str, Any] | None = None
    last_execution_ok: bool | None = None
    last_execution_outcome: ExecutionOutcome | None = None
    todo_steps: list[dict[str, str]] = field(default_factory=list)
    tool_call_count: int = 0
    active_tool_call_id: str | None = None
    pending_skill_reads: dict[str, dict[str, Any]] | None = None
    execute_tool_result_emitted: bool = False
    used_approval_ids: set[str] = field(default_factory=set)


def _normalize_step_status(value: Any) -> str:
    status = str(value or "pending")
    if status == "running":
        return "in_progress"
    if status == "error":
        return "failed"
    return status if status in _PLAN_STEP_STATUSES else "pending"


def _emit_uncertain_failure(
    ctx: RunToolContext,
    *,
    action_id: str,
    language: str,
    profile_id: str,
    reason: str = "transport_interrupted",
) -> str:
    ctx.execution_blocked = True
    ctx.last_execution_ok = False
    message = "Executor stream ended without a confirmed terminal result."
    ctx.emit_event(
        _error_payload(
            "executor_stream_incomplete",
            message,
            action_id=action_id,
            run_id=ctx.run_id,
            language=language,
            profile_id=profile_id,
            ok=False,
            execution_uncertain=True,
            reason=reason,
        )
    )
    ctx.terminate_run = True
    return f"ERROR: {message} The action was not retried."


def _executor_http_failure(ctx: RunToolContext, exc: HTTPError, action_id: str, language: str, profile_id: str) -> str:
    if exc.code not in _PRE_EXECUTION_HTTP_ERRORS:
        return _emit_uncertain_failure(ctx, action_id=action_id, language=language, profile_id=profile_id)
    message = f"Executor rejected the request with HTTP {exc.code}."
    ctx.last_execution_ok = False
    ctx.emit_event(
        _error_payload(
            "executor_execution_rejected",
            message,
            action_id=action_id,
            run_id=ctx.run_id,
            language=language,
            profile_id=profile_id,
            http_status=exc.code,
        )
    )
    return f"ERROR: {message}"


def _run_executor_code(ctx: RunToolContext, *, code: str, language: str) -> str:
    if ctx.cancel_event.is_set():
        raise RunCancelledSignal()
    if ctx.execution_mode == "plan" and not ctx.plan_approved_in_run and not is_readonly_inspection_code(code):
        return (
            "PLAN_MODE_GATE: Heavy computation, plotting, or writing deliverables is paused in plan mode until "
            "the user approves your plan. Call `enter_plan_mode` first with your inspected data facts and proposed "
            "steps; lightweight read-only inspection is allowed without approval."
        )
    if ctx.executor_client is None:
        return "ERROR: No executor service is configured for this runtime."
    if not ctx.workspace_path:
        ctx.emit_event(
            {
                "type": "trace",
                "content": "External executor skipped because no workspace path is configured.",
                "metadata": {"phase": "executor_skipped", "reason": "workspace_path_missing", "retryable": False},
            }
        )
        return "ERROR: No session workspace path is configured."

    profile_id = _EXECUTOR_PROFILES.get(language, language)
    action_id = f"action-{uuid4().hex}"
    ctx.execution_rounds += 1
    ctx.tool_call_count += 1

    if ctx.execution_blocked:
        message = "A previous executor action has no confirmed terminal result; no retry was started."
        ctx.emit_event(
            _error_payload(
                "executor_run_unresolved",
                message,
                action_id=action_id,
                run_id=ctx.run_id,
                language=language,
                profile_id=profile_id,
                execution_uncertain=True,
            )
        )
        ctx.terminate_run = True
        return f"ERROR: {message}"

    if ctx.on_execution_dispatch is not None:
        ctx.on_execution_dispatch()
    stream_execute = getattr(ctx.executor_client, "stream_execute", None)
    if not callable(stream_execute):
        return _run_sync_executor_code(ctx, code=code, language=language, profile_id=profile_id, action_id=action_id)

    stream_kwargs: dict[str, Any] = {
        "language": language,
        "profile_id": profile_id,
        "code": code,
        "workspace_path": ctx.workspace_path,
        "timeout_seconds": ctx.executor_timeout_seconds,
        "session_key": ctx.session_id,
        "run_id": ctx.run_id,
        "env_id": ctx.env_id,
    }
    if isinstance(ctx.tenant_uid, int) and not isinstance(ctx.tenant_uid, bool):
        try:
            params = inspect.signature(stream_execute).parameters
            if "tenant_uid" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
                stream_kwargs["tenant_uid"] = ctx.tenant_uid
        except (TypeError, ValueError):
            pass

    stdout_parts: list[str] = []
    stderr_parts: list[str] = []
    completion: dict[str, Any] | None = None
    received_event = False
    rejection: dict[str, Any] | None = None

    try:
        for raw in stream_execute(**stream_kwargs):
            raw_type, raw_metadata = _raw_event_identity(raw)
            if completion is not None or rejection is not None:
                return _emit_uncertain_failure(
                    ctx, action_id=action_id, language=language, profile_id=profile_id, reason="event_after_terminal"
                )
            rejected = raw_type == "error" and raw_metadata.get("error_code") == "executor_execution_rejected"
            if rejected and (
                received_event
                or raw_metadata.get("run_id") != ctx.run_id
                or raw_metadata.get("session_id") not in (None, ctx.session_id)
                or raw_metadata.get("unverified_run_id", False) is not False
                or execution_stop_uncertain(raw_metadata)
                or any(
                    raw_metadata[key] not in _PRE_EXECUTION_HTTP_ERRORS
                    for key in ("status_code", "http_status")
                    if key in raw_metadata
                )
            ):
                return _emit_uncertain_failure(
                    ctx, action_id=action_id, language=language, profile_id=profile_id, reason="invalid_rejection"
                )
            received_event = True
            if raw_type == "execution_completed" and (
                not valid_completion(raw_metadata, ctx.run_id)
                or raw_metadata.get("session_id") not in (None, ctx.session_id)
            ):
                return _emit_uncertain_failure(
                    ctx, action_id=action_id, language=language, profile_id=profile_id, reason="invalid_terminal"
                )
            payload = _normalize_event(
                raw,
                action_id=action_id,
                run_id=ctx.run_id,
                language=language,
                profile_id=profile_id,
            )
            if rejected:
                rejection = payload
                continue
            event_type = payload["type"]
            if event_type == "execution_completed":
                payload["metadata"]["ok"] = completion_succeeded(payload["metadata"])
            if event_type not in {
                "execution_started",
                "execution_stdout",
                "execution_stderr",
                "execution_completed",
                "error",
            }:
                continue
            ctx.emit_event(payload)
            content = str(payload.get("content") or "")
            metadata = payload["metadata"]
            if event_type == "execution_stdout":
                stdout_parts.append(content)
            elif event_type == "execution_stderr":
                stderr_parts.append(content)
            elif event_type == "execution_completed":
                completion = metadata
    except HTTPError as exc:
        if received_event:
            return _emit_uncertain_failure(ctx, action_id=action_id, language=language, profile_id=profile_id)
        return _executor_http_failure(ctx, exc, action_id, language, profile_id)
    except (HTTPException, EOFError, OSError, RuntimeError, ValueError):
        return _emit_uncertain_failure(ctx, action_id=action_id, language=language, profile_id=profile_id)

    if rejection is not None:
        ctx.last_execution_ok = False
        ctx.emit_event(rejection)
        return "ERROR: Executor rejected the request before execution started."
    if completion is None:
        return _emit_uncertain_failure(
            ctx,
            action_id=action_id,
            language=language,
            profile_id=profile_id,
            reason="missing_terminal",
        )

    if ctx.on_execution_cancel_meta is not None:
        ctx.on_execution_cancel_meta(completion)
    return _record_execution_result(ctx, code, completion, "".join(stdout_parts), "".join(stderr_parts))


def _record_execution_result(
    ctx: RunToolContext, code: str, completion: dict[str, Any], raw_stdout: str, raw_stderr: str
) -> str:
    ok = completion["ok"]
    # Keep the executor's exit code in evidence, but signal failure to the model and stuck tracker.
    exit_code = completion["exit_code"]
    if not ok and exit_code == 0:
        exit_code = 1
    ctx.last_execution_ok = ok
    ctx.last_execution_outcome = ExecutionOutcome(stdout=raw_stdout, stderr=raw_stderr, exit_code=exit_code)
    formatted = format_execution_output_for_context(
        stdout=raw_stdout,
        stderr=raw_stderr,
        exit_code=exit_code,
        workspace_path=ctx.workspace_path,
        step_index=ctx.execution_rounds,
        run_id=ctx.run_id,
    )
    tool_result_meta: dict[str, Any] = {
        **completion,
        "tool_name": "execute_code",
        "stderr": raw_stderr,
        "ok": ok,
    }
    if ctx.active_tool_call_id:
        tool_result_meta["tool_call_id"] = ctx.active_tool_call_id
    ctx.execute_tool_result_emitted = True
    ctx.emit_event(
        {
            "type": "tool_result",
            "content": raw_stdout if ok or raw_stdout else raw_stderr,
            "metadata": tool_result_meta,
        }
    )
    decision = ctx.stuck_tracker.record(
        code=code,
        stdout=raw_stdout,
        stderr=raw_stderr,
        exit_code=exit_code,
        is_scientific_failure=_is_scientific_failure(raw_stdout, raw_stderr),
    )
    directive = _build_native_stuck_directive(decision)
    if directive:
        formatted = f"{formatted}\n\n{directive}" if formatted else directive
    return formatted or "(no output)"


def _run_sync_executor_code(
    ctx: RunToolContext,
    *,
    code: str,
    language: str,
    profile_id: str,
    action_id: str,
) -> str:
    ctx.emit_event(
        {
            "type": "execution_started",
            "content": code,
            "metadata": {
                "action_id": action_id,
                "run_id": ctx.run_id,
                "language": language,
                "profile_id": profile_id,
                "workspace_path": ctx.workspace_path,
                "timeout_seconds": ctx.executor_timeout_seconds,
            },
        }
    )
    kwargs: dict[str, Any] = {
        "language": language,
        "profile_id": profile_id,
        "code": code,
        "workspace_path": ctx.workspace_path,
        "timeout_seconds": ctx.executor_timeout_seconds,
        "session_key": ctx.session_id,
        "run_id": ctx.run_id,
        "env_id": ctx.env_id,
        "tenant_uid": ctx.tenant_uid,
    }
    try:
        parameters = inspect.signature(ctx.executor_client.execute).parameters
        if not any(item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()):
            kwargs = {key: value for key, value in kwargs.items() if key in parameters}
    except (TypeError, ValueError):
        pass
    try:
        result = ctx.executor_client.execute(**kwargs)
    except HTTPError as exc:
        return _executor_http_failure(ctx, exc, action_id, language, profile_id)
    except (HTTPException, EOFError, OSError, RuntimeError, ValueError):
        return _emit_uncertain_failure(ctx, action_id=action_id, language=language, profile_id=profile_id)
    completed_metadata = {
        "action_id": action_id,
        "run_id": getattr(result, "run_id", ctx.run_id),
        "language": getattr(result, "language", language),
        "profile_id": getattr(result, "profile_id", None) or profile_id,
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "cancelled": getattr(result, "cancelled", False),
        "namespace_reset": bool(getattr(result, "namespace_reset", False)),
        "ok": getattr(result, "ok", True),
    }
    if (
        not valid_completion(completed_metadata, ctx.run_id)
        or getattr(result, "session_id", None) not in (None, ctx.session_id)
        or getattr(result, "unverified_run_id", False)
    ):
        return _emit_uncertain_failure(
            ctx, action_id=action_id, language=language, profile_id=profile_id, reason="invalid_terminal"
        )
    completed_metadata["ok"] = completion_succeeded(completed_metadata)
    raw_stdout = str(getattr(result, "stdout", "") or "")
    raw_stderr = str(getattr(result, "stderr", "") or "")
    if raw_stdout:
        ctx.emit_event(
            {
                "type": "execution_stdout",
                "content": raw_stdout,
                "metadata": {
                    "action_id": action_id,
                    "run_id": ctx.run_id,
                    "language": completed_metadata["language"],
                    "profile_id": completed_metadata["profile_id"],
                },
            }
        )
    if raw_stderr:
        ctx.emit_event(
            {
                "type": "execution_stderr",
                "content": raw_stderr,
                "metadata": {
                    "action_id": action_id,
                    "run_id": ctx.run_id,
                    "language": completed_metadata["language"],
                    "profile_id": completed_metadata["profile_id"],
                },
            }
        )
    if ctx.on_execution_cancel_meta is not None:
        ctx.on_execution_cancel_meta(completed_metadata)
    ctx.emit_event({"type": "execution_completed", "metadata": completed_metadata})
    return _record_execution_result(ctx, code, completed_metadata, raw_stdout, raw_stderr)


def _run_install_packages(ctx: RunToolContext, *, approval_id: str, package_request: dict[str, Any]) -> str:
    eco = str(package_request["ecosystem"])
    packages = list(package_request["packages"])
    source = package_request.get("source")
    env_id = package_request.get("env_id") or ctx.env_id
    ctx.emit_event(
        {
            "type": "trace",
            "content": f"Installing {eco} package(s): {', '.join(packages)}.",
            "metadata": {
                "phase": "package_install_started",
                "approval_id": approval_id,
                "ecosystem": eco,
                "packages": packages,
                "env_id": env_id,
            },
        }
    )
    started = time.monotonic()
    install_fn = getattr(ctx.executor_client, "install_project_packages", None) if ctx.executor_client else None
    stderr_text = ""
    if not env_id:
        ok = False
        installed: list[Any] = []
        error_msg: str | None = "No project environment ID (env_id) is bound to this session."
        duration = round(time.monotonic() - started, 3)
        detail_text = error_msg
    elif not callable(install_fn):
        ok = False
        installed = []
        error_msg = "Executor client does not support install_project_packages."
        duration = round(time.monotonic() - started, 3)
        detail_text = error_msg
    else:
        try:
            install_kwargs: dict[str, Any] = {
                "ecosystem": eco,
                "packages": packages,
                "source": source,
            }
            if isinstance(ctx.tenant_uid, int) and not isinstance(ctx.tenant_uid, bool):
                try:
                    params = inspect.signature(install_fn).parameters
                    if "tenant_uid" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
                        install_kwargs["tenant_uid"] = ctx.tenant_uid
                except (TypeError, ValueError):
                    pass
            report = install_fn(env_id, **install_kwargs)
            if isinstance(report, dict):
                ok = report.get("ok") is True
                raw_installed = report.get("installed")
                installed = list(raw_installed) if isinstance(raw_installed, list) else (list(packages) if ok else [])
                stderr_text = str(report.get("stderr") or "")
                raw_error = report.get("error")
                error_msg = str(raw_error) if raw_error else None
                raw_duration = report.get("duration_seconds")
                if (
                    isinstance(raw_duration, (int, float))
                    and not isinstance(raw_duration, bool)
                    and math.isfinite(raw_duration)
                    and raw_duration >= 0
                ):
                    duration = round(float(raw_duration), 3)
                else:
                    duration = round(time.monotonic() - started, 3)
                if not ok and not error_msg:
                    error_msg = stderr_text.strip()[:400] or "Package installation failed."
                detail_text = json.dumps(report, ensure_ascii=False)
            else:
                ok = False
                installed = []
                error_msg = "Executor returned an unexpected install response."
                duration = round(time.monotonic() - started, 3)
                detail_text = error_msg
        except HTTPError as exc:
            ok = False
            installed = []
            duration = round(time.monotonic() - started, 3)
            raw_body = ""
            try:
                raw_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                raw_body = ""
            detail = raw_body.strip()[:400]
            try:
                parsed = json.loads(raw_body) if raw_body else {}
                if isinstance(parsed, dict):
                    err_obj = parsed.get("error")
                    detail = str(
                        parsed.get("detail") or (err_obj.get("message") if isinstance(err_obj, dict) else "") or detail
                    )[:400]
            except (ValueError, AttributeError):
                pass
            error_msg = f"HTTP {exc.code}: {detail}" if detail else f"HTTP {exc.code}"
            detail_text = error_msg
        except Exception as exc:
            ok = False
            installed = []
            error_msg = str(exc)[:400] or type(exc).__name__
            duration = round(time.monotonic() - started, 3)
            detail_text = f"ERROR: Package installation failed: {error_msg}"

    if ok and ctx.on_project_env_changed is not None:
        try:
            ctx.on_project_env_changed(env_id)
        except Exception:
            pass

    ctx.emit_event(
        {
            "type": "trace",
            "content": (
                f"Installed {eco} package(s): {', '.join(packages)}."
                if ok
                else f"Failed to install {eco} package(s): {', '.join(packages)}."
            ),
            "metadata": {
                "phase": "package_install_completed",
                "approval_id": approval_id,
                "ecosystem": eco,
                "packages": packages,
                "env_id": env_id,
                "ok": ok,
                "installed": installed,
                "duration_seconds": duration,
                "error": error_msg,
            },
        }
    )
    if ok:
        return f"PACKAGE_INSTALL_SUCCEEDED ({eco}): {', '.join(packages)}. Detail: {detail_text}"
    stderr_excerpt = (
        f"\nStderr:\n{stderr_text.strip()[:1200]}"
        if stderr_text.strip() and stderr_text.strip() != (error_msg or "").strip()
        else ""
    )
    return f"PACKAGE_INSTALL_FAILED ({eco}): {', '.join(packages)}. Error: {error_msg or detail_text}{stderr_excerpt}"


def _await_hitl_approval(
    ctx: RunToolContext,
    *,
    approval_id: str,
    approval_kind: Literal["plan", "package_install"],
    summary: str,
    steps: list[dict[str, Any]],
    plan_id: str | None = None,
    inspected_context: dict[str, Any] | None = None,
    package_request: dict[str, Any] | None = None,
) -> str:
    ctx.plan_approval_gate.open(approval_id)
    evt = make_enter_plan_mode_event(
        summary=summary,
        steps=steps,
        approval_id=approval_id,
        plan_id=plan_id,
        inspected_context=inspected_context,
        execution_mode=ctx.execution_mode,
        approval_kind=approval_kind,
        package_request=package_request,
        session_id=ctx.session_id,
        run_id=ctx.run_id,
    )
    ctx.emit_event(evt.to_dict())
    decision = ctx.plan_approval_gate.wait(
        approval_id,
        timeout_seconds=resolve_plan_approval_timeout_seconds(),
        cancel_event=ctx.cancel_event,
    )
    if decision.action == "cancel":
        raise RunCancelledSignal()
    if decision.action == "release":
        ctx.terminate_run = True
        return "RELEASED: The control plane owns the pending approval."
    if decision.action == "timeout":
        err = {
            "type": "error",
            "content": "Plan approval timed out.",
            "metadata": {
                "error_code": "plan_approval_timeout",
                "approval_id": approval_id,
                "retryable": False,
            },
        }
        ctx.terminal_error = err
        ctx.terminate_run = True
        ctx.emit_event(err)
        return "APPROVAL_TIMEOUT: Plan approval timed out."
    if decision.action == "reject":
        ctx.plan_rejected = True
        ctx.terminate_run = True
        meta: dict[str, Any] = {
            "phase": "plan_rejected_terminated",
            "approval_id": approval_id,
            "action": "reject",
            "approval_kind": approval_kind,
        }
        if decision.feedback:
            meta["feedback"] = decision.feedback
        content = (
            (decision.feedback or "Package installation rejected by user.")
            if approval_kind == "package_install"
            else "Plan rejected by user; execution stopped."
        )
        ctx.emit_event({"type": "trace", "content": content, "metadata": meta})
        return f"REJECTED: {content}"

    if approval_kind == "package_install" and decision.action == "approve" and package_request is not None:
        return _run_install_packages(ctx, approval_id=approval_id, package_request=package_request)

    if approval_kind == "plan":
        ctx.plan_approved_in_run = True
    resumed_meta: dict[str, Any] = {
        "phase": "plan_resumed",
        "approval_id": approval_id,
        "action": decision.action,
        "approval_kind": approval_kind,
    }
    if decision.feedback:
        resumed_meta["feedback"] = decision.feedback
    ctx.emit_event(
        {
            "type": "trace",
            "content": (
                "Plan modified by user; resuming execution with feedback."
                if decision.action == "edit_and_resume"
                else "Plan approved; resuming execution."
            ),
            "metadata": resumed_meta,
        }
    )
    return approval_tool_result(decision.action, decision.feedback, approval_kind=approval_kind)


def approval_tool_result(action: str, feedback: str | None, *, approval_kind: str) -> str:
    """Use the same tool receipt for live decisions and recovered plan approvals."""
    if action == "edit_and_resume":
        extra = " Do not install unapproved packages." if approval_kind == "package_install" else ""
        return f"USER_EDIT_AND_RESUME:{extra} Feedback: {feedback or '(none)'}. Adjust your approach and continue."
    if action != "approve" or approval_kind != "plan":
        raise ValueError("Expected an approved plan or a user edit.")
    return "PLAN_APPROVED: Proceed directly with executing the approved plan without re-asking for approval."


def build_core_tools(ctx: RunToolContext) -> list[StructuredTool]:
    """Construct the 7 native structured core tools bound to a run context."""

    def execute_code(code: str, language: Literal["python", "r", "bash"] = "python") -> str:
        return _run_executor_code(ctx, code=code, language=language)

    def todo_write(
        mode: Literal["create", "update_step"],
        steps: list[TodoStepInput] | None = None,
        step_num: int | None = None,
        status: Literal["pending", "in_progress", "completed", "failed"] | None = None,
        description: str | None = None,
        error: str | None = None,
    ) -> str:
        warning: str | None = None
        if mode == "create":
            if not steps:
                return "ERROR: `steps` is required when mode='create'."
            normalized_steps = [
                {
                    "title": " ".join(s.title.split())[:240],
                    "status": _normalize_step_status(s.status),
                    **({"description": s.description} if s.description else {}),
                }
                for s in steps
            ]
            _enforce_single_in_progress(normalized_steps)
            ctx.todo_steps = [dict(s) for s in normalized_steps]
            payload: dict[str, Any] = {"mode": "create", "steps": normalized_steps}
        else:
            if step_num is None or status is None:
                return "ERROR: `step_num` and `status` are required when mode='update_step'."
            norm_status = _normalize_step_status(status)
            idx = step_num - 1
            if 0 <= idx < len(ctx.todo_steps):
                ctx.todo_steps[idx]["status"] = norm_status
                if norm_status == "in_progress":
                    _enforce_single_in_progress(ctx.todo_steps, active_index=idx)
            else:
                warning = f"step_num {step_num} is outside the current checklist ({len(ctx.todo_steps)} steps)"
            payload = {"mode": "update_step", "step_num": step_num, "status": norm_status}
            if description:
                payload["description"] = description
            if error:
                payload["error"] = error
        evt = make_todo_write_event(payload, session_id=ctx.session_id, run_id=ctx.run_id)
        ctx.emit_event(evt.to_dict())
        response: dict[str, Any] = {"ok": True, "todo_count": len(ctx.todo_steps), "payload": payload}
        if warning:
            response["warning"] = warning
        return json.dumps(response, ensure_ascii=False)

    def enter_plan_mode(
        summary: str,
        steps: list[TodoStepInput] | None = None,
        approval_id: str | None = None,
        plan_id: str | None = None,
        inspected_context: dict[str, Any] | None = None,
    ) -> str:
        raw_id = (approval_id or "").strip()
        resolved_id = f"{raw_id}-{uuid4().hex[:8]}" if raw_id else f"approval-{uuid4().hex[:12]}"
        ctx.used_approval_ids.add(resolved_id)
        step_dicts = [
            {
                "title": " ".join(s.title.split())[:240],
                "status": _normalize_step_status(s.status),
                **({"description": s.description} if s.description else {}),
            }
            for s in (steps or [])
        ]
        return _await_hitl_approval(
            ctx,
            approval_id=resolved_id,
            approval_kind="plan",
            summary=summary,
            steps=step_dicts,
            plan_id=plan_id,
            inspected_context=inspected_context,
        )

    def exit_plan_mode(approval_id: str) -> str:
        evt = make_exit_plan_mode_event(approval_id, session_id=ctx.session_id, run_id=ctx.run_id)
        ctx.emit_event(evt.to_dict())
        return json.dumps({"ok": True, "approval_id": approval_id}, ensure_ascii=False)

    def request_package_install(
        ecosystem: Literal["python", "r"],
        packages: list[str],
        reason: str | None = None,
        source: Literal["pypi", "cran", "bioconductor"] | None = None,
    ) -> str:
        try:
            pkg_req = validate_package_install_request(
                ecosystem=ecosystem,
                packages=packages,
                source=source,
                reason=reason,
            )
        except ValueError as exc:
            return f"ERROR: Invalid package install request: {exc}"
        if not ctx.env_id:
            return "ERROR: No project environment ID (env_id) is bound to this session; cannot install packages."
        install_fn = getattr(ctx.executor_client, "install_project_packages", None) if ctx.executor_client else None
        if not callable(install_fn):
            return "ERROR: Executor client does not support install_project_packages."
        pkg_req["env_id"] = ctx.env_id
        resolved_id = f"pkg-{uuid4().hex[:12]}"
        ctx.used_approval_ids.add(resolved_id)
        summary = f"Install {pkg_req['ecosystem']} package(s): {', '.join(pkg_req['packages'])}" + (
            f" — {pkg_req['reason']}" if pkg_req.get("reason") else ""
        )
        return _await_hitl_approval(
            ctx,
            approval_id=resolved_id,
            approval_kind="package_install",
            summary=summary,
            steps=[
                {
                    "title": f"Install {pkg_req['ecosystem']} packages: {', '.join(pkg_req['packages'])}",
                    "status": "pending",
                }
            ],
            package_request=pkg_req,
        )

    def search_skills(query: str = "", category: str | None = None, limit: int = 8) -> str:
        matches = ctx.skill_view.search(query, category=category, limit=limit)
        if ctx.provenance_tracker is not None:
            ctx.provenance_tracker.record_skill_matches(matches, ctx.active_tool_call_id)
        if not matches:
            return json.dumps({"matches": [], "note": "No matching skills found."}, ensure_ascii=False)
        return json.dumps({"matches": matches}, ensure_ascii=False, indent=2)

    def read_skill(skill_id: str, resource_path: str | None = None) -> str:
        text, provenance_doc = ctx.skill_view.read(skill_id, resource_path=resource_path)
        if provenance_doc is not None and ctx.provenance_tracker is not None:
            if ctx.active_tool_call_id:
                provenance_doc["tool_call_id"] = ctx.active_tool_call_id
                if ctx.pending_skill_reads is not None:
                    # The graph can compact several parallel results before their first model turn.
                    ctx.pending_skill_reads[ctx.active_tool_call_id] = provenance_doc
                    return text
            ctx.provenance_tracker.record_loaded_skills(
                [provenance_doc],
                ctx.skill_view.documents,
                ctx.skill_view.know_how_dir,
            )
        return text

    return [
        StructuredTool.from_function(
            func=execute_code,
            name="execute_code",
            description=(
                "Execute Python, R, or Bash in the isolated container. Each call starts in this run's writable "
                "working directory. Save results and scripts here using relative paths so they can be archived. "
                "Run a Bash analysis separately from output checks to record its own exit status."
            ),
            args_schema=ExecuteCodeInput,
        ),
        StructuredTool.from_function(
            func=todo_write,
            name="todo_write",
            description="Create or update the structured UI task checklist for the current turn.",
            args_schema=TodoWriteInput,
        ),
        StructuredTool.from_function(
            func=enter_plan_mode,
            name="enter_plan_mode",
            description="Submit an analysis plan and pause for human approval (approve, edit_and_resume, or reject).",
            args_schema=EnterPlanModeInput,
        ),
        StructuredTool.from_function(
            func=exit_plan_mode,
            name="exit_plan_mode",
            description="Explicitly close an active plan-mode approval identifier.",
            args_schema=ExitPlanModeInput,
        ),
        StructuredTool.from_function(
            func=request_package_install,
            name="request_package_install",
            description="Request human approval to install missing Python/R packages in the project environment.",
            args_schema=RequestPackageInstallInput,
        ),
        StructuredTool.from_function(
            func=search_skills,
            name="search_skills",
            description="Search the read-only skill library (L1 index) by keyword, method, or category.",
            args_schema=SearchSkillsInput,
        ),
        StructuredTool.from_function(
            func=read_skill,
            name="read_skill",
            description="Load a skill's full SKILL.md workflow (L2) or a bundled scripts/references/assets file (L3).",
            args_schema=ReadSkillInput,
        ),
    ]
