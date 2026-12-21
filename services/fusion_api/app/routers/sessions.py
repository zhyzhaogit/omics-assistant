"""Session lifecycle, capabilities, projection, events, and traces routes (/api/v1)."""


import inspect
import json
import logging
import mimetypes
import os
import queue
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from uuid import uuid4

from biomni.agent.events import AgentEvent, error_event, plan_approved, plan_rejected
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.failure_tracker import sanitize_failure_message
from biomni.agent.orchestrator import FusionAgentOrchestrator
from biomni.agent.runtime_client import BiomniRuntimeClient
from biomni.governance.contract import StudyDesign
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from services.fusion_api.app.artifact_helpers import (
    _artifact_preview,
    _artifact_tree,
    _cleanup_session_workspace,
    _ensure_workspace_dir,
    _file_content_url,
    _has_analysis_evidence,
    _is_safe_identifier,
    _is_safe_relative_path,
    _reconcile_workspace_artifacts,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _snapshot_run_artifact,
    _stored_file_preview,
    _workspace_file_snapshot,
)
from services.fusion_api.app.artifact_policy import is_core_dump
from services.fusion_api.app.auth import current_user_from_request, install_auth_routes, require_csrf_token
from services.fusion_api.app.capabilities import build_capabilities
from services.fusion_api.app.event_records import build_events_page
from services.fusion_api.app.governance_pipeline import (
    compute_file_sha256,
    ensure_session_contract,
    finalize_session_governance,
    persist_session_evidence,
    prepare_confirmed_design,
)
from services.fusion_api.app.main_models import (
    DEFAULT_PROJECT_ID,
    AuthenticatedUser,
    ChatSession,
    EventRecord,
    ProjectRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredTrace,
    default_project_id_for_user,
)
from services.fusion_api.app.plan_sync import (
    _active_plan_steps,
    _apply_plan_event,
    _plan_to_dict,
)
from services.fusion_api.app.projections import build_session_projection
from services.fusion_api.app.replay_render import _render_replay_html as _render_replay_html
from services.fusion_api.app.run_evidence import (
    latest_analysis_run,
)
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance
from services.fusion_api.app.storage import FusionStorage, MemoryFusionStorage, SQLiteFusionStorage

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
from fastapi import APIRouter
from services.fusion_api.app.context_compaction import compact_session_messages
from services.fusion_api.app.schemas import (
    ChatMessageRequest,
    CompactSessionRequest,
    CreateChatSessionRequest,
    FileMetadataRequest,
    PlanApprovalDecisionRequest,
    UpdateChatSessionRequest,
)

_logger = logging.getLogger("biomni.fusion")


