import json

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import retry_workspace_path
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, PlanApprovalRecord, RunRecord

SESSION = "/api/v1/sessions/chat"
RUN = f"{SESSION}/runs/work"


class Runtime:
    def __init__(self):
        self.terminated = False
        self.cancellations = []
        self.approval_calls = []

    def cancel_run(self, session_id, run_id, **kwargs):
        self.cancellations.append((session_id, run_id))
        return {"accepted": True, "terminated": self.terminated, "namespace_reset": False}

    def decide_plan_approval(self, *args, **kwargs):
        self.approval_calls.append("decide")
        return {"accepted": False, "resumed": False}

    def resume_run(self, session_id, run_id, **kwargs):
        self.approval_calls.append("resume")
        yield AgentEvent(type="final_answer", session_id=session_id, run_id=run_id, content="Resumed")


def _client(tmp_path, runtime):
    app = create_app(
        runtime_client_factory=lambda: runtime,
        storage_path=str(tmp_path / "chat.sqlite3"),
        workspace_root=str(tmp_path),
        run_watchdog_interval_seconds=0,
    )
    return TestClient(app, raise_server_exceptions=False)


def _session(client):
    storage = client.app.state.storage
    storage.save_session(ChatSession(id="chat", workspace_path="chat"))
    return storage


def _request_cancel(client, path=RUN):
    response = client.post(f"{path}/cancel")
    assert response.status_code == 202
    assert response.json()["accepted"] is True
    assert response.json()["terminated"] is False


@pytest.mark.parametrize("failure", [TimeoutError, ConnectionError])
def test_accepted_cancel_survives_failed_runtime_probes(tmp_path, failure):
    class LostAckRuntime(Runtime):
        def cancel_run(self, session_id, run_id, **kwargs):
            if self.cancellations and not self.terminated:
                raise failure("Runtime acknowledgement unavailable")
            return super().cancel_run(session_id, run_id)

        def stream_message(self, session_id, message, *, run_id, **kwargs):
            # Complete the HTTP cancellation before the worker observes the stream ending.
            if message == "compute":
                self.cancel_response = client.post(f"{SESSION}/runs/{run_id}/cancel")
            yield AgentEvent(type="error", session_id=session_id, metadata={"error_code": "run_cancelled"})
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    runtime = LostAckRuntime()
    with _client(tmp_path, runtime) as client:
        storage = _session(client)
        stream = client.post(f"{SESSION}/messages", json={"message": "compute"})
        assert stream.status_code == 200
        assert runtime.cancel_response.status_code == 202
        assert runtime.cancel_response.json()["accepted"] is True
        assert runtime.cancel_response.json()["terminated"] is False
        run = storage.list_runs("chat")[0]
        next_chat = client.post(f"{SESSION}/messages", json={"message": "next"})
        assert (run.status, next_chat.status_code) == ("running", 409)
        assert "event: done" not in stream.text
        runtime.terminated = True
        assert client.get(f"{SESSION}/runs/{run.id}").json()["run"]["status"] == "cancelled"


@pytest.fixture
def pending_cancel(tmp_path):
    runtime = Runtime()
    with _client(tmp_path, runtime) as client:
        storage = _session(client)
        storage.create_run(RunRecord(id="work", session_id="chat", status="awaiting_approval"))
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="plan",
                session_id="chat",
                run_id="work",
                status="pending",
                summary="Compute",
                steps=[{"id": "s1", "title": "Compute"}],
            )
        )
        storage.save_run_checkpoint(
            "chat", "work", {"version": 1, "session_id": "chat", "run_id": "work", "message": "Compute"}
        )
        _request_cancel(client)
    runtime.cancellations.clear()
    return runtime


def test_restart_retries_cancel_before_preserving_pending_checkpoint(tmp_path, pending_cancel):
    pending_cancel.terminated = True
    with _client(tmp_path, pending_cancel) as client:
        # Reading run detail would itself retry cancellation and mask a missed startup retry.
        assert ("chat", "work") in pending_cancel.cancellations
        assert client.app.state.storage.get_run("chat", "work").status == "cancelled"


