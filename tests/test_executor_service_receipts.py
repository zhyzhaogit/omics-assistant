import io
import json
from http.client import IncompleteRead
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from omics_assistant.agent.executor_client import ExecutorClient
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.executor.app import main as executor

URL = "http://runner.invalid"
REQUEST = executor.ExecuteRequest(
    language="r", profile_id="r-base", code="1", workspace_path="/synthetic", run_id="run", session_key="session"
)
STOP = {"run_id": "run", "accepted": True, "terminated": True}
COMPLETE = {"run_id": "run", "exit_code": 0, "timed_out": False, "cancelled": False}
UNCERTAIN = [
    {"execution_uncertain": True},
    {"error_code": "executor_stream_incomplete"},
    {"terminal_status": "execution_uncertain"},
    {"reason": "missing_terminal"},
    {"unverified_run_id": True},
    {"metadata": {"run_id": "other"}},
    {"metadata": {"terminated": False}},
]


def runner(monkeypatch, body):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    monkeypatch.setattr(executor, "_direct_urlopen", lambda *a, **kw: io.BytesIO(raw))


@pytest.mark.parametrize("extra", [*UNCERTAIN, {"cancelled": False}, {"accepted": 1}, {"ok": False}])
def test_contradictory_stop_cannot_cancel_local_reader_or_confirm_runner(monkeypatch, extra):
    body = {**STOP, "session_id": "session", **extra}
    runtime = AgentRuntimeClient(URL, transport=lambda *a, **kw: body)
    reader = Mock()
    runtime._active_streams[("session", "run")] = reader
    with pytest.raises(ValueError):
        runtime.cancel_run("session", "run")
    reader.cancel.assert_not_called()
    with pytest.raises(ValueError):
        ExecutorClient(URL, transport=lambda *a, **kw: body).cancel_run("run")
    runner(monkeypatch, body)
    assert not executor._forward_cancel(URL, "run", fence=True)["terminated"]


@pytest.mark.parametrize(
    "body",
    [{}, {"exit_code": False}, {"exit_code": "0"}]
    + [
        {"exit_code": 0, **extra}
        for extra in [
            *UNCERTAIN,
            {"ok": False, "terminated": False},
            {"ok": 1},
            {"timed_out": 0},
            {"session_id": "other"},
            {"profile_id": "other"},
            {"language": "python"},
            {"metadata": []},
        ]
    ],
)
def test_invalid_sync_receipt_is_unconfirmed_at_both_hops(monkeypatch, body):
    runner(monkeypatch, body)
    with pytest.raises(HTTPException) as error:
        executor._forward_execute(URL, REQUEST, "r-base", lambda run: None)
    assert error.value.status_code == 502
    with pytest.raises(ValueError):
        ExecutorClient(URL, transport=lambda *a, **kw: body).execute(**REQUEST.model_dump())


@pytest.mark.parametrize(
    "extra", [{"ok": False}, {"failed": True}, {"metadata": {"status": "failed"}}, {"exit_code": 2}]
)
def test_confirmed_failure_survives_sync_forwarding(monkeypatch, extra):
    runner(monkeypatch, {"exit_code": 0, **extra})
    result = executor._forward_execute(URL, REQUEST, "r-base", lambda run: None)
    client = ExecutorClient(URL, transport=lambda *a, **kw: result.model_dump())
    assert not client.execute(**REQUEST.model_dump()).ok


def frame(metadata, kind="execution_completed", **fields):
    return executor._format_sse(kind, {"type": kind, "metadata": metadata, **fields}).encode()


@pytest.mark.parametrize(
    "wire",
    [
        frame({**COMPLETE, "terminated": False}),
        frame(COMPLETE, execution_uncertain=True),
        frame(COMPLETE, run_id="other"),
        frame({**COMPLETE, "session_id": "other"}),
        frame({**COMPLETE, "ok": "yes"}),
        frame(COMPLETE).replace(b"event: execution_completed", b"event: error"),
        frame(COMPLETE) * 2,
        frame(COMPLETE).rstrip(),
        frame({"execution_uncertain": True}, "execution_started") + frame(COMPLETE),
        frame({}, "execution_started") + frame({"run_id": "run", "error_code": "executor_execution_rejected"}, "error"),
    ],
)
def test_unverified_stream_never_releases_or_forwards_a_terminal(monkeypatch, wire):
    runner(monkeypatch, wire)
    lease = Mock()
    chunks = list(executor._forward_execute_stream(URL, REQUEST, "r-base", lambda run: None, lease=lease))
    lease.release.assert_not_called()
    assert "execution_completed" not in "".join(chunks)
    assert "executor_execution_rejected" not in "".join(chunks)
    assert "event: error" in chunks[-1]


@pytest.mark.parametrize(
    "wire",
    [
        frame({**COMPLETE, "ok": False}),
        frame({"run_id": "run", "error_code": "executor_execution_rejected", "status_code": 409}, "error"),
    ],
)
def test_confirmed_stream_failure_or_explicit_rejection_releases_before_yield(monkeypatch, wire):
    runner(monkeypatch, wire)
    lease = Mock()
    stream = executor._forward_execute_stream(URL, REQUEST, "r-base", lambda run: None, lease=lease)
    assert next(stream).encode() == wire
    lease.release.assert_called_once()
    stream.close()


