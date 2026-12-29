from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app import main
from services.fusion_api.app.main_models import RunRecord, StoredFile
from services.fusion_api.app.routers import files, project_files

SESSIONS = "/api/v1/sessions"
SESSION = f"{SESSIONS}/sample"
FILES = f"{SESSION}/files"
UPLOAD = f"{FILES}/upload?filename=one.txt&overwrite=true"
IMPORT = f"{FILES}/import-from-project"
CREATE = {"session_id": "sample", "workspace_path": "shared"}


class Runtime:
    def create_session(self, *, session_id, workspace_path):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, **kwargs):
        yield AgentEvent(type="final_answer", session_id=session_id, content="Finished")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def prepare(tmp_path, runtime=Runtime):
    app = main.create_app(
        workspace_root=str(tmp_path / "ws"),
        storage_path=str(tmp_path / "db"),
        runtime_client_factory=runtime,
    )
    client = TestClient(app)
    session = client.post(SESSIONS, json=CREATE).json()
    project = f"/api/v1/projects/{session['project_id']}/files"
    source = client.post(f"{project}/upload?filename=one.txt", content=b"first")
    assert source.status_code == 201
    return client, {"project_file_id": source.json()["id"], "overwrite": True}


@pytest.mark.parametrize("alias", ["shared", "absolute", "symlink"])
def test_active_input_protected_across_sessions(tmp_path, alias):
    running, resume = Event(), Event()

    class PausedRuntime(Runtime):
        def stream_message(self, session_id, message, *, files=None):
            running.set()
            assert resume.wait(10)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Finished")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client, payload = prepare(tmp_path, PausedRuntime)
    original = client.post(UPLOAD, content=b"original").json()
    workspace = tmp_path / "ws/shared"
    if alias == "symlink":
        (tmp_path / "ws/link").symlink_to(workspace, target_is_directory=True)
    other_path = {"shared": "shared", "absolute": str(workspace), "symlink": "link"}[alias]
    assert client.post(SESSIONS, json={"session_id": "other", "workspace_path": other_path}).status_code == 200
    assert client.post(SESSIONS, json={"session_id": "independent"}).status_code == 200
    other = f"{SESSIONS}/other/files"
    independent = f"{SESSIONS}/independent/files"
    metadata = {key: original[key] for key in ("name", "path", "mime_type", "size_bytes")}
    with ThreadPoolExecutor(1) as pool:
        request = {"message": "check", "files": [original["path"]]}
        pending = pool.submit(client.post, f"{SESSION}/messages", json=request)
        try:
            assert running.wait(10)
            registered = client.post(other, json=metadata)
            assert registered.status_code == 200
            item = f"{other}/{registered.json()['id']}"
            assert client.get(f"{item}/content").content == b"original"
            assert client.post(f"{other}/upload?filename=one.txt&overwrite=true", content=b"new").status_code == 409
            assert client.post(f"{other}/import-from-project", json=payload).status_code == 409
            assert client.delete(item).status_code == 409
            assert client.get(other).json()["files"] == [registered.json()]
            assert (workspace / original["path"]).read_bytes() == b"original"
            assert client.post(f"{other}/upload?filename=late.csv", content=b"other").status_code == 409
            assert not (workspace / "uploads/late.csv").exists()
            separate = client.post(f"{independent}/upload?filename=one.txt", content=b"separate")
            assert separate.status_code == 201
            assert client.delete(f"{independent}/{separate.json()['id']}").status_code == 204
        finally:
            resume.set()
        assert pending.result(timeout=10).status_code == 200
    run_id = pending.result().headers["x-run-id"]
    assert client.app.state.storage.get_run("sample", run_id).status == "completed"
    assert client.post(f"{other}/upload?filename=late.csv", content=b"other").status_code == 201
    assert client.post(f"{other}/import-from-project", json=payload).status_code == 201
    assert client.delete(item).status_code == 204


