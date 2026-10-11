"""Versioned upgrades use synthetic DBs, never the developer's database."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from services.fusion_api.app.main_models import DEFAULT_DISABLED_USER_ID
from services.fusion_api.app.storage import SQLiteFusionStorage


def _schema(conn):
    return conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()


def _legacy_db(path):
    # The same pre-owner layout supported by test_fusion_api_auth_storage.py.
    with sqlite3.connect(path) as conn:
        conn.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'biomni-general-biology',
                workspace_path TEXT,
                title TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE files (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            INSERT INTO sessions VALUES (
                'old-session', 'biomni-general-biology', 'workspace/old',
                'Keep my title', '2026-01-01', '2026-01-02'
            );
            INSERT INTO files VALUES (
                'old-artifact', 'old-session', 'artifact', 'table.csv',
                'results/table.csv', 'text/csv', 3, '2026-01-01'
            );
            INSERT INTO files VALUES (
                'new-artifact', 'old-session', 'artifact', 'table.csv',
                'results/table.csv', 'text/csv', 5, '2026-01-02'
            );
            """
        )


@pytest.mark.parametrize("memory", [False, True])
def test_fresh_schema_is_versioned_and_committed(tmp_path, memory):
    storage = SQLiteFusionStorage(":memory:" if memory else str(tmp_path / "fresh.db"))
    with storage._connection_context() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.in_transaction is False
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_known_unversioned_layout_upgrades_once_preserving_data(tmp_path):
    path = tmp_path / "old.db"
    _legacy_db(path)
    raw = tmp_path / "workspace/old/uploads/input.csv"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"value\n3\n5\n")
    raw_hash = hashlib.sha256(raw.read_bytes()).hexdigest()

    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("SELECT id,title,owner_user_id,created_at,updated_at FROM sessions").fetchone() == (
            "old-session",
            "Keep my title",
            DEFAULT_DISABLED_USER_ID,
            "2026-01-01",
            "2026-01-02",
        )
        assert conn.execute("SELECT id,size_bytes,sha256,owner_user_id FROM files").fetchall() == [
            ("new-artifact", 5, "", DEFAULT_DISABLED_USER_ID)
        ]
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    before = path.read_bytes()
    SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == raw_hash


