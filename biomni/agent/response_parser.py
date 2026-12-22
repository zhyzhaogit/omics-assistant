"""A1 response-routing helpers.

This module is intentionally small: it preserves the legacy A1 ReAct tag
contract while making the routing decision testable outside the LangGraph
``generate`` closure.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from biomni.agent.plan_tools import is_plan_tool_call

A1NextStep = Literal["execute", "generate", "await_approval", "end"]

_THINK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)
_EXECUTE_RE = re.compile(r"<execute>(.*?)</execute>", re.DOTALL | re.IGNORECASE)
_SOLUTION_RE = re.compile(r"<solution>(.*?)</solution>", re.DOTALL | re.IGNORECASE)
_TOOL_CALL_ENVELOPE_RE = re.compile(r"<tool_call>.*?</tool_call>", re.DOTALL | re.IGNORECASE)
_CODE_BLOCK_RE = re.compile(r"```(?P<language>python|bash|sh|r)?\s*(?P<code>.*?)```", re.DOTALL | re.IGNORECASE)

A1_FORMAT_RETRY_INSTRUCTION = (
    "Each response must include thinking process followed by either <execute> or <solution> tag. "
    "But there are no tags in the current response. Please follow the instruction, fix and regenerate "
    "the response again."
)
A1_REPEATED_PARSING_ERROR_MESSAGE = (
    "Execution terminated due to repeated parsing errors. Please check your input and try again."
)
A1_EXECUTION_NEVER_HAPPENED_MESSAGE = (
    "Execution terminated without any code execution. The attached files were never read, so no "
    "analysis results can be reported. Please retry the request."
)


def determine_a1_next_step(message: str) -> A1NextStep | None:
    """Return A1's next graph edge for a normalized model response."""
    # Execute wins over solution when explicit code tags exist: a response carrying
    # both tags is malformed, and silently dropping the code in favour of the solution
    # claim produced "results" that were never computed.
    if _EXECUTE_RE.search(message):
        return "execute"
    if _SOLUTION_RE.search(message):
        return "end"
    if _CODE_BLOCK_RE.search(message):
        return "execute"
    if is_plan_tool_call(message):
        return "end"
    if _THINK_RE.search(message):
        return "generate"
    return None


def normalize_markdown_code_block_to_execute(message: str) -> str:
    """Wrap markdown code blocks in ``<execute>`` when no XML action tag exists."""
    if _SOLUTION_RE.search(message) or _EXECUTE_RE.search(message):
        return message
    if not _CODE_BLOCK_RE.search(message):
        return message

    def _replace(match: re.Match[str]) -> str:
        language = (match.group("language") or "").lower()
        code = match.group("code").strip()
        if language == "r" and not code.startswith(("#!R", "# R code", "# R script")):
            code = "#!R\n" + code
        elif language in {"bash", "sh"} and not code.startswith(("#!BASH", "# Bash script", "#!CLI")):
            code = "#!BASH\n" + code
        return f"<execute>{code}</execute>"

    return _CODE_BLOCK_RE.sub(_replace, message, count=1)


def normalize_a1_model_response_content(content: Any) -> str:
    """Normalize provider response content into A1's legacy XML action contract."""
    if isinstance(content, Sequence) and not isinstance(content, str):
        text_parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type in ("text", "output_text", "redacted_text"):
                part = block.get("text") or block.get("content") or ""
                if isinstance(part, str):
                    text_parts.append(part)
        message = "".join(text_parts)
    else:
        message = str(content)

    if "<execute>" in message and "</execute>" not in message:
        message += "</execute>"
    if "<solution>" in message and "</solution>" not in message:
        last_solution_pos = message.rfind("<solution>")
        last_solution_close_pos = message.rfind("</solution>")
        if last_solution_close_pos < last_solution_pos:
            message += "</solution>"
    if "<think>" in message and "</think>" not in message:
        message += "</think>"
    normalized = normalize_markdown_code_block_to_execute(message)
    if _EXECUTE_RE.search(normalized) and _SOLUTION_RE.search(normalized):
        normalized = _SOLUTION_RE.sub("", normalized).strip()
    first_execute = _EXECUTE_RE.search(normalized)
    if first_execute:
        # One model turn may request only one environment interaction. Keeping
        # later blocks in graph state makes the model believe unexecuted code
        # ran after A1 executes only the first block.
        normalized = normalized[: first_execute.end()].strip()
    else:
        for solution in _SOLUTION_RE.finditer(normalized):
            # An inline tag mention in explanatory prose is not an action
            # opener; preserve existing recovery of a later standalone tag.
            if normalized[: solution.start()].rsplit("\n", 1)[-1].strip():
                continue
            restart = solution.group(1).lower().find("<solution>")
            if restart >= 0:
                # A nested opening is a restarted draft, not a second completed
                # answer. Match the streaming boundary and discard that draft.
                normalized = normalized[: solution.start()] + f"<solution>{solution.group(1)[:restart]}</solution>"
                break
    return normalized


def recover_a1_action_from_reasoning(reasoning: str) -> str | None:
    """Extract clean <tool_call>/<execute> or <solution> from reasoning text when content lacks an action."""
    if not reasoning or not reasoning.strip():
        return None
    normalized = normalize_a1_model_response_content(reasoning)
    exec_match = _EXECUTE_RE.search(normalized)
    if exec_match is not None:
        tool_calls = _TOOL_CALL_ENVELOPE_RE.findall(normalized[: exec_match.start()])
        parts = [call.strip() for call in tool_calls if call.strip()]
        parts.append(exec_match.group(0).strip())
        return "\n".join(parts)
    sol_match = _SOLUTION_RE.search(normalized)
    if sol_match is not None:
        return sol_match.group(0).strip()
    return None


