"""Exercise worker startup failures through the HTTP and SSE entry points."""

import json
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession

SESSION = "/api/v1/sessions/chat"


def _client(tmp_path, runtime):
    return TestClient(
        create_app(
            storage_path=str(tmp_path / "runs.sqlite3"),
            workspace_root=str(tmp_path / "workspace"),
            runtime_client_factory=lambda: runtime,
            executor_client_factory=object,
            run_watchdog_interval_seconds=0,
        )
    )


def _answer():
    return [AgentEvent(type="final_answer", content="Finished"), AgentEvent(type="done", metadata={"ok": True})]


@contextmanager
def _broken_context():
    raise OSError("worker connection unavailable")
    yield


def _inject(client, patch, phase):
    manager = client.app.state.run_manager
    if phase == "start":
        patch.setattr(manager, "start_run", Mock(side_effect=OSError("worker unavailable")))
    else:
        patch.setattr(manager, "_worker_context", _broken_context)


def _events(response):
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]


def _assert_failed(storage, run, code):
    assert run.status == "failed"
    error, done = storage.list_events(run.session_id, run.id)
    assert error.type == "error" and error.metadata["error_code"] == code
    assert done.type == "done" and done.metadata["ok"] is False


@pytest.mark.parametrize("phase", ["start", "enter"])
def test_message_start_failure_is_replayable_and_releases_session(tmp_path, monkeypatch, phase):
    runtime = Mock()
    runtime.stream_message.return_value = _answer()
    with _client(tmp_path, runtime) as client:
        storage = client.app.state.storage
        storage.save_session(ChatSession(id="chat", workspace_path="chat"))
        with monkeypatch.context() as patch:
            _inject(client, patch, phase)
            response = client.post(f"{SESSION}/messages", json={"message": "first"})
        runtime.stream_message.assert_not_called()
        [run] = storage.list_runs("chat")
        _assert_failed(storage, run, "worker_start_failed")
        replay = _events(client.get(f"{SESSION}/runs/{run.id}/stream"))
        assert [event["type"] for event in replay] == ["error", "done"]
        if phase == "start":
            assert response.status_code == 503
        else:
            assert _events(response) == replay

        retry = _events(client.post(f"{SESSION}/messages", json={"message": "retry"}))
        assert retry[-1]["metadata"]["ok"] is True
        assert storage.get_run_status("chat", retry[-1]["run_id"]) == "completed"


@pytest.mark.parametrize("reason", ["resource_read", "wire_size", "io_size"])
def test_skill_freeze_failure_finishes_before_dispatch_and_allows_retry(tmp_path, monkeypatch, reason):
    root = tmp_path / "library"
    refs = root / "review" / "references"
    refs.mkdir(parents=True)
    (refs.parent / "SKILL.md").write_text("# Review")
    resource = refs / "notes.txt"
    resource.write_text("Read the table.")
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(root))
    runtime = Mock()
    runtime.stream_message.return_value = _answer()
    with _client(tmp_path, runtime) as client:
        storage = client.app.state.storage
        storage.save_session(ChatSession(id="chat", workspace_path="chat"))
        with monkeypatch.context() as patch:
            if reason == "resource_read":
                patch.setattr("services.skill_snapshot._freeze_resource", Mock(side_effect=OSError(str(resource))))
            elif reason == "wire_size":
                patch.setattr("services.skill_snapshot.MAX_SNAPSHOT_BYTES", 10)
            else:
                with resource.open("wb") as stream:
                    stream.truncate(9 * 1024 * 1024)
            response = client.post(f"{SESSION}/messages", json={"message": "check"})
        assert str(root) not in response.text
        assert "worker_start_failed" in response.text
        if reason == "io_size":
            assert "read limit" in response.text
        [run] = storage.list_runs("chat")
        _assert_failed(storage, run, "worker_start_failed")
        assert not storage.has_cancellation_request("chat", run.id)
        runtime.stream_message.assert_not_called()
        runtime.cancel_run.assert_not_called()
        resource.write_text("Ready")
        retry = _events(client.post(f"{SESSION}/messages", json={"message": "try again"}))
        assert retry[-1]["metadata"]["ok"] is True


