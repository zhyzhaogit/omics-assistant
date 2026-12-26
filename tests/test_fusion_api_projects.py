from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class ProjectRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(**kwargs):
    return TestClient(create_app(runtime_client_factory=lambda: ProjectRuntimeClient(), **kwargs))


def test_fusion_api_exposes_default_project_and_project_scoped_tasks():
    client = _client()

    projects = client.get("/api/v1/projects")

    assert projects.status_code == 200
    assert projects.json()["projects"] == [
        {
            "id": "biomni-general-biology",
            "title": "Omics Assistant Research",
            "description": "General biomedical analysis workspace",
            "created_at": projects.json()["projects"][0]["created_at"],
            "updated_at": projects.json()["projects"][0]["updated_at"],
        }
    ]

    client.post("/api/v1/sessions", json={"session_id": "sess-default"})
    tasks = client.get("/api/v1/projects/biomni-general-biology/tasks")

    assert tasks.status_code == 200
    assert [task["id"] for task in tasks.json()["tasks"]] == ["sess-default"]
    assert tasks.json()["tasks"][0]["project_id"] == "biomni-general-biology"


def test_fusion_api_creates_projects_and_assigns_sessions_to_project():
    client = _client()

    create_project = client.post(
        "/api/v1/projects",
        json={"project_id": "project-omics", "title": "Omics review", "description": "Cross-omics workspace"},
    )
    assert create_project.status_code == 201
    assert create_project.json()["id"] == "project-omics"

    session = client.post(
        "/api/v1/sessions",
        json={"session_id": "sess-omics", "project_id": "project-omics", "workspace_path": "workspace/sess-omics"},
    )
    assert session.status_code == 200
    assert session.json()["project_id"] == "project-omics"

    assert [item["id"] for item in client.get("/api/v1/projects/project-omics/tasks").json()["tasks"]] == ["sess-omics"]
    assert client.get("/api/v1/projects/biomni-general-biology/tasks").json()["tasks"] == []


def test_fusion_api_rejects_duplicate_active_project_id():
    client = _client()
    first = client.post("/api/v1/projects", json={"project_id": "project-dup", "title": "Original"})
    assert first.status_code == 201

    duplicate = client.post("/api/v1/projects", json={"project_id": "project-dup", "title": "Overwrite"})

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Project already exists"
    project = next(
        project for project in client.get("/api/v1/projects").json()["projects"] if project["id"] == "project-dup"
    )
    assert project["title"] == "Original"


def test_fusion_api_rejects_path_unsafe_project_id():
    client = _client()

    response = client.post(
        "/api/v1/projects",
        json={"project_id": "project/escape", "title": "Bad project"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe project id"
    assert "project/escape" not in {project["id"] for project in client.get("/api/v1/projects").json()["projects"]}


def test_fusion_api_rejects_session_for_missing_project():
    client = _client()

    response = client.post("/api/v1/sessions", json={"session_id": "sess-missing", "project_id": "missing-project"})

    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found"


def test_sqlite_persists_projects_and_session_project_assignment(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(storage_path=str(db_path))
    client.post("/api/v1/projects", json={"project_id": "project-persist", "title": "Persistent project"})
    client.post("/api/v1/sessions", json={"session_id": "sess-persist-project", "project_id": "project-persist"})

    restarted = _client(storage_path=str(db_path))

    projects = restarted.get("/api/v1/projects").json()["projects"]
    assert [project["id"] for project in projects] == ["biomni-general-biology", "project-persist"]
    session = restarted.get("/api/v1/sessions/sess-persist-project").json()
    assert session["project_id"] == "project-persist"
    assert [task["id"] for task in restarted.get("/api/v1/projects/project-persist/tasks").json()["tasks"]] == [
        "sess-persist-project"
    ]


def test_fusion_api_updates_project_metadata():
    client = _client()
    client.post("/api/v1/projects", json={"project_id": "project-rename", "title": "Initial"})

    response = client.patch(
        "/api/v1/projects/project-rename",
        json={"title": "Renamed project", "description": "Updated description"},
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Renamed project"
    assert response.json()["description"] == "Updated description"
    projects = client.get("/api/v1/projects").json()["projects"]
    assert next(project for project in projects if project["id"] == "project-rename")["title"] == "Renamed project"


def test_fusion_api_archives_project_without_deleting_sessions_or_workspace(tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_file = workspace_root / "sess-project-delete" / "keep.txt"
    workspace_file.parent.mkdir(parents=True)
    workspace_file.write_text("preserve me")
    client = _client(workspace_root=str(workspace_root))
    client.post("/api/v1/projects", json={"project_id": "project-delete", "title": "Delete candidate"})
    client.post(
        "/api/v1/sessions",
        json={
            "session_id": "sess-project-delete",
            "project_id": "project-delete",
            "workspace_path": "sess-project-delete",
        },
    )

    response = client.delete("/api/v1/projects/project-delete")

    assert response.status_code == 204
    assert workspace_file.read_text() == "preserve me"
    assert all(project["id"] != "project-delete" for project in client.get("/api/v1/projects").json()["projects"])
    assert client.get("/api/v1/projects/project-delete/tasks").status_code == 404
    assert client.get("/api/v1/sessions/sess-project-delete").status_code == 200
    assert client.delete("/api/v1/projects/project-delete").status_code == 404


def test_fusion_api_rejects_default_project_archive():
    client = _client()

    response = client.delete("/api/v1/projects/biomni-general-biology")

    assert response.status_code == 400
    assert response.json()["detail"] == "Default project cannot be archived"


def test_sqlite_persists_project_updates_and_archive(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(storage_path=str(db_path))
    client.post("/api/v1/projects", json={"project_id": "project-sql-archive", "title": "Before"})
    client.patch("/api/v1/projects/project-sql-archive", json={"title": "After"})
    client.post("/api/v1/sessions", json={"session_id": "sess-sql-archive", "project_id": "project-sql-archive"})
    assert client.delete("/api/v1/projects/project-sql-archive").status_code == 204

    restarted = _client(storage_path=str(db_path))

    assert all(
        project["id"] != "project-sql-archive" for project in restarted.get("/api/v1/projects").json()["projects"]
    )
    assert restarted.get("/api/v1/projects/project-sql-archive/tasks").status_code == 404
    assert restarted.get("/api/v1/sessions/sess-sql-archive").status_code == 200
