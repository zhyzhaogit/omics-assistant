from pathlib import Path

from biomni.agent.conversation_report import resolve_pdf_report_path, save_conversation_report_pdf


def test_a1_get_messages_for_processing_is_silent_by_default(capsys):
    from biomni.agent.a1 import A1

    agent = A1.__new__(A1)
    agent.log = ["================================ Human Message =================================\n\nhello"]

    messages = agent._get_messages_for_processing()

    assert messages[0]["type"] == "human"
    assert "DEBUG:" not in capsys.readouterr().out


def test_resolve_pdf_report_path_normalizes_pdf_extension():
    assert resolve_pdf_report_path("reports/session") == "reports/session.pdf"
    assert resolve_pdf_report_path("reports/session.md") == "reports/session.pdf"
    assert resolve_pdf_report_path("reports/session.pdf") == "reports/session.pdf"


def test_save_conversation_report_pdf_skips_when_disabled(tmp_path):
    calls = []

    result = save_conversation_report_pdf(
        str(tmp_path / "report"),
        markdown_content="content",
        save_pdf=False,
        convert_markdown_to_pdf=lambda markdown, pdf: calls.append((markdown, pdf)),
        log=lambda message: calls.append(message),
    )

    assert result.saved is False
    assert result.pdf_path == str(tmp_path / "report.pdf")
    assert calls == ["PDF saving is disabled. No file will be saved."]
    assert not (tmp_path / "report.pdf").exists()


def test_save_conversation_report_pdf_writes_temp_markdown_converts_and_cleans_up(tmp_path):
    converted = {}
    messages = []

    def convert(markdown_path: str, pdf_path: str) -> None:
        converted["markdown_path"] = markdown_path
        converted["markdown"] = Path(markdown_path).read_text(encoding="utf-8")
        converted["pdf_path"] = pdf_path
        Path(pdf_path).write_text("pdf", encoding="utf-8")

    result = save_conversation_report_pdf(
        str(tmp_path / "nested" / "session.md"),
        markdown_content="# Report\n\nbody",
        convert_markdown_to_pdf=convert,
        step_count=3,
        log=messages.append,
    )

    assert result.saved is True
    assert result.pdf_path == str(tmp_path / "nested" / "session.pdf")
    assert converted["markdown"] == "# Report\n\nbody"
    assert converted["pdf_path"] == result.pdf_path
    assert not Path(converted["markdown_path"]).exists()
    assert messages == [
        f"Conversation history saved as PDF: {result.pdf_path}",
        "Total steps recorded: 3",
    ]


class FakeHumanMessage:
    def __init__(self, content):
        self.content = content


class FakeAiMessage:
    def __init__(self, content):
        self.content = content


def test_normalize_conversation_state_messages_preserves_content_type_and_original():
    from biomni.agent.conversation_report import normalize_conversation_state_messages

    human = FakeHumanMessage("question")
    ai = FakeAiMessage("answer")
    other = object()

    assert normalize_conversation_state_messages(
        [human, ai, other],
        human_message_type=FakeHumanMessage,
        ai_message_type=FakeAiMessage,
    ) == [
        {"content": "question", "type": "human", "original": human},
        {"content": "answer", "type": "ai", "original": ai},
        {"content": str(other), "type": "other", "original": other},
    ]


def test_normalize_log_messages_infers_legacy_log_message_type():
    from biomni.agent.conversation_report import normalize_log_messages

    logs = [
        "================================ Human Message =================================\n\nhello",
        "================================== Ai Message ==================================\n\n<solution>ok</solution>",
        "tool output",
    ]

    assert normalize_log_messages(logs) == [
        {"content": logs[0], "type": "human", "original": logs[0]},
        {"content": logs[1], "type": "ai", "original": logs[1]},
        {"content": logs[2], "type": "other", "original": logs[2]},
    ]


def test_add_execution_plots_to_markdown_deduplicates_and_respects_include_flag():
    from biomni.agent.conversation_report import add_execution_plots_to_markdown

    added = {"plot-a"}
    content, added = add_execution_plots_to_markdown(
        "start\n",
        {"images": ["plot-a", "plot-b"]},
        added,
        include_images=True,
    )

    assert content == "start\n![Plot](plot-b)\n\n"
    assert added == {"plot-a", "plot-b"}

    content, added = add_execution_plots_to_markdown(
        content,
        {"images": ["plot-c"]},
        added,
        include_images=False,
    )

    assert "plot-c" not in content
    assert added == {"plot-a", "plot-b"}


def test_format_ai_content_for_report_formats_lists_and_execute_tags():
    from biomni.agent.conversation_report import format_ai_content_for_report

    calls = []

    formatted = format_ai_content_for_report(
        "**Plan:**\n1. [✓] Done\n<solution>ok</solution>",
        parse_tool_calls_with_modules=lambda code: calls.append(code) or [],
    )

    assert "**Plan:**" not in formatted
    assert "Plan:" in formatted
    assert "ok" in formatted
    assert calls == []


