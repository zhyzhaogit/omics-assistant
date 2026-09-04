import base64
from pathlib import Path

from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class UploadRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-upload", "workspace_path": workspace_path}


def _client(workspace_root: Path) -> TestClient:
    return TestClient(
        create_app(runtime_client_factory=lambda: UploadRuntimeClient(), workspace_root=str(workspace_root))
    )


def _limited_client(workspace_root: Path, max_upload_bytes: int) -> TestClient:
    return TestClient(
        create_app(
            runtime_client_factory=lambda: UploadRuntimeClient(),
            workspace_root=str(workspace_root),
            max_upload_bytes=max_upload_bytes,
        )
    )


def test_fusion_api_uploads_cloud_file_into_session_workspace(tmp_path):
    client = _client(tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = client.post(
        "/chat/sessions/sess-upload/files/upload",
        json={
            "name": "matrix.csv",
            "path": "uploads/matrix.csv",
            "mime_type": "text/csv",
            "content_base64": base64.b64encode(b"gene,count\nA,2\n").decode("ascii"),
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["id"].startswith("file-")
    assert body["name"] == "matrix.csv"
    assert body["path"] == "uploads/matrix.csv"
    assert body["mime_type"] == "text/csv"
    assert body["size_bytes"] == len(b"gene,count\nA,2\n")
    assert (tmp_path / "sess-upload/uploads/matrix.csv").read_bytes() == b"gene,count\nA,2\n"
    assert client.get("/chat/sessions/sess-upload/files").json()["files"] == [body]


def test_fusion_api_upload_rejects_payloads_over_configured_limit(tmp_path):
    client = _limited_client(tmp_path, max_upload_bytes=4)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = client.post(
        "/chat/sessions/sess-upload/files/upload",
        json={
            "name": "too-large.csv",
            "path": "uploads/too-large.csv",
            "mime_type": "text/csv",
            "content_base64": base64.b64encode(b"12345").decode("ascii"),
        },
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Upload exceeds size limit"
    assert not (tmp_path / "sess-upload/uploads/too-large.csv").exists()
    assert client.get("/chat/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_upload_rejects_existing_workspace_file_without_overwrite(tmp_path):
    client = _client(tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})
    first = {
        "name": "matrix.csv",
        "path": "uploads/matrix.csv",
        "mime_type": "text/csv",
        "content_base64": base64.b64encode(b"first").decode("ascii"),
    }
    second = {
        **first,
        "content_base64": base64.b64encode(b"second").decode("ascii"),
    }

    assert client.post("/chat/sessions/sess-upload/files/upload", json=first).status_code == 201
    response = client.post("/chat/sessions/sess-upload/files/upload", json=second)

    assert response.status_code == 409
    assert response.json()["detail"] == "File already exists"
    assert (tmp_path / "sess-upload/uploads/matrix.csv").read_bytes() == b"first"
    files = client.get("/chat/sessions/sess-upload/files").json()["files"]
    assert len(files) == 1
    assert files[0]["size_bytes"] == len(b"first")


def test_fusion_api_upload_rejects_path_traversal_and_does_not_write_file(tmp_path):
    client = _client(tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = client.post(
        "/chat/sessions/sess-upload/files/upload",
        json={
            "name": "bad.csv",
            "path": "../bad.csv",
            "mime_type": "text/csv",
            "content_base64": base64.b64encode(b"bad").decode("ascii"),
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe path"
    assert not (tmp_path / "bad.csv").exists()
    assert client.get("/chat/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_upload_rejects_dangling_symlink_escape_and_does_not_write_file(tmp_path):
    client = _client(tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})
    upload_dir = tmp_path / "sess-upload/uploads"
    upload_dir.mkdir(parents=True)
    outside = tmp_path / "outside-created.csv"
    (upload_dir / "matrix.csv").symlink_to(outside)

    response = client.post(
        "/chat/sessions/sess-upload/files/upload",
        json={
            "name": "matrix.csv",
            "path": "uploads/matrix.csv",
            "mime_type": "text/csv",
            "content_base64": base64.b64encode(b"gene,count\nA,2\n").decode("ascii"),
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe path"
    assert not outside.exists()
    assert client.get("/chat/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_upload_rejects_invalid_base64(tmp_path):
    client = _client(tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = client.post(
        "/chat/sessions/sess-upload/files/upload",
        json={
            "name": "bad.csv",
            "path": "uploads/bad.csv",
            "mime_type": "text/csv",
            "content_base64": "not base64!!!",
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid base64 content"
    assert not (tmp_path / "sess-upload/uploads/bad.csv").exists()
