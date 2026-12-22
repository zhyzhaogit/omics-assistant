import json

from biomni.agent.events import AgentEvent
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1Final:
    def __init__(self):
        self.calls = []

    def go_stream(self, prompt):
        self.calls.append(prompt)
        yield {"output": "thinking..."}
        yield {"output": "<solution>BRCA1 helps repair DNA damage.</solution>"}


class FakeA1FinalOnly:
    def go_stream(self, prompt):
        yield {"output": "<solution>Hello.</solution>"}


class FakeA1WithHistory:
    def __init__(self):
        self.histories = []

    def go_stream(self, prompt, *, history=None):
        self.histories.append(history)
        yield {"output": "<solution>Hello.</solution>"}


class FakeA1StructuredTokenStream:
    def go_stream(self, prompt):  # pragma: no cover - should not be used when richer stream exists
        raise AssertionError("adapter should prefer go_stream_events")

    def go_stream_events(self, prompt):
        yield {"type": "assistant_delta", "content": "你", "metadata": {"source": "llm_token"}}
        yield {"type": "assistant_delta", "content": "好", "metadata": {"source": "llm_token"}}
        yield {"output": "<solution>你好</solution>"}


class FakeA1Execution:
    def go_stream(self, prompt):
        yield {"output": "<execute>print(2 + 2)</execute>"}
        yield {"output": "Observation: 4"}
        yield {"output": "<solution>The result is 4.</solution>"}


class FakeA1RetryLeak:
    def go_stream(self, prompt):
        yield {"output": "Each response must include either <execute> or <solution>."}
        yield {"output": "<solution>Safe final answer.</solution>"}


class FakeA1Raises:
    def go_stream(self, prompt):
        yield {"output": "partial progress"}
        raise RuntimeError("boom with SECRET_KEY=abc123")


def _payloads(events):
    return [event.to_dict() for event in events]


def test_adapter_constructs_a1_lazily_and_streams_json_serializable_events():
    created = []

    def factory():
        created.append(True)
        return FakeA1Final()

    adapter = BiomniRuntimeAdapter(a1_factory=factory, session_id="sess-1", run_id="run-1")

    assert created == []
    events = list(adapter.stream_message("What is BRCA1?"))

    assert created == [True]
    assert all(isinstance(event, AgentEvent) for event in events)
    for payload in _payloads(events):
        json.dumps(payload)
    assert events[-1].type == "done"


def test_adapter_emits_immediate_progress_before_a1_can_block():
    created = []

    def factory():
        created.append(True)
        return FakeA1FinalOnly()

    adapter = BiomniRuntimeAdapter(a1_factory=factory, session_id="sess-1", run_id="run-1")

    event_iter = adapter.stream_message("hello")
    first = next(event_iter)
    second = next(event_iter)

    assert created == []
    assert first.type == "trace"
    assert first.metadata["phase"] == "runtime_started"
    assert second.type == "trace"
    assert second.metadata["phase"] == "model_thinking"


def test_adapter_stream_can_be_closed_after_immediate_progress_without_yielding_done():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1FinalOnly, session_id="sess-1", run_id="run-1")

    event_iter = adapter.stream_message("hello")

    assert next(event_iter).metadata["phase"] == "runtime_started"
    assert next(event_iter).metadata["phase"] == "model_thinking"
    event_iter.close()


def test_adapter_emits_no_tool_progress_for_direct_final_answers():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1FinalOnly, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("hello"))

    phases = [event.metadata.get("phase") for event in events if event.type == "trace"]
    types = [event.type for event in events]
    assert phases == ["runtime_started", "model_thinking", "no_tool_needed"]
    assert types.index("trace") < types.index("final_answer")
    assert events[-2].type == "final_answer"
    assert events[-2].content == "Hello."


def test_adapter_passes_history_to_current_a1_stream_api():
    a1 = FakeA1WithHistory()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: a1, session_id="sess-1", run_id="run-1")
    history = [{"role": "user", "content": "earlier question"}]

    events = list(adapter.stream_message("follow-up", history=history))

    assert a1.histories == [history]
    assert events[-1].metadata["ok"] is True


def test_adapter_prefers_structured_a1_token_stream_before_final_answer():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1StructuredTokenStream, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("hello"))

    types = [event.type for event in events]
    assert types == ["trace", "trace", "assistant_delta", "assistant_delta", "trace", "final_answer", "done"]
    assert [event.content for event in events if event.type == "assistant_delta"] == ["你", "好"]
    assert [event.metadata["source"] for event in events if event.type == "assistant_delta"] == [
        "llm_token",
        "llm_token",
    ]
    assert types.index("assistant_delta") < types.index("final_answer")
    assert events[-2].content == "你好"


def test_adapter_maps_solution_output_to_final_answer_then_done():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1Final, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("What is BRCA1?"))

    assert [event.type for event in events] == ["trace", "trace", "assistant_delta", "trace", "final_answer", "done"]
    assert events[0].metadata["phase"] == "runtime_started"
    assert events[1].metadata["phase"] == "model_thinking"
    assert events[3].metadata["phase"] == "no_tool_needed"
    assert events[4].content == "BRCA1 helps repair DNA damage."
    assert events[4].session_id == "sess-1"
    assert events[4].run_id == "run-1"


def test_adapter_maps_execute_and_observation_to_tool_events():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1Execution, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("Calculate 2+2"))

    types = [event.type for event in events]
    assert types == ["trace", "trace", "tool_call_started", "tool_result", "final_answer", "done"]
    assert events[2].metadata["tool_name"] == "legacy_execute"
    assert "print(2 + 2)" in events[2].content
    assert events[3].metadata["ok"] is True
    assert events[3].content == "4"


