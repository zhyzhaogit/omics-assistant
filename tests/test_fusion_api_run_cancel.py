import threading

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


class EmptyRuntimeClient:
    def cancel_run(self, session_id, run_id):
        return {"accepted": True, "terminated": True, "namespace_reset": False}

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-cancel", "workspace_path": workspace_path}


def _client():
    return TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient()))


def test_fusion_api_cancels_running_run_and_records_ordered_event():
    client = _client()
    client.post("/api/v1/sessions", json={"session_id": "sess-cancel"})
    # Create a running run through the public storage-backed streaming entry point shape by direct API fixture.
    app_storage = client.app.state.fusion_storage
    app_storage.create_run(RunRecord(id="run-cancel", session_id="sess-cancel"))
    app_storage.append_event(
        EventRecord(
            event_id="event-1",
            run_id="run-cancel",
            session_id="sess-cancel",
            sequence=1,
            type="trace",
            payload=AgentEvent(
                type="trace", session_id="sess-cancel", run_id="run-cancel", content="started"
            ).to_dict(),
        )
    )

    response = client.post("/api/v1/sessions/sess-cancel/runs/run-cancel/cancel")

    assert response.status_code == 202
    body = response.json()
    assert body["run"]["status"] == "cancelled"
    assert body["run"]["ended_at"] is not None
    detail = client.get("/api/v1/sessions/sess-cancel/runs/run-cancel").json()
    assert [event["type"] for event in detail["events"]] == ["trace", "trace", "run_cancelled"]
    assert [event["sequence"] for event in detail["events"]] == [1, 2, 3]
    assert detail["events"][1]["payload"]["metadata"]["phase"] == "cancellation_requested"
    assert detail["events"][2]["payload"]["metadata"]["cancelled_by"] == "user"
    assert detail["events"][2]["payload"]["metadata"]["terminated"] is True

    repeated = client.post("/api/v1/sessions/sess-cancel/runs/run-cancel/cancel")
    assert repeated.status_code == 404


def test_fusion_api_cancel_missing_or_completed_run_returns_404():
    client = _client()
    client.post("/api/v1/sessions", json={"session_id": "sess-cancel"})

    missing = client.post("/api/v1/sessions/sess-cancel/runs/missing/cancel")

    assert missing.status_code == 404
    storage = client.app.state.fusion_storage
    storage.create_run(RunRecord(id="run-done", session_id="sess-cancel"))
    storage.complete_run("sess-cancel", "run-done", status="completed")

    completed = client.post("/api/v1/sessions/sess-cancel/runs/run-done/cancel")

    assert completed.status_code == 404


def test_transport_only_cancellation_is_not_execution_termination():
    class CancellableRuntimeClient(EmptyRuntimeClient):
        cancel_run = None

        def __init__(self):
            self.cancelled_sessions = []

        def cancel_stream(self, session_id):
            self.cancelled_sessions.append(session_id)
            return True

    runtime = CancellableRuntimeClient()
    client = TestClient(create_app(runtime_client_factory=lambda: runtime))
    client.post("/api/v1/sessions", json={"session_id": "sess-transport"})
    client.app.state.fusion_storage.create_run(RunRecord(id="run-transport", session_id="sess-transport"))

    response = client.post("/api/v1/sessions/sess-transport/runs/run-transport/cancel")

    assert response.status_code == 503
    assert client.app.state.fusion_storage.get_run("sess-transport", "run-transport").status == "running"
    assert runtime.cancelled_sessions == []


