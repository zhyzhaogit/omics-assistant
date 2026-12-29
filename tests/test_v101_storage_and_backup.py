from __future__ import annotations

import hashlib
import sqlite3
import stat
import sys
import tarfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from scripts import backup_dev
from services.fusion_api.app.main_models import ChatSession, UserSessionRecord
from services.fusion_api.app.storage import SQLiteFusionStorage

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
    mem_store = SQLiteFusionStorage(":memory:")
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


@pytest.mark.parametrize("with_inputs", [False, True])
def test_backup_dev_restores_private_inputs_beside_database(tmp_path: Path, with_inputs: bool) -> None:
    database = tmp_path / "custom.db"
    workspace = tmp_path / ".runtime" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "result").write_bytes(b"public result")
    inputs = tmp_path / "custom.db.inputs"
    if with_inputs:
        (inputs / "session").mkdir(parents=True)
        (inputs / "session" / "payload").write_bytes(b"private\x00data")
        (inputs / "empty").write_bytes(b"")

    with closing(sqlite3.connect(database)) as source:
        source.execute("PRAGMA journal_mode=WAL")
        source.execute("CREATE TABLE sample AS SELECT 42 AS value")
        source.commit()
        target = backup_dev.create_backup(tmp_path, tmp_path / "backups", database)

    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in target.iterdir())
    manifest = dict(line.split(": ", 1) for line in (target / "MANIFEST.txt").read_text().splitlines() if line)
    files = {"database": database.name, "workspace": "workspace.tar.gz"}
    if with_inputs:
        files["inputs"] = "custom.db.inputs.tar.gz"
        assert manifest["inputs_archive"] == files["inputs"]
    else:
        assert "inputs_sha256" not in manifest
        assert "inputs_archive" not in manifest
    assert {p.name for p in target.iterdir()} == {*files.values(), "MANIFEST.txt"}
    for key, name in files.items():
        assert manifest[f"{key}_sha256"] == hashlib.sha256((target / name).read_bytes()).hexdigest()

    with closing(sqlite3.connect(target / database.name)) as restored_db:
        assert restored_db.execute("SELECT value FROM sample").fetchone() == (42,)
    with tarfile.open(target / files["workspace"]) as archive:
        assert archive.getnames() == ["workspace", "workspace/result"]
        assert archive.extractfile("workspace/result").read() == b"public result"
    if with_inputs:
        restored = tmp_path / "restored"
        with tarfile.open(target / files["inputs"]) as archive:
            assert all(member.mode == (0o700 if member.isdir() else 0o600) for member in archive)
            archive.extractall(restored, filter="data")
        assert {p.relative_to(restored): p.read_bytes() for p in restored.rglob("*") if p.is_file()} == {
            p.relative_to(tmp_path): p.read_bytes() for p in inputs.rglob("*") if p.is_file()
        }


def test_backup_dev_rejects_public_destination_and_linked_inputs(tmp_path: Path) -> None:
    database = tmp_path / "test.db"
    database.touch()
    workspace = tmp_path / ".runtime" / "workspace"
    workspace.mkdir(parents=True)
    with pytest.raises(ValueError, match="outside the workspace"):
        backup_dev.create_backup(tmp_path, workspace / "backups", database)
    (tmp_path / "test.db.inputs").symlink_to(workspace, target_is_directory=True)
    with pytest.raises(ValueError, match="private inputs directory"):
        backup_dev.create_backup(tmp_path, tmp_path / "backups", database)
    assert not (workspace / "backups").exists()
    assert not (tmp_path / "backups").exists()


def test_backup_dev_dry_run_performs_zero_writes_and_closes_connections_on_error(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    db_path = tmp_path / "fusion-dev.sqlite3"
    SQLiteFusionStorage(str(db_path))
    backup_dir = tmp_path / "backups"
    inputs = tmp_path / "fusion-dev.sqlite3.inputs"
    inputs.mkdir()
    (inputs / "payload").write_bytes(b"synthetic")
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}

    monkeypatch.setattr(backup_dev, "repo_root", lambda: tmp_path)
    args = ["backup_dev.py", "--db", str(db_path), "--backup-dir", str(backup_dir), "--dry-run"]
    monkeypatch.setattr(sys, "argv", args)
    assert backup_dev.main() == 0
    output = capsys.readouterr().out
    assert "would create backup:" in output
    assert str(inputs) in output
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before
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
