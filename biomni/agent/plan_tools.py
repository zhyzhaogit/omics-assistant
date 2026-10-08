"""Structured plan-tool contract shared by A1 and Fusion adapters."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_TOOL_CALL_TAG_RE = re.compile(r"<tool_call>(.*?)</tool_call>", re.IGNORECASE | re.DOTALL)
_PLAN_TOOL_NAMES = {"todowrite", "enterplanmode", "planmode", "exitplanmode"}
_PLAN_STEP_STATUSES = {"pending", "in_progress", "completed", "failed"}


@dataclass(frozen=True, slots=True)
class PlanToolCall:
    """A parsed structured plan/control-plane tool call."""

    name: str
    arguments: dict[str, Any]
    payload: dict[str, Any]


PLAN_TOOL_CONTRACT = """
STRUCTURED PLAN TOOL EVENTS (Fusion UI state)
=============================================
When a task needs an explicit checklist, approval gate, or plan-state update,
emit a JSON tool call envelope instead of prose-only plan text:

<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"Inspect inputs","status":"pending"}]}}</tool_call>
<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":1,"status":"completed"}}</tool_call>
<tool_call>{"name":"EnterPlanMode","arguments":{"summary":"Review before running destructive or expensive analysis.","approval_id":"stable-approval-id","steps":[{"title":"Run differential expression","status":"pending"}]}}</tool_call>
<tool_call>{"name":"ExitPlanMode","arguments":{"approval_id":"stable-approval-id"}}</tool_call>

Use these structured plan tools only for UI/control-plane state. They are not
Python, R, or Bash code and must not be wrapped in <execute>. Continue to use
<execute>...</execute> for environment execution and use
<solution>...</solution> only for the final user-facing answer.

If the user explicitly asks for a checklist, to-do list, task status updates,
or step-by-step UI progress, you must emit TodoWrite events; do not rely on a
prose-only checklist because the Fusion UI cannot update its task panel from
plain text. You may prepend one or more <tool_call>...</tool_call> TodoWrite
events before the required <execute>...</execute> or <solution>...</solution>
action. A response may use <tool_call>...</tool_call> by itself only when it is
solely updating plan-control events / control-plane state.

