import inspect
from unittest.mock import MagicMock

import pytest
from biomni.agent.a1 import A1
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from services.biomni_runtime.app import main
from services.biomni_runtime.app.provenance import instrument_a1_runtime_policy


@pytest.fixture
def configured_agent(tmp_path):
    agent = A1.__new__(A1)
    agent.module2api = {}
    agent.data_lake_dict = {}
    agent.library_content_dict = {}
    agent.path = str(tmp_path)
    agent.timeout_seconds = 600
    agent._custom_tools = {}
    agent._custom_data = {}
    agent._custom_software = {}
    agent.know_how_loader = MagicMock(documents={})
    agent.use_tool_retriever = False
    agent.llm = MagicMock()
    agent.configure()
    return agent


@pytest.mark.parametrize("token_streaming", [False, True])
def test_solution_with_display_code_block_delivers_successfully(
    configured_agent, tmp_path, monkeypatch, token_streaming
):
    agent = configured_agent
    report = "<solution>Actual report\n```text\n~ condition + type\n```\nVerified result.</solution>"
    agent.llm.invoke.return_value = AIMessage(content=report)
    monkeypatch.setattr(main, "create_a1_factory", lambda: lambda: agent)
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", str(token_streaming).lower())
    marker = tmp_path / "existing_result.csv"
    marker.write_text("id,value\none,2\n")
    before = (marker.read_bytes(), marker.stat().st_mtime_ns)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "protocol", "workspace_path": str(tmp_path)})

    response = client.post(
        "/sessions/protocol/messages/stream", json={"message": "summarize", "run_id": "good-protocol"}
    )

    assert response.status_code == 200
    assert agent.llm.invoke.call_count == 1
    assert "event: final_answer" in response.text
    assert "Actual report" in response.text
    assert "event: execution_started" not in response.text
    assert "agent_response_protocol_error" not in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": true' in response.text.split("event: done", 1)[1]
    assert (marker.read_bytes(), marker.stat().st_mtime_ns) == before


@pytest.mark.parametrize(
    "content",
    [
        "<execute>print('real execution')</execute>",
        "<solution>Claim</solution><execute>print('must still execute')</execute>",
        "<solution>Claim</solution><execute></execute>",
        '<tool_call>{"name": "todo_write", "arguments": {"todos": []}}</tool_call>',
        "No complete action tag; preserve upstream handling.",
    ],
)
def test_execution_policy_preserves_actual_actions_and_other_upstream_handling(content):
    calls = []
    result = object()

    class Agent:
        def _execute_graph_step(self, state, *, marker):
            calls.append((state, marker))
            return result

        def go_stream_events(self, prompt):
            yield {"output": "<solution>Normal answer.</solution>"}

    agent = Agent()
    before = inspect.signature(agent._execute_graph_step)
    instrument_a1_runtime_policy(agent)
    instrument_a1_runtime_policy(agent)
    state = {"messages": [AIMessage(content=content)]}
    marker = object()

    assert agent._execute_graph_step(state, marker=marker) is result
    assert inspect.signature(agent._execute_graph_step) == before
    assert calls == [(state, marker)]


def test_execution_policy_does_not_translate_unrelated_exceptions():
    class Agent:
        def _execute_graph_step(self, state):
            raise ValueError("unrelated execution failure")

        def go_stream_events(self, prompt):
            yield self._execute_graph_step({"messages": [AIMessage(content="<execute>print(1)</execute>")]})

    agent = instrument_a1_runtime_policy(Agent())

    with pytest.raises(ValueError, match="unrelated execution failure"):
        list(agent.go_stream_events("execute"))


@pytest.mark.parametrize("method_name", ["go_stream", "go_stream_events"])
def test_protocol_failure_closes_original_stream_without_retry(method_name):
    closed = []

    class Agent:
        def _execute_graph_step(self, state):
            pytest.fail("A solution without execution must never reach the execution implementation")

    def stream(self, prompt):
        try:
            self._execute_graph_step({"messages": [AIMessage(content="<solution>Report.</solution>")]})
            pytest.fail("Protocol failure must not continue generation")
            yield  # pragma: no cover
        finally:
            closed.append(True)

    setattr(Agent, method_name, stream)
    agent = instrument_a1_runtime_policy(Agent())

    events = list(getattr(agent, method_name)("summarize"))

    assert closed == [True]
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert events[0]["metadata"] == {"error_code": "agent_response_protocol_error", "retryable": False}


@pytest.mark.parametrize("state", [None, {}, {"messages": None}, {"messages": []}, {"messages": [None]}])
def test_execution_guard_preserves_missing_or_unsupported_state(state):
    class Agent:
        def _execute_graph_step(self, state):
            return state

    agent = instrument_a1_runtime_policy(Agent())

    assert agent._execute_graph_step(state=state) is state


def test_execution_guard_preserves_non_string_message_content():
    class Agent:
        def _execute_graph_step(self, state):
            return state

    agent = instrument_a1_runtime_policy(Agent())
    state = {"messages": [AIMessage(content=[{"type": "text", "text": "upstream content blocks"}])]}

    assert agent._execute_graph_step(state) is state
