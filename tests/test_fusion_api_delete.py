import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, RunRecord, StoredFile, UserScope
from services.fusion_api.app.storage import SQLiteFusionStorage


class DeleteRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-delete", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="assistant_delta", session_id=session_id, content="working")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "result.txt",
                "path": "artifacts/result.txt",
                "mime_type": "text/plain",
                "size_bytes": 6,
            },
        )
        yield AgentEvent(
            type="plan_created",
            session_id=session_id,
            metadata={"steps": [{"id": "step-delete", "title": "Delete me"}]},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(*, db_path=None, workspace_root=None):
    kwargs = {"runtime_client_factory": lambda: DeleteRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    if workspace_root is not None:
        kwargs["workspace_root"] = str(workspace_root)
    return TestClient(create_app(**kwargs))


def _populate_session(client: TestClient, *, session_id: str = "sess-delete") -> dict[str, str]:
    create_response = client.post(
        "/api/v1/sessions",
        json={"session_id": session_id, "workspace_path": f"workspace/{session_id}"},
    )
    assert create_response.status_code == 200
    upload_response = client.post(
        f"/api/v1/sessions/{session_id}/files/upload",
        params={"filename": "input.txt"},
        content=b"input",
        headers={"Content-Type": "text/plain"},
    )
    assert upload_response.status_code == 201
    message_response = client.post(f"/api/v1/sessions/{session_id}/messages", json={"message": "hello"})
    assert message_response.status_code == 200
    replay_response = client.post(f"/api/v1/sessions/{session_id}/replay")
    assert replay_response.status_code == 201
    return {"share_id": replay_response.json()["id"]}


def test_delete_legacy_input_cannot_remove_archive(tmp_path):
    client = _client(db_path=str(tmp_path / "fusion.db"), workspace_root=tmp_path)
    assert client.post("/api/v1/sessions", json={"session_id": "sess-delete"}).status_code == 200
    relative = ".artifacts/run-old/hash/report.txt"
    archive = tmp_path / "sess-delete" / relative
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"report")
    storage = client.app.state.storage
    for kind in ("artifact", "file"):
        item = StoredFile(id=kind, name="report.txt", path=relative, mime_type="text/plain", size_bytes=6)
        storage.add_file("sess-delete", item, kind=kind)

    response = client.delete("/api/v1/sessions/sess-delete/files/file")
    assert response.status_code == 400
    assert archive.read_bytes() == b"report"
    session = storage.get_session("sess-delete")
    assert [item.id for item in session.files] == ["file"]
    assert [item.id for item in session.artifacts] == ["artifact"]


@pytest.mark.parametrize("kind", ["file", "artifact"])
def test_delete_file_respects_enclosing_memory_transaction(kind):
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="sess-delete")
    storage.save_session(session)
    item = StoredFile(id="file", name="a.txt", path="a.txt", mime_type="text/plain", size_bytes=1)
    storage.add_file(session.id, item, kind=kind)
    delete = storage.delete_file_for_user if kind == "file" else storage.delete_artifact_for_user
    with pytest.raises(RuntimeError, match="rollback"):
        with storage._connection_context() as conn:
            conn.execute("BEGIN")
            assert delete(session.id, item.id, session.owner_user_id) == item
            raise RuntimeError("rollback")
    assert getattr(storage.get_session(session.id), kind + "s") == [item]


