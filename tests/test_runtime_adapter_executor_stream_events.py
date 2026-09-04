from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1ExecuteOnly:
    def go_stream(self, prompt):
        yield {"output": "<execute>print('hello')</execute>"}
        yield {"output": "<solution>finished</solution>"}


class StreamingExecutorClient:
    def __init__(self):
        self.calls = []

    def stream_execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
        self.calls.append(
            {
                "language": language,
                "profile_id": profile_id,
                "code": code,
                "workspace_path": workspace_path,
                "timeout_seconds": timeout_seconds,
            }
        )
        yield {"type": "execution_started", "content": code, "metadata": {"language": language, "profile_id": profile_id}}
        yield {"type": "execution_stdout", "content": "hello\n", "metadata": {"stream": "stdout"}}
        yield {"type": "execution_stderr", "content": "warn\n", "metadata": {"stream": "stderr"}}
        yield {"type": "execution_completed", "metadata": {"language": language, "profile_id": profile_id, "exit_code": 0, "timed_out": False, "ok": True}}


def test_runtime_adapter_yields_streaming_executor_logs_before_tool_result(tmp_path):
    executor = StreamingExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
        executor_timeout_seconds=9,
    )

    events = list(adapter.stream_message("calculate"))

    assert [event.type for event in events] == [
        "trace",
        "trace",
        "tool_call_started",
        "execution_started",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "tool_result",
        "final_answer",
        "done",
    ]
    assert executor.calls == [
        {
            "language": "python",
            "profile_id": "python-general",
            "code": "print('hello')",
            "workspace_path": str(tmp_path),
            "timeout_seconds": 9,
        }
    ]
    assert events[4].content == "hello\n"
    assert events[5].content == "warn\n"
    assert events[7].content == "hello\n"
    assert events[7].metadata["stderr"] == "warn\n"
    action_ids = {event.metadata.get("action_id") for event in events[3:8]}
    assert len(action_ids) == 1
    assert next(iter(action_ids)).startswith("action-")


def test_runtime_adapter_falls_back_to_sync_executor_when_stream_execute_is_absent(tmp_path):
    from biomni.agent.executor_client import ExecutionResult

    class SyncExecutorClient:
        def execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
            return ExecutionResult(language=language, profile_id=profile_id, stdout="sync\n", stderr="", exit_code=0)

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=SyncExecutorClient(),
    )

    events = list(adapter.stream_message("calculate"))

    assert "execution_stdout" not in [event.type for event in events]
    assert [event.type for event in events][2:6] == [
        "tool_call_started",
        "execution_started",
        "execution_completed",
        "tool_result",
    ]
    assert next(event for event in events if event.type == "tool_result").content == "sync\n"


def test_runtime_adapter_forwards_streaming_executor_error_events(tmp_path):
    class ErrorStreamingExecutorClient:
        def stream_execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
            yield {"type": "execution_started", "content": code, "metadata": {"profile_id": profile_id}}
            yield {
                "type": "error",
                "content": "Executor profile runner unavailable.",
                "metadata": {
                    "error_code": "executor_profile_runner_unavailable",
                    "retryable": False,
                    "profile_id": profile_id,
                },
            }
            yield {
                "type": "execution_completed",
                "metadata": {"profile_id": profile_id, "exit_code": -1, "timed_out": False, "ok": False},
            }

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=ErrorStreamingExecutorClient(),
    )

    events = list(adapter.stream_message("calculate"))

    assert [event.type for event in events][2:7] == [
        "tool_call_started",
        "execution_started",
        "error",
        "execution_completed",
        "tool_result",
    ]
    error = next(event for event in events if event.type == "error")
    assert error.metadata["error_code"] == "executor_profile_runner_unavailable"
    assert error.metadata["retryable"] is False
    assert error.content == "Executor profile runner unavailable."
    assert events[-1].type == "done"
    assert events[-1].metadata["ok"] is False
