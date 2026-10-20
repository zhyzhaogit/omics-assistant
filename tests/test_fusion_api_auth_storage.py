import sqlite3

from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    ChatSession,
    EventRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredReplay,
    UserScope,
)
from services.fusion_api.app.storage import SQLiteFusionStorage


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _indexes(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
    return {row[0] for row in rows}


def test_sqlite_owner_migration_creates_users_sessions_owner_columns_and_indexes(tmp_path):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.sqlite3"))

    with storage._connection_context() as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"users", "user_sessions"}.issubset(tables)
        assert conn.execute("SELECT id FROM users WHERE id = ?", (DEFAULT_DISABLED_USER_ID,)).fetchone() is not None
        assert {
            "id",
            "email",
            "username",
            "display_name",
            "password_hash",
            "disabled_at",
            "created_at",
            "updated_at",
        }.issubset(_table_columns(conn, "users"))
        assert {
            "id",
            "user_id",
            "csrf_token_hash",
            "created_at",
            "last_seen_at",
            "expires_at",
            "revoked_at",
            "user_agent",
            "ip_prefix",
        }.issubset(_table_columns(conn, "user_sessions"))
        for table in ("projects", "sessions", "files", "runs", "events", "replay_snapshots"):
            assert "owner_user_id" in _table_columns(conn, table), table
        assert {
            "idx_projects_owner_created",
            "idx_sessions_owner_project_updated",
            "idx_files_owner_session_kind",
            "idx_runs_owner_session_started",
            "idx_events_owner_session_run",
        }.issubset(_indexes(conn))


def test_sqlite_owner_migration_backfills_legacy_rows_to_disabled_user(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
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
            CREATE TABLE runs (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                error_summary TEXT,
                metadata TEXT NOT NULL
            );
            CREATE TABLE events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                error_summary TEXT,
                metadata TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE replay_snapshots (
                id TEXT PRIMARY KEY,
                share_id TEXT NOT NULL UNIQUE,
                session_id TEXT NOT NULL,
                snapshot TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            INSERT INTO projects(id, title, description, created_at, updated_at)
            VALUES ('project-legacy', 'Legacy', NULL, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            INSERT INTO sessions(id, project_id, workspace_path, title, created_at, updated_at)
            VALUES ('sess-legacy', 'project-legacy', 'workspace/sess-legacy', NULL, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            INSERT INTO files(id, session_id, kind, name, path, mime_type, size_bytes, created_at)
            VALUES ('file-legacy', 'sess-legacy', 'file', 'input.txt', 'uploads/input.txt', 'text/plain', 5, '2026-01-01T00:00:00+00:00');
            INSERT INTO runs(id, session_id, status, started_at, ended_at, error_summary, metadata)
            VALUES ('run-legacy', 'sess-legacy', 'running', '2026-01-01T00:00:00+00:00', NULL, NULL, '{}');
            INSERT INTO events(event_id, run_id, session_id, sequence, type, payload, error_summary, metadata, created_at)
            VALUES ('event-legacy', 'run-legacy', 'sess-legacy', 1, 'trace', '{}', NULL, '{}', '2026-01-01T00:00:00+00:00');
            INSERT INTO replay_snapshots(id, share_id, session_id, snapshot, created_at)
            VALUES ('replay-legacy', 'share-legacy', 'sess-legacy', '{}', '2026-01-01T00:00:00+00:00');
            """
        )

    SQLiteFusionStorage(str(db_path))

    with sqlite3.connect(db_path) as conn:
        for table in ("projects", "sessions", "files", "runs", "events", "replay_snapshots"):
            values = conn.execute(f"SELECT DISTINCT owner_user_id FROM {table}").fetchall()
            assert values == [(DEFAULT_DISABLED_USER_ID,)], table


def test_owner_scoped_session_methods_filter_and_delete_without_removing_workspace_files(tmp_path):
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.sqlite3"))
    workspace_file = tmp_path / "workspace" / "user-a" / "sessions" / "sess-a" / "uploads" / "input.txt"
    workspace_file.parent.mkdir(parents=True)
    workspace_file.write_text("keep me")

    storage.save_session(ChatSession(id="sess-a", workspace_path=str(workspace_file.parent), owner_user_id="user-a"))
    storage.save_session(ChatSession(id="sess-b", workspace_path="workspace/user-b/sessions/sess-b", owner_user_id="user-b"))
    storage.add_message("sess-a", StoredMessage(role="user", content="hello"))
    storage.add_file(
        "sess-a",
        StoredFile(id="file-a", name="input.txt", path="uploads/input.txt", mime_type="text/plain", size_bytes=7),
        kind="file",
    )
    storage.create_run(RunRecord(id="run-a", session_id="sess-a", owner_user_id="user-a"))
    storage.append_event(
        EventRecord(
            event_id="event-a",
            run_id="run-a",
            session_id="sess-a",
            sequence=1,
            type="trace",
            payload={},
            owner_user_id="user-a",
        )
    )
    storage.save_replay(StoredReplay(id="replay-a", share_id="share-a", session_id="sess-a", snapshot={"ok": True}, owner_user_id="user-a"))

    assert [session.id for session in storage.list_sessions_for_user(UserScope(user_id="user-a"))] == ["sess-a"]
    assert storage.get_session_for_user("sess-a", UserScope(user_id="user-b")) is None
    assert not storage.delete_session_for_user("sess-a", UserScope(user_id="user-b"))

    storage.complete_run("sess-a", "run-a", status="completed")
    assert storage.delete_session_for_user("sess-a", UserScope(user_id="user-a")) is True

    assert workspace_file.read_text() == "keep me"
    assert storage.get_session("sess-a") is None
    with storage._connection_context() as conn:
        for table in ("messages", "traces", "files", "plan_steps", "plan_approvals", "replay_snapshots", "events", "runs"):
            count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE session_id = ?", ("sess-a",)).fetchone()[0]
            assert count == 0, table
