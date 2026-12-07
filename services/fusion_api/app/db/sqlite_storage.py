from __future__ import annotations

import sqlite3
import threading
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from services.fusion_api.app.db.auth_repo import AuthRepoMixin
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION, FusionStorage, _closing_connection
from services.fusion_api.app.db.governance_repo import GovernanceRepoMixin
from services.fusion_api.app.db.run_repo import RunRepoMixin
from services.fusion_api.app.db.schema import create_schema_v2, validate_schema_identity
from services.fusion_api.app.db.workspace_repo import WorkspaceRepoMixin


class SQLiteFusionStorage(
    WorkspaceRepoMixin,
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
            try:
                conn.execute("BEGIN IMMEDIATE")
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, FUSION_SCHEMA_VERSION):
                    raise RuntimeError(f"Unsupported Fusion schema version: {version}")
                validate_schema_identity(conn, version)
                if version == 0:
                    create_schema_v2(conn)
                    conn.execute(f"PRAGMA user_version = {FUSION_SCHEMA_VERSION}")
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
