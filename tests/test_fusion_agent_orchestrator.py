import pytest

from omics_assistant.agent.orchestrator import FusionAgentOrchestrator


def test_fusion_agent_orchestrator_minimum_loop_writes_csv_and_events(tmp_path):
    events = list(
        FusionAgentOrchestrator(workspace=tmp_path).stream_task(
            "analyze deterministic fixture",
            session_id="sess-orch",
            run_id="run-orch",
        )
    )

    assert [event.type for event in events] == [
        "trace",
        "plan_created",
        "plan_step_started",
        "tool_call_started",
        "execution_stdout",
        "execution_completed",
        "artifact_created",
        "plan_step_completed",
        "final_answer",
        "done",
    ]
    assert events[1].metadata["steps"][0]["id"] == "orchestrator-step-1"
    action = events[3].metadata["action_id"]
    assert action and all(event.metadata["action_id"] == action for event in events[3:7])
    assert (
        events[5].metadata.items()
        >= {"run_id": "run-orch", "ok": True, "exit_code": 0, "cancelled": False, "timed_out": False}.items()
    )
    assert events[6].metadata["path"] == "results/orchestrator_summary.csv"
    assert events[-1].metadata["ok"] is True

    artifact = tmp_path / "results/orchestrator_summary.csv"
    assert artifact.read_text(encoding="utf-8").splitlines() == [
        "metric,value",
        "controller,fusion_agent_orchestrator",
        "step_count,1",
        "message_character_count,29",
    ]


@pytest.mark.parametrize("unsafe_path", ["/tmp/result.csv", "../result.csv", "results/../result.csv", "./result.csv"])
def test_fusion_agent_orchestrator_rejects_unsafe_artifact_targets(tmp_path, unsafe_path):
    orchestrator = FusionAgentOrchestrator(workspace=tmp_path, artifact_path=unsafe_path)

    with pytest.raises(ValueError, match="safe relative path"):
        list(orchestrator.stream_task("hello"))


@pytest.mark.parametrize("error", [RuntimeError, ValueError])
def test_fusion_agent_orchestrator_failure_path_sanitizes_errors_and_marks_done_false(tmp_path, error):
    class FailingOrchestrator(FusionAgentOrchestrator):
        def _write_summary_artifact(self, message: str):  # type: ignore[override]
            raise error("executor failed api_key=sk-secret token=abc123 password=hunter2")

    events = list(FailingOrchestrator(workspace=tmp_path).stream_task("hello", session_id="sess-fail"))

    assert [event.type for event in events] == [
        "trace",
        "plan_created",
        "plan_step_started",
        "tool_call_started",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "plan_step_failed",
        "error",
        "done",
    ]
    serialized = str([event.to_dict() for event in events])
    assert "sk-secret" not in serialized
    assert "abc123" not in serialized
    assert "hunter2" not in serialized
    assert events[6].metadata["ok"] is False
    assert events[6].metadata["run_id"] == events[3].run_id
    assert all(event.metadata["action_id"] == events[3].metadata["action_id"] for event in events[3:7])
    assert events[-1].metadata["ok"] is False
    assert not (tmp_path / "results/orchestrator_summary.csv").exists()
