"""Approval identity, publication and decision ordering on SQLite."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.storage import SQLiteFusionStorage


def _request(*, session_id="review", run_id="run", approval_id="check"):
    return enter_plan_mode(
        session_id=session_id,
        run_id=run_id,
        approval_id=approval_id,
        summary="核对合计",
        steps=[{"title": "Sum rows"}],
        inspected_context={"rows": 3},
    )


def _assert_unpublished(reader, rid):
    run = reader.get_run("review", rid)
    assert run.status == "running"
    assert run.checkpoint_json is None
    assert reader.get_plan_approval("review") is None
    assert all(event.type != "enter_plan_mode" for event in reader.list_events("review", rid))


def test_first_approval_is_visible_only_with_its_checkpoint_and_event(tmp_path, monkeypatch):
    inserted, release = Event(), Event()
    actions = []

    class Runtime:
        def create_session(self, *, workspace_path, session_id):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, run_id, files=None):
            yield _request(session_id=session_id, run_id=run_id)
            yield AgentEvent(type="done", metadata={"ok": True})

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            actions.append(action)
            return {"accepted": True, "resumed": True}

    doc = tmp_path / "library/totals/SKILL.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("# Totals\n\nCheck sums")
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(doc.parent.parent))
    path = tmp_path / "review.db"
    app = create_app(
        storage_path=str(path),
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=Runtime,
        run_watchdog_interval_seconds=0,
    )
    reader = SQLiteFusionStorage(path)
    insert = app.state.storage._insert_event

    def pause_before_commit(conn, event, *, assign_sequence):
        insert(conn, event, assign_sequence=assign_sequence)
        if event.type == "enter_plan_mode":
            inserted.set()
            assert release.wait(10)

    monkeypatch.setattr(app.state.storage, "_insert_event", pause_before_commit)
    session = "/api/v1/sessions/review"
    decision = {"approval_id": "check", "action": "approve"}
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        assert client.post("/api/v1/sessions", json={"session_id": "review"}).status_code == 200
        stream = pool.submit(
            client.post, f"{session}/messages", json={"message": "check", "selected_skills": ["totals"]}
        )
        try:
            assert inserted.wait(10)
            rid = reader.list_runs("review")[0].id
            url = f"{session}/runs/{rid}/plan-approval"
            _assert_unpublished(reader, rid)
            assert client.post(url, json=decision).status_code == 404
            assert actions == []
        finally:
            release.set()
        assert stream.result().text.count("event: enter_plan_mode") == 1
        assert reader.get_run_status("review", rid) == "awaiting_approval"
        assert reader.get_plan_approval("review").status == "pending"
        checkpoint = reader.get_run_checkpoint("review", rid)
        assert checkpoint["approval_id"] == "check"
        assert checkpoint["summary"] == "核对合计"
        assert checkpoint["inspected_context"] == {"rows": 3}
        assert checkpoint["steps"] == [{"title": "Sum rows"}]
        assert checkpoint["version"] == 2
        assert checkpoint["skill_snapshot"]["ids"] == ["totals"]
        original = doc.read_bytes()
        doc.write_text("# Totals\n\nChanged")
        assert client.post(url, json=decision).status_code == 409
        assert actions == []
        doc.write_bytes(original)
        assert client.post(url, json=decision).status_code == 200
        assert actions == ["approve"]
        events = reader.list_events("review", rid)
        assert [e.type for e in events if e.type in {"enter_plan_mode", "plan_approved"}] == [
            "enter_plan_mode",
            "plan_approved",
        ]
        assert [e.sequence for e in events] == list(range(1, len(events) + 1))


def test_approval_published_during_request_checks_its_actual_skill_binding(tmp_path, monkeypatch):
    actions = []

    class Runtime:
        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            actions.append(action)
            return {"accepted": True, "resumed": True}

    app = create_app(
        storage_path=str(tmp_path / "review.db"),
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=Runtime,
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app) as client:
        storage = app.state.storage
        storage.save_session(ChatSession(id="review"))
        storage.create_run(RunRecord(id="run", session_id="review"))
        original = storage.get_plan_approval
        checkpoint = {
            "session_id": "review",
            "run_id": "run",
            "approval_id": "check",
            "version": 2,
            "task_context": {},
            "skill_snapshot": {"ids": [], "sha256": "0" * 64},
        }

        def publish_then_read(sid):
            if original(sid) is None:
                _apply_plan_event(storage, sid, _request(), checkpoint=checkpoint)
            return original(sid)

        monkeypatch.setattr(storage, "get_plan_approval", publish_then_read)
        response = client.post(
            "/api/v1/sessions/review/runs/run/plan-approval", json={"approval_id": "check", "action": "approve"}
        )
        assert response.status_code == 409
        assert "version conflict" in response.text
        assert not actions
        assert original("review").status == "pending"
        assert storage.get_run_checkpoint("review", "run") == checkpoint


def test_approval_event_failure_rolls_back_request_and_allows_retry(tmp_path, monkeypatch):
    path = tmp_path / "review.db"
    writer = SQLiteFusionStorage(path)
    reader = SQLiteFusionStorage(path)
    writer.save_session(ChatSession(id="review"))
    writer.create_run(RunRecord(id="run", session_id="review"))
    checkpoint = {"session_id": "review", "run_id": "run", "approval_id": "check", "version": 1}
    insert = writer._insert_event

    def fail_after_insert(conn, event, *, assign_sequence):
        insert(conn, event, assign_sequence=assign_sequence)
        raise RuntimeError("event write failed")

    with monkeypatch.context() as patch:
        patch.setattr(writer, "_insert_event", fail_after_insert)
        with pytest.raises(RuntimeError, match="event write failed"):
            _apply_plan_event(writer, "review", _request(), checkpoint=checkpoint)
    _assert_unpublished(reader, "run")
    _apply_plan_event(writer, "review", _request(), checkpoint=checkpoint)
    assert reader.get_run_checkpoint("review", "run") == checkpoint
    assert reader.get_plan_approval("review").status == "pending"
    assert [e.sequence for e in reader.list_events("review", "run")] == [1]


def test_competing_publishers_cannot_replace_a_pending_checkpoint(tmp_path):
    path = tmp_path / "review.db"
    first, second = SQLiteFusionStorage(path), SQLiteFusionStorage(path)
    first.save_session(ChatSession(id="review"))
    first.create_run(RunRecord(id="run", session_id="review"))
    checkpoint = {"session_id": "review", "run_id": "run", "approval_id": "check", "version": 2, "task_context": {}}
    with pytest.raises(ValueError, match="Incomplete skill binding"):
        _apply_plan_event(first, "review", _request(), checkpoint=checkpoint)
    _assert_unpublished(second, "run")
    ready = Barrier(2)

    def publish(writer, digest):
        binding = {"ids": ["totals"], "sha256": digest}
        ready.wait(timeout=5)
        _apply_plan_event(writer, "review", _request(), checkpoint={**checkpoint, "skill_snapshot": binding})
        return binding

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(publish, first, "a" * 64), pool.submit(publish, second, "b" * 64)]
    winner, loser = sorted(attempts, key=lambda attempt: attempt.exception() is not None)
    assert first.get_run_checkpoint("review", "run")["skill_snapshot"] == winner.result()
    with pytest.raises(ValueError, match="Run is not running"):
        loser.result()
    assert [event.type for event in second.list_events("review", "run")] == ["enter_plan_mode"]


@pytest.fixture
def approval_client(tmp_path, monkeypatch):
    class Runtime:
        def create_session(self, *, workspace_path, session_id):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, run_id, files=None):
            yield from self.requests(session_id, run_id)
            yield AgentEvent(type="done", metadata={"ok": True})

    runtime = Runtime()
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(library))
    app = create_app(
        storage_path=str(tmp_path / "review.db"),
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=lambda: runtime,
        run_watchdog_interval_seconds=0,
    )
    with TestClient(app) as client:
        assert client.post("/api/v1/sessions", json={"session_id": "review"}).status_code == 200
        yield client, runtime, app.state.storage


@pytest.mark.parametrize("field", ["session_id", "run_id", "metadata.session_id", "metadata.run_id"])
def test_conflicting_runtime_identity_cannot_publish_approval(approval_client, field):
    client, runtime, storage = approval_client

    def requests(sid, rid):
        event = _request(session_id=sid, run_id=rid)
        if field.startswith("metadata."):
            event.metadata[field.removeprefix("metadata.")] = "other"
            yield event
        else:
            yield replace(event, **{field: "other"})

    runtime.requests = requests
    response = client.post("/api/v1/sessions/review/messages", json={"message": "check"})
    assert response.status_code == 200
    (run,) = storage.list_runs("review")
    assert "runtime_evidence_identity_mismatch" in response.text
    assert "event: enter_plan_mode" not in response.text
    assert storage.get_plan_approval("review") is None
    assert storage.get_run_checkpoint("review", run.id) is None
    assert all(e.type != "enter_plan_mode" for e in storage.list_events("review", run.id))


def test_omitted_runtime_ids_bind_approval_to_current_run(approval_client):
    client, runtime, storage = approval_client
    runtime.requests = lambda sid, rid: [_request(session_id=None, run_id=None)]
    response = client.post("/api/v1/sessions/review/messages", json={"message": "check"})
    assert response.text.count("event: enter_plan_mode") == 1
    (run,) = storage.list_runs("review")
    assert run.status == "awaiting_approval"
    approval = storage.get_plan_approval("review")
    assert (approval.session_id, approval.run_id, approval.status) == ("review", run.id, "pending")
    checkpoint = storage.get_run_checkpoint("review", run.id)
    assert (checkpoint["session_id"], checkpoint["run_id"], checkpoint["approval_id"]) == ("review", run.id, "check")


@pytest.mark.parametrize("change", ["overwrite", "delete", "register", "import"])
def test_pending_approval_protects_only_its_bound_inputs(approval_client, change):
    client, runtime, storage = approval_client
    base = "/api/v1/sessions/review"
    runtime.requests = lambda sid, rid: [_request(session_id=sid, run_id=rid)]
    upload = f"{base}/files/upload?filename=source.csv"
    source = client.post(upload, content=b"original").json()
    client.post(f"{base}/messages", json={"message": "check", "files": [source["path"]]})
    assert storage.get_plan_approval("review").status == "pending"
    draft = client.post(f"{base}/files/upload?filename=draft.csv", content=b"new").json()
    assert client.delete(f"{base}/files/{draft['id']}").is_success
    if change == "delete":
        response = client.delete(f"{base}/files/{source['id']}")
    elif change == "register":
        response = client.post(f"{base}/files", json=source)
    elif change == "import":
        project = storage.get_session("review").project_id
        shared = client.post(f"/api/v1/projects/{project}/files/upload?filename=source.csv", content=b"new").json()
        response = client.post(
            f"{base}/files/import-from-project", json={"project_file_id": shared["id"], "overwrite": True}
        )
    else:
        response = client.post(f"{upload}&overwrite=true", content=b"new")
    assert response.status_code == 409
    assert client.get(f"{base}/files").json()["files"] == [source]
    assert client.get(f"{base}/files/{source['id']}/content").content == b"original"


@pytest.mark.parametrize("action", ["approve", "edit_and_resume"])
@pytest.mark.parametrize("retry", [False, True])
def test_changed_workspace_bytes_cannot_authorize_a_checkpoint(approval_client, tmp_path, action, retry):
    from omics_assistant.agent.executor_client import retry_workspace_path

    client, runtime, storage = approval_client
    base = "/api/v1/sessions/review"
    source = client.post(f"{base}/files/upload?filename=source.csv", content=b"original").json()
    request = {"message": "check", "files": [source["path"]]}
    if retry:
        runtime.requests = lambda sid, rid: [AgentEvent(type="final_answer", content="first")]
        first = client.post(f"{base}/messages", json=request)
        request = {"message": "check", "retry_run_id": first.headers["x-run-id"]}
    runtime.requests = lambda sid, rid: [_request(session_id=sid, run_id=rid)]
    rid = client.post(f"{base}/messages", json=request).headers["x-run-id"]
    directory = tmp_path / "workspace/review"
    if retry:
        directory = retry_workspace_path(directory, rid)
    path = directory / source["path"]
    assert path.read_bytes() == b"original"
    path.write_bytes(b"modified")
    decisions = []

    def decide(session_id, run_id, approval_id, action, **kwargs):
        decisions.append(action)
        return {"accepted": True, "resumed": False}

    runtime.decide_plan_approval = decide
    runtime.resume_run = lambda *args, **kwargs: iter([])
    endpoint = f"{base}/runs/{rid}/plan-approval"
    response = client.post(endpoint, json={"approval_id": "check", "action": action, "feedback": "keep the data"})
    assert response.status_code == 409 and "input" in response.json()["detail"].lower()
    assert decisions == []
    assert storage.get_plan_approval("review").status == "pending"
    assert storage.get_run_status("review", rid) == "awaiting_approval"
    assert client.post(endpoint, json={"approval_id": "check", "action": "reject"}).is_success
    assert decisions == ["reject"]


def test_second_request_before_first_runtime_ack_can_be_approved(approval_client, monkeypatch):
    client, runtime, storage = approval_client
    released, second_at_guard, finish = Event(), Event(), Event()
    manager = client.app.state.run_manager
    guard = manager.cancel_guard
    publish = storage.request_plan_approval
    publications = {"check": Future(), "next": Future()}

    def observe_guard(rid):
        if released.is_set():
            second_at_guard.set()
        return guard(rid)

    def observe_publication(approval, event, checkpoint):
        result = publications[approval.approval_id]
        try:
            publish(approval, event, checkpoint)
        except Exception as exc:
            result.set_exception(exc)
            raise
        result.set_result(approval.run_id)

    def requests(sid, rid):
        yield _request(session_id=sid, run_id=rid)
        assert released.wait(10)
        yield _request(session_id=sid, run_id=rid, approval_id="next")
        assert finish.wait(10)
        yield AgentEvent(type="final_answer", content="合计已核对")

    def decide(session_id, run_id, approval_id, action, *, feedback=None):
        if approval_id == "check":
            released.set()
            # Hold the ACK until the worker reaches the run guard with the next request.
            assert second_at_guard.wait(10)
        return {"accepted": True, "resumed": True}

    runtime.requests = requests
    runtime.decide_plan_approval = decide
    monkeypatch.setattr(manager, "cancel_guard", observe_guard)
    monkeypatch.setattr(storage, "request_plan_approval", observe_publication)
    session = "/api/v1/sessions/review"
    with ThreadPoolExecutor(max_workers=1) as pool:
        stream = pool.submit(client.post, f"{session}/messages", json={"message": "check"})
        try:
            rid = publications["check"].result(timeout=10)
            url = f"{session}/runs/{rid}/plan-approval"
            assert client.post(url, json={"approval_id": "check", "action": "approve"}).status_code == 200
            assert publications["next"].result(timeout=10) == rid
            assert storage.get_run_status("review", rid) == "awaiting_approval"
            assert storage.get_run_checkpoint("review", rid)["approval_id"] == "next"
            assert storage.get_plan_approval("review").approval_id == "next"
            assert client.post(url, json={"approval_id": "next", "action": "approve"}).status_code == 200
        finally:
            released.set()
            finish.set()
        assert stream.result(timeout=10).status_code == 200
    assert storage.get_run_status("review", rid) == "completed"
    assert [
        (e.type, e.metadata["approval_id"])
        for e in storage.list_events("review", rid)
        if e.type in {"enter_plan_mode", "plan_approved"}
    ] == [
        ("enter_plan_mode", "check"),
        ("plan_approved", "check"),
        ("enter_plan_mode", "next"),
        ("plan_approved", "next"),
    ]


def test_pending_request_wins_over_newer_decision_timestamp(tmp_path):
    storage = SQLiteFusionStorage(tmp_path / "review.db")
    storage.save_session(ChatSession(id="review"))
    storage.create_run(RunRecord(id="run", session_id="review"))
    checkpoint = {"session_id": "review", "run_id": "run", "approval_id": "check", "version": 1}
    _apply_plan_event(storage, "review", _request(), checkpoint=checkpoint)
    storage.decide_plan_approval("review", "check", status="approved")
    storage.update_run_status("review", "run", status="running")
    second = replace(_request(approval_id="next"), timestamp="2000-01-01T00:00:00+00:00")
    _apply_plan_event(storage, "review", second, checkpoint={**checkpoint, "approval_id": "next"})
    current = storage.get_plan_approval("review")
    assert (current.approval_id, current.status) == ("next", "pending")


def test_cancellation_committed_before_approval_publication_wins(tmp_path):
    path = tmp_path / "review.db"
    worker, controller = SQLiteFusionStorage(path), SQLiteFusionStorage(path)
    worker.save_session(ChatSession(id="review"))
    worker.create_run(RunRecord(id="run", session_id="review"))
    checkpoint = {"session_id": "review", "run_id": "run", "approval_id": "check", "version": 1}
    request = _request()
    cancel = AgentEvent(type="trace", metadata={"phase": "cancellation_requested"})
    controller.append_next_event(EventRecord.from_event("review", "run", cancel))
    with pytest.raises(ValueError, match="Cancellation is pending"):
        _apply_plan_event(worker, "review", request, checkpoint=checkpoint)
    _assert_unpublished(controller, "run")
    assert controller.has_cancellation_request("review", "run")
