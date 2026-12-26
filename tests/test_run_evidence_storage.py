from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

import services.fusion_api.app.db.run_repo as storage_module
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


@pytest.fixture(params=["memory", "sqlite"])
def storage(request, tmp_path):
    if request.param == "memory":
        return SQLiteFusionStorage(":memory:")
    return SQLiteFusionStorage(str(tmp_path / "fusion.sqlite3"))


def _create_run(storage, *, session_id: str = "session-a", run_id: str = "run-a", status: str = "running"):
    storage.save_session(ChatSession(id=session_id))
    storage.create_run(
        RunRecord(
            id=run_id,
            session_id=session_id,
            status=status,
            metadata={"existing": {"keep": True}},
        )
    )


def test_save_run_snapshot_merges_json_without_changing_run_or_events(storage):
    _create_run(storage)
    event = EventRecord(
        event_id="event-a",
        run_id="run-a",
        session_id="session-a",
        sequence=1,
        type="execution_started",
        payload={"command": "python analysis.py"},
    )
    storage.append_event(event)
    before = storage.get_run("session-a", "run-a")
    before_events = [item.to_dict() for item in storage.list_events("session-a", "run-a")]
    snapshot = {"files": [{"path": "input.csv", "sha256": "abc"}]}

    storage.save_run_snapshot("session-a", "run-a", key="input_context", snapshot=snapshot)
    snapshot["files"][0]["sha256"] = "mutated"

    after = storage.get_run("session-a", "run-a")
    assert after.metadata == {
        "existing": {"keep": True},
        "input_context": {"files": [{"path": "input.csv", "sha256": "abc"}]},
    }
    assert (after.status, after.started_at, after.ended_at, after.error_summary) == (
        before.status,
        before.started_at,
        before.ended_at,
        before.error_summary,
    )
    assert [item.to_dict() for item in storage.list_events("session-a", "run-a")] == before_events


def test_run_snapshots_survive_sqlite_reopen(tmp_path):
    path = tmp_path / "fusion.sqlite3"
    storage = SQLiteFusionStorage(str(path))
    _create_run(storage)
    storage.save_run_snapshot("session-a", "run-a", key="input_context", snapshot={"sha256": "abc"})

    reopened = SQLiteFusionStorage(str(path))

    assert reopened.get_run("session-a", "run-a").metadata["input_context"] == {"sha256": "abc"}


def test_memory_run_records_do_not_alias_canonical_metadata():
    storage = SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="session-a"))
    original = RunRecord(id="run-a", session_id="session-a", metadata={"original": {"value": 1}})
    storage.create_run(original)
    original.metadata["original"]["value"] = 2
    storage.save_run_snapshot("session-a", "run-a", key="input_context", snapshot={"frozen": {"value": 1}})

    fetched = storage.get_run("session-a", "run-a")
    fetched.metadata["input_context"]["frozen"]["value"] = 2
    listed = storage.list_runs("session-a")[0]
    listed.metadata["input_context"]["frozen"]["value"] = 3
    serialized = storage.get_run("session-a", "run-a").to_dict()
    serialized["metadata"]["input_context"]["frozen"]["value"] = 4

    canonical = storage.get_run("session-a", "run-a")
    assert canonical.metadata == {
        "original": {"value": 1},
        "input_context": {"frozen": {"value": 1}},
    }


