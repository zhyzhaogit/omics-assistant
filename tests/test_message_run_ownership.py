"""Message ownership and retry must survive reloads, forks and changed inputs."""

from __future__ import annotations

import json
import os
import sqlite3
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import retry_workspace_path
from services.fusion_api.app.db.migrations import migrate_database_file
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord, StoredFile
from services.fusion_api.app.storage import SQLiteFusionStorage

BASE = "/api/v1/sessions/owned"


@pytest.fixture
def conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", '[{"id":"small","model":"test-model"}]')
    received = []

    class Runtime:
        def create_session(self, *, session_id, workspace_path):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files, history, task_context, execution_mode, **kwargs):
            received.append((files, history, task_context, execution_mode))
            if message == "collision" and task_context.get("retry_run_id"):
                results = retry_workspace_path(tmp_path / session_id, kwargs["run_id"]) / "results"
                for name in ("input.csv", "live.csv"):
                    path = results / name
                    if name == "live.csv":
                        path.write_text("live result")
                    yield AgentEvent(
                        type="artifact_created",
                        session_id=session_id,
                        metadata={"path": f"results/{name}", "name": name},
                    )
                (results / "partial.csv").write_text("scan result")
            if message != "fail":
                yield AgentEvent(type="final_answer", content="Same answer.", session_id=session_id)
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": message != "fail"})

    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path), storage_path=str(tmp_path / "db"))
    with TestClient(app) as client:
        assert client.post("/api/v1/sessions", json={"session_id": "owned"}).is_success
        yield client, received


def test_repeated_text_restores_only_original_history_inputs_and_options(conversation, tmp_path):
    client, received = conversation
    first = client.post(f"{BASE}/messages", json={"message": "repeat"}).headers["x-run-id"]
    payload = {
        "message": "repeat",
        "execution_mode": "plan",
        "selected_skills": ["verify-analysis-outputs"],
        "model_profile_id": "small",
    }
    second = client.post(f"{BASE}/messages", json=payload).headers["x-run-id"]
    failed = client.post(f"{BASE}/messages", json={"message": "fail"}).headers["x-run-id"]
    assert client.post(f"{BASE}/files/upload?filename=draft.csv", content=b"draft").status_code == 201
    projection = client.get(f"{BASE}/projection").json()
    assert [m["run_id"] for m in projection["messages"]] == [first, first, second, second, failed]
    assert all(m.get("can_retry") for m in projection["messages"] if m["role"] == "user")
    assert not any(m.get("has_report") for m in projection["messages"])
    assert projection["messages"] == projection["session"]["messages"]
    assert [m.run_id for m in SQLiteFusionStorage(tmp_path / "db").get_session("owned").messages] == [
        first,
        first,
        second,
        second,
        failed,
    ]

    source = second
    for _ in range(2):
        retry = client.post(f"{BASE}/messages", json={"message": "repeat", "files": [], "retry_run_id": source})
        assert retry.is_success
        assert retry.headers["x-run-id"] != source
        files, history, context, mode = received[-1]
        assert not files and not context["inputs"]
        assert history == received[1][1] and len(history) == 2
        assert context["model_profile_id"] == "small"
        assert context["selected_skill_ids"] == payload["selected_skills"]
        assert mode == "plan"
        source = retry.headers["x-run-id"]


@pytest.mark.parametrize("change", ["remove", "new-id", "overwrite", "unregistered-edit"])
def test_retry_refuses_changed_input_before_admitting_run(conversation, tmp_path, change):
    client, received = conversation
    upload = f"{BASE}/files/upload?filename=input.csv"
    original = client.post(upload, content=b"original").json()
    response = client.post(f"{BASE}/messages", json={"message": "verify", "files": [original["path"]]})
    retry = {"retry_run_id": response.headers["x-run-id"], "message": "verify"}
    if change in {"remove", "new-id"}:
        assert client.delete(f"{BASE}/files/{original['id']}").is_success
        if change == "new-id":
            assert client.post(upload, content=b"original").json()["id"] != original["id"]
    elif change == "overwrite":
        assert client.post(upload + "&overwrite=true", content=b"modified").is_success
    else:
        (tmp_path / "owned" / original["path"]).write_bytes(b"modified")
    assert client.post(f"{BASE}/messages", json=retry).status_code == 409
    assert len(received) == 1
    assert len(client.get(f"{BASE}/projection").json()["runs"]) == 1


