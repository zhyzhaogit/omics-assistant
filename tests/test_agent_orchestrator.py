from pathlib import Path

from biomni.agent.orchestrator import stream_task


class FakeStreamingPythonExecutor:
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
        output = Path(workspace_path) / "results" / "synthetic_task.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("feature,value\nsynthetic_count,3\n", encoding="utf-8")
        yield {
            "type": "execution_started",
            "content": code,
            "metadata": {"language": language, "profile_id": profile_id},
        }
        yield {
            "type": "execution_stdout",
            "content": "wrote results/synthetic_task.csv\n",
            "metadata": {"stream": "stdout"},
        }
        yield {"type": "execution_completed", "metadata": {"exit_code": 0, "timed_out": False, "ok": True}}


def test_stream_task_runs_controlled_python_csv_task(tmp_path):
    executor = FakeStreamingPythonExecutor()

    events = list(
        stream_task(
            "create the controlled CSV artifact",
            workspace=tmp_path,
            tools={"execute_python": executor, "ask_biomni_a1": lambda prompt: "A1 remains available"},
            session_id="sess-orch",
            run_id="run-orch",
        )
    )

    assert [event.type for event in events] == [
        "plan_created",
        "plan_step_started",
        "tool_call_started",
        "execution_started",
        "execution_stdout",
        "execution_completed",
        "artifact_created",
        "plan_step_completed",
        "final_answer",
        "done",
    ]
    assert executor.calls[0]["language"] == "python"
    assert executor.calls[0]["workspace_path"] == str(tmp_path)
    assert "results/synthetic_task.csv" in executor.calls[0]["code"]
    assert (tmp_path / "results" / "synthetic_task.csv").read_text(
        encoding="utf-8"
    ) == "feature,value\nsynthetic_count,3\n"
    artifact = next(event for event in events if event.type == "artifact_created")
    assert artifact.metadata == {
        "name": "synthetic_task.csv",
        "path": "results/synthetic_task.csv",
        "mime_type": "text/csv",
        "size_bytes": 32,
    }
    assert (
        "ask_biomni_a1" in next(event for event in events if event.type == "plan_created").metadata["available_tools"]
    )
    assert events[-2].content == "Created results/synthetic_task.csv with deterministic synthetic results."
    assert events[-1].metadata == {"ok": True}


class SecretFailingExecutor:
    def stream_execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
        raise RuntimeError("api_key=sk-test-secret failed")
        yield  # pragma: no cover


def test_stream_task_sanitizes_executor_errors(tmp_path):
    events = list(
        stream_task(
            "create controlled csv",
            workspace=tmp_path,
            tools={"execute_python": SecretFailingExecutor()},
            session_id="sess-orch",
            run_id="run-orch",
        )
    )

    assert [event.type for event in events][-3:] == ["plan_step_failed", "error", "done"]
    error = next(event for event in events if event.type == "error")
    assert error.metadata["error_code"] == "orchestrator_execution_error"
    assert "sk-test-secret" not in error.content
    assert "<redacted>" in error.content
    assert events[-1].metadata == {"ok": False}
