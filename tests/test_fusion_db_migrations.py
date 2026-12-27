"""Tests for transactional SQLite schema migrations and audit log."""

from __future__ import annotations

from pathlib import Path

import pytest

from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db.migrations import inspect_migration_status, migrate_database_file


def test_migrate_database_file_creates_audit_trail_and_backup(tmp_path: Path) -> None:
    db_path = tmp_path / "fusion.db"
    before = inspect_migration_status(db_path)
    assert before["exists"] is False
    assert before["current_version"] == 0
    assert before["pending"] == [
        "initial_normalized_v2_schema",
        "v3_replay_revocation_and_indexes",
        "v4_plan_approval_metadata",
        "v5_step2_workbench_features",
        "v6_run_durability_heartbeat_and_checkpoints",
        "v7_message_run_ownership",
    ]

    first = migrate_database_file(db_path, backup_first=True)
    assert first["version"] == FUSION_SCHEMA_VERSION
    assert first["applied"] == [
        "initial_normalized_v2_schema",
        "v3_replay_revocation_and_indexes",
        "v4_plan_approval_metadata",
        "v5_step2_workbench_features",
        "v6_run_durability_heartbeat_and_checkpoints",
        "v7_message_run_ownership",
    ]
    assert first["backup_path"] is None  # did not exist yet

    status = inspect_migration_status(db_path)
    assert status["exists"] is True
    assert status["current_version"] == FUSION_SCHEMA_VERSION
    assert status["pending"] == []
    assert [row["name"] for row in status["applied"]] == [
        "initial_normalized_v2_schema",
        "v3_replay_revocation_and_indexes",
        "v4_plan_approval_metadata",
        "v5_step2_workbench_features",
        "v6_run_durability_heartbeat_and_checkpoints",
        "v7_message_run_ownership",
    ]

    # Re-running is idempotent and creates backup when requested
    second = migrate_database_file(db_path, backup_first=True)
    assert second["applied"] == []
    assert second["backup_path"] is not None
    assert Path(str(second["backup_path"])).is_file()


def test_migrate_v2_wal_database_to_v4_with_online_backup(tmp_path: Path) -> None:
    import sqlite3

    from services.fusion_api.app.db.schema import create_schema_v2

    db_path = tmp_path / "legacy_v2.db"
    conn = sqlite3.connect(str(db_path))
    create_schema_v2(conn)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()

    res = migrate_database_file(db_path, backup_first=True)
    assert res["version"] == FUSION_SCHEMA_VERSION
    assert res["applied"] == [
        "v3_replay_revocation_and_indexes",
        "v4_plan_approval_metadata",
        "v5_step2_workbench_features",
        "v6_run_durability_heartbeat_and_checkpoints",
        "v7_message_run_ownership",
    ]
    assert res["backup_path"] is not None

    with sqlite3.connect(str(res["backup_path"])) as bkp:
        assert bkp.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert bkp.execute("PRAGMA user_version").fetchone()[0] == 2

    with sqlite3.connect(str(db_path)) as migrated:
        cols = {row[1] for row in migrated.execute("PRAGMA table_info(replay_snapshots)").fetchall()}
        approval_cols = {row[1] for row in migrated.execute("PRAGMA table_info(plan_approvals)").fetchall()}
        indexes = {row[1] for row in migrated.execute("SELECT * FROM sqlite_master WHERE type='index'").fetchall()}
        assert "revoked_at" in cols
        assert "metadata" in approval_cols
        assert {"idx_messages_session", "idx_traces_session", "idx_plan_approvals_session_updated"} <= indexes


def test_migrate_rejects_future_schema_version(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "future.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="Unsupported Fusion schema version: 99"):
        migrate_database_file(db_path)
