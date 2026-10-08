import pytest
from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


class EmptyRuntimeClient:
    def cancel_run(self, session_id, run_id):
        return {"accepted": True, "terminated": True, "namespace_reset": False}

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-cancel", "workspace_path": workspace_path}


def _client():
    return TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient()))


def test_fusion_api_cancels_running_run_and_records_ordered_event():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-cancel"})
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
            payload=AgentEvent(type="trace", session_id="sess-cancel", run_id="run-cancel", content="started").to_dict(),
        )
    )

    response = client.post("/chat/sessions/sess-cancel/runs/run-cancel/cancel")

    assert response.status_code == 202
    body = response.json()
    assert body["run"]["status"] == "cancelled"
    assert body["run"]["ended_at"] is not None
    detail = client.get("/chat/sessions/sess-cancel/runs/run-cancel").json()
    assert [event["type"] for event in detail["events"]] == ["trace", "run_cancelled"]
    assert [event["sequence"] for event in detail["events"]] == [1, 2]
    assert detail["events"][1]["payload"]["metadata"]["cancelled_by"] == "user"
    assert detail["events"][1]["payload"]["metadata"]["terminated"] is True

    repeated = client.post("/chat/sessions/sess-cancel/runs/run-cancel/cancel")
    assert repeated.status_code == 404


def test_fusion_api_cancel_missing_or_completed_run_returns_404():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-cancel"})

    missing = client.post("/chat/sessions/sess-cancel/runs/missing/cancel")

    assert missing.status_code == 404
    storage = client.app.state.fusion_storage
    storage.create_run(RunRecord(id="run-done", session_id="sess-cancel"))
    storage.complete_run("sess-cancel", "run-done", status="completed")

    completed = client.post("/chat/sessions/sess-cancel/runs/run-done/cancel")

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
    client.post("/chat/sessions", json={"session_id": "sess-transport"})
    client.app.state.fusion_storage.create_run(RunRecord(id="run-transport", session_id="sess-transport"))

    response = client.post("/chat/sessions/sess-transport/runs/run-transport/cancel")

    assert response.status_code == 503
    assert client.app.state.fusion_storage.get_run("sess-transport", "run-transport").status == "running"
    assert runtime.cancelled_sessions == []


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_storage_cancel_run_is_idempotent_for_running_only(tmp_path, storage_kind):
    storage = MemoryFusionStorage() if storage_kind == "memory" else SQLiteFusionStorage(str(tmp_path / "cancel.sqlite3"))
    storage.save_session(ChatSession(id="sess-cancel"))
    storage.create_run(RunRecord(id="run-cancel", session_id="sess-cancel"))

    cancelled = storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.")

    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.ended_at is not None
    assert cancelled.error_summary == "Cancelled by user."
    assert storage.cancel_run("sess-cancel", "run-cancel", error_summary="Cancelled by user.") is None


def test_fusion_api_marks_stale_running_runs_failed_after_sqlite_restart(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    first = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))
    first.post("/chat/sessions", json={"session_id": "sess-stale"})
    first.app.state.fusion_storage.create_run(RunRecord(id="run-stale", session_id="sess-stale"))
    assert first.get("/chat/sessions/sess-stale/runs").json()["runs"][0]["status"] == "running"

    restarted = TestClient(create_app(runtime_client_factory=lambda: EmptyRuntimeClient(), storage_path=str(db_path)))

    runs = restarted.get("/chat/sessions/sess-stale/runs").json()["runs"]
    assert runs[0]["status"] == "failed"
    assert runs[0]["ended_at"] is not None
    assert "restarted" in runs[0]["error_summary"].lower()


