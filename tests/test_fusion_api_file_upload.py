import asyncio
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.fusion_api.app.main import _stream_request_body_to_file, create_app


class UploadRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-upload", "workspace_path": workspace_path}


class ChunkedRequest:
    def __init__(self, *chunks: bytes):
        self.chunks = chunks

    async def stream(self):
        for chunk in self.chunks:
            yield chunk


def test_stream_writer_writes_chunks_without_buffering_whole_upload(tmp_path):
    destination = tmp_path / "matrix.csv"

    size = asyncio.run(
        _stream_request_body_to_file(ChunkedRequest(b"gene,", b"count\n", b"A,2\n"), destination, 1024)
    )

    assert size == len(b"gene,count\nA,2\n")
    assert destination.read_bytes() == b"gene,count\nA,2\n"


def test_stream_writer_removes_partial_file_when_limit_is_exceeded(tmp_path):
    destination = tmp_path / "too-large.csv"

    try:
        asyncio.run(_stream_request_body_to_file(ChunkedRequest(b"123", b"45"), destination, 4))
    except HTTPException as exc:
        assert exc.status_code == 413
    else:
        raise AssertionError("oversized upload should fail")

    assert not destination.exists()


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


def _upload(
    client: TestClient,
    filename: str,
    content: bytes,
    *,
    mime_type: str = "text/csv",
):
    return client.post(
        "/api/v1/sessions/sess-upload/files/upload",
        params={"filename": filename},
        content=content,
        headers={"Content-Type": mime_type},
    )


def test_fusion_api_streams_cloud_file_into_session_workspace(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})
    payload = b"gene,count\nA,2\n"

    response = _upload(client, "matrix.csv", payload)

    assert response.status_code == 201
    body = response.json()
    assert body["id"].startswith("file-")
    assert body["name"] == "matrix.csv"
    assert body["path"] == "uploads/matrix.csv"
    assert body["mime_type"] == "text/csv"
    assert body["size_bytes"] == len(payload)
    assert (tmp_path / "sess-upload/uploads/matrix.csv").read_bytes() == payload
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == [body]


def test_fusion_api_stream_upload_rejects_payloads_over_configured_limit(tmp_path):
    client = _limited_client(tmp_path, max_upload_bytes=4)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = _upload(client, "too-large.csv", b"12345")

    assert response.status_code == 413
    assert response.json()["detail"] == "Upload exceeds size limit"
    assert not (tmp_path / "sess-upload/uploads/too-large.csv").exists()
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_stream_upload_rejects_existing_file_without_overwrite(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    assert _upload(client, "matrix.csv", b"first").status_code == 201
    response = _upload(client, "matrix.csv", b"second")

    assert response.status_code == 409
    assert response.json()["detail"] == "File already exists"
    assert (tmp_path / "sess-upload/uploads/matrix.csv").read_bytes() == b"first"
    files = client.get("/api/v1/sessions/sess-upload/files").json()["files"]
    assert len(files) == 1
    assert files[0]["size_bytes"] == len(b"first")


def test_fusion_api_stream_upload_rejects_path_traversal(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})

    response = _upload(client, "../bad.csv", b"bad")

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe filename"
    assert not (tmp_path / "bad.csv").exists()
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_stream_upload_rejects_dangling_symlink_escape(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})
    upload_dir = tmp_path / "sess-upload/uploads"
    upload_dir.mkdir(parents=True)
    outside = tmp_path / "outside-created.csv"
    (upload_dir / "matrix.csv").symlink_to(outside)

    response = _upload(client, "matrix.csv", b"gene,count\nA,2\n")

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe path"
    assert not outside.exists()
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == []


def test_fusion_api_previews_streamed_csv_with_bounded_rows_columns_and_cells(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload", "workspace_path": "sess-upload"})
    columns = [f"column_{index}" for index in range(35)]
    rows = [[f"r{row}c{column}" for column in range(35)] for row in range(55)]
    rows[0][0] = "x" * 700
    payload = "\n".join([",".join(columns), *(",".join(row) for row in rows)]).encode()

    uploaded = _upload(client, "wide.csv", payload).json()

    preview = client.get(f"/api/v1/sessions/sess-upload/files/{uploaded['id']}/preview")
    assert preview.status_code == 200
    body = preview.json()
    assert body["kind"] == "table"
    assert len(body["columns"]) == 30
    assert len(body["rows"]) == 50
    assert len(body["rows"][0][0]) == 500
    assert body["truncated"] is True

    content = client.get(f"/api/v1/sessions/sess-upload/files/{uploaded['id']}/content")
    assert content.status_code == 200
    assert content.content == payload
