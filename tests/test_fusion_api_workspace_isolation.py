from __future__ import annotations

from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class WorkspaceRuntimeClient:
    def __init__(self) -> None:
        self.create_calls: list[tuple[str | None, str | None]] = []

    def create_session(self, *, workspace_path=None, session_id=None):
        self.create_calls.append((session_id, workspace_path))
        return {"session_id": session_id, "workspace_path": workspace_path}


def _login(monkeypatch, client: TestClient, *, username: str = "alice", user_id: str = "user-alice") -> str:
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
    assert response.status_code == 200, response.text
    return csrf


def _create_project(client: TestClient, csrf: str, project_id: str) -> None:
    response = client.post(
        "/chat/projects",
        json={"project_id": project_id, "title": "Scoped Project"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201, response.text


def test_local_auth_session_creation_ignores_client_workspace_and_scopes_runtime_path(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    runtime = WorkspaceRuntimeClient()
    app = create_app(runtime_client_factory=lambda: runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    csrf = _login(monkeypatch, client)
    _create_project(client, csrf, "proj-alpha")

    response = client.post(
        "/chat/sessions",
        json={
            "session_id": "sess-alpha",
            "project_id": "proj-alpha",
            "workspace_path": "../../attacker-controlled",
        },
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200, response.text
    expected = "users/user-alice/projects/proj-alpha/sessions/sess-alpha"
    assert response.json()["workspace_path"] == expected
    assert runtime.create_calls == [("sess-alpha", expected)]
    assert (tmp_path / expected).is_dir()
    assert not (tmp_path / "attacker-controlled").exists()


def test_disabled_auth_mode_preserves_explicit_workspace_path_for_dev_compatibility(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "disabled")
    runtime = WorkspaceRuntimeClient()
    app = create_app(runtime_client_factory=lambda: runtime, workspace_root=str(tmp_path))
    client = TestClient(app)

    response = client.post(
        "/chat/sessions",
        json={"session_id": "sess-dev", "workspace_path": "workspace/dev-session"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["workspace_path"] == "workspace/dev-session"
    assert runtime.create_calls == [("sess-dev", "workspace/dev-session")]


def test_session_delete_keeps_scoped_workspace_files(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    app = create_app(runtime_client_factory=lambda: WorkspaceRuntimeClient(), workspace_root=str(tmp_path))
    client = TestClient(app)
    csrf = _login(monkeypatch, client)
    _create_project(client, csrf, "proj-delete")
    response = client.post(
        "/chat/sessions",
        json={"session_id": "sess-delete", "project_id": "proj-delete"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200, response.text
    workspace = tmp_path / response.json()["workspace_path"]
    marker = workspace / "results" / "keep.csv"
    marker.parent.mkdir(parents=True)
    marker.write_text("gene,score\nBRCA1,1\n", encoding="utf-8")

    delete = client.delete("/chat/sessions/sess-delete", headers={"X-CSRF-Token": csrf})

    assert delete.status_code == 204
    assert marker.read_text(encoding="utf-8") == "gene,score\nBRCA1,1\n"
