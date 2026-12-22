from biomni.agent.executor_client import ExecutionResult
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter


class FakeA1ExecuteOnly:
    def go_stream(self, prompt):
        yield {"output": "<execute>print(2 + 2)</execute>"}
        yield {"output": "<solution>calculated</solution>"}


class FakeExecutorClient:
    def __init__(self):
        self.calls = []

    def execute(self, *, language, code, workspace_path, timeout_seconds):
        self.calls.append(
            {"language": language, "code": code, "workspace_path": workspace_path, "timeout_seconds": timeout_seconds}
        )
        return ExecutionResult(language=language, stdout="4\n", stderr="", exit_code=0, timed_out=False)


def test_runtime_adapter_emits_executor_events_when_executor_client_is_configured(tmp_path):
    executor = FakeExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
        executor_timeout_seconds=7,
    )

    events = list(adapter.stream_message("calculate"))

    assert [event.type for event in events] == [
        "trace",
        "trace",
        "tool_call_started",
        "execution_started",
        "execution_completed",
        "tool_result",
        "final_answer",
        "done",
    ]
    assert executor.calls == [
        {"language": "python", "code": "print(2 + 2)", "workspace_path": str(tmp_path), "timeout_seconds": 7}
    ]
    assert events[3].metadata["language"] == "python"
    assert events[4].metadata["exit_code"] == 0
    assert events[4].metadata["timed_out"] is False
    assert events[5].content == "4\n"
    assert events[5].metadata["ok"] is True


def test_runtime_adapter_marks_truncated_executor_output_in_tool_result_metadata(tmp_path):
    class TruncatingExecutorClient:
        def execute(self, *, language, code, workspace_path, timeout_seconds):
            return ExecutionResult(
                language=language,
                stdout="x\n[truncated]\n",
                stderr="err\n[truncated]\n",
                exit_code=0,
                timed_out=False,
                stdout_truncated=True,
                stderr_truncated=True,
            )

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=TruncatingExecutorClient(),
    )

    events = list(adapter.stream_message("calculate"))
    tool_result = next(event for event in events if event.type == "tool_result")

    assert tool_result.metadata["stdout_truncated"] is True
    assert tool_result.metadata["stderr_truncated"] is True


def test_runtime_adapter_correlates_executor_action_events_with_action_id(tmp_path):
    executor = FakeExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
    )

    events = list(adapter.stream_message("calculate"))
    action_events = [
        event for event in events if event.type in {"execution_started", "execution_completed", "tool_result"}
    ]
    action_ids = {event.metadata.get("action_id") for event in action_events}

    assert len(action_ids) == 1
    assert next(iter(action_ids)).startswith("action-")
    assert all(event.metadata["run_id"] == "run-1" for event in action_events)


def test_runtime_adapter_marks_run_failed_when_executor_action_fails(tmp_path):
    class FailingExecutorClient:
        def execute(self, *, language, code, workspace_path, timeout_seconds):
            return ExecutionResult(
                language=language,
                stdout="",
                stderr="IndentationError: unexpected indent\n",
                exit_code=1,
                timed_out=False,
            )

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=FailingExecutorClient(),
    )

    events = list(adapter.stream_message("calculate"))

    assert next(event for event in events if event.type == "execution_completed").metadata["ok"] is False
    assert events[-1].type == "done"
    assert events[-1].metadata["ok"] is False


def test_runtime_adapter_skips_external_executor_without_workspace_instead_of_false_error():
    class FakeA1LegacyExecuted:
        def go_stream(self, prompt):
            yield {"output": "<execute>print(2 + 2)</execute>"}
            yield {"output": "<observation>4</observation>"}
            yield {"output": "<solution>calculated</solution>"}

    executor = FakeExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1LegacyExecuted,
        session_id="sess-1",
        run_id="run-1",
        executor_client=executor,
    )

    events = list(adapter.stream_message("calculate"))

    assert executor.calls == []
    assert "error" not in [event.type for event in events]
    assert [event.type for event in events] == [
        "trace",
        "trace",
        "tool_call_started",
        "trace",
        "tool_result",
        "final_answer",
        "done",
    ]
    skipped = events[3]
    assert skipped.metadata["phase"] == "executor_skipped"
    assert skipped.metadata["reason"] == "workspace_path_missing"
    assert events[-1].metadata["ok"] is True


