"""Synthetic protocol launch and executor lifecycle regressions."""

from __future__ import annotations

from pathlib import Path
from threading import Event, current_thread
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.executor_client import ExecutionResult, ExecutorClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.protocol_catalog import execution
from services.fusion_api.app.routers import protocols

PROTOCOL = "clinical_survival_cox_km"
URL = f"/api/v1/protocols/{PROTOCOL}/launch"
DEMO = {"use_demo_cohort": True, "run_synchronously": True}


@pytest.mark.parametrize(
    "response", [{}, {"exit_code": None}, {"exit_code": False}, {"exit_code": "0"}, {"exit_code": 0.1}]
)
def test_execute_requires_explicit_integer_exit_code(response):
    client = ExecutorClient("http://fixture", transport=lambda *args, **kwargs: response)
    with pytest.raises(ValueError, match="exit_code"):
        client.execute(language="python", code="", workspace_path="/fixture", timeout_seconds=1)


@pytest.fixture
def client(tmp_path, monkeypatch):
    executor = SimpleNamespace(execute=lambda **kwargs: pytest.fail("unexpected dispatch"))
    app = create_app(
        workspace_root=str(tmp_path), executor_client_factory=lambda: executor, runtime_client_factory=object
    )
    app.state.fixture_executor = executor
    monkeypatch.setattr(execution, "stage_scripts", lambda _: [("python", "pass")] * 2)
    with TestClient(app) as api:
        yield api


def fail(*args, **kwargs):
    raise OSError("fixture failure")


@pytest.mark.parametrize("point", ["seed_demo_cohort", "add_file_for_user", "save_research_contract", "create_run"])
def test_launch_failure_does_not_leave_empty_session(client, monkeypatch, tmp_path, point):
    before = client.get("/api/v1/sessions").json()
    monkeypatch.setattr(protocols if point == "seed_demo_cohort" else client.app.state.storage, point, fail)
    response = client.post(URL, json=DEMO)
    assert response.status_code == 503
    assert client.get("/api/v1/sessions").json() == before
    assert not any(path.is_file() for path in tmp_path.rglob("*"))


def test_copy_must_match_uploaded_digest(client, monkeypatch):
    project = client.post("/api/v1/projects", json={"title": "fixture"}).json()["id"]
    uploaded = client.post(
        f"/api/v1/projects/{project}/files/upload?filename=input.csv&category=uploads",
        content=b"a,b\n1,2\n",
        headers={"Content-Type": "text/csv"},
    ).json()
    sources = []

    def changed_copy(src, dest):
        sources.append(src)
        dest.write_bytes(b"changed")

    monkeypatch.setattr(protocols.shutil, "copy2", changed_copy)
    before = client.get("/api/v1/sessions").json()
    response = client.post(URL, json={"project_id": project, "matrix_project_file_id": uploaded["id"]})
    assert response.status_code == 409
    assert client.get("/api/v1/sessions").json() == before
    assert sources[0].read_bytes() == b"a,b\n1,2\n"


def test_worker_start_failure_records_failed_run(client, monkeypatch):
    monkeypatch.setattr(client.app.state.run_manager, "start_run", fail)
    response = client.post(URL, json=DEMO)
    result = response.json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    assert result["status"] == run.status == "failed"
    assert run.metadata["protocol_execution"]["stages"] == []
    assert "fixture failure" in run.error_summary


def test_stage_cancel_during_dispatch_preserves_receipt(client):
    calls = []

    def execute(*, run_id, **kwargs):
        calls.append(run_id)
        client.app.state.run_manager.request_cancel(run_id.removesuffix("-s1"))
        return ExecutionResult(language="python", exit_code=0, stdout="", stderr="", cancelled=True)

    client.app.state.fixture_executor.execute = execute
    result = client.post(URL, json=DEMO).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    stage = run.metadata["protocol_execution"]["stages"][0]
    assert calls == [f"{run.id}-s1"]
    assert execution.protocol_stage_run_ids(PROTOCOL, run.id) == (calls[0], f"{run.id}-s2")
    assert stage["cancelled"] and not stage["ok"]
    assert run.status == "running"
    assert "governance" not in run.metadata


