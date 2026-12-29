from __future__ import annotations

import json
import sqlite3
from typing import TYPE_CHECKING, Any

from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    DEFAULT_PROJECT_ID,
    AuthenticatedUser,
    ChatSession,
    EventRecord,
    PlanApprovalRecord,
    ProjectRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    StoredReplay,
    StoredTrace,
    UserScope,
    UserSessionRecord,
)

if TYPE_CHECKING:
    from pathlib import Path

FUSION_SCHEMA_VERSION = 7
OWNED_SESSION_EVENTS_SQL = """
    FROM events AS e
    JOIN sessions AS s ON s.id = e.session_id AND s.owner_user_id = e.owner_user_id
    JOIN runs AS r ON r.id = e.run_id AND r.session_id = e.session_id AND r.owner_user_id = e.owner_user_id
    WHERE e.session_id = ?
"""
RUN_SNAPSHOT_KEYS = frozenset(
    {"input_context", "input_recovery", "governance", "provenance", "protocol_execution", "signoff"}
)


def _user_id_from_scope(user_scope: UserScope | AuthenticatedUser | str) -> str:
    if isinstance(user_scope, str):
        return user_scope
    if isinstance(user_scope, UserScope):
        return user_scope.user_id
    return user_scope.id


def _session_messages(conn: sqlite3.Connection, session_id: str) -> list[StoredMessage]:
    return [
        StoredMessage(**row)
        for row in conn.execute(
            "SELECT role, content, created_at, run_id FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,),
        )
    ]


def _check_session_snapshot(conn: sqlite3.Connection, session_id: str, snapshot: ChatSession) -> None:
    """Compare inside the write transaction, including a session recreated under the same ID."""
    current = conn.execute(
        "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ? AND created_at = ?",
        (session_id, snapshot.owner_user_id, snapshot.created_at),
    ).fetchone()
    if current is None or snapshot.id != session_id or _session_messages(conn, session_id) != snapshot.messages:
        raise ValueError("Session history changed. Refresh and try again.")


def _canonical_run_snapshot(
    key: str,
    snapshot: dict[str, Any],
    *,
    session_id: str,
    run_id: str,
) -> dict[str, Any]:
    if key not in RUN_SNAPSHOT_KEYS:
        raise ValueError(f"unknown run snapshot key: {key}")
    canonical = json.loads(json.dumps(snapshot, ensure_ascii=False, allow_nan=False))
    if key in {"signoff", "protocol_execution"}:
        if canonical.get("run_id") != run_id:
            raise ValueError(f"{key} snapshot run_id does not match target run")
        if canonical.get("session_id") != session_id:
            raise ValueError(f"{key} snapshot session_id does not match target session")
    return canonical


def _validate_run_snapshot_write(status: str, metadata: dict[str, Any], key: str) -> None:
    if key in metadata:
        raise ValueError(f"run snapshot already exists: {key}")
    if key != "signoff":
        if status not in {"running", "awaiting_approval"}:
            raise ValueError(f"{key} snapshot requires a running run")
        return
    if status != "completed":
        raise ValueError("signoff snapshot requires a completed run")
    governance = metadata.get("governance")
    if not isinstance(governance, dict) or not isinstance(governance.get("report"), dict):
        raise ValueError("signoff snapshot requires a canonical governance report")


