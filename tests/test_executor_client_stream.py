import pytest

from omics_assistant.agent.executor_client import ExecutionStreamEvent, ExecutorClient


def test_executor_client_stream_execute_posts_stream_request_and_preserves_order():
    calls = []

    def stream_transport(method, url, *, json=None):
        calls.append((method, url, json))
        yield {"type": "execution_started", "content": "print(2+2)", "metadata": {"profile_id": "python-general"}}
        yield {"type": "execution_stdout", "content": "4\n", "metadata": {"stream": "stdout"}}
        yield {"type": "execution_completed", "metadata": {"exit_code": 0, "timed_out": False, "ok": True}}

    client = ExecutorClient("http://executor:8010", stream_transport=stream_transport)

    events = list(
        client.stream_execute(
            language="python",
            profile_id="python-general",
            code="print(2+2)",
            workspace_path="/work/sess",
            timeout_seconds=5,
        )
    )

    assert calls == [
        (
            "POST",
            "http://executor:8010/execute/stream",
            {
                "language": "python",
                "profile_id": "python-general",
                "code": "print(2+2)",
                "workspace_path": "/work/sess",
                "timeout_seconds": 5,
            },
        )
    ]
    assert [event.type for event in events] == ["execution_started", "execution_stdout", "execution_completed"]
    assert all(isinstance(event, ExecutionStreamEvent) for event in events)
    assert events[1].content == "4\n"
    assert events[-1].metadata["ok"] is True


@pytest.mark.parametrize(
    "event_type", ["execution_started", "execution_stdout", "execution_stderr", "execution_completed"]
)
@pytest.mark.parametrize("field", ["run_id", "session_id"])
@pytest.mark.parametrize("location", ["top", "metadata", "typed"])
def test_stream_rejects_conflicting_identity_before_yield(event_type, field, location):
    identity = {"run_id": "run-1", "session_id": "sess-1"}
    event = {"type": event_type, **identity, "metadata": identity}
    target = event if location == "top" else event["metadata"]
    target[field] = "other"
    if location == "typed":
        event = ExecutionStreamEvent(type=event_type, metadata=identity)
    client = ExecutorClient("http://executor.invalid", stream_transport=lambda *args, **kwargs: [event])
    events = client.stream_execute(
        language="python",
        code="pass",
        workspace_path="/work",
        timeout_seconds=5,
        run_id="run-1",
        session_key="sess-1",
    )
    with pytest.raises(ValueError, match=field):
        next(events)


def test_stream_accepts_matching_identity_and_unlabelled_output():
    events = [
        {"type": "execution_started", "metadata": {"run_id": "run-1"}, "session_id": "sess-1"},
        {"type": "execution_stdout", "content": "4\n", "metadata": {"stream": "stdout"}},
        ExecutionStreamEvent(type="execution_completed", metadata={"run_id": "run-1", "exit_code": 0, "ok": False}),
    ]
    client = ExecutorClient("http://executor.invalid", stream_transport=lambda *args, **kwargs: events)
    started, output, completed = client.stream_execute(
        language="python",
        code="print(4)",
        workspace_path="/work",
        timeout_seconds=5,
        run_id="run-1",
        session_key="sess-1",
    )
    assert started.type == "execution_started"
    assert output.content == "4\n"
    assert completed.metadata["ok"] is False
