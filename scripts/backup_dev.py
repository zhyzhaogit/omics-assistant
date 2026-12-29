#!/usr/bin/env python3
"""Back up the Omics Assistant development stack's persistent state.

Creates a timestamped backup under .runtime/backups/ containing:

- fusion-dev.sqlite3   copied with the SQLite online backup API (safe while
                       the dev stack is running)
- workspace.tar.gz     gzipped snapshot of .runtime/workspace
- <database>.inputs.tar.gz  optional private recovery inputs beside the database
- MANIFEST.txt         timestamp, commit, sizes, and SHA-256 checksums

Retention keeps the newest ``--keep-daily`` backups plus, for older ones, the
first backup of each ISO week up to ``--keep-weekly``. Keep backups private.

Usage:
    python3 scripts/backup_dev.py            # from the repository root
    python3 scripts/backup_dev.py --keep-daily 7 --keep-weekly 4
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
from datetime import datetime
from pathlib import Path

BACKUP_NAME_FORMAT = "%Y%m%dT%H%M%S"
SQLITE_LOCK_RETRY_SECONDS = 2
SQLITE_LOCK_RETRIES = 3


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_database_online(source: Path, destination: Path) -> None:
    """Copy a live SQLite database, retrying briefly if a write is in flight."""
    last_error: Exception | None = None
    for attempt in range(1, SQLITE_LOCK_RETRIES + 1):
        src: sqlite3.Connection | None = None
        dst: sqlite3.Connection | None = None
        try:
            src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
            dst = sqlite3.connect(destination)
            with dst:
                src.backup(dst)
            return
        except sqlite3.OperationalError as error:
            last_error = error
            destination.unlink(missing_ok=True)
            if attempt < SQLITE_LOCK_RETRIES:
                time.sleep(SQLITE_LOCK_RETRY_SECONDS)
        finally:
            if dst is not None:
                dst.close()
            if src is not None:
                src.close()
    raise RuntimeError(f"could not back up {source}: {last_error}") from last_error


def private_inputs_directory(database: Path, workspace: Path, backup_dir: Path) -> Path | None:
    inputs = database.with_name(database.name + ".inputs")
    workspace = workspace.resolve()
    backup_dir = backup_dir.resolve()
    if backup_dir.is_relative_to(workspace):
        raise ValueError("backups must be outside the workspace")
    resolved = inputs.resolve()
    if backup_dir.is_relative_to(resolved):
        raise ValueError("backups must be outside private inputs")
    try:
        mode = inputs.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(mode):
        raise ValueError(f"expected a private inputs directory: {inputs}")
    if resolved.is_relative_to(workspace) or workspace.is_relative_to(resolved):
        raise ValueError("private inputs and workspace must be separate")
    return inputs


def private_input_member(member: tarfile.TarInfo) -> tarfile.TarInfo:
    if not (member.isdir() or member.isfile()):
        raise ValueError("private inputs must contain only directories and regular files")
    member.mode = 0o700 if member.isdir() else 0o600
    return member


def create_backup(root: Path, backup_dir: Path, database: Path | None = None) -> Path:
    database = database or (root / ".runtime" / "db" / "fusion-dev.sqlite3")
    workspace = root / ".runtime" / "workspace"
    if not database.is_file():
        raise SystemExit(f"database not found: {database}")

    inputs = private_inputs_directory(database, workspace, backup_dir)

    stamp = datetime.now().strftime(BACKUP_NAME_FORMAT)
    target = backup_dir / stamp
    target.mkdir(mode=0o700, parents=True, exist_ok=False)

    db_copy = target / database.name
    copy_database_online(database, db_copy)

    workspace_archive = target / "workspace.tar.gz"
    with tarfile.open(workspace_archive, "w:gz") as tar:
        tar.add(workspace, arcname="workspace")

    input_lines = []
    if inputs is not None:
        archive = target / (inputs.name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(inputs, arcname=inputs.name, filter=private_input_member)
        input_lines = [f"inputs_archive: {archive.name}", f"inputs_sha256: {sha256_of(archive)}"]

    entries = sorted(path for path in target.iterdir() if path.is_file())
    for entry in entries:
        entry.chmod(0o600)
    commit = ""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pass

    lines = [
        f"backup_time: {datetime.now().isoformat(timespec='seconds')}",
        f"git_commit: {commit or '(unavailable)'}",
        f"database: {database.name}",
        f"database_sha256: {sha256_of(db_copy)}",
        f"workspace_sha256: {sha256_of(workspace_archive)}",
        *input_lines,
        "",
    ]
    lines += [f"{entry.name}: {entry.stat().st_size} bytes" for entry in entries]
    manifest = target / "MANIFEST.txt"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    manifest.chmod(0o600)
    return target


def list_backups(backup_dir: Path) -> list[Path]:
    return (
        sorted(
            (path for path in backup_dir.iterdir() if path.is_dir()),
            key=lambda path: path.name,
            reverse=True,
        )
        if backup_dir.is_dir()
        else []
    )


def prune_backups(backups: list[Path], keep_daily: int, keep_weekly: int) -> list[Path]:
    keep = set(backups[:keep_daily])
    weeks_seen: set[str] = set()
    weekly_kept = 0
    for candidate in backups[keep_daily:]:
        try:
            week = datetime.strptime(candidate.name, BACKUP_NAME_FORMAT).strftime("%G-W%V")
        except ValueError:
            continue
        if week not in weeks_seen and weekly_kept < keep_weekly:
            weeks_seen.add(week)
            weekly_kept += 1
            keep.add(candidate)
    return [path for path in backups if path not in keep]


def main() -> int:
    root = repo_root()
    default_db = os.environ.get("BIOMNI_FUSION_DB_PATH") or str(root / ".runtime" / "db" / "fusion-dev.sqlite3")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=Path(default_db), help="override source SQLite database path")
    parser.add_argument(
        "--backup-dir", type=Path, default=None, help="override backup destination (default: .runtime/backups)"
    )
    parser.add_argument("--keep-daily", type=int, default=7)
    parser.add_argument("--keep-weekly", type=int, default=4)
    parser.add_argument(
        "--dry-run", action="store_true", help="report planned backup and pruning without writing or deleting"
    )
    args = parser.parse_args()

    backup_dir = args.backup_dir or root / ".runtime" / "backups"
    database = args.db
    workspace = root / ".runtime" / "workspace"
    if not database.is_file():
        raise SystemExit(f"database not found: {database}")

    if args.dry_run:
        inputs = private_inputs_directory(database, workspace, backup_dir)
        stamp = datetime.now().strftime(BACKUP_NAME_FORMAT)
        print(f"would create backup: {backup_dir / stamp} (db={database}, workspace={workspace})")
        if inputs is not None:
            print(f"would archive private inputs: {inputs}")
        stale = prune_backups(list_backups(backup_dir), args.keep_daily, args.keep_weekly)
        for path in stale:
            print(f"would prune: {path}")
        return 0

    target = create_backup(root, backup_dir, database=database)
    total = sum(entry.stat().st_size for entry in target.iterdir())
    print(f"backup created: {target} ({total} bytes)")

    stale = prune_backups(list_backups(backup_dir), args.keep_daily, args.keep_weekly)
    for path in stale:
        shutil.rmtree(path)
        print(f"pruned: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
