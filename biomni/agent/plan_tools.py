"""Structured plan-tool contract shared by A1 and Fusion adapters."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_TOOL_CALL_OPEN_RE = re.compile(r"<tool_call>", re.IGNORECASE)
_TOOL_CALL_CLOSE_RE = re.compile(r"</tool_call>", re.IGNORECASE)
_ACTION_OPEN_RE = re.compile(r"<(?:execute|solution)>", re.IGNORECASE)
_PLAN_TOOL_NAMES = {"todowrite", "enterplanmode", "planmode", "exitplanmode", "requestpackageinstall"}
_PLAN_STEP_STATUSES = {"pending", "in_progress", "completed", "failed"}
_PACKAGE_ECOSYSTEMS = {"python", "r"}
_PACKAGE_SOURCES_BY_ECOSYSTEM = {
    "python": {"pypi"},
    "r": {"cran", "bioconductor"},
}
_MAX_PACKAGE_INSTALL_COUNT = 20
_PYTHON_PACKAGE_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}"
    r"(\[[A-Za-z0-9._,-]{1,64}\])?"
    r"(([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40}(,([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40})*)?$"
)
_R_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.]{0,99}$")
_JSON_DECODER = json.JSONDecoder()


@dataclass(frozen=True, slots=True)
class PlanToolCall:
    """A parsed structured plan/control-plane tool call."""

    name: str
    arguments: dict[str, Any]
    payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class _PlanToolSpan:
    call: PlanToolCall
    start: int
    end: int


PLAN_TOOL_CONTRACT = """
STRUCTURED PLAN TOOL EVENTS (Fusion UI state)
=============================================
When a task needs an explicit checklist, approval gate, or plan-state update,
emit a JSON tool call envelope instead of prose-only plan text:

<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":[{"title":"Inspect inputs","status":"pending"}]}}</tool_call>
<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":1,"status":"completed"}}</tool_call>
<tool_call>{"name":"EnterPlanMode","arguments":{"summary":"Review before running destructive or expensive analysis.","approval_id":"stable-approval-id","steps":[{"title":"Run differential expression","status":"pending"}]}}</tool_call>
<tool_call>{"name":"ExitPlanMode","arguments":{"approval_id":"stable-approval-id"}}</tool_call>
<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"python","packages":["pkg"],"reason":"Needed for ...","source":"pypi"}}</tool_call>

Use these structured plan tools only for UI/control-plane state. They are not
Python, R, or Bash code and must not be wrapped in <execute>. Continue to use
<execute>...</execute> for environment execution and use
<solution>...</solution> only for the final user-facing answer.

Do NOT run `pip install`, `uv pip install`, `conda install`, or
`install.packages()` / `BiocManager::install()` inside `<execute>`. Instead,
when a required Python or R package is missing, emit
`<tool_call>{"name":"RequestPackageInstall","arguments":{"ecosystem":"python","packages":["pkg"],"reason":"...","source":"pypi"}}</tool_call>`
by itself (or with `"ecosystem":"r"` and `"source":"cran"` or
`"bioconductor"`) to ask the user for approval.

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
    return [span.call for span in _scan_plan_tool_spans(text)]


def remove_plan_tool_calls(text: str) -> str:
    """Remove plan-tool envelopes while preserving executable/final answer text."""
    if not text:
        return text
    spans = _scan_plan_tool_spans(text)
    if not spans:
        return text.strip()
    chunks: list[str] = []
    cursor = 0
    for span in spans:
        chunks.append(text[cursor : span.start])
        cursor = span.end
    chunks.append(text[cursor:])
    return "".join(chunks).strip()


