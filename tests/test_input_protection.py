"""Check registration integrity with synthetic storage and real Fusion worker lifecycles."""

import os
import stat
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app

BASE = "/api/v1/sessions/analysis"
ORIGINAL = b'{"source": "original"}\n'
DAMAGED = b'{"source": "replaced"}\n'


class Runtime:
    def __init__(self):
        self.operation = lambda: None
        self.confirmed = False

    def create_session(self, *, session_id, workspace_path):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, **kwargs):
        self.operation()
        if message == "uncertain":
            yield AgentEvent(type="error", metadata={"error_code": "executor_stream_incomplete"})
        yield AgentEvent(type="final_answer", content="Finished")
        yield AgentEvent(type="done", metadata={"ok": message == "inspect"})

    def cancel_run(self, session_id, run_id):
        return {"accepted": True, "terminated": self.confirmed, "namespace_reset": False}


def app(tmp_path, runtime):
    return create_app(
        workspace_root=str(tmp_path / "workspace"),
        storage_path=str(tmp_path / "db" / "fusion.sqlite"),
        runtime_client_factory=lambda: runtime,
    )


@pytest.fixture
def study(tmp_path):
    runtime = Runtime()
    with TestClient(app(tmp_path, runtime)) as client:
        client.post("/api/v1/sessions", json={"session_id": "analysis"}).raise_for_status()
        data = client.post(BASE + "/files/upload?filename=input.csv", content=b"group,value\na,1\n").json()
        workspace = tmp_path / "workspace" / "analysis"
        path = workspace / "inventory.json"
        path.write_bytes(ORIGINAL)
        entry = client.post(
            BASE + "/files",
            json={"name": path.name, "path": path.name, "size_bytes": len(ORIGINAL), "mime_type": "application/json"},
        ).json()
        yield client, runtime, workspace, data, entry


def send(client, files, message="inspect"):
    response = client.post(BASE + "/messages", json={"message": message, "files": files})
    response.raise_for_status()
    return client.app.state.storage.get_run("analysis", response.headers["x-run-id"])


@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("operation", ["truncate", "replace", "remove", "symlink", "directory"])
def test_registered_file_restored_without_certifying_the_run(study, tmp_path, operation, bound):
    client, runtime, workspace, data, entry = study
    path = workspace / entry["path"]
    other = tmp_path / "independent"
    other.write_bytes(b"outside")

    def change():
        original_mtime = path.stat().st_mtime_ns
        if operation == "truncate":
            assert len(DAMAGED) == len(ORIGINAL)
            path.write_bytes(DAMAGED)
            os.utime(path, ns=(original_mtime, original_mtime))
        elif operation == "replace":
            temp = workspace / "new"
            temp.write_bytes(DAMAGED)
            temp.replace(path)
        else:
            path.unlink()
            if operation == "symlink":
                path.symlink_to(other)
            if operation == "directory":
                path.mkdir()
                (path / "preserve.txt").write_text("new content")
        (workspace / "partial.txt").write_text("partial")

    runtime.operation = change
    run = send(client, [entry["path"] if bound else data["path"]])
    assert run.status == "failed" and not run.frozen_report()
    assert "restored" in run.error_summary.lower()
    assert path.read_bytes() == ORIGINAL and not path.is_symlink()
    assert client.get(f"{BASE}/files/{entry['id']}/content").content == ORIGINAL
    assert other.read_bytes() == b"outside"
    if operation == "directory":
        assert [p.read_text() for p in workspace.rglob("preserve.txt")] == ["new content"]
    stored = client.app.state.storage.get_session("analysis")
    assert [a.name for a in stored.artifacts] == ["partial.txt"]
    assert [m.role for m in stored.messages] == ["user"]
    runtime.operation = lambda: None
    retry = client.post(BASE + "/messages", json={"message": "inspect", "retry_run_id": run.id})
    retry.raise_for_status()
    assert client.app.state.storage.get_run("analysis", retry.headers["x-run-id"]).status == "completed"


def test_uploaded_and_registered_inputs_restored_together_even_on_failure(study):
    client, runtime, workspace, data, entry = study
    upload = workspace / data["path"]
    contents = upload.read_bytes()

    def change():
        upload.unlink()
        upload.parent.rmdir()
        (workspace / entry["path"]).write_bytes(DAMAGED)

    runtime.operation = change
    run = send(client, [data["path"]], "failed")
    assert run.status == "failed"
    assert upload.read_bytes() == contents
    assert (workspace / entry["path"]).read_bytes() == ORIGINAL


