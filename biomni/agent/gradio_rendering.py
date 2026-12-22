"""Helpers for legacy Gradio rendering in Biomni A1."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from biomni.agent.response_parser import extract_last_a1_xml_tag, is_a1_format_retry_message

SUPPORTED_OBSERVATION_FILE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".pdf")
EXECUTOR_WORKING_CONTENT = "Executor is working on it 👉"
_OBSERVATION_FILE_RE = re.compile(r"(\S+?(?:\.png|\.jpg|\.jpeg|\.gif|\.bmp|\.webp|\.pdf))", re.IGNORECASE)


def extract_observation_file_paths(observation: str) -> list[str]:
    """Extract candidate image/PDF paths from an A1 observation for Gradio preview."""
    if not isinstance(observation, str) or not any(
        ext in observation.lower() for ext in SUPPORTED_OBSERVATION_FILE_EXTENSIONS
    ):
        return []

    candidates: list[str] = []
    for match in _OBSERVATION_FILE_RE.findall(observation):
        if match.startswith(("Warning:", "Error:", "'", ".")):
            continue
        candidates.append(match.strip("\"'").strip())
    return candidates


def resolve_observation_file_path(file_path: str, *, agent_root: str | Path | None) -> Path | None:
    """Resolve an observation file path against safe legacy Gradio search locations."""
    candidate = Path(file_path).expanduser()
    if candidate.is_absolute() and candidate.exists():
        return candidate

    cwd_candidate = Path(os.getcwd()) / file_path
    if cwd_candidate.exists():
        return cwd_candidate

    if agent_root:
        root_candidate = Path(agent_root) / file_path
        if root_candidate.exists():
            return root_candidate

    return None


def build_user_message_payload(text_input: str) -> dict[str, Any]:
    """Build the legacy main-chat user payload, including upload-only fallback text."""
    return {
        "role": "user",
        "content": text_input if text_input else "[Uploaded file]",
    }


def build_executor_working_message_payload() -> dict[str, Any]:
    """Build the legacy main-chat placeholder while A1 is working."""
    return {
        "role": "assistant",
        "content": EXECUTOR_WORKING_CONTENT,
    }


def build_gradio_turn_start_payloads(text_input: str) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Build the legacy history and visible payloads emitted at the start of a Gradio turn."""
    return (
        {"role": "user", "content": text_input},
        [
            build_user_message_payload(text_input),
            build_executor_working_message_payload(),
        ],
    )


def is_executor_working_content(content: str) -> bool:
    """Return whether content is the transient legacy executor placeholder."""
    return content == EXECUTOR_WORKING_CONTENT


def normalize_gradio_execution_code(code: str) -> tuple[str, str]:
    """Return the legacy Gradio execution language and code after shebang removal."""
    stripped = code.strip()
    if stripped.startswith("#!R"):
        return "r", re.sub(r"^#!R", "", stripped, count=1).strip()
    if stripped.startswith("#!BASH") or stripped.startswith("#!CLI"):
        return "bash", re.sub(r"^#!BASH|^#!CLI", "", stripped, count=1).strip()
    return "python", code


def append_uploaded_file_prompts(text_input: str, files: list[Any]) -> str:
    """Append legacy Gradio uploaded-file hints to the user prompt."""
    for file_info in files:
        text_input += f"\n\n User uploaded this file: {file_info}\n Please use it if needed."
    return text_input


def build_gradio_agent_message_payloads(
    main_history_copy: list[dict[str, str]], text_input: str
) -> list[dict[str, str]]:
    """Build legacy A1 message payloads from the Gradio-visible history copy."""
    agent_messages: list[dict[str, str]] = []
    for msg in main_history_copy:
        if msg["role"] == "user":
            agent_messages.append({"role": "user", "content": msg["content"]})
        elif msg["role"] == "assistant" and not is_executor_working_content(msg["content"]):
            agent_messages.append({"role": "assistant", "content": msg["content"]})

    agent_messages.append({"role": "user", "content": text_input})
    return agent_messages


def build_gradio_langchain_messages(
    message_payloads: list[dict[str, str]],
    *,
    human_message_factory: Any,
    ai_message_factory: Any,
) -> list[Any]:
    """Convert Gradio history payloads into the LangChain message objects used by A1."""
    messages: list[Any] = []
    for msg in message_payloads:
        if msg["role"] == "user":
            messages.append(human_message_factory(msg["content"]))
        elif msg["role"] == "assistant":
            messages.append(ai_message_factory(msg["content"]))
    return messages


