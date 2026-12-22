"""Context budget, execution log sanitization, observation pruning, and stuck-loop tracking for A1."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

DEFAULT_MAX_GENERATE_CALLS = 50

SUCCESS_STDOUT_HEAD_CHARS = 3500
SUCCESS_STDOUT_TAIL_CHARS = 3500
SUCCESS_STDERR_TAIL_CHARS = 1000

ERROR_STDERR_HEAD_CHARS = 1500
ERROR_STDERR_TAIL_CHARS = 4000
ERROR_STDOUT_TAIL_CHARS = 2000
ERROR_COMBINED_HEAD_CHARS = 1500
ERROR_COMBINED_TAIL_CHARS = 5000

MAX_SINGLE_LINE_CHARS = 1200
SINGLE_LINE_HEAD_CHARS = 600
SINGLE_LINE_TAIL_CHARS = 400

HISTORICAL_OBSERVATION_KEEP_RECENT = 3
HISTORICAL_OBSERVATION_MAX_CHARS = 1200
HISTORICAL_OBSERVATION_HEAD_CHARS = 450
HISTORICAL_OBSERVATION_TAIL_CHARS = 550

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_PYTHON_EXCEPTION_LINE_RE = re.compile(r"(?m)^(?:[a-zA-Z_][\w.]*\.)?[A-Z][a-zA-Z0-9_]*(?:Error|Exception):")
_R_ERROR_LINE_RE = re.compile(r"(?m)^Error(?:\s+in\s+[^:\n]+)?:\s")
_SHELL_ERROR_LINE_RE = re.compile(
    r"(?m)^(?:bash|sh|zsh):\s+.*:(?:\s+command not found|\s+No such file or directory|\s+syntax error|\s+Permission denied)"
)
_WARNING_LINE_RE = re.compile(r"(?:Warning|WARNING|warning:)")
_WARNING_NORMALIZE_RE = re.compile(r"0x[0-9a-fA-F]+|\d+(?:\.\d+)?|'[^']*'|\"[^\"]*\"")
_OBSERVATION_BLOCK_RE = re.compile(r"(<observation>)(.*)(</observation>)", re.DOTALL)
_LOG_POINTER_RE = re.compile(r"\[Full (?:execution|error) log saved to ([^\];]+);[^\]]*\]")
_SAFE_RUN_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_VOLATILE_SIG_RE = re.compile(r"0x[0-9a-fA-F]+|line \d+|\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}\S*")
_TOOL_FAILURE_DICT_RE = re.compile(r"""['"]success['"]\s*:\s*(?:False|false)\b""")
_TOOL_ERROR_KEY_RE = re.compile(r"""['"]error['"]\s*:\s*['"]([^'"]+)['"]""")

StuckAction = Literal["none", "scientific_failure", "self_heal", "change_strategy", "wrap_up"]


@dataclass(frozen=True, slots=True)
class ExecutionOutcome:
    """Raw structured execution result before context-budget formatting."""

    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0


@dataclass(frozen=True, slots=True)
class StuckDecision:
    """Directive decision emitted by ExecutionStuckTracker after an execution step."""

    action: StuckAction
    is_error: bool
    reason: str | None = None
    error_signature: str | None = None
    consecutive_failures: int = 0
    consecutive_same_error: int = 0
    consecutive_same_code: int = 0