def test_pending_cancellation_waits_for_proof_then_restores_after_restart(study, tmp_path):
    client, runtime, workspace, data, entry = study
    path = workspace / entry["path"]
    runtime.operation = lambda: path.write_bytes(DAMAGED)
    run = send(client, [data["path"]], "uncertain")
    assert run.status == "running" and path.read_bytes() == DAMAGED
    runtime.confirmed = True
    with TestClient(app(tmp_path, runtime)) as restarted:
        detail = restarted.get(f"{BASE}/runs/{run.id}").json()
        assert detail["run"]["status"] == "cancelled"
        assert path.read_bytes() == ORIGINAL


@pytest.mark.parametrize("action", ["replace", "delete"])
def test_user_draft_changes_win_while_running(study, action):
    client, runtime, workspace, data, entry = study
    entered, resume = Event(), Event()

    def pause():
        entered.set()
        assert resume.wait(10)

    runtime.operation = pause
    with ThreadPoolExecutor() as pool:
        job = pool.submit(send, client, [entry["path"]])
        try:
            assert entered.wait(5)
            if action == "replace":
                client.post(
                    BASE + "/files/upload?filename=input.csv&overwrite=true", content=b"edited"
                ).raise_for_status()
            else:
                client.delete(f"{BASE}/files/{data['id']}").raise_for_status()
        finally:
            resume.set()
        assert job.result(timeout=10).status == "completed"
    upload = workspace / data["path"]
    if action == "replace":
        assert upload.read_bytes() == b"edited"
    else:
        assert not upload.exists()


def test_reuse_private_copy_and_respect_user_deletion(study, tmp_path):
    client, _, workspace, data, entry = study
    vault = tmp_path / "db" / "fusion.sqlite.inputs"

    def copies():
        return [file for file in vault.rglob("*") if file.is_file() and file.read_bytes() == ORIGINAL]

    assert send(client, [data["path"]]).status == "completed"
    (copy,) = copies()
    saved = copy.stat()
    assert stat.S_IMODE(copy.parent.stat().st_mode) == stat.S_IMODE(vault.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(file.stat().st_mode) == 0o600 for file in vault.rglob("*") if file.is_file())
    assert not copy.samefile(workspace / entry["path"])
    assert not copy.is_relative_to(workspace)
    assert send(client, [entry["path"]]).status == "completed"
    assert copy.stat().st_ino == saved.st_ino and copy.stat().st_mtime_ns == saved.st_mtime_ns
    client.delete(f"{BASE}/files/{entry['id']}").raise_for_status()
    assert not copies()
    client.delete(BASE).raise_for_status()
    assert not any(file.is_file() for file in vault.rglob("*"))


@pytest.mark.parametrize("operation", ["chmod", "touch", "replace"])
def test_permission_or_timestamp_changes_only_require_rechecking_bytes(study, operation):
    client, runtime, workspace, _, entry = study
    path = workspace / entry["path"]

    def update():
        if operation == "chmod":
            path.chmod(0o640)
        elif operation == "touch":
            os.utime(path, ns=(1, 1))
        else:
            staged = workspace / "same"
            staged.write_bytes(ORIGINAL)
            staged.replace(path)

    runtime.operation = update
    assert send(client, [entry["path"]]).status == "completed"
    assert path.read_bytes() == ORIGINAL


@pytest.mark.parametrize("action", ["reregister", "metadata", "overwrite", "upload", "import", "example"])
def test_user_publication_during_execution_protects_the_latest_draft(study, action):
    client, runtime, workspace, data, entry = study
    files = BASE + "/files"
    target = {}
    selected = data if action in {"reregister", "metadata"} else entry
    project = client.get(BASE).json()["project_id"]

    def update():
        if action in {"reregister", "metadata"}:
            name = entry["path"] if action == "reregister" else "new.txt"
            path = workspace / name
            if action == "metadata":
                path.write_bytes(ORIGINAL)
            request = {"path": name, "name": name, "mime_type": "text/plain", "size_bytes": len(ORIGINAL)}
            response = client.post(files, json=request)
        elif action == "example":
            response = client.post(BASE + "/load-example")
        elif action == "import":
            shared = client.post(f"/api/v1/projects/{project}/files/upload?filename=input.csv", content=b"from project")
            shared.raise_for_status()
            response = client.post(
                files + "/import-from-project", json={"project_file_id": shared.json()["id"], "overwrite": True}
            )
        else:
            name = "input.csv" if action == "overwrite" else "new.csv"
            response = client.post(files + f"/upload?filename={name}&overwrite=true", content=b"user draft")
        response.raise_for_status()
        item = response.json()["files"][0] if action == "example" else response.json()
        path = workspace / item["path"]
        target.update(item=item, content=path.read_bytes())
        path.write_bytes(DAMAGED)

    runtime.operation = update
    run = send(client, [selected["path"]])
    assert target and run.status == "failed" and "restored" in run.error_summary.lower()
    assert not run.frozen_report()
    download = client.get(f"{files}/{target['item']['id']}/content")
    assert download.status_code == 200 and download.content == target["content"]
    assert not any(e.type == "final_answer" for e in client.app.state.storage.list_events("analysis", run.id))