def build_gradio_agent_messages(
    main_history_copy: list[dict[str, str]],
    text_input: str,
    *,
    human_message_factory: Any,
    ai_message_factory: Any,
) -> list[Any]:
    """Build A1-ready LangChain messages from Gradio history and current input."""
    return build_gradio_langchain_messages(
        build_gradio_agent_message_payloads(main_history_copy, text_input),
        human_message_factory=human_message_factory,
        ai_message_factory=ai_message_factory,
    )


def build_gradio_agent_run_request(
    agent_messages: list[Any], *, thread_id: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the legacy LangGraph input/config pair used by Gradio A1 runs."""
    return (
        {"messages": agent_messages, "next_step": None},
        {"recursion_limit": 500, "configurable": {"thread_id": thread_id}},
    )


def prepare_gradio_retrieval_context(agent: Any, text_input: str) -> list[str]:
    """Prepare legacy Gradio retrieval resources and update the A1 system prompt when needed."""
    selected_resources_names = agent._prepare_resources_for_retrieval(text_input)
    if selected_resources_names:
        agent.update_system_prompt_with_selected_resources(selected_resources_names)
    return selected_resources_names


def clean_gradio_fallback_summary(final_message: str) -> str | None:
    """Clean legacy final A1 text for the Gradio summary fallback."""
    cleaned_content = re.sub(r"<execute>.*?</execute>", "", final_message, flags=re.DOTALL)
    cleaned_content = re.sub(r"<observation>.*?</observation>", "", cleaned_content, flags=re.DOTALL)
    cleaned_content = re.sub(r"\n\s*\n", "\n\n", cleaned_content).strip()

    if cleaned_content and not is_a1_format_retry_message(cleaned_content):
        return cleaned_content
    return None


def extract_gradio_reasoning_before_action_tag(content: str) -> str | None:
    """Extract legacy Gradio reasoning text before the first A1 action/observation tag."""
    tag_positions = []
    for tag in ["<execute>", "<solution>", "<observation>"]:
        pos = content.find(tag)
        if pos != -1:
            tag_positions.append(pos)

    if not tag_positions:
        return None

    thinking = content[: min(tag_positions)].strip()
    return thinking or None


def extract_first_gradio_xml_tag(content: Any, tag: str) -> str | None:
    """Extract the first complete legacy XML tag value for Gradio display handling."""
    if not isinstance(content, str):
        return None
    match = re.search(rf"<{tag}>(.*?)</{tag}>", content, re.DOTALL)
    if not match:
        return None
    return match.group(1).strip()


def build_retrieval_pending_message_payload() -> dict[str, Any]:
    """Build the legacy Gradio payload shown while tool retrieval prepares context."""
    return {
        "role": "assistant",
        "content": "Selecting relevant tools and references...",
        "metadata": {"title": "🔎 Preparing context", "status": "pending"},
    }


def build_retrieval_skipped_message_payload() -> dict[str, Any]:
    """Build the legacy Gradio payload shown when tool retrieval fails open."""
    return {
        "role": "assistant",
        "content": "Tool retrieval unavailable, proceeding with all tools...",
        "metadata": {"title": "⚠️ Tool retrieval skipped"},
    }


def append_gradio_retrieval_pending_message(inner_history: list[Any], *, message_factory: Any) -> Any:
    """Append the legacy pending retrieval message and return the created message object."""
    retrieval_msg = message_factory(build_retrieval_pending_message_payload())
    inner_history.append(retrieval_msg)
    return retrieval_msg


def finish_gradio_retrieval_pending_message(inner_history: list[Any], retrieval_msg: Any) -> bool:
    """Remove the pending retrieval message if it is still visible."""
    if retrieval_msg not in inner_history:
        return False
    inner_history.remove(retrieval_msg)
    return True


def fail_open_gradio_retrieval_message(inner_history: list[Any], retrieval_msg: Any, *, message_factory: Any) -> Any:
    """Replace pending retrieval state with the legacy fail-open retrieval message."""
    finish_gradio_retrieval_pending_message(inner_history, retrieval_msg)
    skipped_msg = message_factory(build_retrieval_skipped_message_payload())
    inner_history.append(skipped_msg)
    return skipped_msg


def build_observation_message_payload(observation: str, *, duration: float) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for a code execution observation."""
    return {
        "role": "assistant",
        "content": f"##### Observation: \n```\n{observation}\n```",
        "metadata": {
            "status": "done",
            "duration": duration,
            "log": "Observation from code execution",
            "collapsed": True,
            "collapsible": True,
        },
    }


def build_code_execution_message_payload(code: str, *, language: str, start_time: float) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for a pending code execution."""
    return {
        "role": "assistant",
        "content": f"##### Code: \n```{language}\n{code}\n```",
        "metadata": {
            "title": "🛠️ Executing code...",
            "log": f"Executing {language.capitalize()} code block...",
            "status": "pending",
            "start_time": start_time,
        },
    }


def build_code_execution_done_metadata(*, duration: float) -> dict[str, Any]:
    """Build the legacy metadata update for a completed Gradio code execution."""
    return {
        "status": "done",
        "duration": duration,
        "log": f"Code execution completed in {duration:.2f}s",
    }


def mark_latest_gradio_code_execution_done(code_execution_messages: list[Any], *, duration: float) -> None:
    """Mark the latest legacy Gradio code execution message as completed."""
    if not code_execution_messages:
        return
    latest = code_execution_messages[-1]
    metadata = latest.metadata if hasattr(latest, "metadata") else latest["metadata"]
    metadata.update(build_code_execution_done_metadata(duration=duration))


def build_reasoning_message_payload(thinking: str) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for A1 reasoning text."""
    return {
        "role": "assistant",
        "content": thinking,
        "metadata": {"title": "🤔 Reasoning", "log": "Agent's thinking process"},
    }


def build_solution_message_payload(solution: str) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for a final A1 answer."""
    return {
        "role": "assistant",
        "content": solution,
        "metadata": {"title": "✅ Answer", "log": "Final answer provided by the agent"},
    }


def build_legacy_solution_message_payload(solution: str) -> dict[str, Any]:
    """Build the legacy fallback Gradio payload for an extracted solution tag."""
    return {
        "role": "assistant",
        "content": solution,
        "metadata": {"title": "✅ Solution"},
    }


def build_summary_message_payload(content: str) -> dict[str, Any]:
    """Build the legacy fallback Gradio payload for a summary response."""
    return {
        "role": "assistant",
        "content": content,
        "metadata": {"title": "📝 Summary"},
    }


def build_gradio_final_response_payload(final_message: Any) -> tuple[dict[str, Any], str]:
    """Build the legacy final Gradio response payload and history content."""
    content = final_message if isinstance(final_message, str) else ""
    solution = extract_last_a1_xml_tag(content, "solution")
    if solution:
        return build_legacy_solution_message_payload(solution), solution

    cleaned_content = clean_gradio_fallback_summary(content)
    if cleaned_content:
        return build_summary_message_payload(cleaned_content), cleaned_content

    return (
        build_summary_message_payload("Task completed. Please check the execution log for details."),
        "Task completed.",
    )


def build_completion_message_payload() -> dict[str, Any]:
    """Build the legacy inner-loop completion handoff payload."""
    return {
        "role": "assistant",
        "content": "👈 Returning the result to the main interface...",
        "metadata": {"title": "🔄 Complete"},
    }


def build_generated_files_message_payload() -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for generated file previews."""
    return {
        "role": "assistant",
        "content": "",
        "metadata": {"title": "📁 Files", "log": "Files generated by the agent"},
    }


def build_pdf_file_message_payload(abs_path: str | Path) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for a generated PDF file."""
    return {
        "role": "assistant",
        "content": f"Found PDF at: {abs_path}",
        "metadata": {"title": "📄 PDF File"},
    }


def build_image_preview_message_payload(image_content: Any) -> dict[str, Any]:
    """Build the legacy Gradio ChatMessage payload for a generated image preview."""
    return {
        "role": "assistant",
        "content": image_content,
        "metadata": {"title": "🖼️ Image Preview"},
    }


def build_observation_file_preview_payloads(
    observation: str, *, agent_root: str | Path | None, image_factory: Any
) -> list[dict[str, Any]]:
    """Build legacy Gradio file-preview payloads for paths found in an observation."""
    valid_matches = extract_observation_file_paths(observation)
    if not valid_matches:
        return []

    payloads = [build_generated_files_message_payload()]
    for file_path in valid_matches:
        abs_path = resolve_observation_file_path(file_path, agent_root=agent_root)

        if abs_path:
            if file_path.lower().endswith(".pdf"):
                payloads.append(build_pdf_file_message_payload(abs_path))
            else:
                payloads.append(build_image_preview_message_payload(image_factory(str(abs_path))))

    return payloads


def should_skip_gradio_stream_message(content: Any, text_input: str) -> bool:
    """Return whether a streamed A1 message is legacy Gradio noise."""
    return content == text_input or is_a1_format_retry_message(content)
