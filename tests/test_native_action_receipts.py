"""Offline dispatch and cancellation boundaries, including urllib's HTTP parser."""

from http.client import HTTPResponse
from io import BufferedReader, BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from omics_assistant.agent.executor_client import ExecutorClient
from services.agent_runtime.app.main import create_app
from services.agent_runtime.app.native_agent import NativeAgentAdapter, SkillRegistry
from services.agent_runtime.app.native_agent.tools import _run_executor_code
from tests.test_native_agent_engine import (
    _execution_events,
    _FakeChatModel,
    _FakeStreamingExecutor,
    _make_tool_ctx,
    _native_sse,
    _parse_sse_events,
)


def truncated_response(*args, **kwargs):
    class Socket:
        def makefile(self, *args):
            return BufferedReader(BytesIO(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n40\r\ndata: {"))

    response = HTTPResponse(Socket())
    response.begin()
    return response


@pytest.mark.parametrize("terminated", [False, True])
@pytest.mark.parametrize("failure", ["open", "truncated", "503"])
def test_only_new_action_can_prove_stop(tmp_path, monkeypatch, failure, terminated):
    monkeypatch.setattr("omics_assistant.agent.executor_client.urllib_request.urlopen", truncated_response)
    dispatched = []
    probes = []

    def stream(method, url, *, json):
        dispatched.append(json["code"])
        if len(dispatched) == 1:
            yield from _execution_events(cancelled=True, namespace_reset=True)
        elif len(dispatched) > 2:
            yield from _execution_events()
        elif failure == "open":
            yield {"type": "execution_started", "metadata": {"run_id": "run"}}
        elif failure == "503":
            raise HTTPError(url, 503, "Unavailable", {}, None)
        else:
            yield from executor._default_stream_transport(method, url, json=json)

    def cancel(method, url, *, json):
        assert url.endswith("/runs/run/cancel?fence=true")
        probes.append(url)
        return {"run_id": "run", "accepted": True, "terminated": terminated, "namespace_reset": False}

    executor = ExecutorClient("http://executor.invalid", transport=cancel, stream_transport=stream)
    turns = [
        AIMessage(content="", tool_calls=[{"name": "execute_code", "args": {"code": code}, "id": code}])
        for code in ("first", "second", "retry")
    ]
    model = _FakeChatModel([*turns, AIMessage(content="success")])

    def factory(**kwargs):
        return NativeAgentAdapter(
            session_id="session",
            workspace_path=str(tmp_path),
            executor_client=executor,
            llm_factory=lambda: model,
            skill_registry=SkillRegistry(know_how_dir=str(tmp_path / "empty")),
            mcp_tools_builder=lambda **kwargs: ([], []),
        )

    with TestClient(create_app(adapter_factory=factory, title_generator=lambda _: "Test")) as client:
        client.post("/sessions", json={"session_id": "session", "workspace_path": str(tmp_path)}).raise_for_status()
        response = client.post("/sessions/session/messages/stream", json={"message": "check", "run_id": "run"})
        response.raise_for_status()
        events = _parse_sse_events(response.text)
        assert dispatched == ["first", "second"]
        assert probes and len(model.recorded_inputs) == 2
        assert events[-1]["type"] == "done" and events[-1]["metadata"]["ok"] is False
        assert not any(event["type"] == "final_answer" for event in events)
        ack = client.post("/sessions/session/runs/run/cancel").json()
        assert (ack["terminated"], ack["namespace_reset"]) == (terminated, False)


@pytest.mark.parametrize("reason", ["busy", "disk", "unknown"])
def test_only_known_admission_failures_are_recoverable_before_dispatch(tmp_path, reason):
    error = HTTPError("http://exec/execute", 503, "Unavailable", {"X-Executor-Admission": reason}, None)
    executor = _FakeStreamingExecutor(outcomes=[error])
    ctx, events = _make_tool_ctx(tmp_path, executor_client=executor)
    result = _run_executor_code(ctx, code="print(1)", language="python")
    assert len(executor.calls) == 1
    assert ctx.execution_blocked is (reason == "unknown")
    if reason != "unknown":
        assert "did not start" in result
        assert events[-1]["metadata"]["error_code"] == "executor_execution_rejected"


@pytest.mark.parametrize("sync", [False, True])
@pytest.mark.parametrize("case", [400, 403, 409, 422, 503, 502, 408, "truncated", "unverified"])
def test_dispatch_failure_recovery(tmp_path, monkeypatch, sync, case):
    monkeypatch.setattr("omics_assistant.agent.executor_client.urllib_request.urlopen", truncated_response)
    calls = []

    def transport(method, url, *, json):
        calls.append(json["code"])
        if len(calls) == 1:
            if isinstance(case, int):
                raise HTTPError(url, case, "error", {}, None)
            if case == "truncated":
                send = executor._default_transport if sync else executor._default_stream_transport
                return send(method, url, json=json)
        receipt = {"run_id": "run-test", "exit_code": 0, "timed_out": False, "cancelled": False}
        if len(calls) == 1:
            receipt["unverified_run_id"] = True
        return receipt if sync else [{"type": "execution_completed", "metadata": receipt}]

    executor = ExecutorClient("http://executor.invalid", transport=transport, stream_transport=transport)
    client = SimpleNamespace(execute=executor.execute) if sync else executor
    ctx, events = _make_tool_ctx(tmp_path, executor_client=client)
    ctx.tenant_uid = 20001
    _run_executor_code(ctx, code="first", language="python")
    recoverable = case in (400, 403, 409, 422)
    assert ctx.last_execution_ok is False
    assert ctx.execution_blocked is not recoverable
    assert events[-1]["metadata"]["error_code"] == (
        "executor_execution_rejected" if recoverable else "executor_stream_incomplete"
    )
    _run_executor_code(ctx, code="second", language="python")
    assert calls == (["first", "second"] if recoverable else ["first"])
    assert ctx.last_execution_ok is recoverable


@pytest.mark.parametrize("prior", [None, "execution_stdout", "execution_started"])
@pytest.mark.parametrize(
    "extra", [{}, {"unverified_run_id": True}, {"terminated": False}, {"run_id": None}, {"status_code": 503}]
)
def test_only_verified_initial_rejection_permits_retry(tmp_path, prior, extra):
    rejection = {"run_id": "run-test", "error_code": "executor_execution_rejected", **extra}

    def stream_execute(**kwargs):
        if prior:
            yield {"type": prior, "metadata": {"run_id": "run-test"}}
        yield {"type": "error", "metadata": rejection}

    ctx, events = _make_tool_ctx(tmp_path, executor_client=SimpleNamespace(stream_execute=stream_execute))
    _run_executor_code(ctx, code="first", language="python")
    recoverable = prior is None and not extra
    assert ctx.execution_blocked is not recoverable
    assert any(e["metadata"].get("error_code") == "executor_execution_rejected" for e in events) is recoverable


def test_initial_rejection_allows_corrected_model_turn(tmp_path):
    rejected = {"run_id": "run", "error_code": "executor_execution_rejected", "status_code": 400}
    executor = _FakeStreamingExecutor([[{"type": "error", "metadata": rejected}], _execution_events("ok")])
    turns = [
        AIMessage(content="", tool_calls=[{"name": "execute_code", "args": {"code": code}, "id": code}])
        for code in ("initial", "corrected")
    ]
    model = _FakeChatModel([*turns, AIMessage(content="verified")])
    events = _native_sse(tmp_path, model, executor, "check")
    assert events[-1]["metadata"]["ok"] is True
    assert [event["content"] for event in events if event["type"] == "final_answer"] == ["verified"]
    assert [call["code"] for call in executor.calls] == ["initial", "corrected"]
    assert not executor.cancelled_runs
