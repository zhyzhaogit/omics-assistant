from __future__ import annotations

from typing import TYPE_CHECKING

from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    DEFAULT_PROJECT_DESCRIPTION,
    DEFAULT_PROJECT_ID,
    DEFAULT_PROJECT_TITLE,
    _now,
)

if TYPE_CHECKING:
    import sqlite3


def validate_schema_identity(conn: sqlite3.Connection, version: int) -> None:
    if (
        version == 0
        and conn.execute("SELECT 1 FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 1").fetchone() is None
    ):
        return
    sessions = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sessions'").fetchone()
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if sessions is None or not {"id", "workspace_path", "created_at", "updated_at"}.issubset(columns):
        raise RuntimeError("Not a recognized Fusion database: sessions signature is missing or incompatible")


def create_schema_v2(conn: sqlite3.Connection) -> None:
    """Initialize the clean normalized v2 SQLite schema (no legacy ALTER TABLE patches)."""
    for statement in (
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'biomni-general-biology',
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            workspace_path TEXT,
            title TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE,
            username TEXT UNIQUE,
            display_name TEXT,
            password_hash TEXT,
            disabled_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            csrf_token_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT,
            user_agent TEXT,
            ip_prefix TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            title TEXT NOT NULL,
            description TEXT,
            archived_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS traces (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            type TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS files (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS replay_snapshots (
            id TEXT PRIMARY KEY,
            share_id TEXT NOT NULL UNIQUE,
            session_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            snapshot TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            error_summary TEXT,
            metadata TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            sequence INTEGER NOT NULL,
            type TEXT NOT NULL,
            payload TEXT NOT NULL,
            error_summary TEXT,
            metadata TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(run_id, sequence)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS plan_steps (
            session_id TEXT NOT NULL,
            id TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            error TEXT,
            order_index INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            archived_at TEXT,
            PRIMARY KEY (session_id, id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS plan_approvals (
            approval_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            plan_id TEXT,
            status TEXT NOT NULL,
            summary TEXT NOT NULL,
            steps TEXT NOT NULL,
            reason TEXT,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            decided_at TEXT
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            action TEXT NOT NULL,
            resource_type TEXT,
            resource_id TEXT,
            ip_address TEXT,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS task_templates (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            title TEXT NOT NULL,
            description TEXT,
            prompt TEXT NOT NULL,
            category TEXT,
            is_builtin INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS research_contracts (
            session_id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'biomni-general-biology',
            contract_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS dataset_manifests (
            session_id TEXT PRIMARY KEY,
            dataset_id TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS validation_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            gate_type TEXT NOT NULL,
            check_name TEXT NOT NULL,
            passed INTEGER NOT NULL,
            severity TEXT NOT NULL,
            message TEXT NOT NULL,
            details_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS claims (
            claim_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            claim_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS evidences (
            evidence_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS research_briefs (
            session_id TEXT PRIMARY KEY,
            brief_id TEXT NOT NULL,
            brief_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS critic_reviews (
            session_id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL,
            review_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS scientist_signoffs (
            session_id TEXT PRIMARY KEY,
            signoff_id TEXT NOT NULL,
            signer_name TEXT NOT NULL,
            decision TEXT NOT NULL,
            signoff_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS scientific_memories (
            memory_id TEXT PRIMARY KEY,
            project_id TEXT,
            session_id TEXT,
            memory_type TEXT NOT NULL,
            scope TEXT NOT NULL,
            organism TEXT,
            assay TEXT,
            condition TEXT,
            generalizable INTEGER NOT NULL DEFAULT 0,
            confidence TEXT NOT NULL,
            approved_by TEXT,
            statement TEXT NOT NULL,
            memory_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_templates_owner ON task_templates(owner_user_id)",
        "CREATE INDEX IF NOT EXISTS idx_audit_log_user ON audit_log(user_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_audit_log_action ON audit_log(action, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_validation_session ON validation_results(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_claims_session ON claims(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_evidences_session ON evidences(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_briefs_session ON research_briefs(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_critic_session ON critic_reviews(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_signoffs_session ON scientist_signoffs(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_memories_proj ON scientific_memories(project_id, organism, assay)",
        "CREATE INDEX IF NOT EXISTS idx_memories_scope ON scientific_memories(scope, generalizable)",
        "CREATE INDEX IF NOT EXISTS idx_user_sessions_user_active ON user_sessions(user_id, revoked_at, expires_at)",
        "CREATE INDEX IF NOT EXISTS idx_plan_steps_session ON plan_steps(session_id, order_index)",
        "CREATE INDEX IF NOT EXISTS idx_replay_share ON replay_snapshots(share_id)",
        "CREATE INDEX IF NOT EXISTS idx_runs_session ON runs(session_id, started_at)",
        "CREATE INDEX IF NOT EXISTS idx_events_session_run ON events(session_id, run_id, sequence)",
    ):
        conn.execute(statement)
    for statement in (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_files_session_kind_path ON files(session_id, kind, path)",
        "CREATE INDEX IF NOT EXISTS idx_projects_owner_created ON projects(owner_user_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_owner_project_updated ON sessions(owner_user_id, project_id, updated_at)",
        "CREATE INDEX IF NOT EXISTS idx_files_owner_session_kind ON files(owner_user_id, session_id, kind)",
        "CREATE INDEX IF NOT EXISTS idx_runs_owner_session_started ON runs(owner_user_id, session_id, started_at)",
        "CREATE INDEX IF NOT EXISTS idx_events_owner_session_run ON events(owner_user_id, session_id, run_id, sequence)",
        "CREATE INDEX IF NOT EXISTS idx_replay_owner_session_created ON replay_snapshots(owner_user_id, session_id, created_at)",
    ):
        conn.execute(statement)
    now = _now()
    conn.execute(
        """
        INSERT INTO users(id, display_name, created_at, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
        """,
        (DEFAULT_DISABLED_USER_ID, "Local development user", now, now),
    )
    conn.execute(
        """
        INSERT INTO projects(id, owner_user_id, title, description, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (
            DEFAULT_PROJECT_ID,
            DEFAULT_DISABLED_USER_ID,
            DEFAULT_PROJECT_TITLE,
            DEFAULT_PROJECT_DESCRIPTION,
            now,
            now,
        ),
    )


def apply_schema_v3(conn: sqlite3.Connection) -> None:
    """Add replay revocation column and missing hot-path indexes."""
    replay_cols = {row[1] for row in conn.execute("PRAGMA table_info(replay_snapshots)").fetchall()}
    if "revoked_at" not in replay_cols:
        conn.execute("ALTER TABLE replay_snapshots ADD COLUMN revoked_at TEXT")
    for statement in (
        "CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_traces_session ON traces(session_id)",
        "CREATE INDEX IF NOT EXISTS idx_plan_approvals_session_updated ON plan_approvals(session_id, updated_at, created_at)",
    ):
        conn.execute(statement)


def apply_schema_v4(conn: sqlite3.Connection) -> None:
    """Add JSON metadata column to plan_approvals for typed HITL approvals."""
    approval_cols = {row[1] for row in conn.execute("PRAGMA table_info(plan_approvals)").fetchall()}
    if "metadata" not in approval_cols:
        conn.execute("ALTER TABLE plan_approvals ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")


def apply_schema_v5(conn: sqlite3.Connection) -> None:
    """Add Step 2 workbench tables: notes, fork lineage, feedback, shared drive, prefs, instructions, skills."""
    session_cols = {row[1] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
    if "parent_session_id" not in session_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN parent_session_id TEXT")
    if "forked_from_message_index" not in session_cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN forked_from_message_index INTEGER")

    for statement in (
        """
        CREATE TABLE IF NOT EXISTS session_notes (
            session_id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            content TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_session_notes_owner ON session_notes(owner_user_id, updated_at)",
        """
        CREATE TABLE IF NOT EXISTS message_feedback (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            message_index INTEGER NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            rating TEXT NOT NULL,
            comment TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(session_id, message_index, owner_user_id)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_message_feedback_session ON message_feedback(session_id, owner_user_id)",
        """
        CREATE TABLE IF NOT EXISTS project_files (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
            category TEXT NOT NULL,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL DEFAULT '',
            source_session_id TEXT,
            source_file_id TEXT,
            source_kind TEXT,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_project_files_proj_cat_path ON project_files(project_id, category, path)",
        "CREATE INDEX IF NOT EXISTS idx_project_files_owner_proj ON project_files(owner_user_id, project_id, category)",
        """
        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id TEXT PRIMARY KEY,
            preferred_language TEXT NOT NULL DEFAULT 'auto',
            plot_format TEXT NOT NULL DEFAULT 'png',
            theme_mode TEXT NOT NULL DEFAULT 'paper',
            color_scheme TEXT NOT NULL DEFAULT 'light',
            ui_locale TEXT NOT NULL DEFAULT 'zh',
            updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS custom_instructions (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            order_index INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_custom_instructions_owner ON custom_instructions(owner_user_id, enabled, order_index)",
        """
        CREATE TABLE IF NOT EXISTS user_skills (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL,
            slug TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'Custom',
            content TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(owner_user_id, slug)
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_user_skills_owner ON user_skills(owner_user_id, enabled)",
        """
        CREATE TABLE IF NOT EXISTS user_skill_overrides (
            owner_user_id TEXT NOT NULL,
            skill_id TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (owner_user_id, skill_id)
        )
        """,
    ):
        conn.execute(statement)


def apply_schema_v6(conn: sqlite3.Connection) -> None:
    """Add run durability columns (worker_instance_id, heartbeat_at, checkpoint_json) and active index."""
    run_cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
    if "worker_instance_id" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN worker_instance_id TEXT")
    if "heartbeat_at" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN heartbeat_at TEXT")
    if "checkpoint_json" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN checkpoint_json TEXT")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_runs_active_status
        ON runs(status, heartbeat_at)
        WHERE status IN ('running', 'awaiting_approval', 'queued')
        """
    )


def apply_schema_v7(conn: sqlite3.Connection) -> None:
    """Bind messages to runs. Only recover unambiguous historical final answers."""
    if "run_id" in {row[1] for row in conn.execute("PRAGMA table_info(messages)")}:
        return
    conn.execute("ALTER TABLE messages ADD COLUMN run_id TEXT")
    # Old requests have no reliable request/options receipt. Never infer an
    # association from turn order, which also changes during forks and compaction.
    conn.execute(
        """
        WITH matches AS (
            SELECT m.id AS message_id, r.id AS run_id,
                   count(*) OVER (PARTITION BY m.id) AS matching_events,
                   count(*) OVER (PARTITION BY r.id) AS matching_messages
            FROM events AS e
            JOIN runs AS r ON r.id = e.run_id AND r.session_id = e.session_id
            JOIN messages AS m ON m.session_id = r.session_id AND m.role = 'assistant'
            WHERE e.type = 'final_answer' AND r.status = 'completed'
              AND m.created_at BETWEEN r.started_at AND r.ended_at
              AND m.content <> ''
              AND m.content = CASE WHEN json_valid(e.payload) THEN json_extract(e.payload, '$.content') END
        )
        UPDATE messages SET run_id = matches.run_id FROM matches
        WHERE messages.id = matches.message_id AND matches.matching_events = 1 AND matches.matching_messages = 1
        """
    )