@pytest.mark.parametrize("change", ["overwrite", "replace", "remove", "implicit", "unrelated"])
def test_admission_rechecks_only_bound_uploads_in_the_write_transaction(conversation, monkeypatch, change):
    from services.fusion_api.app.routers import runs

    client, received = conversation
    upload = f"{BASE}/files/upload?filename="
    original = client.post(upload + "input.csv", content=b"before").json()
    assert client.post(upload + "draft.csv", content=b"draft").is_success
    digest = runs.history_digests

    def concurrent_change(messages):
        monkeypatch.setattr(runs, "history_digests", digest)
        if change in {"remove", "replace"}:
            assert client.delete(f"{BASE}/files/{original['id']}").is_success
            if change == "replace":
                assert client.post(upload + "input.csv", content=b"before").is_success
        else:
            name = "draft.csv" if change == "unrelated" else "input.csv"
            assert client.post(upload + name + "&overwrite=true", content=b"change").is_success
        return digest(messages)

    monkeypatch.setattr(runs, "history_digests", concurrent_change)
    files = [] if change == "implicit" else [original["path"]]
    response = client.post(f"{BASE}/messages", json={"message": "check", "files": files})
    if change == "unrelated":
        assert response.is_success and len(received) == 1
        assert [item["id"] for item in received[0][2]["inputs"]] == [original["id"]]
    else:
        assert response.status_code == 409
        assert not received and not client.app.state.storage.list_runs("owned")
        assert not client.app.state.storage.get_session("owned").messages


@pytest.mark.parametrize("with_initial_file", [True, False])
def test_implicit_manifest_uses_only_the_inputs_at_reservation(conversation, monkeypatch, with_initial_file):
    from services.fusion_api.app.routers import runs

    client, received = conversation
    upload = f"{BASE}/files/upload?filename="
    if with_initial_file:
        assert client.post(upload + "notes.txt", content=b"original").status_code == 201
    freeze = runs.freeze_run_inputs

    def upload_draft_after_reservation(*args, **kwargs):
        assert client.post(upload + "counts.csv", content=b"feature,a,b\nx,1,2\n").status_code == 201
        return freeze(*args, **kwargs)

    monkeypatch.setattr(runs, "freeze_run_inputs", upload_draft_after_reservation)
    response = client.post(f"{BASE}/messages", json={"message": "inspect"})
    run = client.app.state.storage.get_run("owned", response.headers["x-run-id"])
    assert run.status == "completed"
    context = run.metadata["input_context"]
    assert context["inputs"] == context["available_inputs"] == received[0][2]["inputs"]
    assert [item["name"] for item in context["inputs"]] == (["notes.txt"] if with_initial_file else [])
    assert "counts.csv" not in context["manifest"]["file_hashes"]


@pytest.mark.parametrize("retry,selected", [(False, True), (True, False), (False, False)])
def test_reservation_protects_only_bound_inputs_while_freezing(conversation, monkeypatch, retry, selected):
    from services.fusion_api.app.routers import runs

    client, received = conversation
    upload = f"{BASE}/files/upload?filename="
    paths = [client.post(upload + "bound.csv", content=b"bound").json()["path"]] if selected else []
    original = client.post(f"{BASE}/messages", json={"message": "inspect", "files": paths})
    draft = client.post(upload + "draft.csv", content=b"draft").json()
    freeze = runs.freeze_run_inputs
    statuses = []

    def edit_during_admission(*args, **kwargs):
        if selected:
            statuses.append(client.post(upload + "bound.csv&overwrite=true", content=b"change").status_code)
        statuses.append(client.post(upload + "draft.csv&overwrite=true", content=b"change").status_code)
        statuses.append(client.delete(f"{BASE}/files/{draft['id']}").status_code)
        return freeze(*args, **kwargs)

    monkeypatch.setattr(runs, "freeze_run_inputs", edit_during_admission)
    options = {"retry_run_id": original.headers["x-run-id"]} if retry else {}
    response = client.post(f"{BASE}/messages", json={"message": "inspect", **options})
    assert statuses == ([409, 201, 204] if selected else [201, 204])
    assert response.is_success and len(received) == 2
    assert [item["path"] for item in received[-1][2]["inputs"]] == paths