@pytest.mark.parametrize("runtime_ok, expected_status", [(True, "completed"), (False, "failed")])
def test_rejected_cancellation_preserves_normal_terminal_status(tmp_path, runtime_ok, expected_status):
    entered = threading.Event()
    release = threading.Event()
    finalizer_probed = threading.Event()
    cancel_calls = 0
    cancel_lock = threading.Lock()

    class RejectingRuntime(EmptyRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            entered.set()
            release.wait(timeout=2)
            if runtime_ok:
                yield AgentEvent(type="final_answer", session_id=session_id, content="Completed normally.")
            else:
                yield AgentEvent(
                    type="error",
                    session_id=session_id,
                    content="Runtime failed normally.",
                    metadata={"error_code": "runtime_error", "retryable": False},
                )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": runtime_ok})

        def cancel_run(self, session_id, run_id):
            nonlocal cancel_calls
            with cancel_lock:
                cancel_calls += 1
                call_number = cancel_calls
            if call_number == 1:
                release.set()
                assert finalizer_probed.wait(timeout=2)
            elif call_number >= 4:
                finalizer_probed.set()
            return {"accepted": False, "terminated": False, "namespace_reset": False}

    app = create_app(
        runtime_client_factory=RejectingRuntime,
        storage_path=str(tmp_path / "cancel.sqlite3"),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-rejected"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post("/api/v1/sessions/sess-rejected/messages", json={"message": "finish normally"}),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)
    run = app.state.storage.list_runs("sess-rejected")[0]

    cancelled = client.post(f"/api/v1/sessions/sess-rejected/runs/{run.id}/cancel")

    worker.join(timeout=3)
    assert cancelled.status_code == 503
    assert not worker.is_alive()
    assert result["response"].status_code == 200
    assert app.state.storage.get_run("sess-rejected", run.id).status == expected_status
    phases = [
        event.metadata.get("phase")
        for event in app.state.storage.list_events("sess-rejected", run.id)
        if event.metadata.get("phase", "").startswith("cancellation_")
    ]
    assert phases == ["cancellation_requested", "cancellation_rejected"]


def test_concurrent_cancel_and_runtime_error_keep_contiguous_events_and_cancelled_status(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    cancel_calls = 0
    cancel_lock = threading.Lock()

    class RacingRuntime(EmptyRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            entered.set()
            release.wait(timeout=2)
            yield AgentEvent(
                type="error",
                session_id=session_id,
                content="Run cancelled.",
                metadata={"error_code": "run_cancelled", "retryable": False},
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

        def cancel_run(self, session_id, run_id):
            nonlocal cancel_calls
            with cancel_lock:
                cancel_calls += 1
                terminated = cancel_calls > 1
            release.set()
            return {"accepted": True, "terminated": terminated, "namespace_reset": False}

    app = create_app(
        runtime_client_factory=RacingRuntime,
        storage_path=str(tmp_path / "cancel.sqlite3"),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/api/v1/sessions", json={"session_id": "sess-race"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post("/api/v1/sessions/sess-race/messages", json={"message": "wait for cancellation"}),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)
    run = app.state.storage.list_runs("sess-race")[0]

    cancelled = client.post(f"/api/v1/sessions/sess-race/runs/{run.id}/cancel")

    worker.join(timeout=3)
    assert cancelled.status_code == 202
    assert not worker.is_alive()
    assert result["response"].status_code == 200
    terminal_run = app.state.storage.get_run("sess-race", run.id)
    assert terminal_run.status == "cancelled"
    events = app.state.storage.list_events("sess-race", run.id)
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))
    assert any(event.metadata.get("phase") == "cancellation_requested" for event in events)
    termination_events = [event for event in events if event.type == "run_cancelled"]
    assert len(termination_events) == 1
    assert termination_events[0].metadata["terminated"] is True


def test_final_cancellation_ack_precedes_throwable_result_finalization(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    finalizer_probed = threading.Event()
    cancel_calls = 0
    cancel_lock = threading.Lock()

    class EventuallyTerminatedRuntime(EmptyRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            entered.set()
            release.wait(timeout=2)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Partial result.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

        def cancel_run(self, session_id, run_id):
            nonlocal cancel_calls
            with cancel_lock:
                cancel_calls += 1
                call_number = cancel_calls
            if call_number == 1:
                release.set()
                assert finalizer_probed.wait(timeout=2)
            terminated = call_number >= 4
            if terminated:
                finalizer_probed.set()
            return {"accepted": True, "terminated": terminated, "namespace_reset": terminated}

    def broken_reconciliation(*args, **kwargs):
        raise RuntimeError("artifact reconciliation failed")

    monkeypatch.setattr("services.fusion_api.app.main._reconcile_workspace_artifacts", broken_reconciliation)
    app = create_app(
        runtime_client_factory=EventuallyTerminatedRuntime,
        storage_path=str(tmp_path / "cancel.sqlite3"),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app, raise_server_exceptions=False)
    client.post("/api/v1/sessions", json={"session_id": "sess-final-ack"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post("/api/v1/sessions/sess-final-ack/messages", json={"message": "finish cancellation"}),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)
    run = app.state.storage.list_runs("sess-final-ack")[0]

    cancelled = client.post(f"/api/v1/sessions/sess-final-ack/runs/{run.id}/cancel")

    worker.join(timeout=3)
    assert cancelled.status_code == 202
    assert not worker.is_alive()
    assert result["response"].status_code == 200
    assert cancel_calls == 4
    assert app.state.storage.get_run("sess-final-ack", run.id).status == "cancelled"


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_storage_cancel_run_is_idempotent_for_running_only(tmp_path, storage_kind):
    storage = (
        SQLiteFusionStorage(":memory:")
        if storage_kind == "memory"
        else SQLiteFusionStorage(str(tmp_path / "cancel.sqlite3"))
    )
    storage.save_session(ChatSession(id="sess-cancel"))
    storage.create_run(RunRecord(id="run-cancel", session_id="sess-cancel"))

    cancelled = storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.")

    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.ended_at is not None
    assert cancelled.error_summary == "Cancelled by user."
    assert storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.") is None


def test_fusion_api_cancels_interrupted_runs_only_after_runtime_confirmation(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))
    first.post("/api/v1/sessions", json={"session_id": "sess-stale"})
    first.app.state.fusion_storage.create_run(RunRecord(id="run-stale", session_id="sess-stale"))
    assert first.get("/api/v1/sessions/sess-stale/runs").json()["runs"][0]["status"] == "running"

    restarted = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))

    runs = restarted.get("/api/v1/sessions/sess-stale/runs").json()["runs"]
    assert runs[0]["status"] == "cancelled"
    assert runs[0]["ended_at"] is not None
    detail = restarted.get("/api/v1/sessions/sess-stale/runs/run-stale").json()
    assert detail["events"][0]["metadata"]["cancelled_by"] == "api_restart"
    assert detail["events"][-1]["metadata"]["terminated"] is True


@pytest.mark.anyio
async def test_fusion_api_streaming_cancels_when_storage_marked_cancelled():
    from services.fusion_api.app.main import ChatMessageRequest

    chunk1_emitted = threading.Event()
    proceed = threading.Event()

    class StepwiseRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-step", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Chunk 1")
            chunk1_emitted.set()
            proceed.wait(timeout=2)
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Chunk 2")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")

    app = create_app(runtime_client_factory=lambda: StepwiseRuntimeClient())
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-step"))
    storage.save_research_contract("sess-step", {"primary_question": "Test"})

    all_routes = [
        sub for r in app.routes for sub in (getattr(getattr(r, "original_router", None), "routes", None) or [r])
    ]
    route = next(
        r
        for r in all_routes
        if getattr(r, "path", None) == "/api/v1/sessions/{session_id}/messages"
        and "POST" in getattr(r, "methods", set())
    )
    response = await route.endpoint("sess-step", ChatMessageRequest(message="test step"))
    gen = response.body_iterator

    first = await anext(gen)
    assert "trace" in first
    second = await anext(gen)
    assert "Chunk 1" in second
    assert chunk1_emitted.wait(timeout=2)
    runs = storage.list_runs("sess-step")
    assert len(runs) == 1
    assert runs[0].status == "running"

    # Cancel run midway, then allow runtime to produce next event
    storage.cancel_run("sess-step", runs[0].id)
    proceed.set()
    cancelled_item = await anext(gen)
    assert "run_cancelled" in cancelled_item

    terminal = await anext(gen)
    assert '"ok": false' in terminal

    with pytest.raises(StopAsyncIteration):
        await anext(gen)

    assert storage.get_run("sess-step", runs[0].id).status == "cancelled"


@pytest.mark.anyio
async def test_fusion_api_client_disconnect_does_not_cancel_background_run():
    import asyncio

    from services.fusion_api.app.main import ChatMessageRequest

    release = threading.Event()
    cancel_calls: list[tuple[str, str]] = []

    class BackgroundRuntimeClient(EmptyRuntimeClient):
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-gen-exit", "workspace_path": workspace_path}

        def cancel_run(self, session_id, run_id):
            cancel_calls.append((session_id, run_id))
            return super().cancel_run(session_id, run_id)

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Chunk 0")
            release.wait(timeout=2)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Completed in background")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BackgroundRuntimeClient())
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-gen-exit"))
    storage.save_research_contract("sess-gen-exit", {"primary_question": "Test"})

    all_routes = [
        sub for r in app.routes for sub in (getattr(getattr(r, "original_router", None), "routes", None) or [r])
    ]
    route = next(
        r
        for r in all_routes
        if getattr(r, "path", None) == "/api/v1/sessions/{session_id}/messages"
        and "POST" in getattr(r, "methods", set())
    )
    response = await route.endpoint("sess-gen-exit", ChatMessageRequest(message="test exit"))
    gen = response.body_iterator
    first = await anext(gen)
    assert "trace" in first or "Chunk" in first

    runs = storage.list_runs("sess-gen-exit")
    assert len(runs) == 1
    assert runs[0].status == "running"

    # Simulate client disconnect; background run MUST continue unaffected.
    await gen.aclose()
    assert cancel_calls == []
    assert storage.get_run("sess-gen-exit", runs[0].id).status == "running"

    release.set()
    for _ in range(100):
        if not app.state.run_manager.is_active(runs[0].id):
            break
        await asyncio.sleep(0.02)

    run = storage.get_run("sess-gen-exit", runs[0].id)
    assert run.status == "completed"
    assert cancel_calls == []
    assert storage.get_session("sess-gen-exit").messages[-1].content == "Completed in background"


@pytest.mark.anyio
async def test_fusion_api_client_disconnect_still_registers_workspace_results_on_completion(tmp_path):
    import asyncio

    from services.fusion_api.app.main import ChatMessageRequest

    workspace = tmp_path / "sess-results"
    release = threading.Event()

    class ResultWritingRuntimeClient(EmptyRuntimeClient):
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-results", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            result = workspace / "results" / "partial.csv"
            result.parent.mkdir(parents=True, exist_ok=True)
            result.write_text("gene,value\nTP53,1\n", encoding="utf-8")
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Computing final report")
            release.wait(timeout=2)
            yield AgentEvent(type="final_answer", session_id=session_id, content="Report ready")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=lambda: ResultWritingRuntimeClient(),
        workspace_root=str(tmp_path),
    )
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-results", workspace_path="sess-results"))
    storage.save_research_contract("sess-results", {"primary_question": "Test"})
    all_routes = [
        sub for r in app.routes for sub in (getattr(getattr(r, "original_router", None), "routes", None) or [r])
    ]
    route = next(
        route
        for route in all_routes
        if getattr(route, "path", None) == "/api/v1/sessions/{session_id}/messages"
        and "POST" in getattr(route, "methods", set())
    )
    response = await route.endpoint("sess-results", ChatMessageRequest(message="create a result"))
    stream = response.body_iterator

    await anext(stream)  # runtime_started
    await anext(stream)  # first assistant delta, after the result file is written
    await stream.aclose()

    run_id = storage.list_runs("sess-results")[0].id
    release.set()
    for _ in range(100):
        if not app.state.run_manager.is_active(run_id):
            break
        await asyncio.sleep(0.02)

    assert storage.get_run("sess-results", run_id).status == "completed"
    artifacts = storage.get_session("sess-results").artifacts
    assert artifacts[0].path.startswith(f".artifacts/{run_id}/")
    assert artifacts[0].path.endswith("results/partial.csv")
    assert [(artifact.name, artifact.path) for artifact in artifacts] == [("partial.csv", artifacts[0].path)]