def test_cancel_between_started_and_dispatch(client, monkeypatch):
    storage = client.app.state.storage
    append = storage.append_next_event

    def cancel_on_start(event):
        record = append(event)
        if event.type == "execution_started":
            client.app.state.run_manager.request_cancel(event.run_id)
        return record

    monkeypatch.setattr(storage, "append_next_event", cancel_on_start)
    calls = []
    client.app.state.fixture_executor.execute = lambda **kwargs: calls.append(kwargs)
    result = client.post(URL, json=DEMO).json()
    assert not calls
    run = storage.get_run(result["session_id"], result["run_id"])
    assert not run.metadata["protocol_execution"]["stages"][0]["ok"]


def test_stage_failure_survives_invalid_footer_and_archive_error(client, monkeypatch):
    monkeypatch.setattr(protocols, "_reconcile_workspace_artifacts", fail)

    def execute(**kwargs):
        return ExecutionResult(language="python", exit_code=2, stdout="OMICS_VERSIONS={", stderr="fixture exit")

    client.app.state.fixture_executor.execute = execute
    result = client.post(URL, json=DEMO).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    assert run.status == "failed"
    assert "fixture exit" in run.error_summary
    assert run.metadata["protocol_execution"]["stages"][0]["error"] == "fixture exit"


def _write_first_stage_outputs(workspace_path):
    for name in execution._STAGE_OUTPUTS[PROTOCOL][0]:
        path = Path(workspace_path) / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("partial")


def test_explicit_executor_failure_prevents_protocol_progress_even_when_output_exists(client):
    calls = []

    def transport(method, url, *, json):
        calls.append(json["run_id"])
        _write_first_stage_outputs(json["workspace_path"])
        return {"ok": False, "exit_code": 0, "timed_out": False, "cancelled": False, "stderr": "incomplete output"}

    client.app.state.fixture_executor.execute = ExecutorClient("http://fixture", transport=transport).execute
    result = client.post(URL, json=DEMO).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    assert calls == [f"{run.id}-s1"]
    assert run.status == "failed" and "incomplete output" in run.error_summary
    assert run.metadata["protocol_execution"]["stages"][0]["ok"] is False
    assert run.frozen_report() is None


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        pytest.param({}, "failed", id="missing-ok"),
        ({"ok": 1}, "failed"),
        ({"ok": "true"}, "failed"),
        ({"ok": True, "failed": True}, "failed"),
        ({"ok": True, "error_code": "executor_execution_rejected"}, "failed"),
        ({"ok": True, "rejected": True}, "failed"),
        ({"ok": True, "terminated": False}, "running"),
        ({"ok": True, "execution_uncertain": True}, "running"),
        ({"ok": True, "run_id": "wrong-stage"}, "running"),
        ({"ok": True, "unverified_run_id": True}, "running"),
        ({"ok": True, "exit_code": False}, "running"),
        ({"ok": True, "exit_code": 0.0}, "running"),
        ({"ok": True, "exit_code": "0"}, "running"),
        ({"ok": True, "cancelled": 0}, "running"),
        ({"ok": True, "timed_out": 0}, "running"),
        ({"ok": True, "cancelled": "false"}, "running"),
        ({"ok": True, "timed_out": "false"}, "running"),
    ],
)
def test_contradictory_or_incomplete_stage_cannot_advance(client, fields, status):
    calls = []

    def execute(*, workspace_path, run_id, **kwargs):
        calls.append(run_id)
        _write_first_stage_outputs(workspace_path)
        defaults = {"exit_code": 0, "cancelled": False, "timed_out": False}
        return SimpleNamespace(
            stdout='OMICS_VERSIONS={"python":"invalid"}', stderr="fixture failure", **(defaults | fields)
        )

    client.app.state.fixture_executor.execute = execute
    client.app.state.fixture_executor.cancel_run = lambda run_id, *, fence: {"accepted": True, "terminated": False}
    result = client.post(URL, json=DEMO).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    assert calls == [f"{run.id}-s1"]
    receipt = run.metadata["protocol_execution"]
    (stage,) = receipt["stages"]
    assert stage["ok"] is False
    if status == "running":
        assert stage["execution_uncertain"] is True
        assert client.app.state.storage.has_cancellation_request(result["session_id"], run.id)
    else:
        assert stage["error"] == "fixture failure"
    assert receipt["environment"].get("python") != "invalid"
    assert run.status == status and run.frozen_report() is None