def test_restart_blocks_approval_and_resume_while_cancel_pending(tmp_path, pending_cancel):
    with _client(tmp_path, pending_cancel) as client:
        response = client.post(f"{RUN}/plan-approval", json={"approval_id": "plan", "action": "approve"})
        assert response.status_code == 409
        assert not pending_cancel.approval_calls
        approval = client.app.state.storage.get_plan_approval("chat")
        assert approval is None or approval.status != "approved"


def test_direct_cancel_replays_termination_and_reconciliation_failure_after_restart(tmp_path, monkeypatch):
    def broken_reconciliation(*args, **kwargs):
        raise OSError("Partial result unavailable")

    runtime = Runtime()
    runtime.terminated = True
    scratch = retry_workspace_path(tmp_path / "chat", "work")
    scratch.mkdir(parents=True)
    (scratch / "partial.csv").write_bytes(b"result")
    with monkeypatch.context() as patch:
        patch.setattr("services.fusion_api.app.main._reconcile_workspace_artifacts", broken_reconciliation)
        with _client(tmp_path, runtime) as client:
            _session(client).create_run(RunRecord(id="work", session_id="chat", metadata={"retry_run_id": "original"}))
            response = client.post(f"{RUN}/cancel")

    with _client(tmp_path, runtime) as restarted:
        detail = restarted.get(RUN).json()
        assert detail["run"]["status"] == "cancelled"
        assert (scratch / "partial.csv").read_bytes() == b"result"
        replay = restarted.get(f"{RUN}/stream")
        assert replay.status_code == 200
        events = [json.loads(line[6:]) for line in replay.iter_lines() if line.startswith("data: ")]
        assert response.status_code == 202, events
        [receipt] = [event for event in events if event["type"] == "run_cancelled"]
        assert receipt["run_id"] == "work"
        assert receipt["session_id"] == "chat"
        assert receipt["metadata"]["terminated"] is response.json()["terminated"] is True
        assert receipt["metadata"]["cancelled_by"] == "user"
        assert any(
            event["run_id"] == "work" and (event["type"] == "error" or "failed" in event["metadata"].get("phase", ""))
            for event in events
        )


def test_first_projection_settling_cancel_includes_partial_artifact(tmp_path):
    runtime = Runtime()
    with _client(tmp_path, runtime) as client:
        _session(client).create_run(RunRecord(id="work", session_id="chat"))
        _request_cancel(client)
        output = tmp_path / "chat/results/partial.csv"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("value\n1\n")
        runtime.terminated = True
        projection = client.get(f"{SESSION}/projection").json()
        assert projection["runs"][0]["status"] == "cancelled"
        events = client.app.state.storage.list_events("chat", "work")
        artifact = next(event.metadata for event in events if event.type == "artifact_created")
        assert artifact["name"] == "partial.csv"
        assert artifact["path"] in [item["path"] for item in projection["artifacts"]]


def test_executor_interruption_preserves_cancellation_source(tmp_path):
    class InterruptedRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="error", session_id=session_id, metadata={"error_code": "executor_stream_incomplete"})
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    runtime = InterruptedRuntime()
    runtime.terminated = True
    with _client(tmp_path, runtime) as client:
        storage = _session(client)
        response = client.post(f"{SESSION}/messages", json={"message": "compute"})
        assert response.status_code == 200
        run = storage.list_runs("chat")[0]
        events = client.get(f"{SESSION}/runs/{run.id}").json()["events"]
        request = next(event for event in events if event["metadata"].get("phase") == "cancellation_requested")
        [receipt] = [event for event in events if event["type"] == "run_cancelled"]
        assert receipt["metadata"]["terminated"] is True
        assert receipt["metadata"]["cancelled_by"] == request["metadata"]["cancelled_by"] == "runtime_interruption"
