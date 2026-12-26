from __future__ import annotations

from collections import Counter

import pytest
from fastapi.testclient import TestClient

from services.fusion_api.app.db import run_repo, workspace_repo
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import DEFAULT_DISABLED_USER_ID, ChatSession, EventRecord, RunRecord
from services.fusion_api.app.routers import runs
from services.fusion_api.app.run_execution import RunOutcome, RunWorker


@pytest.fixture
def client(tmp_path):
    app = create_app(storage_path=":memory:", workspace_root=str(tmp_path))
    storage = app.state.storage
    storage.save_session(ChatSession(id="history"))
    # Insert in reverse ID order to exercise the tie-breaker on started_at.
    for run_id in ("b", "a"):
        storage.create_run(RunRecord(id=run_id, session_id="history", started_at="2026-01-01T00:00:00Z"))
        for sequence in range(1, 9):
            storage.append_event(
                EventRecord(
                    event_id=f"{run_id}-{sequence}",
                    run_id=run_id,
                    session_id="history",
                    sequence=sequence,
                    type="trace" if sequence % 2 else "assistant_delta",
                    payload={"content": run_id},
                    metadata={"step": sequence},
                    error_summary="detail" if sequence == 3 else None,
                )
            )
        storage.complete_run("history", run_id, status="completed")
    with TestClient(app) as client:
        yield client


def test_run_page_decodes_only_matching_rows_and_one_lookahead(client, monkeypatch):
    storage = client.app.state.storage
    history = storage.list_events_for_user("history", DEFAULT_DISABLED_USER_ID, "a")
    assert len(history) == 8
    decoded = []
    decode = run_repo._event_record_from_row

    def track(row):
        decoded.append(row["event_id"])
        return decode(row)

    monkeypatch.setattr(run_repo, "_event_record_from_row", track)
    url = "/api/v1/sessions/history/events?run_id=a&exclude_deltas=true&limit=2"
    assert client.get(url).status_code == 200
    assert decoded == ["a-1", "a-3", "a-5"]
    decoded.clear()
    page = client.get(url + "&after_sequence=1").json()
    assert decoded == ["a-3", "a-5", "a-7"]
    assert page["events"] == [history[2].to_dict(), history[4].to_dict()]
    assert page["pagination"] == {"after_sequence": 1, "next_after_sequence": 5, "limit": 2, "has_more": True}
    tail = client.get(url + "&after_sequence=5").json()
    assert tail["events"] == [history[6].to_dict()]
    assert tail["pagination"]["has_more"] is False
    assert tail["pagination"]["next_after_sequence"] == 7
    assert storage.get_event_summary("history") == ({"a": 8, "b": 8}, 16)


def test_finalization_reads_ordered_evidence_once_after_reconciliation(client, tmp_path, monkeypatch):
    app = client.app.state
    storage = app.storage
    session = ChatSession(id="study", workspace_path="study")
    storage.save_session(session)
    context = {"inputs": [], "contract": {}, "confirmed_design": None}
    storage.create_run(RunRecord(id="analysis", session_id=session.id, metadata={"input_context": context}))
    # Reconciliation appends the 31,000th event. Both attempts must reach governance, including the failed one.
    with storage._connection_context() as conn, conn:
        conn.execute(
            """
            WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n + 1 FROM seq WHERE n < 30999)
            INSERT INTO events(event_id, run_id, session_id, owner_user_id, sequence, type, payload, metadata, created_at)
            SELECT 'analysis-' || n, id, session_id, owner_user_id, n,
                CASE WHEN n IN (10, 30980) THEN 'execution_started'
                     WHEN n IN (20, 30990) THEN 'execution_completed'
                     WHEN n % 10 = 0 THEN 'status' ELSE 'assistant_delta' END,
                '{}', CASE WHEN n = 20 THEN '{"ok":false,"exit_code":1}'
                           WHEN n = 30990 THEN '{"ok":true,"exit_code":0}' ELSE '{}' END, started_at
            FROM runs CROSS JOIN seq WHERE id = 'analysis'
            """
        )
    workspace = tmp_path / session.id
    workspace.mkdir()
    (workspace / "result.txt").write_text("analysis output")
    worker = RunWorker(
        storage=storage,
        manager=app.run_manager,
        deps=app.deps,
        workspace_root=tmp_path,
        heartbeat_seconds=1,
        runtime_budget_seconds=60,
        worker_instance_id=None,
        cancel_runtime=pytest.fail,
        request_interruption=pytest.fail,
        session=session,
        run_id="analysis",
        workspace_before={},
        open_stream=pytest.fail,
    )
    decoded = Counter()
    sequences = []
    decode = run_repo._event_record_from_row

    def track(row):
        decoded[row["type"]] += 1
        sequences.append(row["sequence"])
        return decode(row)

    monkeypatch.setattr(run_repo, "_event_record_from_row", track)
    queries = []
    conn = storage._memory_conn
    conn.set_trace_callback(queries.append)
    try:
        worker._finalize(RunOutcome())
    finally:
        conn.set_trace_callback(None)
    reads = [sql for sql in queries if "FROM events AS e" in sql and "ORDER BY e.sequence DESC" not in sql]
    plans = [row["detail"] for sql in dict.fromkeys(reads) for row in conn.execute("EXPLAIN QUERY PLAN " + sql)]
    run = storage.get_run(session.id, "analysis")
    assert run.status == "completed"
    assert run.frozen_report()["run_id"] == "analysis"
    assert [item["name"] for item in run.metadata["governance"]["artifacts"]] == ["result.txt"]
    assert storage.get_event_summary(session.id) == ({"analysis": 31001}, 31001)  # Includes terminal done.
    print(f"evidence reads={len(reads)} decoded={decoded.total()} by_type={dict(decoded)} plan={plans}")
    assert decoded == {"execution_started": 2, "execution_completed": 2, "artifact_created": 1}
    assert sequences == [10, 20, 30980, 30990, 31000]
    assert len(reads) == 1


