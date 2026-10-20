from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import AbstractContextManager, nullcontext
from copy import deepcopy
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

FUSION_SCHEMA_VERSION = 1
RUN_SNAPSHOT_KEYS = frozenset({"input_context", "governance", "provenance", "signoff"})


def _user_id_from_scope(user_scope: UserScope | AuthenticatedUser | str) -> str:
    if isinstance(user_scope, str):
        return user_scope
    if isinstance(user_scope, UserScope):
        return user_scope.user_id
    return user_scope.id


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
    if key == "signoff":
        if canonical.get("run_id") != run_id:
            raise ValueError("signoff snapshot run_id does not match target run")
        if canonical.get("session_id") != session_id:
            raise ValueError("signoff snapshot session_id does not match target session")
    return canonical


def _validate_run_snapshot_write(status: str, metadata: dict[str, Any], key: str) -> None:
    if key in metadata:
        raise ValueError(f"run snapshot already exists: {key}")
    if key in {"input_context", "governance", "provenance"}:
        if status != "running":
            raise ValueError(f"{key} snapshot requires a running run")
        return
    if status != "completed":
        raise ValueError("signoff snapshot requires a completed run")
    governance = metadata.get("governance")
    if not isinstance(governance, dict) or not isinstance(governance.get("report"), dict):
        raise ValueError("signoff snapshot requires a canonical governance report")


