from __future__ import annotations

import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from scripts import backup_dev
from services.fusion_api.app.main_models import ChatSession, UserSessionRecord
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage

if TYPE_CHECKING:
    from pathlib import Path


def _seed_governance(storage, session_id: str) -> None:
    storage.save_session(ChatSession(id=session_id))
    storage.save_research_contract(session_id, {"project_id": "proj-1", "modality": "bulk_rna_seq"})
    storage.save_dataset_manifest(session_id, {"dataset_id": f"ds-{session_id}"})
    storage.save_validation_results(session_id, [{"check_name": "ok", "passed": True}])
    storage.save_claim(session_id, {"claim_id": f"cl-{session_id}", "statement": "s"})
    storage.save_evidences(session_id, [{"evidence_id": f"ev-{session_id}"}])
    storage.save_research_brief(session_id, {"brief_id": f"br-{session_id}"})
    storage.save_critic_review(session_id, {"review_id": f"cr-{session_id}"})
    storage.save_signoff(session_id, {"signoff_id": f"sg-{session_id}", "signer_name": "PI"})
    storage.save_scientific_memory({"memory_id": f"mem-{session_id}", "session_id": session_id, "statement": "m"})


def test_delete_session_clears_all_nine_governance_tables_in_sqlite_and_memory(tmp_path: Path) -> None:
    # SQLite
    db_path = tmp_path / "fusion.db"
    sqlite_store = SQLiteFusionStorage(str(db_path))
    _seed_governance(sqlite_store, "sess-gov")
    assert sqlite_store.delete_session("sess-gov") is True

    with sqlite3.connect(str(db_path)) as conn:
        for table in (
            "research_contracts",
            "dataset_manifests",
            "validation_results",
            "claims",
            "evidences",
            "research_briefs",
            "critic_reviews",
            "scientist_signoffs",
            "scientific_memories",
        ):
            count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE session_id = ?", ("sess-gov",)).fetchone()[0]
            assert count == 0, table

    # Memory
    mem_store = MemoryFusionStorage()
    _seed_governance(mem_store, "sess-gov")
    assert mem_store.delete_session("sess-gov") is True
    assert mem_store.get_research_contract("sess-gov") is None
    assert mem_store.get_dataset_manifest("sess-gov") is None
    assert mem_store.get_validation_results("sess-gov") == []
    assert mem_store.get_claims("sess-gov") == []
    assert mem_store.get_evidences("sess-gov") == []
    assert mem_store.get_research_brief("sess-gov") is None
    assert mem_store.get_critic_review("sess-gov") is None
    assert mem_store.get_signoff("sess-gov") is None
    assert mem_store.get_scientific_memory("mem-sess-gov") is None


def test_sqlite_enables_wal_pragmas_and_throttles_last_seen_at_writes(tmp_path: Path) -> None:
    db_path = tmp_path / "wal.db"
    storage = SQLiteFusionStorage(str(db_path))

    with storage._connection_context() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 30000

    now = datetime.now(UTC)
    recent_seen = (now - timedelta(seconds=10)).isoformat()
    storage.save_user_session(
        UserSessionRecord(
            id="us-recent",
            user_id="user-local-dev",
            csrf_token_hash="hash",
            created_at=recent_seen,
            last_seen_at=recent_seen,
            expires_at=(now + timedelta(days=1)).isoformat(),
        )
    )
    fetched = storage.get_user_session("us-recent")
    assert fetched is not None
    assert fetched.last_seen_at == recent_seen

    stale_seen = (now - timedelta(seconds=120)).isoformat()
    storage.save_user_session(
        UserSessionRecord(
            id="us-stale",
            user_id="user-local-dev",
            csrf_token_hash="hash",
            created_at=stale_seen,
            last_seen_at=stale_seen,
            expires_at=(now + timedelta(days=1)).isoformat(),
        )
    )
    fetched_stale = storage.get_user_session("us-stale")
    assert fetched_stale is not None
    assert fetched_stale.last_seen_at != stale_seen


def test_backup_dev_dry_run_performs_zero_writes_and_closes_connections_on_error(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "fusion-dev.sqlite3"
    SQLiteFusionStorage(str(db_path))
    backup_dir = tmp_path / "backups"

    result = subprocess.run(
        [
            sys.executable,
            "scripts/backup_dev.py",
            "--db",
            str(db_path),
            "--backup-dir",
            str(backup_dir),
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "would create backup:" in result.stdout
    assert not backup_dir.exists()

    # Verify connections are closed even when src.backup raises OperationalError
    closed: list[str] = []
    src_mock = Mock()
    src_mock.backup.side_effect = sqlite3.OperationalError("database is locked")
    src_mock.close.side_effect = lambda: closed.append("src")

    dst_mock = Mock()
    dst_mock.__enter__ = Mock(return_value=dst_mock)
    dst_mock.__exit__ = Mock(return_value=False)
    dst_mock.close.side_effect = lambda: closed.append("dst")

    def fake_connect(arg, **_kwargs):
        return src_mock if str(arg).startswith("file:") else dst_mock

    monkeypatch.setattr(backup_dev.sqlite3, "connect", fake_connect)
    monkeypatch.setattr(backup_dev.time, "sleep", lambda _s: None)
    dest = tmp_path / "out.sqlite3"
    with pytest.raises(RuntimeError, match="could not back up"):
        backup_dev.copy_database_online(db_path, dest)
    assert closed.count("src") == backup_dev.SQLITE_LOCK_RETRIES
    assert closed.count("dst") == backup_dev.SQLITE_LOCK_RETRIES
