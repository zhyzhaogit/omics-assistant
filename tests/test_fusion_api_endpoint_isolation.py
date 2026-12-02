from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class IsolationRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}


def _app(monkeypatch):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    return create_app(runtime_client_factory=lambda: IsolationRuntimeClient())


def _client(app) -> TestClient:
    return TestClient(app)


def _login(monkeypatch, client: TestClient, *, username: str, user_id: str) -> str:
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", username)
    monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", f"{username}@example.org")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "correct horse battery staple")
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", user_id)
    csrf = client.get("/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/auth/login",
        json={"username": username, "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return csrf


def _create_project(client: TestClient, csrf: str, project_id: str) -> None:
    response = client.post(
        "/chat/projects",
        json={"project_id": project_id, "title": project_id},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text


def _create_session(client: TestClient, csrf: str, *, session_id: str, project_id: str) -> dict:
    response = client.post(
        "/chat/sessions",
        json={"session_id": session_id, "project_id": project_id, "workspace_path": f"workspace/{session_id}"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_chat_routes_require_authenticated_user_in_local_mode(monkeypatch):
    client = _client(_app(monkeypatch))

    assert client.get("/chat/sessions").status_code == 401
    assert client.get("/chat/projects").status_code == 401
    assert client.get("/chat/sessions/sess-missing").status_code == 401


def test_chat_mutations_require_csrf_after_login(monkeypatch):
    app = _app(monkeypatch)
    client = _client(app)
    csrf = _login(monkeypatch, client, username="alice", user_id="user-alice")

    no_csrf = client.post("/chat/projects", json={"project_id": "proj-a", "title": "A"})
    assert no_csrf.status_code == 403

    with_csrf = client.post(
        "/chat/projects",
        json={"project_id": "proj-a", "title": "A"},
        headers={"X-CSRF-Token": csrf},
    )
    assert with_csrf.status_code == 201


def test_chat_sessions_are_owner_scoped_for_list_get_delete_and_files(monkeypatch):
    app = _app(monkeypatch)
    alice = _client(app)
    bob = _client(app)

    alice_csrf = _login(monkeypatch, alice, username="alice", user_id="user-alice")
    _create_project(alice, alice_csrf, "proj-alice")
    _create_session(alice, alice_csrf, session_id="sess-alice", project_id="proj-alice")
    register = alice.post(
        "/chat/sessions/sess-alice/files",
        json={"name": "input.txt", "path": "uploads/input.txt", "mime_type": "text/plain", "size_bytes": 5},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert register.status_code == 200

    bob_csrf = _login(monkeypatch, bob, username="bob", user_id="user-bob")

    assert [item["id"] for item in alice.get("/chat/sessions").json()["sessions"]] == ["sess-alice"]
    assert bob.get("/chat/sessions").json()["sessions"] == []
    assert bob.get("/chat/sessions/sess-alice").status_code == 404
    assert bob.get("/chat/sessions/sess-alice/files").status_code == 404
    assert bob.delete("/chat/sessions/sess-alice", headers={"X-CSRF-Token": bob_csrf}).status_code == 404

    assert alice.get("/chat/sessions/sess-alice").status_code == 200
    assert alice.get("/chat/sessions/sess-alice/files").json()["files"][0]["name"] == "input.txt"


def test_chat_projects_are_owner_scoped_for_tasks_update_and_archive(monkeypatch):
    app = _app(monkeypatch)
    alice = _client(app)
    bob = _client(app)

    alice_csrf = _login(monkeypatch, alice, username="alice", user_id="user-alice")
    _create_project(alice, alice_csrf, "proj-secret")
    _create_session(alice, alice_csrf, session_id="sess-secret", project_id="proj-secret")

    bob_csrf = _login(monkeypatch, bob, username="bob", user_id="user-bob")

    bob_projects = bob.get("/chat/projects").json()["projects"]
    assert len(bob_projects) == 1
    assert bob_projects[0]["title"] == "Omics Assistant Research"
    assert all(project["id"] != "proj-secret" for project in bob_projects)
    assert bob.get("/chat/projects/proj-secret/tasks").status_code == 404
    assert bob.patch(
        "/chat/projects/proj-secret",
        json={"title": "takeover"},
        headers={"X-CSRF-Token": bob_csrf},
    ).status_code == 404
    assert bob.delete("/chat/projects/proj-secret", headers={"X-CSRF-Token": bob_csrf}).status_code == 404

    assert alice.get("/chat/projects/proj-secret/tasks").status_code == 200


def test_chat_artifacts_runs_events_replay_and_tasks_are_owner_scoped(monkeypatch, tmp_path):
    from services.fusion_api.app.main_models import EventRecord, RunRecord, StoredFile, StoredPlanStep

    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    app = create_app(runtime_client_factory=lambda: IsolationRuntimeClient(), workspace_root=str(tmp_path))
    alice = _client(app)
    bob = _client(app)

    alice_csrf = _login(monkeypatch, alice, username="alice", user_id="user-alice")
    _create_project(alice, alice_csrf, "proj-alice")
    session = _create_session(alice, alice_csrf, session_id="sess-alice", project_id="proj-alice")
    workspace = tmp_path / session["workspace_path"] / "results"
    workspace.mkdir(parents=True)
    (workspace / "markers.csv").write_text("gene,score\nBRCA1,0.98\n", encoding="utf-8")

    storage = app.state.fusion_storage
    storage.add_file(
        "sess-alice",
        StoredFile(
            id="artifact-alice",
            name="markers.csv",
            path="results/markers.csv",
            mime_type="text/csv",
            size_bytes=22,
        ),
        kind="artifact",
    )
    storage.replace_plan_steps("sess-alice", [StoredPlanStep(id="task-alice", title="Private task")])
    storage.create_run(RunRecord(id="run-alice", session_id="sess-alice"))
    storage.append_event(
        EventRecord(
            event_id="event-alice-1",
            run_id="run-alice",
            session_id="sess-alice",
            sequence=1,
            type="trace",
            payload={"type": "trace", "content": "private"},
        )
    )

    bob_csrf = _login(monkeypatch, bob, username="bob", user_id="user-bob")

    private_routes = [
        "/chat/sessions/sess-alice/artifacts",
        "/chat/sessions/sess-alice/artifacts/tree",
        "/chat/sessions/sess-alice/artifacts/artifact-alice/preview",
        "/chat/sessions/sess-alice/artifacts/artifact-alice/content",
        "/chat/sessions/sess-alice/runs",
        "/chat/sessions/sess-alice/runs/run-alice",
        "/chat/sessions/sess-alice/events",
        "/chat/sessions/sess-alice/events?run_id=run-alice",
        "/chat/sessions/sess-alice/plan",
        "/chat/sessions/sess-alice/tasks",
        "/chat/sessions/sess-alice/projection",
    ]
    for route in private_routes:
        assert bob.get(route).status_code == 404, route

    assert bob.delete(
        "/chat/sessions/sess-alice/tasks/task-alice",
        headers={"X-CSRF-Token": bob_csrf},
    ).status_code == 404
    assert bob.post("/chat/sessions/sess-alice/replay", headers={"X-CSRF-Token": bob_csrf}).status_code == 404

    assert alice.get("/chat/sessions/sess-alice/artifacts/artifact-alice/preview").status_code == 200
    assert alice.get("/chat/sessions/sess-alice/runs/run-alice").json()["run"]["id"] == "run-alice"
    assert alice.delete(
        "/chat/sessions/sess-alice/tasks/task-alice",
        headers={"X-CSRF-Token": alice_csrf},
    ).status_code == 204


def test_phase_three_protected_endpoint_bodies_use_owner_scoped_storage_methods():
    app_dir = Path("services/fusion_api/app")
    source = "\n".join(
        (app_dir / name).read_text(encoding="utf-8")
        for name in ("main.py", "routes_projects.py", "routes_governance.py")
    )

    for marker in [
        "storage.add_file_for_user(",
        "storage.archive_task_for_user(",
        "storage.get_run_for_user(",
        "storage.list_events_for_user(",
        "storage.save_replay_for_user(",
    ]:
        assert marker in source