@pytest.mark.anyio
async def test_fusion_api_streaming_cancels_when_storage_marked_cancelled():
    from services.fusion_api.app.main import ChatMessageRequest

    class StepwiseRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-step", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Chunk 1")
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Chunk 2")
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")

    app = create_app(runtime_client_factory=lambda: StepwiseRuntimeClient())
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-step"))
    storage.save_research_contract("sess-step", {"primary_question": "Test"})

    route = next(
        r for r in app.routes
        if getattr(r, "path", None) == "/chat/sessions/{session_id}/messages" and "POST" in r.methods
    )
    response = route.endpoint("sess-step", ChatMessageRequest(message="test step"))
    gen = response.body_iterator

    first = await anext(gen)
    assert "trace" in first or "Chunk" in first
    runs = storage.list_runs("sess-step")
    assert len(runs) == 1
    assert runs[0].status == "running"

    # Cancel run midway
    storage.cancel_run("sess-step", runs[0].id)
    cancelled_item = await anext(gen)
    assert "run_cancelled" in cancelled_item

    terminal = await anext(gen)
    assert '"ok": false' in terminal

    with pytest.raises(StopAsyncIteration):
        await anext(gen)

    assert storage.get_run("sess-step", runs[0].id).status == "cancelled"


@pytest.mark.anyio
async def test_fusion_api_generator_exit_marks_run_cancelled():
    from services.fusion_api.app.main import ChatMessageRequest

    class HangingRuntimeClient(EmptyRuntimeClient):
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-gen-exit", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            for i in range(10):
                yield AgentEvent(type="assistant_delta", session_id=session_id, content=f"Chunk {i}")

    app = create_app(runtime_client_factory=lambda: HangingRuntimeClient())
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-gen-exit"))
    storage.save_research_contract("sess-gen-exit", {"primary_question": "Test"})

    route = next(
        r for r in app.routes
        if getattr(r, "path", None) == "/chat/sessions/{session_id}/messages" and "POST" in r.methods
    )
    response = route.endpoint("sess-gen-exit", ChatMessageRequest(message="test exit"))
    gen = response.body_iterator
    first = await anext(gen)
    assert "trace" in first or "Chunk" in first

    runs = storage.list_runs("sess-gen-exit")
    assert len(runs) == 1
    assert runs[0].status == "running"

    # Simulate client abort/disconnect
    await gen.aclose()

    run = storage.get_run("sess-gen-exit", runs[0].id)
    assert run.status == "cancelled"
    assert "client" in run.error_summary.lower() or "aborted" in run.error_summary.lower()


@pytest.mark.anyio
async def test_fusion_api_generator_exit_registers_workspace_results_created_before_abort(tmp_path):
    from services.fusion_api.app.main import ChatMessageRequest

    workspace = tmp_path / "sess-results"

    class ResultWritingRuntimeClient(EmptyRuntimeClient):
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-results", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            result = workspace / "results" / "partial.csv"
            result.parent.mkdir(parents=True, exist_ok=True)
            result.write_text("gene,value\nTP53,1\n", encoding="utf-8")
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Computing final report")
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="Still composing")

    app = create_app(
        runtime_client_factory=lambda: ResultWritingRuntimeClient(),
        workspace_root=str(tmp_path),
    )
    storage = app.state.fusion_storage
    storage.save_session(ChatSession(id="sess-results", workspace_path="sess-results"))
    storage.save_research_contract("sess-results", {"primary_question": "Test"})
    route = next(
        route
        for route in app.routes
        if getattr(route, "path", None) == "/chat/sessions/{session_id}/messages" and "POST" in route.methods
    )
    response = route.endpoint("sess-results", ChatMessageRequest(message="create a result"))
    stream = response.body_iterator

    await anext(stream)  # runtime_started
    await anext(stream)  # first assistant delta, after the result file is written
    await stream.aclose()

    artifacts = storage.get_session("sess-results").artifacts
    run_id = storage.list_runs("sess-results")[0].id
    assert artifacts[0].path.startswith(f".artifacts/{run_id}/")
    assert artifacts[0].path.endswith("results/partial.csv")
    assert [(artifact.name, artifact.path) for artifact in artifacts] == [
        ("partial.csv", artifacts[0].path)
    ]
