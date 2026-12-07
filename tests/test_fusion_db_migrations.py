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
    assert before["pending"] == ["initial_normalized_v2_schema"]

    first = migrate_database_file(db_path, backup_first=True)
    assert first["version"] == FUSION_SCHEMA_VERSION
    assert first["applied"] == ["initial_normalized_v2_schema"]
    assert first["backup_path"] is None  # did not exist yet

    status = inspect_migration_status(db_path)
    assert status["exists"] is True
    assert status["current_version"] == FUSION_SCHEMA_VERSION
    assert status["pending"] == []
    assert len(status["applied"]) == 1
    assert status["applied"][0]["name"] == "initial_normalized_v2_schema"

    # Re-running is idempotent and creates backup when requested
    second = migrate_database_file(db_path, backup_first=True)
    assert second["applied"] == []
    assert second["backup_path"] is not None
    assert Path(str(second["backup_path"])).is_file()


def test_migrate_rejects_future_schema_version(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "future.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA user_version = 99")
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="Unsupported Fusion schema version: 99"):
        migrate_database_file(db_path)
