import pytest
from biomni.agent.a1 import A1
from langchain_core.messages import AIMessage


class FakeChunk:
    def __init__(self, content):
        self.content = content


class FakeStreamingGraph:
    def __init__(self):
        self.stream_mode = None

    def stream(self, inputs, *, stream_mode=None, config=None):
        self.stream_mode = stream_mode
        yield ("messages", (FakeChunk("<sol"), {"langgraph_node": "generate"}))
        yield ("messages", (FakeChunk("ution>你"), {"langgraph_node": "generate"}))
        yield ("messages", (FakeChunk("好</solution>"), {"langgraph_node": "generate"}))
        yield ("values", {"messages": [AIMessage(content="<solution>你好</solution>")]})


class FakeValuesGraph:
    def __init__(self):
        self.stream_mode = None
        self.inputs = None

    def stream(self, inputs, *, stream_mode=None, config=None):
        self.stream_mode = stream_mode
        self.inputs = inputs
        yield {"messages": [AIMessage(content="<solution>stable</solution>")]}


def test_a1_go_stream_events_defaults_to_stable_values_streaming_when_token_streaming_disabled(monkeypatch):
    monkeypatch.delenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", raising=False)
    graph = FakeValuesGraph()
    agent = A1.__new__(A1)
    agent.use_tool_retriever = False
    agent.app = graph

    events = list(
        agent.go_stream_events(
            "hello",
            history=[
                {"role": "user", "content": "earlier question"},
                {"role": "assistant", "content": "earlier answer"},
            ],
        )
    )

    assert graph.stream_mode == "values"
    assert [message.content for message in graph.inputs["messages"]] == [
        "earlier question",
        "earlier answer",
        "hello",
    ]
    assert events[0]["output"]
    assert "<solution>stable</solution>" in events[0]["output"]


def test_a1_go_stream_events_uses_langgraph_messages_and_values_streaming(monkeypatch):
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "true")
    graph = FakeStreamingGraph()
    agent = A1.__new__(A1)
    agent.use_tool_retriever = False
    agent.app = graph

    events = list(agent.go_stream_events("你好"))

    assert graph.stream_mode == ["messages", "values"]
    assert events[0] == {
        "type": "assistant_delta",
        "content": "你好",
        "metadata": {"source": "llm_token"},
    }
    assert events[1]["output"]
    assert "<solution>你好</solution>" in events[1]["output"]
    assert agent._conversation_state["messages"][-1].content == "<solution>你好</solution>"


@pytest.mark.parametrize("entrypoint", ["go", "go_stream", "go_stream_events"])
def test_a1_run_entrypoints_reset_run_local_plan_state(monkeypatch, entrypoint):
    monkeypatch.delenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", raising=False)
    agent = A1.__new__(A1)
    agent.use_tool_retriever = False
    agent._todo_plan_state = [{"title": "Stale prior run", "status": "completed"}]

    class ResetAssertingGraph:
        def stream(self, inputs, *, stream_mode=None, config=None):
            assert agent._todo_plan_state == []
            yield {"messages": [AIMessage(content="<solution>stable</solution>")]}

    agent.app = ResetAssertingGraph()

    result = getattr(agent, entrypoint)("hello")
    if entrypoint != "go":
        list(result)

    assert agent._todo_plan_state == []