def test_delete_session_removes_owned_metadata_and_workspace_files_for_memory_storage(tmp_path):
    workspace_root = tmp_path / "workspace-root"
    client = _client(workspace_root=workspace_root)
    ids = _populate_session(client)
    uploaded_file = workspace_root / "workspace" / "sess-delete" / "uploads" / "input.txt"
    manual_workspace_file = workspace_root / "workspace" / "sess-delete" / "manual-note.txt"
    manual_workspace_file.write_text("preserve manual workspace data", encoding="utf-8")
    assert uploaded_file.read_bytes() == b"input"

    response = client.delete("/api/v1/sessions/sess-delete")

    assert response.status_code == 204
    assert response.content == b""
    assert not uploaded_file.exists()
    assert not manual_workspace_file.exists()
    assert client.get("/api/v1/sessions/sess-delete").status_code == 404
    assert client.get("/api/v1/sessions/sess-delete/traces").status_code == 404
    assert client.get("/api/v1/sessions/sess-delete/files").status_code == 404
    assert client.get("/api/v1/sessions/sess-delete/artifacts").status_code == 404
    assert client.get("/api/v1/sessions/sess-delete/plan").status_code == 404
    assert client.get("/api/v1/sessions/sess-delete/tasks").status_code == 404
    assert client.get(f"/api/v1/replays/{ids['share_id']}").status_code == 404
    assert client.delete("/api/v1/sessions/sess-delete").status_code == 404