@pytest.mark.parametrize("path", ["shared", "shared/child", "alias", "parent"])
def test_run_rejects_overlapping_workspace_with_existing_foreign_files(tmp_path, path):
    client, _ = prepare(tmp_path)
    if path == "alias":
        (tmp_path / "ws/alias").symlink_to(tmp_path / "ws/shared", target_is_directory=True)
    if path == "parent":
        path = "shared/child"
        writer, owner = "other", "sample"
    else:
        writer, owner = "sample", "other"
    client.post(SESSIONS, json={"session_id": "other", "workspace_path": path}).raise_for_status()
    files = f"{SESSIONS}/{owner}/files"
    uploaded = client.post(f"{files}/upload?filename=prior.csv", content=b"original")
    assert uploaded.status_code == 201
    response = client.post(f"{SESSIONS}/{writer}/messages", json={"message": "inspect"})
    assert response.status_code == 409
    assert not client.app.state.storage.list_runs(writer)
    assert client.get(f"{files}/{uploaded.json()['id']}/content").content == b"original"


@pytest.mark.parametrize("active,other", [("shared", "shared/child"), ("shared/uploads", "shared")])
def test_foreign_publication_into_active_subtree_waits_for_run_end(tmp_path, active, other):
    client, _ = prepare(tmp_path)
    storage = client.app.state.storage
    client.post(SESSIONS, json={"session_id": "writer", "workspace_path": active}).raise_for_status()
    client.post(SESSIONS, json={"session_id": "other", "workspace_path": other}).raise_for_status()
    storage.create_run(RunRecord(id="writing", session_id="writer", metadata={"files": []}))
    files = f"{SESSIONS}/other/files"
    upload = f"{files}/upload?filename=late.csv"
    assert client.post(upload, content=b"draft").status_code == 409
    assert client.get(files).json()["files"] == []
    assert not (tmp_path / "ws" / other / "uploads/late.csv").exists()
    storage.complete_run("writer", "writing", status="completed")
    assert client.post(upload, content=b"draft").status_code == 201


@pytest.mark.parametrize("scope", ["shared", "parent", "child", "alias"])
def test_custom_run_cannot_write_to_project_drive(tmp_path, scope):
    client, payload = prepare(tmp_path)
    storage = client.app.state.storage
    owner = storage.get_session("sample")
    drive = tmp_path / "ws/users" / owner.owner_user_id / "projects" / owner.project_id / "shared"
    alias = tmp_path / "ws/alias"
    alias.symlink_to(drive, target_is_directory=True)
    path = {"shared": drive, "parent": drive.parent, "child": drive / "uploads", "alias": alias}[scope]
    client.post(SESSIONS, json={"session_id": "writer", "workspace_path": str(path)}).raise_for_status()
    response = client.post(f"{SESSIONS}/writer/messages", json={"message": "inspect"})
    assert response.status_code == 409
    assert not storage.list_runs("writer")
    assert client.post(IMPORT, json=payload).status_code == 201
    assert (drive / "uploads/one.txt").read_bytes() == b"first"


def test_project_drive_cannot_replace_reserved_session_input(tmp_path):
    client, payload = prepare(tmp_path)
    storage = client.app.state.storage
    session = storage.get_session("sample")
    project = f"/api/v1/projects/{session.project_id}/files"
    workspace = f"users/{session.owner_user_id}/projects/{session.project_id}/shared"
    assert client.post(SESSIONS, json={"session_id": "reader", "workspace_path": workspace}).status_code == 200
    source = client.post(UPLOAD, content=b"replacement").json()
    metadata = {"name": "one.txt", "path": "uploads/one.txt", "mime_type": "text/plain", "size_bytes": 5}
    assert client.post(f"{SESSIONS}/reader/files", json=metadata).status_code == 200
    storage.create_run(RunRecord(id="reserved", session_id="reader", metadata={"files": [metadata["path"]]}))

    save = {"session_id": "sample", "item_id": source["id"], "source_kind": "file", "overwrite": True}
    assert client.post(f"{project}/save-from-session", json=save).status_code == 409
    assert client.post(f"{project}/upload?filename=one.txt&overwrite=true", content=b"new").status_code == 409
    assert client.delete(f"{project}/{payload['project_file_id']}").status_code == 409
    assert client.post(IMPORT, json=payload).status_code == 201
    assert (tmp_path / "ws" / workspace / metadata["path"]).read_bytes() == b"first"


