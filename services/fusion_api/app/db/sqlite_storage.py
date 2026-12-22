from __future__ import annotations

import sqlite3
import threading
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from services.fusion_api.app.db.auth_repo import AuthRepoMixin
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION, FusionStorage, _closing_connection
from services.fusion_api.app.db.governance_repo import GovernanceRepoMixin
from services.fusion_api.app.db.migrations import apply_migrations_to_connection
from services.fusion_api.app.db.run_repo import RunRepoMixin
from services.fusion_api.app.db.schema import create_schema_v2
from services.fusion_api.app.db.workbench_repo import WorkbenchRepoMixin
from services.fusion_api.app.db.workspace_repo import WorkspaceRepoMixin


class SQLiteFusionStorage(
    WorkspaceRepoMixin,
    WorkbenchRepoMixin,
    RunRepoMixin,
    AuthRepoMixin,
    GovernanceRepoMixin,
    FusionStorage,
):
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._event_lock = threading.RLock()
        self._memory_conn: sqlite3.Connection | None = None
        if str(path) == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:")
            self._memory_conn.row_factory = sqlite3.Row
            self._memory_conn.execute("PRAGMA foreign_keys = ON")
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._init_db()
        except BaseException:
            if self._memory_conn is not None:
                self._memory_conn.close()
            raise

    def _connection_context(self) -> AbstractContextManager[sqlite3.Connection]:
        if self._memory_conn is not None:
            return nullcontext(self._memory_conn)
        return _closing_connection(self.path)

    def _init_db(self) -> None:
        with self._connection_context() as conn:
            apply_migrations_to_connection(
                conn,
                target_version=FUSION_SCHEMA_VERSION,
                initial_schema_fn=create_schema_v2,
            )
            if self._memory_conn is None:
                current_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                if str(current_mode).lower() != "wal":
                    conn.execute("PRAGMA journal_mode = WAL")
