import asyncio
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, Event

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app import file_publication
from services.fusion_api.app.example_datasets import resolve_example_dataset
from services.fusion_api.app.main import _stream_request_body_to_file, create_app
from services.fusion_api.app.main_models import StoredMessage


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

    size, digest = asyncio.run(
        _stream_request_body_to_file(ChunkedRequest(b"gene,", b"count\n", b"A,2\n"), destination, 1024)
    )

    assert size == len(b"gene,count\nA,2\n")
    assert destination.read_bytes() == b"gene,count\nA,2\n"
    assert digest == hashlib.sha256(destination.read_bytes()).hexdigest()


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
    assert body["sha256"] == hashlib.sha256(payload).hexdigest()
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


def test_concurrent_uploads_publish_one_complete_file_and_matching_record(tmp_path, monkeypatch):
    barrier = Barrier(2)
    destination = tmp_path / "sess-upload/uploads/matrix.csv"

    async def write_together(request, path, limit):
        size = await _stream_request_body_to_file(request, path, limit)
        assert not destination.exists()
        barrier.wait(timeout=5)
        return size

    monkeypatch.setattr("services.fusion_api.app.main._stream_request_body_to_file", write_together)
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload"})
    bodies = [b"complete A", b"complete second"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda body: _upload(client, "matrix.csv", body), bodies))
    assert sorted(r.status_code for r in responses) == [201, 409]
    winner = next(i for i, r in enumerate(responses) if r.status_code == 201)
    assert destination.read_bytes() == bodies[winner]
    assert list(destination.parent.iterdir()) == [destination]
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == [responses[winner].json()]
    assert responses[winner].json()["size_bytes"] == len(bodies[winner])


@pytest.mark.parametrize("overwrite", [True, False])
def test_database_failure_restores_previous_file_or_removes_new_upload(tmp_path, monkeypatch, overwrite):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload"})
    destination = tmp_path / "sess-upload/uploads/matrix.csv"
    if overwrite:
        assert _upload(client, "matrix.csv", b"original").status_code == 201

    def reject(*args, **kwargs):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(client.app.state.storage, "add_file_for_user", reject)
    with pytest.raises(RuntimeError, match="database unavailable"):
        client.post(
            "/api/v1/sessions/sess-upload/files/upload",
            params={"filename": "matrix.csv", "overwrite": overwrite},
            content=b"new",
        )
    assert list(destination.parent.iterdir()) == ([destination] if overwrite else [])
    if overwrite:
        assert destination.read_bytes() == b"original"


def test_example_conflict_cannot_overwrite_a_real_input_or_install_a_partial_pair(tmp_path):
    client = _client(tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-upload"})
    original = _upload(client, "metadata.csv", b"private").json()
    assert client.post("/api/v1/sessions/sess-upload/load-example").status_code == 409
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == [original]
    assert (tmp_path / "sess-upload/uploads/metadata.csv").read_bytes() == b"private"
    assert not (tmp_path / "sess-upload/uploads/counts.csv").exists()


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


def _sqlite_client(tmp_path, runtime=UploadRuntimeClient):
    app = create_app(
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path / "ws"),
        runtime_client_factory=runtime,
    )
    client = TestClient(app)
    assert client.post("/api/v1/sessions", json={"session_id": "sess-upload"}).status_code == 200
    return client


