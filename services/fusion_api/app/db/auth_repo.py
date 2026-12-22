from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import AbstractContextManager, nullcontext
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from services.fusion_api.app.main_models import (
    DEFAULT_DISABLED_USER_ID,
    DEFAULT_PROJECT_DESCRIPTION,
    DEFAULT_PROJECT_ID,
    DEFAULT_PROJECT_TITLE,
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
    _now,
    default_project_id_for_user,
)
from services.fusion_api.app.db.base import _user_session_from_row


class AuthRepoMixin:
    def create_user(self, user_id: str, username: str, email: str | None, display_name: str, password_hash: str) -> bool:
        now = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                """INSERT OR IGNORE INTO users (id, email, username, display_name, password_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, email, username, display_name, password_hash, now, now),
            )
            return result.rowcount == 1

    def upsert_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool:
        now = _now()
        with self._connection_context() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO users (id, email, username, display_name, password_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        email = excluded.email,
                        username = excluded.username,
                        display_name = excluded.display_name,
                        password_hash = excluded.password_hash,
                        disabled_at = NULL,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, email, username, display_name, password_hash, now, now),
                )
            except sqlite3.IntegrityError:
                return False
            return True

    def get_user_by_username(self, username: str) -> dict[str, str] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT id, email, username, display_name, password_hash FROM users WHERE username = ? AND disabled_at IS NULL",
                (username,),
            ).fetchone()
            if row is None:
                return None
            return {
                "id": row["id"],
                "email": row["email"],
                "username": row["username"],
                "display_name": row["display_name"],
                "password_hash": row["password_hash"],
            }

    def get_user_by_id(self, user_id: str) -> dict[str, str] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT id, email, username, display_name, password_hash FROM users WHERE id = ? AND disabled_at IS NULL",
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "id": row["id"],
                "email": row["email"],
                "username": row["username"],
                "display_name": row["display_name"],
                "password_hash": row["password_hash"],
            }

    def save_user_session(self, session: UserSessionRecord) -> None:
        with self._connection_context() as conn:
            conn.execute("DELETE FROM user_sessions WHERE expires_at <= ?", (_now(),))
            conn.execute(
                """
                INSERT INTO user_sessions(
                    id, user_id, csrf_token_hash, created_at, last_seen_at,
                    expires_at, revoked_at, user_agent, ip_prefix
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.id,
                    session.user_id,
                    session.csrf_token_hash,
                    session.created_at,
                    session.last_seen_at,
                    session.expires_at,
                    session.revoked_at,
                    session.user_agent,
                    session.ip_prefix,
                ),
            )

    def get_user_session(self, session_id: str) -> UserSessionRecord | None:
        now = _now()
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT * FROM user_sessions
                WHERE id = ? AND revoked_at IS NULL AND expires_at > ?
                """,
                (session_id, now),
            ).fetchone()
            if row is None:
                return None
            session = _user_session_from_row(row)
            should_update = True
            try:
                last_seen_dt = datetime.fromisoformat(str(row["last_seen_at"]))
                if last_seen_dt.tzinfo is None:
                    last_seen_dt = last_seen_dt.replace(tzinfo=UTC)
                now_dt = datetime.fromisoformat(now)
                if now_dt.tzinfo is None:
                    now_dt = now_dt.replace(tzinfo=UTC)
                should_update = (now_dt - last_seen_dt).total_seconds() >= 60
            except (TypeError, ValueError):
                should_update = True
            if should_update:
                conn.execute("UPDATE user_sessions SET last_seen_at = ? WHERE id = ?", (now, session_id))
                session.last_seen_at = now
            return session

    def update_user_session_csrf(self, session_id: str, csrf_token_hash: str) -> bool:
        now = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                """
                UPDATE user_sessions SET csrf_token_hash = ?, last_seen_at = ?
                WHERE id = ? AND revoked_at IS NULL AND expires_at > ?
                """,
                (csrf_token_hash, now, session_id, now),
            )
            return result.rowcount == 1

    def revoke_user_session(self, session_id: str) -> bool:
        revoked_at = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (revoked_at, session_id),
            )
            return result.rowcount == 1

    def revoke_user_sessions_for_user(self, user_id: str) -> int:
        revoked_at = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (revoked_at, user_id),
            )
            return result.rowcount

    def record_audit(self, user_id: str, action: str, resource_type: str | None = None, resource_id: str | None = None, ip_address: str | None = None) -> None:
        with self._connection_context() as conn:
            conn.execute(
                "INSERT INTO audit_log (user_id, action, resource_type, resource_id, ip_address, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, action, resource_type, resource_id, ip_address, _now()),
            )

    def list_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, str]]:
        with self._connection_context() as conn:
            if user_id:
                rows = conn.execute(
                    "SELECT user_id, action, resource_type, resource_id, ip_address, created_at FROM audit_log WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT user_id, action, resource_type, resource_id, ip_address, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [
                {
                    'user_id': row['user_id'],
                    'action': row['action'],
                    'resource_type': row['resource_type'] or '',
                    'resource_id': row['resource_id'] or '',
                    'ip_address': row['ip_address'] or '',
                    'created_at': row['created_at'],
                }
                for row in rows
            ]

