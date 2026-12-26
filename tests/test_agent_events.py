import json

import pytest

from omics_assistant.agent.events import (
    AgentEvent,
    artifact_created,
    enter_plan_mode,
    error_event,
    final_answer,
    plan_approved,
    plan_rejected,
    todo_write,
)


def test_agent_event_serializes_to_json_compatible_dict():
    event = AgentEvent(
        type="assistant_delta",
        session_id="sess-1",
        run_id="run-1",
        content="hello",
        metadata={"index": 1, "ok": True},
    )

    payload = event.to_dict()

    assert payload["type"] == "assistant_delta"
    assert payload["session_id"] == "sess-1"
    assert payload["run_id"] == "run-1"
    assert payload["content"] == "hello"
    assert payload["metadata"] == {"index": 1, "ok": True}
    assert isinstance(payload["timestamp"], str)
    json.dumps(payload)


def test_agent_event_metadata_defaults_to_empty_dict():
    event = AgentEvent(type="done")

    assert event.metadata == {}
    assert event.to_dict()["metadata"] == {}


def test_error_event_carries_stable_error_code_and_user_message():
    event = error_event(
        "runtime_unavailable",
        "Biomni runtime is unavailable.",
        session_id="sess-1",
        run_id="run-1",
        details={"retryable": True},
    )

    payload = event.to_dict()

    assert payload["type"] == "error"
    assert payload["content"] == "Biomni runtime is unavailable."
    assert payload["metadata"]["error_code"] == "runtime_unavailable"
    assert payload["metadata"]["retryable"] is True
    json.dumps(payload)


def test_artifact_created_event_validates_required_fields():
    event = artifact_created(
        name="plot.png",
        path="artifacts/plot.png",
        mime_type="image/png",
        size_bytes=123,
        session_id="sess-1",
    )

    payload = event.to_dict()

    assert payload["type"] == "artifact_created"
    assert payload["metadata"] == {
        "name": "plot.png",
        "path": "artifacts/plot.png",
        "mime_type": "image/png",
        "size_bytes": 123,
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "", "path": "artifacts/a.txt", "mime_type": "text/plain", "size_bytes": 1},
        {"name": "a.txt", "path": "", "mime_type": "text/plain", "size_bytes": 1},
        {"name": "a.txt", "path": "artifacts/a.txt", "mime_type": "", "size_bytes": 1},
        {"name": "a.txt", "path": "artifacts/a.txt", "mime_type": "text/plain", "size_bytes": -1},
    ],
)
def test_artifact_created_event_rejects_invalid_fields(kwargs):
    with pytest.raises(ValueError):
        artifact_created(**kwargs)


def test_final_answer_rejects_internal_retry_or_parser_instruction_text():
    with pytest.raises(ValueError):
        final_answer("Each response must include either <execute> or <solution>.")

    with pytest.raises(ValueError):
        final_answer("标签解析失败，请重试。")


def test_final_answer_accepts_user_visible_content():
    event = final_answer("BRCA1 helps repair DNA damage.", session_id="sess-1")

    assert event.type == "final_answer"
    assert event.content == "BRCA1 helps repair DNA damage."


def test_todo_write_event_carries_structured_payload():
    event = todo_write(
        {"mode": "create", "steps": [{"title": "Inspect matrix", "status": "in_progress"}]},
        session_id="sess-1",
        run_id="run-1",
    )

    assert event.type == "todo_write"
    assert event.metadata["payload"]["mode"] == "create"
    assert event.metadata["payload"]["steps"][0]["title"] == "Inspect matrix"
    json.dumps(event.to_dict())


def test_plan_mode_events_have_stable_approval_metadata():
    pending = enter_plan_mode(
        summary="Approve the DESeq2 plan before execution.",
        steps=[{"id": "step-1", "title": "QC counts", "status": "pending"}],
        approval_id="approval-1",
        plan_id="plan-1",
        session_id="sess-1",
        run_id="run-1",
    )

    assert pending.type == "enter_plan_mode"
    assert pending.content == "Approve the DESeq2 plan before execution."
    assert pending.metadata["approval_id"] == "approval-1"
    assert pending.metadata["plan_id"] == "plan-1"
    assert pending.metadata["steps"][0]["id"] == "step-1"

    approved = plan_approved(
        "approval-1",
        action="edit_and_resume",
        feedback="Use R DESeq2 with Control as reference",
        resumed=True,
        session_id="sess-1",
        run_id="run-1",
    )
    rejected = plan_rejected("approval-1", reason="unsafe", session_id="sess-1", run_id="run-1")

    assert approved.type == "plan_approved"
    assert approved.metadata == {
        "approval_id": "approval-1",
        "action": "edit_and_resume",
        "decision": "approved",
        "feedback": "Use R DESeq2 with Control as reference",
        "resumed": True,
        "phase": "plan_resumed",
    }
    assert rejected.type == "plan_rejected"
    assert rejected.metadata["reason"] == "unsafe"
    assert rejected.metadata["feedback"] == "unsafe"
    assert rejected.metadata["action"] == "reject"
