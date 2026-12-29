from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage
from tests.execution_events import execution_completed


class Runtime:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, **kwargs):
        yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_unexpected_runtime_exception_is_reported_without_unproven_termination(tmp_path):
    class BrokenRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="trace", session_id=session_id, content="Working")
            raise RuntimeError("unexpected execution failure")

    app = create_app(
        runtime_client_factory=BrokenRuntime,
        workspace_root=str(tmp_path),
        runtime_heartbeat_seconds=0,
        runtime_max_seconds=0,
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-failure"})
    response = client.post("/api/v1/sessions/sess-failure/messages", json={"message": "inspect"})
    assert response.status_code == 200
    assert "event: error" in response.text
    run = app.state.storage.list_runs("sess-failure")[0]
    assert run.status == "running"
    assert run.ended_at is None
    assert "unexpected execution failure" in response.text
    assert any(
        event.metadata.get("phase") == "cancellation_requested"
        for event in app.state.storage.list_events("sess-failure", run.id)
    )
    assert "event: done" not in response.text
    assert client.post("/api/v1/sessions/sess-failure/messages", json={"message": "try again"}).status_code == 409


def test_message_rejected_while_session_has_active_run(tmp_path):
    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-active"})
    app.state.storage.create_run(RunRecord(id="run-first", session_id="sess-active"))
    response = client.post("/api/v1/sessions/sess-active/messages", json={"message": "second task"})
    assert response.status_code == 409
    assert app.state.storage.get_session("sess-active").messages == []
    assert len(app.state.storage.list_runs("sess-active")) == 1


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
@pytest.mark.parametrize("status", ["running", "queued", "awaiting_approval"])
def test_storage_rejects_second_active_run_but_accepts_followup(tmp_path, kind, status):
    storage = (
        SQLiteFusionStorage(":memory:") if kind == "memory" else SQLiteFusionStorage(str(tmp_path / "test.sqlite3"))
    )
    storage.save_session(ChatSession(id="sess-active"))
    storage.create_run(RunRecord(id="run-first", session_id="sess-active", status=status))
    with pytest.raises(ValueError, match="active run"):
        storage.create_run(RunRecord(id="run-second", session_id="sess-active"))
    storage.complete_run("sess-active", "run-first", status="completed")
    storage.create_run(RunRecord(id="run-second", session_id="sess-active"))
    assert len(storage.list_runs("sess-active")) == 2


def test_queued_request_can_be_cancelled_via_the_run_endpoint(tmp_path):
    class Queued(Runtime):
        def cancel_run(self, session_id, run_id):
            assert (session_id, run_id) == ("pending", "reserved")
            return {"accepted": True, "terminated": True, "namespace_reset": False}

    app = create_app(runtime_client_factory=Queued, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "pending"})
    app.state.storage.create_run(RunRecord(id="reserved", session_id="pending", status="queued"))
    response = client.post("/api/v1/sessions/pending/runs/reserved/cancel")
    assert response.status_code == 202 and response.json()["terminated"] is True
    assert app.state.storage.get_run_status("pending", "reserved") == "cancelled"


def test_failed_executor_probe_does_not_advertise_host_binaries(tmp_path):
    def unavailable():
        raise OSError("executor unavailable")

    client = TestClient(create_app(executor_environments_factory=unavailable, workspace_root=str(tmp_path)))
    executor = client.get("/api/v1/capabilities").json()["executor"]
    assert all(item["available"] is False for item in executor["languages"])
    assert all(item["available"] is False for item in executor["profiles"])
    assert all(item.get("reason") for item in executor["languages"])