class FusionStorage:
    input_backup_root: Path

    def list_projects(self) -> list[ProjectRecord]: ...
    def list_projects_for_user(self, user_scope: UserScope | AuthenticatedUser | str) -> list[ProjectRecord]: ...
    def get_project(self, project_id: str) -> ProjectRecord | None: ...
    def get_project_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ProjectRecord | None: ...
    def create_project(self, project: ProjectRecord) -> None: ...
    def create_project_for_user(
        self, project: ProjectRecord, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def archive_project(self, project_id: str) -> bool: ...
    def archive_project_for_user(self, project_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool: ...
    def list_sessions(self, project_id: str | None = None) -> list[ChatSession]: ...
    def list_sessions_for_user(
        self, user_scope: UserScope | AuthenticatedUser | str, project_id: str | None = None
    ) -> list[ChatSession]: ...
    def get_session(self, session_id: str, *, include_traces: bool = True) -> ChatSession | None: ...
    def get_session_meta_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ChatSession | None: ...
    def get_session_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, *, include_traces: bool = True
    ) -> ChatSession | None: ...
    def create_session(self, session: ChatSession) -> None: ...
    def save_cloned_session(self, session: ChatSession, note: str | None) -> None: ...
    def create_session_for_user(
        self, session: ChatSession, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def add_message(self, session_id: str, message: StoredMessage) -> None: ...
    def add_message_for_user(
        self, session_id: str, message: StoredMessage, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def replace_messages_for_user(
        self,
        session_id: str,
        messages: list[StoredMessage],
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        expected_session: ChatSession,
    ) -> None: ...
    def add_trace(self, session_id: str, trace: StoredTrace) -> None: ...
    def is_current_registration(self, session: ChatSession, item: StoredFile) -> bool: ...
    def add_file(self, session_id: str, file: StoredFile, *, kind: str) -> None: ...
    def add_file_for_user(
        self, session_id: str, file: StoredFile, *, kind: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def add_files_for_user(
        self, session_id: str, files: list[StoredFile], user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def delete_file_for_user(
        self, session_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None: ...
    def delete_artifact_for_user(
        self, session_id: str, artifact_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None: ...
    def get_session_note_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None: ...
    def save_session_note_for_user(
        self, session_id: str, content: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]: ...
    def upsert_message_feedback_for_user(
        self,
        session_id: str,
        message_index: int,
        rating: str,
        comment: str | None,
        user_scope: UserScope | AuthenticatedUser | str,
    ) -> dict[str, Any]: ...
    def delete_message_feedback_for_user(
        self, session_id: str, message_index: int, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool: ...
    def list_message_feedback_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[int, dict[str, Any]]: ...
    def save_project_file_for_user(
        self, record: dict[str, Any], user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]: ...
    def list_project_files_for_user(
        self,
        project_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]: ...
    def get_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None: ...
    def delete_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None: ...
    def get_project_overview_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None: ...
    def get_user_preferences(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, Any]: ...
    def save_user_preferences(
        self, user_scope: UserScope | AuthenticatedUser | str, updates: dict[str, Any]
    ) -> dict[str, Any]: ...
    def list_custom_instructions(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]: ...
    def create_custom_instruction(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        title: str,
        content: str,
        enabled: bool = True,
    ) -> dict[str, Any]: ...
    def update_custom_instruction(
        self,
        instruction_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None: ...
    def delete_custom_instruction(
        self, instruction_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool: ...
    def list_user_skills(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]: ...
    def get_user_skill(
        self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None: ...
    def create_user_skill(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        slug: str,
        name: str,
        description: str,
        category: str,
        content: str,
        enabled: bool = True,
    ) -> dict[str, Any]: ...
    def update_user_skill(
        self,
        skill_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None: ...
    def delete_user_skill(self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool: ...
    def get_user_skill_overrides(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, bool]: ...
    def set_user_skill_override(
        self, skill_id: str, enabled: bool, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def search_for_user(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        query: str,
        scope: str = "all",
        limit: int = 30,
    ) -> list[dict[str, Any]]: ...
    def create_run(
        self,
        run: RunRecord,
        *,
        expected_session: ChatSession | None = None,
        expected_inputs: tuple[StoredFile, ...] = (),
        workspace_root: Path | None = None,
    ) -> None: ...
    def update_run_status(self, session_id: str, run_id: str, *, status: str) -> RunRecord | None: ...
    def complete_run(
        self,
        session_id: str,
        run_id: str,
        *,
        status: str,
        error_summary: str | None = None,
        terminal_events: tuple[EventRecord, ...] = (),
        assistant_message: StoredMessage | None = None,
    ) -> None: ...
    def cancel_run(
        self,
        session_id: str,
        run_id: str,
        *,
        error_summary: str | None = None,
        terminal_events: tuple[EventRecord, ...] = (),
    ) -> RunRecord | None: ...
    def append_event(self, event: EventRecord) -> None: ...
    def append_next_event(self, event: EventRecord) -> EventRecord: ...
    def list_runs(self, session_id: str) -> list[RunRecord]: ...
    def list_active_runs(
        self,
        *,
        statuses: tuple[str, ...] = ("running", "awaiting_approval", "queued"),
        session_id: str | None = None,
    ) -> list[RunRecord]: ...
    def touch_run_heartbeat(
        self,
        session_id: str,
        run_id: str,
        *,
        worker_instance_id: str | None = None,
        heartbeat_at: str | None = None,
    ) -> bool: ...
    def save_run_checkpoint(self, session_id: str, run_id: str, checkpoint: dict[str, Any] | None) -> bool: ...
    def get_run_checkpoint(self, session_id: str, run_id: str) -> dict[str, Any] | None: ...
    def latest_run_statuses(self, session_ids: list[str]) -> dict[str, str | None]: ...
    def get_run(self, session_id: str, run_id: str) -> RunRecord | None: ...
    def get_run_status(self, session_id: str, run_id: str) -> str | None: ...
    def latest_report_run(self, session_id: str) -> RunRecord | None: ...
    def latest_input_context(self, session_id: str) -> dict[str, Any] | None: ...
    def get_run_for_user(
        self, session_id: str, run_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> RunRecord | None: ...
    def save_run_snapshot(self, session_id: str, run_id: str, *, key: str, snapshot: dict[str, Any]) -> None: ...
    def list_events(self, session_id: str, run_id: str | None = None) -> list[EventRecord]: ...
    def list_events_after(
        self,
        session_id: str,
        run_id: str,
        after_sequence: int,
        *,
        limit: int | None = None,
        owner_user_id: str | None = None,
    ) -> list[EventRecord]: ...
    def cancellation_request(self, session_id: str, run_id: str) -> EventRecord | None: ...
    def has_cancellation_request(self, session_id: str, run_id: str) -> bool: ...
    def get_event_summary(self, session_id: str) -> tuple[dict[str, int], int]: ...
    def list_events_for_user(
        self,
        session_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        run_id: str | None = None,
        *,
        after_sequence: int | None = None,
        limit: int | None = None,
        exclude_deltas: bool = False,
    ) -> list[EventRecord]: ...
    def request_plan_approval(
        self, approval: PlanApprovalRecord, event: EventRecord, checkpoint: dict[str, Any]
    ) -> None: ...
    def save_plan_approval(self, approval: PlanApprovalRecord) -> None: ...
    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None: ...
    def approved_requests(self, session_id: str, run_id: str) -> list[PlanApprovalRecord]: ...
    def decide_plan_approval(
        self, session_id: str, approval_id: str, *, status: str, reason: str | None = None
    ) -> PlanApprovalRecord | None: ...
    def claim_checkpoint(
        self,
        approval_id: str,
        event: EventRecord,
        *,
        feedback: str | None,
        worker_instance_id: str | None,
        expected_checkpoint_json: str | None,
    ) -> PlanApprovalRecord | None: ...
    def replace_plan_steps(self, session_id: str, steps: list[StoredPlanStep]) -> None: ...
    def update_plan_step(self, session_id: str, step_id: str, *, status: str, error: str | None = None) -> None: ...
    def archive_task(self, session_id: str, task_id: str) -> bool: ...
    def archive_task_for_user(
        self, session_id: str, task_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool: ...
    def save_replay(self, replay: StoredReplay) -> None: ...
    def save_replay_for_user(self, replay: StoredReplay, user_scope: UserScope | AuthenticatedUser | str) -> None: ...
    def get_replay(self, share_id: str) -> StoredReplay | None: ...
    def list_replays_for_session(self, session_id: str) -> list[StoredReplay]: ...
    def list_replays_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> list[StoredReplay]: ...
    def revoke_replay_for_user(self, share_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool: ...
    def delete_session(self, session_id: str) -> bool: ...
    def delete_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool: ...
    def update_session_timestamp(self, session_id: str) -> None: ...
    def update_session_title(self, session_id: str, title: str) -> None: ...
    def create_user(
        self, user_id: str, username: str, email: str | None, display_name: str, password_hash: str
    ) -> bool: ...
    def upsert_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool: ...
    def get_user_by_username(self, username: str) -> dict[str, str] | None: ...
    def get_user_by_id(self, user_id: str) -> dict[str, str] | None: ...
    def save_user_session(self, session: UserSessionRecord) -> None: ...
    def get_user_session(self, session_id: str) -> UserSessionRecord | None: ...
    def update_user_session_csrf(self, session_id: str, csrf_token_hash: str) -> bool: ...
    def revoke_user_session(self, session_id: str) -> bool: ...
    def revoke_user_sessions_for_user(self, user_id: str) -> int: ...
    def record_audit(
        self,
        user_id: str,
        action: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
    ) -> None: ...
    def list_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, str]]: ...
    def save_template(
        self,
        template_id: str,
        owner_user_id: str,
        title: str,
        description: str,
        prompt: str,
        category: str | None = None,
        is_builtin: bool = False,
    ) -> None: ...
    def list_templates(self, owner_user_id: str | None = None) -> list[dict[str, str]]: ...
    def get_template(self, template_id: str, owner_user_id: str | None = None) -> dict[str, str] | None: ...
    def delete_template(self, template_id: str, owner_user_id: str) -> bool: ...
    def save_research_contract(self, session_id: str, contract: dict[str, Any]) -> None: ...
    def get_research_contract(self, session_id: str) -> dict[str, Any] | None: ...
    def save_dataset_manifest(self, session_id: str, manifest: dict[str, Any]) -> None: ...
    def get_dataset_manifest(self, session_id: str) -> dict[str, Any] | None: ...
    def save_validation_results(self, session_id: str, results: list[dict[str, Any]]) -> None: ...
    def get_validation_results(self, session_id: str) -> list[dict[str, Any]]: ...
    def save_claim(self, session_id: str, claim: dict[str, Any]) -> None: ...
    def get_claims(self, session_id: str) -> list[dict[str, Any]]: ...
    def save_evidences(self, session_id: str, evidences: list[dict[str, Any]]) -> None: ...
    def get_evidences(self, session_id: str) -> list[dict[str, Any]]: ...
    def save_research_brief(self, session_id: str, brief: dict[str, Any]) -> None: ...
    def get_research_brief(self, session_id: str) -> dict[str, Any] | None: ...
    def save_critic_review(self, session_id: str, review: dict[str, Any]) -> None: ...
    def get_critic_review(self, session_id: str) -> dict[str, Any] | None: ...
    def save_signoff(self, session_id: str, signoff: dict[str, Any]) -> None: ...
    def get_signoff(self, session_id: str) -> dict[str, Any] | None: ...
    def save_scientific_memory(self, memory: dict[str, Any]) -> None: ...
    def get_scientific_memory(self, memory_id: str) -> dict[str, Any] | None: ...
    def list_scientific_memories(
        self,
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]: ...


class _closing_connection:
    """Context manager that creates and properly closes a SQLite connection."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self._conn = sqlite3.connect(self._path, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.execute("PRAGMA temp_store = MEMORY")
        return self._conn

    def __exit__(self, exc_type: type | None, exc_val: BaseException | None, exc_tb: Any) -> None:
        if self._conn is not None:
            try:
                if exc_type is None:
                    self._conn.commit()
                else:
                    self._conn.rollback()
            finally:
                self._conn.close()
                self._conn = None


def _stored_file_from_row(row: sqlite3.Row) -> tuple[StoredFile, str]:
    return (
        StoredFile(
            id=row["id"],
            name=row["name"],
            path=row["path"],
            mime_type=row["mime_type"],
            size_bytes=int(row["size_bytes"]),
            sha256=row["sha256"] if "sha256" in row.keys() and row["sha256"] else "",
            created_at=row["created_at"],
            owner_user_id=row["owner_user_id"] if "owner_user_id" in row.keys() else DEFAULT_DISABLED_USER_ID,
        ),
        row["kind"],
    )


def _user_session_from_row(row: sqlite3.Row) -> UserSessionRecord:
    return UserSessionRecord(
        id=row["id"],
        user_id=row["user_id"],
        csrf_token_hash=row["csrf_token_hash"],
        created_at=row["created_at"],
        last_seen_at=row["last_seen_at"],
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
        user_agent=row["user_agent"],
        ip_prefix=row["ip_prefix"],
    )


def _project_from_row(row: sqlite3.Row) -> ProjectRecord:
    return ProjectRecord(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        archived_at=row["archived_at"] if "archived_at" in row.keys() else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        owner_user_id=row["owner_user_id"] if "owner_user_id" in row.keys() else DEFAULT_DISABLED_USER_ID,
    )


def _stored_session_from_row(row: sqlite3.Row) -> ChatSession:
    keys = set(row.keys())
    return ChatSession(
        id=row["id"],
        project_id=row["project_id"] if "project_id" in keys else DEFAULT_PROJECT_ID,
        workspace_path=row["workspace_path"],
        title=row["title"] if "title" in keys else None,
        parent_session_id=row["parent_session_id"] if "parent_session_id" in keys else None,
        forked_from_message_index=(
            int(row["forked_from_message_index"])
            if "forked_from_message_index" in keys and row["forked_from_message_index"] is not None
            else None
        ),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        owner_user_id=row["owner_user_id"] if "owner_user_id" in keys else DEFAULT_DISABLED_USER_ID,
    )


def _run_record_from_row(row: sqlite3.Row) -> RunRecord:
    keys = set(row.keys())
    return RunRecord(
        id=row["id"],
        session_id=row["session_id"],
        status=row["status"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        error_summary=row["error_summary"],
        metadata=json.loads(row["metadata"]),
        owner_user_id=row["owner_user_id"] if "owner_user_id" in keys else DEFAULT_DISABLED_USER_ID,
        worker_instance_id=row["worker_instance_id"] if "worker_instance_id" in keys else None,
        heartbeat_at=row["heartbeat_at"] if "heartbeat_at" in keys else None,
        checkpoint_json=row["checkpoint_json"] if "checkpoint_json" in keys else None,
    )


def _event_record_from_row(row: sqlite3.Row) -> EventRecord:
    return EventRecord(
        event_id=row["event_id"],
        run_id=row["run_id"],
        session_id=row["session_id"],
        sequence=int(row["sequence"]),
        type=row["type"],
        payload=json.loads(row["payload"]),
        error_summary=row["error_summary"],
        metadata=json.loads(row["metadata"]),
        created_at=row["created_at"],
        owner_user_id=row["owner_user_id"] if "owner_user_id" in row.keys() else DEFAULT_DISABLED_USER_ID,
    )


def _plan_approval_from_row(row: sqlite3.Row) -> PlanApprovalRecord:
    steps = json.loads(row["steps"])
    raw_metadata = row["metadata"] if "metadata" in row.keys() and row["metadata"] else "{}"
    parsed_metadata = json.loads(raw_metadata) if isinstance(raw_metadata, str) else {}
    return PlanApprovalRecord(
        approval_id=row["approval_id"],
        session_id=row["session_id"],
        run_id=row["run_id"],
        plan_id=row["plan_id"],
        status=row["status"],
        summary=row["summary"],
        steps=steps if isinstance(steps, list) else [],
        reason=row["reason"],
        metadata=parsed_metadata if isinstance(parsed_metadata, dict) else {},
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        decided_at=row["decided_at"],
    )


def _is_internal_runtime_trace(trace: StoredTrace) -> bool:
    metadata = trace.payload.get("metadata") if isinstance(trace.payload, dict) else None
    return trace.type == "trace" and isinstance(metadata, dict) and metadata.get("phase") == "runtime_started"