def test_one_bad_recovery_copy_does_not_prevent_recovering_other_files(study):
    client, runtime, workspace, data, entry = study
    vault = client.app.state.storage.input_backup_root
    first = workspace / data["path"]
    original = first.read_bytes()

    def damage():
        copy = next(p for p in vault.rglob("*") if p.is_file() and p.read_bytes() == original)
        copy.write_bytes(b"damaged backup")
        first.write_bytes(DAMAGED)
        (workspace / entry["path"]).write_bytes(DAMAGED)

    runtime.operation = damage
    run = send(client, [data["path"]])
    assert run.status == "failed" and not run.frozen_report()
    assert first.read_bytes() == DAMAGED
    for endpoint in ("content", "preview", "table"):
        assert client.get(f"{BASE}/files/{data['id']}/{endpoint}").status_code == 409
    assert (workspace / entry["path"]).read_bytes() == ORIGINAL
    assert "integrity" in run.error_summary.lower()


def test_unrelated_external_drift_does_not_replace_a_verified_copy(study):
    client, _, workspace, data, entry = study
    vault = client.app.state.storage.input_backup_root
    path = workspace / data["path"]
    original = path.read_bytes()
    assert send(client, [entry["path"]]).status == "completed"
    path.write_bytes(DAMAGED)
    assert send(client, [entry["path"]]).status == "completed"
    assert any(p.is_file() and p.read_bytes() == original for p in vault.rglob("*"))
    assert not any(p.is_file() and p.read_bytes() == DAMAGED for p in vault.rglob("*"))


def test_explicit_artifact_deletion_removes_the_recovery_copy(study):
    client, runtime, workspace, data, _ = study
    vault = client.app.state.storage.input_backup_root
    contents = b"derived table\n"
    runtime.operation = lambda: (workspace / "derived.csv").write_bytes(contents)
    assert send(client, [data["path"]]).status == "completed"
    item = client.get(BASE + "/artifacts").json()["artifacts"][0]
    runtime.operation = lambda: None
    assert send(client, [item["path"]]).status == "completed"
    assert any(p.is_file() and p.read_bytes() == contents for p in vault.rglob("*"))
    assert client.delete(f"{BASE}/artifacts/{item['id']}").status_code == 204
    assert not any(p.is_file() and p.read_bytes() == contents for p in vault.rglob("*"))


def test_pending_metadata_during_execution_cannot_create_a_recovery_obligation(study):
    client, runtime, _, data, _ = study
    request = {"path": "pending.json", "name": "pending.json", "mime_type": "application/json", "size_bytes": 2}
    responses = []
    runtime.operation = lambda: responses.append(client.post(BASE + "/files", json=request))
    run = send(client, [data["path"]])
    assert [response.status_code for response in responses] == [200]
    assert run.status == "completed"
    assert responses[0].json() in client.get(BASE + "/files").json()["files"]
    assert client.post(BASE + "/files", json=request).status_code == 200


@pytest.mark.parametrize("during_run", [False, True])
def test_metadata_repeated_after_bytes_arrive_keeps_a_recoverable_copy(study, during_run):
    client, runtime, workspace, data, _ = study
    path = workspace / "pending.json"
    request = {"path": path.name, "name": path.name, "mime_type": "application/json", "size_bytes": len(ORIGINAL)}
    initial = None if during_run else client.post(BASE + "/files", json=request).json()

    def publish_and_change():
        first = initial or client.post(BASE + "/files", json=request).json()
        path.write_bytes(ORIGINAL)
        registered = client.post(BASE + "/files", json=request)
        registered.raise_for_status()
        assert registered.json()["id"] == first["id"]
        path.write_bytes(DAMAGED)

    runtime.operation = publish_and_change
    run = send(client, [data["path"]])
    assert path.read_bytes() == ORIGINAL
    assert run.status == "failed" and "restored" in run.error_summary


def test_metadata_rename_cannot_legitimize_overwritten_bytes(study):
    client, runtime, workspace, data, entry = study
    path = workspace / entry["path"]

    def change_then_rename():
        path.write_bytes(DAMAGED)
        request = {key: entry[key] for key in ("path", "mime_type", "size_bytes")}
        renamed = client.post(BASE + "/files", json={**request, "name": "renamed"})
        renamed.raise_for_status()

    runtime.operation = change_then_rename
    run = send(client, [data["path"]])
    assert run.status == "failed" and path.read_bytes() == ORIGINAL
    assert any(f["name"] == "renamed" for f in client.get(BASE + "/files").json()["files"])


