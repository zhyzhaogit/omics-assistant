from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from omics_assistant.agent.events import AgentEvent

DEFAULT_PROJECT_ID = "biomni-general-biology"
DEFAULT_PROJECT_TITLE = "Omics Assistant Research"
DEFAULT_PROJECT_DESCRIPTION = "General biomedical analysis workspace"
DEFAULT_DISABLED_USER_ID = "user-local-dev"


def default_project_id_for_user(user_id: str) -> str:
    """Return the stable default-project identifier for a user."""
    if user_id == DEFAULT_DISABLED_USER_ID:
        return DEFAULT_PROJECT_ID
    digest = sha256(user_id.encode("utf-8")).hexdigest()[:12]
    return f"{DEFAULT_PROJECT_ID}-{digest}"


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class UserScope:
    user_id: str = DEFAULT_DISABLED_USER_ID


@dataclass(slots=True)
class AuthenticatedUser:
    id: str = DEFAULT_DISABLED_USER_ID
    email: str | None = None
    username: str | None = None
    display_name: str | None = None


@dataclass(slots=True)
class UserRecord:
    id: str
    email: str | None = None
    username: str | None = None
    display_name: str | None = None
    password_hash: str | None = None
    disabled_at: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)


@dataclass(slots=True)
class UserSessionRecord:
    id: str
    user_id: str
    csrf_token_hash: str
    expires_at: str
    created_at: str = field(default_factory=_now)
    last_seen_at: str = field(default_factory=_now)
    revoked_at: str | None = None
    user_agent: str | None = None
    ip_prefix: str | None = None


@dataclass(slots=True)
class ProjectRecord:
    id: str
    title: str
    description: str | None = None
    archived_at: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class StoredMessage:
    role: str
    content: str
    created_at: str = field(default_factory=_now)
    run_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = {"role": self.role, "content": self.content, "created_at": self.created_at}
        if self.run_id:
            result["run_id"] = self.run_id
        return result


@dataclass(slots=True)
class StoredTrace:
    type: str
    payload: dict[str, Any]
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "payload": self.payload, "created_at": self.created_at}


@dataclass(slots=True)
class StoredFile:
    id: str
    name: str
    path: str
    mime_type: str
    size_bytes: int
    sha256: str = ""
    created_at: str = field(default_factory=_now)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "path": self.path,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "created_at": self.created_at,
        }


@dataclass(slots=True)
class StoredPlanStep:
    id: str
    title: str
    status: str = "pending"
    error: str | None = None
    order_index: int = 0
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    completed_at: str | None = None
    archived_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "order_index": self.order_index,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
            "archived_at": self.archived_at,
        }


@dataclass(slots=True)
class ChatSession:
    id: str
    project_id: str = DEFAULT_PROJECT_ID
    workspace_path: str | None = None
    title: str | None = None
    parent_session_id: str | None = None
    forked_from_message_index: int | None = None
    messages: list[StoredMessage] = field(default_factory=list)
    traces: list[StoredTrace] = field(default_factory=list)
    files: list[StoredFile] = field(default_factory=list)
    artifacts: list[StoredFile] = field(default_factory=list)
    plan_steps: list[StoredPlanStep] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "workspace_path": self.workspace_path,
            "title": self.title or self.id,
            "parent_session_id": self.parent_session_id,
            "forked_from_message_index": self.forked_from_message_index,
            "message_count": len(self.messages),
            "messages": [message.to_dict() for message in self.messages],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(slots=True)
class RunRecord:
    id: str
    session_id: str
    status: str = "running"
    started_at: str = field(default_factory=_now)
    ended_at: str | None = None
    error_summary: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID
    worker_instance_id: str | None = None
    heartbeat_at: str | None = None
    checkpoint_json: str | None = None

    def can_retry(self) -> bool:
        context = self.metadata.get("input_context")
        return (
            self.status in {"completed", "failed", "cancelled"}
            and not self.metadata.get("protocol_id")
            and isinstance(self.metadata.get("request_options"), dict)
            and isinstance(context, dict)
            and not context.get("validation_context_invalidated")
            and isinstance(context.get("contract"), dict)
            and isinstance(context.get("inputs"), list)
            and all(isinstance(item, dict) and item.get("sha256") for item in context["inputs"])
        )

    def frozen_report(self) -> dict[str, Any] | None:
        governance = self.metadata.get("governance")
        if not isinstance(governance, dict):
            return None
        report = governance.get("report")
        if not isinstance(report, dict):
            return None
        if report.get("run_id") != self.id or report.get("session_id") != self.session_id:
            return None
        return report

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "status": self.status,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "error_summary": self.error_summary,
            "metadata": deepcopy(self.metadata),
        }


@dataclass(slots=True)
class EventRecord:
    event_id: str
    run_id: str
    session_id: str
    sequence: int
    type: str
    payload: dict[str, Any]
    error_summary: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID

    @classmethod
    def from_event(
        cls, session_id: str, run_id: str, event: AgentEvent, *, error_summary: str | None = None
    ) -> EventRecord:
        """Storage assigns sequence and ownership when the record is appended."""
        return cls(
            event_id=f"event-{uuid4().hex}",
            session_id=session_id,
            run_id=run_id,
            sequence=0,
            type=event.type,
            payload=event.to_dict(),
            error_summary=error_summary,
            metadata=dict(event.metadata or {}),
            created_at=event.timestamp,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "sequence": self.sequence,
            "type": self.type,
            "payload": self.payload,
            "error_summary": self.error_summary,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }

    def to_trace(self) -> StoredTrace:
        return StoredTrace(type=self.type, payload=self.payload, created_at=self.created_at)


@dataclass(slots=True)
class PlanApprovalRecord:
    approval_id: str
    session_id: str
    run_id: str
    status: str
    summary: str
    steps: list[dict[str, Any]] = field(default_factory=list)
    plan_id: str | None = None
    reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    decided_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        meta = self.metadata if isinstance(self.metadata, dict) else {}
        approval_kind = meta.get("approval_kind")
        package_request = meta.get("package_request")
        return {
            "approval_id": self.approval_id,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "plan_id": self.plan_id,
            "status": self.status,
            "summary": self.summary,
            "steps": self.steps,
            "feedback": self.reason,
            "reason": self.reason,
            "approval_kind": str(approval_kind) if isinstance(approval_kind, str) and approval_kind else "plan",
            "package_request": package_request if isinstance(package_request, dict) else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "decided_at": self.decided_at,
        }


@dataclass(slots=True)
class StoredReplay:
    id: str
    share_id: str
    session_id: str
    snapshot: dict[str, Any]
    created_at: str = field(default_factory=_now)
    owner_user_id: str = DEFAULT_DISABLED_USER_ID
    revoked_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.share_id,
            "replay_id": self.id,
            "session_id": self.session_id,
            "created_at": self.created_at,
            **self.snapshot,
        }
