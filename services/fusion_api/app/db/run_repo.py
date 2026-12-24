from __future__ import annotations

import json
import sqlite3
from typing import Any

from services.fusion_api.app.db.base import (
    _canonical_run_snapshot,
    _event_record_from_row,
    _plan_approval_from_row,
    _run_record_from_row,
    _user_id_from_scope,
    _validate_run_snapshot_write,
)
from services.fusion_api.app.main_models import (
    AuthenticatedUser,
    EventRecord,
    PlanApprovalRecord,
    RunRecord,
    StoredPlanStep,
    UserScope,
    _now,
)


class RunRepoMixin:
    def create_run(self, run: RunRecord) -> None:
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            session = conn.execute("SELECT owner_user_id FROM sessions WHERE id = ?", (run.session_id,)).fetchone()
            if session is None:
                raise ValueError("session does not exist")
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
                    SELECT 1 FROM runs WHERE session_id = ? AND status IN ('running', 'awaiting_approval')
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

    def complete_run(self, session_id: str, run_id: str, *, status: str, error_summary: str | None = None) -> None:
        ended_at = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                """
                UPDATE runs
                SET status = ?, ended_at = ?, error_summary = ?, checkpoint_json = NULL
                WHERE id = ? AND session_id = ? AND status != 'cancelled'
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
            self._touch(conn, session_id)

    def cancel_run(self, session_id: str, run_id: str, *, error_summary: str | None = None) -> RunRecord | None:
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
        with self._event_lock:
            with self._connection_context() as conn:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    run = conn.execute(
                        "SELECT session_id, owner_user_id FROM runs WHERE id = ?", (event.run_id,)
                    ).fetchone()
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
                    self._touch(conn, event.session_id)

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
    ) -> list[RunRecord]:
        if not statuses:
            return []
        placeholders = ",".join("?" for _ in statuses)
        with self._connection_context() as conn:
            return [
                _run_record_from_row(row)
                for row in conn.execute(
                    f"""
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata,
                           worker_instance_id, heartbeat_at, checkpoint_json
                    FROM runs
                    WHERE status IN ({placeholders})
                    ORDER BY started_at ASC, id ASC
                    """,
                    statuses,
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
        query = """
            SELECT event_id, run_id, session_id, owner_user_id, sequence, type, payload, error_summary, metadata, created_at
            FROM events
            WHERE session_id = ?
        """
        params: list[str] = [session_id]
        if run_id is not None:
            query += " AND run_id = ?"
            params.append(run_id)
            query += " ORDER BY sequence"
        else:
            query = """
                SELECT events.event_id, events.run_id, events.session_id, events.owner_user_id, events.sequence, events.type,
                       events.payload, events.error_summary, events.metadata, events.created_at
                FROM events
                JOIN runs ON runs.id = events.run_id
                WHERE events.session_id = ?
                ORDER BY runs.started_at, events.run_id, events.sequence
            """
        with self._connection_context() as conn:
            return [_event_record_from_row(row) for row in conn.execute(query, params)]

    def list_events_after(self, session_id: str, run_id: str, after_sequence: int) -> list[EventRecord]:
        with self._connection_context() as conn:
            return [
                _event_record_from_row(row)
                for row in conn.execute(
                    """
                    SELECT event_id, run_id, session_id, owner_user_id, sequence, type, payload, error_summary, metadata, created_at
                    FROM events
                    WHERE session_id = ? AND run_id = ? AND sequence > ?
                    ORDER BY sequence ASC
                    """,
                    (session_id, run_id, after_sequence),
                )
            ]

    def has_cancellation_request(self, session_id: str, run_id: str) -> bool:
        with self._connection_context() as conn:
            for row in conn.execute(
                """
                SELECT metadata
                FROM events
                WHERE session_id = ? AND run_id = ? AND type = 'trace'
                ORDER BY sequence DESC
                """,
                (session_id, run_id),
            ):
                metadata = json.loads(row["metadata"])
                phase = metadata.get("phase") if isinstance(metadata, dict) else None
                if phase in {"cancellation_requested", "cancellation_rejected"}:
                    return phase == "cancellation_requested"
            return False

    def get_event_summary(self, session_id: str) -> tuple[dict[str, int], int]:
        latest_by_run: dict[str, int] = {}
        total = 0
        with self._connection_context() as conn:
            for row in conn.execute(
                """
                SELECT run_id, MAX(sequence) AS max_seq, COUNT(*) AS event_count
                FROM events
                WHERE session_id = ?
                GROUP BY run_id
                """,
                (session_id,),
            ):
                latest_by_run[str(row["run_id"])] = int(row["max_seq"])
                total += int(row["event_count"])
        return latest_by_run, total

    def list_events_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, run_id: str | None = None
    ) -> list[EventRecord]:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            return []
        return self.list_events(session_id, run_id=run_id)

    def save_plan_approval(self, approval: PlanApprovalRecord) -> None:
        with self._connection_context() as conn:
            with conn:
                existing = conn.execute(
                    """
                    SELECT session_id, run_id
                    FROM plan_approvals
                    WHERE approval_id = ?
                    """,
                    (approval.approval_id,),
                ).fetchone()
                if existing is not None and (
                    str(existing["session_id"]) != approval.session_id or str(existing["run_id"]) != approval.run_id
                ):
                    raise ValueError(
                        f"Plan approval '{approval.approval_id}' is already bound to a different session or run"
                    )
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
                    raise ValueError(
                        f"Plan approval '{approval.approval_id}' is already bound to a different session or run"
                    )
                self._touch(conn, approval.session_id)

    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None:
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT approval_id, session_id, run_id, plan_id, status, summary, steps, reason, metadata, created_at, updated_at, decided_at
                FROM plan_approvals
                WHERE session_id = ?
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """,
                (session_id,),
            ).fetchone()
            return _plan_approval_from_row(row) if row is not None else None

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
