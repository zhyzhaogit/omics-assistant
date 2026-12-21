from __future__ import annotations

import fcntl
import os
import sqlite3
import stat
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException

if TYPE_CHECKING:
    from collections.abc import Iterator

_DATABASE_NAME = "stop-proofs.sqlite3"
_LOCK_NAME = ".owner.lock"


class StopProofStore:
    """Durable, exact-run termination evidence owned by one executor process."""

    def __init__(self, state_root: Path) -> None:
        self.state_root = Path(state_root)
        self.database_path = self.state_root / _DATABASE_NAME
        self.incarnation = str(uuid.uuid4())
        self._mutex = threading.RLock()
        self._lock_fd: int | None = None
        self._closed = False

        self._prepare_state_root()
        try:
            self._lock_fd = self._open_owner_lock()
            self._prepare_database_file()
            self._initialize_schema()
        except BaseException:
            self.close()
            raise

    def _prepare_state_root(self) -> None:
        try:
            root_stat = self.state_root.lstat()
        except FileNotFoundError:
            try:
                self.state_root.mkdir(mode=0o700, parents=True)
                self.state_root.chmod(0o700)
                root_stat = self.state_root.lstat()
            except FileExistsError:
                root_stat = self.state_root.lstat()

        if stat.S_ISLNK(root_stat.st_mode):
            raise ValueError("Executor state root must not be a symlink")
        if not stat.S_ISDIR(root_stat.st_mode):
            raise ValueError("Executor state root must be a directory")
        self._validate_private_owner(root_stat, "Executor state root", 0o700)

    @staticmethod
    def _validate_private_owner(file_stat: os.stat_result, label: str, expected_mode: int) -> None:
        if file_stat.st_uid != os.geteuid():
            raise PermissionError(f"{label} must be owned by the executor user")
        if stat.S_IMODE(file_stat.st_mode) != expected_mode:
            raise PermissionError(f"{label} permissions must be {expected_mode:#o}")

    def _open_owner_lock(self) -> int:
        path = self.state_root / _LOCK_NAME
        flags = os.O_RDWR | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
        created = False
        try:
            fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
        except FileExistsError:
            try:
                fd = os.open(path, flags)
            except OSError as exc:
                raise ValueError("Executor owner lock must be a regular file, not a symlink") from exc

        try:
            if created:
                os.fchmod(fd, 0o600)
            lock_stat = os.fstat(fd)
            if not stat.S_ISREG(lock_stat.st_mode):
                raise ValueError("Executor owner lock must be a regular file")
            self._validate_private_owner(lock_stat, "Executor owner lock", 0o600)
            os.set_inheritable(fd, False)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Executor stop proof store is already owned") from exc
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _prepare_database_file(self) -> None:
        flags = os.O_RDWR | os.O_CLOEXEC | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.database_path, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            try:
                fd = os.open(self.database_path, flags)
            except OSError as exc:
                raise ValueError("Executor stop proof database must not be a symlink") from exc
            created = False
        else:
            created = True

        try:
            if created:
                os.fchmod(fd, 0o600)
            database_stat = os.fstat(fd)
            if not stat.S_ISREG(database_stat.st_mode):
                raise ValueError("Executor stop proof database must be a regular file")
            self._validate_private_owner(database_stat, "Executor stop proof database", 0o600)
        finally:
            os.close(fd)

    def _connect(self) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError("Executor stop proof store is closed")
        connection = sqlite3.connect(self.database_path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA synchronous = FULL")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @contextmanager
    def _transaction(self, *, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def _initialize_schema(self) -> None:
        with self._mutex, self._transaction() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS stop_proofs (
                    run_id TEXT NOT NULL,
                    target TEXT NOT NULL,
                    incarnation TEXT NOT NULL,
                    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
                    terminated INTEGER NOT NULL DEFAULT 0 CHECK (terminated IN (0, 1)),
                    namespace_reset INTEGER NOT NULL DEFAULT 0 CHECK (namespace_reset IN (0, 1)),
                    quiescent INTEGER NOT NULL DEFAULT 0 CHECK (quiescent IN (0, 1)),
                    PRIMARY KEY (run_id, target)
                )
                """
            )

    @staticmethod
    def _validate_run_id(run_id: str | None) -> bool:
        if run_id is None:
            return False
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be a non-empty string or None")
        return True

    @staticmethod
    def _validate_target(target: str) -> None:
        if target in {"local", "fence"}:
            return
        if target.startswith("session:") and target != "session:":
            return
        if target.startswith("remote:") and target != "remote:":
            return
        raise ValueError("target must be 'local', 'fence', 'session:<key>', or 'remote:<url>'")

    def _check_admission_in_transaction(self, connection: sqlite3.Connection, run_id: str) -> None:
        rows = connection.execute(
            "SELECT incarnation, cancel_requested, terminated FROM stop_proofs WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        if any(bool(row["cancel_requested"]) or bool(row["terminated"]) for row in rows):
            raise HTTPException(status_code=409, detail=f"Run {run_id!r} was cancelled or terminated")
        if any(row["incarnation"] != self.incarnation for row in rows):
            raise HTTPException(
                status_code=409,
                detail=f"Run {run_id!r} belongs to a previous executor incarnation",
            )

    def check_admission(self, run_id: str | None) -> None:
        if not self._validate_run_id(run_id):
            return
        with self._mutex, self._transaction() as connection:
            self._check_admission_in_transaction(connection, run_id)

    def admit(self, run_id: str | None, target: str, *, namespace_reset: bool = False) -> None:
        if not self._validate_run_id(run_id):
            return
        self._validate_target(target)
        with self._mutex, self._transaction() as connection:
            self._check_admission_in_transaction(connection, run_id)
            connection.execute(
                """
                INSERT INTO stop_proofs (
                    run_id, target, incarnation, cancel_requested, terminated,
                    namespace_reset, quiescent
                ) VALUES (?, ?, ?, 0, 0, ?, 0)
                ON CONFLICT(run_id, target) DO UPDATE SET
                    namespace_reset = excluded.namespace_reset,
                    quiescent = 0
                """,
                (run_id, target, self.incarnation, int(namespace_reset)),
            )

    def request_cancel(self, run_id: str | None) -> bool:
        if not self._validate_run_id(run_id):
            return False
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                "UPDATE stop_proofs SET cancel_requested = 1 WHERE run_id = ?",
                (run_id,),
            )
            return cursor.rowcount > 0

    def fence_unadmitted(self, run_id: str | None) -> bool:
        """Write a durable fence tombstone only when no target was ever admitted for run_id."""
        if not self._validate_run_id(run_id):
            return False
        with self._mutex, self._transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM stop_proofs WHERE run_id = ? LIMIT 1",
                (run_id,),
            ).fetchone()
            if existing is not None:
                return False
            connection.execute(
                """
                INSERT INTO stop_proofs (
                    run_id, target, incarnation, cancel_requested, terminated,
                    namespace_reset, quiescent
                ) VALUES (?, 'fence', ?, 1, 1, 0, 1)
                """,
                (run_id, self.incarnation),
            )
            return True

    def targets(self, run_id: str | None) -> dict[str, dict[str, str | bool]]:
        if not self._validate_run_id(run_id):
            return {}
        with self._mutex, self._transaction(immediate=False) as connection:
            rows = connection.execute(
                """
                SELECT target, incarnation, cancel_requested, terminated,
                       namespace_reset, quiescent
                FROM stop_proofs
                WHERE run_id = ?
                ORDER BY target
                """,
                (run_id,),
            ).fetchall()
        return {
            row["target"]: {
                "incarnation": row["incarnation"],
                "cancel_requested": bool(row["cancel_requested"]),
                "terminated": bool(row["terminated"]),
                "namespace_reset": bool(row["namespace_reset"]),
                "quiescent": bool(row["quiescent"]),
            }
            for row in rows
        }

    def confirm(self, run_id: str | None, target: str, *, namespace_reset: bool = False) -> bool:
        if not self._validate_run_id(run_id):
            return False
        self._validate_target(target)
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE stop_proofs
                SET cancel_requested = 1,
                    terminated = 1,
                    namespace_reset = MAX(namespace_reset, ?),
                    quiescent = 1
                WHERE run_id = ? AND target = ?
                """,
                (int(namespace_reset), run_id, target),
            )
            return cursor.rowcount > 0

    def finish_local(self, run_id: str | None) -> bool:
        if not self._validate_run_id(run_id):
            return False
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE stop_proofs
                SET quiescent = 1
                WHERE run_id = ? AND target = 'local' AND incarnation = ?
                """,
                (run_id, self.incarnation),
            )
            return cursor.rowcount > 0

    def quiesce_target(self, target: str) -> int:
        """Record verified physical shutdown without creating a run tombstone."""
        self._validate_target(target)
        if target.startswith("remote:"):
            return 0
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE stop_proofs
                SET quiescent = 1
                WHERE target = ? AND incarnation = ?
                """,
                (target, self.incarnation),
            )
            return cursor.rowcount

    def confirm_quiescent(self, run_id: str | None) -> int:
        """Promote already-quiescent physical targets after cancellation intent."""
        if not self._validate_run_id(run_id):
            return 0
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE stop_proofs
                SET terminated = 1
                WHERE run_id = ?
                  AND cancel_requested = 1
                  AND quiescent = 1
                  AND target NOT LIKE 'remote:%'
                """,
                (run_id,),
            )
            return cursor.rowcount

    def confirm_shutdown(self) -> int:
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE stop_proofs
                SET cancel_requested = 1, terminated = 1, quiescent = 1
                WHERE incarnation = ? AND target NOT LIKE 'remote:%'
                """,
                (self.incarnation,),
            )
            return cursor.rowcount

    def prune_terminated(self, keep_latest: int = 2048) -> int:
        """Delete only oldest terminated+quiescent rows beyond keep_latest."""
        keep = max(0, int(keep_latest))
        with self._mutex, self._transaction() as connection:
            cursor = connection.execute(
                """
                DELETE FROM stop_proofs
                WHERE terminated = 1
                  AND quiescent = 1
                  AND rowid NOT IN (
                      SELECT rowid
                      FROM stop_proofs
                      WHERE terminated = 1 AND quiescent = 1
                      ORDER BY rowid DESC
                      LIMIT ?
                  )
                """,
                (keep,),
            )
            return cursor.rowcount

    def close(self) -> None:
        with self._mutex:
            if self._closed:
                return
            self._closed = True
            if self._lock_fd is not None:
                try:
                    fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
                finally:
                    os.close(self._lock_fd)
                    self._lock_fd = None