Create the checklist once for the current user turn, then use update_step to
advance or revise it. A later user turn may create a new checklist; the Fusion
UI keeps earlier-turn items as history instead of replacing them.
"""


def format_plan_tool_contract() -> str:
    """Return the plan-tool contract text for prompt injection."""
    return PLAN_TOOL_CONTRACT.strip()


def extract_plan_tool_call(text: str) -> PlanToolCall | None:
    """Parse a structured plan-tool JSON envelope from model text.

    Only known plan/control-plane tools are accepted. Executor/code tools and
    legacy ``<execute>`` payloads deliberately return ``None``.
    """
    if not text:
        return None
    calls = extract_plan_tool_calls(text)
    return calls[0] if calls else None


def extract_plan_tool_calls(text: str) -> list[PlanToolCall]:
    """Parse all recognized structured plan-tool envelopes from model text."""
    if not text:
        return []
    candidates = [match.strip() for match in _TOOL_CALL_TAG_RE.findall(text)]
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        candidates.append(stripped)

    calls: list[PlanToolCall] = []
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        name = str(parsed.get("name") or parsed.get("tool_name") or parsed.get("tool") or parsed.get("type") or "")
        normalized_name = name.replace("_", "").replace("-", "").lower()
        if normalized_name not in _PLAN_TOOL_NAMES:
            continue
        arguments = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else parsed.get("args")
        if not isinstance(arguments, dict):
            arguments = parsed.get("metadata") if isinstance(parsed.get("metadata"), dict) else parsed
        calls.append(PlanToolCall(name=name, arguments=dict(arguments), payload=parsed))
    return calls


def remove_plan_tool_calls(text: str) -> str:
    """Remove plan-tool envelopes while preserving executable/final answer text."""
    if not text:
        return text

    def _replace(match: re.Match[str]) -> str:
        candidate = match.group(1).strip()
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            return match.group(0)
        if not isinstance(parsed, dict):
            return match.group(0)
        name = str(parsed.get("name") or parsed.get("tool_name") or parsed.get("tool") or parsed.get("type") or "")
        normalized_name = name.replace("_", "").replace("-", "").lower()
        return "" if normalized_name in _PLAN_TOOL_NAMES else match.group(0)

    return _TOOL_CALL_TAG_RE.sub(_replace, text).strip()


def reduce_todo_plan_state(current_steps: list[dict[str, str]], text: str) -> list[dict[str, str]]:
    """Apply model-owned TodoWrite calls from normalized text to run-local state.

    Callers must pass the normalized A1 response, not the raw provider response,
    so actions discarded by the one-execute-per-turn boundary never become
    phantom plan progress.
    """
    steps = [dict(step) for step in current_steps]
    for plan_call in extract_plan_tool_calls(text):
        normalized_name = plan_call.name.replace("_", "").replace("-", "").lower()
        if normalized_name != "todowrite":
            continue
        arguments = plan_call.arguments
        payload = arguments.get("payload") if isinstance(arguments.get("payload"), dict) else arguments
        mode = payload.get("mode")
        if mode == "create":
            raw_steps = payload.get("steps")
            if not isinstance(raw_steps, list):
                continue
            steps = []
            for index, raw_step in enumerate(raw_steps, start=1):
                if not isinstance(raw_step, dict):
                    continue
                title = str(raw_step.get("title") or raw_step.get("description") or f"Step {index}")
                steps.append(
                    {
                        "title": " ".join(title.split())[:240],
                        "status": _normalize_plan_step_status(raw_step.get("status")),
                    }
                )
            continue
        if mode != "update_step":
            continue
        try:
            index = int(payload.get("step_num")) - 1
        except (TypeError, ValueError):
            continue
        if index < 0 or index >= len(steps):
            continue
        steps[index]["status"] = _normalize_plan_step_status(payload.get("status"))
    return steps


def format_todo_plan_state_reminder(steps: list[dict[str, str]]) -> str:
    """Render a short finalization reminder for the current normalized plan."""
    rendered_steps = "\n".join(
        f"- step {index}: {_normalize_plan_step_status(step.get('status'))} - {step.get('title') or f'Step {index}'}"
        for index, step in enumerate(steps, start=1)
    )
    plan_reminder = ""
    if rendered_steps:
        plan_reminder = (
            "CURRENT NORMALIZED TODO STATE\n"
            f"{rendered_steps}\n"
            "Before <solution>, reconcile this exact current plan by prepending TodoWrite update_step calls only "
            "for steps whose completion is supported by a real <observation>. Leave unsupported steps unchanged; "
            "never infer completion from a successful run or from planned work. Prepend any progress updates before "
            "<execute> or <solution>; content after </execute> is discarded.\n"
        )
    return plan_reminder + (
        "For the final answer, source precise numerical values from real observations or result files, round "
        "consistently, and do not retype guesses or claim verification that was not performed. This reminder "
        "does not itself validate narrative numbers. When reviewing or reporting probabilities, p-values, "
        "adjusted p-values, or other tiny nonzero values, retain scientific notation and do not round tiny "
        "nonzero values to zero in observations. If an observed display is zero, obtain an unrounded source "
        "before claiming actual zero or numerical underflow."
    )


def _normalize_plan_step_status(value: Any) -> str:
    status = str(value or "pending")
    if status == "running":
        return "in_progress"
    if status == "error":
        return "failed"
    return status if status in _PLAN_STEP_STATUSES else "pending"


def is_plan_tool_call(text: str) -> bool:
    """Return True when text contains a recognized plan/control-plane tool call."""
    return extract_plan_tool_call(text) is not None
