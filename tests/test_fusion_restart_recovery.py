import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredPlanStep
from services.fusion_api.app.storage import SQLiteFusionStorage


@pytest.mark.parametrize("initial_ack", ["pending", "rejected", "unavailable"])
def test_restart_keeps_interrupted_run_occupied_until_termination_is_confirmed(tmp_path, initial_ack):
    db = tmp_path / "restart.sqlite3"
    storage = SQLiteFusionStorage(db)
    storage.save_session(ChatSession(id="sess-restart", workspace_path="sess-restart"))
    storage.create_run(RunRecord(id="old-done", session_id="sess-restart"))
    storage.complete_run("sess-restart", "old-done", status="completed")
    storage.create_run(RunRecord(id="interrupted", session_id="sess-restart"))
    storage.replace_plan_steps("sess-restart", [StoredPlanStep(id="step", title="Still pending", order_index=0)])
    event = AgentEvent(type="trace", session_id="sess-restart", run_id="interrupted", content="started")
    storage.append_next_event(
        EventRecord(
            event_id="event-start",
            run_id="interrupted",
            session_id="sess-restart",
            sequence=0,
            type="trace",
            payload=event.to_dict(),
        )
    )
    calls = []
    terminated = False

    class Runtime:
        def cancel_run(self, session_id, run_id):
            calls.append((session_id, run_id))
            if initial_ack == "unavailable" and not terminated:
                raise OSError("Runtime unavailable")
            return {
                "accepted": initial_ack != "rejected" or terminated,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

        def stream_message(self, *args, **kwargs):
            raise AssertionError("Interrupted work must never be replayed")

    client = TestClient(create_app(runtime_client_factory=Runtime, storage_path=str(db), workspace_root=str(tmp_path)))
    interrupted = client.get("/api/v1/sessions/sess-restart/runs/interrupted").json()
    assert interrupted["run"]["status"] == "running"
    assert interrupted["run"]["ended_at"] is None
    assert calls and all(call == ("sess-restart", "interrupted") for call in calls)
    phases = [item["metadata"].get("phase") for item in interrupted["events"]]
    assert phases.count("cancellation_requested") == 1
    assert [item["sequence"] for item in interrupted["events"]] == list(range(1, len(interrupted["events"]) + 1))
    assert client.post("/api/v1/sessions/sess-restart/messages", json={"message": "new work"}).status_code == 409

    # A second restart must not duplicate the durable cancellation request or release the session.
    second = TestClient(create_app(runtime_client_factory=Runtime, storage_path=str(db), workspace_root=str(tmp_path)))
    assert second.get("/api/v1/sessions/sess-restart/runs/interrupted").json()["run"]["status"] == "running"
    terminated = True
    projection = second.get("/api/v1/sessions/sess-restart/projection").json()
    runs = {run["id"]: run for run in projection["runs"]}
    assert runs["interrupted"]["status"] == "cancelled"
    assert runs["interrupted"]["ended_at"] is not None
    assert runs["old-done"]["status"] == "completed"
    assert projection["plan"]["steps"][0]["status"] == "pending"
    detail = second.get("/api/v1/sessions/sess-restart/runs/interrupted").json()
    assert [item["metadata"].get("phase") for item in detail["events"]].count("cancellation_requested") == 1
    assert detail["events"][-1]["type"] == "run_cancelled"
    assert detail["events"][-1]["metadata"]["terminated"] is True


def test_interruption_retains_one_shot_termination_proof(tmp_path):
    calls = []

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(
                type="error",
                session_id=session_id,
                content="Lost Runtime stream",
                metadata={"error_code": "runtime_unavailable"},
            )

        def cancel_run(self, session_id, run_id):
            calls.append((session_id, run_id))
            # A retained Executor run is killed on the first request, then its
            # registry entry is removed. Later misses must not erase that proof.
            return {"accepted": len(calls) == 1, "terminated": len(calls) == 1, "namespace_reset": len(calls) == 1}

    client = TestClient(create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-proof"})
    response = client.post("/api/v1/sessions/sess-proof/messages", json={"message": "compute"})
    run = client.app.state.storage.list_runs("sess-proof")[0]
    assert run.status == "cancelled"
    detail = client.get(f"/api/v1/sessions/sess-proof/runs/{run.id}").json()
    cancellation = next(event for event in detail["events"] if event["type"] == "run_cancelled")
    assert cancellation["metadata"]["terminated"] is True
    assert cancellation["metadata"]["cancelled_by"] == "runtime_interruption"
    assert "Lost Runtime stream" in cancellation["payload"]["content"]
    assert "event: done" in response.text


@pytest.mark.parametrize(
    "error_code",
    [
        "executor_stream_incomplete",
        "executor_execution_failed",
        "executor_profile_runner_unavailable",
        "run_cancelled",
    ],
)
def test_executor_interruption_does_not_release_fusion_before_exact_termination(tmp_path, error_code):
    terminated = False
    calls = []

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="execution_started", session_id=session_id)
            yield AgentEvent(
                type="error",
                session_id=session_id,
                content="Executor termination unknown",
                metadata={"error_code": error_code},
            )
            # A model loop ending is not evidence of an executor process ending.
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

        def cancel_run(self, session_id, run_id):
            calls.append((session_id, run_id))
            return {"accepted": True, "terminated": terminated, "namespace_reset": terminated}

    db = tmp_path / "executor-interruption.sqlite3"
    client = TestClient(create_app(runtime_client_factory=Runtime, storage_path=str(db), workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-executor-interruption"})
    response = client.post("/api/v1/sessions/sess-executor-interruption/messages", json={"message": "compute"})
    run = client.app.state.storage.list_runs("sess-executor-interruption")[0]
    assert run.status == "running"
    assert calls and all(call == ("sess-executor-interruption", run.id) for call in calls)
    assert "event: done" not in response.text
    assert (
        client.post("/api/v1/sessions/sess-executor-interruption/messages", json={"message": "new work"}).status_code
        == 409
    )
    restarted = TestClient(
        create_app(runtime_client_factory=Runtime, storage_path=str(db), workspace_root=str(tmp_path))
    )
    detail = restarted.get(f"/api/v1/sessions/sess-executor-interruption/runs/{run.id}").json()
    assert detail["run"]["status"] == "running"
    assert sum(event["metadata"].get("phase") == "cancellation_requested" for event in detail["events"]) == 1
    terminated = True
    detail = restarted.get(f"/api/v1/sessions/sess-executor-interruption/runs/{run.id}").json()
    assert detail["run"]["status"] == "cancelled"
    assert detail["events"][-1]["metadata"]["terminated"] is True
