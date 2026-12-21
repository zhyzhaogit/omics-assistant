from __future__ import annotations

import io
import threading
from types import SimpleNamespace
from typing import TypedDict
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import pytest
from biomni.agent.a1 import A1
from biomni.agent.events import AgentEvent
from biomni.agent.runtime_client import BiomniRuntimeClient
from biomni.model.retriever import ToolRetriever
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from services.biomni_runtime.app import main as runtime_main


def _make_minimal_a1() -> A1:
    agent = A1.__new__(A1)
    agent.module2api = {}
    agent.data_lake_dict = {"dataset.csv": "Example dataset"}
    agent.library_content_dict = {"scanpy": "Single-cell analysis"}
    agent.path = "/tmp/biomni-test-missing"
    agent.timeout_seconds = 60
    agent._custom_tools = {}
    agent._custom_data = {}
    agent._custom_software = {}
    agent.use_tool_retriever = True
    agent.tool_registry = SimpleNamespace(tools=[SimpleNamespace(name="query_gene", description="Query gene")])
    agent.know_how_loader = SimpleNamespace(
        documents={},
        get_document_summaries=lambda: [{"id": "kh-1", "name": "QC Guide", "description": "QC steps"}],
        get_document_by_id=lambda doc_id: (
            {
                "id": "kh-1",
                "name": "QC Guide",
                "description": "QC steps",
                "content_without_metadata": "Check quality.",
                "metadata": {},
            }
            if doc_id == "kh-1"
            else None
        ),
    )
    agent.llm = MagicMock()
    agent._llm_source = "Custom"
    agent._llm_base_url = "http://localhost:8000/v1"
    agent._llm_api_key = "test-key"
    return agent


def test_tool_retriever_parses_multiline_indices_and_records_last_response():
    retriever = ToolRetriever()
    assert retriever.last_response is None

    multiline = (
        "TOOLS: [\n  0,\n  1\n]\n"
        "DATA_LAKE: [\n  0\n]\n"
        "LIBRARIES: [\n  0,\n  2\n]\n"
        "KNOW-HOW: [\n  0\n]"
    )
    fake_response = AIMessage(
        content=multiline,
        usage_metadata={"input_tokens": 1200, "output_tokens": 40, "total_tokens": 1240},
    )
    fake_llm = MagicMock()
    fake_llm.invoke.return_value = fake_response

    resources = {
        "tools": [{"name": "t0"}, {"name": "t1"}],
        "data_lake": [{"name": "d0"}],
        "libraries": [{"name": "l0"}, {"name": "l1"}, {"name": "l2"}],
        "know_how": [{"id": "k0", "name": "K0"}],
    }

    selected = retriever.prompt_based_retrieval("run analysis", resources, llm=fake_llm)

    assert retriever.last_response is fake_response
    assert [t["name"] for t in selected["tools"]] == ["t0", "t1"]
    assert [d["name"] for d in selected["data_lake"]] == ["d0"]
    assert [lib["name"] for lib in selected["libraries"]] == ["l0", "l2"]
    assert [k["id"] for k in selected["know_how"]] == ["k0"]

    # Non-invoke callables clear stale last_response.
    retriever.prompt_based_retrieval("run analysis", resources, llm=lambda _prompt: "TOOLS: [0]")
    assert retriever.last_response is None