@pytest.mark.parametrize("scope", ["sessions", "projects"])
def test_delete_cannot_unlink_concurrent_same_name_overwrite(tmp_path, monkeypatch, scope):
    client = _sqlite_client(tmp_path)
    session = client.app.state.storage.get_session("sess-upload")
    owner_id = session.id if scope == "sessions" else session.project_id
    files = f"/api/v1/{scope}/{owner_id}/files"
    upload = f"{files}/upload?filename=one.csv"
    original = client.post(upload, content=b"original").json()
    deleting = Event()
    resume_delete = Event()
    unlink = Path.unlink
    lock = file_publication.publication_lock

    def pause_before_unlink(path, *args, **kwargs):
        if path.name == "one.csv":
            deleting.set()
            assert resume_delete.wait(timeout=5)
        return unlink(path, *args, **kwargs)

    @contextmanager
    def coordinate_publication():
        # If deletion holds the lock, let it finish. Otherwise publish first to expose the race.
        if lock.acquire(blocking=False):
            try:
                yield
            finally:
                lock.release()
                resume_delete.set()
        else:
            resume_delete.set()
            with lock:
                yield

    monkeypatch.setattr(Path, "unlink", pause_before_unlink)
    monkeypatch.setattr(file_publication, "publication_lock", coordinate_publication())
    with ThreadPoolExecutor(max_workers=1) as pool:
        deletion = pool.submit(client.delete, f"{files}/{original['id']}")
        assert deleting.wait(timeout=5)
        replacement = client.post(f"{upload}&overwrite=true", content=b"replacement")
        assert deletion.result(timeout=5).status_code == 204

    assert replacement.status_code == 201
    record = replacement.json()
    assert record["sha256"] == hashlib.sha256(b"replacement").hexdigest()
    assert client.get(files).json()["files"] == [record]
    assert client.get(f"{files}/{record['id']}/content").content == b"replacement"


