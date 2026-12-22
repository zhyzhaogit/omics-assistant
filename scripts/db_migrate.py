#!/usr/bin/env python3
"""Inspect or apply transactional SQLite schema migrations for Omics Assistant."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from services.fusion_api.app.db.migrations import inspect_migration_status, migrate_database_file


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect or apply Fusion SQLite schema migrations.")
    parser.add_argument(
        "--db",
        default=os.environ.get("BIOMNI_FUSION_DB_PATH", ".runtime/db/fusion-dev.sqlite3"),
        help="Path to the Fusion SQLite database file.",
    )
    parser.add_argument("--apply", action="store_true", help="Apply pending migrations.")
    parser.add_argument(
        "--backup-first",
        action="store_true",
        help="Create a timestamped copy of the database file before applying migrations.",
    )
    args = parser.parse_args()
    db_path = Path(args.db)
    if args.apply:
        result = migrate_database_file(db_path, backup_first=args.backup_first)
    else:
        result = inspect_migration_status(db_path)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