def test_current_version_reopen_never_runs_upgrade_or_rewrites_seed(tmp_path):
    path = tmp_path / "current.db"
    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 1")
        conn.execute("UPDATE users SET updated_at = 'frozen' WHERE id = ?", (DEFAULT_DISABLED_USER_ID,))
    before = path.read_bytes()

    class NoUpgradeStorage(SQLiteFusionStorage):
        def _ensure_owner_columns(self, conn):
            raise AssertionError("Current-version database must not run legacy upgrades")

    NoUpgradeStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", [-1, 2, 2147483647])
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
    with pytest.raises(RuntimeError, match="Fusion database"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("version", [0, 1])
@pytest.mark.parametrize(
    "script",
    [
        "CREATE TABLE sessions (id INTEGER PRIMARY KEY, value TEXT); INSERT INTO sessions VALUES (1, 'keep');",
        """CREATE TABLE unrelated (id TEXT, workspace_path TEXT, created_at TEXT, updated_at TEXT);
        INSERT INTO unrelated VALUES ('keep','my/path','old','old');
        CREATE VIEW sessions AS SELECT * FROM unrelated;""",
    ],
)
def test_non_fusion_sessions_signature_is_rejected_without_changes(tmp_path, version, script):
    path = tmp_path / "wrong-sessions.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(script)
        conn.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Fusion database"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("with_foreign_table", [False, True])
def test_v1_without_fusion_signature_is_rejected_without_changes(tmp_path, with_foreign_table):
    path = tmp_path / "no-signature.db"
    with sqlite3.connect(path) as conn:
        if with_foreign_table:
            conn.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY, value TEXT)")
            conn.execute("INSERT INTO unrelated VALUES (1, 'keep')")
        conn.execute("PRAGMA user_version = 1")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match="Fusion database"):
        SQLiteFusionStorage(str(path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("legacy", [False, True])
def test_upgrade_failure_rolls_back_schema_data_and_version_and_can_retry(tmp_path, legacy):
    path = tmp_path / "failed.db"
    if legacy:
        _legacy_db(path)
    with sqlite3.connect(path) as conn:
        before_schema = _schema(conn)
        before_files = conn.execute("SELECT * FROM files ORDER BY id").fetchall() if legacy else None

    class FailingStorage(SQLiteFusionStorage):
        def _ensure_owner_columns(self, conn):
            super()._ensure_owner_columns(conn)
            raise sqlite3.OperationalError("injected upgrade failure")

    with pytest.raises(sqlite3.OperationalError, match="injected upgrade failure"):
        FailingStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert _schema(conn) == before_schema
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        if legacy:
            assert conn.execute("SELECT * FROM files ORDER BY id").fetchall() == before_files
    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_memory_upgrade_failure_rolls_back_transaction(tmp_path, monkeypatch):
    storage = SQLiteFusionStorage(":memory:")
    conn = storage._memory_conn
    assert conn is not None
    conn.commit()
    conn.execute("PRAGMA user_version = 0")
    before_schema = _schema(conn)

    def fail(connection):
        connection.execute("CREATE TABLE interrupted (id INTEGER)")
        raise sqlite3.OperationalError("injected memory failure")

    monkeypatch.setattr(storage, "_ensure_owner_columns", fail)
    with pytest.raises(sqlite3.OperationalError, match="injected memory failure"):
        storage._init_db()
    assert _schema(conn) == before_schema
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
    assert conn.in_transaction is False


def test_independent_processes_serialize_upgrade_and_preserve_records(tmp_path):
    path = tmp_path / "concurrent.db"
    _legacy_db(path)
    script = """
import json,sys
from services.fusion_api.app.storage import SQLiteFusionStorage
storage=SQLiteFusionStorage(sys.argv[1])
with storage._connection_context() as conn:
    print(json.dumps({
        'version':conn.execute('PRAGMA user_version').fetchone()[0],
        'title':conn.execute('SELECT title FROM sessions WHERE id=?',('old-session',)).fetchone()[0],
        'integrity':conn.execute('PRAGMA integrity_check').fetchone()[0],
    }))
"""

    def open_database(_index):
        result = subprocess.run(
            [sys.executable, "-c", script, str(path)],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        return json.loads(result.stdout)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(open_database, range(4)))
    assert outputs == [{"version": 1, "title": "Keep my title", "integrity": "ok"}] * 4
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT id FROM files").fetchall() == [("new-artifact",)]


@pytest.mark.parametrize("pending_version", [False, True])
def test_killed_upgrade_process_does_not_commit_partial_schema_or_version(tmp_path, pending_version):
    path = tmp_path / "killed.db"
    ready = tmp_path / "inside-transaction.json"
    _legacy_db(path)
    with sqlite3.connect(path) as conn:
        before_schema = _schema(conn)
        before_files = conn.execute("SELECT * FROM files ORDER BY id").fetchall()
    script = """
import json,sys,time
from pathlib import Path
from services.fusion_api.app.storage import SQLiteFusionStorage
class PausedUpgrade(SQLiteFusionStorage):
    def _migrate_to_v1(self,conn):
        super()._migrate_to_v1(conn)
        if sys.argv[3]=='True':
            conn.execute('PRAGMA user_version = 1')
        Path(sys.argv[2]).write_text(json.dumps({'in_transaction':conn.in_transaction}))
        time.sleep(60)
PausedUpgrade(sys.argv[1])
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(path), str(ready), str(pending_version)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists(), process.poll()
        assert json.loads(ready.read_text()) == {"in_transaction": True}
        process.kill()
        process.wait(timeout=5)
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)

    with sqlite3.connect(path) as conn:
        assert _schema(conn) == before_schema
        assert conn.execute("SELECT * FROM files ORDER BY id").fetchall() == before_files
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    SQLiteFusionStorage(str(path))
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