def test_adapter_filters_internal_retry_text_from_user_visible_stream():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1RetryLeak, session_id="sess-1")

    events = list(adapter.stream_message("question"))

    assert [event.type for event in events] == ["trace", "trace", "trace", "final_answer", "done"]
    assert events[2].metadata["phase"] == "no_tool_needed"
    assert events[3].content == "Safe final answer."
    assert all("Each response must include" not in (event.content or "") for event in events)


def test_adapter_converts_exception_to_sanitized_error_event_and_stops():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1Raises, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("question"))

    assert [event.type for event in events] == ["trace", "trace", "assistant_delta", "error", "done"]
    assert events[3].metadata["error_code"] == "runtime_error"
    assert "SECRET_KEY" not in events[3].content
    assert "abc123" not in events[3].content
    assert events[4].metadata["ok"] is False


class FakeA1LangchainConsoleNoise:
    def go_stream(self, prompt):
        yield {
            "output": "================================ Human Message =================================\n\nCalculate pi"
        }
        yield {
            "output": "================================== Ai Message ==================================\n\n<observation>pi = 3.141592653589793</observation>"
        }
        yield {"output": "<solution>π ≈ 3.141592653589793</solution>"}


def test_adapter_filters_langchain_console_headers_and_maps_observation_tags():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1LangchainConsoleNoise, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("Calculate pi"))

    assert [event.type for event in events] == ["trace", "trace", "tool_result", "final_answer", "done"]
    assert events[2].content == "pi = 3.141592653589793"
    assert events[2].metadata["tool_name"] == "legacy_execute"
    assert all("Human Message" not in (event.content or "") for event in events)
    assert all("Ai Message" not in (event.content or "") for event in events)


class FakeA1CapturesPrompt:
    prompts = []

    def go_stream(self, prompt):
        type(self).prompts.append(prompt)
        yield {"output": "<execute>print(2 + 4)</execute>"}


def test_adapter_provides_tool_guidance_without_forcing_execution_requests():
    FakeA1CapturesPrompt.prompts = []
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1CapturesPrompt, session_id="sess-1")

    events = list(adapter.stream_message("使用python计算2+4"))

    assert "可用工具说明" in FakeA1CapturesPrompt.prompts[0]
    assert "必须先输出 <execute>" not in FakeA1CapturesPrompt.prompts[0]
    assert "使用python计算2+4" in FakeA1CapturesPrompt.prompts[0]
    assert any(event.type == "tool_call_started" for event in events)


class FakeA1PlanToolAndExecution:
    def go_stream(self, prompt):
        yield {
            "output": (
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
                '{"title":"解析任务","status":"in_progress"},'
                '{"title":"用 Python 打印hello","status":"pending"},'
                '{"title":"给出答案","status":"pending"}'
                "]}}</tool_call>"
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":1,"status":"completed"}}</tool_call>'
                '<execute>print("hello")</execute>'
            )
        }
        yield {
            "output": (
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":2,"status":"completed"}}</tool_call>'
                '<tool_call>{"name":"TodoWrite","arguments":{"mode":"update_step","step_num":3,"status":"completed"}}</tool_call>'
                "<solution>hello</solution>"
            )
        }


def test_adapter_preserves_model_owned_todowrite_updates_while_mapping_execute_and_solution():
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1PlanToolAndExecution, session_id="sess-1", run_id="run-1")

    events = list(adapter.stream_message("创建三步待办并用 Python 打印 hello"))

    types = [event.type for event in events]
    assert types.count("todo_write") == 4
    assert "tool_call_started" in types
    assert "final_answer" in types
    assert types.index("todo_write") < types.index("tool_call_started")
    assert events[types.index("tool_call_started")].content == 'print("hello")'
    todo_payloads = [event.metadata["payload"] for event in events if event.type == "todo_write"]
    assert todo_payloads[0]["mode"] == "create"
    assert [payload.get("step_num") for payload in todo_payloads[1:]] == [1, 2, 3]
    assert events[-2].content == "hello"


def test_adapter_does_not_rewrite_plain_non_execution_requests():
    FakeA1CapturesPrompt.prompts = []
    adapter = BiomniRuntimeAdapter(a1_factory=FakeA1CapturesPrompt, session_id="sess-1")

    list(adapter.stream_message("你好"))

    assert FakeA1CapturesPrompt.prompts == ["你好"]


class FakeA1ObservationWithEmbeddedExecuteTag:
    def go_stream(self, prompt):
        yield {"output": "<execute>import numpy as np\nnp.math.erfc(1)</execute>"}
        yield {
            "output": (
                "<observation>AttributeError: module 'numpy' has no attribute 'math'\n\n"
                "[Self-Healing Directive: emit a revised <execute>...</execute> block to rerun. "
                "DO NOT emit <solution> until execution succeeds.]</observation>"
            )
        }
        yield {"output": "<solution>已修复并完成。</solution>"}


def test_adapter_maps_observation_before_embedded_execute_or_solution_tags():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ObservationWithEmbeddedExecuteTag,
        session_id="sess-1",
        run_id="run-1",
    )

    events = list(adapter.stream_message("计算 erfc"))

    tool_starts = [e for e in events if e.type == "tool_call_started"]
    tool_results = [e for e in events if e.type == "tool_result"]
    assert len(tool_starts) == 1
    assert tool_starts[0].content == "import numpy as np\nnp.math.erfc(1)"
    assert len(tool_results) == 1
    assert "AttributeError" in (tool_results[0].content or "")
    assert all(e.content != "..." for e in events)
