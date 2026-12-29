from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING, Any

from services.fusion_api.app.db.base import (
    OWNED_SESSION_EVENTS_SQL,
    _canonical_run_snapshot,
    _check_session_snapshot,
    _event_record_from_row,
    _plan_approval_from_row,
    _run_record_from_row,
    _user_id_from_scope,
    _validate_run_snapshot_write,
)
from services.fusion_api.app.file_publication import overlaps_project_drive
from services.fusion_api.app.main_models import (
    AuthenticatedUser,
    ChatSession,
    EventRecord,
    PlanApprovalRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    UserScope,
    _now,
)

if TYPE_CHECKING:
    from pathlib import Path


def _check_workspace_available(conn: sqlite3.Connection, root: Path, session_id: str, path: str) -> None:
    """Reserve overlapping physical workspaces in the same transaction as run creation."""
    workspace = (root / (path or session_id)).resolve()
    if overlaps_project_drive(workspace.relative_to(root)):
        raise ValueError("Run workspace overlaps a project drive.")
    # Recovery only covers the writer's own registrations.
    reserved = conn.execute(
        """
        SELECT s.id, s.workspace_path FROM sessions s
        WHERE s.id != ? AND (
            EXISTS (SELECT 1 FROM files f WHERE f.session_id = s.id)
            OR EXISTS (SELECT 1 FROM runs r WHERE r.session_id = s.id
                       AND r.status IN ('queued', 'running', 'awaiting_approval'))
        )
        """,
        (session_id,),
    )
    for other in reserved:
        occupied = (root / (other["workspace_path"] or other["id"])).resolve()
        if workspace.is_relative_to(occupied) or occupied.is_relative_to(workspace):
            raise ValueError("Another session has files or an active run in an overlapping workspace.")


