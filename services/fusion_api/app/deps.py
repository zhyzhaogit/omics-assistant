"""Typed dependency container replacing ``main_helpers = globals()`` in Fusion API routers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator
    from pathlib import Path

    from fastapi import Request

    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main_models import AuthenticatedUser, ChatSession, StoredFile, StoredPlanStep
    from services.fusion_api.app.schemas import ChatMessageRequest
    from services.fusion_api.app.storage import FusionStorage


class SessionLookup(Protocol):
    def __call__(self, storage: FusionStorage, session_id: str, *, include_traces: bool = False) -> ChatSession: ...


@dataclass(slots=True)
class FusionAppDeps:
    """Explicitly typed helpers shared between ``main.py`` and Fusion API routers."""

    # Auth & session lookups
    current_user: Callable[[], AuthenticatedUser]
    is_auth_disabled: Callable[[], bool]
    get_session_or_404: SessionLookup
    get_session_meta_or_404: Callable[[FusionStorage, str], ChatSession]
    get_file_or_404: Callable[[ChatSession, str], StoredFile]
    get_artifact_or_404: Callable[[ChatSession, str], StoredFile]
    session_summary: Callable[..., dict[str, Any]]
    title_from_message: Callable[[str], str]

    # Workspace, path safety, uploads & artifact previews
    is_safe_identifier: Callable[[str], bool]
    is_safe_relative_path: Callable[[str], bool]
    workspace_path_for_session: Callable[..., str]
    ensure_workspace_dir: Callable[[Path, str], Path]
    cleanup_session_workspace: Callable[[FusionStorage, Path, ChatSession], None]
    safe_artifact_file: Callable[[Path, str | None, str], Path]
    safe_workspace_write_file: Callable[[Path, str | None, str], Path]
    stored_file_preview: Callable[..., dict[str, Any]]
    artifact_preview: Callable[[str, StoredFile, Path], dict[str, Any]]
    stream_request_body_to_file: Callable[[Request, Path, int], Awaitable[tuple[int, str]]]
    workspace_file_snapshot: Callable[[Path, ChatSession], dict[str, dict[str, int]]]
    run_workspace_snapshot: Callable[[dict[str, Any] | None], dict[str, dict[str, int]]]
    reconcile_workspace_artifacts: Callable[..., Any]
    snapshot_run_artifact: Callable[[Path, ChatSession, StoredFile, str, bool], StoredFile | None]
    has_analysis_evidence: Callable[[FusionStorage, str, str], bool]
    compute_file_sha256: Callable[[Path], str]

    # Plan, run control & runtime streaming
    plan_to_dict: Callable[[ChatSession], dict[str, Any]]
    active_plan_steps: Callable[[ChatSession], list[StoredPlanStep]]
    append_control_event: Callable[..., Any]
    has_cancellation_request: Callable[[FusionStorage, str, str], bool]
    use_fusion_orchestrator: Callable[[ChatMessageRequest], bool]
    use_model_tool_loop: Callable[[ChatMessageRequest], bool]
    suppress_lifecycle_noise: Callable[[ChatMessageRequest], bool]
    artifact_from_event: Callable[[AgentEvent], StoredFile | None]
    event_with_run_id: Callable[[AgentEvent, str], AgentEvent]
    is_lifecycle_noise_event: Callable[[AgentEvent], bool]
    is_registered_input_artifact: Callable[[AgentEvent, ChatSession], bool]
    is_runtime_provenance_event: Callable[[AgentEvent], bool]
    sanitize_runtime_event: Callable[[AgentEvent], AgentEvent]
    stream_runtime_events_with_recovery: Callable[..., Iterator[AgentEvent]]
    stream_with_runtime_heartbeats: Callable[..., Iterator[AgentEvent | None]]
    load_executor_environments: Callable[..., dict[str, Any] | None]

    # Governance & orchestrator seams
    ensure_session_contract: Callable[..., dict[str, Any]]
    finalize_session_governance: Callable[..., dict[str, Any] | None]
    orchestrator_cls: type[Any]