def test_follow_up_reserves_only_matching_file_ids_and_paths(conversation, monkeypatch):
    from services.fusion_api.app.routers import runs

    client, received = conversation
    upload = f"{BASE}/files/upload?filename="
    stable = client.post(upload + "stable.csv", content=b"stable").json()
    old = client.post(upload + "draft.csv", content=b"same").json()
    original = client.post(f"{BASE}/messages", json={"message": "inspect", "files": [stable["path"], old["path"]]})
    assert original.is_success
    assert client.delete(f"{BASE}/files/{old['id']}").status_code == 204
    fresh = client.post(upload + "draft.csv", content=b"same").json()
    assert fresh["id"] != old["id"] and fresh["path"] == old["path"]
    freeze = runs.freeze_run_inputs
    statuses = []

    def edit_inputs():
        statuses.append(client.post(upload + "draft.csv&overwrite=true", content=b"edited").status_code)
        statuses.append(client.delete(f"{BASE}/files/{stable['id']}").status_code)

    def edit_around_freeze(*args, **kwargs):
        edit_inputs()
        context = freeze(*args, **kwargs)
        edit_inputs()
        return context

    monkeypatch.setattr(runs, "freeze_run_inputs", edit_around_freeze)
    response = client.post(f"{BASE}/messages", json={"message": "continue"})
    assert statuses == [201, 409, 201, 409]
    run = client.app.state.storage.get_run("owned", response.headers["x-run-id"])
    assert run.metadata["files"] == [stable["path"]]
    assert run.metadata["input_context"]["validation_context_invalidated"]
    assert [item["id"] for item in received[1][2]["inputs"]] == [stable["id"]]


@pytest.mark.parametrize("before,after", [(b"old", b"longer"), (b"old", b""), (b"", b""), (b"same", b"same")])
def test_legacy_input_freezes_actual_size_and_digest(conversation, tmp_path, before, after):
    client, received = conversation
    path = tmp_path / "owned" / "notes.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(before)
    record = client.post(
        f"{BASE}/files",
        json={"name": path.name, "path": path.name, "mime_type": "text/plain", "size_bytes": len(before)},
    ).json()
    assert not record["sha256"]
    path.write_bytes(after)
    response = client.post(f"{BASE}/messages", json={"message": "inspect", "files": [path.name]})
    run = client.app.state.storage.get_run("owned", response.headers["x-run-id"])
    assert run.status == "completed"
    (item,) = run.metadata["input_context"]["inputs"]
    assert item["size_bytes"] == len(after)
    assert item["sha256"] == sha256(after).hexdigest()
    assert received[0][2]["inputs"] == [item]


def test_explicit_attachment_cannot_discard_a_registered_digest(conversation, tmp_path):
    client, received = conversation
    record = client.post(f"{BASE}/files/upload?filename=input.csv", content=b"original").json()
    (tmp_path / "owned" / record["path"]).write_bytes(b"modified")
    response = client.post(f"{BASE}/messages", json={"message": "verify", "files": [record["path"]]})
    assert response.status_code == 200 and "event: error" in response.text
    assert not received
    (run,) = client.app.state.storage.list_runs("owned")
    assert run.status == "failed" and not run.frozen_report()