def test_empty_runtime_stream_cannot_be_success(tmp_path):
    class EmptyRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            return iter(())

    app = create_app(
        runtime_client_factory=EmptyRuntime,
        workspace_root=str(tmp_path),
        runtime_heartbeat_seconds=0,
        runtime_max_seconds=0,
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-empty"})
    response = client.post("/api/v1/sessions/sess-empty/messages", json={"message": "inspect"})
    assert "event: error" in response.text
    assert app.state.storage.list_runs("sess-empty")[0].status == "running"
    assert "event: done" not in response.text


def test_fusion_passes_run_identity_and_cancel_control_to_runtime(tmp_path):
    class CancellableRuntime(Runtime):
        def __init__(self):
            self.received_run = None
            self.cancelled = []

        def stream_message(self, session_id, message, *, run_id=None, files=None, history=None):
            self.received_run = run_id
            yield from super().stream_message(session_id, message)

        def cancel_run(self, session_id, run_id):
            self.cancelled.append((session_id, run_id))
            return {"accepted": True, "terminated": True, "namespace_reset": True}

    runtime = CancellableRuntime()
    app = create_app(runtime_client_factory=lambda: runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-identity"})
    client.post("/api/v1/sessions/sess-identity/messages", json={"message": "inspect"})
    assert runtime.received_run == app.state.storage.list_runs("sess-identity")[0].id
    app.state.storage.create_run(RunRecord(id="run-cancel-control", session_id="sess-identity"))
    response = client.post("/api/v1/sessions/sess-identity/runs/run-cancel-control/cancel")
    assert response.json()["runtime_terminated"] is True
    assert response.json()["namespace_reset"] is True
    assert runtime.cancelled == [("sess-identity", "run-cancel-control")]


def test_input_context_reaches_default_runtime(tmp_path):
    contexts = []

    class ContextRuntime(Runtime):
        def stream_message(self, session_id, message, *, task_context=None, **kwargs):
            contexts.append(task_context)
            yield from super().stream_message(session_id, message)

    app = create_app(runtime_client_factory=ContextRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-context"})
    client.post("/api/v1/sessions/sess-context/messages", json={"message": "检查代谢组矩阵"})
    assert contexts[0]["modality_hint"] == "metabolomics"
    assert contexts[0]["hint_source"] == "keyword_hint_not_confirmed_design"
    assert contexts[0]["input_validation"]
    assert contexts[0]["inputs"] == []


@pytest.mark.parametrize("stage", ["contract", "message"])
def test_preparation_failure_never_strands_running_run(tmp_path, monkeypatch, stage):
    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path))
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/api/v1/sessions", json={"session_id": "sess-preparation"})

    def broken(*args, **kwargs):
        raise RuntimeError("preparation failed")

    with monkeypatch.context() as patch:
        if stage == "contract":
            patch.setattr(app.state.deps, "ensure_session_contract", broken)
        else:
            patch.setattr(app.state.storage, "add_message", broken)
        client.post("/api/v1/sessions/sess-preparation/messages", json={"message": "inspect"})
    run = app.state.storage.list_runs("sess-preparation")[0]
    assert run.status == "failed"
    assert "preparation failed" in run.error_summary
    retry = client.post("/api/v1/sessions/sess-preparation/messages", json={"message": "retry"})
    assert retry.status_code == 200


@pytest.mark.parametrize("accepted", [False, True])
def test_unconfirmed_cancellation_cannot_release_run_or_emit_terminal_event(tmp_path, accepted):
    class PendingRuntime(Runtime):
        def cancel_run(self, session_id, run_id):
            return {"accepted": accepted, "terminated": False, "namespace_reset": False}

    app = create_app(runtime_client_factory=PendingRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-pending-cancel"})
    storage = app.state.storage
    storage.create_run(RunRecord(id="run-pending", session_id="sess-pending-cancel"))
    response = client.post("/api/v1/sessions/sess-pending-cancel/runs/run-pending/cancel")
    assert response.status_code == (202 if accepted else 503)
    run = storage.get_run("sess-pending-cancel", "run-pending")
    assert run.status == "running"
    assert run.ended_at is None
    assert not any(event.type == "run_cancelled" for event in storage.list_events(run.session_id, run.id))
    retry = client.post("/api/v1/sessions/sess-pending-cancel/messages", json={"message": "second task"})
    assert retry.status_code == 409


def test_cancellation_request_is_persisted_before_runtime_is_signalled(tmp_path):
    class ObservingRuntime(Runtime):
        storage = None

        def cancel_run(self, session_id, run_id):
            events = self.storage.list_events(session_id, run_id)
            assert any(event.metadata.get("phase") == "cancellation_requested" for event in events)
            return {"accepted": True, "terminated": False, "namespace_reset": False}

    runtime = ObservingRuntime()
    app = create_app(runtime_client_factory=lambda: runtime, storage_path=str(tmp_path / "cancel.sqlite3"))
    runtime.storage = app.state.storage
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-order"})
    app.state.storage.create_run(RunRecord(id="run-order", session_id="sess-order"))

    response = client.post("/api/v1/sessions/sess-order/runs/run-order/cancel")

    assert response.status_code == 202
    assert response.json()["accepted"] is True
    assert response.json()["terminated"] is False
    assert app.state.storage.get_run("sess-order", "run-order").status == "running"


@pytest.mark.parametrize("stage", ["governance", "snapshot"])
def test_finalization_failure_has_failed_run_and_failed_sse_terminal(tmp_path, monkeypatch, stage):
    class ExecutingRuntime(Runtime):
        def stream_message(self, session_id, message, **kwargs):
            yield execution_completed(session_id, kwargs["run_id"], "execute")
            yield from super().stream_message(session_id, message, **kwargs)

    app = create_app(runtime_client_factory=ExecutingRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-finalization"})
    if stage == "snapshot":

        def broken(*args, **kwargs):
            raise RuntimeError("finalization exploded")

        monkeypatch.setattr(app.state.deps, "reconcile_workspace_artifacts", broken)
    else:
        original = app.state.deps.finalize_session_governance
        calls = 0

        def broken(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls > 1:
                raise RuntimeError("finalization exploded")
            return original(*args, **kwargs)

        monkeypatch.setattr(app.state.deps, "finalize_session_governance", broken)
    response = client.post("/api/v1/sessions/sess-finalization/messages", json={"message": "inspect"})
    payloads = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert app.state.storage.list_runs("sess-finalization")[0].status == "failed"
    assert any(event["type"] == "error" for event in payloads)
    assert [event["metadata"]["ok"] for event in payloads if event["type"] == "done"] == [False]


@pytest.mark.anyio
async def test_disconnected_pending_cancel_is_reconciled_after_runtime_finishes(tmp_path):
    import asyncio
    import threading

    from services.fusion_api.app.main import ChatMessageRequest

    entered = threading.Event()
    release = threading.Event()

    class PendingRuntime(Runtime):
        terminated = False

        def stream_message(self, session_id, message, **kwargs):
            entered.set()
            release.wait(timeout=2)
            yield from super().stream_message(session_id, message, **kwargs)

        def cancel_run(self, session_id, run_id):
            return {"accepted": True, "terminated": self.terminated, "namespace_reset": self.terminated}

    runtime = PendingRuntime()
    app = create_app(runtime_client_factory=lambda: runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-disconnect-pending"})
    route = next(
        route
        for r in app.routes
        for route in (getattr(getattr(r, "original_router", None), "routes", None) or [r])
        if getattr(route, "path", None) == "/api/v1/sessions/{session_id}/messages"
    )
    response = await route.endpoint("sess-disconnect-pending", ChatMessageRequest(message="inspect"))
    await anext(response.body_iterator)
    assert entered.wait(timeout=2)
    run = app.state.storage.list_runs("sess-disconnect-pending")[0]
    # Explicit cancel returns accepted=True, terminated=False while client disconnects.
    cancel_response = client.post(f"/api/v1/sessions/sess-disconnect-pending/runs/{run.id}/cancel")
    assert cancel_response.status_code == 202
    assert cancel_response.json()["terminated"] is False
    await response.body_iterator.aclose()
    release.set()
    for _ in range(100):
        if not app.state.run_manager.is_active(run.id):
            break
        await asyncio.sleep(0.02)
    run = app.state.storage.list_runs("sess-disconnect-pending")[0]
    assert run.status == "running"
    runtime.terminated = True
    # Reconciliation on the next read proves release without a background scheduler.
    runs = client.get("/api/v1/sessions/sess-disconnect-pending/runs").json()["runs"]
    assert runs[0]["status"] == "cancelled"
    assert any(event.metadata.get("namespace_reset") for event in app.state.storage.list_events(run.session_id, run.id))
    retry = client.post("/api/v1/sessions/sess-disconnect-pending/messages", json={"message": "next task"})
    assert retry.status_code == 200