@pytest.mark.parametrize("durable", [True, False])
def test_runner_fence_requires_remote_stop_even_on_retry(tmp_path, monkeypatch, durable):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(executor, "_durable_execution_identity", lambda *a: None)
    monkeypatch.setattr(executor.shutil, "which", lambda command: None)
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", URL)
    calls = []
    replies = iter([{**STOP, "execution_uncertain": True}, {**STOP, "terminated": False}, STOP])

    def send(request, timeout):
        calls.append(request.full_url)
        return io.BytesIO(json.dumps(next(replies)).encode())

    monkeypatch.setattr(executor, "_direct_urlopen", send)
    app = executor.create_app(
        workspace_root=str(tmp_path),
        state_root=str(tmp_path / "private") if durable else None,
    )
    with TestClient(app) as client:
        for expected in (False, False, True):
            ack = client.post("/runs/run/cancel?fence=true").json()
            assert ack["terminated"] is ack["cancelled"] is expected
    assert calls == [URL + "/runs/run/cancel?fence=true"] * 3


@pytest.mark.parametrize("extra", [{"ok": False}, {"status": "failed"}, {"failed": True}])
def test_stream_envelope_failure_reaches_client(monkeypatch, extra):
    wire = frame(COMPLETE, **extra)
    runner(monkeypatch, wire)
    forwarded = "".join(executor._forward_execute_stream(URL, REQUEST, "r-base", lambda run: None))
    monkeypatch.setattr(executor.urllib_request, "urlopen", lambda *a, **kw: io.BytesIO(forwarded.encode()))
    client = ExecutorClient(URL)
    (event,) = client.stream_execute(**REQUEST.model_dump())
    assert event.type == "execution_completed"
    assert event.metadata["ok"] is False


@pytest.mark.parametrize("extra", [{"execution_uncertain": True}, {"terminated": False}, {"unverified_run_id": 0}])
def test_stream_client_rejects_unverified_envelope(extra):
    event = {"type": "execution_completed", "metadata": COMPLETE, **extra}
    client = ExecutorClient(URL, stream_transport=lambda *a, **kw: [event])
    with pytest.raises(ValueError):
        list(client.stream_execute(**REQUEST.model_dump()))


@pytest.mark.parametrize("status", [400, 403, 409, 422])
def test_http_rejection_keeps_recovery_semantics(monkeypatch, status):
    from urllib.error import HTTPError

    def reject(request, timeout):
        raise HTTPError(request.full_url, status, "Rejected", {}, io.BytesIO(b'{"detail":"Rejected"}'))

    monkeypatch.setattr(executor, "_direct_urlopen", reject)
    with pytest.raises(HTTPException) as error:
        executor._forward_execute(URL, REQUEST, "r-base", lambda run: None)
    assert error.value.status_code == status
    lease = Mock()
    (chunk,) = executor._forward_execute_stream(URL, REQUEST, "r-base", lambda run: None, lease=lease)
    metadata = json.loads(chunk.split("data: ")[1])["metadata"]
    assert metadata["error_code"] == "executor_execution_rejected"
    assert metadata["status_code"] == status
    lease.release.assert_called_once()


def test_invalid_runner_response_holds_capacity_until_valid_stop(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(executor.shutil, "which", lambda command: None)
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", URL)
    app = executor.create_app(workspace_root=str(tmp_path), execution_concurrency=1, min_free_disk_bytes=0)
    with TestClient(app) as client:
        runner(monkeypatch, {})
        assert client.post("/execute", json=REQUEST.model_dump()).status_code == 502
        runner(monkeypatch, {**STOP, "execution_uncertain": True})
        assert client.post("/runs/run/cancel").json()["terminated"] is False
        assert app.state.executor_budget.active_count == 1
        runner(monkeypatch, STOP)
        assert client.post("/runs/run/cancel").json()["terminated"] is True
        assert app.state.executor_budget.active_count == 0


@pytest.mark.parametrize(
    ("remote", "stopped"),
    [
        ({"accepted": False, "terminated": False}, True),
        ({"terminated": False}, False),
        ({"execution_uncertain": True}, False),
        ({"metadata": {"terminated": False}}, False),
        ({"run_id": "foreign"}, False),
        ({"terminated": 1}, False),
        ({}, True),
    ],
)
def test_local_stop_cannot_mask_pending_runner(monkeypatch, remote, stopped):
    runner(monkeypatch, {**STOP, **remote})
    ack = executor._merge_cancel_ack(STOP, executor._forward_cancel(URL, "run"))
    assert ack["accepted"] is True
    assert ack["terminated"] is stopped


def test_truncated_cancel_json_cannot_count_as_a_registry_miss(monkeypatch):
    runner(monkeypatch, b'{"run_id":"run",')
    ack = executor._merge_cancel_ack(STOP, executor._forward_cancel(URL, "run"))
    assert not ack["terminated"]


@pytest.mark.parametrize("error", [IncompleteRead(b"{"), TimeoutError()])
def test_local_stop_cannot_mask_runner_transport_failure(monkeypatch, error):
    monkeypatch.setattr(executor, "_direct_urlopen", Mock(side_effect=error))
    remote = executor._forward_cancel(URL, "run", fence=True)
    assert remote["execution_uncertain"] is True
    assert not executor._merge_cancel_ack(STOP, remote)["terminated"]
