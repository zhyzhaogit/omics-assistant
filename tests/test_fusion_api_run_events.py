import asyncio
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import retry_workspace_path
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, PlanApprovalRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage
from tests.execution_events import execution_completed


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


@pytest.mark.parametrize("damage_input", [False, True])
def test_final_answer_waits_for_input_and_artifact_acceptance(tmp_path, monkeypatch, damage_input):
    class Runtime(RunEventRuntimeClient):
        def stream_message(self, session_id, message, *, run_id, **kwargs):
            yield AgentEvent(type="final_answer", content="Accepted result")
            (workspace / "output.txt").write_text("result")
            if damage_input:
                (workspace / upload["path"]).write_text("changed")
            yield AgentEvent(type="done", metadata={"ok": True})

    workspace = tmp_path / "s"
    with _client(Runtime(), tmp_path, tmp_path / "db.sqlite") as client:
        client.post("/api/v1/sessions", json={"session_id": "s"}).raise_for_status()
        base = "/api/v1/sessions/s"
        upload = client.post(base + "/files/upload?filename=input.csv", content=b"x\n1\n").json()
        storage = client.app.state.storage
        complete = storage.complete_run
        before_commit = []

        def observe_commit(sid, rid, **kwargs):
            before_commit.append([e.type for e in storage.list_events(sid, rid)])
            return complete(sid, rid, **kwargs)

        monkeypatch.setattr(storage, "complete_run", observe_commit)
        response = client.post(base + "/messages", json={"message": "check", "files": [upload["path"]]})
        response.raise_for_status()
        rid = response.headers["x-run-id"]
        assert len(before_commit) == 1 and "final_answer" not in before_commit[0]
        events = storage.list_events("s", rid)
        types = [e.type for e in events]
        assert types == [line[7:] for line in response.text.splitlines() if line.startswith("event: ")]
        assert events[-1].metadata["ok"] is not damage_input
        assert (workspace / upload["path"]).read_bytes() == b"x\n1\n"
        if damage_input:
            assert "final_answer" not in types and "Accepted result" not in response.text
            assert types[-2:] == ["error", "done"]
            assert [m.role for m in storage.get_session("s").messages] == ["user"]
        else:
            assert types[-3:] == ["artifact_created", "final_answer", "done"]
            assert events[-3].created_at <= events[-2].created_at <= events[-1].created_at
            assert events[-2].created_at == storage.get_session("s").messages[-1].created_at