@pytest.mark.parametrize("collision", ["file", "artifact"])
def test_retry_archives_live_and_scanned_outputs_colliding_with_later_files(conversation, tmp_path, collision):
    client, _ = conversation
    workspace = tmp_path / "owned"
    results = workspace / "results"
    results.mkdir()

    def register(name, kind="file"):
        (results / name).write_text("session")
        metadata = {"name": name, "path": f"results/{name}", "mime_type": "text/csv", "size_bytes": 7}
        if kind == "artifact":
            client.app.state.storage.add_file("owned", StoredFile(id=f"old-{name}", **metadata), kind=kind)
        else:
            assert client.post(f"{BASE}/files", json=metadata).is_success

    register("input.csv")
    payload = {"message": "collision", "files": ["results/input.csv"]}
    source = client.post(f"{BASE}/messages", json=payload).headers["x-run-id"]
    register("live.csv", collision)
    register("partial.csv", collision)
    response = client.post(f"{BASE}/messages", json={"message": "collision", "retry_run_id": source})
    rid = response.headers["x-run-id"]
    detail = client.get(f"{BASE}/runs/{rid}").json()
    assert detail["run"]["status"] == "completed"
    types = [event["type"] for event in detail["events"] if event["type"] in {"artifact_created", "final_answer"}]
    assert types == ["artifact_created", "artifact_created", "final_answer"]
    outputs = [event["metadata"] for event in detail["events"] if event["type"] == "artifact_created"]
    assert all(item["path"].startswith(f".artifacts/{rid}/") for item in outputs)
    assert [(item["source_path"], (workspace / item["path"]).read_text()) for item in outputs] == [
        ("results/live.csv", "live result"),
        ("results/partial.csv", "scan result"),
    ]
    assert not retry_workspace_path(workspace, rid).exists()
    for name in ("input.csv", "live.csv", "partial.csv"):
        assert (results / name).read_text() == "session"


def test_retry_keeps_unarchived_results_when_finalization_fails(conversation, tmp_path, monkeypatch):
    client, _ = conversation
    source = client.post(f"{BASE}/messages", json={"message": "compute"}).headers["x-run-id"]

    def broken_archive(*args, run_id, retry, **kwargs):
        assert retry
        (tmp_path / "owned/.scratch" / f"retry-{run_id}" / "partial.csv").write_bytes(b"result")
        raise OSError("archive failed")

    monkeypatch.setattr(client.app.state.deps, "reconcile_workspace_artifacts", broken_archive)
    response = client.post(f"{BASE}/messages", json={"message": "compute", "retry_run_id": source})
    run_id = response.headers["x-run-id"]
    detail = client.get(f"{BASE}/runs/{run_id}").json()
    assert detail["run"]["status"] == "failed"
    assert detail["events"][-2]["metadata"]["error_code"] == "finalization_failed"
    assert (tmp_path / "owned/.scratch" / f"retry-{run_id}" / "partial.csv").read_bytes() == b"result"


@pytest.mark.parametrize("error_at", ["directory", "entry"])
def test_retry_scan_errors_preserve_results(conversation, tmp_path, monkeypatch, error_at):
    client, _ = conversation
    source = client.post(f"{BASE}/messages", json={"message": "compute"}).headers["x-run-id"]
    walk = os.fwalk
    stat = os.stat

    def fail_scan(path, *args, **kwargs):
        (path / "partial.csv").write_bytes(b"result")
        if error_at == "directory":
            if kwargs.get("onerror"):
                kwargs["onerror"](PermissionError("cannot list directory"))
            return
        yield from walk(path, *args, **kwargs)

    def fail_stat(path, *args, **kwargs):
        if path == "partial.csv" and kwargs.get("dir_fd") is not None:
            raise PermissionError("cannot stat output")
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "fwalk", fail_scan)
    monkeypatch.setattr(os, "stat", fail_stat)
    response = client.post(f"{BASE}/messages", json={"message": "compute", "retry_run_id": source})
    run_id = response.headers["x-run-id"]
    detail = client.get(f"{BASE}/runs/{run_id}").json()
    assert detail["run"]["status"] == "failed"
    assert detail["events"][-2]["metadata"]["error_code"] == "finalization_failed"
    assert (tmp_path / "owned/.scratch" / f"retry-{run_id}" / "partial.csv").read_bytes() == b"result"