def resolve_max_generate_calls(default: int = DEFAULT_MAX_GENERATE_CALLS) -> int:
    """Read BIOMNI_MAX_GENERATE_CALLS with a positive integer fallback."""
    raw = os.getenv("BIOMNI_MAX_GENERATE_CALLS", "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 1 else default


def compute_recursion_limit(max_generate_calls: int) -> int:
    """Ensure LangGraph recursion_limit never trips before max_generate_calls."""
    safe_calls = max(1, int(max_generate_calls))
    return max(50, safe_calls * 2 + 10)


def has_execution_error_marker(stdout: str, stderr: str = "", exit_code: int = 0) -> bool:
    """Detect whether an execution output represents a runtime or tool failure."""
    if exit_code != 0:
        return True
    combined = f"{stderr}\n{stdout}" if stderr else stdout
    if not combined:
        return False
    if "Traceback (most recent call last):" in combined:
        return True
    if "Execution halted" in combined:
        return True
    if "Command timed out" in combined or "Execution timed out" in combined:
        return True
    if _PYTHON_EXCEPTION_LINE_RE.search(combined):
        return True
    if _R_ERROR_LINE_RE.search(combined):
        return True
    if _SHELL_ERROR_LINE_RE.search(combined):
        return True
    if _TOOL_FAILURE_DICT_RE.search(combined) and _TOOL_ERROR_KEY_RE.search(combined):
        return True
    return False


def extract_error_signature(stdout: str, stderr: str = "", exit_code: int = 0) -> str | None:
    """Extract a normalized signature for the primary error in execution output."""
    for source in (stderr, stdout):
        if not source:
            continue
        lines = [line.strip() for line in source.splitlines() if line.strip()]
        for line in reversed(lines):
            if (
                _PYTHON_EXCEPTION_LINE_RE.search(line)
                or _R_ERROR_LINE_RE.search(line)
                or _SHELL_ERROR_LINE_RE.search(line)
                or "Execution halted" in line
                or "timed out" in line.lower()
            ):
                normalized = _VOLATILE_SIG_RE.sub("<N>", line)
                normalized = " ".join(normalized.split()).lower()
                return normalized[:160]
    combined = f"{stderr}\n{stdout}" if stderr else stdout
    if _TOOL_FAILURE_DICT_RE.search(combined):
        error_match = _TOOL_ERROR_KEY_RE.search(combined)
        if error_match:
            normalized = _VOLATILE_SIG_RE.sub("<N>", error_match.group(1))
            normalized = " ".join(normalized.split()).lower()
            return f"tool_error:{normalized}"[:160]
    if exit_code != 0:
        return f"exit_code:{exit_code}"
    return None


def normalize_code_hash(code: str) -> str:
    """Hash executable code ignoring comments and whitespace formatting."""
    significant_lines: list[str] = []
    for raw_line in code.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        significant_lines.append(" ".join(stripped.split()))
    normalized = "\n".join(significant_lines) if significant_lines else " ".join(code.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _truncate_single_line(line: str) -> str:
    if len(line) <= MAX_SINGLE_LINE_CHARS:
        return line
    omitted = len(line) - SINGLE_LINE_HEAD_CHARS - SINGLE_LINE_TAIL_CHARS
    return (
        f"{line[:SINGLE_LINE_HEAD_CHARS]}"
        f" ... [line truncated, {omitted} chars omitted] ... "
        f"{line[-SINGLE_LINE_TAIL_CHARS:]}"
    )


def _collapse_repeated_blocks(lines: list[str]) -> list[str]:
    """Collapse consecutive duplicate 1-line/2-line blocks and repeated warning spam."""
    if not lines:
        return []
    out: list[str] = []
    idx = 0
    total = len(lines)
    while idx < total:
        # 1. Check consecutive identical 2-line pairs (e.g., Python warning header + source line)
        if idx + 3 < total and lines[idx] == lines[idx + 2] and lines[idx + 1] == lines[idx + 3]:
            pair_a, pair_b = lines[idx], lines[idx + 1]
            repeats = 1
            cursor = idx + 2
            while cursor + 1 < total and lines[cursor] == pair_a and lines[cursor + 1] == pair_b:
                repeats += 1
                cursor += 2
            out.append(pair_a)
            out.append(pair_b)
            if repeats > 1:
                out.append(f"... [repeated {repeats - 1} more times]")
            idx = cursor
            continue

        # 2. Check consecutive identical single lines
        line = lines[idx]
        cursor = idx + 1
        while cursor < total and lines[cursor] == line:
            cursor += 1
        same_count = cursor - idx
        if same_count >= 3:
            out.append(line)
            out.append(f"... [repeated {same_count - 1} more times]")
            idx = cursor
            continue

        # 3. Check consecutive similar warning lines (varying only by sample ID / number / path)
        if _WARNING_LINE_RE.search(line):
            sig = _WARNING_NORMALIZE_RE.sub("<X>", line)
            w_cursor = idx + 1
            while w_cursor < total and _WARNING_LINE_RE.search(lines[w_cursor]):
                if _WARNING_NORMALIZE_RE.sub("<X>", lines[w_cursor]) != sig:
                    break
                w_cursor += 1
            warn_count = w_cursor - idx
            if warn_count >= 3:
                out.append(line)
                out.append(f"... [omitted {warn_count - 1} similar warning lines]")
                idx = w_cursor
                continue

        out.append(line)
        idx += 1
    return out


def sanitize_execution_log(text: str) -> str:
    """Strip ANSI codes, collapse carriage-return progress bars, long lines, and warning spam."""
    if not text:
        return ""
    cleaned = _ANSI_ESCAPE_RE.sub("", text)
    cleaned = cleaned.replace("\r\n", "\n")

    processed_lines: list[str] = []
    for raw_line in cleaned.split("\n"):
        if "\r" in raw_line:
            segments = [seg for seg in raw_line.split("\r") if seg.strip()]
            raw_line = segments[-1] if segments else ""
        processed_lines.append(_truncate_single_line(raw_line))

    collapsed = _collapse_repeated_blocks(processed_lines)
    return "\n".join(collapsed)


def _snap_head_cut(text: str, limit: int) -> int:
    window_start = max(0, limit - 160)
    newline_pos = text.rfind("\n", window_start, limit)
    return newline_pos if newline_pos > window_start else limit


def _snap_tail_cut(text: str, start: int) -> int:
    window_end = min(len(text), start + 160)
    newline_pos = text.find("\n", start, window_end)
    return newline_pos + 1 if newline_pos != -1 else start


def truncate_head_tail(text: str, *, head_chars: int, tail_chars: int) -> tuple[str, bool]:
    """Keep head + tail (or tail-only when head_chars == 0), preserving error tracebacks at the end."""
    if not text:
        return "", False
    max_total = head_chars + tail_chars
    if len(text) <= max_total:
        return text, False

    if head_chars <= 0:
        tail_start = _snap_tail_cut(text, max(0, len(text) - tail_chars))
        omitted = tail_start
        return f"... [truncated {omitted} leading chars] ...\n{text[tail_start:]}", True

    if tail_chars <= 0:
        head_end = _snap_head_cut(text, head_chars)
        omitted = len(text) - head_end
        return f"{text[:head_end]}\n... [truncated {omitted} trailing chars] ...", True

    head_end = _snap_head_cut(text, head_chars)
    tail_start = _snap_tail_cut(text, max(head_end, len(text) - tail_chars))
    omitted = max(0, tail_start - head_end)
    if omitted <= 0:
        return text, False
    return f"{text[:head_end]}\n... [truncated {omitted} chars] ...\n{text[tail_start:]}", True


def _offload_raw_log(
    *,
    workspace_path: str | None,
    step_index: int,
    run_id: str | None,
    stdout: str,
    stderr: str,
    exit_code: int,
) -> str | None:
    if not workspace_path:
        return None
    try:
        workspace = Path(workspace_path)
        if not workspace.is_dir():
            return None
        logs_dir = workspace / ".scratch" / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        safe_step = max(1, int(step_index))
        prefix = ""
        if run_id:
            cleaned_run = _SAFE_RUN_ID_RE.sub("-", run_id.strip()).strip("-")
            if cleaned_run:
                prefix = f"{cleaned_run[:24]}-"
        filename = f"{prefix}step-{safe_step:02d}.log"
        target = logs_dir / filename
        sections = [f"=== EXIT CODE: {exit_code} ==="]
        if stdout:
            sections.append(f"=== STDOUT ===\n{stdout}")
        if stderr:
            sections.append(f"=== STDERR ===\n{stderr}")
        target.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
        return f".scratch/logs/{filename}"
    except OSError:
        return None


def format_execution_output_for_context(
    *,
    stdout: str = "",
    stderr: str = "",
    exit_code: int = 0,
    workspace_path: str | None = None,
    step_index: int = 1,
    run_id: str | None = None,
) -> str:
    """Format execution stdout/stderr for LLM context with denoising, Head+Tail budgeting, and disk offload."""
    raw_stdout = stdout or ""
    raw_stderr = stderr or ""
    is_failure = has_execution_error_marker(raw_stdout, raw_stderr, exit_code)

    clean_stdout = sanitize_execution_log(raw_stdout)
    clean_stderr = sanitize_execution_log(raw_stderr)
    truncated = False

    if is_failure:
        if clean_stderr.strip():
            stderr_part, stderr_cut = truncate_head_tail(
                clean_stderr.strip(),
                head_chars=ERROR_STDERR_HEAD_CHARS,
                tail_chars=ERROR_STDERR_TAIL_CHARS,
            )
            truncated = truncated or stderr_cut
            parts: list[str] = []
            if clean_stdout.strip():
                stdout_part, stdout_cut = truncate_head_tail(
                    clean_stdout.strip(),
                    head_chars=0,
                    tail_chars=ERROR_STDOUT_TAIL_CHARS,
                )
                truncated = truncated or stdout_cut
                parts.append(f"[stdout (tail)]\n{stdout_part}")
            header = f"[stderr (exit_code={exit_code})]" if exit_code != 0 else "[stderr]"
            parts.append(f"{header}\n{stderr_part}")
            formatted = "\n\n".join(parts)
        elif clean_stdout.strip():
            formatted, stdout_cut = truncate_head_tail(
                clean_stdout,
                head_chars=ERROR_COMBINED_HEAD_CHARS,
                tail_chars=ERROR_COMBINED_TAIL_CHARS,
            )
            truncated = truncated or stdout_cut
        else:
            formatted = f"Execution failed with exit code {exit_code}."
    else:
        stdout_part, stdout_cut = truncate_head_tail(
            clean_stdout,
            head_chars=SUCCESS_STDOUT_HEAD_CHARS,
            tail_chars=SUCCESS_STDOUT_TAIL_CHARS,
        )
        truncated = truncated or stdout_cut
        if clean_stderr.strip():
            stderr_part, stderr_cut = truncate_head_tail(
                clean_stderr.strip(),
                head_chars=0,
                tail_chars=SUCCESS_STDERR_TAIL_CHARS,
            )
            truncated = truncated or stderr_cut
            if stdout_part.strip():
                formatted = f"{stdout_part.rstrip()}\n\n[stderr]\n{stderr_part}"
            else:
                formatted = f"[stderr]\n{stderr_part}"
        else:
            formatted = stdout_part

    if truncated:
        log_path = _offload_raw_log(
            workspace_path=workspace_path,
            step_index=step_index,
            run_id=run_id,
            stdout=raw_stdout,
            stderr=raw_stderr,
            exit_code=exit_code,
        )
        if log_path:
            kind = "error" if is_failure else "execution"
            formatted = f"{formatted}\n[Full {kind} log saved to {log_path}; inspect specific lines only if needed.]"

    return formatted


def _compact_observation_body(body: str, *, max_chars: int) -> str:
    if len(body) <= max_chars:
        return body

    pointer_match = _LOG_POINTER_RE.search(body)
    pointer_line = pointer_match.group(0) if pointer_match else None

    stripped_body = body.replace(pointer_line, "").strip() if pointer_line else body.strip()
    head_end = _snap_head_cut(stripped_body, HISTORICAL_OBSERVATION_HEAD_CHARS)
    tail_start = _snap_tail_cut(stripped_body, max(head_end, len(stripped_body) - HISTORICAL_OBSERVATION_TAIL_CHARS))
    omitted = max(0, tail_start - head_end)
    if omitted <= 0:
        return body

    compacted = (
        f"{stripped_body[:head_end]}\n"
        f"... [earlier observation compacted: {omitted} chars omitted] ...\n"
        f"{stripped_body[tail_start:]}"
    )
    if pointer_line:
        compacted = f"{compacted}\n{pointer_line}"
    return compacted


def prune_historical_observations(
    messages: list[Any],
    *,
    keep_recent: int = HISTORICAL_OBSERVATION_KEEP_RECENT,
    max_chars: int = HISTORICAL_OBSERVATION_MAX_CHARS,
) -> list[Any]:
    """Return a shallow copy of messages with older long <observation> blocks compacted for LLM input."""
    observation_indices: list[int] = []
    for idx, msg in enumerate(messages):
        content = getattr(msg, "content", None)
        if isinstance(content, str) and "<observation>" in content and "</observation>" in content:
            observation_indices.append(idx)

    if len(observation_indices) <= keep_recent:
        return list(messages)

    prune_set = set(observation_indices[:-keep_recent] if keep_recent > 0 else observation_indices)
    pruned_messages: list[Any] = []
    for idx, msg in enumerate(messages):
        if idx not in prune_set:
            pruned_messages.append(msg)
            continue
        content = getattr(msg, "content", "")
        match = _OBSERVATION_BLOCK_RE.search(content)
        if not match:
            pruned_messages.append(msg)
            continue
        body = match.group(2)
        if len(body) <= max_chars:
            pruned_messages.append(msg)
            continue
        compacted_body = _compact_observation_body(body, max_chars=max_chars)
        new_content = f"{content[: match.start(2)]}{compacted_body}{content[match.end(2) :]}"
        pruned_messages.append(type(msg)(content=new_content))
    return pruned_messages


_CONTINUATION_HINT = (
    "[Execution output above. Continue executing the next <execute> step until all requested analyses and "
    "files are verified; emit <solution> only when the task is complete or genuinely blocked.]"
)


def prepare_messages_for_llm(
    messages: list[Any],
    *,
    keep_recent: int = HISTORICAL_OBSERVATION_KEEP_RECENT,
    max_chars: int = HISTORICAL_OBSERVATION_MAX_CHARS,
    include_continuation_hint: bool = False,
) -> list[Any]:
    """Compact older observations and convert AI observation wrappers to user messages for LLM calls."""
    # Lazy import keeps this module usable in the isolated executor container without langchain_core.
    from langchain_core.messages import AIMessage, HumanMessage

    pruned = prune_historical_observations(messages, keep_recent=keep_recent, max_chars=max_chars)
    prepared: list[Any] = []
    for msg in pruned:
        content = getattr(msg, "content", None)
        is_ai = isinstance(msg, AIMessage) or getattr(msg, "type", None) == "ai"
        if is_ai and isinstance(content, str) and "<observation>" in content and "</observation>" in content:
            prepared.append(HumanMessage(content=content))
        else:
            prepared.append(msg)
    if include_continuation_hint and prepared:
        last_msg = prepared[-1]
        last_content = getattr(last_msg, "content", None)
        if (
            isinstance(last_msg, HumanMessage)
            and isinstance(last_content, str)
            and "<observation>" in last_content
            and "</observation>" in last_content
        ):
            prepared[-1] = HumanMessage(content=f"{last_content}\n\n{_CONTINUATION_HINT}")
    return prepared


class ExecutionStuckTracker:
    """Detect repeated execution failures or identical code loops and escalate guidance gracefully."""

    def __init__(self) -> None:
        self.consecutive_failures: int = 0
        self.consecutive_same_error: int = 0
        self.last_error_signature: str | None = None
        self.consecutive_same_code: int = 0
        self.last_code_hash: str | None = None
        self.force_wrap_up: bool = False
        self.wrap_up_reason: str | None = None

    def record(
        self,
        *,
        code: str,
        stdout: str = "",
        stderr: str = "",
        exit_code: int = 0,
        is_scientific_failure: bool = False,
    ) -> StuckDecision:
        code_hash = normalize_code_hash(code)
        if code_hash == self.last_code_hash:
            self.consecutive_same_code += 1
        else:
            self.consecutive_same_code = 1
            self.last_code_hash = code_hash

        is_error = has_execution_error_marker(stdout, stderr, exit_code)
        if not is_error:
            self.consecutive_failures = 0
            self.consecutive_same_error = 0
            self.last_error_signature = None
            if self.consecutive_same_code >= 4:
                self.force_wrap_up = True
                self.wrap_up_reason = "repeated_identical_code"
                return StuckDecision(
                    action="wrap_up",
                    is_error=False,
                    reason=self.wrap_up_reason,
                    consecutive_same_code=self.consecutive_same_code,
                )
            if self.consecutive_same_code >= 3:
                return StuckDecision(
                    action="change_strategy",
                    is_error=False,
                    reason="repeated_identical_code",
                    consecutive_same_code=self.consecutive_same_code,
                )
            return StuckDecision(
                action="none",
                is_error=False,
                consecutive_same_code=self.consecutive_same_code,
            )

        self.consecutive_failures += 1
        signature = extract_error_signature(stdout, stderr, exit_code)
        if signature and signature == self.last_error_signature:
            self.consecutive_same_error += 1
        else:
            self.consecutive_same_error = 1
            self.last_error_signature = signature

        if is_scientific_failure:
            return StuckDecision(
                action="scientific_failure",
                is_error=True,
                reason="scientific_failure",
                error_signature=signature,
                consecutive_failures=self.consecutive_failures,
                consecutive_same_error=self.consecutive_same_error,
                consecutive_same_code=self.consecutive_same_code,
            )

        if self.consecutive_failures >= 5 or self.consecutive_same_error >= 4 or self.consecutive_same_code >= 3:
            if self.consecutive_same_code >= 3:
                reason = "repeated_identical_failing_code"
            elif self.consecutive_same_error >= 4:
                reason = "repeated_same_error"
            else:
                reason = "consecutive_execution_failures"
            self.force_wrap_up = True
            self.wrap_up_reason = reason
            return StuckDecision(
                action="wrap_up",
                is_error=True,
                reason=reason,
                error_signature=signature,
                consecutive_failures=self.consecutive_failures,
                consecutive_same_error=self.consecutive_same_error,
                consecutive_same_code=self.consecutive_same_code,
            )

        if self.consecutive_failures >= 3 or self.consecutive_same_error >= 2 or self.consecutive_same_code >= 2:
            if self.consecutive_same_code >= 2:
                reason = "repeated_identical_failing_code"
            elif self.consecutive_same_error >= 2:
                reason = "repeated_same_error"
            else:
                reason = "consecutive_execution_failures"
            return StuckDecision(
                action="change_strategy",
                is_error=True,
                reason=reason,
                error_signature=signature,
                consecutive_failures=self.consecutive_failures,
                consecutive_same_error=self.consecutive_same_error,
                consecutive_same_code=self.consecutive_same_code,
            )

        return StuckDecision(
            action="self_heal",
            is_error=True,
            reason="initial_execution_error",
            error_signature=signature,
            consecutive_failures=self.consecutive_failures,
            consecutive_same_error=self.consecutive_same_error,
            consecutive_same_code=self.consecutive_same_code,
        )


def build_execution_feedback_directive(decision: StuckDecision) -> str | None:
    """Return the contextual directive appended to an observation based on stuck tracking."""
    if decision.action == "none":
        return None
    if decision.action == "scientific_failure":
        return (
            "[SCIENTIFIC STRATEGY FAILURE DETECTED: The data or study design violates fundamental statistical "
            "assumptions (e.g. lack of biological replication n < 2, rank deficiency, singular design matrix, or "
            "invalid negative counts).\n"
            "Per v2.0 Scientific Governance policy:\n"
            "1. DO NOT retry fitting the same invalid parametric model!\n"
            "2. Switch to exploratory/descriptive analysis (appropriate descriptive QC and effect summaries without "
            "unsupported inferential statistics).\n"
            "3. In your final report, clearly state this scientific limitation to the researcher and explain why "
            "formal confirmatory hypothesis testing requires biological replication.]"
        )
    if decision.action == "self_heal":
        return (
            "[Self-Healing Directive: Execution encountered an implementation error. "
            "Analyze the traceback above, locate and fix the root cause (inspect actual array dimensions, verify "
            "input index alignment and column names), and emit a revised <execute> block to rerun. DO NOT emit a "
            "final solution until execution succeeds.]"
        )
    if decision.action == "change_strategy":
        return (
            "[Strategy Pivot Directive: The previous approach has repeated the same failure or code pattern "
            f"(consecutive failures={decision.consecutive_failures}, repeated error={decision.consecutive_same_error}). "
            "STOP repeating the same snippet or API call. Inspect the actual schema, environment, installed packages, "
            "or file structure first, or switch to an alternative library/endpoint/method. If the underlying data, "
            "endpoint, or package is genuinely unavailable, conclude cleanly with verified findings and explain the "
            "objective constraint in <solution>.]"
        )
    return (
        "[Graceful Conclusion Directive: Multiple attempts hit an unresolvable technical or data constraint. "
        "STOP emitting further <execute> blocks. Synthesize all verified results and workspace files already produced "
        "into a clear, researcher-facing final report inside <solution>...</solution>, plainly explaining any "
        "objective data, API, or environment constraints without exposing raw internal retry mechanics.]"
    )


def build_budget_wrap_up_directive(*, is_final_turn: bool, stuck_reason: str | None = None) -> str:
    """Build system-prompt guidance to conclude cleanly before exhausting the turn budget."""
    if stuck_reason:
        return (
            "[FINAL TURN — CONCLUDE GRACEFULLY]: Repeated execution attempts encountered an unresolvable constraint. "
            "Do NOT emit another <execute> block. Produce a complete, researcher-facing final report inside "
            "<solution>...</solution> summarizing all verified computational findings and generated files, and clearly "
            "stating any objective data, API, or environment limitations."
        )
    if is_final_turn:
        return (
            "[FINAL TURN — CONCLUDE NOW]: This is the final generation turn available for this run. "
            "Do NOT emit another <execute> block. Synthesize all verified findings and generated workspace files "
            "into a clear, well-structured final report inside <solution>...</solution>. If any secondary step "
            "remained unfinished, note it calmly as a scope boundary in scientific terms."
        )
    return (
        "[APPROACHING TURN BUDGET]: Only one generation turn remains after this one. "
        "Finish any essential final check concisely or deliver your complete verified report in <solution>...</solution>."
    )


_NO_EXECUTION_CUES = (
    "不运行代码",
    "不要执行代码",
    "不执行新",
    "不要执行",
    "不跑代码",
    "仅讨论",
    "只讨论",
    "do not execute",
    "don't execute",
    "no execution",
    "do not run",
    "don't run",
    "only discuss",
)
_PREMATURE_PLAN_PREFIXES = (
    "我会先",
    "我将先",
    "我将首先",
    "首先我将",
    "接下来我会",
    "接下来我将",
    "下面我会",
    "下面我将",
    "我先",
    "i will first",
    "i'll first",
    "first, i will",
    "let me first",
)
_SOLUTION_BODY_RE = re.compile(r"<solution>(.*?)</solution>", re.DOTALL | re.IGNORECASE)


def is_premature_plan_solution(message: str, *, user_task: str = "") -> bool:
    """Return True when <solution> merely announces an unexecuted opening plan on a runnable task."""
    lowered_task = user_task.lower()
    if any(cue in lowered_task for cue in _NO_EXECUTION_CUES):
        return False
    if "<execute>" in message.lower():
        return False
    match = _SOLUTION_BODY_RE.search(message)
    if not match:
        return False
    body = re.sub(r"^[\s\-*#]+", "", match.group(1)).strip().lower()
    if not body:
        return False
    if body.startswith(_PREMATURE_PLAN_PREFIXES):
        return True
    if "1. [ ]" in body and "[✓]" not in body and "[x]" not in body:
        return True
    return False