def build_sessions_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    fusion_web_dist: Path | None,
    upload_limit_bytes: int,
    executor_environments_factory: Callable[[], list[dict[str, Any]]] | None,
    session_lifecycle_lock: threading.Lock,
    make_runtime_client: Callable[[], Any],
    settle_requested_cancellations: Callable[[ChatSession], None],
    main_helpers: dict[str, Any],
    session_summary: Callable[[ChatSession], dict[str, Any]] | None = None,
) -> APIRouter:
    router = APIRouter(tags=["sessions"])
    _current_user = main_helpers["_current_user"]
    _session_summary = session_summary or main_helpers["_session_summary"]
    _pure_session_summary = main_helpers["_session_summary"]
    _get_session_or_404 = main_helpers["_get_session_or_404"]
    _get_session_meta_or_404 = main_helpers["_get_session_meta_or_404"]
    _ensure_workspace_dir = main_helpers["_ensure_workspace_dir"]
    _cleanup_session_workspace = main_helpers["_cleanup_session_workspace"]
    _workspace_path_for_session = main_helpers["_workspace_path_for_session"]
    _is_safe_identifier = main_helpers["_is_safe_identifier"]
    _is_auth_disabled = main_helpers["_is_auth_disabled"]
    _load_executor_environments = main_helpers["_load_executor_environments"]

    @router.get("/api/v1/capabilities")
    def get_capabilities() -> dict[str, Any]:
        ui_mode = "dual" if fusion_web_dist is not None else os.environ.get("FUSION_UI_MODE", "legacy")
        return build_capabilities(
            storage=storage,
            upload_max_bytes=upload_limit_bytes,
            ui_mode=ui_mode,
            executor_environments=_load_executor_environments(executor_environments_factory),
        )


    @router.get("/api/v1/sessions")
    def list_sessions() -> dict[str, Any]:
        sessions = storage.list_sessions_for_user(_current_user())
        statuses = storage.latest_run_statuses([session.id for session in sessions])
        return {
            "sessions": [
                _pure_session_summary(session, latest_run_status=statuses.get(session.id))
                for session in sessions
            ]
        }

    @router.post("/api/v1/sessions")
    def create_session(request: CreateChatSessionRequest) -> dict[str, Any]:
        with session_lifecycle_lock:
            session_id = request.session_id or f"sess-{uuid4().hex}"
            if not _is_safe_identifier(session_id):
                raise HTTPException(status_code=400, detail="Unsafe session id")
            if storage.get_session(session_id) is not None:
                raise HTTPException(status_code=409, detail="Session already exists")
            current_user = _current_user()
            default_project = storage.ensure_default_project(current_user)
            project_id = default_project.id if request.project_id in {None, DEFAULT_PROJECT_ID} else request.project_id
            if storage.get_project_for_user(project_id, current_user) is None:
                raise HTTPException(status_code=404, detail="Project not found")
            workspace_path = _workspace_path_for_session(
                user=current_user,
                project_id=project_id,
                session_id=session_id,
                requested_workspace_path=request.workspace_path,
            )
            _ensure_workspace_dir(artifact_workspace_root, workspace_path)
            runtime_session = make_runtime_client().create_session(
                workspace_path=workspace_path,
                session_id=session_id,
            )
            session = ChatSession(
                id=runtime_session.get("session_id") or session_id,
                project_id=project_id,
                workspace_path=workspace_path if not _is_auth_disabled() else runtime_session.get("workspace_path") or workspace_path,
            )
            storage.save_session_for_user(session, current_user)
            return session.to_dict()

    @router.get("/api/v1/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return session.to_dict()

    @router.patch("/api/v1/sessions/{session_id}")
    def update_session(session_id: str, request: UpdateChatSessionRequest) -> dict[str, Any]:
        session = _get_session_meta_or_404(storage, session_id)
        clean_title = request.title.strip()
        if not clean_title:
            raise HTTPException(status_code=400, detail="Session title cannot be empty")
        storage.update_session_title(session.id, clean_title)
        updated = _get_session_or_404(storage, session_id)
        return _session_summary(updated)

    @router.delete("/api/v1/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str) -> Response:
        with session_lifecycle_lock:
            current_user = _current_user()
            session = storage.get_session_meta_for_user(session_id, current_user)
            if session is None:
                raise HTTPException(status_code=404, detail="Session not found")
            try:
                deleted = storage.delete_session_for_user(session_id, current_user)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            if not deleted:
                raise HTTPException(status_code=404, detail="Session not found")
            _cleanup_session_workspace(storage, artifact_workspace_root, session)
            try:
                delete_fn = getattr(make_runtime_client(), "delete_session", None)
                if callable(delete_fn):
                    delete_fn(session_id)
            except Exception:
                _logger.warning("Best-effort runtime delete_session failed for %s", session_id, exc_info=True)
            return Response(status_code=204)

    @router.get("/api/v1/sessions/{session_id}/projection")
    def get_projection(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        settle_requested_cancellations(session)
        workspace = artifact_workspace_root / (session.workspace_path or session.id)
        return build_session_projection(storage, session, workspace=workspace)

    @router.get("/api/v1/sessions/{session_id}/events")
    def get_events(
        session_id: str,
        run_id: str | None = None,
        after_sequence: int = 0,
        limit: int = 200,
        exclude_deltas: bool = False,
    ) -> dict[str, Any]:
        _get_session_meta_or_404(storage, session_id)
        current_user = _current_user()
        if run_id is not None and storage.get_run_for_user(session_id, run_id, current_user) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        try:
            events = storage.list_events_for_user(session_id, current_user, run_id=run_id)
            if exclude_deltas:
                events = [event for event in events if event.type != "assistant_delta"]
            return build_events_page(
                storage,
                session_id=session_id,
                run_id=run_id,
                after_sequence=after_sequence,
                limit=limit,
                events=events,
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid_pagination") from None

    @router.get("/api/v1/sessions/{session_id}/traces")
    def get_traces(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"traces": [trace.to_dict() for trace in session.traces]}

    @router.post("/api/v1/sessions/{session_id}/compact")
    def compact_session(
        session_id: str,
        request: CompactSessionRequest | None = None,
    ) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        settle_requested_cancellations(session)
        if any(run.status in {"queued", "running", "awaiting_approval"} for run in storage.list_runs(session.id)):
            raise HTTPException(
                status_code=409,
                detail="Session has an active run; wait for it to finish or cancel it before compacting.",
            )
        keep_recent = request.keep_recent_messages if request is not None else 4
        result = compact_session_messages(
            session.messages,
            keep_recent_messages=keep_recent,
            files=session.files,
            artifacts=session.artifacts,
        )
        if result.compacted:
            try:
                storage.replace_messages_for_user(session_id, result.new_messages, _current_user())
            except KeyError:
                raise HTTPException(status_code=404, detail="Session not found") from None
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            storage.add_trace(
                session_id,
                StoredTrace(
                    type="context_compacted",
                    payload={
                        "type": "context_compacted",
                        "session_id": session_id,
                        "compacted_message_count": result.compacted_message_count,
                        "remaining_message_count": result.remaining_message_count,
                        "estimated_tokens_before": result.estimated_tokens_before,
                        "estimated_tokens_after": result.estimated_tokens_after,
                    },
                ),
            )
        return {
            "compacted": result.compacted,
            "summary": result.summary,
            "compacted_message_count": result.compacted_message_count,
            "remaining_message_count": result.remaining_message_count,
            "estimated_tokens_before": result.estimated_tokens_before,
            "estimated_tokens_after": result.estimated_tokens_after,
        }


    return router