def is_a1_format_retry_message(message: Any) -> bool:
    """Return True when a message is part of A1's missing-action-tag retry loop."""
    content = getattr(message, "content", message)
    if not isinstance(content, str):
        return False
    return (
        "Each response must include thinking process" in content and "there are no tags" in content.lower()
    ) or "There are no tags" in content


def count_a1_format_retry_messages(messages: Sequence[Any]) -> int:
    """Count prior missing-action-tag retry messages without depending on LangChain classes."""
    return sum(1 for message in messages if is_a1_format_retry_message(message))


def choose_a1_missing_action_tag_recovery() -> tuple[A1NextStep, str]:
    """Return the next graph step and feedback for a missing A1 action tag.

    Format slips always route back to generation with feedback; the
    generate-node call cap (MAX_GENERATE_CALLS) is the termination guard.
    Ending the run on the second slip discarded minutes of productive tool
    work whenever a model echoed executor observations instead of tags.
    """
    return "generate", A1_FORMAT_RETRY_INSTRUCTION


def route_a1_next_step(state: Mapping[str, Any]) -> Literal["execute", "generate", "await_approval", "end"]:
    """Route the main A1 generate node to execute, regenerate, await_approval, or end."""
    next_step = state.get("next_step")
    if next_step in {"execute", "generate", "await_approval", "end"}:
        return next_step  # type: ignore[return-value]
    raise ValueError(f"Unexpected next_step: {next_step}")


def route_a1_approval_next_step(state: Mapping[str, Any]) -> Literal["execute", "generate", "end"]:
    """Route the A1 plan-approval checkpoint node after human decision or cancellation."""
    next_step = state.get("next_step")
    if next_step in {"execute", "generate", "end"}:
        return next_step  # type: ignore[return-value]
    raise ValueError(f"Unexpected next_step: {next_step}")


def route_a1_self_critic_next_step(state: Mapping[str, Any]) -> Literal["generate", "end"]:
    """Route the self-critic node to another generation round or END."""
    next_step = state.get("next_step")
    if next_step in {"generate", "end"}:
        return next_step  # type: ignore[return-value]
    raise ValueError(f"Unexpected next_step: {next_step}")


def extract_a1_stream_chunk_text(data: Any) -> str:
    """Extract text from LangGraph message-token stream chunks."""
    token = data[0] if isinstance(data, tuple) and data else data
    content = getattr(token, "content", token)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                part = block.get("text") or block.get("content") or ""
                if isinstance(part, str):
                    text_parts.append(part)
        return "".join(text_parts)
    return str(content or "")


def consume_a1_solution_stream_delta(chunk: str, state: dict[str, Any]) -> str:
    """Consume a streamed chunk and return visible text inside the first solution tag."""
    if not chunk or state.get("closed") or state.get("aborted"):
        return ""
    state["buffer"] = str(state.get("buffer", "")) + chunk
    open_tag = "<solution>"
    close_tag = "</solution>"

    lower_buf = state["buffer"].lower()
    if "<execute" in lower_buf or "<tool_call" in lower_buf:
        state["inside"] = False
        state["closed"] = True
        state["aborted"] = True
        state["buffer"] = ""
        return ""

    if not state.get("inside"):
        open_index = state["buffer"].lower().find(open_tag)
        if open_index < 0:
            keep = len(open_tag) - 1
            discarded = state["buffer"][:-keep]
            if "\n" in discarded:
                state["line_has_text"] = bool(discarded.rsplit("\n", 1)[-1].strip())
            elif discarded.strip():
                state["line_has_text"] = True
            state["buffer"] = state["buffer"][-keep:]
            return ""
        state["inside"] = True
        prefix = state["buffer"][:open_index]
        state["standalone_open"] = not (
            prefix.rsplit("\n", 1)[-1].strip() or ("\n" not in prefix and state.get("line_has_text"))
        )
        state["buffer"] = state["buffer"][open_index + len(open_tag) :]

    lower_buf = state["buffer"].lower()
    if "<execute" in lower_buf or "<tool_call" in lower_buf:
        state["inside"] = False
        state["closed"] = True
        state["aborted"] = True
        state["buffer"] = ""
        return ""

    end_tags = (close_tag, open_tag) if state.get("standalone_open") else (close_tag,)
    boundaries = [index for tag in end_tags if (index := lower_buf.find(tag)) >= 0]
    close_index = min(boundaries) if boundaries else -1
    if close_index >= 0:
        visible = state["buffer"][:close_index]
        state["closed"] = True
        state["buffer"] = ""
        return visible

    keep = len(close_tag) - 1
    if len(state["buffer"]) <= keep:
        return ""
    visible = state["buffer"][:-keep]
    state["buffer"] = state["buffer"][-keep:]
    return visible


def flush_a1_solution_stream_delta(state: dict[str, Any]) -> str:
    """Flush remaining visible solution content when a graph-step value arrives."""
    if not state.get("inside") or state.get("closed") or state.get("aborted"):
        return ""
    buffer = str(state.get("buffer", ""))
    lower_buf = buffer.lower()
    if "<execute" in lower_buf or "<tool_call" in lower_buf:
        state["buffer"] = ""
        return ""
    visible = buffer
    state["buffer"] = ""
    return visible


def extract_last_a1_xml_tag(content: Any, tag: str) -> str | None:
    """Extract the last complete or open legacy A1 XML tag value."""
    if not isinstance(content, str):
        return None
    start_token = f"<{tag}>"
    end_token = f"</{tag}>"
    start = content.rfind(start_token)
    if start == -1:
        return None
    value_start = start + len(start_token)
    end = content.find(end_token, value_start)
    if end == -1:
        return content[value_start:].strip()
    return content[value_start:end].strip()
