from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import uuid4

from services.fusion_api.app.db.base import _stored_file_from_row, _user_id_from_scope
from services.fusion_api.app.main_models import AuthenticatedUser, StoredFile, UserScope, _now

if TYPE_CHECKING:
    import sqlite3

DEFAULT_USER_PREFERENCES: dict[str, Any] = {
    "preferred_language": "auto",
    "plot_format": "png",
    "theme_mode": "paper",
    "color_scheme": "light",
    "ui_locale": "zh",
}


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _snippet(text: str, query: str, radius: int = 48) -> str:
    compact = " ".join(text.split())
    if not query:
        return compact[: radius * 2]
    idx = compact.lower().find(query.lower())
    if idx < 0:
        return compact[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(compact), idx + len(query) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


def _balance_search_results(
    task_results: list[dict[str, Any]],
    file_results: list[dict[str, Any]],
    project_results: list[dict[str, Any]],
    *,
    scope: str,
    limit: int,
) -> list[dict[str, Any]]:
    if scope != "all":
        merged = task_results + file_results + project_results
        return merged[:limit]
    buckets = [bucket for bucket in (task_results, file_results, project_results) if bucket]
    if not buckets:
        return []
    # Reserve fair shares across non-empty scopes so high-volume tasks cannot starve files or projects.
    base_share = max(1, limit // len(buckets))
    chosen: list[dict[str, Any]] = []
    leftovers: list[dict[str, Any]] = []
    for bucket in buckets:
        chosen.extend(bucket[:base_share])
        leftovers.extend(bucket[base_share:])
    if len(chosen) < limit and leftovers:
        chosen.extend(leftovers[: limit - len(chosen)])
    return chosen[:limit]


class WorkbenchRepoMixin:
    """SQLite persistence for Step 2 workbench features (notes, feedback, shared drive, search, prefs, skills)."""

    def delete_artifact_for_user(
        self, session_id: str, artifact_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            row = conn.execute(
                """
                SELECT id, name, path, mime_type, size_bytes, sha256, created_at, owner_user_id, kind
                FROM files
                WHERE id = ? AND session_id = ? AND owner_user_id = ? AND kind = 'artifact'
                """,
                (artifact_id, session_id, owner_user_id),
            ).fetchone()
            if row is None:
                return None
            stored_file, _ = _stored_file_from_row(row)
            conn.execute(
                "DELETE FROM files WHERE id = ? AND session_id = ? AND owner_user_id = ? AND kind = 'artifact'",
                (artifact_id, session_id, owner_user_id),
            )
            self._touch(conn, session_id)
            return stored_file

    # --- Session Notes ---

    def get_session_note_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                    (session_id, owner_user_id),
                ).fetchone()
                is None
            ):
                return None
            row = conn.execute(
                "SELECT session_id, content, updated_at FROM session_notes WHERE session_id = ? AND owner_user_id = ?",
                (session_id, owner_user_id),
            ).fetchone()
            if row is None:
                return {"session_id": session_id, "content": "", "updated_at": None}
            return {
                "session_id": row["session_id"],
                "content": row["content"],
                "updated_at": row["updated_at"],
            }

    def save_session_note_for_user(
        self, session_id: str, content: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        now = _now()
        with self._connection_context() as conn, conn:
            if (
                conn.execute(
                    "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                    (session_id, owner_user_id),
                ).fetchone()
                is None
            ):
                raise KeyError(session_id)
            conn.execute(
                """
                INSERT INTO session_notes(session_id, owner_user_id, content, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    content = excluded.content,
                    updated_at = excluded.updated_at
                WHERE session_notes.owner_user_id = excluded.owner_user_id
                """,
                (session_id, owner_user_id, content, now),
            )
            self._touch(conn, session_id)
        return {"session_id": session_id, "content": content, "updated_at": now}

    # --- Message Feedback ---

    def upsert_message_feedback_for_user(
        self,
        session_id: str,
        message_index: int,
        rating: str,
        comment: str | None,
        user_scope: UserScope | AuthenticatedUser | str,
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        now = _now()
        feedback_id = f"fb-{uuid4().hex[:16]}"
        with self._connection_context() as conn, conn:
            if (
                conn.execute(
                    "SELECT 1 FROM sessions WHERE id = ? AND owner_user_id = ?",
                    (session_id, owner_user_id),
                ).fetchone()
                is None
            ):
                raise KeyError(session_id)
            conn.execute(
                """
                INSERT INTO message_feedback(
                    id, session_id, message_index, owner_user_id, rating, comment, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, message_index, owner_user_id) DO UPDATE SET
                    rating = excluded.rating,
                    comment = excluded.comment,
                    updated_at = excluded.updated_at
                """,
                (feedback_id, session_id, message_index, owner_user_id, rating, comment, now, now),
            )
            row = conn.execute(
                """
                SELECT id, session_id, message_index, rating, comment, created_at, updated_at
                FROM message_feedback
                WHERE session_id = ? AND message_index = ? AND owner_user_id = ?
                """,
                (session_id, message_index, owner_user_id),
            ).fetchone()
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "message_index": int(row["message_index"]),
            "rating": row["rating"],
            "comment": row["comment"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete_message_feedback_for_user(
        self, session_id: str, message_index: int, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            result = conn.execute(
                """
                DELETE FROM message_feedback
                WHERE session_id = ? AND message_index = ? AND owner_user_id = ?
                """,
                (session_id, message_index, owner_user_id),
            )
            return result.rowcount > 0

    def list_message_feedback_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[int, dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, message_index, rating, comment, created_at, updated_at
                FROM message_feedback
                WHERE session_id = ? AND owner_user_id = ?
                ORDER BY message_index ASC
                """,
                (session_id, owner_user_id),
            ).fetchall()
        return {
            int(row["message_index"]): {
                "id": row["id"],
                "session_id": row["session_id"],
                "message_index": int(row["message_index"]),
                "rating": row["rating"],
                "comment": row["comment"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        }

    # --- Project-Scoped Shared Drive ---

    @staticmethod
    def _project_file_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "category": row["category"],
            "name": row["name"],
            "path": row["path"],
            "mime_type": row["mime_type"],
            "size_bytes": int(row["size_bytes"]),
            "sha256": row["sha256"] or "",
            "source_session_id": row["source_session_id"],
            "source_file_id": row["source_file_id"],
            "source_kind": row["source_kind"],
            "created_at": row["created_at"],
        }

    def save_project_file_for_user(
        self, record: dict[str, Any], user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        now = record.get("created_at") or _now()
        with self._connection_context() as conn, conn:
            if (
                conn.execute(
                    "SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ? AND archived_at IS NULL",
                    (record["project_id"], owner_user_id),
                ).fetchone()
                is None
            ):
                raise KeyError(record["project_id"])
            existing = conn.execute(
                "SELECT id FROM project_files WHERE project_id = ? AND category = ? AND path = ?",
                (record["project_id"], record["category"], record["path"]),
            ).fetchone()
            file_id = existing["id"] if existing is not None else record["id"]
            conn.execute(
                """
                INSERT INTO project_files(
                    id, project_id, owner_user_id, category, name, path, mime_type,
                    size_bytes, sha256, source_session_id, source_file_id, source_kind, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, category, path) DO UPDATE SET
                    owner_user_id = excluded.owner_user_id,
                    name = excluded.name,
                    mime_type = excluded.mime_type,
                    size_bytes = excluded.size_bytes,
                    sha256 = excluded.sha256,
                    source_session_id = excluded.source_session_id,
                    source_file_id = excluded.source_file_id,
                    source_kind = excluded.source_kind,
                    created_at = excluded.created_at
                """,
                (
                    file_id,
                    record["project_id"],
                    owner_user_id,
                    record["category"],
                    record["name"],
                    record["path"],
                    record["mime_type"],
                    int(record["size_bytes"]),
                    record.get("sha256", ""),
                    record.get("source_session_id"),
                    record.get("source_file_id"),
                    record.get("source_kind"),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM project_files WHERE id = ?", (file_id,)).fetchone()
        return self._project_file_from_row(row)

    def list_project_files_for_user(
        self,
        project_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        clauses = ["project_id = ?", "owner_user_id = ?"]
        params: list[Any] = [project_id, owner_user_id]
        if category:
            clauses.append("category = ?")
            params.append(category)
        with self._connection_context() as conn:
            rows = conn.execute(
                f"SELECT * FROM project_files WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, id DESC",
                params,
            ).fetchall()
        return [self._project_file_from_row(row) for row in rows]

    def get_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT * FROM project_files WHERE id = ? AND project_id = ? AND owner_user_id = ?",
                (file_id, project_id, owner_user_id),
            ).fetchone()
        return self._project_file_from_row(row) if row is not None else None

    def delete_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            row = conn.execute(
                "SELECT * FROM project_files WHERE id = ? AND project_id = ? AND owner_user_id = ?",
                (file_id, project_id, owner_user_id),
            ).fetchone()
            if row is None:
                return None
            record = self._project_file_from_row(row)
            conn.execute(
                "DELETE FROM project_files WHERE id = ? AND project_id = ? AND owner_user_id = ?",
                (file_id, project_id, owner_user_id),
            )
            return record

    # --- User Preferences ---

    def get_user_preferences(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, Any]:
        user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute("SELECT * FROM user_preferences WHERE user_id = ?", (user_id,)).fetchone()
        if row is None:
            return {**DEFAULT_USER_PREFERENCES, "updated_at": None}
        raw_theme = str(row["theme_mode"] or "paper")
        theme_mode = "slate" if raw_theme == "slate" else "paper"
        return {
            "preferred_language": row["preferred_language"],
            "plot_format": row["plot_format"],
            "theme_mode": theme_mode,
            "color_scheme": row["color_scheme"],
            "ui_locale": row["ui_locale"],
            "updated_at": row["updated_at"],
        }

    def get_project_overview_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            proj = conn.execute(
                "SELECT id FROM projects WHERE id = ? AND owner_user_id = ? AND archived_at IS NULL",
                (project_id, owner_user_id),
            ).fetchone()
            if proj is None:
                return None
            file_rows = conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM project_files WHERE project_id = ? AND owner_user_id = ? GROUP BY category",
                (project_id, owner_user_id),
            ).fetchall()
            counts_by_cat = {str(r["category"]): int(r["cnt"]) for r in file_rows}
            upload_files = counts_by_cat.get("uploads", 0)
            result_files = counts_by_cat.get("results", 0)

            tasks_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM sessions WHERE project_id = ? AND owner_user_id = ?",
                    (project_id, owner_user_id),
                ).fetchone()[0]
            )
            run_rows = conn.execute(
                """
                SELECT r.metadata
                FROM runs r
                JOIN sessions s ON s.id = r.session_id
                WHERE s.project_id = ? AND s.owner_user_id = ? AND r.status = 'completed'
                """,
                (project_id, owner_user_id),
            ).fetchall()
            governed_runs_count = 0
            signed_reports_count = 0
            import json as _json

            for rr in run_rows:
                try:
                    meta = _json.loads(rr["metadata"] or "{}")
                except Exception:
                    meta = {}
                if isinstance(meta.get("governance"), dict) and isinstance(meta["governance"].get("report"), dict):
                    governed_runs_count += 1
                    if isinstance(meta.get("signoff"), dict):
                        signed_reports_count += 1

            mem_rows = conn.execute(
                "SELECT approved_by FROM scientific_memories WHERE project_id = ?",
                (project_id,),
            ).fetchall()
            total_memories = len(mem_rows)
            approved_memories = sum(1 for mr in mem_rows if mr["approved_by"])

        return {
            "project_id": project_id,
            "shared_files_count": upload_files + result_files,
            "upload_files_count": upload_files,
            "result_files_count": result_files,
            "tasks_count": tasks_count,
            "governed_runs_count": governed_runs_count,
            "signed_reports_count": signed_reports_count,
            "approved_memories_count": approved_memories,
            "total_memories_count": total_memories,
        }

    def save_user_preferences(
        self, user_scope: UserScope | AuthenticatedUser | str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        user_id = _user_id_from_scope(user_scope)
        current = self.get_user_preferences(user_id)
        merged = {
            "preferred_language": updates.get("preferred_language", current["preferred_language"]),
            "plot_format": updates.get("plot_format", current["plot_format"]),
            "theme_mode": updates.get("theme_mode", current["theme_mode"]),
            "color_scheme": updates.get("color_scheme", current["color_scheme"]),
            "ui_locale": updates.get("ui_locale", current["ui_locale"]),
        }
        now = _now()
        with self._connection_context() as conn, conn:
            conn.execute(
                """
                INSERT INTO user_preferences(
                    user_id, preferred_language, plot_format, theme_mode, color_scheme, ui_locale, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    preferred_language = excluded.preferred_language,
                    plot_format = excluded.plot_format,
                    theme_mode = excluded.theme_mode,
                    color_scheme = excluded.color_scheme,
                    ui_locale = excluded.ui_locale,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    merged["preferred_language"],
                    merged["plot_format"],
                    merged["theme_mode"],
                    merged["color_scheme"],
                    merged["ui_locale"],
                    now,
                ),
            )
        return {**merged, "updated_at": now}

    # --- Custom Instructions ---

    @staticmethod
    def _instruction_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "content": row["content"],
            "enabled": bool(row["enabled"]),
            "order_index": int(row["order_index"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_custom_instructions(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            rows = conn.execute(
                """
                SELECT * FROM custom_instructions
                WHERE owner_user_id = ?
                ORDER BY order_index ASC, created_at ASC, id ASC
                """,
                (owner_user_id,),
            ).fetchall()
        return [self._instruction_from_row(row) for row in rows]

    def create_custom_instruction(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        title: str,
        content: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        instruction_id = f"inst-{uuid4().hex[:12]}"
        now = _now()
        with self._connection_context() as conn, conn:
            next_order = conn.execute(
                "SELECT COALESCE(MAX(order_index), -1) + 1 FROM custom_instructions WHERE owner_user_id = ?",
                (owner_user_id,),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO custom_instructions(
                    id, owner_user_id, title, content, enabled, order_index, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (instruction_id, owner_user_id, title, content, 1 if enabled else 0, int(next_order), now, now),
            )
            row = conn.execute("SELECT * FROM custom_instructions WHERE id = ?", (instruction_id,)).fetchone()
        return self._instruction_from_row(row)

    def update_custom_instruction(
        self,
        instruction_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        now = _now()
        with self._connection_context() as conn, conn:
            row = conn.execute(
                "SELECT * FROM custom_instructions WHERE id = ? AND owner_user_id = ?",
                (instruction_id, owner_user_id),
            ).fetchone()
            if row is None:
                return None
            title = updates.get("title", row["title"])
            content = updates.get("content", row["content"])
            enabled = 1 if updates.get("enabled", bool(row["enabled"])) else 0
            order_index = int(updates.get("order_index", row["order_index"]))
            conn.execute(
                """
                UPDATE custom_instructions
                SET title = ?, content = ?, enabled = ?, order_index = ?, updated_at = ?
                WHERE id = ? AND owner_user_id = ?
                """,
                (title, content, enabled, order_index, now, instruction_id, owner_user_id),
            )
            updated = conn.execute("SELECT * FROM custom_instructions WHERE id = ?", (instruction_id,)).fetchone()
        return self._instruction_from_row(updated)

    def delete_custom_instruction(self, instruction_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            result = conn.execute(
                "DELETE FROM custom_instructions WHERE id = ? AND owner_user_id = ?",
                (instruction_id, owner_user_id),
            )
            return result.rowcount > 0

    # --- Skills Hub CRUD & Overrides ---

    @staticmethod
    def _user_skill_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "description": row["description"] or "",
            "category": row["category"] or "Custom",
            "content": row["content"],
            "enabled": bool(row["enabled"]),
            "source": "custom",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_user_skills(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT * FROM user_skills WHERE owner_user_id = ? ORDER BY updated_at DESC, name ASC",
                (owner_user_id,),
            ).fetchall()
        return [self._user_skill_from_row(row) for row in rows]

    def get_user_skill(self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT * FROM user_skills WHERE id = ? AND owner_user_id = ?",
                (skill_id, owner_user_id),
            ).fetchone()
        return self._user_skill_from_row(row) if row is not None else None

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
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        skill_id = f"skill-{uuid4().hex[:12]}"
        now = _now()
        with self._connection_context() as conn, conn:
            conn.execute(
                """
                INSERT INTO user_skills(
                    id, owner_user_id, slug, name, description, category, content, enabled, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (skill_id, owner_user_id, slug, name, description, category, content, 1 if enabled else 0, now, now),
            )
            row = conn.execute("SELECT * FROM user_skills WHERE id = ?", (skill_id,)).fetchone()
        return self._user_skill_from_row(row)

    def update_user_skill(
        self,
        skill_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        now = _now()
        with self._connection_context() as conn, conn:
            row = conn.execute(
                "SELECT * FROM user_skills WHERE id = ? AND owner_user_id = ?",
                (skill_id, owner_user_id),
            ).fetchone()
            if row is None:
                return None
            slug = updates.get("slug", row["slug"])
            name = updates.get("name", row["name"])
            description = updates.get("description", row["description"])
            category = updates.get("category", row["category"])
            content = updates.get("content", row["content"])
            enabled = 1 if updates.get("enabled", bool(row["enabled"])) else 0
            conn.execute(
                """
                UPDATE user_skills
                SET slug = ?, name = ?, description = ?, category = ?, content = ?, enabled = ?, updated_at = ?
                WHERE id = ? AND owner_user_id = ?
                """,
                (slug, name, description, category, content, enabled, now, skill_id, owner_user_id),
            )
            updated = conn.execute("SELECT * FROM user_skills WHERE id = ?", (skill_id,)).fetchone()
        return self._user_skill_from_row(updated)

    def delete_user_skill(self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn, conn:
            result = conn.execute(
                "DELETE FROM user_skills WHERE id = ? AND owner_user_id = ?",
                (skill_id, owner_user_id),
            )
            return result.rowcount > 0

    def get_user_skill_overrides(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, bool]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT skill_id, enabled FROM user_skill_overrides WHERE owner_user_id = ?",
                (owner_user_id,),
            ).fetchall()
        return {str(row["skill_id"]): bool(row["enabled"]) for row in rows}

    def set_user_skill_override(
        self, skill_id: str, enabled: bool, user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        owner_user_id = _user_id_from_scope(user_scope)
        now = _now()
        with self._connection_context() as conn, conn:
            conn.execute(
                """
                INSERT INTO user_skill_overrides(owner_user_id, skill_id, enabled, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(owner_user_id, skill_id) DO UPDATE SET
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (owner_user_id, skill_id, 1 if enabled else 0, now),
            )

    # --- Global Search ---

    def search_for_user(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        query: str,
        scope: str = "all",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        clean_q = query.strip()
        pattern = f"%{_escape_like(clean_q)}%"
        capped = max(1, min(limit, 100))
        task_results: list[dict[str, Any]] = []
        file_results: list[dict[str, Any]] = []
        project_results: list[dict[str, Any]] = []
        seen_sessions: set[str] = set()

        with self._connection_context() as conn:
            if scope in {"all", "task"}:
                if clean_q:
                    rows = conn.execute(
                        """
                        SELECT s.id, s.project_id, s.title, s.updated_at
                        FROM sessions s
                        WHERE s.owner_user_id = ?
                          AND (COALESCE(s.title, '') LIKE ? ESCAPE '\\' OR s.id LIKE ? ESCAPE '\\')
                        ORDER BY s.updated_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, pattern, pattern, capped),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT s.id, s.project_id, s.title, s.updated_at
                        FROM sessions s
                        WHERE s.owner_user_id = ?
                        ORDER BY s.updated_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, capped),
                    ).fetchall()
                for row in rows:
                    seen_sessions.add(row["id"])
                    task_results.append(
                        {
                            "key": f"task_{row['id']}",
                            "scope": "task",
                            "id": row["id"],
                            "title": row["title"] or row["id"],
                            "subtitle": row["id"],
                            "project_id": row["project_id"],
                            "session_id": row["id"],
                            "updated_at": row["updated_at"],
                            "match_snippet": None,
                        }
                    )
                if clean_q and len(task_results) < capped:
                    msg_rows = conn.execute(
                        """
                        SELECT s.id, s.project_id, s.title, s.updated_at, m.content
                        FROM messages m
                        JOIN sessions s ON s.id = m.session_id
                        WHERE s.owner_user_id = ?
                          AND m.content LIKE ? ESCAPE '\\'
                        ORDER BY s.updated_at DESC, m.id DESC
                        LIMIT ?
                        """,
                        (owner_user_id, pattern, capped),
                    ).fetchall()
                    for row in msg_rows:
                        if row["id"] in seen_sessions:
                            continue
                        seen_sessions.add(row["id"])
                        task_results.append(
                            {
                                "key": f"task_{row['id']}",
                                "scope": "task",
                                "id": row["id"],
                                "title": row["title"] or row["id"],
                                "subtitle": row["id"],
                                "project_id": row["project_id"],
                                "session_id": row["id"],
                                "updated_at": row["updated_at"],
                                "match_snippet": _snippet(row["content"], clean_q),
                            }
                        )
                        if len(task_results) >= capped:
                            break
                if clean_q and len(task_results) < capped:
                    note_rows = conn.execute(
                        """
                        SELECT s.id, s.project_id, s.title, s.updated_at, n.content
                        FROM session_notes n
                        JOIN sessions s ON s.id = n.session_id
                        WHERE n.owner_user_id = ? AND s.owner_user_id = ?
                          AND n.content LIKE ? ESCAPE '\\'
                        ORDER BY n.updated_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, owner_user_id, pattern, capped),
                    ).fetchall()
                    for row in note_rows:
                        if row["id"] in seen_sessions:
                            continue
                        seen_sessions.add(row["id"])
                        task_results.append(
                            {
                                "key": f"task_{row['id']}",
                                "scope": "task",
                                "id": row["id"],
                                "title": row["title"] or row["id"],
                                "subtitle": row["id"],
                                "project_id": row["project_id"],
                                "session_id": row["id"],
                                "updated_at": row["updated_at"],
                                "match_snippet": _snippet(row["content"], clean_q),
                            }
                        )
                        if len(task_results) >= capped:
                            break

            if scope in {"all", "file"}:
                if clean_q:
                    file_rows = conn.execute(
                        """
                        SELECT f.id, f.session_id, s.project_id, COALESCE(s.title, s.id) AS session_title, f.kind, f.name, f.path, f.created_at
                        FROM files f
                        JOIN sessions s ON s.id = f.session_id
                        WHERE f.owner_user_id = ? AND s.owner_user_id = ?
                          AND (f.name LIKE ? ESCAPE '\\' OR f.path LIKE ? ESCAPE '\\')
                        ORDER BY f.created_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, owner_user_id, pattern, pattern, capped),
                    ).fetchall()
                    pf_rows = conn.execute(
                        """
                        SELECT pf.id, pf.project_id, COALESCE(p.title, pf.project_id) AS project_title, pf.category, pf.name, pf.path, pf.created_at
                        FROM project_files pf
                        LEFT JOIN projects p ON p.id = pf.project_id
                        WHERE pf.owner_user_id = ?
                          AND (pf.name LIKE ? ESCAPE '\\' OR pf.path LIKE ? ESCAPE '\\')
                        ORDER BY pf.created_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, pattern, pattern, capped),
                    ).fetchall()
                else:
                    file_rows = conn.execute(
                        """
                        SELECT f.id, f.session_id, s.project_id, COALESCE(s.title, s.id) AS session_title, f.kind, f.name, f.path, f.created_at
                        FROM files f
                        JOIN sessions s ON s.id = f.session_id
                        WHERE f.owner_user_id = ? AND s.owner_user_id = ?
                        ORDER BY f.created_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, owner_user_id, capped),
                    ).fetchall()
                    pf_rows = conn.execute(
                        """
                        SELECT pf.id, pf.project_id, COALESCE(p.title, pf.project_id) AS project_title, pf.category, pf.name, pf.path, pf.created_at
                        FROM project_files pf
                        LEFT JOIN projects p ON p.id = pf.project_id
                        WHERE pf.owner_user_id = ?
                        ORDER BY pf.created_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, capped),
                    ).fetchall()
                for row in file_rows:
                    sess_title = str(row["session_title"] or row["session_id"])
                    file_results.append(
                        {
                            "key": f"{row['kind']}_{row['id']}",
                            "scope": "file",
                            "id": row["id"],
                            "title": row["name"],
                            "subtitle": row["path"],
                            "context_title": sess_title,
                            "project_id": row["project_id"],
                            "session_id": row["session_id"],
                            "file_id": row["id"],
                            "file_kind": row["kind"],
                            "project_file_id": None,
                            "path": row["path"],
                            "updated_at": row["created_at"],
                            "match_snippet": None,
                        }
                    )
                for row in pf_rows:
                    rel_path = str(row["path"])
                    cat = str(row["category"])
                    proj_title = str(row["project_title"] or row["project_id"])
                    norm_path = rel_path if rel_path.startswith(f"{cat}/") else f"{cat}/{rel_path}"
                    file_results.append(
                        {
                            "key": f"pfile_{row['id']}",
                            "scope": "file",
                            "id": row["id"],
                            "title": row["name"],
                            "subtitle": norm_path,
                            "context_title": proj_title,
                            "project_id": row["project_id"],
                            "session_id": None,
                            "file_id": None,
                            "file_kind": "project_file",
                            "project_file_id": row["id"],
                            "path": rel_path,
                            "updated_at": row["created_at"],
                            "match_snippet": None,
                        }
                    )
                file_results.sort(key=lambda item: item["updated_at"] or "", reverse=True)

            if scope in {"all", "project"}:
                if clean_q:
                    proj_rows = conn.execute(
                        """
                        SELECT id, title, description, updated_at
                        FROM projects
                        WHERE owner_user_id = ? AND archived_at IS NULL
                          AND (title LIKE ? ESCAPE '\\' OR COALESCE(description, '') LIKE ? ESCAPE '\\' OR id LIKE ? ESCAPE '\\')
                        ORDER BY updated_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, pattern, pattern, pattern, capped),
                    ).fetchall()
                else:
                    proj_rows = conn.execute(
                        """
                        SELECT id, title, description, updated_at
                        FROM projects
                        WHERE owner_user_id = ? AND archived_at IS NULL
                        ORDER BY updated_at DESC
                        LIMIT ?
                        """,
                        (owner_user_id, capped),
                    ).fetchall()
                for row in proj_rows:
                    project_results.append(
                        {
                            "key": f"project_{row['id']}",
                            "scope": "project",
                            "id": row["id"],
                            "title": row["title"],
                            "subtitle": row["description"] or row["id"],
                            "project_id": row["id"],
                            "session_id": None,
                            "updated_at": row["updated_at"],
                            "match_snippet": None,
                        }
                    )

        return _balance_search_results(task_results, file_results, project_results, scope=scope, limit=capped)