@pytest.mark.parametrize("existing", [False, True])
def test_example_second_registration_failure_rolls_back_pair(tmp_path, existing):
    client = _sqlite_client(tmp_path)
    uploads = tmp_path / "ws/sess-upload/uploads"
    expected = []
    if existing:
        _, items = resolve_example_dataset("rna_seq_mini")
        expected.append(_upload(client, "counts.csv", items[0].content).json())
    with sqlite3.connect(tmp_path / "fusion.sqlite3") as conn:
        conn.execute("""
            CREATE TRIGGER reject_second BEFORE INSERT ON files
            WHEN NEW.path = 'uploads/metadata.csv' AND EXISTS (
                SELECT 1 FROM files WHERE session_id = NEW.session_id AND path = 'uploads/counts.csv'
            )
            BEGIN SELECT RAISE(ABORT, 'second registration'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="second registration"):
        client.post("/api/v1/sessions/sess-upload/load-example")
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == expected
    assert sorted(p.name for p in uploads.iterdir()) == (["counts.csv"] if existing else [])
    if existing:
        assert (uploads / "counts.csv").read_bytes() == items[0].content
    with sqlite3.connect(tmp_path / "fusion.sqlite3") as conn:
        conn.execute("DROP TRIGGER reject_second")
    assert len(client.post("/api/v1/sessions/sess-upload/load-example").json()["files"]) == 2


@pytest.mark.parametrize("route", ["fork", "duplicate"])
def test_clone_registration_failure_removes_only_new_workspace_and_records(tmp_path, route):
    client = _sqlite_client(tmp_path)
    storage = client.app.state.storage
    storage.add_message("sess-upload", StoredMessage(role="user", content="test"))
    originals = [_upload(client, name, name.encode()).json() for name in ("one.csv", "two.csv")]
    with sqlite3.connect(tmp_path / "fusion.sqlite3") as conn:
        conn.execute("""
            CREATE TRIGGER reject_clone BEFORE INSERT ON files
            WHEN NEW.session_id != 'sess-upload' AND EXISTS (
                SELECT 1 FROM files WHERE session_id = NEW.session_id
            )
            BEGIN SELECT RAISE(ABORT, 'clone registration'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="clone registration"):
        client.post(f"/api/v1/sessions/sess-upload/{route}", json={"message_index": 0} if route == "fork" else {})
    assert [session.id for session in storage.list_sessions()] == ["sess-upload"]
    assert list((tmp_path / "ws").iterdir()) == [tmp_path / "ws/sess-upload"]
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == originals
    for item in originals:
        assert (tmp_path / "ws/sess-upload" / item["path"]).read_bytes() == item["name"].encode()
    with sqlite3.connect(tmp_path / "fusion.sqlite3") as conn:
        assert conn.execute("SELECT session_id FROM messages").fetchall() == [("sess-upload",)]
        assert conn.execute("SELECT count(*) FROM files").fetchone() == (2,)


def test_run_finishing_mid_upload_cannot_archive_partial_input(tmp_path, monkeypatch):
    running, partial, finished = Event(), Event(), Event()

    class PausedRuntime(UploadRuntimeClient):
        def stream_message(self, session_id, message, *, files=None):
            running.set()
            assert partial.wait(10)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Finished")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    async def interrupted_upload(request, path, limit):
        path.write_bytes(b"partial")
        partial.set()
        assert finished.wait(10)
        raise HTTPException(status_code=413, detail="Upload interrupted")

    monkeypatch.setattr("services.fusion_api.app.main._stream_request_body_to_file", interrupted_upload)
    client = _sqlite_client(tmp_path, PausedRuntime)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = pool.submit(client.post, "/api/v1/sessions/sess-upload/messages", json={"message": "check"})
        assert running.wait(10)
        upload = pool.submit(_upload, client, "one.csv", b"partial input")
        try:
            response = result.result(timeout=10)
            assert partial.is_set()
            assert response.status_code == 200
        finally:
            finished.set()
        assert upload.result(timeout=10).status_code == 413
    storage = client.app.state.storage
    (run,) = storage.list_runs("sess-upload")
    assert run.status == "completed"
    assert not any(e.type == "artifact_created" for e in storage.list_events("sess-upload", run.id))
    assert client.get("/api/v1/sessions/sess-upload/artifacts").json()["artifacts"] == []
    assert not list((tmp_path / "ws/sess-upload/uploads").iterdir())
    assert not (tmp_path / "ws/sess-upload/.artifacts" / run.id).exists()


def test_fork_workspace_collision_preserves_existing_directory(tmp_path, monkeypatch):
    from uuid import UUID

    client = _sqlite_client(tmp_path)
    storage = client.app.state.storage
    storage.add_message("sess-upload", StoredMessage(role="user", content="test"))
    assert _upload(client, "one.csv", b"new").status_code == 201
    fixed_id = UUID(int=1)
    existing = tmp_path / "ws" / f"sess-{fixed_id.hex}" / "uploads/one.csv"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"original")
    monkeypatch.setattr("services.fusion_api.app.routers.session_tools.uuid4", lambda: fixed_id)
    response = client.post("/api/v1/sessions/sess-upload/fork", json={"message_index": 0})
    assert response.status_code == 409
    assert existing.read_bytes() == b"original"
    assert [session.id for session in storage.list_sessions()] == ["sess-upload"]


def test_project_import_overwrite_failure_restores_original_input(tmp_path):
    client = _sqlite_client(tmp_path)
    session = client.app.state.storage.get_session("sess-upload")
    original = _upload(client, "one.csv", b"original").json()
    project_file = client.post(
        f"/api/v1/projects/{session.project_id}/files/upload?filename=one.csv", content=b"replacement"
    ).json()
    with sqlite3.connect(tmp_path / "fusion.sqlite3") as conn:
        conn.execute("""
            CREATE TRIGGER reject_import BEFORE UPDATE ON files
            BEGIN SELECT RAISE(ABORT, 'import registration'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="import registration"):
        client.post(
            "/api/v1/sessions/sess-upload/files/import-from-project",
            json={"project_file_id": project_file["id"], "overwrite": True},
        )
    uploads = tmp_path / "ws/sess-upload/uploads"
    assert list(uploads.iterdir()) == [uploads / "one.csv"]
    assert (uploads / "one.csv").read_bytes() == b"original"
    assert client.get("/api/v1/sessions/sess-upload/files").json()["files"] == [original]