def test_artifact_delete_respects_other_session_protocol_inputs(tmp_path):
    client, _ = prepare(tmp_path)
    storage = client.app.state.storage
    original = client.post(UPLOAD, content=b"original").json()
    assert client.post(SESSIONS, json={**CREATE, "session_id": "other"}).status_code == 200
    artifact = StoredFile(id="result", name="one.txt", path=original["path"], mime_type="text/plain", size_bytes=8)
    storage.add_file("other", artifact, kind="artifact")
    storage.create_run(RunRecord(id="protocol", session_id="sample", metadata={"protocol_id": "example"}))
    assert client.delete(f"{SESSIONS}/other/artifacts/result").status_code == 409
    assert (tmp_path / "ws/shared" / original["path"]).read_bytes() == b"original"


def test_stale_metadata_cannot_change_replacement_size(tmp_path):
    client, _ = prepare(tmp_path)
    old = client.post(UPLOAD, content=b"old").json()
    metadata = {key: old[key] for key in ("name", "path", "mime_type", "size_bytes")}
    replacement = client.post(UPLOAD, content=b"replacement").json()
    assert client.post(FILES, json=metadata).status_code == 409
    assert client.get(FILES).json()["files"] == [replacement]


@pytest.mark.parametrize("route", ["upload", "import"])
@pytest.mark.parametrize("action", ["delete", "overwrite"])
def test_receipt_matches_publication_before_next_writer(tmp_path, monkeypatch, route, action):
    client, payload = prepare(tmp_path)
    old = client.post(UPLOAD, content=b"old").json()
    module = files if route == "upload" else project_files
    stage = module.staged_file
    snapshot = []

    @contextmanager
    def stage_then_change(*args, **kwargs):
        with stage(*args, **kwargs) as path:
            yield path
        monkeypatch.setattr(module, "staged_file", stage)
        snapshot.extend(client.get(FILES).json()["files"])
        if action == "delete":
            assert client.delete(f"{FILES}/{old['id']}").status_code == 204
        else:
            assert client.post(UPLOAD, content=b"replacement").status_code == 201

    monkeypatch.setattr(module, "staged_file", stage_then_change)
    response = client.post(UPLOAD, content=b"first") if route == "upload" else client.post(IMPORT, json=payload)
    assert response.status_code == 201
    assert snapshot[0]["id"] == old["id"]
    assert [response.json()] == snapshot


def test_example_receipt_survives_subsequent_delete(tmp_path, monkeypatch):
    client, _ = prepare(tmp_path)
    snapshot = []
    lock = files.publication_lock

    @contextmanager
    def release_then_delete():
        with lock:
            yield
        monkeypatch.setattr(files, "publication_lock", lock)
        snapshot.extend(client.get(FILES).json()["files"])
        for item in snapshot:
            assert client.delete(f"{FILES}/{item['id']}").status_code == 204

    monkeypatch.setattr(files, "publication_lock", release_then_delete())
    response = client.post(f"{SESSION}/load-example")
    assert response.status_code == 200
    assert len(snapshot) == 2
    assert response.json()["files"] == snapshot


def test_example_cannot_install_into_recreated_session(tmp_path, monkeypatch):
    client, _ = prepare(tmp_path)
    resolve = files.resolve_example_dataset

    def recreate_during_resolution(example_id):
        assert client.delete(SESSION).status_code == 204
        assert client.post(SESSIONS, json=CREATE).status_code == 200
        return resolve(example_id)

    monkeypatch.setattr(files, "resolve_example_dataset", recreate_during_resolution)
    assert client.post(f"{SESSION}/load-example").status_code == 409
    assert client.get(FILES).json()["files"] == []
    assert not list((tmp_path / "ws/shared/uploads").glob("*"))


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("route", ["upload", "import"])
@pytest.mark.parametrize("before_write", [True, False])
def test_recreated_session_rejects_pending_stage(tmp_path, monkeypatch, route, shared, before_write):
    ready, resume = Event(), Event()
    stream = main._stream_request_body_to_file
    copy = project_files.copy_to_stage

    def pause():
        ready.set()
        assert resume.wait(5)

    async def paused_stream(request, path, limit):
        if path.parent.parent != tmp_path / "ws/shared/uploads":
            return await stream(request, path, limit)
        if before_write:
            pause()
        result = await stream(request, path, limit)
        if not before_write:
            pause()
        return result

    def paused_copy(*args):
        if before_write:
            pause()
        result = copy(*args)
        if not before_write:
            pause()
        return result

    monkeypatch.setattr(main, "_stream_request_body_to_file", paused_stream)
    monkeypatch.setattr(project_files, "copy_to_stage", paused_copy)
    client, payload = prepare(tmp_path)
    if shared:
        assert client.post(SESSIONS, json={**CREATE, "session_id": "other"}).status_code == 200
    with ThreadPoolExecutor(1) as pool:
        if route == "upload":
            pending = pool.submit(client.post, UPLOAD, content=b"first")
        else:
            pending = pool.submit(client.post, IMPORT, json=payload)
        try:
            assert ready.wait(5)
            assert client.delete(SESSION).status_code == 204
            assert client.post(SESSIONS, json=CREATE).status_code == 200
        finally:
            resume.set()
        assert pending.result().status_code == 409
    assert client.get(FILES).json()["files"] == []
    assert not list((tmp_path / "ws/shared/uploads").glob("*"))


