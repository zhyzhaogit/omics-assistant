"""Conversation report saving helpers for Biomni A1."""

from __future__ import annotations

import os
import re
import signal
import tempfile
from dataclasses import dataclass
from typing import TYPE_CHECKING

from biomni.utils import (
    clean_message_content,
    create_parsing_error_html,
    find_matching_execution,
    format_execute_tags_in_content,
    format_lists_in_text,
    format_observation_as_terminal,
    has_execution_results,
    should_skip_message,
)

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True)
class ConversationReportSaveResult:
    """Outcome of a conversation history PDF save attempt."""

    pdf_path: str
    saved: bool
    timed_out: bool = False
    error: str | None = None


def resolve_pdf_report_path(filepath: str) -> str:
    """Return the PDF output path used by legacy ``save_conversation_history``."""
    if filepath.endswith(".pdf"):
        return filepath
    if filepath.endswith(".md"):
        filepath = filepath[:-3]
    return f"{filepath}.pdf"


def save_conversation_report_pdf(
    filepath: str,
    *,
    markdown_content: str,
    convert_markdown_to_pdf: Callable[[str, str], None],
    save_pdf: bool = True,
    timeout_seconds: int = 60,
    step_count: int = 0,
    log: Callable[[str], None] = print,
) -> ConversationReportSaveResult:
    """Save conversation markdown as PDF with legacy timeout and cleanup behavior."""
    pdf_path = resolve_pdf_report_path(filepath)
    if not save_pdf:
        log("PDF saving is disabled. No file will be saved.")
        return ConversationReportSaveResult(pdf_path=pdf_path, saved=False)

    directory = os.path.dirname(filepath)
    if directory:
        os.makedirs(directory, exist_ok=True)

    with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as temp_file:
        temp_file.write(markdown_content)
        temp_markdown_path = temp_file.name

    try:

        def timeout_handler(signum, frame):
            raise TimeoutError("PDF generation timed out")

        signal.signal(signal.SIGALRM, timeout_handler)
        signal.alarm(timeout_seconds)
        try:
            convert_markdown_to_pdf(temp_markdown_path, pdf_path)
            log(f"Conversation history saved as PDF: {pdf_path}")
            log(f"Total steps recorded: {step_count}")
            return ConversationReportSaveResult(pdf_path=pdf_path, saved=True)
        finally:
            signal.alarm(0)
    except TimeoutError:
        log(f"Warning: PDF generation timed out after {timeout_seconds} seconds")
        return ConversationReportSaveResult(pdf_path=pdf_path, saved=False, timed_out=True)
    except Exception as exc:
        log(f"Warning: Could not convert to PDF: {exc}")
        return ConversationReportSaveResult(pdf_path=pdf_path, saved=False, error=str(exc))
    finally:
        try:
            os.unlink(temp_markdown_path)
        except OSError:
            pass


def normalize_conversation_state_messages(
    messages: list[object],
    *,
    human_message_type: type,
    ai_message_type: type,
) -> list[dict[str, object]]:
    """Convert conversation-state message objects to report message records."""
    normalized: list[dict[str, object]] = []
    for message in messages:
        content = str(getattr(message, "content", message))
        if isinstance(message, human_message_type):
            msg_type = "human"
        elif isinstance(message, ai_message_type):
            msg_type = "ai"
        else:
            msg_type = "other"
        normalized.append({"content": content, "type": msg_type, "original": message})
    return normalized


def normalize_log_messages(log_entries: list[object]) -> list[dict[str, object]]:
    """Convert legacy pretty-printed log entries to report message records."""
    normalized: list[dict[str, object]] = []
    for log_entry in log_entries:
        content = str(log_entry)
        if "Human Message" in content:
            msg_type = "human"
        elif "Ai Message" in content:
            msg_type = "ai"
        else:
            msg_type = "other"
        normalized.append({"content": content, "type": msg_type, "original": log_entry})
    return normalized


def add_execution_plots_to_markdown(
    content: str,
    execution_result: dict[str, object],
    added_plots: set[str],
    *,
    include_images: bool,
) -> tuple[str, set[str]]:
    """Append unseen execution plots to markdown content when image output is enabled."""
    if not include_images:
        return content, added_plots
    images = execution_result.get("images")
    if not images:
        return content, added_plots
    for plot_data in images:
        if isinstance(plot_data, str) and plot_data not in added_plots:
            content += f"![Plot]({plot_data})\n\n"
            added_plots.add(plot_data)
    return content, added_plots


def format_ai_content_for_report(
    clean_output: str,
    *,
    parse_tool_calls_with_modules: Callable[[str], object],
) -> str:
    """Apply legacy AI-message formatting for conversation reports."""
    formatted_content = format_lists_in_text(clean_output)
    return format_execute_tags_in_content(formatted_content, parse_tool_calls_with_modules)


def format_human_message_for_report(
    clean_output: str,
    *,
    content: str,
    first_human_shown: bool,
) -> tuple[str, bool]:
    """Append legacy human-message report markdown and return visibility state."""
    if "each response must include thinking process" in clean_output.lower():
        content += f"{create_parsing_error_html()}\n\n"
    elif not first_human_shown:
        content += "#### Human Prompt\n\n"
        content += f"*{clean_output}*\n\n"
        first_human_shown = True
    return content, first_human_shown


