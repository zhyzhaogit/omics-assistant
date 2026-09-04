from biomni.agent.executor_client import ExecutionResult
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeStructuredToolA1:
    def __init__(self, tool_name: str, code: str):
        self.tool_name = tool_name
        self.code = code

    def go_stream_events(self, prompt):
        yield {
            "type": "tool_call_started",
            "content": self.code,
            "metadata": {"tool_name": self.tool_name},
        }
        yield {"type": "final_answer", "content": "done"}


class RecordingExecutorClient:
    def __init__(self, *, stdout: str = "ok\n", stderr: str = "", exit_code: int = 0):
        self.calls = []
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code

    def execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
        self.calls.append(
            {
                "language": language,
                "profile_id": profile_id,
                "code": code,
                "workspace_path": workspace_path,
                "timeout_seconds": timeout_seconds,
            }
        )
        return ExecutionResult(
            language=language,
            profile_id=profile_id,
            stdout=self.stdout,
            stderr=self.stderr,
            exit_code=self.exit_code,
        )


def test_runtime_adapter_routes_structured_execute_bash_to_bash_profile(tmp_path):
    executor = RecordingExecutorClient(stdout="bash stdout\n", stderr="bash stderr\n")
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: FakeStructuredToolA1("execute_bash", "echo hello"),
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
        executor_timeout_seconds=11,
    )

    events = list(adapter.stream_message("run bash"))

    assert executor.calls == [
        {
            "language": "bash",
            "profile_id": "bash-general",
            "code": "echo hello",
            "workspace_path": str(tmp_path),
            "timeout_seconds": 11,
        }
    ]
    completed = next(event for event in events if event.type == "execution_completed")
    assert completed.metadata["language"] == "bash"
    assert completed.metadata["profile_id"] == "bash-general"
    assert completed.metadata["exit_code"] == 0
    tool_result = next(event for event in events if event.type == "tool_result")
    assert tool_result.content == "bash stdout\n"
    assert tool_result.metadata["stderr"] == "bash stderr\n"


def test_runtime_adapter_routes_structured_execute_r_to_r_base_profile(tmp_path):
    executor = RecordingExecutorClient(stdout="r stdout\n")
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: FakeStructuredToolA1("execute_r", "write.csv(data.frame(x=1), 'r.csv')"),
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
    )

    events = list(adapter.stream_message("run r"))

    assert executor.calls[0]["language"] == "r"
    assert executor.calls[0]["profile_id"] == "r-base"
    assert next(event for event in events if event.type == "execution_started").metadata["profile_id"] == "r-base"


def test_runtime_adapter_sanitizes_executor_failure_outputs(tmp_path):
    executor = RecordingExecutorClient(
        stdout="",
        stderr="failed with api_key=abc123 and password=hunter2\n",
        exit_code=1,
    )
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: FakeStructuredToolA1("execute_python", "raise RuntimeError('secret')"),
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
    )

    events = list(adapter.stream_message("run python"))
    tool_result = next(event for event in events if event.type == "tool_result")
    serialized_events = "\n".join(str(event.to_dict()) for event in events)

    assert tool_result.content == "failed with <redacted> and <redacted>\n"
    assert tool_result.metadata["stderr"] == "failed with <redacted> and <redacted>\n"
    assert "abc123" not in serialized_events
    assert "hunter2" not in serialized_events
