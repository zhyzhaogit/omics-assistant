from __future__ import annotations

import sqlite3
import threading
from copy import deepcopy
from typing import Any
from uuid import uuid4

from services.fusion_api.app.db.base import (
    FusionStorage,
    _canonical_run_snapshot,
    _is_internal_runtime_trace,
    _user_id_from_scope,
    _validate_run_snapshot_write,
)
from services.fusion_api.app.main_models import (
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


class MemoryFusionStorage(FusionStorage):
    def __init__(self) -> None:
        self._project_lock = threading.RLock()
        self.projects: dict[str, ProjectRecord] = {
            DEFAULT_PROJECT_ID: ProjectRecord(
                id=DEFAULT_PROJECT_ID,
                title=DEFAULT_PROJECT_TITLE,
                description=DEFAULT_PROJECT_DESCRIPTION,
            )
        }
        self.sessions: dict[str, ChatSession] = {}
        self.replays: dict[str, StoredReplay] = {}
        self.runs: dict[str, RunRecord] = {}
        self._run_lock = threading.Lock()
        self.events: list[EventRecord] = []
        self.plan_approvals: dict[str, PlanApprovalRecord] = {}
        self._users: dict[str, dict[str, str]] = {}
        self._user_sessions: dict[str, UserSessionRecord] = {}

    def ensure_default_project(self, user_scope: UserScope | AuthenticatedUser | str) -> ProjectRecord:
        owner_user_id = _user_id_from_scope(user_scope)
        project_id = default_project_id_for_user(owner_user_id)
        with self._project_lock:
            project = self.get_project_for_user(project_id, owner_user_id)
            if project is not None:
                return project
            project = ProjectRecord(
                id=project_id,
                title=DEFAULT_PROJECT_TITLE,
                description=DEFAULT_PROJECT_DESCRIPTION,
                owner_user_id=owner_user_id,
            )
            self.projects[project_id] = project
            return project

    def save_project(self, project: ProjectRecord) -> None:
        existing = self.projects.get(project.id)
        if existing is not None:
            project.created_at = existing.created_at
        self.projects[project.id] = project

    def get_project(self, project_id: str) -> ProjectRecord | None:
        project = self.projects.get(project_id)
        if project is None or project.archived_at is not None:
            return None
        return project

    def list_projects(self) -> list[ProjectRecord]:
        return sorted(
            (project for project in self.projects.values() if project.archived_at is None),
            key=lambda project: (project.created_at, project.id),
        )

    def get_project_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ProjectRecord | None:
        project = self.get_project(project_id)
        if project is None or project.owner_user_id != _user_id_from_scope(user_scope):
            return None
        return project

    def list_projects_for_user(self, user_scope: UserScope | AuthenticatedUser | str) -> list[ProjectRecord]:
        owner_user_id = _user_id_from_scope(user_scope)
        return [project for project in self.list_projects() if project.owner_user_id == owner_user_id]

    def update_project(
        self, project_id: str, *, title: str | None = None, description: str | None = None
    ) -> ProjectRecord | None:
        project = self.get_project(project_id)
        if project is None:
            return None
        if title is not None:
            project.title = title
        if description is not None:
            project.description = description
        project.updated_at = _now()
        return project

    def archive_project(self, project_id: str) -> bool:
        project = self.get_project(project_id)
        if project is None:
            return False
        project.archived_at = _now()
        project.updated_at = project.archived_at
        return True

    def save_session(self, session: ChatSession) -> None:
        if self.get_project(session.project_id) is None:
            raise ValueError("project does not exist")
        self.sessions[session.id] = session

    def save_session_for_user(self, session: ChatSession, user_scope: UserScope | AuthenticatedUser | str) -> None:
        session.owner_user_id = _user_id_from_scope(user_scope)
        self.save_session(session)

    def get_session(self, session_id: str) -> ChatSession | None:
        session = self.sessions.get(session_id)
        if session is None:
            return None
        event_traces = [
            trace
            for trace in (event.to_trace() for event in self.list_events(session_id))
            if not _is_internal_runtime_trace(trace)
        ]
        if event_traces:
            session.traces = event_traces
        return session

    def get_session_meta_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ChatSession | None:
        session = self.sessions.get(session_id)
        if session is None or session.owner_user_id != _user_id_from_scope(user_scope):
            return None
        return ChatSession(
            id=session.id,
            project_id=session.project_id,
            workspace_path=session.workspace_path,
            title=session.title,
            created_at=session.created_at,
            updated_at=session.updated_at,
            owner_user_id=session.owner_user_id,
        )

    def get_session_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ChatSession | None:
        session = self.get_session(session_id)
        if session is None or session.owner_user_id != _user_id_from_scope(user_scope):
            return None
        return session

    def list_sessions(self, project_id: str | None = None) -> list[ChatSession]:
        sessions = self.sessions.values()
        if project_id is not None:
            sessions = [session for session in sessions if session.project_id == project_id]
        return sorted(sessions, key=lambda session: session.updated_at, reverse=True)

    def list_sessions_for_user(
        self, user_scope: UserScope | AuthenticatedUser | str, project_id: str | None = None
    ) -> list[ChatSession]:
        owner_user_id = _user_id_from_scope(user_scope)
        return [
            session for session in self.list_sessions(project_id=project_id) if session.owner_user_id == owner_user_id
        ]

    def add_message(self, session_id: str, message: StoredMessage) -> None:
        session = self.sessions[session_id]
        session.messages.append(message)
        session.updated_at = _now()

    def replace_messages_for_user(
        self, session_id: str, messages: list[StoredMessage], user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._run_lock:
            session = self.sessions.get(session_id)
            if session is None or session.owner_user_id != owner_user_id:
                raise KeyError(session_id)
            if any(
                run.session_id == session_id and run.status in {"queued", "running", "awaiting_approval"}
                for run in self.runs.values()
            ):
                raise ValueError("Session has an active run; wait for it to finish or cancel it before compacting.")
            session.messages = [deepcopy(message) for message in messages]
            feedback_store = getattr(self, "_message_feedback", None)
            if isinstance(feedback_store, dict):
                self._message_feedback = {key: value for key, value in feedback_store.items() if key[0] != session_id}
            session.updated_at = _now()

    def add_trace(self, session_id: str, trace: StoredTrace) -> None:
        self.sessions[session_id].traces.append(trace)

    def add_file(self, session_id: str, file: StoredFile, *, kind: str) -> None:
        session = self.sessions[session_id]
        file.owner_user_id = session.owner_user_id
        target = session.artifacts if kind == "artifact" else session.files
        for index, existing in enumerate(target):
            if existing.path == file.path:
                target[index] = file
                session.updated_at = _now()
                return
        if kind == "artifact":
            session.artifacts.append(file)
        else:
            session.files.append(file)
        session.updated_at = _now()

    def add_file_for_user(
        self, session_id: str, file: StoredFile, *, kind: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        if self.get_session_for_user(session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        self.add_file(session_id, file, kind=kind)

    def delete_file_for_user(
        self, session_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None:
        session = self.get_session_for_user(session_id, user_scope)
        if session is None:
            return None
        actual = self.sessions[session_id]
        for index, item in enumerate(actual.files):
            if item.id == file_id:
                removed = actual.files.pop(index)
                actual.updated_at = _now()
                return deepcopy(removed)
        return None

    def create_run(self, run: RunRecord) -> None:
        with self._run_lock:
            if run.session_id not in self.sessions:
                raise ValueError("session does not exist")
            if run.id in self.runs:
                raise ValueError("run already exists")
            if any(
                existing.session_id == run.session_id and existing.status in {"running", "awaiting_approval"}
                for existing in self.runs.values()
            ):
                raise ValueError("session already has an active run")
            if run.session_id in self.sessions:
                run.owner_user_id = self.sessions[run.session_id].owner_user_id
            self.runs[run.id] = deepcopy(run)
            self.update_session_timestamp(run.session_id)

    def update_run_status(self, session_id: str, run_id: str, *, status: str) -> RunRecord | None:
        if status not in {"running", "awaiting_approval"}:
            raise ValueError(f"unsupported active run status transition: {status}")
        with self._run_lock:
            run = self.runs.get(run_id)
            if run is None or run.session_id != session_id or run.status not in {"running", "awaiting_approval"}:
                return None
            run.status = status
            self.update_session_timestamp(session_id)
            return deepcopy(run)

    def complete_run(self, session_id: str, run_id: str, *, status: str, error_summary: str | None = None) -> None:
        with self._run_lock:
            run = self.runs[run_id]
            if run.session_id != session_id:
                raise ValueError("run does not belong to session")
            if run.status == "cancelled":
                return
            run.status = status
            run.error_summary = error_summary
            run.ended_at = _now()
            self.update_session_timestamp(session_id)

    def cancel_run(self, session_id: str, run_id: str, *, error_summary: str | None = None) -> RunRecord | None:
        with self._run_lock:
            run = self.runs.get(run_id)
            if run is None or run.session_id != session_id or run.status not in {"running", "awaiting_approval"}:
                return None
            run.status = "cancelled"
            run.error_summary = error_summary
            run.ended_at = _now()
            approval = self.plan_approvals.get(session_id)
            if approval is not None and approval.run_id == run_id and approval.status == "pending":
                decided_at = run.ended_at
                approval.status = "cancelled"
                approval.reason = error_summary
                approval.updated_at = decided_at
                approval.decided_at = decided_at
            self.update_session_timestamp(session_id)
            return deepcopy(run)

    def append_event(self, event: EventRecord) -> None:
        with self._run_lock:
            self._append_event_locked(event, assign_sequence=False)

    def append_next_event(self, event: EventRecord) -> EventRecord:
        with self._run_lock:
            self._append_event_locked(event, assign_sequence=True)
        return event

    def _append_event_locked(self, event: EventRecord, *, assign_sequence: bool) -> None:
        run = self.runs.get(event.run_id)
        if run is None:
            raise ValueError("run does not exist")
        if run.session_id != event.session_id:
            raise ValueError("event session does not match run")
        event.owner_user_id = run.owner_user_id
        if any(existing.event_id == event.event_id for existing in self.events):
            raise ValueError("event_id already exists")
        expected = len([existing for existing in self.events if existing.run_id == event.run_id]) + 1
        if assign_sequence:
            event.sequence = expected
        if event.sequence != expected:
            raise ValueError(f"event sequence must be {expected}")
        self.events.append(event)
        self.update_session_timestamp(event.session_id)

    def list_runs(self, session_id: str) -> list[RunRecord]:
        with self._run_lock:
            return deepcopy(
                sorted(
                    [run for run in self.runs.values() if run.session_id == session_id],
                    key=lambda run: (run.started_at, run.id),
                )
            )

    def latest_run_statuses(self, session_ids: list[str]) -> dict[str, str | None]:
        if not session_ids:
            return {}
        result: dict[str, str | None] = dict.fromkeys(session_ids)
        with self._run_lock:
            runs_by_session: dict[str, list[RunRecord]] = {}
            for run in self.runs.values():
                if run.session_id in result:
                    runs_by_session.setdefault(run.session_id, []).append(run)
            for session_id, runs in runs_by_session.items():
                ordered = sorted(runs, key=lambda run: (run.started_at, run.id))
                active = [run for run in ordered if run.status in {"running", "queued", "awaiting_approval"}]
                target = active[-1] if active else ordered[-1]
                status = target.status
                if status in {"running", "queued"}:
                    approval = self.plan_approvals.get(session_id)
                    if approval is not None and approval.status == "pending" and approval.run_id == target.id:
                        status = "awaiting_approval"
                result[session_id] = status
        return result

    def get_run(self, session_id: str, run_id: str) -> RunRecord | None:
        with self._run_lock:
            run = self.runs.get(run_id)
            if run is None or run.session_id != session_id:
                return None
            return deepcopy(run)

    def get_run_for_user(
        self, session_id: str, run_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> RunRecord | None:
        run = self.get_run(session_id, run_id)
        if run is None or run.owner_user_id != _user_id_from_scope(user_scope):
            return None
        return run

    def save_run_snapshot(self, session_id: str, run_id: str, *, key: str, snapshot: dict[str, Any]) -> None:
        canonical_snapshot = _canonical_run_snapshot(key, snapshot, session_id=session_id, run_id=run_id)
        with self._run_lock:
            run = self.runs.get(run_id)
            if run is None:
                raise ValueError("run does not exist")
            if run.session_id != session_id:
                raise ValueError("run does not belong to session")
            _validate_run_snapshot_write(run.status, run.metadata, key)
            run.metadata[key] = canonical_snapshot

    def list_events(self, session_id: str, run_id: str | None = None) -> list[EventRecord]:
        with self._run_lock:
            events = [
                event
                for event in self.events
                if event.session_id == session_id and (run_id is None or event.run_id == run_id)
            ]
            if run_id is not None:
                return sorted(events, key=lambda event: event.sequence)
            return sorted(
                events,
                key=lambda event: (
                    self.runs[event.run_id].started_at if event.run_id in self.runs else event.created_at,
                    event.run_id,
                    event.sequence,
                ),
            )

    def list_events_after(self, session_id: str, run_id: str, after_sequence: int) -> list[EventRecord]:
        with self._run_lock:
            events = [
                event
                for event in self.events
                if event.session_id == session_id and event.run_id == run_id and event.sequence > after_sequence
            ]
            return sorted(events, key=lambda event: event.sequence)

    def has_cancellation_request(self, session_id: str, run_id: str) -> bool:
        with self._run_lock:
            for event in sorted(
                (
                    event
                    for event in self.events
                    if event.session_id == session_id and event.run_id == run_id and event.type == "trace"
                ),
                key=lambda event: event.sequence,
                reverse=True,
            ):
                phase = event.metadata.get("phase") if isinstance(event.metadata, dict) else None
                if phase in {"cancellation_requested", "cancellation_rejected"}:
                    return phase == "cancellation_requested"
            return False

    def get_event_summary(self, session_id: str) -> tuple[dict[str, int], int]:
        latest_by_run: dict[str, int] = {}
        total = 0
        with self._run_lock:
            for event in self.events:
                if event.session_id != session_id:
                    continue
                prev = latest_by_run.get(event.run_id, 0)
                if event.sequence > prev:
                    latest_by_run[event.run_id] = event.sequence
                total += 1
        return latest_by_run, total

    def list_events_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, run_id: str | None = None
    ) -> list[EventRecord]:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            return []
        return self.list_events(session_id, run_id=run_id)

    def save_plan_approval(self, approval: PlanApprovalRecord) -> None:
        self.plan_approvals[approval.session_id] = approval
        self.update_session_timestamp(approval.session_id)

    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None:
        return self.plan_approvals.get(session_id)

    def decide_plan_approval(
        self,
        session_id: str,
        approval_id: str,
        *,
        status: str,
        reason: str | None = None,
    ) -> PlanApprovalRecord | None:
        approval = self.plan_approvals.get(session_id)
        if approval is None or approval.approval_id != approval_id or approval.status != "pending":
            return None
        decided_at = _now()
        approval.status = status
        approval.reason = reason
        approval.updated_at = decided_at
        approval.decided_at = decided_at
        self.update_session_timestamp(session_id)
        return approval

    def replace_plan_steps(self, session_id: str, steps: list[StoredPlanStep]) -> None:
        session = self.sessions[session_id]
        session.plan_steps = steps
        session.updated_at = _now()

    def update_plan_step(self, session_id: str, step_id: str, *, status: str, error: str | None = None) -> None:
        session = self.sessions[session_id]
        for step in session.plan_steps:
            if step.id == step_id and step.archived_at is None:
                step.status = status
                step.error = error
                step.updated_at = _now()
                if status in {"completed", "failed"}:
                    step.completed_at = step.updated_at
                session.updated_at = _now()
                return

    def archive_task(self, session_id: str, task_id: str) -> bool:
        session = self.sessions.get(session_id)
        if session is None:
            return False
        for step in session.plan_steps:
            if step.id == task_id and step.archived_at is None:
                step.archived_at = _now()
                step.updated_at = step.archived_at
                session.updated_at = _now()
                return True
        return False

    def archive_task_for_user(
        self, session_id: str, task_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool:
        if self.get_session_meta_for_user(session_id, user_scope) is None:
            return False
        return self.archive_task(session_id, task_id)

    def save_replay(self, replay: StoredReplay) -> None:
        if replay.session_id in self.sessions:
            replay.owner_user_id = self.sessions[replay.session_id].owner_user_id
        self.replays[replay.share_id] = replay

    def save_replay_for_user(self, replay: StoredReplay, user_scope: UserScope | AuthenticatedUser | str) -> None:
        if self.get_session_for_user(replay.session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        replay.owner_user_id = _user_id_from_scope(user_scope)
        self.save_replay(replay)

    def get_replay(self, share_id: str) -> StoredReplay | None:
        replay = self.replays.get(share_id)
        if replay is None or replay.revoked_at is not None:
            return None
        return replay

    def list_replays_for_session(self, session_id: str) -> list[StoredReplay]:
        return sorted(
            (
                replay
                for replay in self.replays.values()
                if replay.session_id == session_id and replay.revoked_at is None
            ),
            key=lambda replay: replay.created_at,
            reverse=True,
        )

    def list_replays_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> list[StoredReplay]:
        if self.get_session_for_user(session_id, user_scope) is None:
            return []
        return self.list_replays_for_session(session_id)

    def revoke_replay_for_user(self, share_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        user_id = _user_id_from_scope(user_scope)
        replay = self.replays.get(share_id)
        if replay is None or replay.owner_user_id != user_id or replay.revoked_at is not None:
            return False
        replay.revoked_at = _now()
        return True

    def delete_session(self, session_id: str) -> bool:
        return self._delete_session_where(session_id)

    def delete_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        return self._delete_session_where(session_id, owner_user_id=_user_id_from_scope(user_scope))

    def _delete_session_where(self, session_id: str, *, owner_user_id: str | None = None) -> bool:
        with self._run_lock:
            session = self.sessions.get(session_id)
            if session is None or (owner_user_id is not None and session.owner_user_id != owner_user_id):
                return False
            if any(
                run.session_id == session_id and run.status in {"running", "awaiting_approval"}
                for run in self.runs.values()
            ):
                raise ValueError("Session has an active run; stop it before deleting.")
            del self.sessions[session_id]
            self.replays = {key: replay for key, replay in self.replays.items() if replay.session_id != session_id}
            self.runs = {key: run for key, run in self.runs.items() if run.session_id != session_id}
            self.events = [event for event in self.events if event.session_id != session_id]
            self.plan_approvals.pop(session_id, None)
            for attr in (
                "_research_contracts",
                "_dataset_manifests",
                "_validation_results",
                "_claims",
                "_evidences",
                "_research_briefs",
                "_critic_reviews",
                "_signoffs",
                "_session_notes",
            ):
                store = getattr(self, attr, None)
                if isinstance(store, dict):
                    store.pop(session_id, None)
            feedback_store = getattr(self, "_message_feedback", None)
            if isinstance(feedback_store, dict):
                self._message_feedback = {key: value for key, value in feedback_store.items() if key[0] != session_id}
            memories = getattr(self, "_scientific_memories", None)
            if isinstance(memories, dict):
                self._scientific_memories = {
                    mem_id: mem for mem_id, mem in memories.items() if mem.get("session_id") != session_id
                }
            return True

    def update_session_timestamp(self, session_id: str) -> None:
        self.sessions[session_id].updated_at = _now()

    def update_session_title(self, session_id: str, title: str) -> None:
        session = self.sessions[session_id]
        session.title = title
        session.updated_at = _now()

    def create_user(
        self, user_id: str, username: str, email: str | None, display_name: str, password_hash: str
    ) -> bool:
        if username in self._users or any(
            user["id"] == user_id or (email is not None and user["email"] == email) for user in self._users.values()
        ):
            return False
        self._users[username] = {
            "id": user_id,
            "username": username,
            "email": email,
            "display_name": display_name,
            "password_hash": password_hash,
        }
        return True

    def upsert_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool:
        if any(
            user["id"] != user_id and (existing_username == username or user["email"] == email)
            for existing_username, user in self._users.items()
        ):
            return False
        for existing_username, user in list(self._users.items()):
            if user["id"] == user_id and existing_username != username:
                del self._users[existing_username]
        self._users[username] = {
            "id": user_id,
            "username": username,
            "email": email,
            "display_name": display_name,
            "password_hash": password_hash,
        }
        return True

    def get_user_by_username(self, username: str) -> dict[str, str] | None:
        return self._users.get(username)

    def get_user_by_id(self, user_id: str) -> dict[str, str] | None:
        return next((user for user in self._users.values() if user["id"] == user_id), None)

    def save_user_session(self, session: UserSessionRecord) -> None:
        now = _now()
        self._user_sessions = {
            session_id: stored_session
            for session_id, stored_session in self._user_sessions.items()
            if stored_session.expires_at > now
        }
        self._user_sessions[session.id] = session

    def get_user_session(self, session_id: str) -> UserSessionRecord | None:
        session = self._user_sessions.get(session_id)
        if session is None or session.revoked_at is not None or session.expires_at <= _now():
            return None
        session.last_seen_at = _now()
        return session

    def update_user_session_csrf(self, session_id: str, csrf_token_hash: str) -> bool:
        session = self.get_user_session(session_id)
        if session is None:
            return False
        session.csrf_token_hash = csrf_token_hash
        return True

    def revoke_user_session(self, session_id: str) -> bool:
        session = self._user_sessions.get(session_id)
        if session is None or session.revoked_at is not None:
            return False
        session.revoked_at = _now()
        return True

    def revoke_user_sessions_for_user(self, user_id: str) -> int:
        revoked_at = _now()
        sessions = [
            session
            for session in self._user_sessions.values()
            if session.user_id == user_id and session.revoked_at is None
        ]
        for session in sessions:
            session.revoked_at = revoked_at
        return len(sessions)

    def record_audit(
        self,
        user_id: str,
        action: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
        ip_address: str | None = None,
    ) -> None:
        if not hasattr(self, "_audit_log"):
            self._audit_log: list[dict[str, str]] = []
        self._audit_log.append(
            {
                "user_id": user_id,
                "action": action,
                "resource_type": resource_type or "",
                "resource_id": resource_id or "",
                "ip_address": ip_address or "",
                "created_at": _now(),
            }
        )

    def list_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, str]]:
        if not hasattr(self, "_audit_log"):
            self._audit_log: list[dict[str, str]] = []
        entries = self._audit_log
        if user_id:
            entries = [e for e in entries if e["user_id"] == user_id]
        return entries[-limit:]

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
        if not hasattr(self, "_templates"):
            self._templates: dict[str, dict[str, str]] = {}
        self._templates[template_id] = {
            "id": template_id,
            "owner_user_id": owner_user_id,
            "title": title,
            "description": description,
            "prompt": prompt,
            "category": category or "",
            "is_builtin": "true" if is_builtin else "false",
            "created_at": _now(),
            "updated_at": _now(),
        }

    def list_templates(self, owner_user_id: str | None = None) -> list[dict[str, str]]:
        if not hasattr(self, "_templates"):
            self._templates: dict[str, dict[str, str]] = {}
        templates = list(self._templates.values())
        if owner_user_id:
            templates = [t for t in templates if t["owner_user_id"] == owner_user_id or t.get("is_builtin") == "true"]
        return templates

    def get_template(self, template_id: str, owner_user_id: str | None = None) -> dict[str, str] | None:
        if not hasattr(self, "_templates"):
            self._templates: dict[str, dict[str, str]] = {}
        t = self._templates.get(template_id)
        if t is None:
            return None
        if owner_user_id and t["owner_user_id"] != owner_user_id and t.get("is_builtin") != "true":
            return None
        return t

    def delete_template(self, template_id: str, owner_user_id: str) -> bool:
        if not hasattr(self, "_templates"):
            self._templates: dict[str, dict[str, str]] = {}
        t = self._templates.get(template_id)
        if t is None or t["owner_user_id"] != owner_user_id or t.get("is_builtin") == "true":
            return False
        del self._templates[template_id]
        return True

    def save_research_contract(self, session_id: str, contract: dict[str, Any]) -> None:
        if not hasattr(self, "_research_contracts"):
            self._research_contracts: dict[str, dict[str, Any]] = {}
        self._research_contracts[session_id] = contract

    def get_research_contract(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_research_contracts"):
            self._research_contracts = {}
        return self._research_contracts.get(session_id)

    def save_dataset_manifest(self, session_id: str, manifest: dict[str, Any]) -> None:
        if not hasattr(self, "_dataset_manifests"):
            self._dataset_manifests: dict[str, dict[str, Any]] = {}
        self._dataset_manifests[session_id] = manifest

    def get_dataset_manifest(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_dataset_manifests"):
            self._dataset_manifests = {}
        return self._dataset_manifests.get(session_id)

    def save_validation_results(self, session_id: str, results: list[dict[str, Any]]) -> None:
        if not hasattr(self, "_validation_results"):
            self._validation_results: dict[str, list[dict[str, Any]]] = {}
        self._validation_results[session_id] = results

    def get_validation_results(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, "_validation_results"):
            self._validation_results = {}
        return self._validation_results.get(session_id, [])

    def save_claim(self, session_id: str, claim: dict[str, Any]) -> None:
        if not hasattr(self, "_claims"):
            self._claims: dict[str, list[dict[str, Any]]] = {}
        if session_id not in self._claims:
            self._claims[session_id] = []
        self._claims[session_id] = [c for c in self._claims[session_id] if c.get("claim_id") != claim.get("claim_id")]
        self._claims[session_id].append(claim)

    def get_claims(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, "_claims"):
            self._claims = {}
        return self._claims.get(session_id, [])

    def save_evidences(self, session_id: str, evidences: list[dict[str, Any]]) -> None:
        if not hasattr(self, "_evidences"):
            self._evidences: dict[str, list[dict[str, Any]]] = {}
        self._evidences[session_id] = evidences

    def get_evidences(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, "_evidences"):
            self._evidences = {}
        return self._evidences.get(session_id, [])

    def save_research_brief(self, session_id: str, brief: dict[str, Any]) -> None:
        if not hasattr(self, "_research_briefs"):
            self._research_briefs: dict[str, dict[str, Any]] = {}
        self._research_briefs[session_id] = brief

    def get_research_brief(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_research_briefs"):
            self._research_briefs = {}
        return self._research_briefs.get(session_id)

    def save_critic_review(self, session_id: str, review: dict[str, Any]) -> None:
        if not hasattr(self, "_critic_reviews"):
            self._critic_reviews: dict[str, dict[str, Any]] = {}
        self._critic_reviews[session_id] = review

    def get_critic_review(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_critic_reviews"):
            self._critic_reviews = {}
        return self._critic_reviews.get(session_id)

    def save_signoff(self, session_id: str, signoff: dict[str, Any]) -> None:
        if not hasattr(self, "_signoffs"):
            self._signoffs: dict[str, dict[str, Any]] = {}
        self._signoffs[session_id] = signoff

    def get_signoff(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_signoffs"):
            self._signoffs = {}
        return self._signoffs.get(session_id)

    def save_scientific_memory(self, memory: dict[str, Any]) -> None:
        if not hasattr(self, "_scientific_memories"):
            self._scientific_memories: dict[str, dict[str, Any]] = {}
        self._scientific_memories[memory["memory_id"]] = memory

    def get_scientific_memory(self, memory_id: str) -> dict[str, Any] | None:
        if not hasattr(self, "_scientific_memories"):
            self._scientific_memories = {}
        return self._scientific_memories.get(memory_id)

    def list_scientific_memories(
        self,
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        if not hasattr(self, "_scientific_memories"):
            self._scientific_memories = {}
        results: list[dict[str, Any]] = []
        for m in self._scientific_memories.values():
            if m.get("project_id") == project_id or (include_global and m.get("scope") == "global"):
                results.append(m)
        return results

    # --- Step 2 Workbench Methods (parity with WorkbenchRepoMixin) ---

    def delete_artifact_for_user(
        self, session_id: str, artifact_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> StoredFile | None:
        owner_user_id = _user_id_from_scope(user_scope)
        session = self.sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            return None
        for idx, item in enumerate(session.artifacts):
            if item.id == artifact_id:
                removed = session.artifacts.pop(idx)
                session.updated_at = _now()
                return removed
        return None

    def get_session_note_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        session = self.sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            return None
        notes = getattr(self, "_session_notes", {})
        note = notes.get(session_id)
        if note is None:
            return {"session_id": session_id, "content": "", "updated_at": None}
        return deepcopy(note)

    def save_session_note_for_user(
        self, session_id: str, content: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        session = self.sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if not hasattr(self, "_session_notes"):
            self._session_notes: dict[str, dict[str, Any]] = {}
        now = _now()
        record = {"session_id": session_id, "content": content, "updated_at": now}
        self._session_notes[session_id] = record
        session.updated_at = now
        return deepcopy(record)

    def upsert_message_feedback_for_user(
        self,
        session_id: str,
        message_index: int,
        rating: str,
        comment: str | None,
        user_scope: UserScope | AuthenticatedUser | str,
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        session = self.sessions.get(session_id)
        if session is None or session.owner_user_id != owner_user_id:
            raise KeyError(session_id)
        if not hasattr(self, "_message_feedback"):
            self._message_feedback: dict[tuple[str, int, str], dict[str, Any]] = {}
        key = (session_id, message_index, owner_user_id)
        now = _now()
        existing = self._message_feedback.get(key)
        record = {
            "id": existing["id"] if existing else f"fb-{uuid4().hex[:16]}",
            "session_id": session_id,
            "message_index": message_index,
            "rating": rating,
            "comment": comment,
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }
        self._message_feedback[key] = record
        return deepcopy(record)

    def delete_message_feedback_for_user(
        self, session_id: str, message_index: int, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        feedback = getattr(self, "_message_feedback", None)
        if not isinstance(feedback, dict):
            return False
        return feedback.pop((session_id, message_index, owner_user_id), None) is not None

    def list_message_feedback_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[int, dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        feedback = getattr(self, "_message_feedback", None)
        if not isinstance(feedback, dict):
            return {}
        return {
            idx: deepcopy(val)
            for (sid, idx, uid), val in sorted(feedback.items(), key=lambda item: item[0][1])
            if sid == session_id and uid == owner_user_id
        }

    def save_project_file_for_user(
        self, record: dict[str, Any], user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        project = self.get_project_for_user(record["project_id"], owner_user_id)
        if project is None:
            raise KeyError(record["project_id"])
        if not hasattr(self, "_project_files"):
            self._project_files: dict[str, dict[str, Any]] = {}
        existing_id = next(
            (
                fid
                for fid, item in self._project_files.items()
                if item["project_id"] == record["project_id"]
                and item["category"] == record["category"]
                and item["path"] == record["path"]
            ),
            None,
        )
        file_id = existing_id or record["id"]
        saved = {
            "id": file_id,
            "project_id": record["project_id"],
            "owner_user_id": owner_user_id,
            "category": record["category"],
            "name": record["name"],
            "path": record["path"],
            "mime_type": record["mime_type"],
            "size_bytes": int(record["size_bytes"]),
            "sha256": record.get("sha256", ""),
            "source_session_id": record.get("source_session_id"),
            "source_file_id": record.get("source_file_id"),
            "source_kind": record.get("source_kind"),
            "created_at": record.get("created_at") or _now(),
        }
        self._project_files[file_id] = saved
        return {k: v for k, v in deepcopy(saved).items() if k != "owner_user_id"}

    def list_project_files_for_user(
        self,
        project_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        files = getattr(self, "_project_files", {})
        items = [
            {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}
            for item in files.values()
            if item["project_id"] == project_id
            and item["owner_user_id"] == owner_user_id
            and (category is None or item["category"] == category)
        ]
        return sorted(items, key=lambda item: (item["created_at"], item["id"]), reverse=True)

    def get_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        item = getattr(self, "_project_files", {}).get(file_id)
        if item is None or item["project_id"] != project_id or item["owner_user_id"] != owner_user_id:
            return None
        return {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}

    def delete_project_file_for_user(
        self, project_id: str, file_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        files = getattr(self, "_project_files", {})
        item = files.get(file_id)
        if item is None or item["project_id"] != project_id or item["owner_user_id"] != owner_user_id:
            return None
        files.pop(file_id, None)
        return {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}

    def get_user_preferences(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, Any]:
        from services.fusion_api.app.db.workbench_repo import DEFAULT_USER_PREFERENCES

        user_id = _user_id_from_scope(user_scope)
        prefs = getattr(self, "_user_preferences", {}).get(user_id)
        if prefs is None:
            return {**DEFAULT_USER_PREFERENCES, "updated_at": None}
        return deepcopy(prefs)

    def save_user_preferences(
        self, user_scope: UserScope | AuthenticatedUser | str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        user_id = _user_id_from_scope(user_scope)
        if not hasattr(self, "_user_preferences"):
            self._user_preferences: dict[str, dict[str, Any]] = {}
        current = self.get_user_preferences(user_id)
        now = _now()
        merged = {
            "preferred_language": updates.get("preferred_language", current["preferred_language"]),
            "plot_format": updates.get("plot_format", current["plot_format"]),
            "theme_mode": updates.get("theme_mode", current["theme_mode"]),
            "color_scheme": updates.get("color_scheme", current["color_scheme"]),
            "ui_locale": updates.get("ui_locale", current["ui_locale"]),
            "updated_at": now,
        }
        self._user_preferences[user_id] = merged
        return deepcopy(merged)

    def get_project_overview_for_user(
        self, project_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        proj = self.projects.get(project_id)
        if proj is None or proj.owner_user_id != owner_user_id or proj.archived_at is not None:
            return None
        pfiles = [
            pf
            for pf in getattr(self, "_project_files", {}).values()
            if pf["project_id"] == project_id and pf["owner_user_id"] == owner_user_id
        ]
        upload_files = sum(1 for pf in pfiles if pf["category"] == "uploads")
        result_files = sum(1 for pf in pfiles if pf["category"] == "results")
        proj_sessions = [
            s for s in self.sessions.values() if s.project_id == project_id and s.owner_user_id == owner_user_id
        ]
        governed_runs = 0
        signed_reports = 0
        for s in proj_sessions:
            for r in self.runs.get(s.id, []):
                if r.status == "completed" and isinstance(r.metadata.get("governance"), dict):
                    if isinstance(r.metadata["governance"].get("report"), dict):
                        governed_runs += 1
                        if isinstance(r.metadata.get("signoff"), dict):
                            signed_reports += 1
        mems = [m for m in getattr(self, "_scientific_memories", {}).values() if m.get("project_id") == project_id]
        return {
            "project_id": project_id,
            "shared_files_count": upload_files + result_files,
            "upload_files_count": upload_files,
            "result_files_count": result_files,
            "tasks_count": len(proj_sessions),
            "governed_runs_count": governed_runs,
            "signed_reports_count": signed_reports,
            "approved_memories_count": sum(1 for m in mems if m.get("approved_by")),
            "total_memories_count": len(mems),
        }

    def list_custom_instructions(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_custom_instructions", {})
        items = [
            {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}
            for item in store.values()
            if item["owner_user_id"] == owner_user_id
        ]
        return sorted(items, key=lambda item: (item["order_index"], item["created_at"], item["id"]))

    def create_custom_instruction(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        title: str,
        content: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        owner_user_id = _user_id_from_scope(user_scope)
        if not hasattr(self, "_custom_instructions"):
            self._custom_instructions: dict[str, dict[str, Any]] = {}
        owned = [item for item in self._custom_instructions.values() if item["owner_user_id"] == owner_user_id]
        next_order = max((item["order_index"] for item in owned), default=-1) + 1
        instruction_id = f"inst-{uuid4().hex[:12]}"
        now = _now()
        record = {
            "id": instruction_id,
            "owner_user_id": owner_user_id,
            "title": title,
            "content": content,
            "enabled": bool(enabled),
            "order_index": next_order,
            "created_at": now,
            "updated_at": now,
        }
        self._custom_instructions[instruction_id] = record
        return {k: v for k, v in deepcopy(record).items() if k != "owner_user_id"}

    def update_custom_instruction(
        self,
        instruction_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_custom_instructions", {})
        item = store.get(instruction_id)
        if item is None or item["owner_user_id"] != owner_user_id:
            return None
        for key in ("title", "content", "order_index"):
            if key in updates:
                item[key] = updates[key]
        if "enabled" in updates:
            item["enabled"] = bool(updates["enabled"])
        item["updated_at"] = _now()
        return {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}

    def delete_custom_instruction(self, instruction_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_custom_instructions", {})
        item = store.get(instruction_id)
        if item is None or item["owner_user_id"] != owner_user_id:
            return False
        store.pop(instruction_id, None)
        return True

    def list_user_skills(self, user_scope: UserScope | AuthenticatedUser | str) -> list[dict[str, Any]]:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_user_skills", {})
        items = [
            {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}
            for item in store.values()
            if item["owner_user_id"] == owner_user_id
        ]
        return sorted(items, key=lambda item: (item["updated_at"], item["name"]), reverse=True)

    def get_user_skill(self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        item = getattr(self, "_user_skills", {}).get(skill_id)
        if item is None or item["owner_user_id"] != owner_user_id:
            return None
        return {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}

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
        if not hasattr(self, "_user_skills"):
            self._user_skills: dict[str, dict[str, Any]] = {}
        if any(item["owner_user_id"] == owner_user_id and item["slug"] == slug for item in self._user_skills.values()):
            raise sqlite3.IntegrityError("UNIQUE constraint failed: user_skills.owner_user_id, user_skills.slug")
        skill_id = f"skill-{uuid4().hex[:12]}"
        now = _now()
        record = {
            "id": skill_id,
            "owner_user_id": owner_user_id,
            "slug": slug,
            "name": name,
            "description": description,
            "category": category,
            "content": content,
            "enabled": bool(enabled),
            "source": "custom",
            "created_at": now,
            "updated_at": now,
        }
        self._user_skills[skill_id] = record
        return {k: v for k, v in deepcopy(record).items() if k != "owner_user_id"}

    def update_user_skill(
        self,
        skill_id: str,
        user_scope: UserScope | AuthenticatedUser | str,
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_user_skills", {})
        item = store.get(skill_id)
        if item is None or item["owner_user_id"] != owner_user_id:
            return None
        new_slug = updates.get("slug", item["slug"])
        if any(
            other["id"] != skill_id and other["owner_user_id"] == owner_user_id and other["slug"] == new_slug
            for other in store.values()
        ):
            raise sqlite3.IntegrityError("UNIQUE constraint failed: user_skills.owner_user_id, user_skills.slug")
        for key in ("slug", "name", "description", "category", "content"):
            if key in updates:
                item[key] = updates[key]
        if "enabled" in updates:
            item["enabled"] = bool(updates["enabled"])
        item["updated_at"] = _now()
        return {k: v for k, v in deepcopy(item).items() if k != "owner_user_id"}

    def delete_user_skill(self, skill_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_user_skills", {})
        item = store.get(skill_id)
        if item is None or item["owner_user_id"] != owner_user_id:
            return False
        store.pop(skill_id, None)
        return True

    def get_user_skill_overrides(self, user_scope: UserScope | AuthenticatedUser | str) -> dict[str, bool]:
        owner_user_id = _user_id_from_scope(user_scope)
        store = getattr(self, "_user_skill_overrides", {})
        return dict(store.get(owner_user_id, {}))

    def set_user_skill_override(
        self, skill_id: str, enabled: bool, user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        owner_user_id = _user_id_from_scope(user_scope)
        if not hasattr(self, "_user_skill_overrides"):
            self._user_skill_overrides: dict[str, dict[str, bool]] = {}
        self._user_skill_overrides.setdefault(owner_user_id, {})[skill_id] = bool(enabled)

    def search_for_user(
        self,
        user_scope: UserScope | AuthenticatedUser | str,
        *,
        query: str,
        scope: str = "all",
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        from services.fusion_api.app.db.workbench_repo import _balance_search_results, _snippet

        owner_user_id = _user_id_from_scope(user_scope)
        clean_q = query.strip()
        q = clean_q.lower()
        capped = max(1, min(limit, 100))
        task_results: list[dict[str, Any]] = []
        file_results: list[dict[str, Any]] = []
        project_results: list[dict[str, Any]] = []

        if scope in {"all", "task"}:
            sessions = sorted(
                (s for s in self.sessions.values() if s.owner_user_id == owner_user_id),
                key=lambda s: s.updated_at,
                reverse=True,
            )
            notes = getattr(self, "_session_notes", {})
            for s in sessions:
                title = s.title or s.id
                if not q or q in title.lower() or q in s.id.lower():
                    task_results.append(
                        {
                            "key": f"task_{s.id}",
                            "scope": "task",
                            "id": s.id,
                            "title": title,
                            "subtitle": s.id,
                            "project_id": s.project_id,
                            "session_id": s.id,
                            "updated_at": s.updated_at,
                            "match_snippet": None,
                        }
                    )
                    continue
                msg_match = next((m.content for m in reversed(s.messages) if q in m.content.lower()), None)
                if msg_match is not None:
                    task_results.append(
                        {
                            "key": f"task_{s.id}",
                            "scope": "task",
                            "id": s.id,
                            "title": title,
                            "subtitle": s.id,
                            "project_id": s.project_id,
                            "session_id": s.id,
                            "updated_at": s.updated_at,
                            "match_snippet": _snippet(msg_match, clean_q),
                        }
                    )
                    continue
                note_content = (notes.get(s.id) or {}).get("content", "")
                if note_content and q in note_content.lower():
                    task_results.append(
                        {
                            "key": f"task_{s.id}",
                            "scope": "task",
                            "id": s.id,
                            "title": title,
                            "subtitle": s.id,
                            "project_id": s.project_id,
                            "session_id": s.id,
                            "updated_at": s.updated_at,
                            "match_snippet": _snippet(note_content, clean_q),
                        }
                    )

        if scope in {"all", "file"}:
            for s in self.sessions.values():
                if s.owner_user_id != owner_user_id:
                    continue
                sess_title = s.title or s.id
                for kind, items in (("file", s.files), ("artifact", s.artifacts)):
                    for item in items:
                        if not q or q in item.name.lower() or q in item.path.lower():
                            file_results.append(
                                {
                                    "key": f"{kind}_{item.id}",
                                    "scope": "file",
                                    "id": item.id,
                                    "title": item.name,
                                    "subtitle": item.path,
                                    "context_title": sess_title,
                                    "project_id": s.project_id,
                                    "session_id": s.id,
                                    "file_id": item.id,
                                    "file_kind": kind,
                                    "project_file_id": None,
                                    "path": item.path,
                                    "updated_at": item.created_at,
                                    "match_snippet": None,
                                }
                            )
            for pf in getattr(self, "_project_files", {}).values():
                if pf["owner_user_id"] != owner_user_id:
                    continue
                if not q or q in pf["name"].lower() or q in pf["path"].lower():
                    rel_path = str(pf["path"])
                    cat = str(pf["category"])
                    proj_obj = self.projects.get(str(pf["project_id"]))
                    proj_title = proj_obj.title if proj_obj is not None else str(pf["project_id"])
                    norm_path = rel_path if rel_path.startswith(f"{cat}/") else f"{cat}/{rel_path}"
                    file_results.append(
                        {
                            "key": f"pfile_{pf['id']}",
                            "scope": "file",
                            "id": pf["id"],
                            "title": pf["name"],
                            "subtitle": norm_path,
                            "context_title": proj_title,
                            "project_id": pf["project_id"],
                            "session_id": None,
                            "file_id": None,
                            "file_kind": "project_file",
                            "project_file_id": pf["id"],
                            "path": rel_path,
                            "updated_at": pf["created_at"],
                            "match_snippet": None,
                        }
                    )
            file_results.sort(key=lambda item: item["updated_at"] or "", reverse=True)

        if scope in {"all", "project"}:
            projects = sorted(
                (p for p in self.projects.values() if p.owner_user_id == owner_user_id and p.archived_at is None),
                key=lambda p: p.updated_at,
                reverse=True,
            )
            for p in projects:
                if not q or q in p.title.lower() or q in (p.description or "").lower() or q in p.id.lower():
                    project_results.append(
                        {
                            "key": f"project_{p.id}",
                            "scope": "project",
                            "id": p.id,
                            "title": p.title,
                            "subtitle": p.description or p.id,
                            "project_id": p.id,
                            "session_id": None,
                            "updated_at": p.updated_at,
                            "match_snippet": None,
                        }
                    )

        return _balance_search_results(task_results, file_results, project_results, scope=scope, limit=capped)