@pytest.mark.parametrize(
    ("flags", "message"),
    [({"timed_out": True}, "Stage 2 timed out"), ({"cancelled": True}, "Protocol cancelled by user.")],
)
def test_execution_result_advances_then_preserves_stop_message(client, flags, message):
    def execute(*, workspace_path, run_id, **kwargs):
        if run_id.endswith("-s1"):
            _write_first_stage_outputs(workspace_path)
            return ExecutionResult(language="python", exit_code=0, stdout="done", stderr="")
        return ExecutionResult(language="python", exit_code=1, stdout="", stderr="fixture failure", **flags)

    client.app.state.fixture_executor.execute = execute
    result = client.post(URL, json=DEMO).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    first, second = run.metadata["protocol_execution"]["stages"]
    assert first["ok"] is True
    assert second["ok"] is False and second["error"] == message


def test_persisted_cancel_request_blocks_dispatch(client, monkeypatch):
    storage = client.app.state.storage
    append = storage.append_next_event
    calls = []

    def pending(run_id, *, fence):
        return {"accepted": True, "terminated": False, "namespace_reset": False}

    client.app.state.fixture_executor.cancel_run = pending

    def request_on_start(event):
        record = append(event)
        if event.type == "execution_started":
            monkeypatch.setattr(storage, "has_cancellation_request", lambda *args: True)
        return record

    monkeypatch.setattr(storage, "append_next_event", request_on_start)
    client.app.state.fixture_executor.execute = lambda **kwargs: calls.append(kwargs)
    result = client.post(URL, json=DEMO).json()
    run = storage.get_run(result["session_id"], result["run_id"])
    assert not calls
    assert run.status == "running"
    assert not run.metadata["protocol_execution"]["stages"][0]["ok"]


def test_failure_keeps_partial_artifacts_and_output(client):
    def execute(*, workspace_path, **kwargs):
        (Path(workspace_path) / "diagnostic.txt").write_text("fixture")
        return ExecutionResult(language="python", exit_code=1, stdout="diagnostic", stderr="fixture exit")

    client.app.state.fixture_executor.execute = execute
    result = client.post(URL, json=DEMO).json()
    storage = client.app.state.storage
    events = storage.list_events(result["session_id"], result["run_id"])
    assert any(event.type == "execution_stdout" for event in events)
    assert any(event.type == "artifact_created" for event in events)
    assert [event.type for event in events[-2:]] == ["error", "done"]


@pytest.mark.parametrize("key", ["project_id", "matrix_project_file_id", "metadata_project_file_id"])
def test_empty_identifier_is_not_implicit_demo_selection(client, key):
    assert client.post(URL, json={**DEMO, key: ""}).status_code == 422


@pytest.mark.parametrize("ok", [False, True])
def test_done_commits_once_with_terminal_transition(client, monkeypatch, ok):
    state = client.app.state
    complete = state.storage.complete_run
    observed = []

    def record_transition(session_id, run_id, **kwargs):
        events = state.storage.list_events(session_id, run_id)
        assert not any(event.type == "done" for event in events)
        assert state.storage.get_run_status(session_id, run_id) == "running"
        observed.append([event.metadata["ok"] for event in kwargs["terminal_events"] if event.type == "done"])
        return complete(session_id, run_id, **kwargs)

    monkeypatch.setattr(state.storage, "complete_run", record_transition)
    monkeypatch.setattr(protocols, "execute_stages", (lambda *args, **kwargs: []) if ok else fail)
    monkeypatch.setattr(
        protocols,
        "finalize_session_governance",
        lambda *args, **kwargs: {
            "report": {"text": "fixture"},
            "artifacts": [{"name": "out"}],
            "validation_results": [],
        },
    )
    result = client.post(URL, json=DEMO).json()
    assert result["status"] == ("completed" if ok else "failed")
    assert observed == [[ok]]
    events = state.storage.list_events(result["session_id"], result["run_id"])
    assert [event.metadata["ok"] for event in events if event.type == "done"] == [ok]
    assert [event.type for event in events[-2:]] == ["final_answer" if ok else "error", "done"]
    messages = state.storage.get_session(result["session_id"]).messages
    assert [m.role for m in messages] == (["user", "assistant"] if ok else ["user"])
    assert all(m.run_id == result["run_id"] for m in messages)


