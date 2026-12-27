"""Transactional SQLite schema migration runner for Fusion API.

Uses SQLite's native ``PRAGMA user_version`` as the authoritative schema
version and records each applied migration step in ``schema_migrations`` for
operator auditability. Future schema changes append a new ``Migration`` step
to ``MIGRATIONS`` and increment ``FUSION_SCHEMA_VERSION``.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db.schema import (
    apply_schema_v3,
    apply_schema_v4,
    apply_schema_v5,
    apply_schema_v6,
    apply_schema_v7,
    create_schema_v2,
    validate_schema_identity,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@dataclass(frozen=True)
class Migration:
    from_version: int
    to_version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )
        """
    )


def _apply_v2_initial(conn: sqlite3.Connection) -> None:
    create_schema_v2(conn)


# Ordered migration chain. Future schema bumps (e.g. 3 -> 4) append here.
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        from_version=0,
        to_version=2,
        name="initial_normalized_v2_schema",
        apply=_apply_v2_initial,
    ),
    Migration(
        from_version=2,
        to_version=3,
        name="v3_replay_revocation_and_indexes",
        apply=apply_schema_v3,
    ),
    Migration(
        from_version=3,
        to_version=4,
        name="v4_plan_approval_metadata",
        apply=apply_schema_v4,
    ),
    Migration(
        from_version=4,
        to_version=5,
        name="v5_step2_workbench_features",
        apply=apply_schema_v5,
    ),
    Migration(
        from_version=5,
        to_version=6,
        name="v6_run_durability_heartbeat_and_checkpoints",
        apply=apply_schema_v6,
    ),
    Migration(
        from_version=6,
        to_version=7,
        name="v7_message_run_ownership",
        apply=apply_schema_v7,
    ),
)


def inspect_migration_status(db_path: Path) -> dict[str, object]:
    if not db_path.exists():
        return {
            "exists": False,
            "current_version": 0,
            "target_version": FUSION_SCHEMA_VERSION,
            "pending": [m.name for m in MIGRATIONS],
            "applied": [],
        }
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        has_table = (
            conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'").fetchone()
            is not None
        )
        applied = (
            [
                {
                    "version": int(row["version"]),
                    "name": str(row["name"]),
                    "applied_at": str(row["applied_at"]),
                }
                for row in conn.execute(
                    "SELECT version, name, applied_at FROM schema_migrations ORDER BY version ASC"
                ).fetchall()
            ]
            if has_table
            else []
        )
        pending = _plan_migrations(current_version, FUSION_SCHEMA_VERSION)
        return {
            "exists": True,
            "current_version": current_version,
            "target_version": FUSION_SCHEMA_VERSION,
            "pending": [m.name for m in pending],
            "applied": applied,
        }
    finally:
        conn.close()


def _plan_migrations(current_version: int, target_version: int) -> list[Migration]:
    if current_version == target_version:
        return []
    if current_version > target_version:
        raise RuntimeError(f"Unsupported Fusion schema version: {current_version}")
    planned: list[Migration] = []
    cursor = current_version
    by_from = {m.from_version: m for m in MIGRATIONS}
    while cursor < target_version:
        step = by_from.get(cursor)
        if step is None:
            raise RuntimeError(f"Unsupported Fusion schema version: {current_version}")
        planned.append(step)
        cursor = step.to_version
    return planned


def apply_migrations_to_connection(
    conn: sqlite3.Connection,
    *,
    target_version: int = FUSION_SCHEMA_VERSION,
    initial_schema_fn: Callable[[sqlite3.Connection], None] | None = None,
) -> list[str]:
    """Run all pending migrations atomically inside an exclusive transaction."""
    applied_names: list[str] = []
    try:
        conn.execute("BEGIN IMMEDIATE")
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        planned = _plan_migrations(current_version, target_version)
        validate_schema_identity(conn, current_version)
        if planned:
            for step in planned:
                if step.from_version == 0 and initial_schema_fn is not None:
                    initial_schema_fn(conn)
                else:
                    step.apply(conn)
                _ensure_migrations_table(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (step.to_version, step.name, _utc_now()),
                )
                conn.execute(f"PRAGMA user_version = {step.to_version}")
                applied_names.append(step.name)
        conn.commit()
        return applied_names
    except BaseException:
        conn.rollback()
        raise


def migrate_database_file(
    db_path: Path,
    *,
    backup_first: bool = False,
    target_version: int = FUSION_SCHEMA_VERSION,
) -> dict[str, object]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    if backup_first and db_path.exists():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_path = db_path.with_name(f"{db_path.name}.bak-{stamp}")
        src = sqlite3.connect(str(db_path), timeout=30.0)
        dst = sqlite3.connect(str(backup_path))
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        applied = apply_migrations_to_connection(conn, target_version=target_version)
        final_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        return {
            "db_path": str(db_path),
            "backup_path": str(backup_path) if backup_path else None,
            "applied": applied,
            "version": final_version,
        }
    finally:
        conn.close()