def format_other_message_for_report(clean_output: str, *, content: str) -> str:
    """Append non-observation miscellaneous report text."""
    if not re.search(r"<observation>", clean_output, re.IGNORECASE):
        content += f"{clean_output}\n\n"
    return content


def format_observation_for_report(observation_text: str) -> str | None:
    """Format raw observation text as the legacy terminal block for reports."""
    return format_observation_as_terminal(f"<observation>{observation_text}</observation>")


def _append_formatted_ai_content(
    clean_output: str,
    content: str,
    added_plots: set[str],
    *,
    include_images: bool,
    execution_results: list[dict[str, object]] | None,
    parse_tool_calls_with_modules: Callable[[str], object],
) -> tuple[str, set[str]]:
    formatted = format_ai_content_for_report(
        clean_output,
        parse_tool_calls_with_modules=parse_tool_calls_with_modules,
    )
    content += f"{formatted}\n\n"
    matching_execution = find_matching_execution(clean_output, execution_results) if execution_results else None
    if matching_execution:
        content, added_plots = add_execution_plots_to_markdown(
            content,
            matching_execution,
            added_plots,
            include_images=include_images,
        )
    return content, added_plots


def append_ai_message_to_report(
    clean_output: str,
    *,
    content: str,
    step_number: int,
    added_plots: set[str],
    include_images: bool,
    execution_results: list[dict[str, object]] | None,
    parse_tool_calls_with_modules: Callable[[str], object],
) -> tuple[str, int, set[str]]:
    """Append a legacy AI message to report markdown and return report state."""
    observation_pattern = r"<observation>(.*?)</observation>"
    observation_matches = re.findall(observation_pattern, clean_output, re.DOTALL | re.IGNORECASE)

    if observation_matches:
        parts = re.split(observation_pattern, clean_output, flags=re.DOTALL | re.IGNORECASE)
        for index, part in enumerate(parts):
            if index % 2 == 0:
                if part.strip() and not should_skip_message(part):
                    step_number += 1
                    content += f"#### Step {step_number}\n\n"
                    if has_execution_results(part, execution_results):
                        content, added_plots = _append_formatted_ai_content(
                            part,
                            content,
                            added_plots,
                            include_images=include_images,
                            execution_results=execution_results,
                            parse_tool_calls_with_modules=parse_tool_calls_with_modules,
                        )
                    else:
                        content += f"{format_ai_content_for_report(part, parse_tool_calls_with_modules=parse_tool_calls_with_modules)}\n\n"
            elif part.strip():
                formatted_observation = format_observation_for_report(part)
                if formatted_observation is not None:
                    content += f"{formatted_observation}\n\n"
        return content, step_number, added_plots

    if should_skip_message(clean_output):
        return content, step_number, added_plots

    if clean_output.strip():
        step_number += 1
        content += f"#### Step {step_number}\n\n"
        if has_execution_results(clean_output, execution_results):
            content, added_plots = _append_formatted_ai_content(
                clean_output,
                content,
                added_plots,
                include_images=include_images,
                execution_results=execution_results,
                parse_tool_calls_with_modules=parse_tool_calls_with_modules,
            )
        else:
            content += f"{format_ai_content_for_report(clean_output, parse_tool_calls_with_modules=parse_tool_calls_with_modules)}\n\n"
    return content, step_number, added_plots


def append_message_to_report(
    message_data: dict[str, object],
    *,
    content: str,
    step_number: int,
    first_human_shown: bool,
    added_plots: set[str],
    include_images: bool,
    execution_results: list[dict[str, object]] | None,
    parse_tool_calls_with_modules: Callable[[str], object],
) -> tuple[str, int, bool, set[str]]:
    """Append one normalized message record to report markdown."""
    clean_output = clean_message_content(str(message_data["content"]))
    msg_type = message_data["type"]

    if msg_type == "human":
        content, first_human_shown = format_human_message_for_report(
            clean_output,
            content=content,
            first_human_shown=first_human_shown,
        )
    elif msg_type == "ai":
        content, step_number, added_plots = append_ai_message_to_report(
            clean_output,
            content=content,
            step_number=step_number,
            added_plots=added_plots,
            include_images=include_images,
            execution_results=execution_results,
            parse_tool_calls_with_modules=parse_tool_calls_with_modules,
        )
        first_human_shown = True
    else:
        content = format_other_message_for_report(clean_output, content=content)
    return content, step_number, first_human_shown, added_plots


def generate_conversation_markdown(
    messages: list[dict[str, object]],
    *,
    include_images: bool,
    execution_results: list[dict[str, object]] | None,
    parse_tool_calls_with_modules: Callable[[str], object],
) -> str:
    """Build the complete legacy conversation-history markdown report."""
    content = "# Biomni Agent Conversation History\n\n"
    added_plots: set[str] = set()
    step_number = 0
    first_human_shown = False

    for message_data in messages:
        content, step_number, first_human_shown, added_plots = append_message_to_report(
            message_data,
            content=content,
            step_number=step_number,
            first_human_shown=first_human_shown,
            added_plots=added_plots,
            include_images=include_images,
            execution_results=execution_results,
            parse_tool_calls_with_modules=parse_tool_calls_with_modules,
        )
    return content