@pytest.mark.parametrize("mismatch", ["event", "run", "session", "session_id"])
def test_evidence_queries_exclude_inconsistent_ownership(client, monkeypatch, mismatch):
    storage = client.app.state.storage
    with storage._connection_context() as conn, conn:
        conn.execute("""UPDATE events SET type = 'execution_completed', metadata = '{"ok":true}'""")
        if mismatch == "event":
            conn.execute("UPDATE events SET owner_user_id = 'other' WHERE run_id = 'a'")
        elif mismatch == "run":
            conn.execute("UPDATE runs SET owner_user_id = 'other' WHERE id = 'a'")
        elif mismatch == "session":
            conn.execute("UPDATE sessions SET owner_user_id = 'other' WHERE id = 'history'")
        else:
            conn.execute("UPDATE runs SET session_id = 'other' WHERE id = 'a'")
    monkeypatch.setattr(run_repo, "_event_record_from_row", lambda row: pytest.fail("decoded unrelated evidence"))
    deps = client.app.state.deps
    assert not deps.has_analysis_evidence(storage, "history", "a")
    result = deps.finalize_session_governance(storage, "history", run_id="a", persist=False)
    assert result["artifacts"] == []


def test_history_and_projection_skip_trace_hydration_but_replay_keeps_events(client, monkeypatch):
    storage = client.app.state.storage
    expected = [t.to_dict() for t in storage.get_session("history").traces]
    assert len(expected) == 16
    decoded = []
    decode = workspace_repo._event_record_from_row

    def track(row):
        decoded.append(row["event_id"])
        return decode(row)

    monkeypatch.setattr(workspace_repo, "_event_record_from_row", track)
    url = "/api/v1/sessions/history"
    assert client.get(url).json()["id"] == "history"
    assert client.get(url + "/projection").json()["events"]["count"] == 16
    assert decoded == []
    assert client.get(url + "/traces").json()["traces"] == expected
    assert len(decoded) == 16
    share = client.post(url + "/replay").json()
    replay = client.get(f"/api/v1/replays/{share['id']}").json()
    assert [item["type"] for item in replay["traces"]] == ["trace", "assistant_delta"] * 8
    assert storage.get_session_for_user("history", "other", include_traces=False) is None


@pytest.mark.parametrize("exclude_deltas", [False, True])
def test_session_cursor_crosses_runs_with_repeated_sequences(client, exclude_deltas):
    storage = client.app.state.storage
    history = storage.list_events_for_user("history", DEFAULT_DISABLED_USER_ID)
    expected = [event.to_dict() for event in history if not exclude_deltas or event.type != "assistant_delta"]
    sequences = range(1, 9, 2 if exclude_deltas else 1)
    assert [event["event_id"] for event in expected] == [f"{run}-{seq}" for run in ("a", "b") for seq in sequences]
    url = "/api/v1/sessions/history/events"
    for offset in range(0, len(expected) + 1, 4):
        params = {"after_sequence": offset, "limit": 4, "exclude_deltas": exclude_deltas}
        page = client.get(url, params=params).json()
        assert page["events"] == expected[offset : offset + 4]
        assert page["pagination"] == {
            "after_sequence": offset,
            "limit": 4,
            "next_after_sequence": min(offset + 4, len(expected)),
            "has_more": offset + 4 < len(expected),
        }


