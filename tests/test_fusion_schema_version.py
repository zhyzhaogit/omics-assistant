from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db import schema as db_schema
from services.fusion_api.app.main_models import DEFAULT_DISABLED_USER_ID
from services.fusion_api.app.storage import SQLiteFusionStorage


@pytest.mark.parametrize("memory", [False, True])
def test_fresh_schema_is_versioned_and_committed(tmp_path, memory):
    storage = SQLiteFusionStorage(":memory:" if memory else str(tmp_path / "fresh.db"))
    with storage._connection_context() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == FUSION_SCHEMA_VERSION
        assert conn.in_transaction is False
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_current_version_reopen_never_runs_upgrade_or_rewrites_seed(tmp_path, monkeypatch):
    path = tmp_path / "current.db"
    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute(f"PRAGMA user_version = {FUSION_SCHEMA_VERSION}")
        conn.execute("UPDATE users SET updated_at = 'frozen' WHERE id = ?", (DEFAULT_DISABLED_USER_ID,))
    before = path.read_bytes()

    def _boom(_conn):
        raise AssertionError("Current-version database must not re-run schema creation")

    monkeypatch.setattr("services.fusion_api.app.db.sqlite_storage.create_schema_v2", _boom)
    SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", [-1, 1, 3, 2147483647])
def test_unsupported_version_rejected_without_modification(tmp_path, version):
    path = tmp_path / "unsupported.db"
    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="schema version"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


def test_unversioned_foreign_database_is_not_relabelled(tmp_path):
    path = tmp_path / "foreign.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO unrelated VALUES (1, 'keep this')")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Not a recognized Fusion database"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", [0, FUSION_SCHEMA_VERSION])
@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE sessions (id INTEGER PRIMARY KEY, value TEXT); INSERT INTO sessions VALUES (1, 'keep');",
        """CREATE TABLE unrelated (id TEXT, workspace_path TEXT, created_at TEXT, updated_at TEXT);
        INSERT INTO unrelated VALUES ('keep','my/path','old','old');
        CREATE VIEW sessions AS SELECT * FROM unrelated;""",
    ],
)
def test_non_fusion_sessions_signature_is_rejected_without_changes(tmp_path, sql, version):
    path = tmp_path / "foreign_sessions.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(sql)
        conn.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Not a recognized Fusion database"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


def test_init_failure_rolls_back_schema_and_version_and_can_retry(tmp_path, monkeypatch):
    path = tmp_path / "rollback.db"
    original = db_schema.create_schema_v2
    calls = 0

    def flaky(conn):
        nonlocal calls
        calls += 1
        original(conn)
        if calls == 1:
            raise RuntimeError("simulated crash during init")

    monkeypatch.setattr("services.fusion_api.app.db.sqlite_storage.create_schema_v2", flaky)
    with pytest.raises(RuntimeError, match="simulated crash"):
        SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []

    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == FUSION_SCHEMA_VERSION


def test_independent_processes_serialize_init(tmp_path):
    path = tmp_path / "concurrent.db"
    code = (
        "from services.fusion_api.app.storage import SQLiteFusionStorage; "
        f"SQLiteFusionStorage({str(path)!r})"
    )
    procs = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(4)]
    for proc in procs:
        assert proc.wait(timeout=15) == 0
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == FUSION_SCHEMA_VERSION
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