def test_fusion_api_persists_ordered_run_events_and_exposes_run_detail(tmp_path):
    client = _client(RunEventRuntimeClient(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-run", "workspace_path": "workspace/sess-run"})
    _write_run_output(tmp_path)

    stream_response = client.post("/api/v1/sessions/sess-run/messages", json={"message": "summarize"})

    assert stream_response.status_code == 200
    assert "event: retrieval_started" in stream_response.text

    runs = client.get("/api/v1/sessions/sess-run/runs").json()["runs"]
    assert len(runs) == 1
    assert runs[0]["session_id"] == "sess-run"
    assert runs[0]["status"] == "completed"
    assert runs[0]["ended_at"] is not None

    detail = client.get(f"/api/v1/sessions/sess-run/runs/{runs[0]['id']}").json()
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
    client.post("/api/v1/sessions", json={"session_id": "sess-run", "workspace_path": "workspace/sess-run"})
    _write_run_output(tmp_path)
    client.post("/api/v1/sessions/sess-run/messages", json={"message": "summarize"})

    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events WHERE session_id = 'sess-run'").fetchone()[0] == 5
        conn.execute("DELETE FROM traces WHERE session_id = 'sess-run'")

    restarted = _client(RunEventRuntimeClient(), tmp_path, db_path)
    traces = restarted.get("/api/v1/sessions/sess-run/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == [
        "retrieval_started",
        "artifact_created",
        "final_answer",
        "done",
    ]

    created = restarted.post("/api/v1/sessions/sess-run/replay").json()
    replay = restarted.get(f"/api/v1/replays/{created['id']}").json()
    assert [trace["type"] for trace in replay["traces"]] == [
        "retrieval_started",
        "artifact_created",
        "final_answer",
        "done",
    ]
    assert replay["runs"][0]["status"] == "completed"
    # Sequence 1 is the internal runtime_started trace, filtered out of public replays.
    assert replay["run_events"][0]["sequence"] == 2
    assert replay["run_events"][0]["type"] == "retrieval_started"


def test_fusion_api_run_events_store_sanitized_failures_without_secret_leaks(tmp_path):
    client = _client(SecretFailureRuntimeClient(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-fail"})

    response = client.post("/api/v1/sessions/sess-fail/messages", json={"message": "fail"})

    assert response.status_code == 200
    assert "sk-secret" not in response.text
    run = client.get("/api/v1/sessions/sess-fail/runs").json()["runs"][0]
    assert run["status"] == "failed"
    detail = client.get(f"/api/v1/sessions/sess-fail/runs/{run['id']}").json()
    serialized = str(detail)
    assert "sk-secret" not in serialized
    assert "abc123" not in serialized
    assert "hunter2" not in serialized
    error_events = [event for event in detail["events"] if event["type"] == "error"]
    assert error_events[0]["error_summary"]


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_event_store_rejects_duplicate_sequence_and_sequence_gaps(tmp_path, storage_kind):
    storage = (
        SQLiteFusionStorage(":memory:")
        if storage_kind == "memory"
        else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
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
        SQLiteFusionStorage(":memory:")
        if storage_kind == "memory"
        else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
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
        SQLiteFusionStorage(":memory:")
        if storage_kind == "memory"
        else SQLiteFusionStorage(str(tmp_path / "events.sqlite3"))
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
    client.post("/api/v1/sessions", json={"session_id": "sess-internal-run"})

    response = client.post("/api/v1/sessions/sess-internal-run/messages", json={"message": "execute"})

    assert response.status_code == 200
    run = client.get("/api/v1/sessions/sess-internal-run/runs").json()["runs"][0]
    events = client.get(f"/api/v1/sessions/sess-internal-run/runs/{run['id']}").json()["events"]
    execution = next(event for event in events if event["type"] == "execution_started")
    assert execution["run_id"] == run["id"]
    assert execution["metadata"]["run_id"] == run["id"]
    assert execution["payload"]["metadata"]["run_id"] == run["id"]
    assert execution["metadata"]["unverified_run_id"] is True


class RecoveringExecutorRuntimeClient:
    def __init__(self, scenario="recovered"):
        self.scenario = scenario

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, run_id=None, **_kwargs):
        rejected_action = "action-rejected"
        yield AgentEvent(
            type="error",
            session_id=session_id,
            run_id=run_id,
            content="Executor rejected the first request.",
            metadata={
                "error_code": "executor_execution_rejected",
                "retryable": False,
                "action_id": rejected_action,
                "run_id": run_id,
            },
        )
        successful_action = rejected_action if self.scenario == "same_action" else "action-retry"
        receipt_run_id = "different-run" if self.scenario == "different_run" else run_id
        if self.scenario != "no_receipt":
            receipt = AgentEvent(
                type="execution_completed",
                session_id=session_id,
                run_id=run_id,
                metadata={
                    "action_id": successful_action,
                    "run_id": receipt_run_id,
                    "exit_code": 0,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": True,
                },
            )
            if self.scenario == "missing_ok":
                receipt.metadata.pop("ok")
            if self.scenario == "non_boolean_ok":
                receipt.metadata["ok"] = 1
            if self.scenario == "unverified":
                receipt.metadata["unverified_run_id"] = True
            yield receipt
            if self.scenario == "duplicate_receipt":
                yield receipt
        if self.scenario == "other_error":
            yield AgentEvent(
                type="error",
                content="Model failed after executor recovery.",
                metadata={"error_code": "runtime_error", "retryable": False},
            )
        if self.scenario == "cancelled":
            yield AgentEvent(
                type="error",
                content="Run cancelled.",
                metadata={"error_code": "run_cancelled", "retryable": False},
            )
        if self.scenario == "unsafe_artifact":
            yield AgentEvent(
                type="artifact_created",
                metadata={"name": "escape.csv", "path": "../escape.csv", "mime_type": "text/csv"},
            )
        yield AgentEvent(type="final_answer", content="Recovered successfully.")
        done_metadata = {} if self.scenario == "done_missing_ok" else {"ok": True}
        yield AgentEvent(type="done", metadata=done_metadata)

    def cancel_run(self, session_id, run_id):
        terminated = self.scenario == "cancelled"
        return {"accepted": terminated, "terminated": terminated, "namespace_reset": terminated}


class ReceiptRuntime(RunEventRuntimeClient):
    def __init__(self, events, done):
        self.events = events
        self.done = done
        self.terminated = False

    def stream_message(self, session_id, message, *, run_id, **kwargs):
        for kind, action, fields in self.events:
            meta = {"action_id": action, "run_id": run_id}
            if kind == "execution_completed":
                meta.update(ok=True, exit_code=0, cancelled=False, timed_out=False)
            yield AgentEvent(type=kind, session_id=session_id, run_id=run_id, metadata={**meta, **fields})
        yield AgentEvent(type="final_answer", content="Analysis complete.")
        yield AgentEvent(type="done", metadata={"ok": True, **self.done})

    def cancel_run(self, session_id, run_id):
        return {"accepted": True, "terminated": self.terminated, "namespace_reset": False}


_START = ("execution_started", "a", {})
_SUCCESS = ("execution_completed", "a", {})
_RETRY = ("execution_completed", "b", {})
_REFUSAL = ("error", "a", {"error_code": "executor_execution_rejected"})
_FAILURE = ("execution_completed", "a", {"ok": False, "exit_code": 1})


@pytest.mark.parametrize("pending_stop", [False, True])
def test_retry_releases_changed_input_copy_only_after_stop_and_archive(tmp_path, pending_stop):
    class Runtime(ReceiptRuntime):
        def stream_message(self, session_id, message, *, run_id, task_context, **kwargs):
            if task_context.get("retry_run_id"):
                working = retry_workspace_path(workspace, run_id)
                (working / path).write_bytes(b"modified")
                (working / "partial.txt").write_bytes(b"partial")
                if pending_stop:
                    yield AgentEvent(type="execution_started", metadata={"action_id": "a", "run_id": run_id})
            yield AgentEvent(type="final_answer", content="Successful result")
            yield AgentEvent(type="done", metadata={"ok": True})

    runtime = Runtime([], {})
    workspace = tmp_path / "s"
    with _client(runtime, tmp_path, tmp_path / "db.sqlite") as client:
        base = "/api/v1/sessions/s"
        client.post("/api/v1/sessions", json={"session_id": "s"}).raise_for_status()
        path = client.post(base + "/files/upload?filename=input.csv", content=b"x\n1\n").json()["path"]
        original = client.post(base + "/messages", json={"message": "check", "files": [path]})
        original.raise_for_status()
        response = client.post(
            base + "/messages", json={"message": "check", "retry_run_id": original.headers["x-run-id"]}
        )
        response.raise_for_status()
        rid = response.headers["x-run-id"]
        working = retry_workspace_path(workspace, rid)
        storage = client.app.state.storage
        assert "Successful result" not in response.text
        if pending_stop:
            assert storage.has_cancellation_request("s", rid)
            assert (working / "partial.txt").read_bytes() == b"partial"
            runtime.terminated = True
            assert client.get(f"{base}/runs/{rid}").json()["run"]["status"] == "cancelled"
        else:
            run = storage.get_run("s", rid)
            assert run.status == "failed" and not run.frozen_report()
            assert "input is missing or has changed" in run.error_summary
        assert (workspace / path).read_bytes() == b"x\n1\n"
        assert not working.exists()
        (artifact,) = [e for e in storage.list_events("s", rid) if e.type == "artifact_created"]
        assert (workspace / artifact.metadata["path"]).read_bytes() == b"partial"
        assert not any(m.role == "assistant" and m.run_id == rid for m in storage.get_session("s").messages)


@pytest.mark.parametrize("failure", [None, "error", "failure_converged"])
def test_early_answer_is_not_a_failure_explanation(tmp_path, failure):
    class Runtime(RunEventRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="final_answer", content="premature result")
            if failure:
                yield AgentEvent(type=failure, content="failed")
            yield AgentEvent(type="done", metadata={"ok": False})

    with _client(Runtime(), tmp_path) as client:
        client.post("/api/v1/sessions", json={"session_id": "s"}).raise_for_status()
        response = client.post("/api/v1/sessions/s/messages", json={"message": "check"})
        response.raise_for_status()
        assert "premature result" not in response.text
        assert [m.role for m in client.app.state.storage.get_session("s").messages] == ["user"]


@pytest.mark.parametrize(
    ("retry", "answer", "expected"),
    [
        (False, None, "failed"),
        (False, "Execution failed.", "failed"),
        (True, None, "failed"),
        (True, "Corrected result.", "completed"),
    ],
)
def test_only_post_execution_answers_reach_sse_and_history(tmp_path, retry, answer, expected):
    class Runtime(RunEventRuntimeClient):
        def stream_message(self, session_id, message, *, run_id, **kwargs):
            yield AgentEvent(type="assistant_delta", content="draft")
            yield AgentEvent(type="final_answer", content="obsolete")
            yield execution_completed(session_id, run_id, "first", exit_code=1)
            if retry:
                yield execution_completed(session_id, run_id, "retry")
            if answer:
                yield AgentEvent(type="final_answer", content=answer, metadata={"source": "test"})
            yield AgentEvent(type="done", metadata={"ok": retry})

    with _client(Runtime(), tmp_path, tmp_path / "db.sqlite") as client:
        client.post("/api/v1/sessions", json={"session_id": "s"}).raise_for_status()
        response = client.post("/api/v1/sessions/s/messages", json={"message": "check"})
        response.raise_for_status()
        rid = response.headers["x-run-id"]
        storage = client.app.state.storage
        run = storage.get_run("s", rid)
        assert run.status == expected
        assert bool(run.frozen_report()) == (expected == "completed")
        events = storage.list_events("s", rid)
        assert "obsolete" not in response.text
        assert response.text.count("event: final_answer") == int(bool(answer))
        assert [e.payload["content"] for e in events if e.type == "final_answer"] == ([answer] if answer else [])
        replies = [(m.content, m.run_id) for m in storage.get_session("s").messages if m.role == "assistant"]
        assert replies == ([(answer, rid)] if answer else [])
        assert events[-1].type == "done" and events[-1].metadata["ok"] == (expected == "completed")
        if answer:
            assert events[-2].type == "final_answer" and events[-2].metadata["source"] == "test"
            assert events[-2].payload["session_id"] == "s" and events[-2].payload["run_id"] == rid


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        ([_START, _SUCCESS], "completed"),
        ([_START, _FAILURE, ("execution_started", "b", {}), _RETRY], "completed"),
        ([_START, ("execution_started", "b", {}), _RETRY, _FAILURE], "failed"),
        ([_START, ("execution_started", "b", {}), _FAILURE, _RETRY], "failed"),
        ([_START, ("execution_started", "b", {}), _REFUSAL, _RETRY], "failed"),
        ([_START, ("execution_started", "b", {}), _FAILURE, _RETRY, ("execution_completed", "c", {})], "completed"),
        ([_START, _FAILURE], "failed"),
        ([_START, _SUCCESS, _SUCCESS], "failed"),
        ([_SUCCESS, ("execution_stdout", "a", {})], "failed"),
        ([_SUCCESS, ("execution_stderr", "a", {}), _RETRY], "failed"),
        ([_START, _FAILURE, _SUCCESS, _RETRY], "failed"),
        ([_START, ("execution_completed", "a", {"failed": True})], "failed"),
        ([_REFUSAL, ("execution_completed", "b", {"error_code": "code_error"})], "failed"),
        ([_REFUSAL, _RETRY, ("execution_completed", "c", {"ok": False})], "failed"),
    ],
)
def test_fusion_accounts_for_ordered_execution_receipts(tmp_path, events, expected):
    with _client(ReceiptRuntime(events, {}), tmp_path) as client:
        base = "/api/v1/sessions/checked"
        client.post("/api/v1/sessions", json={"session_id": "checked"}).raise_for_status()
        client.post(base + "/messages", json={"message": "inspect"}).raise_for_status()
        run = client.app.state.storage.list_runs("checked")[0]
        assert run.status == expected
        assert bool(run.frozen_report()) == (expected == "completed")
        if expected == "failed":
            assert [m.role for m in client.app.state.storage.get_session("checked").messages] == ["user"]


@pytest.mark.parametrize(
    ("events", "done"),
    [
        ([_START], {}),
        ([_START, _RETRY], {}),
        ([_START, ("enter_plan_mode", "a", {"approval_id": "unsafe"})], {}),
        ([_REFUSAL, ("execution_completed", "b", {"unverified_run_id": True})], {}),
        ([_START, ("execution_completed", "a", {"execution_uncertain": True}), _RETRY], {}),
        ([("error", "a", {"error_code": "executor_execution_rejected", "terminated": False}), _RETRY], {}),
        ([_SUCCESS], {"terminated": False}),
        ([_SUCCESS], {"reason": "missing_terminal"}),
        ([_FAILURE], {"ok": False, "execution_uncertain": True}),
        ([], {"execution_uncertain": True}),
    ],
)
def test_unresolved_execution_retains_the_session_until_stop_proof(tmp_path, events, done):
    runtime = ReceiptRuntime(events, done)
    with _client(runtime, tmp_path) as client:
        storage = client.app.state.storage
        base = "/api/v1/sessions/pending"
        client.post("/api/v1/sessions", json={"session_id": "pending"}).raise_for_status()
        response = client.post(base + "/messages", json={"message": "inspect"})
        run = storage.list_runs("pending")[0]
        assert run.status == "running" and storage.has_cancellation_request("pending", run.id)
        assert not run.frozen_report() and "event: done" not in response.text
        assert client.post(base + "/messages", json={"message": "next"}).status_code == 409
        runtime.terminated = True
        detail = client.get(f"{base}/runs/{run.id}").json()
        assert detail["run"]["status"] == "cancelled"
        receipts = [e for e in detail["events"] if e["type"] == "run_cancelled"]
        assert len(receipts) == 1 and receipts[0]["metadata"]["terminated"] is True


@pytest.mark.parametrize(
    ("scenario", "expected"), [("recovered", "completed"), ("different_run", "failed"), ("unsafe_artifact", "failed")]
)
def test_resumed_runs_enforce_same_retry_and_artifact_rules(tmp_path, scenario, expected):
    class Resumed(RecoveringExecutorRuntimeClient):
        def decide_plan_approval(self, *args, **kwargs):
            return {"accepted": False, "resumed": False}

        def resume_run(self, session_id, run_id, **kwargs):
            yield from self.stream_message(session_id, "resume", run_id=run_id)

    with _client(Resumed(scenario), tmp_path) as client:
        storage = client.app.state.storage
        storage.save_session(ChatSession(id="resumed"))
        storage.create_run(RunRecord(id="run", session_id="resumed", status="awaiting_approval"))
        storage.save_plan_approval(
            PlanApprovalRecord(
                approval_id="approval", session_id="resumed", run_id="run", status="pending", summary="Review"
            )
        )
        storage.save_run_checkpoint("resumed", "run", {"version": 1, "message": "resume"})
        endpoint = "/api/v1/sessions/resumed/runs/run"
        approval = client.post(endpoint + "/plan-approval", json={"approval_id": "approval", "action": "approve"})
        assert approval.status_code == 200 and approval.json()["resumed"]
        assert client.get(endpoint + "/stream").status_code == 200
        events = storage.list_events("resumed", "run")
        assert storage.get_run_status("resumed", "run") == expected
        assert [event.metadata["ok"] for event in events if event.type == "done"] == [expected == "completed"]
        if scenario == "unsafe_artifact":
            assert any(event.metadata.get("error_code") == "unsafe_artifact_path" for event in events)


def test_message_workspace_snapshot_runs_off_event_loop(monkeypatch, tmp_path):
    from services.fusion_api.app import main

    snapshot = main._workspace_file_snapshot
    observed = []

    def track(*args):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            observed.append("worker")
        else:
            observed.append("loop")
        return snapshot(*args)

    monkeypatch.setattr(main, "_workspace_file_snapshot", track)
    with _client(RunEventRuntimeClient(), tmp_path) as client:
        client.post("/api/v1/sessions", json={"session_id": "history"})
        assert client.post("/api/v1/sessions/history/messages", json={"message": "test"}).status_code == 200
        assert observed and set(observed) == {"worker"}


def test_fusion_api_allows_strict_executor_rejection_recovery_and_keeps_error_audit(tmp_path):
    client = _client(RecoveringExecutorRuntimeClient(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "sess-recovered"})

    response = client.post("/api/v1/sessions/sess-recovered/messages", json={"message": "recover"})

    run = client.app.state.storage.list_runs("sess-recovered")[0]
    assert run.status == "completed"
    assert run.error_summary is None
    detail = client.get(f"/api/v1/sessions/sess-recovered/runs/{run.id}").json()
    assert any(
        event["type"] == "error" and event["metadata"].get("error_code") == "executor_execution_rejected"
        for event in detail["events"]
    )
    assert detail["events"][-1]["type"] == "done"
    assert detail["events"][-1]["metadata"]["ok"] is True
    assert '"ok": true' in response.text


@pytest.mark.parametrize(
    ("scenario", "expected_status"),
    [
        ("different_run", "failed"),
        ("same_action", "failed"),
        ("no_receipt", "failed"),
        ("missing_ok", "failed"),
        ("non_boolean_ok", "failed"),
        ("duplicate_receipt", "failed"),
        ("done_missing_ok", "failed"),
        ("other_error", "failed"),
        ("cancelled", "cancelled"),
        ("unsafe_artifact", "failed"),
    ],
)
def test_fusion_api_does_not_recover_rejection_without_strict_clean_success(
    tmp_path,
    scenario,
    expected_status,
):
    client = _client(RecoveringExecutorRuntimeClient(scenario), tmp_path)
    session_id = f"sess-{scenario}"
    client.post("/api/v1/sessions", json={"session_id": session_id})

    client.post(f"/api/v1/sessions/{session_id}/messages", json={"message": "recover"})

    run = client.app.state.storage.list_runs(session_id)[0]
    assert run.status == expected_status
    detail = client.get(f"/api/v1/sessions/{session_id}/runs/{run.id}").json()
    done = next(event for event in reversed(detail["events"]) if event["type"] == "done")
    assert done["metadata"]["ok"] is False


@pytest.mark.parametrize(
    ("kind", "identity"),
    [
        ("assistant_delta", {"run_id": "foreign"}),
        ("final_answer", {"session_id": "foreign"}),
        ("final_answer", {"metadata": {"run_id": "foreign"}}),
        ("done", {"run_id": "foreign"}),
        ("done", {"metadata": {"session_id": "foreign"}}),
        ("execution_stdout", {"session_id": "foreign"}),
        ("error", {"run_id": "foreign"}),
    ],
)
def test_foreign_runtime_events_are_excluded_before_normalization(tmp_path, kind, identity):
    class Mismatched(RunEventRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            if kind == "done":
                yield AgentEvent(type="final_answer", content="unconfirmed")
            event = AgentEvent(type=kind, content="foreign secret", **identity)
            if kind == "done":
                event.metadata["ok"] = True
            yield event
            if kind != "done":
                yield AgentEvent(type="final_answer", content="unconfirmed")
                yield AgentEvent(type="done", metadata={"ok": True})

    client = _client(Mismatched(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "bound"})
    response = client.post("/api/v1/sessions/bound/messages", json={"message": "check"})
    assert "foreign" not in response.text
    assert "runtime_evidence_identity_mismatch" in response.text
    projection = client.get("/api/v1/sessions/bound/projection").json()
    assert projection["runs"][0]["status"] == "failed"
    assert [m["content"] for m in projection["messages"]] == ["check"]


@pytest.mark.parametrize(
    ("metadata", "trailing"),
    [
        ({"ok": True}, AgentEvent(type="done", metadata={"ok": True})),
        ({"ok": False}, AgentEvent(type="done", metadata={"ok": True})),
        ({"ok": True}, AgentEvent(type="final_answer", content="late answer")),
        ({"ok": True, "cancelled": True}, None),
        ({"ok": True, "cancelled": 1}, None),
        ({"ok": True, "exit_code": 1}, None),
        ({"ok": True, "exit_code": False}, None),
        ({"ok": True, "error_summary": "Execution failed"}, None),
        ({"ok": True, "run_status": "failed"}, None),
        ({"ok": True, "error_code": "runtime_error"}, None),
        ({"ok": True, "unverified_run_id": True}, None),
        ({"ok": "true"}, None),
    ],
)
def test_invalid_terminal_receipts_cannot_commit_an_assistant_turn(tmp_path, metadata, trailing):
    class Invalid(RunEventRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="final_answer", content="unconfirmed")
            yield AgentEvent(type="done", metadata=metadata)
            if trailing:
                yield trailing

    client = _client(Invalid(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "terminal"})
    response = client.post("/api/v1/sessions/terminal/messages", json={"message": "check"})
    storage = client.app.state.storage
    run = storage.list_runs("terminal")[0]
    assert run.status == "failed"
    assert [m.content for m in storage.get_session("terminal").messages] == ["check"]
    assert "late answer" not in response.text
    assert [e.metadata["ok"] for e in storage.list_events("terminal", run.id) if e.type == "done"] == [False]


@pytest.mark.parametrize("kind", ["final_answer", "assistant_delta"])
def test_success_requires_nonblank_answer_text(tmp_path, kind):
    class Empty(RunEventRuntimeClient):
        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type=kind, content="  \n")
            yield AgentEvent(type="done", metadata={"ok": True})

    client = _client(Empty(), tmp_path)
    client.post("/api/v1/sessions", json={"session_id": "empty"})
    client.post("/api/v1/sessions/empty/messages", json={"message": "test"})
    storage = client.app.state.storage
    assert storage.list_runs("empty")[0].status == "failed"
    assert [m.role for m in storage.get_session("empty").messages] == ["user"]
