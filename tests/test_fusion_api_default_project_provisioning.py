from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import DEFAULT_PROJECT_ID
from services.fusion_api.app.storage import SQLiteFusionStorage


class ProvisioningRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}


def _csrf(client: TestClient) -> str:
    return client.get("/api/v1/auth/csrf").json()["csrf_token"]


def test_local_login_provisions_one_usable_default_project(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "researcher")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "correct horse battery staple")
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", "user-researcher")
    app = create_app(
        runtime_client_factory=lambda: ProvisioningRuntimeClient(),
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    client = TestClient(app)
    csrf = _csrf(client)

    for _ in range(2):
        response = client.post(
            "/api/v1/auth/login",
            json={"username": "researcher", "password": "correct horse battery staple"},
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 200

    projects = client.get("/api/v1/projects").json()["projects"]
    assert len(projects) == 1

    session = client.post(
        "/api/v1/sessions",
        json={"session_id": "sess-first-login"},
        headers={"X-CSRF-Token": csrf},
    )
    assert session.status_code == 200, session.text
    assert session.json()["project_id"] == projects[0]["id"]

    legacy_frontend_session = client.post(
        "/api/v1/sessions",
        json={"session_id": "sess-legacy-project", "project_id": DEFAULT_PROJECT_ID},
        headers={"X-CSRF-Token": csrf},
    )
    assert legacy_frontend_session.status_code == 200, legacy_frontend_session.text
    assert legacy_frontend_session.json()["project_id"] == projects[0]["id"]


def test_registration_uses_application_storage_and_provisions_default_project(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    app = create_app(
        runtime_client_factory=lambda: ProvisioningRuntimeClient(),
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
    )
    client = TestClient(app)
    csrf = _csrf(client)

    assert app.state.storage is app.state.fusion_storage
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "new-user", "password": "StrongPass1", "display_name": "New User"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200, response.text
    projects = client.get("/api/v1/projects").json()["projects"]
    assert len(projects) == 1
    assert (
        client.post(
            "/api/v1/sessions",
            json={"session_id": "sess-new-user"},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 200
    )


def test_sqlite_default_project_provisioning_is_concurrently_idempotent(tmp_path):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.sqlite3"))

    with ThreadPoolExecutor(max_workers=8) as pool:
        projects = list(pool.map(storage.ensure_default_project, ["user-concurrent"] * 24))

    assert len({project.id for project in projects}) == 1
    assert [project.id for project in storage.list_projects_for_user("user-concurrent")] == [projects[0].id]


def test_default_projects_are_isolated_between_users(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "correct horse battery staple")
    app = create_app(
        runtime_client_factory=lambda: ProvisioningRuntimeClient(),
        storage_path=str(tmp_path / "fusion.sqlite3"),
    )
    alice = TestClient(app)
    bob = TestClient(app)

    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "alice")
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", "user-alice")
    alice_csrf = _csrf(alice)
    assert (
        alice.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "correct horse battery staple"},
            headers={"X-CSRF-Token": alice_csrf},
        ).status_code
        == 200
    )

    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", "bob")
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", "user-bob")
    bob_csrf = _csrf(bob)
    assert (
        bob.post(
            "/api/v1/auth/login",
            json={"username": "bob", "password": "correct horse battery staple"},
            headers={"X-CSRF-Token": bob_csrf},
        ).status_code
        == 200
    )

    alice_projects = alice.get("/api/v1/projects").json()["projects"]
    bob_projects = bob.get("/api/v1/projects").json()["projects"]
    assert len(alice_projects) == len(bob_projects) == 1
    assert alice_projects[0]["id"] != bob_projects[0]["id"]
    assert app.state.fusion_storage.get_project_for_user(alice_projects[0]["id"], "user-bob") is None
    assert app.state.fusion_storage.get_project_for_user(bob_projects[0]["id"], "user-alice") is None
