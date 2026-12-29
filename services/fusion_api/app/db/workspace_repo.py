from __future__ import annotations

import json
import sqlite3

from services.fusion_api.app.db.base import (
    OWNED_SESSION_EVENTS_SQL,
    _check_session_snapshot,
    _event_record_from_row,
    _is_internal_runtime_trace,
    _project_from_row,
    _session_messages,
    _stored_file_from_row,
    _stored_session_from_row,
    _user_id_from_scope,
)
from services.fusion_api.app.main_models import (
    DEFAULT_PROJECT_DESCRIPTION,
    DEFAULT_PROJECT_TITLE,
    AuthenticatedUser,
    ChatSession,
    ProjectRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    StoredReplay,
    StoredTrace,
    UserScope,
    _now,
    default_project_id_for_user,
)


class WorkspaceRepoMixin:
    def ensure_default_project(self, user_scope: UserScope | AuthenticatedUser | str) -> ProjectRecord:
        owner_user_id = _user_id_from_scope(user_scope)
        project_id = default_project_id_for_user(owner_user_id)
        now = _now()
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO projects(id, owner_user_id, title, description, archived_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    archived_at = NULL,
                    updated_at = excluded.updated_at
                WHERE projects.owner_user_id = excluded.owner_user_id
                """,
                (project_id, owner_user_id, DEFAULT_PROJECT_TITLE, DEFAULT_PROJECT_DESCRIPTION, now, now),
            )
            row = conn.execute(
                "SELECT * FROM projects WHERE id = ? AND owner_user_id = ? AND archived_at IS NULL",
                (project_id, owner_user_id),
            ).fetchone()
            if row is None:
                raise RuntimeError("Default project identifier collision")
            return _project_from_row(row)

    def save_project(self, project: ProjectRecord) -> None:
        with self._connection_context() as conn:
            existing = conn.execute("SELECT created_at FROM projects WHERE id = ?", (project.id,)).fetchone()
            created_at = existing["created_at"] if existing is not None else project.created_at
            conn.execute(
                """
                INSERT INTO projects(id, owner_user_id, title, description, archived_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, NULL, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title=excluded.title, description=excluded.description, archived_at=NULL, updated_at=excluded.updated_at
                """,
                (project.id, project.owner_user_id, project.title, project.description, created_at, project.updated_at),
            )

    def get_project(self, project_id: str) -> ProjectRecord | None:
        with self._connection_context() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ? AND archived_at IS NULL", (project_id,)).fetchone()
            return _project_from_row(row) if row is not None else None

    def list_projects(self) -> list[ProjectRecord]:
        with self._connection_context() as conn:
            return [
                _project_from_row(row)
                for row in conn.execute(
                    "SELECT * FROM projects WHERE archived_at IS NULL ORDER BY created_at ASC, id ASC"
                )
            ]

    def get_project_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ProjectRecord | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE id = ? AND owner_user_id = ? AND archived_at IS NULL",
                (project_id, owner_user_id),
            ).fetchone()
            return _project_from_row(row) if row is not None else None

    def list_projects_for_user(self, user_scope: UserScope | AuthenticatedUser | str) -> list[ProjectRecord]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            return [
                _project_from_row(row)
                for row in conn.execute(
                    "SELECT * FROM projects WHERE owner_user_id = ? AND archived_at IS NULL ORDER BY created_at ASC, id ASC",
                    (owner_user_id,),
                )
            ]

    def update_project(
        self, project_id: str, *, title: str | None = None, description: str | None = None
    ) -> ProjectRecord | None:
        updated_at = _now()
        with self._connection_context() as conn:
            with conn:
                row = conn.execute(
                    "SELECT * FROM projects WHERE id = ? AND archived_at IS NULL", (project_id,)
                ).fetchone()
                if row is None:
                    return None
                next_title = title if title is not None else row["title"]
                next_description = description if description is not None else row["description"]
                conn.execute(
                    "UPDATE projects SET title = ?, description = ?, updated_at = ? WHERE id = ? AND archived_at IS NULL",
                    (next_title, next_description, updated_at, project_id),
                )
                return ProjectRecord(
                    id=project_id,
                    title=next_title,
                    description=next_description,
                    archived_at=None,
                    created_at=row["created_at"],
                    updated_at=updated_at,
                    owner_user_id=row["owner_user_id"],
                )

    def archive_project(self, project_id: str) -> bool:
        archived_at = _now()
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    "UPDATE projects SET archived_at = ?, updated_at = ? WHERE id = ? AND archived_at IS NULL",
                    (archived_at, archived_at, project_id),
                )
                return result.rowcount == 1

    def save_session(self, session: ChatSession) -> None:
        with self._connection_context() as conn:
            self._save_session(conn, session)

    def _save_session(self, conn: sqlite3.Connection, session: ChatSession) -> None:
        if (
            conn.execute(
                "SELECT 1 FROM projects WHERE id = ? AND archived_at IS NULL", (session.project_id,)
            ).fetchone()
            is None
        ):
            raise ValueError("project does not exist")
        conn.execute(
            """
            INSERT INTO sessions(id, project_id, owner_user_id, workspace_path, title, parent_session_id, forked_from_message_index, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                project_id=excluded.project_id,
                owner_user_id=excluded.owner_user_id,
                workspace_path=excluded.workspace_path,
                title=COALESCE(excluded.title, sessions.title),
                parent_session_id=COALESCE(excluded.parent_session_id, sessions.parent_session_id),
                forked_from_message_index=COALESCE(excluded.forked_from_message_index, sessions.forked_from_message_index),
                updated_at=excluded.updated_at
            """,
            (
                session.id,
                session.project_id,
                session.owner_user_id,
                session.workspace_path,
                session.title,
                session.parent_session_id,
                session.forked_from_message_index,
                session.created_at,
                session.updated_at,
            ),
        )

    def save_session_for_user(self, session: ChatSession, user_scope: UserScope | AuthenticatedUser | str) -> None:
        session.owner_user_id = _user_id_from_scope(user_scope)
        self.save_session(session)

    def get_session(self, session_id: str, *, include_traces: bool = True) -> ChatSession | None:
        return self._read_session(session_id, owner_user_id=None, include_traces=include_traces)

    def get_session_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, *, include_traces: bool = True
    ) -> ChatSession | None:
        return self._read_session(
            session_id, owner_user_id=_user_id_from_scope(user_scope), include_traces=include_traces
        )

    def _read_session(self, session_id: str, *, owner_user_id: str | None, include_traces: bool) -> ChatSession | None:
        query = "SELECT * FROM sessions WHERE id = ?"
        params = [session_id]
        if owner_user_id is not None:
            query += " AND owner_user_id = ?"
            params.append(owner_user_id)
        with self._connection_context() as conn:
            # Keep the ownership check and hydration in the same read snapshot.
            if not conn.in_transaction:
                conn.execute("BEGIN")
            row = conn.execute(query, params).fetchone()
            if row is None:
                return None
            session = _stored_session_from_row(row)
            session.messages = _session_messages(conn, session_id)
            if include_traces:
                session.traces = self._session_traces(conn, session_id)
            files = [
                _stored_file_from_row(item)
                for item in conn.execute(
                    "SELECT id, name, path, mime_type, size_bytes, sha256, created_at, owner_user_id, kind FROM files WHERE session_id = ? ORDER BY created_at, id",
                    (session_id,),
                )
            ]
            session.files = [file for file, kind in files if kind == "file"]
            session.artifacts = [file for file, kind in files if kind == "artifact"]
            session.plan_steps = [
                StoredPlanStep(
                    id=item["id"],
                    title=item["title"],
                    status=item["status"],
                    error=item["error"],
                    order_index=int(item["order_index"]),
                    created_at=item["created_at"],
                    updated_at=item["updated_at"],
                    completed_at=item["completed_at"],
                    archived_at=item["archived_at"],
                )
                for item in conn.execute(
                    """
                    SELECT id, title, status, error, order_index, created_at, updated_at, completed_at, archived_at
                    FROM plan_steps
                    WHERE session_id = ? AND archived_at IS NULL
                    ORDER BY order_index ASC
                    """,
                    (session_id,),
                )
            ]
            return session

    def get_session_meta_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ChatSession | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE id = ? AND owner_user_id = ?",
                (session_id, owner_user_id),
            ).fetchone()
        return _stored_session_from_row(row) if row is not None else None

    @staticmethod
    def _session_traces(conn: sqlite3.Connection, session_id: str) -> list[StoredTrace]:
        events = [
            _event_record_from_row(row).to_trace()
            for row in conn.execute(
                f"SELECT e.* {OWNED_SESSION_EVENTS_SQL} ORDER BY e.created_at, e.run_id, e.sequence", (session_id,)
            )
        ]
        if events or conn.execute("SELECT 1 FROM events WHERE session_id = ? LIMIT 1", (session_id,)).fetchone():
            return [trace for trace in events if not _is_internal_runtime_trace(trace)]
        return [
            StoredTrace(type=row["type"], payload=json.loads(row["payload"]), created_at=row["created_at"])
            for row in conn.execute(
                "SELECT type, payload, created_at FROM traces WHERE session_id = ? ORDER BY id", (session_id,)
            )
        ]

    @staticmethod
    def _sessions_with_counts_from_rows(rows: list[sqlite3.Row]) -> list[ChatSession]:
        sessions: list[ChatSession] = []
        for row in rows:
            session = _stored_session_from_row(row)
            session.messages = [StoredMessage(role="", content="")] * int(row["message_count"] or 0)
            session.files = [
                StoredFile(id="", name="", path="", mime_type="", size_bytes=0)
                for _ in range(int(row["file_count"] or 0))
            ]
            session.artifacts = [
                StoredFile(id="", name="", path="", mime_type="", size_bytes=0)
                for _ in range(int(row["artifact_count"] or 0))
            ]
            sessions.append(session)
        return sessions

    def _query_sessions_with_counts(
        self,
        *,
        owner_user_id: str | None = None,
        project_id: str | None = None,
    ) -> list[ChatSession]:
        clauses: list[str] = []
        params: list[str] = []
        if owner_user_id is not None:
            clauses.append("sessions.owner_user_id = ?")
            params.append(owner_user_id)
        if project_id is not None:
            clauses.append("sessions.project_id = ?")
            params.append(project_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connection_context() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    sessions.*,
                    (SELECT COUNT(*) FROM messages WHERE messages.session_id = sessions.id) AS message_count,
                    (SELECT COUNT(*) FROM files WHERE files.session_id = sessions.id AND files.kind = 'file') AS file_count,
                    (SELECT COUNT(*) FROM files WHERE files.session_id = sessions.id AND files.kind = 'artifact') AS artifact_count
                FROM sessions
                {where_sql}
                ORDER BY sessions.updated_at DESC, sessions.created_at DESC, sessions.id
                """,
                params,
            ).fetchall()
        return self._sessions_with_counts_from_rows(rows)

    def list_sessions(self, project_id: str | None = None) -> list[ChatSession]:
        return self._query_sessions_with_counts(project_id=project_id)

    def list_sessions_for_user(
        self, user_scope: UserScope | AuthenticatedUser | str, project_id: str | None = None
    ) -> list[ChatSession]:
        return self._query_sessions_with_counts(
            owner_user_id=_user_id_from_scope(user_scope),
            project_id=project_id,
        )

    def add_message(self, session_id: str, message: StoredMessage) -> None:
        with self._connection_context() as conn:
            self._add_message(conn, session_id, message)

    def _add_message(self, conn: sqlite3.Connection, session_id: str, message: StoredMessage) -> None:
        conn.execute(
            "INSERT INTO messages(session_id, role, content, created_at, run_id) VALUES (?, ?, ?, ?, ?)",
            (session_id, message.role, message.content, message.created_at, message.run_id),
        )
        self._touch(conn, session_id)

    def replace_messages_for_user(
        self,
        session_id: str,
        messages: list[StoredMessage],
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        expected_session: ChatSession,
    ) -> None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                (session_id, owner_user_id),
            ).fetchone()
            if existing is None:
                raise KeyError(session_id)
            if (
                conn.execute(
                    "SELECT 1 FROM runs WHERE session_id = ? AND status IN ('queued', 'running', 'awaiting_approval')",
                    (session_id,),
                ).fetchone()
                is not None
            ):
                raise ValueError("Session has an active run; wait for it to finish or cancel it before compacting.")
            _check_session_snapshot(conn, session_id, expected_session)
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM message_feedback WHERE session_id = ?", (session_id,))
            for message in messages:
                conn.execute(
                    "INSERT INTO messages(session_id, role, content, created_at, run_id) VALUES (?, ?, ?, ?, ?)",
                    (session_id, message.role, message.content, message.created_at, message.run_id),
                )
            self._touch(conn, session_id)

    def add_trace(self, session_id: str, trace: StoredTrace) -> None:
        with self._connection_context() as conn:
            conn.execute(
                "INSERT INTO traces(session_id, type, payload, created_at) VALUES (?, ?, ?, ?)",
                (session_id, trace.type, json.dumps(trace.payload, ensure_ascii=False), trace.created_at),
            )

    def is_current_registration(self, session: ChatSession, item: StoredFile) -> bool:
        """Recheck a staged file without loading the entire conversation for each copy."""
        with self._connection_context() as conn:
            return (
                conn.execute(
                    """
                SELECT 1 FROM files f JOIN sessions s ON f.session_id = s.id
                WHERE s.id = ? AND s.owner_user_id = ? AND s.created_at = ?
                  AND f.id = ? AND f.path = ? AND f.created_at = ?
                  AND f.size_bytes = ? AND COALESCE(f.sha256, '') = ?
                """,
                    (
                        session.id,
                        session.owner_user_id,
                        session.created_at,
                        item.id,
                        item.path,
                        item.created_at,
                        item.size_bytes,
                        item.sha256,
                    ),
                ).fetchone()
                is not None
            )

    def add_file(self, session_id: str, file: StoredFile, *, kind: str) -> None:
        with self._connection_context() as conn:
            self._add_file(conn, session_id, file, kind=kind)

    def _add_file(self, conn: sqlite3.Connection, session_id: str, file: StoredFile, *, kind: str) -> None:
        session = conn.execute("SELECT owner_user_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if session is None:
            raise KeyError(session_id)
        owner_user_id = session["owner_user_id"]
        existing_by_path = conn.execute(
            "SELECT id FROM files WHERE session_id = ? AND kind = ? AND path = ?",
            (session_id, kind, file.path),
        ).fetchone()
        existing_by_id = conn.execute(
            "SELECT id FROM files WHERE id = ? AND session_id = ? AND kind = ?",
            (file.id, session_id, kind),
        ).fetchone()
        if existing_by_id is not None and (existing_by_path is None or existing_by_path["id"] == file.id):
            cursor = conn.execute(
                """
                UPDATE files
                SET owner_user_id = ?, name = ?, path = ?, mime_type = ?, size_bytes = ?, sha256 = ?, created_at = ?
                WHERE id = ? AND session_id = ? AND kind = ?
                """,
                (
                    owner_user_id,
                    file.name,
                    file.path,
                    file.mime_type,
                    file.size_bytes,
                    file.sha256,
                    file.created_at,
                    file.id,
                    session_id,
                    kind,
                ),
            )
        else:
            file_id = existing_by_path["id"] if existing_by_path is not None else file.id
            cursor = conn.execute(
                """
                INSERT INTO files(id, session_id, owner_user_id, kind, name, path, mime_type, size_bytes, sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, kind, path) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    name = excluded.name,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    sha256 = excluded.sha256,
                    created_at = excluded.created_at
                """,
                (
                    file_id,
                    session_id,
                    owner_user_id,
                    kind,
                    file.name,
                    file.path,
                    file.mime_type,
                    file.size_bytes,
                    file.sha256,
                    file.created_at,
                ),
            )
        if cursor.rowcount != 1:
            raise sqlite3.IntegrityError("File registration was not saved")
        self._touch(conn, session_id)

    def add_file_for_user(
        self, session_id: str, file: StoredFile, *, kind: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        self.add_file(session_id, file, kind=kind)

    def add_files_for_user(
        self, session_id: str, files: list[StoredFile], user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        with self._connection_context() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute(
                "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                (session_id, _user_id_from_scope(user_scope)),
            ).fetchone():
                raise ValueError("session does not belong to user")
            for file in files:
                self._add_file(conn, session_id, file, kind="file")

    def save_cloned_session(self, session: ChatSession, note: str | None) -> None:
        with self._connection_context() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session.id,)).fetchone():
                raise ValueError("session already exists")
            self._save_session(conn, session)
            for message in session.messages:
                self._add_message(conn, session.id, message)
            for file in session.files:
                self._add_file(conn, session.id, file, kind="file")
            for artifact in session.artifacts:
                self._add_file(conn, session.id, artifact, kind="artifact")
            if note:
                conn.execute(
                    "INSERT INTO session_notes(session_id, owner_user_id, content, updated_at) VALUES (?, ?, ?, ?)",
                    (session.id, session.owner_user_id, note, _now()),
                )

    def delete_file_for_user(
        self, session_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None:
        return self._delete_session_file(session_id, file_id, _user_id_from_scope(user_scope), "file")

    def delete_artifact_for_user(
        self, session_id: str, artifact_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None:
        return self._delete_session_file(session_id, artifact_id, _user_id_from_scope(user_scope), "artifact")

    def _delete_session_file(self, session_id: str, file_id: str, owner_user_id: str, kind: str) -> StoredFile | None:
        identity = (file_id, session_id, owner_user_id, kind)
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT id, name, path, mime_type, size_bytes, sha256, created_at, owner_user_id, kind
                FROM files
                WHERE id = ? AND session_id = ? AND owner_user_id = ? AND kind = ?
                """,
                identity,
            ).fetchone()
            if row is None:
                return None
            stored_file, _ = _stored_file_from_row(row)
            cursor = conn.execute(
                "DELETE FROM files WHERE id = ? AND session_id = ? AND owner_user_id = ? AND kind = ?",
                identity,
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError("File registration was not deleted")
            self._touch(conn, session_id)
            return stored_file

    def save_replay(self, replay: StoredReplay) -> None:
        with self._connection_context() as conn:
            session = conn.execute("SELECT owner_user_id FROM sessions WHERE id = ?", (replay.session_id,)).fetchone()
            if session is not None:
                replay.owner_user_id = session["owner_user_id"]
            with conn:
                conn.execute(
                    """
                    INSERT INTO replay_snapshots(id, share_id, session_id, owner_user_id, snapshot, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        replay.id,
                        replay.share_id,
                        replay.session_id,
                        replay.owner_user_id,
                        json.dumps(replay.snapshot, ensure_ascii=False),
                        replay.created_at,
                    ),
                )

    def save_replay_for_user(self, replay: StoredReplay, user_scope: UserScope | AuthenticatedUser | str) -> None:
        if self.get_session_meta_for_user(replay.session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        replay.owner_user_id = _user_id_from_scope(user_scope)
        self.save_replay(replay)

    def get_replay(self, share_id: str) -> StoredReplay | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT * FROM replay_snapshots WHERE share_id = ? AND revoked_at IS NULL",
                (share_id,),
            ).fetchone()
            if row is None:
                return None
            return StoredReplay(
                id=row["id"],
                share_id=row["share_id"],
                session_id=row["session_id"],
                snapshot=json.loads(row["snapshot"]),
                created_at=row["created_at"],
                owner_user_id=row["owner_user_id"],
                revoked_at=row["revoked_at"] if "revoked_at" in row.keys() else None,
            )

    def list_replays_for_session(self, session_id: str) -> list[StoredReplay]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT * FROM replay_snapshots WHERE session_id = ? AND revoked_at IS NULL ORDER BY created_at DESC",
                (session_id,),
            ).fetchall()
            return [
                StoredReplay(
                    id=row["id"],
                    share_id=row["share_id"],
                    session_id=row["session_id"],
                    snapshot=json.loads(row["snapshot"]),
                    created_at=row["created_at"],
                    owner_user_id=row["owner_user_id"],
                    revoked_at=row["revoked_at"] if "revoked_at" in row.keys() else None,
                )
                for row in rows
            ]

    def list_replays_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> list[StoredReplay]:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            return []
        return self.list_replays_for_session(session_id)

    def revoke_replay_for_user(self, share_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            with conn:
                result = conn.execute(
                    """
                    UPDATE replay_snapshots
                    SET revoked_at = ?
                    WHERE share_id = ? AND owner_user_id = ? AND revoked_at IS NULL
                    """,
                    (_now(), share_id, user_id),
                )
                return result.rowcount == 1

    def delete_session(self, session_id: str) -> bool:
        return self._delete_session_where(session_id)

    def delete_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        return self._delete_session_where(session_id, owner_user_id=_user_id_from_scope(user_scope))

    def _delete_session_where(self, session_id: str, *, owner_user_id: str | None = None) -> bool:
        with self._connection_context() as conn:
            with conn:
                # Serialize the check and deletion with concurrent run admission.
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE")
                if owner_user_id is None:
                    existing = conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone()
                else:
                    existing = conn.execute(
                        "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                        (session_id, owner_user_id),
                    ).fetchone()
                if existing is None:
                    return False
                if (
                    conn.execute(
                        "SELECT 1 FROM runs WHERE session_id = ? AND status IN ('queued', 'running', 'awaiting_approval')",
                        (session_id,),
                    ).fetchone()
                    is not None
                ):
                    raise ValueError("Session has an active run; stop it before deleting.")
                for table in (
                    "messages",
                    "message_feedback",
                    "session_notes",
                    "traces",
                    "files",
                    "plan_steps",
                    "plan_approvals",
                    "replay_snapshots",
                    "events",
                    "runs",
                    "research_contracts",
                    "dataset_manifests",
                    "validation_results",
                    "claims",
                    "evidences",
                    "research_briefs",
                    "critic_reviews",
                    "scientist_signoffs",
                    "scientific_memories",
                ):
                    conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                return True

    def update_session_timestamp(self, session_id: str) -> None:
        with self._connection_context() as conn:
            self._touch(conn, session_id)

    def update_session_title(self, session_id: str, title: str) -> None:
        with self._connection_context() as conn:
            conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (title, _now(), session_id))

    def save_template(
        self,
        template_id: str,
        owner_user_id: str,
        title: str,
        description: str,
        prompt: str,
        category: str | None = None,
        is_builtin: bool = False,
    ) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute(
                """INSERT INTO task_templates (id, owner_user_id, title, description, prompt, category, is_builtin, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title=?, description=?, prompt=?, category=?, updated_at=?""",
                (
                    template_id,
                    owner_user_id,
                    title,
                    description,
                    prompt,
                    category,
                    1 if is_builtin else 0,
                    now,
                    now,
                    title,
                    description,
                    prompt,
                    category,
                    now,
                ),
            )

    def list_templates(self, owner_user_id: str | None = None) -> list[dict[str, str]]:
        with self._connection_context() as conn:
            if owner_user_id:
                rows = conn.execute(
                    "SELECT id, owner_user_id, title, description, prompt, category, is_builtin, created_at FROM task_templates WHERE owner_user_id = ? OR is_builtin = 1 ORDER BY created_at DESC",
                    (owner_user_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, owner_user_id, title, description, prompt, category, is_builtin, created_at FROM task_templates ORDER BY created_at DESC"
                ).fetchall()
            return [
                {
                    "id": r["id"],
                    "owner_user_id": r["owner_user_id"],
                    "title": r["title"],
                    "description": r["description"] or "",
                    "prompt": r["prompt"],
                    "category": r["category"] or "",
                    "is_builtin": str(bool(r["is_builtin"])).lower(),
                    "created_at": r["created_at"],
                }
                for r in rows
            ]

    def get_template(self, template_id: str, owner_user_id: str | None = None) -> dict[str, str] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT id, owner_user_id, title, description, prompt, category, is_builtin, created_at FROM task_templates WHERE id = ?",
                (template_id,),
            ).fetchone()
            if row is None:
                return None
            if owner_user_id and row["owner_user_id"] != owner_user_id and not row["is_builtin"]:
                return None
            return {
                "id": row["id"],
                "owner_user_id": row["owner_user_id"],
                "title": row["title"],
                "description": row["description"] or "",
                "prompt": row["prompt"],
                "category": row["category"] or "",
                "is_builtin": str(bool(row["is_builtin"])).lower(),
                "created_at": row["created_at"],
            }

    def delete_template(self, template_id: str, owner_user_id: str) -> bool:
        with self._connection_context() as conn:
            result = conn.execute(
                "DELETE FROM task_templates WHERE id = ? AND owner_user_id = ? AND is_builtin = 0",
                (template_id, owner_user_id),
            )
            return result.rowcount > 0

    def _touch(self, conn: sqlite3.Connection, session_id: str) -> None:
        conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (_now(), session_id))
