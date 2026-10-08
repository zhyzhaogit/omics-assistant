import sqlite3
import threading

import pytest
from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


class RunEventRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-run", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="retrieval_started", session_id=session_id, content="Retrieving tools.")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={"name": "result.csv", "path": "artifacts/result.csv", "mime_type": "text/csv", "size_bytes": 13},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


class SecretFailureRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-fail", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="error",
            session_id=session_id,
            content="runtime failed with api_key=sk-secret token=abc123 password=hunter2",
            metadata={"error_code": "runtime_error", "details": "token=abc123"},
        )
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})


def _client(runtime_client, workspace_root, db_path=None):
    kwargs = {"runtime_client_factory": lambda: runtime_client}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    kwargs["workspace_root"] = str(workspace_root)
    return TestClient(create_app(**kwargs))


def _write_run_output(tmp_path):
    path = tmp_path / "workspace/sess-run/artifacts/result.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"a,b\n1,2\n")


def test_fusion_api_persists_ordered_run_events_and_exposes_run_detail(tmp_path):
    client = _client(RunEventRuntimeClient(), tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-run", "workspace_path": "workspace/sess-run"})
    _write_run_output(tmp_path)

    stream_response = client.post("/chat/sessions/sess-run/messages", json={"message": "summarize"})

    assert stream_response.status_code == 200
    assert "event: retrieval_started" in stream_response.text

    runs = client.get("/chat/sessions/sess-run/runs").json()["runs"]
    assert len(runs) == 1
    assert runs[0]["session_id"] == "sess-run"
    assert runs[0]["status"] == "completed"
    assert runs[0]["ended_at"] is not None

    detail = client.get(f"/chat/sessions/sess-run/runs/{runs[0]['id']}").json()
    events = detail["events"]
    sse_event_types = [
        line.removeprefix("event: ").strip() for line in stream_response.text.splitlines() if line.startswith("event: ")
    ]
    assert [event["type"] for event in events] == sse_event_types
    assert [event["sequence"] for event in events] == [1, 2, 3, 4, 5]
    assert [event["type"] for event in events] == [
        "trace",
        "retrieval_started",
        "artifact_created",
        "final_answer",
        "done",
    ]
    assert all(event["run_id"] == runs[0]["id"] for event in events)
    assert len({event["event_id"] for event in events}) == len(events)
    assert events[3]["payload"]["run_id"] == runs[0]["id"]


def test_fusion_api_reconstructs_traces_and_replay_from_sqlite_events_after_trace_rows_are_removed(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(RunEventRuntimeClient(), tmp_path, db_path)
    client.post("/chat/sessions", json={"session_id": "sess-run", "workspace_path": "workspace/sess-run"})
    _write_run_output(tmp_path)
    client.post("/chat/sessions/sess-run/messages", json={"message": "summarize"})

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events WHERE session_id = 'sess-run'").fetchone()[0] == 5
        conn.execute("DELETE FROM traces WHERE session_id = 'sess-run'")

    restarted = _client(RunEventRuntimeClient(), tmp_path, db_path)
    traces = restarted.get("/chat/sessions/sess-run/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == [
        "retrieval_started",
        "artifact_created",
        "final_answer",
        "done",
    ]

    created = restarted.post("/chat/sessions/sess-run/replay").json()
    replay = restarted.get(f"/replay/{created['id']}").json()
    assert [trace["type"] for trace in replay["traces"]] == [
        "retrieval_started",
        "artifact_created",
        "final_answer",
        "done",
    ]
    assert replay["runs"][0]["status"] == "completed"
    assert replay["run_events"][0]["sequence"] == 1
    assert [event["type"] for event in replay["run_events"]][0] == "trace"


def test_fusion_api_run_events_store_sanitized_failures_without_secret_leaks(tmp_path):
    client = _client(SecretFailureRuntimeClient(), tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-fail"})

    response = client.post("/chat/sessions/sess-fail/messages", json={"message": "fail"})

    assert response.status_code == 200
    assert "sk-secret" not in response.text
    run = client.get("/chat/sessions/sess-fail/runs").json()["runs"][0]
    assert run["status"] == "failed"
    detail = client.get(f"/chat/sessions/sess-fail/runs/{run['id']}").json()
    serialized = str(detail)
    assert "sk-secret" not in serialized
    assert "abc123" not in serialized
    assert "hunter2" not in serialized
    error_events = [event for event in detail["events"] if event["type"] == "error"]
    assert error_events[0]["error_summary"]


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_event_store_rejects_duplicate_sequence_and_sequence_gaps(tmp_path, storage_kind):
    storage = (
        MemoryFusionStorage() if storage_kind == "memory" else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
    )
    storage.save_session(ChatSession(id="sess-1"))
    storage.create_run(RunRecord(id="run-1", session_id="sess-1"))
    storage.append_event(
        EventRecord(
            event_id="event-1",
            run_id="run-1",
            session_id="sess-1",
            sequence=1,
            type="trace",
            payload={"type": "trace", "metadata": {}},
        )
    )

    with pytest.raises(ValueError):
        storage.append_event(
            EventRecord(
                event_id="event-dup-sequence",
                run_id="run-1",
                session_id="sess-1",
                sequence=1,
                type="trace",
                payload={"type": "trace", "metadata": {}},
            )
        )

    with pytest.raises(ValueError):
        storage.append_event(
            EventRecord(
                event_id="event-gap",
                run_id="run-1",
                session_id="sess-1",
                sequence=3,
                type="done",
                payload={"type": "done", "metadata": {"ok": True}},
            )
        )

    assert [event.sequence for event in storage.list_events("sess-1", "run-1")] == [1]


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_event_store_atomically_assigns_concurrent_run_sequences(tmp_path, storage_kind):
    storage = (
        MemoryFusionStorage() if storage_kind == "memory" else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
    )
    storage.save_session(ChatSession(id="sess-concurrent"))
    storage.create_run(RunRecord(id="run-concurrent", session_id="sess-concurrent"))
    barrier = threading.Barrier(8)
    errors = []

    def append(index):
        try:
            barrier.wait(timeout=2)
            storage.append_next_event(
                EventRecord(
                    event_id=f"event-{index}",
                    run_id="run-concurrent",
                    session_id="sess-concurrent",
                    sequence=0,
                    type="trace",
                    payload={"type": "trace", "metadata": {"index": index}},
                )
            )
        except Exception as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    threads = [threading.Thread(target=append, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)

    assert not errors
    assert all(not thread.is_alive() for thread in threads)
    assert [event.sequence for event in storage.list_events("sess-concurrent", "run-concurrent")] == list(range(1, 9))


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_session_event_listing_preserves_run_sequence_even_when_timestamps_invert(tmp_path, storage_kind):
    storage = (
        MemoryFusionStorage() if storage_kind == "memory" else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
    )
    storage.save_session(ChatSession(id="sess-ordered"))
    storage.create_run(RunRecord(id="run-ordered", session_id="sess-ordered", started_at="2026-01-01T00:00:00+00:00"))
    storage.append_event(
        EventRecord(
            event_id="event-trace",
            run_id="run-ordered",
            session_id="sess-ordered",
            sequence=1,
            type="trace",
            payload={"type": "trace", "metadata": {}},
            created_at="2026-01-01T00:00:02+00:00",
        )
    )
    storage.append_event(
        EventRecord(
            event_id="event-final",
            run_id="run-ordered",
            session_id="sess-ordered",
            sequence=2,
            type="final_answer",
            payload={"type": "final_answer", "metadata": {}},
            created_at="2026-01-01T00:00:01+00:00",
        )
    )

    events = storage.list_events("sess-ordered")

    assert [(event.sequence, event.type) for event in events] == [(1, "trace"), (2, "final_answer")]


class RuntimeClientWithInternalRunMetadata:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-internal-run", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(
            type="execution_started",
            session_id=session_id,
            run_id="runtime-internal-run",
            content="print(2+4)",
            metadata={"run_id": "runtime-internal-run", "action_id": "action-1"},
        )
        yield AgentEvent(type="done", session_id=session_id, run_id="runtime-internal-run", metadata={"ok": True})


def test_fusion_api_normalizes_runtime_internal_run_id_in_event_metadata(tmp_path):
    client = _client(RuntimeClientWithInternalRunMetadata(), tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-internal-run"})

    response = client.post("/chat/sessions/sess-internal-run/messages", json={"message": "execute"})

    assert response.status_code == 200
    run = client.get("/chat/sessions/sess-internal-run/runs").json()["runs"][0]
    events = client.get(f"/chat/sessions/sess-internal-run/runs/{run['id']}").json()["events"]
    execution = next(event for event in events if event["type"] == "execution_started")
    assert execution["run_id"] == run["id"]
    assert execution["metadata"]["run_id"] == run["id"]
    assert execution["payload"]["metadata"]["run_id"] == run["id"]