def test_runtime_adapter_includes_executor_profile_id_in_execution_events(tmp_path):
    class ProfiledExecutorClient:
        def execute(self, *, language, code, workspace_path, timeout_seconds, profile_id=None):
            return ExecutionResult(
                language=language,
                stdout="4\n",
                stderr="",
                exit_code=0,
                timed_out=False,
                profile_id="python-general",
            )

    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1ExecuteOnly,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=ProfiledExecutorClient(),
    )

    events = list(adapter.stream_message("calculate"))

    assert (
        next(event for event in events if event.type == "execution_started").metadata["profile_id"] == "python-general"
    )
    assert (
        next(event for event in events if event.type == "execution_completed").metadata["profile_id"]
        == "python-general"
    )
    assert next(event for event in events if event.type == "tool_result").metadata["profile_id"] == "python-general"


def test_runtime_adapter_does_not_bypass_a1_for_simple_python_arithmetic(tmp_path):
    class A1DecidesDirectAnswer:
        prompts: list[str] = []

        def go_stream(self, prompt):
            type(self).prompts.append(prompt)
            yield {"output": "<solution>模型决定直接回答：6</solution>"}

    class ExecutorShouldNotRun:
        calls: list[dict[str, object]] = []

        def execute(self, **kwargs):  # pragma: no cover - regression guard
            self.calls.append(kwargs)
            raise AssertionError("runtime adapter must not force direct arithmetic execution")

    executor = ExecutorShouldNotRun()
    adapter = BiomniRuntimeAdapter(
        a1_factory=A1DecidesDirectAnswer,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
        executor_timeout_seconds=5,
    )

    events = list(adapter.stream_message("使用python计算2+4"))

    assert executor.calls == []
    assert A1DecidesDirectAnswer.prompts
    assert all(event.metadata.get("phase") != "direct_python_calculation" for event in events)
    assert all(event.metadata.get("tool_name") != "direct_python_calculation" for event in events)
    assert events[-2].type == "final_answer"
    assert events[-2].content == "模型决定直接回答：6"
    assert events[-1].metadata["ok"] is True


def test_runtime_adapter_does_not_bypass_a1_for_simple_python_pi_alias(tmp_path):
    class A1DecidesPiAnswer:
        prompts: list[str] = []

        def go_stream(self, prompt):
            type(self).prompts.append(prompt)
            yield {"output": "<solution>π ≈ 3.141592653589793</solution>"}

    class ExecutorShouldNotRun:
        def execute(self, **kwargs):  # pragma: no cover - regression guard
            raise AssertionError("runtime adapter must not force direct pi execution")

    adapter = BiomniRuntimeAdapter(
        a1_factory=A1DecidesPiAnswer,
        session_id="sess-1",
        workspace_path=str(tmp_path),
        executor_client=ExecutorShouldNotRun(),
    )

    events = list(adapter.stream_message("使用python计算pai"))

    assert A1DecidesPiAnswer.prompts
    assert all(event.metadata.get("phase") != "direct_python_calculation" for event in events)
    assert events[-2].type == "final_answer"
    assert events[-2].content == "π ≈ 3.141592653589793"
    assert events[-1].metadata["ok"] is True


def test_runtime_adapter_executes_and_reports_first_block_of_multi_action_response(tmp_path):
    class MultiActionA1:
        def go_stream(self, prompt):
            yield {"output": "<execute>print(2 + 2)</execute><execute>print(999)</execute>"}
            yield {"output": "<solution>calculated</solution>"}

    executor = FakeExecutorClient()
    adapter = BiomniRuntimeAdapter(
        a1_factory=MultiActionA1,
        session_id="sess-1",
        run_id="run-1",
        workspace_path=str(tmp_path),
        executor_client=executor,
    )
    events = list(adapter.stream_message("calculate"))
    call = next(event for event in events if event.type == "tool_call_started")
    execution = next(event for event in events if event.type == "execution_started")

    assert call.content == "print(2 + 2)"
    assert execution.content == call.content == executor.calls[0]["code"]
    assert len(executor.calls) == 1
