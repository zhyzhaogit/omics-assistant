import subprocess
import sys
from pathlib import Path

import pytest

from omics_assistant.agent.executor_client import ExecutorClient
from omics_assistant.agent.orchestrator import FusionAgentOrchestrator, stream_task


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
            tools={"execute_python": executor, "ask_runtime": lambda prompt: "Runtime available"},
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
        "action_id": events[2].metadata["action_id"],
        "name": "synthetic_task.csv",
        "path": "results/synthetic_task.csv",
        "mime_type": "text/csv",
        "size_bytes": 32,
    }
    assert "ask_runtime" in next(event for event in events if event.type == "plan_created").metadata["available_tools"]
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


CSV = "feature,value\nsynthetic_count,3\n"
SUCCESS = {"ok": True, "exit_code": 0, "cancelled": False, "timed_out": False}


def _run_client(tmp_path, transport):
    client = ExecutorClient("http://synthetic.invalid", stream_transport=transport)
    return list(
        FusionAgentOrchestrator(workspace=tmp_path, tools={"execute_python": client}).stream_task(
            "write csv", session_id="session-one", run_id="run-one"
        )
    )


def _assert_failed(events):
    assert [event.type for event in events][-3:] == ["plan_step_failed", "error", "done"]
    assert events[-1].metadata["ok"] is False
    assert not any(event.type in {"artifact_created", "plan_step_completed", "final_answer"} for event in events)
    assert not any(event.type == "execution_completed" and event.metadata.get("ok") for event in events)


def test_client_stream_binds_execution_to_request(tmp_path):
    calls = []

    def transport(method, url, *, json):
        calls.append(json)
        yield {"type": "execution_started", "content": json["code"]}
        result = subprocess.run(
            [sys.executable, "-I", "-c", json["code"]],
            cwd=json["workspace_path"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        yield {"type": "execution_stdout", "content": result.stdout}
        yield {"type": "execution_completed", "metadata": {**SUCCESS, "run_id": json["run_id"]}}

    events = _run_client(tmp_path, transport)
    assert calls[0]["run_id"] == "run-one"
    assert calls[0]["session_key"] == "session-one"
    action = events[2].metadata["action_id"]
    assert action and all(event.metadata["action_id"] == action for event in events[2:7])
    assert events[5].type == "execution_completed"
    assert events[5].metadata.items() >= {**SUCCESS, "run_id": "run-one"}.items()
    assert events[-1].metadata["ok"] is True
    assert events[4].content == "wrote results/synthetic_task.csv\n"
    repeated = _run_client(tmp_path, transport)
    assert repeated[2].metadata["action_id"] != action
    assert repeated[-1].metadata["ok"] is True


@pytest.mark.parametrize(
    "override",
    [
        None,
        {"exit_code": 1},
        {"exit_code": False},
        {"exit_code": None},
        {"ok": False},
        {"timed_out": True},
        {"cancelled": True},
        {"terminated": False},
        {"failed": True},
        {"run_id": "other"},
        {"session_id": "other"},
        {"action_id": "other"},
        {"session_key": "other"},
        {"unverified_run_id": True},
        {"cancelled": 0},
        {"timed_out": None},
    ],
)
def test_client_rejects_bad_receipt(tmp_path, override):
    def transport(method, url, *, json):
        yield {"type": "execution_started", "content": json["code"]}
        (tmp_path / "results").mkdir()
        (tmp_path / "results/synthetic_task.csv").write_text(CSV)
        if override is not None:
            yield {"type": "execution_completed", "metadata": {**SUCCESS, **override}}

    _assert_failed(_run_client(tmp_path, transport))


@pytest.mark.parametrize("field", ["ok", "exit_code", "cancelled", "timed_out"])
def test_client_rejects_incomplete_receipt(tmp_path, field):
    def transport(method, url, *, json):
        (tmp_path / "results").mkdir()
        (tmp_path / "results/synthetic_task.csv").write_text(CSV)
        yield {"type": "execution_completed", "metadata": {k: v for k, v in SUCCESS.items() if k != field}}

    _assert_failed(_run_client(tmp_path, transport))


@pytest.mark.parametrize("event_type", ["execution_stdout", "execution_stderr", "execution_started"])
def test_client_rejects_foreign_progress_before_valid_completion(tmp_path, event_type):
    def transport(method, url, *, json):
        (tmp_path / "results").mkdir()
        (tmp_path / "results/synthetic_task.csv").write_text(CSV)
        yield {"type": event_type, "metadata": {"action_id": "another-action"}}
        yield {"type": "execution_completed", "metadata": SUCCESS}

    events = _run_client(tmp_path, transport)
    _assert_failed(events)
    assert not any(event.type == event_type for event in events)


@pytest.mark.parametrize("output", [None, "stale", "", "feature,value\nsynthetic_count,4\n", "duplicate", "late"])
def test_client_requires_fresh_valid_output_and_final_receipt(tmp_path, output):
    target = tmp_path / "results/synthetic_task.csv"
    target.parent.mkdir()
    if output == "stale":
        target.write_text(CSV)

    def transport(method, url, *, json):
        yield {"type": "execution_started", "content": json["code"]}
        if output not in (None, "stale"):
            target.write_text(CSV if output in ("duplicate", "late") else output)
        yield {"type": "execution_completed", "metadata": SUCCESS}
        if output == "duplicate":
            yield {"type": "execution_completed", "metadata": SUCCESS}
        if output == "late":
            yield {"type": "execution_stdout", "content": "late"}

    _assert_failed(_run_client(tmp_path, transport))


@pytest.mark.parametrize("receipt", [None, {"exit_code": 2}, {"action_id": "foreign"}])
def test_mapping_executor_cannot_bypass_receipt_checks(tmp_path, receipt):
    class Executor:
        def stream_execute(self, **kwargs):
            (tmp_path / "results").mkdir()
            (tmp_path / "results/synthetic_task.csv").write_text(CSV)
            if receipt is not None:
                yield {"type": "execution_completed", "metadata": {**SUCCESS, **receipt}}

    _assert_failed(list(stream_task("csv", workspace=tmp_path, tools={"execute_python": Executor()})))
