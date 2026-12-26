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