def test_retry_preparation_failure_releases_only_its_input_copies(conversation, tmp_path, monkeypatch):
    client, _ = conversation
    upload = client.post(f"{BASE}/files/upload?filename=input.csv", content=b"original").json()
    message = {"message": "compute", "files": [upload["path"]]}
    source = client.post(f"{BASE}/messages", json=message).headers["x-run-id"]

    def fail_context(*args, **kwargs):
        raise ValueError("cannot freeze context")

    monkeypatch.setattr("services.fusion_api.app.routers.runs.build_task_context", fail_context)
    response = client.post(f"{BASE}/messages", json={"message": "compute", "retry_run_id": source})
    run_id = response.headers["x-run-id"]
    assert client.get(f"{BASE}/runs/{run_id}").json()["run"]["status"] == "failed"
    assert not (tmp_path / "owned/.scratch" / f"retry-{run_id}").exists()
    assert (tmp_path / "owned" / upload["path"]).read_bytes() == b"original"


def test_retry_rejects_foreign_runs_unsupported_runs_and_client_overrides(conversation):
    client, received = conversation
    rid = client.post(f"{BASE}/messages", json={"message": "check"}).headers["x-run-id"]
    retry = {"retry_run_id": rid, "message": "check"}
    for update in ({"files": ["uploads/draft.csv"]}, {"selected_skills": ["x"]}, {"execution_mode": "plan"}):
        assert client.post(f"{BASE}/messages", json={**retry, **update}).status_code == 422
    assert client.post(f"{BASE}/messages", json={**retry, "message": "different"}).status_code == 409
    clone = client.post(f"{BASE}/fork", json={"message_index": 1}).json()
    other = f"/api/v1/sessions/{clone['id']}"
    assert not any(m.get("run_id") for m in client.get(f"{other}/projection").json()["messages"])
    assert client.post(f"{other}/messages", json=retry).status_code == 404
    storage = client.app.state.storage
    for status, name in (("completed", "protocol"), ("running", "active")):
        storage.create_run(
            RunRecord(name, "owned", status=status, metadata={"protocol_id": "example"} if name == "protocol" else {})
        )
        assert client.post(f"{BASE}/messages", json={**retry, "retry_run_id": name}).status_code == 409
    assert len(received) == 1


def test_v7_recovers_only_an_exact_unambiguous_terminal_answer(tmp_path):
    path = tmp_path / "legacy.db"
    migrate_database_file(path, target_version=6)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO sessions(id,created_at,updated_at) VALUES('a','01','05')")
        for number, answer in enumerate(("matched", "ambiguous", "ambiguous", "different"), start=1):
            rid = f"r{number}"
            conn.execute(
                "INSERT INTO runs(id,session_id,status,started_at,ended_at,metadata) VALUES(?,'a','completed','01','04','{}')",
                (rid,),
            )
            conn.execute(
                "INSERT INTO events(event_id,session_id,run_id,type,sequence,payload,created_at,metadata) VALUES(?,'a',?,'final_answer',1,?,'03','{}')",
                (f"e{number}", rid, json.dumps({"content": answer})),
            )
        conn.executemany(
            "INSERT INTO messages(session_id,role,content,created_at) VALUES('a',?,?,?)",
            [
                ("user", "matched", "02"),
                ("assistant", "matched", "03"),
                ("assistant", "ambiguous", "03"),
                ("assistant", "different", "05"),
                ("assistant", "memo", "03"),
            ],
        )
    migrated = migrate_database_file(path, backup_first=True)
    assert migrated["applied"] == ["v7_message_run_ownership"]
    with sqlite3.connect(migrated["backup_path"]) as backup:
        assert backup.execute("PRAGMA user_version").fetchone() == (6,)
    session = SQLiteFusionStorage(path).get_session("a")
    assert [m.run_id for m in session.messages] == [None, "r1", None, None, None]
    assert migrate_database_file(path)["applied"] == []