def test_retrieval_cache_hit_miss_inventory_invalidation_and_usage_accounting(monkeypatch):
    monkeypatch.delenv("BIOMNI_RETRIEVER_LLM", raising=False)
    agent = _make_minimal_a1()
    agent._reset_run_usage()
    retriever = ToolRetriever()
    agent.retriever = retriever

    fake_response = AIMessage(
        content="TOOLS: [0]\nDATA_LAKE: []\nLIBRARIES: [0]\nKNOW_HOW: [0]",
        usage_metadata={"input_tokens": 12500, "output_tokens": 50, "total_tokens": 12550},
    )
    agent.llm.invoke.return_value = fake_response

    first = agent._prepare_resources_for_retrieval("Analyze   TP53\nexpression")
    assert agent.llm.invoke.call_count == 1
    assert agent._last_run_usage == {
        "generate_calls": 1,
        "input_tokens": 12500,
        "output_tokens": 50,
        "total_tokens": 12550,
        "last_input_tokens": 12500,
    }
    assert first["libraries"] == ["scanpy"]
    # Mutating returned list must not corrupt cached entry.
    first["libraries"].append("mutated")

    second = agent._prepare_resources_for_retrieval("analyze tp53 expression")
    assert agent.llm.invoke.call_count == 1
    assert second["libraries"] == ["scanpy"]
    assert agent._last_run_usage["input_tokens"] == 12500
    assert agent._last_run_usage["generate_calls"] == 1

    # Inventory change invalidates cache entry.
    agent.library_content_dict = {**agent.library_content_dict, "anndata": "Annotated data"}
    agent._prepare_resources_for_retrieval("analyze tp53 expression")
    assert agent.llm.invoke.call_count == 2
    assert agent._last_run_usage["input_tokens"] == 25000
    assert agent._last_run_usage["generate_calls"] == 2


def test_biomni_retriever_llm_env_var_lazily_builds_and_reuses_agent_config(monkeypatch):
    agent = _make_minimal_a1()
    agent.retriever = MagicMock()
    agent.retriever.last_response = None
    agent.retriever.prompt_based_retrieval.return_value = {
        "tools": [],
        "data_lake": [],
        "libraries": [],
        "know_how": [],
    }
    lightweight_llm = MagicMock(name="lightweight-llm")

    monkeypatch.setenv("BIOMNI_RETRIEVER_LLM", "gpt-4o-mini")
    with patch("biomni.agent.a1.get_llm", return_value=lightweight_llm) as mock_get_llm:
        agent._prepare_resources_for_retrieval("query one")
        agent._prepare_resources_for_retrieval("query two")

    mock_get_llm.assert_called_once()
    kwargs = mock_get_llm.call_args.kwargs
    assert kwargs["model"] == "gpt-4o-mini"
    assert kwargs["source"] == "Custom"
    assert kwargs["base_url"] == "http://localhost:8000/v1"
    assert kwargs["api_key"] == "test-key"
    for call in agent.retriever.prompt_based_retrieval.call_args_list:
        assert call.kwargs["llm"] is lightweight_llm


def _build_checkpointer_app():
    class _State(TypedDict):
        messages: list
        next_step: str | None

    graph = StateGraph(_State)
    graph.add_node("reply", lambda state: {"messages": state["messages"] + [AIMessage(content="ok")], "next_step": "end"})
    graph.add_edge(START, "reply")
    graph.add_edge("reply", END)
    saver = MemorySaver()
    app = graph.compile(checkpointer=saver)
    return app, saver


def test_go_stream_and_events_evict_memory_saver_and_reset_execution_results(monkeypatch):
    app, saver = _build_checkpointer_app()
    agent = _make_minimal_a1()
    agent.use_tool_retriever = False
    agent.app = app
    agent.checkpointer = saver
    agent._execution_results = [{"stale": True}]

    # 1. go()
    agent.go("hello go")
    assert agent._execution_results == []
    assert agent.checkpointer is saver
    assert "42" not in saver.storage
    assert not any(k[0] == "42" for k in saver.writes)
    assert not any(k[0] == "42" for k in saver.blobs)

    # 2. go_stream()
    agent.run_id = "run-stream-1"
    agent._execution_results = [{"stale": True}]
    list(agent.go_stream("hello stream"))
    assert agent._execution_results == []
    assert "run-stream-1" not in saver.storage
    assert not any(k[0] == "run-stream-1" for k in saver.writes)
    assert not any(k[0] == "run-stream-1" for k in saver.blobs)

    # 3. go_stream_events() with token streaming enabled
    monkeypatch.setenv("BIOMNI_ENABLE_A1_TOKEN_STREAMING", "1")
    agent.run_id = "run-events-1"
    agent._execution_results = [{"stale": True}]
    list(agent.go_stream_events("hello events"))
    assert agent._execution_results == []
    assert "run-events-1" not in saver.storage
    assert not any(k[0] == "run-events-1" for k in saver.writes)
    assert not any(k[0] == "run-events-1" for k in saver.blobs)

    # 4. Eviction also happens when stream() raises mid-run.
    class _FailingApp:
        def stream(self, inputs, stream_mode, config):
            app.invoke(inputs, config=config)
            assert "run-fail-1" in saver.storage
            raise RuntimeError("boom")

    agent.app = _FailingApp()
    agent.run_id = "run-fail-1"
    with pytest.raises(RuntimeError, match="boom"):
        list(agent.go_stream("fail"))
    assert "run-fail-1" not in saver.storage
    assert not any(k[0] == "run-fail-1" for k in saver.writes)
    assert not any(k[0] == "run-fail-1" for k in saver.blobs)


