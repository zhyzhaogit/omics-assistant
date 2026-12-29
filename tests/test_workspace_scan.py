import os
from pathlib import Path
from unittest.mock import Mock

from services.fusion_api.app.artifact_helpers import _reconcile_workspace_artifacts, _workspace_file_snapshot
from services.fusion_api.app.main_models import ChatSession, RunRecord


def test_snapshot_prunes_only_root_internal_trees(tmp_path, monkeypatch):
    session = ChatSession(id="session", workspace_path="session")
    workspace = tmp_path / session.id
    expected = {}
    for relative in (".notes", ".hidden/a/b.txt", "results/.cache/x", "results/.scratch/y", "results/.artifacts/z"):
        path = workspace / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"data")
        expected[relative] = {"size_bytes": 4, "mtime_ns": path.stat().st_mtime_ns}

    forbidden = set()
    for name in (".artifacts", ".scratch", ".cache"):
        directory = workspace / name
        (directory / "old-run").mkdir(parents=True)
        (directory / "old-run/output").write_bytes(b"old")
        forbidden.add(directory.stat().st_ino)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_bytes(b"external")
    forbidden.add(outside.stat().st_ino)
    (workspace / "external").symlink_to(outside)
    (workspace / "external-file").symlink_to(outside / "file")
    (workspace / "alias").symlink_to(workspace / ".notes")
    (workspace / "history").symlink_to(workspace / ".artifacts/old-run/output")
    (workspace / "loop").symlink_to(workspace)

    scandir = os.scandir

    def checked_scandir(path):
        info = os.fstat(path) if isinstance(path, int) else Path(path).stat()
        assert info.st_ino not in forbidden
        return scandir(path)

    monkeypatch.setattr(os, "scandir", checked_scandir)
    assert _workspace_file_snapshot(tmp_path, session) == expected


def test_reconciliation_ignores_new_archive_entries_between_scans(tmp_path):
    session = ChatSession(id="session", workspace_path="session")
    storage = Mock()
    storage.get_session.return_value = session
    storage.get_run.return_value = RunRecord(id="current-run", session_id=session.id)
    before = _workspace_file_snapshot(tmp_path, session)
    archived = tmp_path / session.id / ".artifacts/previous-run/digest/result.csv"
    archived.parent.mkdir(parents=True)
    archived.write_bytes(b"old")
    _reconcile_workspace_artifacts(storage, session, tmp_path, before, run_id="current-run")
    storage.add_file.assert_not_called()
    storage.append_next_event.assert_not_called()