@pytest.mark.parametrize(("action", "terminal_status"), [("complete", "completed"), ("cancel", "cancelled")])
def test_memory_run_snapshot_and_terminal_transition_share_lifecycle_lock(monkeypatch, action, terminal_status):
    storage = SQLiteFusionStorage(":memory:")
    _create_run(storage)
    snapshot_holds_lock = threading.Event()
    allow_snapshot = threading.Event()
    transition_returned = threading.Event()
    original_validate = storage_module._validate_run_snapshot_write

    def blocking_validate(status, metadata, key):
        original_validate(status, metadata, key)
        snapshot_holds_lock.set()
        assert allow_snapshot.wait(timeout=2)

    def transition():
        if action == "complete":
            storage.complete_run("session-a", "run-a", status="completed")
        else:
            storage.cancel_run("session-a", "run-a")
        transition_returned.set()

    monkeypatch.setattr(storage_module, "_validate_run_snapshot_write", blocking_validate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        snapshot_future = pool.submit(
            storage.save_run_snapshot,
            "session-a",
            "run-a",
            key="input_context",
            snapshot={"sha256": "abc"},
        )
        assert snapshot_holds_lock.wait(timeout=2)
        transition_future = pool.submit(transition)
        assert not transition_returned.wait(timeout=0.1)
        allow_snapshot.set()
        snapshot_future.result(timeout=2)
        transition_future.result(timeout=2)

    run = storage.get_run("session-a", "run-a")
    assert run.status == terminal_status
    assert run.metadata["input_context"] == {"sha256": "abc"}


@pytest.mark.parametrize("key", ["input_context", "governance"])
def test_input_and_governance_snapshots_require_running_run(storage, key):
    for status in ("completed", "failed", "cancelled"):
        session_id = f"session-{status}"
        run_id = f"run-{status}"
        _create_run(storage, session_id=session_id, run_id=run_id, status=status)

        with pytest.raises(ValueError, match="running"):
            storage.save_run_snapshot(session_id, run_id, key=key, snapshot={"status": status})


@pytest.mark.parametrize("status", ["running", "failed", "cancelled"])
def test_signoff_snapshot_requires_completed_run(storage, status):
    _create_run(storage, status=status)

    with pytest.raises(ValueError, match="completed"):
        storage.save_run_snapshot(
            "session-a",
            "run-a",
            key="signoff",
            snapshot={"session_id": "session-a", "run_id": "run-a", "scientist": "Ada"},
        )


def test_signoff_requires_canonical_governance_report(storage):
    _create_run(storage)
    storage.complete_run("session-a", "run-a", status="completed")

    with pytest.raises(ValueError, match="governance report"):
        storage.save_run_snapshot(
            "session-a",
            "run-a",
            key="signoff",
            snapshot={"session_id": "session-a", "run_id": "run-a", "scientist": "Ada"},
        )


def test_signoff_uses_stored_governance_report(storage):
    _create_run(storage)
    governance = {"report": {"report_id": "report-a"}}
    storage.save_run_snapshot("session-a", "run-a", key="governance", snapshot=governance)
    governance.clear()
    storage.complete_run("session-a", "run-a", status="completed")

    storage.save_run_snapshot(
        "session-a",
        "run-a",
        key="signoff",
        snapshot={"session_id": "session-a", "run_id": "run-a", "scientist": "Ada"},
    )

    assert storage.get_run("session-a", "run-a").metadata["signoff"] == {
        "session_id": "session-a",
        "run_id": "run-a",
        "scientist": "Ada",
    }


@pytest.mark.parametrize(
    ("snapshot", "error"),
    [
        ({"session_id": "session-a", "run_id": "run-other"}, "run_id"),
        ({"session_id": "session-other", "run_id": "run-a"}, "session_id"),
    ],
)
def test_signoff_snapshot_identity_must_match_target_run(storage, snapshot, error):
    _create_run(storage)
    storage.save_run_snapshot("session-a", "run-a", key="governance", snapshot={"report": {"report_id": "report-a"}})
    storage.complete_run("session-a", "run-a", status="completed")

    with pytest.raises(ValueError, match=error):
        storage.save_run_snapshot("session-a", "run-a", key="signoff", snapshot=snapshot)

    assert "signoff" not in storage.get_run("session-a", "run-a").metadata


@pytest.mark.parametrize("key", ["input_context", "governance", "signoff"])
def test_run_snapshot_is_write_once(storage, key):
    _create_run(storage)
    if key == "signoff":
        storage.save_run_snapshot(
            "session-a", "run-a", key="governance", snapshot={"report": {"report_id": "report-a"}}
        )
        storage.complete_run("session-a", "run-a", status="completed")
    first = {"version": 1}
    second = {"version": 2}
    if key == "signoff":
        first.update({"session_id": "session-a", "run_id": "run-a"})
        second.update({"session_id": "session-a", "run_id": "run-a"})
    storage.save_run_snapshot("session-a", "run-a", key=key, snapshot=first)

    with pytest.raises(ValueError, match="already exists"):
        storage.save_run_snapshot("session-a", "run-a", key=key, snapshot=second)

    assert storage.get_run("session-a", "run-a").metadata[key] == first


def test_run_snapshot_rejects_unknown_key_and_non_json_value(storage):
    _create_run(storage)

    with pytest.raises(ValueError, match="unknown run snapshot key"):
        storage.save_run_snapshot("session-a", "run-a", key="report", snapshot={})
    with pytest.raises((TypeError, ValueError)):
        storage.save_run_snapshot("session-a", "run-a", key="input_context", snapshot={"bad": object()})

    assert storage.get_run("session-a", "run-a").metadata == {"existing": {"keep": True}}


def test_run_snapshot_rejects_missing_and_cross_session_runs(storage):
    _create_run(storage)
    storage.save_session(ChatSession(id="session-b"))

    with pytest.raises(ValueError, match="run does not exist"):
        storage.save_run_snapshot("session-a", "missing", key="input_context", snapshot={})
    with pytest.raises(ValueError, match="does not belong to session"):
        storage.save_run_snapshot("session-b", "run-a", key="input_context", snapshot={})

    assert "input_context" not in storage.get_run("session-a", "run-a").metadata


def test_concurrent_run_snapshot_writers_do_not_overwrite_memory():
    storage = SQLiteFusionStorage(":memory:")
    _create_run(storage)
    barrier = threading.Barrier(2)

    def write(version):
        barrier.wait()
        try:
            storage.save_run_snapshot("session-a", "run-a", key="input_context", snapshot={"version": version})
            return "saved"
        except ValueError:
            return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(write, (1, 2)))

    assert sorted(outcomes) == ["duplicate", "saved"]
    assert storage.get_run("session-a", "run-a").metadata["input_context"]["version"] in {1, 2}


def test_concurrent_run_snapshot_writers_do_not_overwrite_sqlite(tmp_path):
    path = tmp_path / "fusion.sqlite3"
    storage = SQLiteFusionStorage(str(path))
    _create_run(storage)
    barrier = threading.Barrier(2)

    def write(version):
        writer = SQLiteFusionStorage(str(path))
        barrier.wait()
        try:
            writer.save_run_snapshot("session-a", "run-a", key="input_context", snapshot={"version": version})
            return "saved"
        except ValueError:
            return "duplicate"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(write, (1, 2)))

    assert sorted(outcomes) == ["duplicate", "saved"]
    metadata = json.loads(sqlite_metadata(path))
    assert metadata["input_context"]["version"] in {1, 2}


def sqlite_metadata(path):
    import sqlite3

    with sqlite3.connect(path) as conn:
        return conn.execute("SELECT metadata FROM runs WHERE id = 'run-a'").fetchone()[0]
