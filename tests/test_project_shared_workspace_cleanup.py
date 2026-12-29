import pytest

from services.fusion_api.app.main_models import DEFAULT_DISABLED_USER_ID
from tests.test_fusion_api_delete import _client


@pytest.mark.parametrize("scope", ["users", "owner", "projects", "project", "shared", "uploads", "sibling"])
def test_session_delete_preserves_project_drive(tmp_path, monkeypatch, scope):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "disabled")
    root = tmp_path / "workspaces"
    client = _client(db_path=tmp_path / "fusion.db", workspace_root=root)
    project_id = client.post("/api/v1/projects", json={"title": "Shared data"}).json()["id"]
    files = f"/api/v1/projects/{project_id}/files"
    content = b"sample,value\ns1,42\n"
    upload = client.post(f"{files}/upload?filename=data.csv", content=content)
    assert upload.status_code == 201
    project = root / "users" / DEFAULT_DISABLED_USER_ID / "projects" / project_id
    workspace = {
        "users": root / "users",
        "owner": project.parent.parent,
        "projects": project.parent,
        "project": project,
        "shared": project / "shared",
        "uploads": project / "shared" / "uploads",
        "sibling": project / "shared-copy",
    }[scope]
    path = str(workspace) if scope == "uploads" else str(workspace.relative_to(root))
    created = client.post("/api/v1/sessions", json={"session_id": "temporary", "workspace_path": path})
    assert created.status_code == 200
    assert created.json()["workspace_path"] == path
    assert client.delete("/api/v1/sessions/temporary").status_code == 204
    assert client.get("/api/v1/sessions/temporary").status_code == 404
    download = client.get(f"{files}/{upload.json()['id']}/content")
    assert download.status_code == 200
    assert download.content == content
    assert workspace.exists() == (scope != "sibling")