def test_generate_keeps_system_message_prefix_identical_across_turns():
    from tests.test_a1_generate_parsing import _extract_generate_function

    agent = _make_minimal_a1()
    generate = _extract_generate_function(agent)
    agent._todo_plan_state = []
    create = (
        '<tool_call>{"name":"TodoWrite","arguments":{"mode":"create","steps":['
        '{"title":"Inspect inputs","status":"in_progress"},'
        '{"title":"Run analysis","status":"pending"}]}}</tool_call>'
    )
    agent.llm.invoke.side_effect = [
        AIMessage(content=f"{create}<execute>print('inspected')</execute>"),
        AIMessage(content="<solution>Observed value: 1.23</solution>"),
    ]

    state = generate({"messages": [HumanMessage(content="analyze dataset")]})
    state["messages"].append(AIMessage(content="<observation>inspected value: 1.234</observation>"))
    generate(state)

    first_messages = agent.llm.invoke.call_args_list[0].args[0]
    second_messages = agent.llm.invoke.call_args_list[1].args[0]
    assert first_messages[0].content == second_messages[0].content
    assert "CURRENT NORMALIZED TODO STATE" not in second_messages[0].content
    assert isinstance(second_messages[-1], HumanMessage)
    assert "step 1: in_progress - Inspect inputs" in second_messages[-1].content
    assert "step 2: pending - Run analysis" in second_messages[-1].content
    assert "round consistently" in second_messages[-1].content


def test_runtime_delete_session_status_codes_and_active_run_protection():
    started = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def stream_message(self, message, *, files=None):
            started.set()
            release.wait(timeout=5)
            yield AgentEvent(type="done", metadata={"ok": True})

    app = runtime_main.create_app(adapter_factory=lambda **_kwargs: BlockingAdapter())
    client = TestClient(app)

    assert client.delete("/sessions/missing").status_code == 404

    assert client.post("/sessions", json={"session_id": "sess-1"}).status_code == 200
    resp = client.delete("/sessions/sess-1")
    assert resp.status_code == 204
    assert resp.content == b""
    assert client.delete("/sessions/sess-1").status_code == 404

    client.post("/sessions", json={"session_id": "sess-active"})
    result_holder: dict[str, int] = {}

    def _run_stream() -> None:
        with client.stream(
            "POST",
            "/sessions/sess-active/messages/stream",
            json={"message": "work", "run_id": "run-1"},
        ) as stream_resp:
            result_holder["status"] = stream_resp.status_code
            stream_resp.read()

    worker = threading.Thread(target=_run_stream)
    worker.start()
    assert started.wait(timeout=5)
    try:
        assert client.delete("/sessions/sess-active").status_code == 409
    finally:
        release.set()
        worker.join(timeout=5)

    assert result_holder["status"] == 200
    assert client.delete("/sessions/sess-active").status_code == 204


