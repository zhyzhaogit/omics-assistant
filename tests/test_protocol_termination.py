"""Protocol fences and recovery through the synchronous executor client, entirely offline."""

from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.executor_client import ExecutorClient
from services.executor.app.main import ExecuteResponse
from services.fusion_api.app.main import create_app
from services.fusion_api.app.protocol_catalog import execution
from services.fusion_api.app.routers import protocols

PROTOCOL = "clinical_survival_cox_km"
URL = f"/api/v1/protocols/{PROTOCOL}/launch"
DEMO = {"use_demo_cohort": True, "run_synchronously": True}
ORIGINAL = b"label,value\na,1\n"


class Transport:
    def __init__(self):
        self.outcome = 503
        self.confirmed = False
        self.invalid_proof = None
        self.dispatched = []
        self.fences = []

    def __call__(self, method, url, *, json):
        if url.endswith("/execute"):
            self.dispatched.append(json["run_id"])
            self.workspace = Path(json["workspace_path"])
            self.input = self.workspace / "input.csv"
            self.partial = self.workspace / "partial.txt"
            if self.outcome in (400, 403, 409, 422):
                raise HTTPError(url, self.outcome, "Rejected", {}, None)
            self.input.write_bytes(b"in use")
            self.partial.write_bytes(b"partial")
            if isinstance(self.outcome, int):
                raise HTTPError(url, self.outcome, "Unavailable", {}, None)
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

        stage = url.split("/")[-2]
        self.fences.append((stage, url.endswith("/cancel?fence=true")))
        if stage.endswith("-s1") and self.invalid_proof is not None:
            return {"run_id": stage, "accepted": True, "terminated": True, **self.invalid_proof}
        terminated = self.confirmed or stage.endswith("-s2")
        return {"run_id": stage, "accepted": True, "terminated": terminated, "cancelled": terminated}


@pytest.fixture
def transport(monkeypatch):
    def seed(protocol_id, workspace):
        (workspace / "input.csv").write_bytes(ORIGINAL)
        return [("input.csv", ORIGINAL)]

    monkeypatch.setattr(protocols, "seed_demo_cohort", seed)
    monkeypatch.setattr(execution, "stage_scripts", lambda _: [("python", "pass")] * 2)
    return Transport()


def api(tmp_path, transport):
    return TestClient(
        create_app(
            workspace_root=str(tmp_path / "work"),
            storage_path=str(tmp_path / "db" / "fusion.sqlite"),
            executor_client_factory=lambda: ExecutorClient("http://executor.invalid", transport=transport),
            runtime_client_factory=object,
            run_watchdog_interval_seconds=0,
        )
    )


def launch(client):
    response = client.post(URL, json=DEMO)
    response.raise_for_status()
    data = response.json()
    return data["session_id"], data["run_id"]


def assert_pending(client, transport, sid, rid):
    storage = client.app.state.storage
    run = storage.get_run(sid, rid)
    assert run.status == "running" and run.ended_at is None
    assert storage.has_cancellation_request(sid, rid)
    (stage,) = run.metadata["protocol_execution"]["stages"]
    assert stage["execution_uncertain"] is True and stage["ok"] is False
    assert transport.dispatched == [f"{rid}-s1"]
    assert set(transport.fences) == {(f"{rid}-s1", True), (f"{rid}-s2", True)}
    assert transport.input.read_bytes() == b"in use"
    assert not (transport.workspace / ".artifacts").exists()
    assert not storage.get_session(sid).artifacts
    events = storage.list_events(sid, rid)
    assert sum(e.metadata.get("phase") == "cancellation_requested" for e in events) == 1
    assert not any(
        e.type in {"execution_completed", "error", "done", "run_cancelled", "artifact_created"} for e in events
    )
    assert not any(e.type == "todo_write" and e.metadata.get("status") == "failed" for e in events)


def assert_settled(client, transport, sid, rid):
    storage = client.app.state.storage
    assert storage.get_run_status(sid, rid) == "cancelled"
    assert transport.input.read_bytes() == ORIGINAL
    (artifact,) = storage.get_session(sid).artifacts
    assert (transport.workspace / artifact.path).read_bytes() == b"last write"
    events = storage.list_events(sid, rid)
    kinds = [event.type for event in events]
    assert kinds.count("artifact_created") == kinds.count("run_cancelled") == kinds.count("done") == 1
    assert kinds[-2:] == ["run_cancelled", "done"]
    assert events[-2].metadata["terminated"] is True
    assert events[-2].metadata["cancelled_by"] == "protocol_interruption"
    assert events[-2].metadata["stage_run_ids"] == [f"{rid}-s1", f"{rid}-s2"]
    assert events[-1].metadata["ok"] is False