def test_invalid_or_unauthorized_pages_do_not_decode_events(client, monkeypatch):
    storage = client.app.state.storage
    monkeypatch.setattr(run_repo, "_event_record_from_row", lambda row: pytest.fail("unexpected event read"))
    assert storage.list_events_for_user("history", "other", run_id="a", limit=1) == []
    url = "/api/v1/sessions/history/events"
    for query in ("limit=0", "limit=1001", "after_sequence=-1"):
        response = client.get(f"{url}?{query}")
        assert response.status_code == 400
        assert response.json()["detail"] == "invalid_pagination"
    assert client.get(url + "?run_id=missing&limit=0").status_code == 404
    for query in ("", "&run_id=a"):
        page = client.get(f"{url}?after_sequence={2**64}{query}").json()
        assert page["events"] == []
        assert page["pagination"]["next_after_sequence"] == 2**64
        assert page["pagination"]["has_more"] is False


def test_stream_first_frame_bounds_decoding_and_pins_owner(client, monkeypatch):
    storage = client.app.state.storage
    with storage._connection_context() as conn, conn:
        conn.execute(
            """
            WITH RECURSIVE seq(n) AS (VALUES(9) UNION ALL SELECT n + 1 FROM seq WHERE n < 31000)
            INSERT INTO events(event_id, run_id, session_id, owner_user_id, sequence, type, payload, metadata, created_at)
            SELECT 'a-' || n, run_id, session_id, owner_user_id, n, type, payload, metadata, created_at
            FROM events CROSS JOIN seq WHERE event_id = 'a-1'
            """
        )
    assert storage.get_event_summary("history")[0]["a"] == 31000
    decoded = []
    decode = run_repo._event_record_from_row
    format_frame = runs.format_sse_record

    def track(row):
        decoded.append(row["sequence"])
        return decode(row)

    def transfer_after_first_read(record):
        if record.sequence == 1:
            assert 128 <= len(decoded) <= 256
            with storage._connection_context() as conn, conn:
                for table in ("sessions", "runs", "events"):
                    conn.execute(f"UPDATE {table} SET owner_user_id = 'new-owner'")
        return format_frame(record)

    monkeypatch.setattr(run_repo, "_event_record_from_row", track)
    monkeypatch.setattr(runs, "format_sse_record", transfer_after_first_read)
    response = client.get("/api/v1/sessions/history/runs/a/stream")
    assert response.status_code == 200
    assert 128 <= len(decoded) <= 256
    assert [int(line[4:]) for line in response.text.splitlines() if line.startswith("id: ")] == decoded


def test_stream_cursor_validation_keeps_integer_schema(client):
    path = "/api/v1/sessions/{session_id}/runs/{run_id}/stream"
    params = client.app.openapi()["paths"][path]["get"]["parameters"]
    cursor = next(param for param in params if param["name"] == "after_sequence")
    assert cursor["in"] == "query"
    assert {"type": "integer"} in cursor["schema"]["anyOf"]
    for invalid in ("abc", "1.5", "1.0", ""):
        response = client.get(path.format(session_id="history", run_id="a"), params={"after_sequence": invalid})
        assert response.status_code == 400
        assert response.json()["detail"] == "after_sequence must be a non-negative integer"


def test_all_unowned_events_do_not_restore_stale_trace_copies(client):
    storage = client.app.state.storage
    with storage._connection_context() as conn, conn:
        conn.execute("INSERT INTO traces SELECT NULL, session_id, type, payload, created_at FROM events")
        conn.execute("UPDATE sessions SET owner_user_id = 'new-owner'")
    assert storage.get_event_summary("history") == ({}, 0)
    assert storage.list_events("history") == []
    assert storage.get_session_for_user("history", "new-owner").traces == []


@pytest.mark.parametrize("mismatch", ["event", "run", "session_id"])
def test_inconsistent_events_are_excluded_from_history_and_replay(client, mismatch):
    storage = client.app.state.storage
    with storage._connection_context() as conn, conn:
        if mismatch == "event":
            conn.execute("UPDATE events SET owner_user_id = 'other' WHERE run_id = 'a'")
        elif mismatch == "run":
            conn.execute("UPDATE runs SET owner_user_id = 'other' WHERE id = 'a'")
        else:
            conn.execute("UPDATE runs SET session_id = 'other' WHERE id = 'a'")
    assert storage.list_events_after("history", "a", 0) == []
    assert storage.list_events_for_user("history", DEFAULT_DISABLED_USER_ID, "a") == []
    assert [event.run_id for event in storage.list_events("history")] == ["b"] * 8
    assert storage.get_event_summary("history") == ({"b": 8}, 8)
    url = "/api/v1/sessions/history"
    assert len(client.get(url + "/traces").json()["traces"]) == 8
    share = client.post(url + "/replay").json()
    assert len(client.get(f"/api/v1/replays/{share['id']}").json()["traces"]) == 8
    stream = client.get(url + "/runs/a/stream")
    assert stream.status_code == (200 if mismatch == "event" else 404)
    if mismatch == "event":
        assert stream.text == ""