def _scan_plan_tool_spans(text: str) -> list[_PlanToolSpan]:
    """Decode exact raw JSON or marked plan JSON before the first action."""
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return []
        call = _plan_tool_call_from_payload(parsed)
        if call is None:
            return []
        start = len(text) - len(text.lstrip())
        return [_PlanToolSpan(call=call, start=start, end=start + len(stripped))]

    spans: list[_PlanToolSpan] = []
    cursor = 0
    while True:
        marker = _TOOL_CALL_OPEN_RE.search(text, cursor)
        action = _ACTION_OPEN_RE.search(text, cursor)
        if action is not None and (marker is None or action.start() < marker.start()):
            break
        if marker is None:
            break

        json_start = marker.end()
        while json_start < len(text) and text[json_start].isspace():
            json_start += 1
        try:
            parsed, json_end = _JSON_DECODER.raw_decode(text, json_start)
        except json.JSONDecodeError:
            break

        span_end = json_end
        close_start = json_end
        while close_start < len(text) and text[close_start].isspace():
            close_start += 1
        close = _TOOL_CALL_CLOSE_RE.match(text, close_start)
        if close is not None:
            span_end = close.end()

        call = _plan_tool_call_from_payload(parsed)
        if call is not None:
            spans.append(_PlanToolSpan(call=call, start=marker.start(), end=span_end))
        cursor = span_end
    return spans


def _plan_tool_call_from_payload(parsed: Any) -> PlanToolCall | None:
    if not isinstance(parsed, dict):
        return None
    name = str(parsed.get("name") or parsed.get("tool_name") or parsed.get("tool") or parsed.get("type") or "")
    normalized_name = name.replace("_", "").replace("-", "").lower()
    if normalized_name not in _PLAN_TOOL_NAMES:
        return None
    arguments = parsed.get("arguments") if isinstance(parsed.get("arguments"), dict) else parsed.get("args")
    if not isinstance(arguments, dict):
        arguments = parsed.get("metadata") if isinstance(parsed.get("metadata"), dict) else parsed
    return PlanToolCall(name=name, arguments=dict(arguments), payload=parsed)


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


def parse_package_install_request(call: PlanToolCall) -> dict[str, Any]:
    """Validate and normalize a ``RequestPackageInstall`` control-plane call."""
    args = call.arguments
    if not isinstance(args, dict):
        raise ValueError("arguments must be a JSON object")
    ecosystem = str(args.get("ecosystem") or "").strip().lower()
    if ecosystem not in _PACKAGE_ECOSYSTEMS:
        raise ValueError("ecosystem must be 'python' or 'r'")
    raw_packages = args.get("packages")
    if not isinstance(raw_packages, list) or not raw_packages:
        raise ValueError("packages must be a non-empty list")
    if len(raw_packages) > _MAX_PACKAGE_INSTALL_COUNT:
        raise ValueError(f"packages cannot exceed {_MAX_PACKAGE_INSTALL_COUNT} items per request")
    pattern = _PYTHON_PACKAGE_SPEC_RE if ecosystem == "python" else _R_PACKAGE_NAME_RE
    packages: list[str] = []
    for item in raw_packages:
        if not isinstance(item, str) or not pattern.fullmatch(item):
            raise ValueError(f"invalid {ecosystem} package spec: {item!r}")
        packages.append(item)
    raw_source = args.get("source")
    source: str | None = None
    if raw_source is not None and raw_source != "":
        if not isinstance(raw_source, str):
            raise ValueError("source must be a string when provided")
        normalized_source = raw_source.strip().lower()
        allowed_sources = _PACKAGE_SOURCES_BY_ECOSYSTEM[ecosystem]
        if normalized_source not in allowed_sources:
            allowed_label = ", ".join(sorted(allowed_sources))
            raise ValueError(f"source for {ecosystem} must be one of: {allowed_label}")
        source = normalized_source
    raw_reason = args.get("reason")
    reason = str(raw_reason).strip()[:1000] if isinstance(raw_reason, str) and raw_reason.strip() else None
    return {
        "ecosystem": ecosystem,
        "packages": packages,
        "source": source,
        "reason": reason,
    }


def is_plan_tool_call(text: str) -> bool:
    """Return True when text contains a recognized plan/control-plane tool call."""
    return extract_plan_tool_call(text) is not None
