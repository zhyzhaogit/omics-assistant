from __future__ import annotations

import sqlite3
import threading
from contextlib import ExitStack, contextmanager
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

from services.fusion_api.app.db.auth_repo import AuthRepoMixin
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION, FusionStorage, _closing_connection
from services.fusion_api.app.db.governance_repo import GovernanceRepoMixin
from services.fusion_api.app.db.migrations import apply_migrations_to_connection
from services.fusion_api.app.db.run_repo import RunRepoMixin
from services.fusion_api.app.db.schema import create_schema_v2
from services.fusion_api.app.db.workbench_repo import WorkbenchRepoMixin
from services.fusion_api.app.db.workspace_repo import WorkspaceRepoMixin

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager


class _locked_memory_connection:
    """Thread-safe context manager serializing access to a shared `:memory:` SQLite connection."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        lock: threading.RLock,
        depth_state: threading.local,
    ) -> None:
        self._conn = conn
        self._lock = lock
        self._depth_state = depth_state

    def __enter__(self) -> sqlite3.Connection:
        self._lock.acquire()
        self._depth_state.depth = getattr(self._depth_state, "depth", 0) + 1
        return self._conn

    def __exit__(self, exc_type: type | None, exc_val: BaseException | None, exc_tb: Any) -> None:
        depth = max(0, getattr(self._depth_state, "depth", 1) - 1)
        self._depth_state.depth = depth
        try:
            if depth == 0 and self._conn.in_transaction:
                if exc_type is None:
                    self._conn.commit()
                else:
                    self._conn.rollback()
        finally:
            self._lock.release()


class SQLiteFusionStorage(
    WorkspaceRepoMixin,
    WorkbenchRepoMixin,
    RunRepoMixin,
    AuthRepoMixin,
    GovernanceRepoMixin,
    FusionStorage,
):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._event_lock = threading.RLock()
        self._worker = threading.local()
        self._memory_lock = threading.RLock()
        self._memory_depth = threading.local()
        self._memory_conn: sqlite3.Connection | None = None
        if str(path) == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
            self._memory_conn.execute("PRAGMA foreign_keys = ON")
            self._memory_conn.execute("PRAGMA temp_store = MEMORY")
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._init_db()
        except BaseException:
            if self._memory_conn is not None:
                self._memory_conn.close()
            raise

    @cached_property
    def input_backup_root(self) -> Path:
        if self._memory_conn is not None:
            self._temporary_inputs = TemporaryDirectory(prefix="fusion-inputs-")
            return Path(self._temporary_inputs.name)
        return self.path.with_name(self.path.name + ".inputs").absolute()

    @contextmanager
    def worker_connection(self) -> Iterator[None]:
        """Scope lazy connection reuse to the current background worker thread."""
        if self._memory_conn is not None or hasattr(self._worker, "stack"):
            yield
            return

        with ExitStack() as stack:
            self._worker.stack = stack
            self._worker.conn = None
            self._worker.cancel_cursor = None
            try:
                yield
            finally:
                del self._worker.cancel_cursor
                del self._worker.conn
                del self._worker.stack

    def _connection_context(self) -> AbstractContextManager[sqlite3.Connection]:
        if self._memory_conn is not None:
            return _locked_memory_connection(self._memory_conn, self._memory_lock, self._memory_depth)
        if hasattr(self._worker, "stack"):
            if self._worker.conn is None:
                self._worker.conn = self._worker.stack.enter_context(_closing_connection(self.path))
            # SQLite's context manager commits or rolls back each operation. A nested
            # operation must never commit an enclosing transaction or reuse its BEGIN.
            if not self._worker.conn.in_transaction:
                return self._worker.conn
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