@pytest.mark.parametrize(
    "outcome",
    [
        503,
        502,
        408,
        TimeoutError("timeout"),
        IncompleteRead(b"{"),
        RuntimeError("connection interrupted"),
        {"exit_code": 0, "terminated": False},
        {"exit_code": 0, "error_code": "executor_execution_failed"},
        {"exit_code": 0, "unverified_run_id": True},
        {"exit_code": 0, "run_id": "other"},
        {"exit_code": "0"},
    ],
)
def test_interruption_reserves_workspace_until_all_stage_fences_confirm(tmp_path, transport, outcome):
    transport.outcome = outcome
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        assert_pending(client, transport, sid, rid)
        base = f"/api/v1/sessions/{sid}"
        assert client.post(f"{base}/messages", json={"message": "next"}).status_code == 409
        assert_pending(client, transport, sid, rid)
        transport.partial.write_bytes(b"last write")
        transport.confirmed = True
        for _ in range(2):
            client.get(f"{base}/runs/{rid}").raise_for_status()
        assert_settled(client, transport, sid, rid)


def test_restart_retries_persisted_protocol_fences_before_recovery(tmp_path, transport):
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        assert_pending(client, transport, sid, rid)
    transport.fences.clear()
    with api(tmp_path, transport) as restarted:
        assert_pending(restarted, transport, sid, rid)
    transport.partial.write_bytes(b"last write")
    transport.confirmed = True
    transport.fences.clear()
    with api(tmp_path, transport) as restarted:
        assert transport.fences == [(f"{rid}-s1", True), (f"{rid}-s2", True)]
        assert_settled(restarted, transport, sid, rid)


def test_initial_complete_fences_settle_after_recording_the_interruption(tmp_path, transport):
    transport.confirmed = True
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        storage = client.app.state.storage
        run = storage.get_run(sid, rid)
        assert run.status == "cancelled"
        assert run.metadata["protocol_execution"]["stages"][0]["execution_uncertain"] is True
        assert transport.fences == [(f"{rid}-s1", True), (f"{rid}-s2", True)]
        assert transport.input.read_bytes() == ORIGINAL
        events = storage.list_events(sid, rid)
        assert [e.type for e in events[-2:]] == ["run_cancelled", "done"]
        assert [e.metadata["error_code"] for e in events if e.type == "error"] == ["finalization_failed"]


@pytest.mark.parametrize("proof", [{"run_id": "other"}, {"terminated": 1}, {"cancelled": False}, {"accepted": False}])
def test_invalid_fence_response_cannot_release_workspace(tmp_path, transport, proof):
    transport.invalid_proof = proof
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        assert_pending(client, transport, sid, rid)
        transport.partial.write_bytes(b"last write")
        transport.invalid_proof = None
        transport.confirmed = True
        client.get(f"/api/v1/sessions/{sid}/runs/{rid}").raise_for_status()
        assert_settled(client, transport, sid, rid)


@pytest.mark.parametrize("status", [400, 403, 409, 422])
def test_pre_execution_rejection_is_a_confirmed_failure(tmp_path, transport, status):
    transport.outcome = status
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        storage = client.app.state.storage
        run = storage.get_run(sid, rid)
        assert run.status == "failed" and str(status) in run.error_summary
        (stage,) = run.metadata["protocol_execution"]["stages"]
        assert stage["error_code"] == "executor_execution_rejected" and stage["http_status"] == status
        assert not transport.fences and not storage.has_cancellation_request(sid, rid)
        assert [e.type for e in storage.list_events(sid, rid)[-2:]] == ["error", "done"]


def test_confirmed_nonzero_exit_restores_and_archives_without_cancellation(tmp_path, transport):
    transport.outcome = ExecuteResponse(
        language="python", profile_id="python", stdout="", stderr="normal failure", exit_code=2
    ).model_dump()
    with api(tmp_path, transport) as client:
        sid, rid = launch(client)
        storage = client.app.state.storage
        run = storage.get_run(sid, rid)
        assert run.status == "failed" and run.error_summary == "normal failure"
        assert not transport.fences and not storage.has_cancellation_request(sid, rid)
        assert transport.input.read_bytes() == ORIGINAL
        assert [item.name for item in storage.get_session(sid).artifacts] == ["partial.txt"]


def test_synchronous_executor_success_needs_no_wire_ok_or_run_id(tmp_path, transport, monkeypatch):
    dispatched = []

    def success(method, url, *, json):
        assert url.endswith("/execute")
        for relative in execution._STAGE_OUTPUTS[PROTOCOL][len(dispatched)]:
            path = Path(json["workspace_path"]) / relative
            path.parent.mkdir(exist_ok=True)
            path.write_text("fixture")
        dispatched.append(json["run_id"])
        return ExecuteResponse(
            language="python", profile_id="python-general", stdout="complete", stderr="", exit_code=0
        ).model_dump()

    monkeypatch.setattr(
        protocols,
        "finalize_session_governance",
        lambda *args, **kwargs: {
            "report": {"text": "fixture"},
            "artifacts": [{"name": "out"}],
            "validation_results": [],
        },
    )
    with api(tmp_path, success) as client:
        sid, rid = launch(client)
        run = client.app.state.storage.get_run(sid, rid)
        assert run.status == "completed" and dispatched == [f"{rid}-s1", f"{rid}-s2"]
        assert [s["ok"] for s in run.metadata["protocol_execution"]["stages"]] == [True, True]