def test_format_human_message_for_report_renders_parsing_errors_and_first_prompt():
    from biomni.agent.conversation_report import format_human_message_for_report

    content, first_shown = format_human_message_for_report(
        "Each response must include thinking process followed by either",
        content="",
        first_human_shown=False,
    )
    assert "Parsing Error" in content
    assert first_shown is False

    content, first_shown = format_human_message_for_report(
        "Analyze this dataset",
        content="",
        first_human_shown=False,
    )
    assert content == "#### Human Prompt\n\n*Analyze this dataset*\n\n"
    assert first_shown is True

    content, first_shown = format_human_message_for_report(
        "Second prompt hidden in legacy report",
        content=content,
        first_human_shown=True,
    )
    assert "Second prompt" not in content
    assert first_shown is True


def test_format_other_message_for_report_skips_observations_and_appends_regular_text():
    from biomni.agent.conversation_report import format_other_message_for_report

    assert format_other_message_for_report("plain tool log", content="start\n") == "start\nplain tool log\n\n"
    assert format_other_message_for_report("<observation>hidden</observation>", content="start\n") == "start\n"


def test_format_observation_for_report_wraps_terminal_observation():
    from biomni.agent.conversation_report import format_observation_for_report

    formatted = format_observation_for_report("line 1\nline 2")

    assert formatted is not None
    assert "line 1" in formatted
    assert "line 2" in formatted
    assert "observation" in formatted.lower() or "terminal" in formatted.lower() or "```" in formatted


def test_append_ai_message_to_report_formats_observations_without_incrementing_step():
    from biomni.agent.conversation_report import append_ai_message_to_report

    content, step_number, added_plots = append_ai_message_to_report(
        "<observation>stdout line</observation>",
        content="",
        step_number=2,
        added_plots=set(),
        include_images=True,
        execution_results=None,
        parse_tool_calls_with_modules=lambda code: [],
    )

    assert step_number == 2
    assert "stdout line" in content
    assert added_plots == set()


def test_append_ai_message_to_report_adds_step_and_matching_execution_plots():
    from biomni.agent.conversation_report import append_ai_message_to_report

    clean_output = "<execute>print('plot')</execute>"
    content, step_number, added_plots = append_ai_message_to_report(
        clean_output,
        content="",
        step_number=0,
        added_plots=set(),
        include_images=True,
        execution_results=[{"triggering_message": clean_output, "images": ["plot-data"]}],
        parse_tool_calls_with_modules=lambda code: [],
    )

    assert step_number == 1
    assert "#### Step 1" in content
    assert "plot-data" in content
    assert added_plots == {"plot-data"}


def test_append_message_to_report_dispatches_human_ai_and_other_records():
    from biomni.agent.conversation_report import append_message_to_report

    content, step_number, first_human_shown, added_plots = append_message_to_report(
        {"content": "Human question", "type": "human", "original": object()},
        content="",
        step_number=0,
        first_human_shown=False,
        added_plots=set(),
        include_images=True,
        execution_results=None,
        parse_tool_calls_with_modules=lambda code: [],
    )
    assert first_human_shown is True
    assert "Human question" in content
    assert step_number == 0

    content, step_number, first_human_shown, added_plots = append_message_to_report(
        {"content": "<solution>Done</solution>", "type": "ai", "original": object()},
        content=content,
        step_number=step_number,
        first_human_shown=first_human_shown,
        added_plots=added_plots,
        include_images=True,
        execution_results=None,
        parse_tool_calls_with_modules=lambda code: [],
    )
    assert step_number == 1
    assert "Done" in content

    content, step_number, first_human_shown, added_plots = append_message_to_report(
        {"content": "misc", "type": "other", "original": object()},
        content=content,
        step_number=step_number,
        first_human_shown=first_human_shown,
        added_plots=added_plots,
        include_images=True,
        execution_results=None,
        parse_tool_calls_with_modules=lambda code: [],
    )
    assert content.endswith("misc\n\n")
    assert step_number == 1


def test_generate_conversation_markdown_builds_title_and_processes_messages():
    from biomni.agent.conversation_report import generate_conversation_markdown

    markdown = generate_conversation_markdown(
        [
            {"content": "Question", "type": "human", "original": object()},
            {"content": "<solution>Answer</solution>", "type": "ai", "original": object()},
        ],
        include_images=True,
        execution_results=None,
        parse_tool_calls_with_modules=lambda code: [],
    )

    assert markdown.startswith("# Biomni Agent Conversation History\n\n")
    assert "#### Human Prompt" in markdown
    assert "Question" in markdown
    assert "#### Step 1" in markdown
    assert "Answer" in markdown