def test_delete_session_removes_all_session_owned_sqlite_rows_and_replays(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    workspace_root = tmp_path / "workspace-root"
    client = _client(db_path=db_path, workspace_root=workspace_root)
    ids = _populate_session(client)
    uploaded_file = workspace_root / "workspace" / "sess-delete" / "uploads" / "input.txt"
    assert uploaded_file.exists()

    response = client.delete("/api/v1/sessions/sess-delete")

    assert response.status_code == 204
    assert not uploaded_file.exists()
    assert client.get(f"/api/v1/replays/{ids['share_id']}").status_code == 404
    with sqlite3.connect(db_path) as conn:
        session_count = conn.execute("SELECT COUNT(*) FROM sessions WHERE id = ?", ("sess-delete",)).fetchone()[0]
        assert session_count == 0
        for table in ("messages", "traces", "files", "plan_steps", "replay_snapshots"):
            count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE session_id = ?", ("sess-delete",)).fetchone()[0]
            assert count == 0, table
    assert client.delete("/api/v1/sessions/sess-delete").status_code == 404


def test_delete_session_keeps_workspace_when_another_session_references_it(tmp_path):
    workspace_root = tmp_path / "workspace-root"
    client = _client(workspace_root=workspace_root)
    shared_path = "workspace/shared"
    for session_id in ("sess-delete-a", "sess-delete-b"):
        response = client.post(
            "/api/v1/sessions",
            json={"session_id": session_id, "workspace_path": shared_path},
        )
        assert response.status_code == 200
    shared_file = workspace_root / shared_path / "keep.txt"
    shared_file.write_text("shared", encoding="utf-8")

    response = client.delete("/api/v1/sessions/sess-delete-a")

    assert response.status_code == 204
    assert shared_file.read_text(encoding="utf-8") == "shared"


@pytest.mark.parametrize(
    ("deleted", "remaining"),
    [
        ("parent", "parent/child"),
        ("parent/child", "parent"),
        ("parent", "parent"),
        ("survivor/child", None),
        ("parent", "alias/child"),
        ("parent/child", "alias"),
        ("links", "links/alias"),
    ],
)
def test_delete_preserves_overlapping_workspace_of_another_owner(tmp_path, deleted, remaining):
    root = tmp_path / "workspaces"
    client = _client(db_path=tmp_path / "fusion.db", workspace_root=root)
    storage = client.app.state.storage
    (root / "parent" / "child").mkdir(parents=True)
    (root / "links").mkdir()
    (root / "alias").symlink_to(root / "parent", target_is_directory=True)
    (root / "links" / "alias").symlink_to(root / "parent", target_is_directory=True)
    candidate = root / deleted
    candidate.mkdir(parents=True, exist_ok=True)
    (candidate / "marker").write_bytes(b"keep")
    storage.save_session(ChatSession(id="delete-me", workspace_path=deleted))
    other = ChatSession(id="survivor", owner_user_id="other", workspace_path=remaining)
    storage.save_session(other)
    storage.create_run(RunRecord(id="active", session_id=other.id, owner_user_id=other.owner_user_id))

    assert client.delete("/api/v1/sessions/delete-me").status_code == 204
    assert storage.get_session("delete-me") is None
    assert storage.get_run(other.id, "active").status == "running"
    assert (root / (remaining or other.id)).is_dir()
    assert (candidate / "marker").read_bytes() == b"keep"


@pytest.mark.parametrize("workspace", ["alias", "alias/child", "loop", ".", "../outside"])
def test_delete_skips_redirected_or_unsafe_workspace(tmp_path, workspace):
    root = tmp_path / "workspaces"
    target = root / "target" / "child"
    target.mkdir(parents=True)
    (target / "marker").write_bytes(b"keep")
    (root / "alias").symlink_to(target.parent, target_is_directory=True)
    (root / "loop").symlink_to("loop", target_is_directory=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    client = _client(workspace_root=root)
    client.app.state.storage.save_session(ChatSession(id="delete-me", workspace_path=workspace))

    assert client.delete("/api/v1/sessions/delete-me").status_code == 204
    assert (target / "marker").read_bytes() == b"keep"
    assert outside.is_dir()


def test_delete_removes_owned_absolute_workspace_with_similarly_named_sibling(tmp_path):
    root = tmp_path / "workspaces"
    owned = root / "run"
    sibling = root / "run-other"
    owned.mkdir(parents=True)
    sibling.mkdir()
    (sibling / "marker").write_bytes(b"keep")
    client = _client(workspace_root=root)
    storage = client.app.state.storage
    storage.save_session(ChatSession(id="delete-me", workspace_path=str(owned)))
    storage.save_session(ChatSession(id="survivor", workspace_path=sibling.name))

    assert client.delete("/api/v1/sessions/delete-me").status_code == 204
    assert not owned.exists()
    assert (sibling / "marker").read_bytes() == b"keep"


@pytest.mark.parametrize("sqlite", [False, True])
@pytest.mark.parametrize("replacement_id", ["old-session", "new-session"])
def test_session_creation_cannot_lose_workspace_to_pending_delete(tmp_path, monkeypatch, sqlite, replacement_id):
    workspace_root = tmp_path / "workspaces"
    workspace = workspace_root / "shared"

    class RuntimeClient(DeleteRuntimeClient):
        def create_session(self, *, workspace_path=None, session_id=None):
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace / "created.txt").write_text(session_id)
            return super().create_session(workspace_path=workspace_path, session_id=session_id)

    app = create_app(
        runtime_client_factory=RuntimeClient,
        storage_path=str(tmp_path / "fusion.db") if sqlite else None,
        workspace_root=str(workspace_root),
    )
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/sessions",
            json={"session_id": "old-session", "workspace_path": "shared"},
        ).status_code
        == 200
    )
    cleanup_entered = threading.Event()
    release_cleanup = threading.Event()
    create_requested = threading.Event()
    import shutil

    original_rmtree = shutil.rmtree

    def paused_rmtree(path, *args, **kwargs):
        if path == workspace:
            cleanup_entered.set()
            assert release_cleanup.wait(timeout=5)
        original_rmtree(path, *args, **kwargs)

    def replace_session():
        create_requested.set()
        return client.post(
            "/api/v1/sessions",
            json={"session_id": replacement_id, "workspace_path": "shared"},
        )

    monkeypatch.setattr(shutil, "rmtree", paused_rmtree)
    with ThreadPoolExecutor(max_workers=2) as pool:
        deleting = pool.submit(client.delete, "/api/v1/sessions/old-session")
        assert cleanup_entered.wait(timeout=5)
        creating = pool.submit(replace_session)
        try:
            assert create_requested.wait(timeout=5)
            try:
                creating.result(timeout=0.3)
            except TimeoutError:
                pass  # Creation may safely wait for cleanup to release its workspace.
        finally:
            release_cleanup.set()
        assert deleting.result(timeout=5).status_code == 204
        assert creating.result(timeout=5).status_code == 200

    assert (workspace / "created.txt").read_text() == replacement_id
    assert app.state.storage.get_session(replacement_id) is not None


