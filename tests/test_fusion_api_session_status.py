from __future__ import annotations

from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import PlanApprovalRecord, RunRecord


class StatusRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-status", "workspace_path": workspace_path}


def _create_client(tmp_path, *, sqlite: bool = False):
    kwargs = {
        "runtime_client_factory": lambda: StatusRuntimeClient(),
        "workspace_root": str(tmp_path / "workspace"),
    }
    if sqlite:
        kwargs["storage_path"] = str(tmp_path / "fusion.sqlite3")
    app = create_app(**kwargs)
    return TestClient(app), app.state.storage


def test_session_listings_report_latest_run_status_lifecycle(tmp_path):
    client, storage = _create_client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-status"})

    # No runs yet -> null
    sessions = client.get("/api/v1/sessions").json()["sessions"]
    assert sessions[0]["latest_run_status"] is None
    tasks = client.get("/api/v1/projects/biomni-general-biology/tasks").json()["tasks"]
    assert tasks[0]["latest_run_status"] is None

    # Active running run -> "running"
    storage.create_run(RunRecord(id="run-1", session_id="sess-status", status="running"))
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "running"
    assert (
        client.get("/api/v1/projects/biomni-general-biology/tasks").json()["tasks"][0]["latest_run_status"] == "running"
    )
    assert (
        client.patch("/api/v1/sessions/sess-status", json={"title": "Renamed"}).json()["latest_run_status"] == "running"
    )

    # Pending plan approval on the active run -> "awaiting_approval"
    storage.save_plan_approval(
        PlanApprovalRecord(
            approval_id="apr-1",
            session_id="sess-status",
            run_id="run-1",
            status="pending",
            summary="Confirm study design",
            steps=[],
        )
    )
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "awaiting_approval"

    # Approval resolved -> back to "running"
    storage.decide_plan_approval("sess-status", "apr-1", status="approved")
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "running"

    # Failed run -> "failed"
    storage.complete_run("sess-status", "run-1", status="failed", error_summary="boom")
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "failed"

    # Subsequent completed run overrides earlier failed status -> "completed"
    storage.create_run(RunRecord(id="run-2", session_id="sess-status", status="running"))
    storage.complete_run("sess-status", "run-2", status="completed")
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "completed"

    # Cancelled run -> "cancelled"
    storage.create_run(RunRecord(id="run-3", session_id="sess-status", status="running"))
    storage.cancel_run("sess-status", "run-3", error_summary="User stopped")
    assert client.get("/api/v1/sessions").json()["sessions"][0]["latest_run_status"] == "cancelled"
    assert (
        client.get("/api/v1/projects/biomni-general-biology/tasks").json()["tasks"][0]["latest_run_status"]
        == "cancelled"
    )


def test_session_listings_report_latest_run_status_with_sqlite(tmp_path):
    client, storage = _create_client(tmp_path, sqlite=True)
    client.post("/api/v1/projects", json={"project_id": "proj-1", "title": "Project 1"})
    client.post("/api/v1/sessions", json={"session_id": "sess-a", "project_id": "proj-1"})
    client.post("/api/v1/sessions", json={"session_id": "sess-b", "project_id": "proj-1"})

    storage.create_run(RunRecord(id="run-a", session_id="sess-a", status="running"))
    storage.create_run(RunRecord(id="run-b", session_id="sess-b", status="running"))
    storage.complete_run("sess-b", "run-b", status="failed", error_summary="error")

    by_id = {
        item["id"]: item["latest_run_status"] for item in client.get("/api/v1/projects/proj-1/tasks").json()["tasks"]
    }
    assert by_id == {"sess-a": "running", "sess-b": "failed"}
