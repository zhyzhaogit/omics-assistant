from pathlib import Path

ROOT = Path("services/fusion_web/src")


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_tool_loop_traces_are_meaningful_by_default_and_runtime_noise_is_hidden():
    reducer = read("store/reducers/traceReducer.ts")
    detail = read("pages/TaskDetailPage.tsx")
    accordion = read("components/workspace/TraceAccordion.tsx")

    for event_type in [
        "tool_call_started",
        "tool_call_log",
        "tool_call_delta",
        "tool_result",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "artifact_created",
    ]:
        assert event_type in reducer

    for noisy_phase in [
        "runtime_started",
        "runtime_accepted",
        "request_started",
        "request_accepted",
    ]:
        assert noisy_phase in reducer

    assert "visibleInTimeline: isTimelineTraceEvent(normalized)" in reducer
    assert "tr.visibleInTimeline !== false" in detail
    assert "useState(false)" in accordion
    assert 'data-testid="trace-accordion"' in accordion


def test_python_r_bash_tool_invocations_render_language_titles_and_group_io_details():
    reducer = read("store/reducers/traceReducer.ts")
    accordion = read("components/workspace/TraceAccordion.tsx")

    for tool_name in ["execute_python", "execute_r", "execute_bash"]:
        assert tool_name in reducer

    for title in ["调用 Python 执行代码", "调用 R 执行代码", "调用 Bash 执行代码"]:
        assert title in reducer

    assert "tool_call_log" in accordion
    assert "tool_call_delta" in accordion
    assert 'data-testid="trace-accordion-stdout"' in accordion
    assert 'data-testid="trace-accordion-stderr"' in accordion
    assert "exit_code" in reducer
    assert "normalized.content" in reducer


def test_assistant_delta_stream_keeps_single_visible_assistant_message_until_final_answer():
    store = "\n".join(
        p.read_text(encoding="utf-8")
        for p in [ROOT / "store/useOmicsStore.ts", *sorted((ROOT / "store/slices").glob("*.ts"))]
    )
    submit_body = store.split("submitMessage: async (", 1)[1].split("stopStreaming:", 1)[0]
    handler_body = store.split("function createStreamEventHandler(", 1)[1].split(
        "async function reconcileRunState(", 1
    )[0]

    assert "createStreamEventHandler(" in submit_body
    assert "assistantContent += agentEvent.content ?? ''" in handler_body
    assert "last?.id === 'streaming-assistant'" in handler_body
    assert "isPending: false" in handler_body
    assert "state.messages.filter((candidate) => candidate.id !== 'streaming-assistant')" in handler_body