@pytest.mark.parametrize("action", ["overwrite", "delete"])
def test_metadata_publication_cannot_revive_a_stale_registration(study, monkeypatch, action):
    from services.fusion_api.app.routers import files

    client, _, workspace, data, _ = study
    name = "input.csv"
    path = workspace / data["path"]
    path.write_bytes(b"shorter")
    original = files.publish_registration
    current = []

    def publish_after_change(*args, **kwargs):
        monkeypatch.setattr(files, "publish_registration", original)
        if action == "overwrite":
            replacement = client.post(BASE + "/files/upload?filename=input.csv&overwrite=true", content=b"updated")
            replacement.raise_for_status()
            current.append(replacement.json())
        else:
            client.delete(f"{BASE}/files/{data['id']}").raise_for_status()
        return original(*args, **kwargs)

    monkeypatch.setattr(files, "publish_registration", publish_after_change)
    request = {"path": data["path"], "name": name, "mime_type": "text/csv", "size_bytes": 7}
    response = client.post(BASE + "/files", json=request)
    assert response.status_code == 409
    records = [f for f in client.get(BASE + "/files").json()["files"] if f["path"] == data["path"]]
    assert records == current
    if action == "overwrite":
        assert path.read_bytes() == b"updated"
    else:
        assert not path.exists()


def test_deleted_draft_is_not_recached_after_concurrent_copy(study, monkeypatch):
    from services.fusion_api.app import input_protection

    client, _, workspace, data, entry = study
    vault = client.app.state.storage.input_backup_root
    target = workspace / entry["path"]
    copy = input_protection._digest

    def delete_after_copy(source, *, copy_to=None):
        digest = copy(source, copy_to=copy_to)
        if source == target and copy_to:
            monkeypatch.setattr(input_protection, "_digest", copy)
            client.delete(f"{BASE}/files/{entry['id']}").raise_for_status()
            target.write_bytes(ORIGINAL)
        return digest

    monkeypatch.setattr(input_protection, "_digest", delete_after_copy)
    assert send(client, [data["path"]]).status == "completed"
    assert not any(p.is_file() and p.read_bytes() == ORIGINAL for p in vault.rglob("*"))


def test_permission_loss_does_not_prevent_recovery(study, monkeypatch):
    from services.fusion_api.app import input_protection

    client, runtime, workspace, data, entry = study
    target = workspace / entry["path"]
    digest = input_protection._digest

    def unreadable(source, *, copy_to=None):
        if source == target:
            raise PermissionError("unreadable input")
        return digest(source, copy_to=copy_to)

    def damage():
        target.write_bytes(DAMAGED)
        monkeypatch.setattr(input_protection, "_digest", unreadable)

    runtime.operation = damage
    run = send(client, [data["path"]])
    assert target.read_bytes() == ORIGINAL
    assert run.status == "failed" and "restored" in run.error_summary


@pytest.mark.parametrize("action", ["remove", "symlink", "missing_pair", "missing_directory", "wrong_run"])
def test_lost_or_unsafe_metadata_cannot_certify_the_run(study, tmp_path, action):
    client, runtime, workspace, data, entry = study
    vault = client.app.state.storage.input_backup_root
    outside = tmp_path / "external.json"
    outside.write_text('{"run_id": "another"}')

    def disrupt():
        copy = next(p for p in vault.rglob("*") if p.is_file() and p.read_bytes() == ORIGINAL)
        record = copy.with_suffix(".json")
        record.unlink()
        if action == "symlink":
            record.symlink_to(outside)
        if action == "missing_pair":
            copy.unlink()
        if action == "missing_directory":
            copy.parent.rename(tmp_path / "unavailable")
        if action == "wrong_run":
            record.write_text('{"run_id": "another", "sha256": "invalid"}')
        (workspace / entry["path"]).write_bytes(DAMAGED)

    runtime.operation = disrupt
    run = send(client, [data["path"]])
    assert run.status == "failed" and "integrity" in run.error_summary.lower()
    assert outside.read_text() == '{"run_id": "another"}'
    assert not run.frozen_report()
    download = client.get(f"{BASE}/files/{entry['id']}/content")
    assert download.status_code == 409 or download.content == ORIGINAL
    assert not any(e.type == "final_answer" for e in client.app.state.storage.list_events("analysis", run.id))


def test_missing_recovery_pair_after_new_upload_blocks_success(study):
    client, runtime, workspace, data, _ = study
    vault = client.app.state.storage.input_backup_root

    def disrupt():
        item = client.post(BASE + "/files/upload?filename=late.csv", content=b"later draft").json()
        copy = next(p for p in vault.rglob("*") if p.is_file() and p.read_bytes() == b"later draft")
        copy.with_suffix(".json").unlink()
        copy.unlink()
        (workspace / item["path"]).write_bytes(DAMAGED)

    runtime.operation = disrupt
    run = send(client, [data["path"]])
    assert run.status == "failed" and "integrity" in run.error_summary.lower()
    assert not run.frozen_report()