class RunRepoMixin:
    def create_run(
        self,
        run: RunRecord,
        *,
        expected_session: ChatSession | None = None,
        expected_inputs: tuple[StoredFile, ...] = (),
        workspace_root: Path | None = None,
    ) -> None:
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            session = conn.execute(
                "SELECT owner_user_id, workspace_path FROM sessions WHERE id = ?", (run.session_id,)
            ).fetchone()
            if session is None:
                raise ValueError("session does not exist")
            if expected_session is not None:
                _check_session_snapshot(conn, run.session_id, expected_session)
            if workspace_root is not None:
                _check_workspace_available(conn, workspace_root, run.session_id, session["workspace_path"])
            if expected_inputs:
                # A replacement can retain the file ID and size while changing
                # the bytes after design confirmation, before run reservation.
                registrations = {
                    tuple(row)
                    for row in conn.execute(
                        "SELECT id, path, size_bytes, COALESCE(sha256, ''), created_at FROM files "
                        "WHERE session_id = ? AND owner_user_id = ?",
                        (run.session_id, session["owner_user_id"]),
                    )
                }
                if any(
                    (item.id, item.path, item.size_bytes, item.sha256, item.created_at) not in registrations
                    for item in expected_inputs
                ):
                    raise ValueError("Run inputs changed. Refresh and select the files again.")
            run.owner_user_id = session["owner_user_id"]
            heartbeat_at = run.heartbeat_at or run.started_at
            run.heartbeat_at = heartbeat_at
            inserted = conn.execute(
                """
                INSERT INTO runs(
                    id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                    worker_instance_id, heartbeat_at, checkpoint_json
                )
                SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                WHERE NOT EXISTS (
                    SELECT 1 FROM runs WHERE session_id = ? AND status IN ('queued', 'running', 'awaiting_approval')
                )
                """,
                (
                    run.id,
                    run.session_id,
                    run.owner_user_id,
                    run.status,
                    run.started_at,
                    run.ended_at,
                    run.error_summary,
                    json.dumps(run.metadata, ensure_ascii=False),
                    run.worker_instance_id,
                    heartbeat_at,
                    run.checkpoint_json,
                    run.session_id,
                ),
            )
            if inserted.rowcount != 1:
                raise ValueError("session already has an active run")
            self._touch(conn, run.session_id)

    def update_run_status(self, session_id: str, run_id: str, *, status: str) -> RunRecord | None:
        if status not in {"running", "awaiting_approval"}:
            raise ValueError(f"unsupported active run status transition: {status}")
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE runs
                    SET status = ?
                    WHERE id = ? AND session_id = ? AND status IN ('running', 'awaiting_approval')
                    """,
                    (status, run_id, session_id),
                )
                if result.rowcount != 1:
                    return None
                self._touch(conn, session_id)
                row = conn.execute(
                    """
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                           worker_instance_id, heartbeat_at, checkpoint_json
                    FROM runs
                    WHERE session_id = ? AND id = ?
                    """,
                    (session_id, run_id),
                ).fetchone()
                return _run_record_from_row(row) if row is not None else None

    def complete_run(
        self,
        session_id: str,
        run_id: str,
        *,
        status: str,
        error_summary: str | None = None,
        terminal_events: tuple[EventRecord, ...] = (),
        assistant_message: StoredMessage | None = None,
    ) -> None:
        ended_at = _now()
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            if self._pending_cancel(conn, session_id, run_id):
                return
            result = conn.execute(
                """
                UPDATE runs
                SET status = ?, ended_at = ?, error_summary = ?, checkpoint_json = NULL
                WHERE id = ? AND session_id = ? AND status IN ('running', 'awaiting_approval', 'queued')
                """,
                (status, ended_at, error_summary, run_id, session_id),
            )
            if result.rowcount != 1:
                existing = conn.execute(
                    "SELECT 1 FROM runs WHERE id = ? AND session_id = ?", (run_id, session_id)
                ).fetchone()
                if existing is None:
                    raise ValueError("run does not belong to session")
                return
            if assistant_message is not None:
                conn.execute(
                    "INSERT INTO messages(session_id, role, content, created_at, run_id) VALUES (?, ?, ?, ?, ?)",
                    (
                        session_id,
                        assistant_message.role,
                        assistant_message.content,
                        assistant_message.created_at,
                        run_id,
                    ),
                )
            for event in terminal_events:
                if event.run_id != run_id or event.session_id != session_id:
                    raise ValueError("terminal event does not belong to completed run")
                self._insert_event(conn, event, assign_sequence=True)
            self._touch(conn, session_id)

    def cancel_run(
        self,
        session_id: str,
        run_id: str,
        *,
        error_summary: str | None = None,
        terminal_events: tuple[EventRecord, ...] = (),
    ) -> RunRecord | None:
        ended_at = _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE runs
                    SET status = 'cancelled', ended_at = ?, error_summary = ?, checkpoint_json = NULL
                    WHERE id = ? AND session_id = ? AND status IN ('running', 'awaiting_approval', 'queued')
                    """,
                    (ended_at, error_summary, run_id, session_id),
                )
                if result.rowcount != 1:
                    return None
                conn.execute(
                    """
                    UPDATE plan_approvals
                    SET status = 'cancelled', reason = ?, updated_at = ?, decided_at = ?
                    WHERE session_id = ? AND run_id = ? AND status = 'pending'
                    """,
                    (error_summary, ended_at, ended_at, session_id, run_id),
                )
                for event in terminal_events:
                    if event.run_id != run_id or event.session_id != session_id:
                        raise ValueError("terminal event does not belong to cancelled run")
                    self._insert_event(conn, event, assign_sequence=True)
                self._touch(conn, session_id)
                row = conn.execute(
                    """
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                           worker_instance_id, heartbeat_at, checkpoint_json
                    FROM runs
                    WHERE session_id = ? AND id = ?
                    """,
                    (session_id, run_id),
                ).fetchone()
                return _run_record_from_row(row) if row is not None else None

    def append_event(self, event: EventRecord) -> None:
        self._write_event(event, assign_sequence=False)

    def append_next_event(self, event: EventRecord) -> EventRecord:
        self._write_event(event, assign_sequence=True)
        return event

    def _write_event(self, event: EventRecord, *, assign_sequence: bool) -> None:
        with self._event_lock, self._connection_context() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            self._insert_event(conn, event, assign_sequence=assign_sequence)
            self._touch(conn, event.session_id)

    @staticmethod
    def _insert_event(conn: sqlite3.Connection, event: EventRecord, *, assign_sequence: bool) -> None:
        run = conn.execute("SELECT session_id, owner_user_id FROM runs WHERE id = ?", (event.run_id,)).fetchone()
        if run is None:
            raise ValueError("run does not exist")
        if run["session_id"] != event.session_id:
            raise ValueError("event session does not match run")
        event.owner_user_id = run["owner_user_id"]
        expected = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM events WHERE run_id = ?",
            (event.run_id,),
        ).fetchone()[0]
        if assign_sequence:
            event.sequence = expected
        if event.sequence != expected:
            raise ValueError(f"event sequence must be {expected}")
        try:
            conn.execute(
                """
                INSERT INTO events(event_id, run_id, session_id, owner_user_id, sequence, type, payload, error_summary, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.run_id,
                    event.session_id,
                    event.owner_user_id,
                    event.sequence,
                    event.type,
                    json.dumps(event.payload, ensure_ascii=False),
                    event.error_summary,
                    json.dumps(event.metadata, ensure_ascii=False),
                    event.created_at,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("event_id or sequence already exists") from exc

    def list_runs(self, session_id: str) -> list[RunRecord]:
        with self._connection_context() as conn:
            return [
                _run_record_from_row(row)
                for row in conn.execute(
                    """
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                           worker_instance_id, heartbeat_at, checkpoint_json
                    FROM runs
                    WHERE session_id = ?
                    ORDER BY started_at, id
                    """,
                    (session_id,),
                )
            ]

    def list_active_runs(
        self,
        *,
        statuses: tuple[str, ...] = ("running", "awaiting_approval", "queued"),
        session_id: str | None = None,
    ) -> list[RunRecord]:
        if not statuses:
            return []
        placeholders = ",".join("?" for _ in statuses)
        session_filter = "AND session_id = ?" if session_id is not None else ""
        params = (*statuses, session_id) if session_id is not None else statuses
        with self._connection_context() as conn:
            return [
                _run_record_from_row(row)
                for row in conn.execute(
                    f"""
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                           worker_instance_id, heartbeat_at, checkpoint_json
                    FROM runs
                    WHERE status IN ({placeholders}) {session_filter}
                    ORDER BY started_at ASC, id ASC
                    """,
                    params,
                )
            ]

    def touch_run_heartbeat(
        self,
        session_id: str,
        run_id: str,
        *,
        worker_instance_id: str | None = None,
        heartbeat_at: str | None = None,
    ) -> bool:
        beat = heartbeat_at or _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE runs
                    SET heartbeat_at = ?, worker_instance_id = COALESCE(?, worker_instance_id)
                    WHERE id = ? AND session_id = ? AND status IN ('running', 'awaiting_approval', 'queued')
                    """,
                    (beat, worker_instance_id, run_id, session_id),
                )
                return result.rowcount == 1

    def save_run_checkpoint(
        self,
        session_id: str,
        run_id: str,
        checkpoint: dict[str, Any] | None,
    ) -> bool:
        serialized = json.dumps(checkpoint, ensure_ascii=False) if checkpoint is not None else None
        beat = _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE runs
                    SET checkpoint_json = ?, heartbeat_at = ?
                    WHERE id = ? AND session_id = ? AND status IN ('running', 'awaiting_approval', 'queued')
                    """,
                    (serialized, beat, run_id, session_id),
                )
                return result.rowcount == 1

    def get_run_checkpoint(self, session_id: str, run_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT checkpoint_json FROM runs WHERE session_id = ? AND id = ?",
                (session_id, run_id),
            ).fetchone()
            if row is None or not row["checkpoint_json"]:
                return None
            try:
                parsed = json.loads(row["checkpoint_json"])
            except (TypeError, ValueError):
                return None
            return parsed if isinstance(parsed, dict) else None

    def latest_run_statuses(self, session_ids: list[str]) -> dict[str, str | None]:
        if not session_ids:
            return {}
        unique_ids = list(dict.fromkeys(session_ids))
        result: dict[str, str | None] = dict.fromkeys(unique_ids)
        needs_approval_check: dict[str, str] = {}
        chunk_size = 500
        with self._connection_context() as conn:
            for offset in range(0, len(unique_ids), chunk_size):
                chunk = unique_ids[offset : offset + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                for row in conn.execute(
                    f"""
                    SELECT session_id, id, status
                    FROM (
                        SELECT
                            session_id,
                            id,
                            status,
                            ROW_NUMBER() OVER (
                                PARTITION BY session_id
                                ORDER BY
                                    CASE WHEN status IN ('running', 'queued', 'awaiting_approval') THEN 0 ELSE 1 END ASC,
                                    started_at DESC,
                                    id DESC
                            ) AS rn
                        FROM runs
                        WHERE session_id IN ({placeholders})
                    )
                    WHERE rn = 1
                    """,
                    chunk,
                ):
                    sid = str(row["session_id"])
                    status = str(row["status"])
                    result[sid] = status
                    if status in {"running", "queued"}:
                        needs_approval_check[sid] = str(row["id"])
            approval_ids = list(needs_approval_check.keys())
            for offset in range(0, len(approval_ids), chunk_size):
                chunk = approval_ids[offset : offset + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                for row in conn.execute(
                    f"""
                    SELECT session_id, run_id, status
                    FROM (
                        SELECT
                            session_id,
                            run_id,
                            status,
                            ROW_NUMBER() OVER (
                                PARTITION BY session_id
                                ORDER BY updated_at DESC, created_at DESC
                            ) AS rn
                        FROM plan_approvals
                        WHERE session_id IN ({placeholders})
                    )
                    WHERE rn = 1
                    """,
                    chunk,
                ):
                    sid = str(row["session_id"])
                    if row["status"] == "pending" and row["run_id"] == needs_approval_check.get(sid):
                        result[sid] = "awaiting_approval"
        return result

    def latest_report_run(self, session_id: str) -> RunRecord | None:
        """Decode newest first and stop at the first correctly bound report."""
        with self._connection_context() as conn:
            for row in conn.execute(
                "SELECT * FROM runs WHERE session_id = ? AND status = 'completed' ORDER BY started_at DESC, id DESC",
                (session_id,),
            ):
                run = _run_record_from_row(row)
                if run.frozen_report() is not None:
                    return run
        return None

    def latest_input_context(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            for row in conn.execute(
                "SELECT metadata FROM runs WHERE session_id = ? ORDER BY started_at DESC, id DESC",
                (session_id,),
            ):
                context = json.loads(row["metadata"]).get("input_context")
                if isinstance(context, dict):
                    return context
        return None

    def get_run_status(self, session_id: str, run_id: str) -> str | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT status FROM runs WHERE session_id = ? AND id = ?", (session_id, run_id)
            ).fetchone()
            return row["status"] if row else None

    def get_run(self, session_id: str, run_id: str) -> RunRecord | None:
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                       worker_instance_id, heartbeat_at, checkpoint_json
                FROM runs
                WHERE session_id = ? AND id = ?
                """,
                (session_id, run_id),
            ).fetchone()
            return _run_record_from_row(row) if row is not None else None

    def get_run_for_user(
        self, session_id: str, run_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> RunRecord | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                       worker_instance_id, heartbeat_at, checkpoint_json
                FROM runs
                WHERE session_id = ? AND id = ? AND owner_user_id = ?
                """,
                (session_id, run_id, owner_user_id),
            ).fetchone()
            return _run_record_from_row(row) if row is not None else None

    def save_run_snapshot(self, session_id: str, run_id: str, *, key: str, snapshot: dict[str, Any]) -> None:
        canonical_snapshot = _canonical_run_snapshot(key, snapshot, session_id=session_id, run_id=run_id)
        with self._connection_context() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT session_id, status, metadata FROM runs WHERE id = ?",
                    (run_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("run does not exist")
                if row["session_id"] != session_id:
                    raise ValueError("run does not belong to session")
                metadata = json.loads(row["metadata"])
                _validate_run_snapshot_write(row["status"], metadata, key)
                if key == "protocol_execution" and (
                    not metadata.get("protocol_id")
                    or canonical_snapshot.get("protocol_id") != metadata["protocol_id"]
                    or canonical_snapshot.get("parameters") != metadata.get("parameters")
                ):
                    raise ValueError("Execution receipt does not match the launched protocol")
                metadata[key] = canonical_snapshot
                conn.execute(
                    "UPDATE runs SET metadata = ? WHERE id = ? AND session_id = ?",
                    (json.dumps(metadata, ensure_ascii=False, allow_nan=False), run_id, session_id),
                )
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def list_events(self, session_id: str, run_id: str | None = None) -> list[EventRecord]:
        return self._read_events(session_id, run_id)

    def list_evidence_events(self, session_id: str, run_id: str) -> list[EventRecord]:
        """Keep all execution attempts and artifact registrations in their original order."""
        with self._connection_context() as conn:
            rows = conn.execute(
                f"""
                SELECT e.* {OWNED_SESSION_EVENTS_SQL}
                AND e.run_id = ?
                AND (e.type IN ('artifact_created', 'execution_started', 'execution_completed')
                     OR (e.type = 'trace' AND CASE WHEN json_valid(e.metadata)
                         THEN json_extract(e.metadata, '$.phase') END = 'runtime_provenance'))
                ORDER BY e.sequence
                """,
                (session_id, run_id),
            )
            return [_event_record_from_row(row) for row in rows]

    def list_events_after(
        self,
        session_id: str,
        run_id: str,
        after_sequence: int,
        *,
        limit: int | None = None,
        owner_user_id: str | None = None,
    ) -> list[EventRecord]:
        return self._read_events(
            session_id, run_id, after_sequence=after_sequence, limit=limit, owner_user_id=owner_user_id
        )

    def _read_events(
        self,
        session_id: str,
        run_id: str | None,
        *,
        after_sequence: int | None = None,
        limit: int | None = None,
        exclude_deltas: bool = False,
        owner_user_id: str | None = None,
    ) -> list[EventRecord]:
        query = "SELECT e.* " + OWNED_SESSION_EVENTS_SQL
        params: list[str | int] = [session_id]
        # HTTP cursors can exceed SQLite's signed integer range.
        if after_sequence is not None and after_sequence >= 2**63 - 1:
            return []
        if owner_user_id is not None:
            query += " AND e.owner_user_id = ?"
            params.append(owner_user_id)
        if run_id is not None:
            query += " AND e.run_id = ?"
            params.append(run_id)
            if after_sequence is not None:
                query += " AND e.sequence > ?"
                params.append(after_sequence)
        if exclude_deltas:
            query += " AND e.type != 'assistant_delta'"
        query += " ORDER BY e.sequence" if run_id is not None else " ORDER BY r.started_at, e.run_id, e.sequence"
        # Sequences restart on each run. Session cursors count rows after filtering.
        offset = after_sequence if run_id is None else None
        if limit is not None or offset:
            query += " LIMIT ?"
            params.append(limit if limit is not None else -1)
        if offset:
            query += " OFFSET ?"
            params.append(offset)
        with self._connection_context() as conn:
            return [_event_record_from_row(row) for row in conn.execute(query, params)]

    @staticmethod
    def _pending_cancel(conn: sqlite3.Connection, session_id: str, run_id: str, after: int = 0) -> EventRecord | None:
        row = conn.execute(
            "SELECT e.* "
            + OWNED_SESSION_EVENTS_SQL
            + """
            AND e.run_id = ? AND e.sequence > ? AND e.type = 'trace'
            AND CASE WHEN json_valid(e.metadata) THEN json_extract(e.metadata, '$.phase') END
                IN ('cancellation_requested', 'cancellation_rejected')
            ORDER BY e.sequence DESC LIMIT 1
            """,
            (session_id, run_id, after),
        ).fetchone()
        if row is None or json.loads(row["metadata"])["phase"] == "cancellation_rejected":
            return None
        return _event_record_from_row(row)

    def cancellation_request(self, session_id: str, run_id: str) -> EventRecord | None:
        with self._connection_context() as conn:
            return self._pending_cancel(conn, session_id, run_id)

    def has_cancellation_request(self, session_id: str, run_id: str) -> bool:
        with self._connection_context() as conn:
            if getattr(self._worker, "conn", None) is not conn or conn.in_transaction:
                return self._pending_cancel(conn, session_id, run_id) is not None
            # Only advance past a committed prefix known to be free of pending
            # requests. Concurrent appends must remain visible to the next poll.
            cursor = self._worker.cancel_cursor
            after = cursor[2] if cursor and cursor[:2] == (session_id, run_id) else 0
            latest = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM events WHERE session_id = ? AND run_id = ?",
                (session_id, run_id),
            ).fetchone()[0]
            if latest == after:
                return False
            if self._pending_cancel(conn, session_id, run_id, after):
                return True
            self._worker.cancel_cursor = session_id, run_id, latest
            return False

    def get_event_summary(self, session_id: str) -> tuple[dict[str, int], int]:
        latest_by_run: dict[str, int] = {}
        total = 0
        with self._connection_context() as conn:
            for row in conn.execute(
                f"""
                SELECT e.run_id, MAX(e.sequence) AS max_seq, COUNT(*) AS event_count
                {OWNED_SESSION_EVENTS_SQL}
                GROUP BY e.run_id
                """,
                (session_id,),
            ):
                latest_by_run[str(row["run_id"])] = int(row["max_seq"])
                total += int(row["event_count"])
        return latest_by_run, total

    def list_events_for_user(
        self,
        session_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        run_id: str | None = None,
        *,
        after_sequence: int | None = None,
        limit: int | None = None,
        exclude_deltas: bool = False,
    ) -> list[EventRecord]:
        return self._read_events(
            session_id,
            run_id,
            after_sequence=after_sequence,
            limit=limit,
            exclude_deltas=exclude_deltas,
            owner_user_id=_user_id_from_scope(user_scope),
        )

    def request_plan_approval(
        self, approval: PlanApprovalRecord, event: EventRecord, checkpoint: dict[str, Any]
    ) -> None:
        """Publish a pending request and its recovery state at the same event boundary."""
        sid, rid = approval.session_id, approval.run_id
        identity = {"session_id": sid, "run_id": rid, "approval_id": approval.approval_id}
        if (
            approval.status != "pending"
            or event.type != "enter_plan_mode"
            or (event.session_id, event.run_id) != (sid, rid)
            or event.metadata.get("approval_id") != approval.approval_id
            or any(checkpoint.get(key) != value for key, value in identity.items())
        ):
            raise ValueError("Approval request does not match checkpoint or event")
        if checkpoint.get("version") == 2:
            snapshot = checkpoint.get("skill_snapshot")
            if (
                not isinstance(checkpoint.get("task_context"), dict)
                or not isinstance(snapshot, dict)
                or not isinstance(snapshot.get("ids"), list)
                or not snapshot.get("sha256")
            ):
                raise ValueError("Incomplete skill binding")
        serialized = json.dumps(checkpoint, ensure_ascii=False)
        with self._event_lock, self._connection_context() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._pending_cancel(conn, sid, rid):
                raise ValueError("Cancellation is pending")
            result = conn.execute(
                """
                UPDATE runs SET status = 'awaiting_approval', checkpoint_json = ?, heartbeat_at = ?
                WHERE session_id = ? AND id = ? AND status = 'running'
                """,
                (serialized, _now(), sid, rid),
            )
            if result.rowcount != 1:
                raise ValueError("Run is not running")
            self._write_plan_approval(conn, approval, require_new=True)
            self._insert_event(conn, event, assign_sequence=True)
            self._touch(conn, sid)

    def save_plan_approval(self, approval: PlanApprovalRecord) -> None:
        with self._connection_context() as conn, conn:
            self._write_plan_approval(conn, approval, require_new=False)
            self._touch(conn, approval.session_id)

    @staticmethod
    def _write_plan_approval(conn: sqlite3.Connection, approval: PlanApprovalRecord, *, require_new: bool) -> None:
        existing = conn.execute(
            """
            SELECT session_id, run_id
            FROM plan_approvals
            WHERE approval_id = ?
            """,
            (approval.approval_id,),
        ).fetchone()
        if existing is not None and require_new:
            raise ValueError("Approval ID already used")
        if existing is not None and (
            str(existing["session_id"]) != approval.session_id or str(existing["run_id"]) != approval.run_id
        ):
            raise ValueError(f"Plan approval '{approval.approval_id}' is already bound to a different session or run")
        result = conn.execute(
            """
            INSERT INTO plan_approvals(
                approval_id, session_id, run_id, plan_id, status, summary, steps, reason, metadata, created_at, updated_at, decided_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(approval_id) DO UPDATE SET
                plan_id = excluded.plan_id,
                status = excluded.status,
                summary = excluded.summary,
                steps = excluded.steps,
                reason = excluded.reason,
                metadata = excluded.metadata,
                updated_at = excluded.updated_at,
                decided_at = excluded.decided_at
            WHERE plan_approvals.session_id = excluded.session_id
                AND plan_approvals.run_id = excluded.run_id
            """,
            (
                approval.approval_id,
                approval.session_id,
                approval.run_id,
                approval.plan_id,
                approval.status,
                approval.summary,
                json.dumps(approval.steps, ensure_ascii=False),
                approval.reason,
                json.dumps(approval.metadata or {}, ensure_ascii=False),
                approval.created_at,
                approval.updated_at,
                approval.decided_at,
            ),
        )
        if result.rowcount != 1:
            raise ValueError(f"Plan approval '{approval.approval_id}' is already bound to a different session or run")

    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None:
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT a.* FROM plan_approvals a
                LEFT JOIN runs r ON r.id = a.run_id AND r.session_id = a.session_id
                WHERE a.session_id = ?
                ORDER BY CASE WHEN a.status = 'pending' AND r.status = 'awaiting_approval' THEN 0 ELSE 1 END,
                         a.updated_at DESC, a.created_at DESC, a.rowid DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
            return _plan_approval_from_row(row) if row is not None else None

    def approved_requests(self, session_id: str, run_id: str) -> list[PlanApprovalRecord]:
        """Read committed decisions in request order, without loading tool outputs or chat deltas."""
        with self._connection_context() as conn:
            rows = conn.execute(
                """
                SELECT * FROM plan_approvals
                WHERE session_id = ? AND run_id = ? AND status = 'approved'
                ORDER BY rowid
                """,
                (session_id, run_id),
            )
            return [_plan_approval_from_row(row) for row in rows]

    def decide_plan_approval(
        self,
        session_id: str,
        approval_id: str,
        *,
        status: str,
        reason: str | None = None,
    ) -> PlanApprovalRecord | None:
        decided_at = _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE plan_approvals
                    SET status = ?, reason = ?, updated_at = ?, decided_at = ?
                    WHERE session_id = ? AND approval_id = ? AND status = 'pending'
                    """,
                    (status, reason, decided_at, decided_at, session_id, approval_id),
                )
                if result.rowcount != 1:
                    return None
                self._touch(conn, session_id)
                row = conn.execute(
                    """
                    SELECT approval_id, session_id, run_id, plan_id, status, summary, steps, reason, metadata, created_at, updated_at, decided_at
                    FROM plan_approvals
                    WHERE session_id = ? AND approval_id = ?
                    """,
                    (session_id, approval_id),
                ).fetchone()
                return _plan_approval_from_row(row) if row is not None else None

    def claim_checkpoint(
        self,
        approval_id: str,
        event: EventRecord,
        *,
        feedback: str | None,
        worker_instance_id: str | None,
        expected_checkpoint_json: str | None,
    ) -> PlanApprovalRecord | None:
        """Approve a live or recovered run, consume the checkpoint and append its event atomically."""
        sid, rid = event.session_id, event.run_id
        now = _now()
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            if self._pending_cancel(conn, sid, rid):
                return None
            approval = conn.execute(
                """
                SELECT a.* FROM plan_approvals a JOIN runs r ON r.id = a.run_id AND r.session_id = a.session_id
                WHERE a.session_id = ? AND a.run_id = ? AND a.approval_id = ? AND a.status = 'pending'
                  AND r.status = 'awaiting_approval' AND r.checkpoint_json IS ?
                """,
                (sid, rid, approval_id, expected_checkpoint_json),
            ).fetchone()
            if approval is None:
                return None
            conn.execute(
                """
                UPDATE plan_approvals SET status = 'approved', reason = ?, updated_at = ?, decided_at = ?
                WHERE session_id = ? AND run_id = ? AND approval_id = ?
                """,
                (feedback, now, now, sid, rid, approval_id),
            )
            conn.execute(
                """
                UPDATE runs SET status = 'running', checkpoint_json = NULL, heartbeat_at = ?, worker_instance_id = ?
                WHERE session_id = ? AND id = ?
                """,
                (now, worker_instance_id, sid, rid),
            )
            self._insert_event(conn, event, assign_sequence=True)
            self._touch(conn, sid)
            updated = conn.execute(
                "SELECT * FROM plan_approvals WHERE session_id = ? AND approval_id = ?", (sid, approval_id)
            ).fetchone()
            return _plan_approval_from_row(updated)

    def replace_plan_steps(self, session_id: str, steps: list[StoredPlanStep]) -> None:
        with self._connection_context() as conn:
            conn.execute("DELETE FROM plan_steps WHERE session_id = ?", (session_id,))
            conn.executemany(
                """
                INSERT INTO plan_steps(
                    session_id, id, title, status, error, order_index, created_at, updated_at, completed_at, archived_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        session_id,
                        step.id,
                        step.title,
                        step.status,
                        step.error,
                        step.order_index,
                        step.created_at,
                        step.updated_at,
                        step.completed_at,
                        step.archived_at,
                    )
                    for step in steps
                ],
            )
            self._touch(conn, session_id)

    def update_plan_step(self, session_id: str, step_id: str, *, status: str, error: str | None = None) -> None:
        updated_at = _now()
        completed_at = updated_at if status in {"completed", "failed"} else None
        with self._connection_context() as conn:
            conn.execute(
                """
                UPDATE plan_steps
                SET status = ?, error = ?, updated_at = ?, completed_at = COALESCE(?, completed_at)
                WHERE session_id = ? AND id = ? AND archived_at IS NULL
                """,
                (status, error, updated_at, completed_at, session_id, step_id),
            )
            self._touch(conn, session_id)

    def archive_task(self, session_id: str, task_id: str) -> bool:
        archived_at = _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE plan_steps
                    SET archived_at = ?, updated_at = ?
                    WHERE session_id = ? AND id = ? AND archived_at IS NULL
                    """,
                    (archived_at, archived_at, session_id, task_id),
                )
                if result.rowcount != 1:
                    return False
                self._touch(conn, session_id)
                return True

    def archive_task_for_user(
        self, session_id: str, task_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            return False
        return self.archive_task(session_id, task_id)