class FusionStorage:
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
    def get_session(self, session_id: str) -> ChatSession | None: ...
    def get_session_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> ChatSession | None: ...
    def create_session(self, session: ChatSession) -> None: ...
    def create_session_for_user(
        self, session: ChatSession, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def add_message(self, session_id: str, message: StoredMessage) -> None: ...
    def add_message_for_user(
        self, session_id: str, message: StoredMessage, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def add_trace(self, session_id: str, trace: StoredTrace) -> None: ...
    def add_file(self, session_id: str, file: StoredFile, *, kind: str) -> None: ...
    def add_file_for_user(
        self, session_id: str, file: StoredFile, *, kind: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> None: ...
    def create_run(self, run: RunRecord) -> None: ...
    def complete_run(self, session_id: str, run_id: str, *, status: str, error_summary: str | None = None) -> None: ...
    def cancel_run(self, session_id: str, run_id: str, *, error_summary: str | None = None) -> RunRecord | None: ...
    def append_event(self, event: EventRecord) -> None: ...
    def append_next_event(self, event: EventRecord) -> EventRecord: ...
    def list_runs(self, session_id: str) -> list[RunRecord]: ...
    def get_run(self, session_id: str, run_id: str) -> RunRecord | None: ...
    def get_run_for_user(
        self, session_id: str, run_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> RunRecord | None: ...
    def save_run_snapshot(self, session_id: str, run_id: str, *, key: str, snapshot: dict[str, Any]) -> None: ...
    def list_events(self, session_id: str, run_id: str | None = None) -> list[EventRecord]: ...
    def list_events_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, run_id: str | None = None
    ) -> list[EventRecord]: ...
    def save_plan_approval(self, approval: PlanApprovalRecord) -> None: ...
    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None: ...
    def decide_plan_approval(self, session_id: str, approval_id: str, *, status: str, reason: str | None = None) -> PlanApprovalRecord | None: ...
    def replace_plan_steps(self, session_id: str, steps: list[StoredPlanStep]) -> None: ...
    def update_plan_step(self, session_id: str, step_id: str, *, status: str, error: str | None = None) -> None: ...
    def archive_task(self, session_id: str, task_id: str) -> bool: ...
    def archive_task_for_user(
        self, session_id: str, task_id: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> bool: ...
    def save_replay(self, replay: StoredReplay) -> None: ...
    def save_replay_for_user(self, replay: StoredReplay, user_scope: UserScope | AuthenticatedUser | str) -> None: ...
    def get_replay(self, share_id: str) -> StoredReplay | None: ...
    def delete_session(self, session_id: str) -> bool: ...
    def delete_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool: ...
    def update_session_timestamp(self, session_id: str) -> None: ...
    def update_session_title(self, session_id: str, title: str) -> None: ...
    def create_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool: ...
    def upsert_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool: ...
    def get_user_by_username(self, username: str) -> dict[str, str] | None: ...
    def get_user_by_id(self, user_id: str) -> dict[str, str] | None: ...
    def save_user_session(self, session: UserSessionRecord) -> None: ...
    def get_user_session(self, session_id: str) -> UserSessionRecord | None: ...
    def update_user_session_csrf(self, session_id: str, csrf_token_hash: str) -> bool: ...
    def revoke_user_session(self, session_id: str) -> bool: ...
    def revoke_user_sessions_for_user(self, user_id: str) -> int: ...
    def record_audit(self, user_id: str, action: str, resource_type: str | None = None, resource_id: str | None = None, ip_address: str | None = None) -> None: ...
    def list_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, str]]: ...
    def save_template(self, template_id: str, owner_user_id: str, title: str, description: str, prompt: str, category: str | None = None, is_builtin: bool = False) -> None: ...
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

    def get_project_for_user(self, project_id: str, user_scope: UserScope | AuthenticatedUser | str) -> ProjectRecord | None:
        project = self.get_project(project_id)
        if project is None or project.owner_user_id != _user_id_from_scope(user_scope):
            return None
        return project

    def list_projects_for_user(self, user_scope: UserScope | AuthenticatedUser | str) -> list[ProjectRecord]:
        owner_user_id = _user_id_from_scope(user_scope)
        return [project for project in self.list_projects() if project.owner_user_id == owner_user_id]

    def update_project(self, project_id: str, *, title: str | None = None, description: str | None = None) -> ProjectRecord | None:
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
            trace for trace in (event.to_trace() for event in self.list_events(session_id)) if not _is_internal_runtime_trace(trace)
        ]
        if event_traces:
            session.traces = event_traces
        return session

    def get_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> ChatSession | None:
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
        return [session for session in self.list_sessions(project_id=project_id) if session.owner_user_id == owner_user_id]

    def add_message(self, session_id: str, message: StoredMessage) -> None:
        session = self.sessions[session_id]
        session.messages.append(message)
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

    def create_run(self, run: RunRecord) -> None:
        with self._run_lock:
            if run.session_id not in self.sessions:
                raise ValueError("session does not exist")
            if run.id in self.runs:
                raise ValueError("run already exists")
            if any(existing.session_id == run.session_id and existing.status == "running" for existing in self.runs.values()):
                raise ValueError("session already has an active run")
            if run.session_id in self.sessions:
                run.owner_user_id = self.sessions[run.session_id].owner_user_id
            self.runs[run.id] = deepcopy(run)
            self.update_session_timestamp(run.session_id)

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
            if run is None or run.session_id != session_id or run.status != "running":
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

    def list_events_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, run_id: str | None = None
    ) -> list[EventRecord]:
        if self.get_session_for_user(session_id, user_scope) is None:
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
        if self.get_session_for_user(session_id, user_scope) is None:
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
        return self.replays.get(share_id)

    def delete_session(self, session_id: str) -> bool:
        return self._delete_session_where(session_id)

    def delete_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> bool:
        return self._delete_session_where(session_id, owner_user_id=_user_id_from_scope(user_scope))

    def _delete_session_where(self, session_id: str, *, owner_user_id: str | None = None) -> bool:
        with self._run_lock:
            session = self.sessions.get(session_id)
            if session is None or (owner_user_id is not None and session.owner_user_id != owner_user_id):
                return False
            if any(run.session_id == session_id and run.status == "running" for run in self.runs.values()):
                raise ValueError("Session has an active run; stop it before deleting.")
            del self.sessions[session_id]
            self.replays = {key: replay for key, replay in self.replays.items() if replay.session_id != session_id}
            self.runs = {key: run for key, run in self.runs.items() if run.session_id != session_id}
            self.events = [event for event in self.events if event.session_id != session_id]
            self.plan_approvals.pop(session_id, None)
            return True

    def update_session_timestamp(self, session_id: str) -> None:
        self.sessions[session_id].updated_at = _now()

    def update_session_title(self, session_id: str, title: str) -> None:
        session = self.sessions[session_id]
        session.title = title
        session.updated_at = _now()


    def create_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool:
        if username in self._users or any(user["id"] == user_id or user["email"] == email for user in self._users.values()):
            return False
        self._users[username] = {
            'id': user_id,
            'username': username,
            'email': email,
            'display_name': display_name,
            'password_hash': password_hash,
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

    def record_audit(self, user_id: str, action: str, resource_type: str | None = None, resource_id: str | None = None, ip_address: str | None = None) -> None:
        if not hasattr(self, '_audit_log'):
            self._audit_log: list[dict[str, str]] = []
        self._audit_log.append({
            'user_id': user_id,
            'action': action,
            'resource_type': resource_type or '',
            'resource_id': resource_id or '',
            'ip_address': ip_address or '',
            'created_at': _now(),
        })

    def list_audit_log(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, str]]:
        if not hasattr(self, '_audit_log'):
            self._audit_log: list[dict[str, str]] = []
        entries = self._audit_log
        if user_id:
            entries = [e for e in entries if e['user_id'] == user_id]
        return entries[-limit:]


    def save_template(self, template_id: str, owner_user_id: str, title: str, description: str, prompt: str, category: str | None = None, is_builtin: bool = False) -> None:
        if not hasattr(self, '_templates'):
            self._templates: dict[str, dict[str, str]] = {}
        self._templates[template_id] = {
            'id': template_id, 'owner_user_id': owner_user_id, 'title': title,
            'description': description, 'prompt': prompt, 'category': category or '',
            'is_builtin': 'true' if is_builtin else 'false', 'created_at': _now(), 'updated_at': _now(),
        }

    def list_templates(self, owner_user_id: str | None = None) -> list[dict[str, str]]:
        if not hasattr(self, '_templates'):
            self._templates: dict[str, dict[str, str]] = {}
        templates = list(self._templates.values())
        if owner_user_id:
            templates = [t for t in templates if t['owner_user_id'] == owner_user_id or t.get('is_builtin') == 'true']
        return templates

    def get_template(self, template_id: str, owner_user_id: str | None = None) -> dict[str, str] | None:
        if not hasattr(self, '_templates'):
            self._templates: dict[str, dict[str, str]] = {}
        t = self._templates.get(template_id)
        if t is None:
            return None
        if owner_user_id and t['owner_user_id'] != owner_user_id and t.get('is_builtin') != 'true':
            return None
        return t

    def delete_template(self, template_id: str, owner_user_id: str) -> bool:
        if not hasattr(self, '_templates'):
            self._templates: dict[str, dict[str, str]] = {}
        t = self._templates.get(template_id)
        if t is None or t['owner_user_id'] != owner_user_id:
            return False
        del self._templates[template_id]
        return True

    def save_research_contract(self, session_id: str, contract: dict[str, Any]) -> None:
        if not hasattr(self, '_research_contracts'):
            self._research_contracts: dict[str, dict[str, Any]] = {}
        self._research_contracts[session_id] = contract

    def get_research_contract(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_research_contracts'):
            self._research_contracts = {}
        return self._research_contracts.get(session_id)

    def save_dataset_manifest(self, session_id: str, manifest: dict[str, Any]) -> None:
        if not hasattr(self, '_dataset_manifests'):
            self._dataset_manifests: dict[str, dict[str, Any]] = {}
        self._dataset_manifests[session_id] = manifest

    def get_dataset_manifest(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_dataset_manifests'):
            self._dataset_manifests = {}
        return self._dataset_manifests.get(session_id)

    def save_validation_results(self, session_id: str, results: list[dict[str, Any]]) -> None:
        if not hasattr(self, '_validation_results'):
            self._validation_results: dict[str, list[dict[str, Any]]] = {}
        self._validation_results[session_id] = results

    def get_validation_results(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, '_validation_results'):
            self._validation_results = {}
        return self._validation_results.get(session_id, [])

    def save_claim(self, session_id: str, claim: dict[str, Any]) -> None:
        if not hasattr(self, '_claims'):
            self._claims: dict[str, list[dict[str, Any]]] = {}
        if session_id not in self._claims:
            self._claims[session_id] = []
        self._claims[session_id] = [c for c in self._claims[session_id] if c.get("claim_id") != claim.get("claim_id")]
        self._claims[session_id].append(claim)

    def get_claims(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, '_claims'):
            self._claims = {}
        return self._claims.get(session_id, [])

    def save_evidences(self, session_id: str, evidences: list[dict[str, Any]]) -> None:
        if not hasattr(self, '_evidences'):
            self._evidences: dict[str, list[dict[str, Any]]] = {}
        self._evidences[session_id] = evidences

    def get_evidences(self, session_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, '_evidences'):
            self._evidences = {}
        return self._evidences.get(session_id, [])

    def save_research_brief(self, session_id: str, brief: dict[str, Any]) -> None:
        if not hasattr(self, '_research_briefs'):
            self._research_briefs: dict[str, dict[str, Any]] = {}
        self._research_briefs[session_id] = brief

    def get_research_brief(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_research_briefs'):
            self._research_briefs = {}
        return self._research_briefs.get(session_id)

    def save_critic_review(self, session_id: str, review: dict[str, Any]) -> None:
        if not hasattr(self, '_critic_reviews'):
            self._critic_reviews: dict[str, dict[str, Any]] = {}
        self._critic_reviews[session_id] = review

    def get_critic_review(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_critic_reviews'):
            self._critic_reviews = {}
        return self._critic_reviews.get(session_id)

    def save_signoff(self, session_id: str, signoff: dict[str, Any]) -> None:
        if not hasattr(self, '_signoffs'):
            self._signoffs: dict[str, dict[str, Any]] = {}
        self._signoffs[session_id] = signoff

    def get_signoff(self, session_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_signoffs'):
            self._signoffs = {}
        return self._signoffs.get(session_id)

    def save_scientific_memory(self, memory: dict[str, Any]) -> None:
        if not hasattr(self, '_scientific_memories'):
            self._scientific_memories: dict[str, dict[str, Any]] = {}
        self._scientific_memories[memory["memory_id"]] = memory

    def get_scientific_memory(self, memory_id: str) -> dict[str, Any] | None:
        if not hasattr(self, '_scientific_memories'):
            self._scientific_memories = {}
        return self._scientific_memories.get(memory_id)

    def list_scientific_memories(
        self,
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        if not hasattr(self, '_scientific_memories'):
            self._scientific_memories = {}
        results: list[dict[str, Any]] = []
        for m in self._scientific_memories.values():
            if m.get("project_id") == project_id or (include_global and m.get("scope") == "global"):
                results.append(m)
        return results


class _closing_connection:
    """Context manager that creates and properly closes a SQLite connection."""
    def __init__(self, path: str) -> None:
        self._path = path
        self._conn: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self._conn = sqlite3.connect(self._path, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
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


class SQLiteFusionStorage(FusionStorage):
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
                # Serialize startup before reading the version: a second opener
                # observes the committed upgrade, never a half-built schema.
                conn.execute("BEGIN IMMEDIATE")
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, FUSION_SCHEMA_VERSION):
                    raise RuntimeError(f"Unsupported Fusion schema version: {version}")
                self._validate_schema_identity(conn, version)
                if version == 0:
                    self._migrate_to_v1(conn)
                    conn.execute(f"PRAGMA user_version = {FUSION_SCHEMA_VERSION}")
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    @staticmethod
    def _validate_schema_identity(conn: sqlite3.Connection, version: int) -> None:
        if version == 0 and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
        ).fetchone() is None:
            return
        sessions = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sessions'"
        ).fetchone()
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        if sessions is None or not {"id", "workspace_path", "created_at", "updated_at"}.issubset(columns):
            raise RuntimeError("Not a recognized Fusion database: sessions signature is missing or incompatible")

    def _migrate_to_v1(self, conn: sqlite3.Connection) -> None:
        for statement in (
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'biomni-general-biology',
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                workspace_path TEXT,
                title TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE,
                username TEXT UNIQUE,
                display_name TEXT,
                password_hash TEXT,
                disabled_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS user_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                csrf_token_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                user_agent TEXT,
                ip_prefix TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                title TEXT NOT NULL,
                description TEXT,
                archived_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS traces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS files (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                kind TEXT NOT NULL,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS replay_snapshots (
                id TEXT PRIMARY KEY,
                share_id TEXT NOT NULL UNIQUE,
                session_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                snapshot TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                error_summary TEXT,
                metadata TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                sequence INTEGER NOT NULL,
                type TEXT NOT NULL,
                payload TEXT NOT NULL,
                error_summary TEXT,
                metadata TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(run_id, sequence)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS plan_steps (
                session_id TEXT NOT NULL,
                id TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                error TEXT,
                order_index INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                archived_at TEXT,
                PRIMARY KEY (session_id, id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS plan_approvals (
                approval_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                plan_id TEXT,
                status TEXT NOT NULL,
                summary TEXT NOT NULL,
                steps TEXT NOT NULL,
                reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                decided_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                action TEXT NOT NULL,
                resource_type TEXT,
                resource_id TEXT,
                ip_address TEXT,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS task_templates (
                id TEXT PRIMARY KEY,
                owner_user_id TEXT NOT NULL DEFAULT 'user-local-dev',
                title TEXT NOT NULL,
                description TEXT,
                prompt TEXT NOT NULL,
                category TEXT,
                is_builtin INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS research_contracts (
                session_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'biomni-general-biology',
                contract_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS dataset_manifests (
                session_id TEXT PRIMARY KEY,
                dataset_id TEXT NOT NULL,
                manifest_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS validation_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                gate_type TEXT NOT NULL,
                check_name TEXT NOT NULL,
                passed INTEGER NOT NULL,
                severity TEXT NOT NULL,
                message TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS claims (
                claim_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                claim_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS evidences (
                evidence_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS research_briefs (
                session_id TEXT PRIMARY KEY,
                brief_id TEXT NOT NULL,
                brief_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS critic_reviews (
                session_id TEXT PRIMARY KEY,
                review_id TEXT NOT NULL,
                review_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS scientist_signoffs (
                session_id TEXT PRIMARY KEY,
                signoff_id TEXT NOT NULL,
                signer_name TEXT NOT NULL,
                decision TEXT NOT NULL,
                signoff_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS scientific_memories (
                memory_id TEXT PRIMARY KEY,
                project_id TEXT,
                session_id TEXT,
                memory_type TEXT NOT NULL,
                scope TEXT NOT NULL,
                organism TEXT,
                assay TEXT,
                condition TEXT,
                generalizable INTEGER NOT NULL DEFAULT 0,
                confidence TEXT NOT NULL,
                approved_by TEXT,
                statement TEXT NOT NULL,
                memory_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_templates_owner ON task_templates(owner_user_id)",
            "CREATE INDEX IF NOT EXISTS idx_audit_log_user ON audit_log(user_id, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_audit_log_action ON audit_log(action, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_validation_session ON validation_results(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_claims_session ON claims(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_evidences_session ON evidences(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_briefs_session ON research_briefs(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_critic_session ON critic_reviews(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_signoffs_session ON scientist_signoffs(session_id)",
            "CREATE INDEX IF NOT EXISTS idx_memories_proj ON scientific_memories(project_id, organism, assay)",
            "CREATE INDEX IF NOT EXISTS idx_memories_scope ON scientific_memories(scope, generalizable)",
            "CREATE INDEX IF NOT EXISTS idx_user_sessions_user_active ON user_sessions(user_id, revoked_at, expires_at)",
            "CREATE INDEX IF NOT EXISTS idx_plan_steps_session ON plan_steps(session_id, order_index)",
            "CREATE INDEX IF NOT EXISTS idx_replay_share ON replay_snapshots(share_id)",
            "CREATE INDEX IF NOT EXISTS idx_runs_session ON runs(session_id, started_at)",
            "CREATE INDEX IF NOT EXISTS idx_events_session_run ON events(session_id, run_id, sequence)",
        ):
            conn.execute(statement)
        conn.execute(
            """
            DELETE FROM files
            WHERE rowid NOT IN (
                SELECT rowid
                FROM (
                    SELECT
                        rowid,
                        ROW_NUMBER() OVER (
                            PARTITION BY session_id, kind, path
                            ORDER BY created_at DESC, id DESC
                        ) AS rank
                    FROM files
                )
                WHERE rank = 1
            )
            """
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_files_session_kind_path ON files(session_id, kind, path)"
        )
        plan_columns = {row["name"] for row in conn.execute("PRAGMA table_info(plan_steps)").fetchall()}
        if "archived_at" not in plan_columns:
            conn.execute("ALTER TABLE plan_steps ADD COLUMN archived_at TEXT")
        project_columns = {row["name"] for row in conn.execute("PRAGMA table_info(projects)").fetchall()}
        if "archived_at" not in project_columns:
            conn.execute("ALTER TABLE projects ADD COLUMN archived_at TEXT")
        session_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "title" not in session_columns:
            conn.execute("ALTER TABLE sessions ADD COLUMN title TEXT")
        if "project_id" not in session_columns:
            conn.execute(
                "ALTER TABLE sessions ADD COLUMN project_id TEXT NOT NULL DEFAULT 'biomni-general-biology'"
            )
        file_columns = {row["name"] for row in conn.execute("PRAGMA table_info(files)").fetchall()}
        if "sha256" not in file_columns:
            conn.execute("ALTER TABLE files ADD COLUMN sha256 TEXT DEFAULT ''")
        claims_columns = {row["name"] for row in conn.execute("PRAGMA table_info(claims)").fetchall()}
        if "claim_json" not in claims_columns:
            conn.execute("ALTER TABLE claims ADD COLUMN claim_json TEXT DEFAULT ''")
        self._ensure_owner_columns(conn)
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_projects_owner_created ON projects(owner_user_id, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_owner_project_updated ON sessions(owner_user_id, project_id, updated_at)",
            "CREATE INDEX IF NOT EXISTS idx_files_owner_session_kind ON files(owner_user_id, session_id, kind)",
            "CREATE INDEX IF NOT EXISTS idx_runs_owner_session_started ON runs(owner_user_id, session_id, started_at)",
            "CREATE INDEX IF NOT EXISTS idx_events_owner_session_run ON events(owner_user_id, session_id, run_id, sequence)",
            "CREATE INDEX IF NOT EXISTS idx_replay_owner_session_created ON replay_snapshots(owner_user_id, session_id, created_at)",
        ):
            conn.execute(statement)
        now = _now()
        conn.execute(
            """
            INSERT INTO users(id, display_name, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
            """,
            (DEFAULT_DISABLED_USER_ID, "Local development user", now, now),
        )
        conn.execute(
            """
            INSERT INTO projects(id, owner_user_id, title, description, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                DEFAULT_PROJECT_ID,
                DEFAULT_DISABLED_USER_ID,
                DEFAULT_PROJECT_TITLE,
                DEFAULT_PROJECT_DESCRIPTION,
                now,
                now,
            ),
        )

    def _ensure_owner_columns(self, conn: sqlite3.Connection) -> None:
        for table in ("projects", "sessions", "files", "runs", "events", "replay_snapshots"):
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if "owner_user_id" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN owner_user_id TEXT")
            conn.execute(
                f"UPDATE {table} SET owner_user_id = ? WHERE owner_user_id IS NULL OR owner_user_id = ''",
                (DEFAULT_DISABLED_USER_ID,),
            )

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
                for row in conn.execute("SELECT * FROM projects WHERE archived_at IS NULL ORDER BY created_at ASC, id ASC")
            ]

    def get_project_for_user(self, project_id: str, user_scope: UserScope | AuthenticatedUser | str) -> ProjectRecord | None:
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

    def update_project(self, project_id: str, *, title: str | None = None, description: str | None = None) -> ProjectRecord | None:
        updated_at = _now()
        with self._connection_context() as conn:
            with conn:
                row = conn.execute("SELECT * FROM projects WHERE id = ? AND archived_at IS NULL", (project_id,)).fetchone()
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
            if conn.execute("SELECT 1 FROM projects WHERE id = ? AND archived_at IS NULL", (session.project_id,)).fetchone() is None:
                raise ValueError("project does not exist")
            conn.execute(
                """
                INSERT INTO sessions(id, project_id, owner_user_id, workspace_path, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET project_id=excluded.project_id, owner_user_id=excluded.owner_user_id, workspace_path=excluded.workspace_path, title=COALESCE(excluded.title, sessions.title), updated_at=excluded.updated_at
                """,
                (
                    session.id,
                    session.project_id,
                    session.owner_user_id,
                    session.workspace_path,
                    session.title,
                    session.created_at,
                    session.updated_at,
                ),
            )

    def save_session_for_user(self, session: ChatSession, user_scope: UserScope | AuthenticatedUser | str) -> None:
        session.owner_user_id = _user_id_from_scope(user_scope)
        self.save_session(session)

    def get_session(self, session_id: str) -> ChatSession | None:
        with self._connection_context() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                return None
            session = _stored_session_from_row(row)
            session.messages = [
                StoredMessage(role=item["role"], content=item["content"], created_at=item["created_at"])
                for item in conn.execute(
                    "SELECT role, content, created_at FROM messages WHERE session_id = ? ORDER BY id", (session_id,)
                )
            ]
            session.traces = [
                StoredTrace(type=item["type"], payload=json.loads(item["payload"]), created_at=item["created_at"])
                for item in conn.execute(
                    "SELECT type, payload, created_at FROM traces WHERE session_id = ? ORDER BY id", (session_id,)
                )
            ]
            event_traces = [
                _event_record_from_row(item).to_trace()
                for item in conn.execute(
                    """
                    SELECT event_id, run_id, session_id, owner_user_id, sequence, type, payload, error_summary, metadata, created_at
                    FROM events
                    WHERE session_id = ?
                    ORDER BY created_at, run_id, sequence
                    """,
                    (session_id,),
                )
            ]
            if event_traces:
                session.traces = [trace for trace in event_traces if not _is_internal_runtime_trace(trace)]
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

    def get_session_for_user(self, session_id: str, user_scope: UserScope | AuthenticatedUser | str) -> ChatSession | None:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT id FROM sessions WHERE id = ? AND owner_user_id = ?",
                (session_id, owner_user_id),
            ).fetchone()
        return self.get_session(session_id) if row is not None else None

    def list_sessions(self, project_id: str | None = None) -> list[ChatSession]:
        with self._connection_context() as conn:
            if project_id is not None:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE project_id = ? ORDER BY updated_at DESC, created_at DESC, id",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM sessions ORDER BY updated_at DESC, created_at DESC, id").fetchall()
            sessions = [_stored_session_from_row(row) for row in rows]
            counts = {
                row["id"]: row
                for row in conn.execute(
                    """
                    SELECT
                        sessions.id AS id,
                        COUNT(DISTINCT messages.id) AS message_count,
                        COUNT(DISTINCT CASE WHEN files.kind = 'file' THEN files.id END) AS file_count,
                        COUNT(DISTINCT CASE WHEN files.kind = 'artifact' THEN files.id END) AS artifact_count
                    FROM sessions
                    LEFT JOIN messages ON messages.session_id = sessions.id
                    LEFT JOIN files ON files.session_id = sessions.id
                    GROUP BY sessions.id
                    """
                )
            }
        for session in sessions:
            row = counts.get(session.id)
            if row is None:
                continue
            session.messages = [StoredMessage(role="", content="")] * int(row["message_count"] or 0)
            session.files = [StoredFile(id="", name="", path="", mime_type="", size_bytes=0) for _ in range(int(row["file_count"] or 0))]
            session.artifacts = [
                StoredFile(id="", name="", path="", mime_type="", size_bytes=0)
                for _ in range(int(row["artifact_count"] or 0))
            ]
        return sessions

    def list_sessions_for_user(
        self, user_scope: UserScope | AuthenticatedUser | str, project_id: str | None = None
    ) -> list[ChatSession]:
        owner_user_id = _user_id_from_scope(user_scope)
        with self._connection_context() as conn:
            if project_id is not None:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE owner_user_id = ? AND project_id = ? ORDER BY updated_at DESC, created_at DESC, id",
                    (owner_user_id, project_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE owner_user_id = ? ORDER BY updated_at DESC, created_at DESC, id",
                    (owner_user_id,),
                ).fetchall()
            sessions = [_stored_session_from_row(row) for row in rows]
            counts = {
                row["id"]: row
                for row in conn.execute(
                    """
                    SELECT
                        sessions.id AS id,
                        COUNT(DISTINCT messages.id) AS message_count,
                        COUNT(DISTINCT CASE WHEN files.kind = 'file' THEN files.id END) AS file_count,
                        COUNT(DISTINCT CASE WHEN files.kind = 'artifact' THEN files.id END) AS artifact_count
                    FROM sessions
                    LEFT JOIN messages ON messages.session_id = sessions.id
                    LEFT JOIN files ON files.session_id = sessions.id
                    WHERE sessions.owner_user_id = ?
                    GROUP BY sessions.id
                    """,
                    (owner_user_id,),
                )
            }
        for session in sessions:
            row = counts.get(session.id)
            if row is None:
                continue
            session.messages = [StoredMessage(role="", content="")] * int(row["message_count"] or 0)
            session.files = [StoredFile(id="", name="", path="", mime_type="", size_bytes=0) for _ in range(int(row["file_count"] or 0))]
            session.artifacts = [
                StoredFile(id="", name="", path="", mime_type="", size_bytes=0)
                for _ in range(int(row["artifact_count"] or 0))
            ]
        return sessions

    def add_message(self, session_id: str, message: StoredMessage) -> None:
        with self._connection_context() as conn:
            conn.execute(
                "INSERT INTO messages(session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, message.role, message.content, message.created_at),
            )
            self._touch(conn, session_id)

    def add_trace(self, session_id: str, trace: StoredTrace) -> None:
        with self._connection_context() as conn:
            conn.execute(
                "INSERT INTO traces(session_id, type, payload, created_at) VALUES (?, ?, ?, ?)",
                (session_id, trace.type, json.dumps(trace.payload, ensure_ascii=False), trace.created_at),
            )

    def add_file(self, session_id: str, file: StoredFile, *, kind: str) -> None:
        with self._connection_context() as conn:
            session = conn.execute("SELECT owner_user_id FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if session is None:
                raise KeyError(session_id)
            owner_user_id = session["owner_user_id"]
            existing = conn.execute(
                "SELECT id FROM files WHERE session_id = ? AND kind = ? AND path = ?",
                (session_id, kind, file.path),
            ).fetchone()
            file_id = existing["id"] if existing is not None else file.id
            conn.execute(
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
            self._touch(conn, session_id)

    def add_file_for_user(
        self, session_id: str, file: StoredFile, *, kind: str, user_scope: UserScope | AuthenticatedUser | str
    ) -> None:
        if self.get_session_for_user(session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        self.add_file(session_id, file, kind=kind)

    def create_run(self, run: RunRecord) -> None:
        with self._connection_context() as conn, conn:
            if not conn.in_transaction:
                conn.execute("BEGIN IMMEDIATE")
            session = conn.execute("SELECT owner_user_id FROM sessions WHERE id = ?", (run.session_id,)).fetchone()
            if session is None:
                raise ValueError("session does not exist")
            run.owner_user_id = session["owner_user_id"]
            inserted = conn.execute(
                """
                INSERT INTO runs(id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata)
                SELECT ?, ?, ?, ?, ?, ?, ?, ?
                WHERE NOT EXISTS (SELECT 1 FROM runs WHERE session_id = ? AND status = 'running')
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
                    run.session_id,
                ),
            )
            if inserted.rowcount != 1:
                raise ValueError("session already has an active run")
            self._touch(conn, run.session_id)

    def complete_run(self, session_id: str, run_id: str, *, status: str, error_summary: str | None = None) -> None:
        ended_at = _now()
        with self._connection_context() as conn:
            result = conn.execute(
                """
                UPDATE runs
                SET status = ?, ended_at = ?, error_summary = ?
                WHERE id = ? AND session_id = ? AND status != 'cancelled'
                """,
                (status, ended_at, error_summary, run_id, session_id),
            )
            if result.rowcount != 1:
                existing = conn.execute("SELECT 1 FROM runs WHERE id = ? AND session_id = ?", (run_id, session_id)).fetchone()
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
                    SET status = 'cancelled', ended_at = ?, error_summary = ?
                    WHERE id = ? AND session_id = ? AND status = 'running'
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
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata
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
                    SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata
                    FROM runs
                    WHERE session_id = ?
                    ORDER BY started_at, id
                    """,
                    (session_id,),
                )
            ]

    def get_run(self, session_id: str, run_id: str) -> RunRecord | None:
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata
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
                SELECT id, session_id, owner_user_id, status, started_at, ended_at, error_summary, metadata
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

    def list_events_for_user(
        self, session_id: str, user_scope: UserScope | AuthenticatedUser | str, run_id: str | None = None
    ) -> list[EventRecord]:
        if self.get_session_for_user(session_id, user_scope) is None:
            return []
        return self.list_events(session_id, run_id=run_id)

    def save_plan_approval(self, approval: PlanApprovalRecord) -> None:
        with self._connection_context() as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO plan_approvals(
                        approval_id, session_id, run_id, plan_id, status, summary, steps, reason, created_at, updated_at, decided_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(approval_id) DO UPDATE SET
                        status = excluded.status,
                        summary = excluded.summary,
                        steps = excluded.steps,
                        reason = excluded.reason,
                        updated_at = excluded.updated_at,
                        decided_at = excluded.decided_at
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
                        approval.created_at,
                        approval.updated_at,
                        approval.decided_at,
                    ),
                )
                self._touch(conn, approval.session_id)

    def get_plan_approval(self, session_id: str) -> PlanApprovalRecord | None:
        with self._connection_context() as conn:
            row = conn.execute(
                """
                SELECT approval_id, session_id, run_id, plan_id, status, summary, steps, reason, created_at, updated_at, decided_at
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
                    SELECT approval_id, session_id, run_id, plan_id, status, summary, steps, reason, created_at, updated_at, decided_at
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
        if self.get_session_for_user(session_id, user_scope) is None:
            return False
        return self.archive_task(session_id, task_id)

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
        if self.get_session_for_user(replay.session_id, user_scope) is None:
            raise ValueError("session does not belong to user")
        replay.owner_user_id = _user_id_from_scope(user_scope)
        self.save_replay(replay)

    def get_replay(self, share_id: str) -> StoredReplay | None:
        with self._connection_context() as conn:
            row = conn.execute("SELECT * FROM replay_snapshots WHERE share_id = ?", (share_id,)).fetchone()
            if row is None:
                return None
            return StoredReplay(
                id=row["id"],
                share_id=row["share_id"],
                session_id=row["session_id"],
                snapshot=json.loads(row["snapshot"]),
                created_at=row["created_at"],
                owner_user_id=row["owner_user_id"],
            )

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
                if conn.execute(
                    "SELECT 1 FROM runs WHERE session_id = ? AND status = 'running'", (session_id,)
                ).fetchone() is not None:
                    raise ValueError("Session has an active run; stop it before deleting.")
                for table in ("messages", "traces", "files", "plan_steps", "plan_approvals", "replay_snapshots", "events", "runs"):
                    conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                return True


    def update_session_timestamp(self, session_id: str) -> None:
        with self._connection_context() as conn:
            self._touch(conn, session_id)

    def update_session_title(self, session_id: str, title: str) -> None:
        with self._connection_context() as conn:
            conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (title, _now(), session_id))

    def create_user(self, user_id: str, username: str, email: str, display_name: str, password_hash: str) -> bool:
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
            conn.execute("UPDATE user_sessions SET last_seen_at = ? WHERE id = ?", (now, session_id))
            session = _user_session_from_row(row)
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

    def save_template(self, template_id: str, owner_user_id: str, title: str, description: str, prompt: str, category: str | None = None, is_builtin: bool = False) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute(
                """INSERT INTO task_templates (id, owner_user_id, title, description, prompt, category, is_builtin, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET title=?, description=?, prompt=?, category=?, updated_at=?""",
                (template_id, owner_user_id, title, description, prompt, category, 1 if is_builtin else 0, now, now,
                 title, description, prompt, category, now),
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
                {'id': r['id'], 'owner_user_id': r['owner_user_id'], 'title': r['title'],
                 'description': r['description'] or '', 'prompt': r['prompt'],
                 'category': r['category'] or '', 'is_builtin': str(bool(r['is_builtin'])).lower(),
                 'created_at': r['created_at']}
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
            if owner_user_id and row['owner_user_id'] != owner_user_id and not row['is_builtin']:
                return None
            return {'id': row['id'], 'owner_user_id': row['owner_user_id'], 'title': row['title'],
                    'description': row['description'] or '', 'prompt': row['prompt'],
                    'category': row['category'] or '', 'is_builtin': str(bool(row['is_builtin'])).lower(),
                    'created_at': row['created_at']}

    def delete_template(self, template_id: str, owner_user_id: str) -> bool:
        with self._connection_context() as conn:
            result = conn.execute(
                "DELETE FROM task_templates WHERE id = ? AND owner_user_id = ? AND is_builtin = 0",
                (template_id, owner_user_id),
            )
            return result.rowcount > 0

    def save_research_contract(self, session_id: str, contract: dict[str, Any]) -> None:
        now = _now()
        with self._connection_context() as conn:
            project_id = contract.get("project_id", DEFAULT_PROJECT_ID)
            conn.execute(
                """
                INSERT INTO research_contracts (session_id, project_id, contract_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    contract_json = excluded.contract_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, project_id, json.dumps(contract, ensure_ascii=False), now, now),
            )
            self._touch(conn, session_id)

    def get_research_contract(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT contract_json FROM research_contracts WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["contract_json"])

    def save_dataset_manifest(self, session_id: str, manifest: dict[str, Any]) -> None:
        now = _now()
        dataset_id = manifest.get("dataset_id", f"dataset-{session_id}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO dataset_manifests (session_id, dataset_id, manifest_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    dataset_id = excluded.dataset_id,
                    manifest_json = excluded.manifest_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, dataset_id, json.dumps(manifest, ensure_ascii=False), now, now),
            )
            self._touch(conn, session_id)

    def get_dataset_manifest(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT manifest_json FROM dataset_manifests WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["manifest_json"])

    def save_validation_results(self, session_id: str, results: list[dict[str, Any]]) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute("DELETE FROM validation_results WHERE session_id = ?", (session_id,))
            for r in results:
                conn.execute(
                    """
                    INSERT INTO validation_results (session_id, gate_type, check_name, passed, severity, message, details_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        r.get("gate_type", "computational"),
                        r.get("check_name", "unnamed"),
                        1 if r.get("passed", False) else 0,
                        r.get("severity", "INFO"),
                        r.get("message", ""),
                        json.dumps(r.get("details", {}), ensure_ascii=False),
                        now,
                    ),
                )
            self._touch(conn, session_id)

    def get_validation_results(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT gate_type, check_name, passed, severity, message, details_json, created_at FROM validation_results WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
            return [
                {
                    "gate_type": row["gate_type"],
                    "check_name": row["check_name"],
                    "passed": bool(row["passed"]),
                    "severity": row["severity"],
                    "message": row["message"],
                    "details": json.loads(row["details_json"]) if row["details_json"] else {},
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    def save_claim(self, session_id: str, claim: dict[str, Any]) -> None:
        now = _now()
        claim_id = claim.get("claim_id", f"claim-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(claims)").fetchall()}
            if "statement" in cols:
                conn.execute(
                    """
                    INSERT INTO claims (claim_id, session_id, statement, claim_type, supporting_artifacts, effect_summary, confidence, created_at, claim_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(claim_id) DO UPDATE SET
                        session_id = excluded.session_id,
                        statement = excluded.statement,
                        claim_type = excluded.claim_type,
                        supporting_artifacts = excluded.supporting_artifacts,
                        effect_summary = excluded.effect_summary,
                        confidence = excluded.confidence,
                        claim_json = excluded.claim_json
                    """,
                    (
                        claim_id,
                        session_id,
                        claim.get("statement", ""),
                        claim.get("claim_type", "association"),
                        json.dumps(claim.get("supporting_artifacts", []), ensure_ascii=False),
                        json.dumps(claim.get("effect_summary", {}), ensure_ascii=False),
                        claim.get("confidence", "high"),
                        now,
                        json.dumps(claim, ensure_ascii=False),
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO claims (claim_id, session_id, claim_json, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(claim_id) DO UPDATE SET
                        session_id = excluded.session_id,
                        claim_json = excluded.claim_json
                    """,
                    (
                        claim_id,
                        session_id,
                        json.dumps(claim, ensure_ascii=False),
                        now,
                    ),
                )
            self._touch(conn, session_id)

    def get_claims(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT claim_json FROM claims WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            return [json.loads(row["claim_json"]) for row in rows if row["claim_json"]]

    def save_evidences(self, session_id: str, evidences: list[dict[str, Any]]) -> None:
        now = _now()
        with self._connection_context() as conn:
            conn.execute("DELETE FROM evidences WHERE session_id = ?", (session_id,))
            for ev in evidences:
                ev_id = ev.get("evidence_id", f"ev-{uuid4().hex[:8]}")
                conn.execute(
                    """
                    INSERT INTO evidences (evidence_id, session_id, evidence_json, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(evidence_id) DO UPDATE SET
                        evidence_json = excluded.evidence_json
                    """,
                    (ev_id, session_id, json.dumps(ev, ensure_ascii=False), now),
                )
            self._touch(conn, session_id)

    def get_evidences(self, session_id: str) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            rows = conn.execute(
                "SELECT evidence_json FROM evidences WHERE session_id = ?",
                (session_id,),
            ).fetchall()
            return [json.loads(row["evidence_json"]) for row in rows if row["evidence_json"]]

    def save_research_brief(self, session_id: str, brief: dict[str, Any]) -> None:
        now = _now()
        brief_id = brief.get("brief_id", f"brief-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO research_briefs (session_id, brief_id, brief_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    brief_id = excluded.brief_id,
                    brief_json = excluded.brief_json,
                    created_at = excluded.created_at
                """,
                (session_id, brief_id, json.dumps(brief, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_research_brief(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT brief_json FROM research_briefs WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["brief_json"])

    def save_critic_review(self, session_id: str, review: dict[str, Any]) -> None:
        now = _now()
        review_id = review.get("review_id", f"rev-{uuid4().hex[:8]}")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO critic_reviews (session_id, review_id, review_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    review_id = excluded.review_id,
                    review_json = excluded.review_json,
                    created_at = excluded.created_at
                """,
                (session_id, review_id, json.dumps(review, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_critic_review(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT review_json FROM critic_reviews WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["review_json"])

    def save_signoff(self, session_id: str, signoff: dict[str, Any]) -> None:
        now = _now()
        signoff_id = signoff.get("signoff_id", f"sign-{uuid4().hex[:8]}")
        signer_name = signoff.get("signer_name", "")
        decision = signoff.get("decision", "APPROVED_FOR_PUBLICATION")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO scientist_signoffs (session_id, signoff_id, signer_name, decision, signoff_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    signoff_id = excluded.signoff_id,
                    signer_name = excluded.signer_name,
                    decision = excluded.decision,
                    signoff_json = excluded.signoff_json,
                    created_at = excluded.created_at
                """,
                (session_id, signoff_id, signer_name, decision, json.dumps(signoff, ensure_ascii=False), now),
            )
            self._touch(conn, session_id)

    def get_signoff(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT signoff_json FROM scientist_signoffs WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["signoff_json"])

    def save_scientific_memory(self, memory: dict[str, Any]) -> None:
        now = _now()
        mem_id = memory.get("memory_id")
        proj_id = memory.get("project_id")
        sess_id = memory.get("session_id")
        m_type = memory.get("memory_type", "semantic")
        scope = memory.get("scope", "project")
        organism = memory.get("organism")
        assay = memory.get("assay")
        condition = memory.get("condition")
        gen = 1 if memory.get("generalizable") else 0
        conf = memory.get("confidence", "medium")
        approved_by = memory.get("approved_by")
        stmt = memory.get("statement", "")
        with self._connection_context() as conn:
            conn.execute(
                """
                INSERT INTO scientific_memories (
                    memory_id, project_id, session_id, memory_type, scope,
                    organism, assay, condition, generalizable, confidence,
                    approved_by, statement, memory_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    project_id = excluded.project_id,
                    session_id = excluded.session_id,
                    memory_type = excluded.memory_type,
                    scope = excluded.scope,
                    organism = excluded.organism,
                    assay = excluded.assay,
                    condition = excluded.condition,
                    generalizable = excluded.generalizable,
                    confidence = excluded.confidence,
                    approved_by = excluded.approved_by,
                    statement = excluded.statement,
                    memory_json = excluded.memory_json,
                    created_at = excluded.created_at
                """,
                (
                    mem_id, proj_id, sess_id, m_type, scope,
                    organism, assay, condition, gen, conf,
                    approved_by, stmt, json.dumps(memory, ensure_ascii=False), now,
                ),
            )
            if sess_id:
                self._touch(conn, sess_id)

    def get_scientific_memory(self, memory_id: str) -> dict[str, Any] | None:
        with self._connection_context() as conn:
            row = conn.execute(
                "SELECT memory_json FROM scientific_memories WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["memory_json"])

    def list_scientific_memories(
        self,
        project_id: str | None = None,
        include_global: bool = True,
    ) -> list[dict[str, Any]]:
        with self._connection_context() as conn:
            if project_id and include_global:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE project_id = ? OR scope = 'global' ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            elif project_id:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE project_id = ? ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            elif include_global:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories WHERE scope = 'global' ORDER BY created_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT memory_json FROM scientific_memories ORDER BY created_at DESC"
                ).fetchall()
            return [json.loads(row["memory_json"]) for row in rows if row["memory_json"]]

    def _touch(self, conn: sqlite3.Connection, session_id: str) -> None:
        conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (_now(), session_id))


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
    return ChatSession(
        id=row["id"],
        project_id=row["project_id"] if "project_id" in row.keys() else DEFAULT_PROJECT_ID,
        workspace_path=row["workspace_path"],
        title=row["title"] if "title" in row.keys() else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        owner_user_id=row["owner_user_id"] if "owner_user_id" in row.keys() else DEFAULT_DISABLED_USER_ID,
    )


def _run_record_from_row(row: sqlite3.Row) -> RunRecord:
    return RunRecord(
        id=row["id"],
        session_id=row["session_id"],
        status=row["status"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        error_summary=row["error_summary"],
        metadata=json.loads(row["metadata"]),
        owner_user_id=row["owner_user_id"] if "owner_user_id" in row.keys() else DEFAULT_DISABLED_USER_ID,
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
    return PlanApprovalRecord(
        approval_id=row["approval_id"],
        session_id=row["session_id"],
        run_id=row["run_id"],
        plan_id=row["plan_id"],
        status=row["status"],
        summary=row["summary"],
        steps=steps if isinstance(steps, list) else [],
        reason=row["reason"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        decided_at=row["decided_at"],
    )


def _is_internal_runtime_trace(trace: StoredTrace) -> bool:
    metadata = trace.payload.get("metadata") if isinstance(trace.payload, dict) else None
    return trace.type == "trace" and isinstance(metadata, dict) and metadata.get("phase") == "runtime_started"