@pytest.mark.parametrize("phase", ["start", "enter", "disconnected", "invalid_ack"])
def test_restart_resume_failure_preserves_original_approval_for_retry(tmp_path, monkeypatch, phase):
    runtime = Mock()
    runtime.stream_message.return_value = [
        enter_plan_mode(summary="Plan", steps=[{"id": "one", "title": "Check"}], approval_id="review"),
        AgentEvent(type="done", metadata={"ok": True}),
    ]
    with _client(tmp_path, runtime) as client:
        storage = client.app.state.storage
        storage.save_session(ChatSession(id="chat", workspace_path="chat"))
        _events(client.post(f"{SESSION}/messages", json={"message": "plan"}))
        approval = storage.get_plan_approval("chat")
        assert approval.status == "pending"
        rid = approval.run_id
        checkpoint = storage.get_run_checkpoint("chat", rid)
        assert checkpoint["approval_id"] == "review"
        events = storage.list_events("chat", rid)
        assert any(event.type == "enter_plan_mode" for event in events)

    restarted = Mock()
    restarted.decide_plan_approval = Mock(return_value={"accepted": False, "resumed": False})
    restarted.resume_run.return_value = _answer()
    path = f"{SESSION}/runs/{rid}"
    decision = {"approval_id": "review", "action": "approve"}
    with _client(tmp_path, restarted) as client:
        storage = client.app.state.storage
        with monkeypatch.context() as patch:
            if phase == "disconnected":
                patch.setattr(restarted, "decide_plan_approval", Mock(side_effect=TimeoutError("connection lost")))
            elif phase == "invalid_ack":
                patch.setattr(restarted, "decide_plan_approval", Mock(return_value={"accepted": "false"}))
            else:
                _inject(client, patch, phase)
            assert client.post(f"{path}/plan-approval", json=decision).status_code == 503
        restarted.resume_run.assert_not_called()
        assert storage.get_run_status("chat", rid) == "awaiting_approval"
        assert storage.get_plan_approval("chat") == approval
        assert storage.get_run_checkpoint("chat", rid) == checkpoint
        assert storage.list_events("chat", rid) == events

        retry = client.post(f"{path}/plan-approval", json=decision)
        assert retry.status_code == 200 and retry.json()["resumed"] is True
        replay = _events(client.get(f"{path}/stream"))
        assert [event["type"] for event in replay].count("plan_approved") == 1
        assert storage.get_run_status("chat", rid) == "completed"
        assert client.post(f"{path}/plan-approval", json=decision).status_code == 409
        restarted.decide_plan_approval.assert_called_with("chat", rid, "review", "release", feedback=None)
        restarted.resume_run.assert_called_once()
        assert restarted.resume_run.call_args.kwargs["approval_id"] == approval.approval_id


def test_protocol_context_failure_persists_empty_stage_receipt(tmp_path, monkeypatch):
    with _client(tmp_path, object()) as client:
        _inject(client, monkeypatch, "enter")
        response = client.post(
            "/api/v1/protocols/clinical_survival_cox_km/launch",
            json={"use_demo_cohort": True, "run_synchronously": True},
        )
        assert response.status_code == 200
        result = response.json()
        assert result["status"] == "failed"
        storage = client.app.state.storage
        run = storage.get_run(result["session_id"], result["run_id"])
        _assert_failed(storage, run, "protocol_failed")
        assert "worker connection unavailable" in run.error_summary
        assert run.metadata["protocol_execution"]["stages"] == []


def test_truncated_delta_preserves_termination_without_publishing_draft(tmp_path):
    runtime = Mock()
    runtime.stream_message.return_value = [AgentEvent(type="assistant_delta", content="draft")]
    runtime.cancel_run.return_value = {"accepted": True, "terminated": True, "namespace_reset": True}
    with _client(tmp_path, runtime) as client:
        storage = client.app.state.storage
        storage.save_session(ChatSession(id="chat", workspace_path="chat"))
        _events(client.post(f"{SESSION}/messages", json={"message": "compute"}))
        [run] = storage.list_runs("chat")
        assert run.status == "cancelled"
        assert all(message.role != "assistant" for message in storage.get_session("chat").messages)
        replay = _events(client.get(f"{SESSION}/runs/{run.id}/stream"))
        assert any(event["type"] == "assistant_delta" and event["content"] == "draft" for event in replay)
        [receipt] = [event["metadata"] for event in replay if event["type"] == "run_cancelled"]
        assert receipt["terminated"] is True and receipt["namespace_reset"] is True
        assert replay[-1]["type"] == "done" and replay[-1]["metadata"]["ok"] is False