@pytest.mark.parametrize("sqlite", [False, True])
@pytest.mark.parametrize("status", ["running", "queued", "awaiting_approval"])
def test_active_session_cannot_be_deleted_or_lose_its_workspace(tmp_path, sqlite, status):
    app = create_app(
        storage_path=str(tmp_path / "fusion.db") if sqlite else None,
        workspace_root=str(tmp_path / "workspaces"),
    )
    storage = app.state.storage
    session = ChatSession(id="sess-active-delete", workspace_path="sess-active-delete")
    storage.save_session(session)
    storage.create_run(RunRecord(id="run-active-delete", session_id=session.id, status=status))
    workspace = tmp_path / "workspaces" / session.id
    workspace.mkdir(parents=True)
    (workspace / "input.txt").write_text("original input")
    client = TestClient(app)

    response = client.delete(f"/api/v1/sessions/{session.id}")

    assert response.status_code == 409
    assert storage.get_session(session.id) is not None
    assert storage.get_run(session.id, "run-active-delete").status == status
    assert (workspace / "input.txt").read_text() == "original input"
    storage.cancel_run(session.id, "run-active-delete")
    assert client.delete(f"/api/v1/sessions/{session.id}").status_code == 204
    assert not workspace.exists()


@pytest.mark.parametrize("sqlite", [False, True])
def test_storage_delete_checks_run_state_and_ownership_before_mutation(tmp_path, sqlite):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.db")) if sqlite else SQLiteFusionStorage(":memory:")
    session = ChatSession(id="sess-running", owner_user_id="owner")
    storage.save_session(session)
    storage.create_run(RunRecord(id="run-running", session_id=session.id))

    assert not storage.delete_session_for_user(session.id, UserScope(user_id="other"))
    with pytest.raises(ValueError, match="active run"):
        storage.delete_session_for_user(session.id, UserScope(user_id="owner"))
    with pytest.raises(ValueError, match="active run"):
        storage.delete_session(session.id)
    assert storage.get_run(session.id, "run-running") is not None


@pytest.mark.parametrize("sqlite", [False, True])
def test_run_admission_after_session_deletion_does_not_create_orphan(tmp_path, sqlite):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.db")) if sqlite else SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="sess-deleted"))
    assert storage.delete_session("sess-deleted")

    with pytest.raises(ValueError, match="session"):
        storage.create_run(RunRecord(id="run-orphan", session_id="sess-deleted"))

    assert storage.get_run("sess-deleted", "run-orphan") is None


@pytest.mark.parametrize("sqlite", [False, True])
def test_delete_and_run_admission_are_serialized(tmp_path, sqlite):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.db")) if sqlite else SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="sess-race"))
    barrier = threading.Barrier(2)

    def admit():
        barrier.wait(timeout=5)
        try:
            storage.create_run(RunRecord(id="run-race", session_id="sess-race"))
            return "created"
        except ValueError:
            return "rejected"

    def delete():
        barrier.wait(timeout=5)
        try:
            return "deleted" if storage.delete_session("sess-race") else "missing"
        except ValueError:
            return "blocked"

    with ThreadPoolExecutor(max_workers=2) as pool:
        admission = pool.submit(admit)
        deletion = pool.submit(delete)
        outcomes = (admission.result(timeout=10), deletion.result(timeout=10))

    assert outcomes in {("created", "blocked"), ("rejected", "deleted")}
    session_exists = storage.get_session("sess-race") is not None
    run_exists = storage.get_run("sess-race", "run-race") is not None
    assert session_exists == run_exists


def test_sqlite_memory_rejected_delete_does_not_rollback_admitted_run():
    storage = SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="sess-memory"))
    storage.create_run(RunRecord(id="run-memory", session_id="sess-memory"))

    with pytest.raises(ValueError, match="active run"):
        storage.delete_session("sess-memory")

    assert storage.get_session("sess-memory") is not None
    assert storage.get_run("sess-memory", "run-memory").status == "running"