@pytest.mark.parametrize("early_proof", [True, False])
def test_cancel_waits_for_receipt_and_all_stage_proofs(client, early_proof):
    entered = Event()
    release = Event()
    confirmed = Event()
    if early_proof:
        confirmed.set()
    workers = []
    cancellations = []

    def execute(**kwargs):
        workers.append(current_thread())
        entered.set()
        if not release.wait(10):
            raise TimeoutError("fixture release timeout")
        return ExecutionResult(language="python", exit_code=1, stdout="", stderr="", cancelled=True)

    def cancel(run_id, *, fence=False):
        cancellations.append((run_id, fence))
        return {"accepted": True, "terminated": run_id.endswith("-s1") or confirmed.is_set(), "namespace_reset": False}

    state = client.app.state
    state.fixture_executor.execute = execute
    state.fixture_executor.cancel_run = cancel
    result = client.post(URL, json={"use_demo_cohort": True}).json()
    session_id, run_id = result["session_id"], result["run_id"]
    endpoint = f"/api/v1/sessions/{session_id}/runs/{run_id}"
    try:
        assert entered.wait(5)
        response = client.post(f"{endpoint}/cancel")
        assert response.status_code == 202, response.text
        assert response.json()["accepted"] and not response.json()["terminated"]
        active = state.storage.get_run(session_id, run_id)
        assert active.status == "running"
        assert "protocol_execution" not in active.metadata
    finally:
        release.set()
    workers[0].join(timeout=5)
    assert not workers[0].is_alive()
    active = state.storage.get_run(session_id, run_id)
    assert active.metadata["protocol_execution"]["stages"][0]["cancelled"]
    assert active.status == ("cancelled" if early_proof else "running")
    assert set(cancellations) == {(f"{run_id}-s1", True), (f"{run_id}-s2", True)}
    confirmed.set()
    for _ in range(2):
        assert client.get(endpoint).status_code == 200
    assert state.storage.get_run_status(session_id, run_id) == "cancelled"
    events = state.storage.list_events(session_id, run_id)
    kinds = [event.type for event in events]
    assert kinds.count("run_cancelled") == kinds.count("done") == 1
    assert kinds[-2:] == ["run_cancelled", "done"]
    assert events[-2].metadata["cancelled_by"] == "user"
    assert not any(event.type in {"error", "final_answer"} for event in events)


def test_uploaded_input_is_frozen_before_worker_start(client):
    project_id = client.post("/api/v1/projects", json={"title": "fixture"}).json()["id"]
    content = b"a,b\n1,2\n"
    uploaded = client.post(
        f"/api/v1/projects/{project_id}/files/upload?filename=input.csv&category=uploads",
        content=content,
        headers={"Content-Type": "text/csv"},
    ).json()
    observed = []

    def execute(*, workspace_path, **kwargs):
        observed.append((Path(workspace_path) / "uploads/input.csv").read_bytes())
        return ExecutionResult(language="python", exit_code=1, stdout="", stderr="fixture exit")

    client.app.state.fixture_executor.execute = execute
    result = client.post(
        URL,
        json={"project_id": project_id, "matrix_project_file_id": uploaded["id"], "run_synchronously": True},
    ).json()
    run = client.app.state.storage.get_run(result["session_id"], result["run_id"])
    assert observed == [content]
    (frozen,) = run.metadata["protocol_execution"]["inputs"]
    assert frozen["sha256"] == uploaded["sha256"]
    assert frozen["path"] == "uploads/input.csv" and frozen["size_bytes"] == len(content)
    assert frozen["path"] not in run.metadata["workspace_snapshot"]
    assert all(a.name != "input.csv" for a in client.app.state.storage.get_session(result["session_id"]).artifacts)
    assert run.status == "failed"