def test_runtime_lru_and_ttl_eviction_skip_active_runs(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(runtime_main.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("BIOMNI_RUNTIME_MAX_SESSIONS", "2")
    monkeypatch.setenv("BIOMNI_RUNTIME_SESSION_TTL_SECONDS", "50")

    class DoneAdapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(runtime_main.create_app(adapter_factory=lambda **_kwargs: DoneAdapter()))

    client.post("/sessions", json={"session_id": "s1"})
    clock[0] = 105.0
    client.post("/sessions", json={"session_id": "s2"})
    # Touch s1 so s2 becomes least recently used.
    clock[0] = 110.0
    client.post("/sessions", json={"session_id": "s1"})
    clock[0] = 115.0
    client.post("/sessions", json={"session_id": "s3"})

    assert client.delete("/sessions/s2").status_code == 404
    assert client.delete("/sessions/s1").status_code == 204
    assert client.delete("/sessions/s3").status_code == 204

    # TTL eviction on create_session and stream_message.
    clock[0] = 200.0
    client.post("/sessions", json={"session_id": "old-idle"})
    clock[0] = 230.0
    client.post("/sessions", json={"session_id": "fresh"})
    clock[0] = 260.0  # old-idle age=60 >= 50, fresh age=30 < 50
    stream_resp = client.post("/sessions/fresh/messages/stream", json={"message": "hi"})
    assert stream_resp.status_code == 200
    assert client.delete("/sessions/old-idle").status_code == 404
    assert client.delete("/sessions/fresh").status_code == 204

    # Active run is never evicted even when both MAX_SESSIONS=1 and TTL elapsed.
    started = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def stream_message(self, message, *, files=None):
            started.set()
            release.wait(timeout=5)
            yield AgentEvent(type="done", metadata={"ok": True})

    monkeypatch.setenv("BIOMNI_RUNTIME_MAX_SESSIONS", "1")
    monkeypatch.setenv("BIOMNI_RUNTIME_SESSION_TTL_SECONDS", "10")
    active_client = TestClient(runtime_main.create_app(adapter_factory=lambda **_kwargs: BlockingAdapter()))
    clock[0] = 500.0
    active_client.post("/sessions", json={"session_id": "active"})
    worker = threading.Thread(
        target=lambda: active_client.post("/sessions/active/messages/stream", json={"message": "go", "run_id": "r1"})
    )
    worker.start()
    assert started.wait(timeout=5)
    try:
        clock[0] = 600.0
        active_client.post("/sessions", json={"session_id": "newcomer"})
        assert active_client.delete("/sessions/active").status_code == 409
    finally:
        release.set()
        worker.join(timeout=5)
    assert active_client.delete("/sessions/active").status_code == 204


def test_runtime_client_delete_session_handles_204_404_and_errors():
    calls: list[tuple[str, str]] = []

    def ok_transport(method, url, *, json=None, stream=False):
        calls.append((method, url))
        return None

    client = BiomniRuntimeClient("http://runtime:8001/", transport=ok_transport)
    assert client.delete_session("sess-1") is True
    assert calls == [("DELETE", "http://runtime:8001/sessions/sess-1")]

    def not_found_transport(method, url, *, json=None, stream=False):
        raise HTTPError(url, 404, "Not Found", hdrs=None, fp=None)

    assert BiomniRuntimeClient("http://runtime:8001", transport=not_found_transport).delete_session("sess-1") is True

    def conflict_transport(method, url, *, json=None, stream=False):
        raise HTTPError(url, 409, "Conflict", hdrs=None, fp=None)

    assert BiomniRuntimeClient("http://runtime:8001", transport=conflict_transport).delete_session("sess-1") is False

    def boom_transport(method, url, *, json=None, stream=False):
        raise RuntimeError("network down")

    assert BiomniRuntimeClient("http://runtime:8001", transport=boom_transport).delete_session("sess-1") is False

    # Verify _default_transport accepts an empty 204 response body without JSONDecodeError.
    class _Empty204Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    with patch("biomni.agent.runtime_client.urllib_request.urlopen", return_value=_Empty204Response(b"")):
        assert BiomniRuntimeClient("http://runtime:8001").delete_session("sess-204") is True