def test_delete_waits_for_registration(tmp_path, monkeypatch):
    client, payload = prepare(tmp_path)
    ready, resume = Event(), Event()
    save = client.app.state.storage.add_file_for_user

    def paused_save(*args, **kwargs):
        ready.set()
        assert resume.wait(5)
        return save(*args, **kwargs)

    monkeypatch.setattr(client.app.state.storage, "add_file_for_user", paused_save)
    with ThreadPoolExecutor(2) as pool:
        publication = pool.submit(client.post, IMPORT, json=payload)
        assert ready.wait(5)
        deletion = pool.submit(client.delete, SESSION)
        try:
            with pytest.raises(TimeoutError):
                deletion.result(timeout=0.3)
        finally:
            resume.set()
        assert publication.result().status_code == 201
        assert deletion.result().status_code == 204
    assert client.post(SESSIONS, json=CREATE).status_code == 200
    assert client.get(FILES).json()["files"] == []


@pytest.mark.parametrize("source", ["session", "project"])
def test_shared_writer_cannot_replace_another_active_sessions_unselected_draft(tmp_path, source):
    client, _ = prepare(tmp_path)
    storage = client.app.state.storage
    owner = storage.get_session("sample")
    other_path = "shared"
    target = UPLOAD
    if source == "project":
        other_path = f"users/{owner.owner_user_id}/projects/{owner.project_id}/shared"
        target = f"/api/v1/projects/{owner.project_id}/files/upload?filename=one.txt&overwrite=true"
    else:
        assert client.post(UPLOAD, content=b"first").is_success
    client.post(SESSIONS, json={"session_id": "reader", "workspace_path": other_path}).raise_for_status()
    registration = {"path": "uploads/one.txt", "name": "draft.txt", "mime_type": "text/plain", "size_bytes": 5}
    client.post(f"{SESSIONS}/reader/files", json=registration).raise_for_status()
    storage.create_run(RunRecord(id="reading", session_id="reader", metadata={"files": []}))
    assert client.post(target, content=b"new").status_code == 409
    assert (tmp_path / "ws" / other_path / registration["path"]).read_bytes() == b"first"
    storage.complete_run("reader", "reading", status="completed")
    assert client.post(target, content=b"new").is_success


@pytest.mark.parametrize("path", ["shared", "shared/child", "alias", "parent"])
def test_overlapping_workspaces_are_reserved_until_execution_ends(tmp_path, path):
    client, _ = prepare(tmp_path)
    storage = client.app.state.storage
    other_path = path
    active_session = "sample"
    if path == "alias":
        (tmp_path / "ws/alias").symlink_to(tmp_path / "ws/shared", target_is_directory=True)
    if path == "parent":
        active_session = "child"
        other_path = "shared"
        client.post(SESSIONS, json={"session_id": "child", "workspace_path": "shared/child"}).raise_for_status()
    client.post(SESSIONS, json={"session_id": "other", "workspace_path": other_path}).raise_for_status()
    storage.create_run(RunRecord(id="writing", session_id=active_session, metadata={"files": []}))
    response = client.post(f"{SESSIONS}/other/messages", json={"message": "inspect"})
    assert response.status_code == 409
    assert not storage.list_runs("other")
    assert not storage.get_session("other").messages
    storage.complete_run(active_session, "writing", status="completed")
    assert client.post(f"{SESSIONS}/other/messages", json={"message": "inspect"}).status_code == 200
    assert storage.list_runs("other")[0].status == "completed"
