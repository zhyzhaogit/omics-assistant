from __future__ import annotations

import csv
import inspect
import json
import logging
import mimetypes
import os
import queue
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from datetime import UTC, datetime
from html import escape
from io import StringIO
from pathlib import Path
from typing import Any
from uuid import uuid4

from biomni.agent.events import AgentEvent, error_event, plan_approved, plan_rejected
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.failure_tracker import sanitize_failure_message
from biomni.agent.orchestrator import FusionAgentOrchestrator
from biomni.agent.runtime_client import BiomniRuntimeClient
from biomni.governance.contract import StudyDesign
from biomni.memory import GovernedMemoryService, MemoryRecallQuery
from biomni.report import ScientistSignoff
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from services.fusion_api.app.artifact_policy import is_core_dump, is_text_preview, preview_kind
from services.fusion_api.app.auth import current_user_from_request, install_auth_routes, require_csrf_token
from services.fusion_api.app.capabilities import build_capabilities
from services.fusion_api.app.event_records import build_events_page
from services.fusion_api.app.governance_pipeline import (
    compute_file_sha256,
    current_session_contract,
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
    PlanApprovalRecord,
    ProjectRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
    StoredPlanStep,
    StoredReplay,
    StoredTrace,
    default_project_id_for_user,
)
from services.fusion_api.app.projections import build_session_projection
from services.fusion_api.app.run_evidence import (
    build_run_dossier,
    latest_analysis_run,
    report_for_run,
    select_analysis_run,
)
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance
from services.fusion_api.app.storage import FusionStorage, MemoryFusionStorage, SQLiteFusionStorage
from services.fusion_api.app.ui import FUSION_FAVICON_SVG, FUSION_UI_CSS, FUSION_UI_HTML, FUSION_UI_JS

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_NEGATED_KEYWORD_SEGMENT_RE = re.compile(
    r"(?:"
    r"不要(?:假设|使用|采用|执行|推断|运行|认为)?|"
    r"请勿(?:假设|使用|采用|执行|推断|运行)?|"
    r"不得(?:假设|使用|采用|执行|推断|运行)?|"
    r"避免(?:假设|使用|采用|执行|推断|运行)?|"
    r"无需(?:假设|使用|采用|执行|推断|运行)?|"
    r"不应(?:假设|使用|采用|执行|推断|运行)?|"
    r"不能(?:假设|使用|采用|执行|推断|运行)?|"
    r"不可(?:假设|使用|采用|执行|推断|运行)?|"
    r"不是|并非|"
    r"do\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"don't(?:\s+(?:assume|use|run|infer|treat))?|"
    r"should\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"must\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"without(?:\s+(?:assuming|using|running|inferring|treating))?|"
    r"not\s+|no\s+"
    r")[^,，。！？!?\n;；]*",
    re.IGNORECASE,
)

MAX_PREVIEW_BYTES = 64 * 1024
MAX_PREVIEW_ROWS = 50
MAX_PREVIEW_COLUMNS = 30
MAX_PREVIEW_CELL_CHARS = 500
DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MODEL_TOOL_LOOP_MODES = {"tool_loop", "tool-loop", "model_tool_loop", "model-owned-tool-loop"}
CURRENT_AUTH_USER: ContextVar[AuthenticatedUser | None] = ContextVar("biomni_current_auth_user", default=None)


async def _stream_request_body_to_file(request: Request, path: Path, max_bytes: int) -> int:
    """Write an upload incrementally and remove partial files on failure."""
    size_bytes = 0
    created = False
    try:
        with path.open("xb") as handle:
            created = True
            async for chunk in request.stream():
                if not chunk:
                    continue
                size_bytes += len(chunk)
                if size_bytes > max_bytes:
                    raise HTTPException(status_code=413, detail="Upload exceeds size limit")
                handle.write(chunk)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="File already exists") from None
    except Exception:
        if created:
            path.unlink(missing_ok=True)
        raise
    return size_bytes


class CreateChatSessionRequest(BaseModel):
    session_id: str | None = None
    project_id: str | None = None
    workspace_path: str | None = None


class CreateProjectRequest(BaseModel):
    project_id: str | None = None
    title: str = Field(min_length=1)
    description: str | None = None


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    description: str | None = None


class ChatMessageRequest(BaseModel):
    message: str = Field(min_length=1)
    files: list[str] = Field(default_factory=list)
    design_context: StudyDesign | None = None
    orchestrator: bool = False
    tool_loop: bool = False
    mode: str | None = None


class FileMetadataRequest(BaseModel):
    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    mime_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)


class CreateTemplateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    prompt: str = Field(min_length=1)
    category: str | None = None


class PlanApprovalDecisionRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    decision: str = Field(pattern="^(approve|approved|reject|rejected)$")
    reason: str | None = None


class ScientistSignoffRequest(BaseModel):
    run_id: str = Field(min_length=1)
    signer_name: str = Field(min_length=1)
    signer_role: str = Field(default="Principal Investigator")
    decision: str = Field(default="APPROVED_FOR_PUBLICATION")
    review_notes: str = Field(default="")


RuntimeClientFactory = Callable[[], Any]
ExecutorEnvironmentsFactory = Callable[[], dict[str, Any]]
OrchestratorToolsFactory = Callable[[], dict[str, Any]]


# Structured JSON logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            'level': record.levelname.lower(),
            'msg': record.getMessage(),
            'logger': record.name,
            'time': self.formatTime(record, '%Y-%m-%dT%H:%M:%S'),
        }
        if record.exc_info and record.exc_info[0]:
            log_entry['exception'] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def _setup_json_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


_setup_json_logging()
_logger = logging.getLogger('biomni.fusion')


def create_app(
    *,
    runtime_client_factory: RuntimeClientFactory | None = None,
    runtime_url: str | None = None,
    storage_path: str | None = None,
    workspace_root: str | None = None,
    max_upload_bytes: int | None = None,
    static_app_dir: str | None = None,
    fusion_web_dist_path: str | None = None,
    executor_environments_factory: ExecutorEnvironmentsFactory | None = None,
    orchestrator_tools_factory: OrchestratorToolsFactory | None = None,
    runtime_heartbeat_seconds: float | None = None,
    runtime_max_seconds: float | None = None,
) -> FastAPI:
    app = FastAPI(title="Omics Assistant API", version="0.1.0")
    configured_storage_path = storage_path or os.environ.get("BIOMNI_FUSION_DB_PATH")
    if configured_storage_path:
        storage = SQLiteFusionStorage(configured_storage_path)
    elif os.environ.get("BIOMNI_ALLOW_MEMORY_STORAGE", "").strip().lower() in {"1", "true", "yes", "on"}:
        storage = MemoryFusionStorage()
    else:
        raise RuntimeError("BIOMNI_FUSION_DB_PATH is required; set BIOMNI_ALLOW_MEMORY_STORAGE only for tests")
    app.state.fusion_storage = storage
    app.state.storage = storage
    artifact_workspace_root = Path(
        workspace_root or os.environ.get("BIOMNI_WORKSPACE_ROOT", "/app/workspace")
    ).resolve()
    upload_limit_bytes = _upload_limit_bytes(max_upload_bytes)
    heartbeat_seconds = _runtime_heartbeat_seconds(runtime_heartbeat_seconds)
    runtime_budget_seconds = _runtime_max_seconds(runtime_max_seconds)
    fusion_web_dist = _fusion_web_dist_path(static_app_dir or fusion_web_dist_path)
    install_auth_routes(app)
    runtime_client_instance: Any | None = None
    runtime_client_lock = threading.Lock()
    # This service owns one process-local runtime registry. Serialize workspace
    # creation with deletion through cleanup, not just the database mutation.
    session_lifecycle_lock = threading.Lock()

    @app.middleware("http")
    async def enforce_chat_auth(request: Request, call_next: Any) -> Response:
        token = None
        if request.url.path.startswith("/chat/") or request.url.path == "/chat/capabilities":
            try:
                current_user = current_user_from_request(request)
                request.state.current_user = current_user
                token = CURRENT_AUTH_USER.set(current_user)
                if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
                    require_csrf_token(request)
            except HTTPException as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
        try:
            return await call_next(request)
        finally:
            if token is not None:
                CURRENT_AUTH_USER.reset(token)

    if fusion_web_dist is not None and (fusion_web_dist / "assets").is_dir():
        static_assets = StaticFiles(directory=str(fusion_web_dist / "assets"))
        app.mount("/assets", static_assets, name="fusion-web-assets-root")
        app.mount("/app/assets", static_assets, name="fusion-web-assets-app")

    def make_runtime_client() -> Any:
        nonlocal runtime_client_instance
        if runtime_client_instance is not None:
            return runtime_client_instance
        with runtime_client_lock:
            if runtime_client_instance is not None:
                return runtime_client_instance
            if runtime_client_factory is not None:
                runtime_client_instance = runtime_client_factory()
            else:
                runtime_base_url = runtime_url or os.environ.get("BIOMNI_RUNTIME_URL", "http://127.0.0.1:8001")
                stream_timeout_seconds = _runtime_stream_timeout_seconds()
                try:
                    runtime_client_instance = BiomniRuntimeClient(
                        runtime_base_url,
                        stream_timeout_seconds=stream_timeout_seconds,
                    )
                except TypeError as exc:
                    if "stream_timeout_seconds" not in str(exc):
                        raise
                    runtime_client_instance = BiomniRuntimeClient(runtime_base_url)
        return runtime_client_instance

    def cancel_active_runtime_stream(session_id: str, run_id: str) -> dict[str, bool]:
        unconfirmed = {"accepted": False, "terminated": False, "namespace_reset": False}
        try:
            cancel_runtime_run = getattr(make_runtime_client(), "cancel_run", None)
            if not callable(cancel_runtime_run):
                return unconfirmed
            acknowledgement = cancel_runtime_run(session_id, run_id)
            if not isinstance(acknowledgement, dict):
                return unconfirmed
            return {key: acknowledgement.get(key) is True for key in unconfirmed}
        except Exception:
            _logger.exception("Failed to cancel runtime run %s", run_id)
            return unconfirmed

    def settle_requested_cancellations(session: ChatSession) -> None:
        """Reconcile a disconnected stream on its next read or submission, without a scheduler."""
        for run in storage.list_runs(session.id):
            if run.status != "running" or not _has_cancellation_request(storage, session.id, run.id):
                continue
            acknowledgement = cancel_active_runtime_stream(session.id, run.id)
            if not acknowledgement["terminated"]:
                continue
            if storage.cancel_run(session.id, run.id, error_summary="Cancellation confirmed by runtime.") is None:
                continue
            try:
                _reconcile_workspace_artifacts(
                    storage, session, artifact_workspace_root, _run_workspace_snapshot(run.metadata), run_id=run.id,
                )
            except Exception:
                _logger.exception("Failed to reconcile partial results for cancelled run %s", run.id)
            event = AgentEvent(
                type="run_cancelled", session_id=session.id, run_id=run.id,
                content="Cancellation confirmed by runtime.", metadata=acknowledgement,
            )
            _append_control_event(storage, session.id, run.id, event)
            storage.add_trace(session.id, StoredTrace(type=event.type, payload=event.to_dict()))

    def request_interrupted_run_cancellation(session_id: str, run_id: str, reason: str, source: str) -> None:
        # Persist intent before contacting services: another restart must not
        # release the session while downstream code may still be executing.
        if _has_cancellation_request(storage, session_id, run_id):
            return
        event = AgentEvent(
            type="trace", session_id=session_id, run_id=run_id, content=reason,
            metadata={"phase": "cancellation_requested", "cancelled_by": source},
        )
        _append_control_event(storage, session_id, run_id, event)
        storage.add_trace(session_id, StoredTrace(type=event.type, payload=event.to_dict()))

    def make_orchestrator_tools(session: ChatSession) -> dict[str, Any]:
        tools = dict(orchestrator_tools_factory() if orchestrator_tools_factory is not None else {})
        if "execute_python" not in tools:
            executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
            if executor_url:
                tools["execute_python"] = ExecutorClient(executor_url)
        tools.setdefault("ask_biomni_a1", lambda prompt: _ask_biomni_a1(make_runtime_client(), session, prompt))
        return tools

    @app.get("/", include_in_schema=False)
    def fusion_root() -> RedirectResponse:
        return RedirectResponse(url="/app", status_code=307)

    @app.get("/legacy", response_class=HTMLResponse)
    @app.get("/legacy/", response_class=HTMLResponse, include_in_schema=False)
    def fusion_legacy_ui() -> HTMLResponse:
        return HTMLResponse(FUSION_UI_HTML)

    @app.get("/legacy", response_class=HTMLResponse)
    def legacy_fusion_ui() -> HTMLResponse:
        return HTMLResponse(FUSION_UI_HTML)

    @app.get("/app", response_class=HTMLResponse)
    def fusion_react_app() -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/app/{path:path}", response_class=HTMLResponse)
    def fusion_react_app_fallback(path: str) -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/login", response_class=HTMLResponse)
    def fusion_login_app() -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/login/{path:path}", response_class=HTMLResponse)
    def fusion_login_app_fallback(path: str) -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/ui/fusion.js")
    def fusion_ui_js() -> Response:
        return Response(FUSION_UI_JS, media_type="text/javascript")

    @app.get("/ui/fusion.css")
    def fusion_ui_css() -> Response:
        return Response(FUSION_UI_CSS, media_type="text/css")

    @app.get("/favicon.ico")
    def fusion_favicon() -> Response:
        return Response(FUSION_FAVICON_SVG, media_type="image/svg+xml")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "omics-assistant-api"}

    @app.middleware("http")
    async def log_requests(request: Request, call_next: Any) -> Response:
        start = time.monotonic()
        response = await call_next(request)
        duration_ms = round((time.monotonic() - start) * 1000, 1)
        _logger.info(
            "%s %s -> %d (%.1fms)",
            request.method, request.url.path, response.status_code, duration_ms,
        )
        return response

    @app.get("/chat/capabilities")
    def get_capabilities() -> dict[str, Any]:
        ui_mode = "dual" if fusion_web_dist is not None else os.environ.get("FUSION_UI_MODE", "legacy")
        return build_capabilities(
            storage=storage,
            upload_max_bytes=upload_limit_bytes,
            ui_mode=ui_mode,
            executor_environments=_load_executor_environments(executor_environments_factory),
        )

    @app.get("/chat/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": [_project_for_display(project) for project in storage.list_projects_for_user(_current_user())]}

    @app.post("/chat/projects", status_code=201)
    def create_project(request: CreateProjectRequest) -> dict[str, Any]:
        project_id = request.project_id or f"project-{uuid4().hex}"
        if not _is_safe_identifier(project_id):
            raise HTTPException(status_code=400, detail="Unsafe project id")
        if storage.get_project(project_id) is not None:
            raise HTTPException(status_code=409, detail="Project already exists")
        project = ProjectRecord(
            id=project_id,
            title=request.title,
            description=request.description,
            owner_user_id=_current_user().id,
        )
        storage.save_project(project)
        return project.to_dict()

    @app.patch("/chat/projects/{project_id}")
    def update_project(project_id: str, request: UpdateProjectRequest) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, _current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        project = storage.update_project(project_id, title=request.title, description=request.description)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.to_dict()

    @app.delete("/chat/projects/{project_id}", status_code=204)
    def archive_project(project_id: str) -> Response:
        if project_id == storage.ensure_default_project(_current_user()).id:
            raise HTTPException(status_code=400, detail="Default project cannot be archived")
        if storage.get_project_for_user(project_id, _current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if not storage.archive_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return Response(status_code=204)

    @app.get("/chat/projects/{project_id}/tasks")
    def list_project_tasks(project_id: str) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, _current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"tasks": [_session_summary(session) for session in storage.list_sessions_for_user(_current_user(), project_id=project_id)]}

    # --- Task Templates ---
    @app.get("/chat/templates")
    def list_templates() -> dict[str, Any]:
        return {"templates": storage.list_templates(owner_user_id=_current_user().id)}

    @app.post("/chat/templates", status_code=201)
    def create_template(request: CreateTemplateRequest) -> dict[str, Any]:
        template_id = f"tpl-{uuid4().hex[:12]}"
        storage.save_template(
            template_id=template_id,
            owner_user_id=_current_user().id,
            title=request.title,
            description=request.description,
            prompt=request.prompt,
            category=request.category,
        )
        return {"id": template_id, "title": request.title}

    @app.delete("/chat/templates/{template_id}", status_code=204)
    def delete_template(template_id: str) -> Response:
        if not storage.delete_template(template_id, _current_user().id):
            raise HTTPException(status_code=404, detail="Template not found")
        return Response(status_code=204)

    @app.get("/chat/sessions")
    def list_sessions() -> dict[str, Any]:
        return {"sessions": [_session_summary(session) for session in storage.list_sessions_for_user(_current_user())]}

    @app.post("/chat/sessions")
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

    @app.get("/chat/sessions/{session_id}")
    def get_session(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return session.to_dict()

    @app.delete("/chat/sessions/{session_id}", status_code=204)
    def delete_session(session_id: str) -> Response:
        with session_lifecycle_lock:
            current_user = _current_user()
            session = storage.get_session_for_user(session_id, current_user)
            if session is None:
                raise HTTPException(status_code=404, detail="Session not found")
            try:
                deleted = storage.delete_session_for_user(session_id, current_user)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            if not deleted:
                raise HTTPException(status_code=404, detail="Session not found")
            _cleanup_session_workspace(storage, artifact_workspace_root, session)
            return Response(status_code=204)

    @app.get("/chat/sessions/{session_id}/projection")
    def get_projection(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        settle_requested_cancellations(session)
        workspace = artifact_workspace_root / (session.workspace_path or session.id)
        return build_session_projection(storage, session, workspace=workspace)

    @app.get("/chat/sessions/{session_id}/events")
    def get_events(
        session_id: str,
        run_id: str | None = None,
        after_sequence: int = 0,
        limit: int = 200,
        exclude_deltas: bool = False,
    ) -> dict[str, Any]:
        _get_session_or_404(storage, session_id)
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

    @app.get("/chat/sessions/{session_id}/traces")
    def get_traces(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"traces": [trace.to_dict() for trace in session.traces]}

    @app.post("/chat/sessions/{session_id}/files")
    def register_file(session_id: str, request: FileMetadataRequest) -> dict[str, Any]:
        _get_session_or_404(storage, session_id)
        if not _is_safe_relative_path(request.path):
            raise HTTPException(status_code=400, detail="Unsafe path")
        stored = StoredFile(
            id=f"file-{uuid4().hex}",
            name=request.name,
            path=request.path,
            mime_type=request.mime_type,
            size_bytes=request.size_bytes,
        )
        storage.add_file_for_user(session_id, stored, kind="file", user_scope=_current_user())
        return stored.to_dict()

    @app.post("/chat/sessions/{session_id}/files/upload", status_code=201)
    async def upload_file(session_id: str, request: Request, filename: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        clean_filename = filename.strip()
        if (
            not clean_filename
            or clean_filename in {".", ".."}
            or "/" in clean_filename
            or "\\" in clean_filename
            or "\x00" in clean_filename
        ):
            raise HTTPException(status_code=400, detail="Unsafe filename")
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > upload_limit_bytes:
                    raise HTTPException(status_code=413, detail="Upload exceeds size limit")
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid content length") from None

        relative_path = f"uploads/{clean_filename}"
        path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, relative_path)
        if path.exists():
            raise HTTPException(status_code=409, detail="File already exists")
        path.parent.mkdir(parents=True, exist_ok=True)
        size_bytes = await _stream_request_body_to_file(request, path, upload_limit_bytes)
        mime_type = request.headers.get("content-type") or mimetypes.guess_type(clean_filename)[0] or "application/octet-stream"
        stored = StoredFile(
            id=f"file-{uuid4().hex}",
            name=clean_filename,
            path=relative_path,
            mime_type=mime_type,
            size_bytes=size_bytes,
        )
        storage.add_file_for_user(session_id, stored, kind="file", user_scope=_current_user())
        return stored.to_dict()

    @app.get("/chat/sessions/{session_id}/files")
    def list_files(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"files": [file.to_dict() for file in session.files]}

    @app.get("/chat/sessions/{session_id}/files/{file_id}/preview")
    def get_file_preview(session_id: str, file_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        stored_file = _get_file_or_404(session, file_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, stored_file.path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Uploaded file not found")
        return _stored_file_preview(
            stored_file,
            path,
            content_url=_file_content_url(session_id, stored_file.id),
        )

    @app.get("/chat/sessions/{session_id}/files/{file_id}/content")
    def get_file_content(session_id: str, file_id: str) -> FileResponse:
        session = _get_session_or_404(storage, session_id)
        stored_file = _get_file_or_404(session, file_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, stored_file.path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Uploaded file not found")
        return FileResponse(path, media_type=stored_file.mime_type, filename=stored_file.name)

    @app.get("/chat/sessions/{session_id}/artifacts")
    def list_artifacts(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"artifacts": [artifact.to_dict() for artifact in session.artifacts]}

    @app.get("/chat/sessions/{session_id}/artifacts/tree")
    def list_artifact_tree(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"tree": _artifact_tree(session.artifacts)}

    @app.get("/chat/sessions/{session_id}/artifacts/{artifact_id}/preview")
    def get_artifact_preview(session_id: str, artifact_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, artifact.path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Artifact file not found")
        if is_core_dump(path):
            raise HTTPException(status_code=403, detail="Process core dumps are not deliverable artifacts")
        return _artifact_preview(session_id, artifact, path)

    @app.get("/chat/sessions/{session_id}/artifacts/{artifact_id}/content")
    def get_artifact_content(session_id: str, artifact_id: str) -> FileResponse:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, artifact.path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Artifact file not found")
        if is_core_dump(path):
            raise HTTPException(status_code=403, detail="Process core dumps are not deliverable artifacts")
        return FileResponse(path, media_type=artifact.mime_type, filename=artifact.name)

    @app.get("/chat/sessions/{session_id}/plan")
    def get_plan(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return _plan_to_dict(session)

    @app.get("/chat/sessions/{session_id}/tasks")
    def get_tasks(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"tasks": [step.to_dict() for step in _active_plan_steps(session)]}

    @app.delete("/chat/sessions/{session_id}/tasks/{task_id}", status_code=204)
    def archive_task(session_id: str, task_id: str) -> Response:
        _get_session_or_404(storage, session_id)
        if not storage.archive_task_for_user(session_id, task_id, _current_user()):
            raise HTTPException(status_code=404, detail="Task not found")
        return Response(status_code=204)

    @app.get("/chat/sessions/{session_id}/runs")
    def list_runs(session_id: str) -> dict[str, Any]:
        settle_requested_cancellations(_get_session_or_404(storage, session_id))
        return {"runs": [run.to_dict() for run in storage.list_runs(session_id)]}

    @app.post("/chat/sessions/{session_id}/runs/{run_id}/cancel", status_code=202)
    def cancel_run(session_id: str, run_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        run = storage.get_run(session_id, run_id)
        if run is None or run.status != "running":
            raise HTTPException(status_code=404, detail="Running run not found")
        requested_event = AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Cancellation requested; waiting for execution termination.",
            metadata={"cancelled_by": "user", "phase": "cancellation_requested"},
        )
        _append_control_event(storage, session_id, run_id, requested_event)
        storage.add_trace(session_id, StoredTrace(type=requested_event.type, payload=requested_event.to_dict()))
        acknowledgement = cancel_active_runtime_stream(session_id, run_id)
        if not acknowledgement["accepted"]:
            rejected_event = AgentEvent(
                type="trace",
                session_id=session_id,
                run_id=run_id,
                content="Runtime did not confirm cancellation; the run remains active.",
                metadata={"cancelled_by": "user", "phase": "cancellation_rejected", **acknowledgement},
            )
            _append_control_event(storage, session_id, run_id, rejected_event)
            storage.add_trace(session_id, StoredTrace(type=rejected_event.type, payload=rejected_event.to_dict()))
            raise HTTPException(status_code=503, detail="Runtime did not confirm cancellation; the run remains active.")
        if acknowledgement["terminated"]:
            run = storage.cancel_run(session_id, run_id, error_summary="Cancelled by user.") or run
            _reconcile_workspace_artifacts(
                storage, session, artifact_workspace_root, _run_workspace_snapshot(run.metadata), run_id=run_id,
            )
            event = AgentEvent(
                type="run_cancelled",
                session_id=session_id,
                run_id=run_id,
                content="Run cancelled by user.",
                metadata={"cancelled_by": "user", **acknowledgement},
            )
            _append_control_event(storage, session_id, run_id, event)
            storage.add_trace(session_id, StoredTrace(type=event.type, payload=event.to_dict()))
        else:
            event = AgentEvent(
                type=requested_event.type,
                session_id=session_id,
                run_id=run_id,
                content=requested_event.content,
                metadata={**requested_event.metadata, **acknowledgement},
            )
        return {"run": run.to_dict(), "event": event.to_dict(),
                "runtime_terminated": acknowledgement["terminated"], **acknowledgement}

    @app.get("/chat/sessions/{session_id}/runs/{run_id}")
    def get_run(session_id: str, run_id: str) -> dict[str, Any]:
        settle_requested_cancellations(_get_session_or_404(storage, session_id))
        run = storage.get_run_for_user(session_id, run_id, _current_user())
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return {
            "run": run.to_dict(),
            "events": [event.to_dict() for event in storage.list_events_for_user(session_id, _current_user(), run_id)],
        }

    @app.get("/chat/sessions/{session_id}/plan-approval")
    def get_plan_approval(session_id: str) -> dict[str, Any]:
        _get_session_or_404(storage, session_id)
        approval = storage.get_plan_approval(session_id)
        return {"approval": approval.to_dict() if approval is not None else {"status": "idle"}}

    @app.post("/chat/sessions/{session_id}/runs/{run_id}/plan-approval")
    def decide_plan_approval(session_id: str, run_id: str, request: PlanApprovalDecisionRequest) -> dict[str, Any]:
        _get_session_or_404(storage, session_id)
        if storage.get_run_for_user(session_id, run_id, _current_user()) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        decision = "approved" if request.decision in {"approve", "approved"} else "rejected"
        approval = storage.decide_plan_approval(
            session_id,
            request.approval_id,
            status=decision,
            reason=sanitize_failure_message(request.reason) if request.reason else None,
        )
        if approval is None:
            current = storage.get_plan_approval(session_id)
            if current is not None and current.approval_id == request.approval_id:
                raise HTTPException(status_code=409, detail="Plan approval is not pending")
            raise HTTPException(status_code=404, detail="Plan approval not found")
        event = (
            plan_approved(request.approval_id, session_id=session_id, run_id=run_id)
            if decision == "approved"
            else plan_rejected(
                request.approval_id,
                reason=sanitize_failure_message(request.reason) if request.reason else None,
                session_id=session_id,
                run_id=run_id,
            )
        )
        record = _append_control_event(storage, session_id, run_id, event)
        storage.add_trace(session_id, StoredTrace(type=event.type, payload=event.to_dict()))
        return {"approval": approval.to_dict(), "event": record.to_dict()}

    @app.get("/chat/sessions/{session_id}/contract")
    def get_session_contract(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        workspace = artifact_workspace_root / (session.workspace_path or session.id)
        return {"contract": current_session_contract(storage, session, workspace)}

    @app.post("/chat/sessions/{session_id}/contract")
    def set_session_contract(session_id: str, request: dict[str, Any]) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        if any(key in request for key in (
            "matrix_file_id", "metadata_file_id", "design_input_hashes", "design_input_paths",
            "design_confirmed_at", "design_confirmed_by",
        )):
            raise HTTPException(status_code=422, detail="Confirm input bindings through message design_context, not raw contract replacement.")
        storage.save_research_contract(session_id, request)
        workspace = artifact_workspace_root / (session.workspace_path or session.id)
        return {"contract": current_session_contract(storage, session, workspace)}

    @app.post("/chat/sessions/{session_id}/governance/finalize")
    def trigger_finalize_governance(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        workspace_dir = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
        finalize_session_governance(storage, session_id, workspace_dir=workspace_dir)
        return {"status": "ok", "session_id": session_id}

    @app.get("/chat/sessions/{session_id}/bio/validation-primers")
    def get_validation_primers(session_id: str, gene: str = "") -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        workspace_dir = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
        return _query_validation_primers(workspace_dir, gene)

    def analysis_run_or_404(session_id: str, run_id: str | None):
        try:
            return select_analysis_run(storage, session_id, run_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/chat/sessions/{session_id}/scientific-report")
    def get_scientific_report(session_id: str, run_id: str | None = None) -> dict[str, Any]:
        _get_session_or_404(storage, session_id)
        run = analysis_run_or_404(session_id, run_id)
        try:
            return {"report": report_for_run(run)}
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/chat/sessions/{session_id}/export-dossier")
    def export_research_dossier(session_id: str, run_id: str | None = None) -> Response:
        session = _get_session_or_404(storage, session_id)
        run = analysis_run_or_404(session_id, run_id)
        workspace_dir = _safe_artifact_file(artifact_workspace_root, session.workspace_path or session.id, ".")
        try:
            zip_bytes = build_run_dossier(run, workspace_dir)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        filename = f"omics_assistant_research_dossier_{session_id}_{run.id}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    @app.post("/chat/sessions/{session_id}/signoff")
    def submit_scientist_signoff(session_id: str, request: ScientistSignoffRequest) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        run = analysis_run_or_404(session_id, request.run_id)
        unsigned_report = run.metadata["governance"]["report"]
        signoff = ScientistSignoff(
            session_id=session_id,
            signer_name=request.signer_name,
            signer_role=request.signer_role,
            decision=request.decision,
            review_notes=request.review_notes,
            signed_at=datetime.now(UTC).isoformat(),
        )
        signoff.signature_hash = signoff.compute_signature_hash(unsigned_report["markdown_content"])
        signoff_record = {**signoff.to_dict(), "run_id": run.id}
        try:
            storage.save_run_snapshot(session_id, run.id, key="signoff", snapshot=signoff_record)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        memory_svc = GovernedMemoryService(storage)
        evidence = run.metadata["governance"]
        warnings = []
        for claim in evidence.get("claims", []):
            try:
                memory_svc.distill_from_session(
                    session_id=session_id,
                    contract=evidence["contract"],
                    claim=claim,
                    signoff=signoff_record,
                    project_id=session.project_id,
                )
            except Exception:
                _logger.exception("Secondary memory distillation failed for signed run %s", run.id)
                warnings.append("Signoff saved; a finding could not be added to scientific memory.")
        signed_run = analysis_run_or_404(session_id, run.id)
        return {"status": "ok", "signoff": signoff_record, "report": report_for_run(signed_run), "warnings": warnings}

    @app.get("/chat/sessions/{session_id}/memories")
    def list_session_memories(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        workspace = artifact_workspace_root / (session.workspace_path or session.id)
        contract = current_session_contract(storage, session, workspace) or {}
        memory_svc = GovernedMemoryService(storage)
        memories = memory_svc.recall_memories(
            MemoryRecallQuery(
                project_id=session.project_id,
                session_id=session.id,
                target_organism=contract.get("organism") or "human",
                target_assay=contract.get("modality"),
                target_condition=contract.get("comparison"),
            )
        )
        return {"memories": [m.to_dict() for m in memories]}

    @app.post("/chat/projects/{project_id}/memories")
    def create_project_memory(project_id: str, memory_data: dict[str, Any]) -> dict[str, Any]:
        if storage.get_project(project_id) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        memory_svc = GovernedMemoryService(storage)
        memory = memory_svc.record_memory(
            statement=memory_data.get("statement", ""),
            memory_type=memory_data.get("memory_type", "semantic"),
            source=memory_data.get("source", "user_input"),
            project_id=project_id,
            scope=memory_data.get("scope", "project"),
            organism=memory_data.get("organism"),
            assay=memory_data.get("assay"),
            condition=memory_data.get("condition"),
            generalizable=bool(memory_data.get("generalizable", False)),
            approved_by=memory_data.get("approved_by"),
            metadata=memory_data.get("metadata", {}),
        )
        return {"status": "ok", "memory": memory.to_dict()}

    @app.post("/chat/memories/{memory_id}/approve")
    def approve_scientific_memory(memory_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        approver = payload.get("approved_by", "Dr. Lead Biologist")
        generalizable = bool(payload.get("generalizable", False))
        memory_svc = GovernedMemoryService(storage)
        updated = memory_svc.approve_memory(memory_id, approver, generalizable=generalizable)
        if updated is None:
            raise HTTPException(status_code=404, detail="Scientific memory not found")
        return {"status": "ok", "memory": updated.to_dict()}

    @app.post("/chat/sessions/{session_id}/replay", status_code=201)
    def create_replay(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        replay = StoredReplay(
            id=f"replay-{uuid4().hex}",
            share_id=f"share-{uuid4().hex}",
            session_id=session_id,
            snapshot=_replay_snapshot(session, storage),
        )
        storage.save_replay_for_user(replay, _current_user())
        return {
            "id": replay.share_id,
            "replay_id": replay.id,
            "session_id": replay.session_id,
            "created_at": replay.created_at,
        }

    @app.get("/replay/{share_id}")
    def get_replay(share_id: str) -> dict[str, Any]:
        replay = storage.get_replay(share_id)
        if replay is None:
            raise HTTPException(status_code=404, detail="Replay not found")
        return replay.to_dict()

    @app.get("/replay/{share_id}/view", response_class=HTMLResponse)
    def get_replay_view(share_id: str) -> HTMLResponse:
        replay = storage.get_replay(share_id)
        if replay is None:
            raise HTTPException(status_code=404, detail="Replay not found")
        return HTMLResponse(_render_replay_html(replay.to_dict()))

    @app.post("/chat/sessions/{session_id}/messages", responses={200: {"content": {"text/event-stream": {}}}})
    def stream_message(session_id: str, request: ChatMessageRequest) -> StreamingResponse:
        session = _get_session_or_404(storage, session_id)
        available_by_path = {item.path: item for item in session.files}
        if len(set(request.files)) != len(request.files) or any(
            path not in available_by_path for path in request.files
        ):
            raise HTTPException(status_code=422, detail="Every message attachment must belong to this session.")
        request_inputs = [available_by_path[path] for path in request.files]
        reusable_input_context = None
        if not request_inputs and request.design_context is None:
            reusable_input_context = next(
                (
                    run.metadata["input_context"]
                    for run in reversed(storage.list_runs(session_id))
                    if isinstance(run.metadata.get("input_context"), dict)
                ),
                None,
            )
        confirmed_design = None
        if request.design_context is not None:
            workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
            try:
                confirmed_design = prepare_confirmed_design(
                    request.design_context, session, workspace, user_id=_current_user().id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            if request_inputs:
                selected_ids = {item.id for item in request_inputs}
                design_ids = {confirmed_design["matrix_file_id"], confirmed_design["metadata_file_id"]}
                if not design_ids.issubset(selected_ids):
                    raise HTTPException(
                        status_code=422,
                        detail="An explicit design must bind the inputs attached to this message.",
                    )
        settle_requested_cancellations(session)
        run_id = f"run-{uuid4().hex}"
        workspace_before = _workspace_file_snapshot(artifact_workspace_root, session)
        try:
            storage.create_run(
                RunRecord(
                    id=run_id,
                    session_id=session_id,
                    metadata={"files": list(request.files), "workspace_snapshot": workspace_before},
                )
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        try:
            contract = ensure_session_contract(
                storage, session, request.message, confirmed_design=confirmed_design,
            )
            if not session.messages and not session.title:
                storage.update_session_title(session_id, _title_from_message(request.message))
            history = [{"role": message.role, "content": message.content} for message in session.messages]
            storage.add_message(session_id, StoredMessage(role="user", content=request.message))
        except Exception as exc:
            summary = sanitize_failure_message(str(exc)) or "Run preparation failed."
            storage.complete_run(session_id, run_id, status="failed", error_summary=summary)
            raise HTTPException(status_code=500, detail=summary) from exc

        def generate() -> Iterator[str]:
            final_content: str | None = None
            assistant_delta_parts: list[str] = []
            ok = True
            error_summary: str | None = None
            pending_done: AgentEvent | None = None
            finalization_error: AgentEvent | None = None
            cancellation_event: AgentEvent | None = None
            cache_warning: AgentEvent | None = None
            interrupted = False
            rejected_executor_action_ids: set[str] = set()
            executor_recovery_confirmed = False
            executor_recovery_blocked = False
            suppress_lifecycle_noise = _suppress_lifecycle_noise(request)
            try:
                workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
                # Reuse server-owned digests within this request, not client hashes or a cross-run cache.
                prepared_hashes = (confirmed_design or {}).get("design_input_hashes", {})
                validation_inputs = request_inputs or list(session.files)
                input_hashes = {
                    item.id: prepared_hashes.get(item.id) or compute_file_sha256(
                        _safe_artifact_file(artifact_workspace_root, session.workspace_path or session.id, item.path)
                    )
                    for item in validation_inputs
                }
                run_contract = dict(contract)
                expected_design = (
                    {key: value for key, value in confirmed_design.items() if key != "design_confirmed_by"}
                    if confirmed_design is not None
                    else None
                )
                admission_context = None
                validation_context_invalidated = False
                if reusable_input_context is not None:
                    prior_items = reusable_input_context.get("inputs") or []
                    current_by_id = {item.id: item for item in session.files}
                    reusable_inputs = [current_by_id.get(item.get("id")) for item in prior_items]
                    context_matches = len(reusable_inputs) == len(prior_items) and all(
                        current is not None
                        and current.path == prior.get("path")
                        and input_hashes.get(current.id) == prior.get("sha256")
                        for current, prior in zip(reusable_inputs, prior_items, strict=True)
                    )
                    validation_inputs = [
                        current
                        for current, prior in zip(reusable_inputs, prior_items, strict=True)
                        if current is not None
                        and current.path == prior.get("path")
                        and bool(input_hashes.get(current.id))
                    ]
                    input_hashes = {item.id: input_hashes[item.id] for item in validation_inputs}
                    run_contract = dict(reusable_input_context.get("contract") or contract)
                    if context_matches:
                        expected_design = reusable_input_context.get("confirmed_design")
                    else:
                        expected_design = None
                        validation_context_invalidated = True
                        run_contract["comparison"] = "unspecified"
                    admission_context = {
                        "contract": run_contract,
                        "confirmed_design": expected_design,
                        "inputs": [
                            {**item.to_dict(), "sha256": input_hashes[item.id]}
                            for item in validation_inputs
                        ],
                    }
                elif request_inputs:
                    if confirmed_design is None:
                        for key in (
                            *StudyDesign.model_fields,
                            "design_input_hashes",
                            "design_input_paths",
                            "design_confirmed_at",
                            "design_confirmed_by",
                        ):
                            if key not in ("modality", "organism"):
                                run_contract.pop(key, None)
                        run_contract["comparison"] = "unspecified"
                    admission_context = {
                        "contract": run_contract,
                        "confirmed_design": expected_design,
                        "inputs": [
                            {**item.to_dict(), "sha256": input_hashes[item.id]}
                            for item in validation_inputs
                        ],
                    }
                admission = finalize_session_governance(
                    storage,
                    session_id,
                    workspace_dir=workspace,
                    run_id=run_id,
                    input_hashes=input_hashes,
                    input_context=admission_context,
                    persist=latest_analysis_run(storage, session_id) is None,
                )
                current_design = admission["confirmed_design"]
                available_inputs = []
                for item in session.files:
                    digest = input_hashes.get(item.id)
                    if digest is None:
                        digest = compute_file_sha256(
                            _safe_artifact_file(
                                artifact_workspace_root,
                                session.workspace_path or session.id,
                                item.path,
                            )
                        )
                    available_inputs.append({**item.to_dict(), "sha256": digest})
                input_context = {
                    "contract": {
                        **run_contract,
                        "comparison": (
                            f"{current_design['contrast'][0]}_vs_{current_design['contrast'][1]}"
                            if current_design
                            else "unspecified"
                        ),
                    },
                    "confirmed_design": current_design,
                    "inputs": [
                        {**item.to_dict(), "sha256": input_hashes[item.id]}
                        for item in validation_inputs
                    ],
                    "available_inputs": available_inputs,
                    "validation_context_invalidated": validation_context_invalidated,
                    "manifest": admission["manifest"],
                    "validation_results": admission["validation_results"],
                }
                storage.save_run_snapshot(session_id, run_id, key="input_context", snapshot=input_context)
                task_context = {
                    "modality_hint": contract.get("modality", "unspecified"),
                    "comparison_hint": (
                        f"{current_design['contrast'][0]}_vs_{current_design['contrast'][1]}"
                        if current_design
                        else "unspecified"
                    ),
                    "hint_source": "keyword_hint_not_confirmed_design",
                    "confirmed_design": current_design,
                    "inputs": input_context["inputs"],
                    "input_validation": input_context["validation_results"],
                }
                if not suppress_lifecycle_noise:
                    started = AgentEvent(
                        type="trace",
                        session_id=session_id,
                        run_id=run_id,
                        content="Runtime request started.",
                        metadata={"phase": "runtime_started", "task_context": task_context},
                    )
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=started.type,
                            payload=started.to_dict(),
                            metadata=dict(started.metadata or {}),
                            created_at=started.timestamp,
                        )
                    )
                    yield _format_sse(started)
                if _use_fusion_orchestrator(request):
                    workspace = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
                    if _use_model_tool_loop(request):
                        orchestrator_tools = make_orchestrator_tools(session)
                        try:
                            orchestrator = FusionAgentOrchestrator(workspace=workspace, tools=orchestrator_tools)
                        except TypeError as exc:
                            if "tools" not in str(exc):
                                raise
                            orchestrator = FusionAgentOrchestrator(workspace=workspace)
                    else:
                        orchestrator = FusionAgentOrchestrator(workspace=workspace)
                    runtime_events = orchestrator.stream_task(
                        request.message,
                        session_id=session_id,
                        run_id=run_id,
                        files=request.files,
                    )
                else:
                    runtime_client = make_runtime_client()
                    runtime_events = _stream_runtime_events_with_recovery(
                        runtime_client,
                        session=session,
                        message=request.message,
                        files=request.files,
                        history=history,
                        run_id=run_id,
                        task_context=task_context,
                    )
                for event in _stream_with_runtime_heartbeats(
                    runtime_events,
                    session_id=session_id,
                    run_id=run_id,
                    heartbeat_seconds=heartbeat_seconds,
                    max_seconds=runtime_budget_seconds,
                ):
                    cancelled_event = None
                    if _has_cancellation_request(storage, session_id, run_id):
                        acknowledgement = cancel_active_runtime_stream(session_id, run_id)
                        if acknowledgement["terminated"]:
                            cancelled = storage.cancel_run(session_id, run_id, error_summary="Cancelled by user.")
                            if cancelled is not None:
                                cancelled_event = AgentEvent(
                                    type="run_cancelled", session_id=session_id, run_id=run_id,
                                    content="Run cancelled by user.",
                                    metadata={"cancelled_by": "user", **acknowledgement},
                                )
                                _append_control_event(storage, session_id, run_id, cancelled_event)
                                storage.add_trace(session_id, StoredTrace(
                                    type=cancelled_event.type, payload=cancelled_event.to_dict(),
                                ))
                    current_run = storage.get_run(session_id, run_id)
                    if current_run and current_run.status == "cancelled":
                        ok = False
                        error_summary = current_run.error_summary or "Run cancelled by user."
                        cancel_active_runtime_stream(session_id, run_id)
                        # A control endpoint may already own the stored receipt;
                        # still notify this stream without inventing another proof.
                        yield _format_sse(cancelled_event or AgentEvent(
                            type="run_cancelled", session_id=session_id, run_id=run_id,
                            content=error_summary, metadata={"cancelled_by": "user"},
                        ))
                        break
                    runtime_metadata_run_id = event.metadata.get("run_id")
                    event = _sanitize_runtime_event(event)
                    event = _event_with_run_id(event, run_id)
                    if _is_runtime_provenance_event(event):
                        provenance = normalize_runtime_provenance(event.metadata.get("provenance"), run_id=run_id)
                        event_metadata = dict(event.metadata)
                        if provenance is None:
                            event_metadata.pop("provenance", None)
                            event_metadata["provenance_status"] = "not_reported"
                        else:
                            event_metadata["provenance"] = provenance
                        event = AgentEvent(
                            type=event.type,
                            session_id=event.session_id,
                            run_id=event.run_id,
                            content=event.content,
                            metadata=event_metadata,
                            timestamp=event.timestamp,
                        )
                        current_run = storage.get_run(session_id, run_id)
                        if (
                            provenance is not None
                            and current_run is not None
                            and "provenance" not in current_run.metadata
                        ):
                            storage.save_run_snapshot(
                                session_id,
                                run_id,
                                key="provenance",
                                snapshot=provenance,
                            )
                    if suppress_lifecycle_noise and _is_lifecycle_noise_event(event):
                        continue
                    event_metadata = event.metadata or {}
                    error_code = event_metadata.get("error_code")
                    if event.type == "error" and error_code == "executor_execution_rejected":
                        rejected_action_id = event_metadata.get("action_id")
                        if isinstance(rejected_action_id, str) and rejected_action_id.strip():
                            rejected_executor_action_ids.add(rejected_action_id)
                        else:
                            executor_recovery_blocked = True
                        executor_recovery_confirmed = False
                    elif event.type in {"error", "failure_converged"}:
                        executor_recovery_blocked = True
                    elif event.type == "execution_completed" and rejected_executor_action_ids:
                        completed_action_id = event_metadata.get("action_id")
                        executor_recovery_confirmed = bool(
                            runtime_metadata_run_id == run_id
                            and isinstance(completed_action_id, str)
                            and completed_action_id.strip()
                            and completed_action_id not in rejected_executor_action_ids
                            and type(event_metadata.get("exit_code")) is int
                            and event_metadata.get("exit_code") == 0
                            and event_metadata.get("timed_out") is False
                            and event_metadata.get("cancelled") is False
                        )
                    if event.type == "done":
                        pending_done = event
                        if event.metadata.get("ok") is False:
                            ok = False
                        elif (
                            event.metadata.get("ok") is True
                            and rejected_executor_action_ids
                            and executor_recovery_confirmed
                            and not executor_recovery_blocked
                            and not interrupted
                            and not _has_cancellation_request(storage, session_id, run_id)
                        ):
                            ok = True
                            error_summary = None
                        continue
                    _apply_plan_event(storage, session_id, event)
                    if event.type == "artifact_created":
                        stored_session = storage.get_session(session_id) or session
                        if _is_registered_input_artifact(event, stored_session):
                            continue
                        artifact = _artifact_from_event(event)
                        if artifact is None:
                            executor_recovery_blocked = True
                            unsafe = error_event(
                                "unsafe_artifact_path",
                                "Runtime produced an unsafe artifact path.",
                                session_id=session_id,
                                run_id=run_id,
                                details={"retryable": False},
                            )
                            unsafe = _event_with_run_id(_sanitize_runtime_event(unsafe), run_id)
                            ok = False
                            error_summary = unsafe.content
                            storage.append_next_event(
                                EventRecord(
                                    event_id=f"event-{uuid4().hex}",
                                    run_id=run_id,
                                    session_id=session_id,
                                    sequence=0,
                                    type=unsafe.type,
                                    payload=unsafe.to_dict(),
                                    error_summary=error_summary,
                                    metadata=dict(unsafe.metadata or {}),
                                    created_at=unsafe.timestamp,
                                )
                            )
                            storage.add_trace(session_id, StoredTrace(type="error", payload=unsafe.to_dict()))
                            yield _format_sse(unsafe)
                            continue
                        source_path = artifact.path
                        artifact = _snapshot_run_artifact(artifact_workspace_root, session, artifact, run_id)
                        if artifact is None:
                            # Reconciliation can register an early announcement once the bytes exist.
                            continue
                        existing = next((item for item in stored_session.artifacts if item.path == artifact.path), None)
                        if existing is not None:
                            continue
                        storage.add_file(session_id, artifact, kind="artifact")
                        event = AgentEvent(
                            type=event.type,
                            session_id=event.session_id,
                            run_id=run_id,
                            content=event.content,
                            metadata={**(event.metadata or {}), **artifact.to_dict(), "source_path": source_path},
                            timestamp=event.timestamp,
                        )
                    payload = event.to_dict()
                    if event.type in {"error", "failure_converged"}:
                        ok = False
                        error_summary = (
                            event.content or event.metadata.get("error_code")
                            if isinstance(event.metadata, dict)
                            else event.content
                        )
                        if event.metadata.get("error_code") in {
                            "runtime_unavailable", "protocol_error", "runtime_stream_timeout",
                            "executor_stream_incomplete", "executor_execution_failed",
                            "executor_profile_runner_unavailable",
                        } or (
                            event.metadata.get("error_code") == "run_cancelled"
                            and not _has_cancellation_request(storage, session_id, run_id)
                        ):
                            interrupted = True
                            request_interrupted_run_cancellation(
                                session_id, run_id, error_summary or "Runtime stream interrupted.", "runtime_interruption",
                            )
                    if event.type == "done" and event.metadata.get("ok") is False:
                        ok = False
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=event.type,
                            payload=payload,
                            error_summary=error_summary if event.type in {"error", "failure_converged"} else None,
                            metadata=dict(event.metadata or {}),
                            created_at=event.timestamp,
                        )
                    )
                    storage.add_trace(session_id, StoredTrace(type=event.type, payload=payload))
                    if event.type == "final_answer" and event.content:
                        final_content = event.content
                    if event.type == "assistant_delta" and event.content:
                        assistant_delta_parts.append(event.content)
                    yield _format_sse(event)
                if ok and not final_content and not assistant_delta_parts:
                    raise RuntimeError("Runtime ended without an answer.")
            except GeneratorExit:
                ok = False
                error_summary = "Client disconnected or aborted."
                interrupted = True
                request_interrupted_run_cancellation(session_id, run_id, error_summary, "client_disconnect")
                acknowledgement = cancel_active_runtime_stream(session_id, run_id)
                cancelled = (
                    storage.cancel_run(session_id, run_id, error_summary=error_summary)
                    if acknowledgement["terminated"] else None
                )
                if cancelled is not None or not acknowledgement["terminated"]:
                    cancelled_event = AgentEvent(
                        type="run_cancelled" if cancelled is not None else "trace",
                        session_id=session_id,
                        run_id=run_id,
                        content=error_summary,
                        metadata={"cancelled_by": "client_disconnect", **acknowledgement},
                    )
                    storage.append_next_event(
                        EventRecord(
                            event_id=f"event-{uuid4().hex}",
                            run_id=run_id,
                            session_id=session_id,
                            sequence=0,
                            type=cancelled_event.type,
                            payload=cancelled_event.to_dict(),
                            metadata=dict(cancelled_event.metadata or {}),
                            created_at=cancelled_event.timestamp,
                        )
                    )
                    storage.add_trace(session_id, StoredTrace(type=cancelled_event.type, payload=cancelled_event.to_dict()))
                raise
            except Exception as exc:
                ok = False
                error_summary = sanitize_failure_message(str(exc)) or "Runtime execution failed."
                interrupted = True
                request_interrupted_run_cancellation(session_id, run_id, error_summary, "runtime_interruption")
                _logger.exception("Runtime failed for run %s", run_id)
                failed = error_event("runtime_exception", error_summary, session_id=session_id, run_id=run_id)
                storage.append_next_event(EventRecord(
                    event_id=f"event-{uuid4().hex}", run_id=run_id, session_id=session_id,
                    sequence=0, type=failed.type, payload=failed.to_dict(), error_summary=error_summary,
                    metadata=dict(failed.metadata or {}), created_at=failed.timestamp,
                ))
                storage.add_trace(session_id, StoredTrace(type=failed.type, payload=failed.to_dict()))
                yield _format_sse(failed)
            finally:
                preliminary_ack = cancel_active_runtime_stream(session_id, run_id) if not ok else None
                cancellation_requested = _has_cancellation_request(storage, session_id, run_id)
                final_cancellation_ack = (
                    cancel_active_runtime_stream(session_id, run_id)
                    if cancellation_requested
                    else None
                )
                if final_cancellation_ack is not None and preliminary_ack is not None:
                    # A later registry miss cannot erase an earlier exact-run
                    # termination proof (e.g. the Executor removed its entry).
                    final_cancellation_ack = {
                        key: final_cancellation_ack[key] or preliminary_ack[key]
                        for key in final_cancellation_ack
                    }
                try:
                    assistant_content = final_content or ("".join(assistant_delta_parts) if ok else "")
                    if assistant_content:
                        storage.add_message(session_id, StoredMessage(role="assistant", content=assistant_content))
                    _reconcile_workspace_artifacts(storage, session, artifact_workspace_root, workspace_before, run_id=run_id)
                    cancellation_rejected = bool(
                        final_cancellation_ack is not None
                        and not final_cancellation_ack["accepted"]
                        and not final_cancellation_ack["terminated"]
                    )
                    if ok and (not cancellation_requested or cancellation_rejected):
                        workspace_dir = _ensure_workspace_dir(artifact_workspace_root, session.workspace_path or session.id)
                        if storage.get_run(session_id, run_id).status != "cancelled" and _has_analysis_evidence(
                            storage,
                            session_id,
                            run_id,
                        ):
                            evidence = finalize_session_governance(
                                storage,
                                session_id,
                                workspace_dir=workspace_dir,
                                run_id=run_id,
                                input_context=storage.get_run(session_id, run_id).metadata["input_context"],
                                persist=False,
                            )
                            storage.save_run_snapshot(session_id, run_id, key="governance", snapshot=evidence)
                except Exception as exc:
                    ok = False
                    error_summary = sanitize_failure_message(str(exc)) or "Result finalization failed."
                    _logger.exception("Failed to finalize run %s", run_id)
                    finalization_error = error_event(
                        "finalization_failed", error_summary, session_id=session_id, run_id=run_id
                    )
                finally:
                    current_run = storage.get_run(session_id, run_id)
                    if current_run and current_run.status == "running":
                        if cancellation_requested and final_cancellation_ack is not None:
                            if final_cancellation_ack["terminated"]:
                                cancellation_summary = error_summary if interrupted else "Cancelled by user."
                                storage.cancel_run(session_id, run_id, error_summary=cancellation_summary)
                                cancellation_event = AgentEvent(
                                    type="run_cancelled", session_id=session_id, run_id=run_id,
                                    content=cancellation_summary,
                                    metadata={"cancelled_by": "runtime_interruption" if interrupted else "user", **final_cancellation_ack},
                                )
                            elif not final_cancellation_ack["accepted"] and not interrupted:
                                storage.complete_run(
                                    session_id,
                                    run_id,
                                    status="completed" if ok else "failed",
                                    error_summary=error_summary,
                                )
                        else:
                            storage.complete_run(session_id, run_id, status="completed" if ok else "failed", error_summary=error_summary)
                    completed_run = storage.get_run(session_id, run_id)
                    if completed_run and completed_run.status == "completed" and "governance" in completed_run.metadata:
                        try:
                            persist_session_evidence(storage, session_id, completed_run.metadata["governance"])
                        except Exception:
                            _logger.exception("Secondary session summary sync failed for run %s", run_id)
                            cache_warning = AgentEvent(
                                type="trace",
                                session_id=session_id,
                                run_id=run_id,
                                content="Analysis completed; session summary sync failed. Frozen run evidence remains available.",
                                metadata={"phase": "session_cache_sync_failed", "non_authoritative": True},
                            )

            terminal_events: list[AgentEvent] = []
            if finalization_error is not None:
                terminal_events.append(finalization_error)
            if cancellation_event is not None:
                terminal_events.append(cancellation_event)
            if cache_warning is not None:
                terminal_events.append(cache_warning)
            if (pending_done is not None or not ok) and storage.get_run(session_id, run_id).status != "running":
                current_run = storage.get_run(session_id, run_id)
                terminal_events.append(AgentEvent(
                    type="done", session_id=session_id, run_id=run_id,
                    metadata={**(pending_done.metadata if pending_done else {}),
                              "ok": bool(current_run and current_run.status == "completed" and ok)},
                ))
            for event in terminal_events:
                _apply_plan_event(storage, session_id, event)
                _append_control_event(storage, session_id, run_id, event)
                storage.add_trace(session_id, StoredTrace(type=event.type, payload=event.to_dict()))
                yield _format_sse(event)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Only interrupted requests are stopped; never resubmit their messages.
    # Existing reads/submissions recheck a pending acknowledgement without a scheduler.
    for session in storage.list_sessions():
        for run in storage.list_runs(session.id):
            if run.status == "running":
                request_interrupted_run_cancellation(
                    session.id, run.id, "Fusion API restarted; waiting for runtime termination.", "api_restart",
                )
        settle_requested_cancellations(session)
    return app



def _use_fusion_orchestrator(request: ChatMessageRequest) -> bool:
    mode = (request.mode or "").strip().lower()
    return request.orchestrator or request.tool_loop or mode in {
        "orchestrator",
        "fusion_orchestrator",
        "fusion-agent-orchestrator",
        *MODEL_TOOL_LOOP_MODES,
    }


def _use_model_tool_loop(request: ChatMessageRequest) -> bool:
    mode = (request.mode or "").strip().lower()
    return request.tool_loop or mode in MODEL_TOOL_LOOP_MODES


def _suppress_lifecycle_noise(request: ChatMessageRequest) -> bool:
    return _use_model_tool_loop(request)



def _fusion_web_dist_path(configured_path: str | None) -> Path | None:
    raw = configured_path or os.environ.get("FUSION_WEB_DIST_PATH")
    if raw:
        path = Path(raw).resolve()
        return path if (path / "index.html").is_file() else None
    candidate = Path(__file__).resolve().parents[3] / "services" / "fusion_web" / "dist"
    return candidate if (candidate / "index.html").is_file() else None


def _react_index_response(fusion_web_dist: Path | None) -> Response:
    if fusion_web_dist is None:
        raise HTTPException(status_code=404, detail="React app build not found")
    index = fusion_web_dist / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404, detail="React app build not found")
    # The app shell must never be cached: a cached index.html keeps loading the
    # old hashed bundle after a deploy, silently reverting the product for the
    # user. Hashed assets under /assets keep their immutable caching.
    return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})


def _load_executor_environments(factory: ExecutorEnvironmentsFactory | None = None) -> dict[str, Any] | None:
    try:
        if factory is not None:
            return factory()
        executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
        if not executor_url:
            return None
        client = ExecutorClient(executor_url)
        environments = client.list_environments()
        try:
            profiles = client.list_profiles()
        except Exception:
            return environments
        if isinstance(profiles, dict):
            merged = dict(environments)
            if isinstance(profiles.get("profiles"), list):
                merged["profiles"] = profiles["profiles"]
            if isinstance(profiles.get("max_output_bytes"), int):
                merged["max_output_bytes"] = profiles["max_output_bytes"]
            return merged
        return environments
    except Exception:
        return None


def _stream_runtime_events_with_recovery(
    runtime_client: Any,
    *,
    session: ChatSession,
    message: str,
    files: list[str],
    history: list[dict[str, str]] | None = None,
    run_id: str | None = None,
    task_context: dict[str, Any] | None = None,
) -> Iterator[AgentEvent]:
    """Stream runtime events, recreating the shadow runtime session after service restarts.

    Fusion persists sessions durably, while the shadow Biomni runtime keeps its
    session registry in memory. After a runtime container restart, sending to an
    existing Fusion session can return a runtime 404. Recreate that internal
    runtime session once and retry without surfacing a false user-visible error.
    """

    event_iter = iter(_runtime_stream_message(runtime_client, session.id, message, files=files, history=history, run_id=run_id, task_context=task_context))
    try:
        first_event = next(event_iter)
    except StopIteration:
        return

    if not _is_missing_runtime_session_event(first_event):
        yield first_event
        yield from event_iter
        return

    try:
        runtime_client.create_session(workspace_path=session.workspace_path, session_id=session.id)
    except Exception:
        yield first_event
        return

    yield AgentEvent(
        type="trace",
        session_id=session.id,
        content="Runtime shadow session refreshed.",
        metadata={"phase": "runtime_session_recovered"},
    )
    yield from _runtime_stream_message(runtime_client, session.id, message, files=files, history=history, run_id=run_id, task_context=task_context)


def _runtime_stream_message(
    runtime_client: Any,
    session_id: str,
    message: str,
    *,
    files: list[str],
    history: list[dict[str, str]] | None,
    run_id: str | None = None,
    task_context: dict[str, Any] | None = None,
) -> Iterator[AgentEvent]:
    """Call current Runtime clients with history and legacy clients without it."""

    stream_message = runtime_client.stream_message
    kwargs: dict[str, Any] = {"files": files}
    try:
        parameters = list(inspect.signature(stream_message).parameters.values())
        accepts_history = any(
            parameter.name == "history" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
        )
    except (TypeError, ValueError):
        accepts_history = True
        parameters = []
    if accepts_history:
        kwargs["history"] = history
    if any(parameter.name == "run_id" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters):
        kwargs["run_id"] = run_id
    if any(parameter.name == "task_context" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters):
        kwargs["task_context"] = task_context
    return stream_message(session_id, message, **kwargs)


def _is_orchestrator_mode(agent_mode: str | None) -> bool:
    return str(agent_mode or "").strip().lower() in {"orchestrator", "fusion_orchestrator"}


def _ask_biomni_a1(runtime_client: Any, session: ChatSession, prompt: str) -> str:
    final_content = ""
    for event in runtime_client.stream_message(session.id, prompt, files=[]):
        if event.type == "final_answer" and event.content:
            final_content = event.content
    return final_content


def _is_missing_runtime_session_event(event: AgentEvent) -> bool:
    if event.type != "error":
        return False
    metadata = event.metadata or {}
    if metadata.get("error_code") != "runtime_unavailable":
        return False
    content = (event.content or "").lower()
    return "404" in content or "not found" in content or "session not found" in content


def _sanitize_runtime_event(event: AgentEvent) -> AgentEvent:
    if event.type not in {"error", "failure_converged"}:
        return event
    metadata = dict(event.metadata or {})
    for key, value in list(metadata.items()):
        if isinstance(value, str):
            metadata[key] = sanitize_failure_message(value)
    content = sanitize_failure_message(event.content) if event.content else event.content
    return AgentEvent(
        type=event.type,
        session_id=event.session_id,
        run_id=event.run_id,
        content=content,
        metadata=metadata,
        timestamp=event.timestamp,
    )


def _is_runtime_provenance_event(event: AgentEvent) -> bool:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    return event.type == "trace" and metadata.get("phase") == "runtime_provenance"


def _event_with_run_id(event: AgentEvent, run_id: str) -> AgentEvent:
    metadata = dict(event.metadata or {})
    if "run_id" in metadata:
        metadata["run_id"] = run_id
    if event.run_id == run_id and metadata == dict(event.metadata or {}):
        return event
    return AgentEvent(
        type=event.type,
        session_id=event.session_id,
        run_id=run_id,
        content=event.content,
        metadata=metadata,
        timestamp=event.timestamp,
    )


def _current_user() -> AuthenticatedUser:
    user = CURRENT_AUTH_USER.get()
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def _get_session_or_404(storage: FusionStorage, session_id: str) -> ChatSession:
    user = CURRENT_AUTH_USER.get()
    session = storage.get_session_for_user(session_id, user) if user is not None else storage.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


def _project_for_display(project: ProjectRecord) -> dict[str, Any]:
    """Present the retired default title without rewriting durable project data."""
    payload = project.to_dict()
    if project.id == default_project_id_for_user(project.owner_user_id) and project.title == "Biomni Research":
        payload["title"] = "Omics Assistant Research"
    return payload


def _is_auth_disabled() -> bool:
    return os.getenv("BIOMNI_AUTH_MODE", "disabled").strip().lower() in {"", "disabled", "off", "false", "0"}


def _workspace_path_for_session(
    *,
    user: AuthenticatedUser,
    project_id: str,
    session_id: str,
    requested_workspace_path: str | None,
) -> str:
    if _is_auth_disabled():
        return requested_workspace_path if requested_workspace_path is not None else session_id
    if not _is_safe_identifier(user.id):
        raise HTTPException(status_code=400, detail="Unsafe user id")
    return f"users/{user.id}/projects/{project_id}/sessions/{session_id}"


def _title_from_message(message: str) -> str:
    compact = " ".join(message.strip().split())
    if not compact:
        return "Untitled session"

    cleaned = compact
    for prefix in [
        r"^(?:请(?:帮我|协助|指导|完成|执行|进行|做|对)?|帮我(?:做一下|分析一下|运行一下|执行一下)?|麻烦(?:帮我)?|我想(?:要)?|需要(?:对|进行)?|进行一次|执行一次|开始一次|关于|针对)\s*",
        r"^(?:任务[:：]|要求[:：]|分析目标[:：]|[0-9]+[、.．:]\s*)+",
        r"^(?:please\s+(?:help\s+me\s+)?(?:to\s+)?(?:do|run|perform|execute|analyze|generate|create)?|can\s+you\s+(?:please\s+)?(?:help\s+me\s+)?|could\s+you|i\s+want\s+to|i\s+need\s+to|run\s+a|perform\s+a)\s+",
    ]:
        cleaned = re.sub(prefix, "", cleaned, flags=re.IGNORECASE).strip()

    lower = _NEGATED_KEYWORD_SEGMENT_RE.sub(" ", cleaned).lower()
    if any(k in lower for k in ["metabolom", "代谢组"]) and any(
        k in lower for k in ["比较", "差异", "treated", "control", "fold change", "log2", "丰度"]
    ):
        return "代谢组丰度比较分析"
    if any(k in lower for k in ["deseq2", "deseq", "pydeseq2", "差异表达", "deg"]) and any(k in lower for k in ["bulk", "rna-seq", "rnaseq", "转录组", "counts", "表达量", "表达矩阵"]):
        return "Bulk RNA-seq DESeq2 差异表达分析"
    if any(k in lower for k in ["deseq2", "pydeseq2", "deseq"]) and any(k in lower for k in ["火山图", "volcano", "热图", "heatmap"]):
        return "DESeq2 差异表达与可视化分析"
    if any(k in lower for k in ["deseq2", "pydeseq2"]):
        return "DESeq2 差异基因表达分析"
    if any(k in lower for k in ["差异表达", "差异基因"]):
        return "转录组差异基因表达分析"

    if any(k in lower for k in ["单细胞", "scrna", "single-cell", "scanpy", "seurat", "anndata"]) and any(k in lower for k in ["聚类", "降维", "cluster", "umap", "tsne", "marker"]):
        return "单细胞 RNA-seq 降维聚类分析"
    if any(k in lower for k in ["单细胞", "scrna", "single-cell", "scanpy", "seurat"]):
        return "单细胞转录组数据处理与分析"

    if any(k in lower for k in ["生存分析", "survival", "kaplan-meier", "km", "cox", "log-rank", "logrank"]):
        return "临床队列 Kaplan-Meier 生存分析"

    if any(k in lower for k in ["crispr", "cas9", "grna", "sgrna", "靶点", "引物", "primer"]):
        return "CRISPR 靶点识别与引物设计"

    if any(k in lower for k in ["gsea", "enrichr", "clusterprofiler", "kegg", "go富集", "通路富集", "功能富集"]):
        return "基因功能与生物通路富集分析"

    first_sent = re.split(r"[。！？!?\n]", cleaned)[0].strip()
    first_sent = re.sub(r"[,，;；:：\s]+$", "", first_sent)
    if len(first_sent) <= 64:
        return first_sent or "Untitled session"
    return first_sent[:61].rstrip() + "..."


def _upload_limit_bytes(max_upload_bytes: int | None) -> int:
    if max_upload_bytes is not None:
        return max_upload_bytes
    raw = os.environ.get("BIOMNI_MAX_UPLOAD_BYTES")
    if not raw:
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_MAX_UPLOAD_BYTES


def _runtime_stream_timeout_seconds() -> int:
    raw = os.environ.get("BIOMNI_RUNTIME_STREAM_TIMEOUT_SECONDS")
    if not raw:
        return 600
    try:
        value = int(raw)
    except ValueError:
        return 600
    return value if value > 0 else 600


def _runtime_heartbeat_seconds(configured: float | None = None) -> float:
    if configured is not None:
        return configured if configured > 0 else 0
    raw = os.environ.get("BIOMNI_FUSION_RUNTIME_HEARTBEAT_SECONDS")
    if not raw:
        return 15.0
    try:
        value = float(raw)
    except ValueError:
        return 15.0
    return value if value > 0 else 0


def _runtime_max_seconds(configured: float | None = None) -> float:
    if configured is not None:
        return configured if configured > 0 else 0
    raw = os.environ.get("BIOMNI_FUSION_RUNTIME_MAX_SECONDS")
    if not raw:
        return 600.0
    try:
        value = float(raw)
    except ValueError:
        return 600.0
    return value if value > 0 else 0


def _stream_with_runtime_heartbeats(
    events: Iterator[AgentEvent],
    *,
    session_id: str,
    run_id: str,
    heartbeat_seconds: float,
    max_seconds: float = 600.0,
) -> Iterator[AgentEvent]:
    if heartbeat_seconds <= 0 and max_seconds <= 0:
        yield from events
        return

    sentinel = object()
    event_queue: queue.Queue[AgentEvent | BaseException | object] = queue.Queue()
    stopped = threading.Event()

    def pump() -> None:
        try:
            for event in events:
                if stopped.is_set():
                    break
                event_queue.put(event)
        except BaseException as exc:  # pragma: no cover - defensive path
            event_queue.put(exc)
        finally:
            event_queue.put(sentinel)

    thread = threading.Thread(target=pump, name=f"fusion-runtime-events-{run_id}", daemon=True)
    thread.start()
    started_at = time.monotonic()
    last_event_at = started_at

    try:
        while True:
            now = time.monotonic()
            if max_seconds > 0 and now - started_at >= max_seconds:
                yield from _runtime_stream_timeout_events(
                    session_id=session_id,
                    run_id=run_id,
                    elapsed_seconds=now - started_at,
                    max_seconds=max_seconds,
                )
                return
            timeout = heartbeat_seconds if heartbeat_seconds > 0 else 0.25
            if max_seconds > 0:
                timeout = max(0.001, min(timeout, max_seconds - (now - started_at)))
            try:
                item = event_queue.get(timeout=timeout)
            except queue.Empty:
                now = time.monotonic()
                if max_seconds > 0 and now - started_at >= max_seconds:
                    yield from _runtime_stream_timeout_events(
                        session_id=session_id,
                        run_id=run_id,
                        elapsed_seconds=now - started_at,
                        max_seconds=max_seconds,
                    )
                    return
                if heartbeat_seconds <= 0:
                    continue
                yield AgentEvent(
                    type="trace",
                    session_id=session_id,
                    run_id=run_id,
                    content=f"Runtime is still working; {round(now - started_at)}s elapsed.",
                    metadata={
                        "phase": "runtime_heartbeat",
                        "source": "fusion_api",
                        "elapsed_seconds": round(now - started_at, 3),
                        "idle_seconds": round(now - last_event_at, 3),
                    },
                )
                continue

            if item is sentinel:
                return
            if isinstance(item, BaseException):
                raise item
            last_event_at = time.monotonic()
            yield item
    finally:
        stopped.set()
        if hasattr(events, "close"):
            try:
                events.close()
            except Exception:
                pass


def _runtime_stream_timeout_events(
    *,
    session_id: str,
    run_id: str,
    elapsed_seconds: float,
    max_seconds: float,
) -> Iterator[AgentEvent]:
    yield error_event(
        "runtime_stream_timeout",
        "Runtime stream exceeded the configured execution budget.",
        session_id=session_id,
        run_id=run_id,
        details={
            "retryable": False,
            "elapsed_seconds": round(elapsed_seconds, 3),
            "max_seconds": max_seconds,
        },
    )


def _get_artifact_or_404(session: ChatSession, artifact_id: str) -> StoredFile:
    artifact = next((item for item in session.artifacts if item.id == artifact_id), None)
    if artifact is None:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return artifact


def _get_file_or_404(session: ChatSession, file_id: str) -> StoredFile:
    stored_file = next((item for item in session.files if item.id == file_id), None)
    if stored_file is None:
        raise HTTPException(status_code=404, detail="Uploaded file not found")
    return stored_file


def _session_summary(session: ChatSession) -> dict[str, Any]:
    return {
        "id": session.id,
        "project_id": session.project_id,
        "workspace_path": session.workspace_path,
        "title": session.title or session.id,
        "message_count": len(session.messages),
        "file_count": len(session.files),
        "artifact_count": len(session.artifacts),
        "created_at": session.created_at,
        "updated_at": session.updated_at,
    }


def _artifact_from_event(event: AgentEvent) -> StoredFile | None:
    metadata = event.metadata or {}
    path = str(metadata.get("path") or "")
    if not _is_safe_relative_path(path):
        return None
    name = str(metadata.get("name") or "")
    mime_type = str(metadata.get("mime_type") or "application/octet-stream")
    try:
        size_bytes = int(metadata.get("size_bytes") or 0)
    except (TypeError, ValueError):
        size_bytes = 0
    if not name or size_bytes < 0:
        return None
    sha256 = str(metadata.get("sha256") or "")
    return StoredFile(
        id=f"artifact-{uuid4().hex}",
        name=name,
        path=path,
        mime_type=mime_type,
        size_bytes=size_bytes,
        sha256=sha256,
    )


def _is_registered_input_artifact(event: AgentEvent, session: ChatSession) -> bool:
    path = str((event.metadata or {}).get("path") or "")
    return bool(path) and path in {stored_file.path for stored_file in session.files}


def _run_workspace_snapshot(metadata: dict[str, Any] | None) -> dict[str, dict[str, int]]:
    raw = metadata.get("workspace_snapshot") if isinstance(metadata, dict) else None
    if not isinstance(raw, dict):
        return {}
    snapshot: dict[str, dict[str, int]] = {}
    for path, signature in raw.items():
        if not isinstance(path, str) or not isinstance(signature, dict):
            continue
        try:
            snapshot[path] = {
                "size_bytes": int(signature.get("size_bytes", -1)),
                "mtime_ns": int(signature.get("mtime_ns", -1)),
            }
        except (TypeError, ValueError):
            continue
    return snapshot


def _workspace_file_snapshot(root: Path, session: ChatSession) -> dict[str, dict[str, int]]:
    try:
        workspace = _ensure_workspace_dir(root, session.workspace_path or session.id)
    except (HTTPException, OSError):
        return {}
    if not workspace.is_dir():
        return {}
    snapshot: dict[str, dict[str, int]] = {}
    for path in workspace.rglob("*"):
        try:
            if path.relative_to(workspace).parts[0] in {".artifacts", ".scratch", ".cache"}:
                continue
            if not path.is_file():
                continue
            resolved = path.resolve()
            relative = resolved.relative_to(workspace).as_posix()
            if resolved.relative_to(workspace).parts[0] in {".artifacts", ".scratch", ".cache"}:
                continue
            stat = resolved.stat()
        except (OSError, ValueError):
            continue
        snapshot[relative] = {"size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    return snapshot


def _reconcile_workspace_artifacts(
    storage: FusionStorage,
    session: ChatSession,
    workspace_root: Path,
    before: dict[str, dict[str, int]],
    *,
    run_id: str | None = None,
) -> None:
    current = _workspace_file_snapshot(workspace_root, session)
    stored_session = storage.get_session(session.id) or session
    registered_inputs = {stored_file.path for stored_file in stored_session.files}
    registered_artifacts = {artifact.path for artifact in stored_session.artifacts}
    changed_paths = [
        path
        for path, signature in current.items()
        if before.get(path) != signature
        and path not in registered_inputs
        and path not in registered_artifacts
    ]
    for relative_path in sorted(changed_paths):
        path = _safe_artifact_file(workspace_root, session.workspace_path, relative_path)
        if not path.is_file() or is_core_dump(path):
            continue
        artifact = StoredFile(
                id=f"artifact-{uuid4().hex}",
                name=path.name,
                path=relative_path,
                mime_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                size_bytes=path.stat().st_size,
        )
        if run_id:
            artifact = _snapshot_run_artifact(workspace_root, session, artifact, run_id)
            if artifact is None:
                continue
        existing = next((item for item in stored_session.artifacts if item.path == artifact.path), None)
        if existing is not None:
            continue
        storage.add_file(session.id, artifact, kind="artifact")
        if run_id:
            event = AgentEvent(type="artifact_created", session_id=session.id, run_id=run_id,
                               metadata={**artifact.to_dict(), "source_path": relative_path})
            storage.append_next_event(EventRecord(
                event_id=f"event-{uuid4().hex}", run_id=run_id, session_id=session.id,
                sequence=0, type=event.type,
                payload=event.to_dict(), metadata=event.metadata, created_at=event.timestamp,
            ))


def _has_analysis_evidence(storage: FusionStorage, session_id: str, run_id: str) -> bool:
    """Conversation prose is not proof of analysis; observed execution/outputs are."""
    events = storage.list_events(session_id, run_id)
    artifact_ids = {event.payload.get("metadata", {}).get("id") for event in events if event.type == "artifact_created"}
    session = storage.get_session(session_id)
    if any(
        artifact.id in artifact_ids and artifact.sha256 and artifact.path.startswith(f".artifacts/{run_id}/")
        for artifact in session.artifacts
    ):
        return True  # Exact archive bytes are verified in the final publication gate.
    return any(
        event.type == "execution_completed"
        and event.metadata.get("ok") is True
        and not event.metadata.get("timed_out")
        and not event.metadata.get("cancelled")
        and event.metadata.get("exit_code", 0) == 0
        for event in events
    )


def _snapshot_run_artifact(root: Path, session: ChatSession, artifact: StoredFile, run_id: str) -> StoredFile | None:
    """Freeze downloadable output bytes without changing the agent's working paths."""
    source_parts = Path(artifact.path).parts
    if source_parts and source_parts[0] in {".artifacts", ".scratch", ".cache"}:
        return None
    source = _safe_artifact_file(root, session.workspace_path or session.id, artifact.path)
    if not source.is_file() or is_core_dump(source):
        return None
    workspace = _safe_artifact_file(root, session.workspace_path or session.id, ".")
    if source.relative_to(workspace).parts[0] in {".artifacts", ".scratch", ".cache"}:
        return None
    snapshot_root = _safe_artifact_file(root, session.workspace_path or session.id, f".artifacts/{run_id}")
    snapshot_root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=snapshot_root) as staged:
        shutil.copyfile(source, staged.name)
        # Validate the frozen bytes too: the working file may change during copy.
        if is_core_dump(Path(staged.name)):
            return None
        digest = compute_file_sha256(Path(staged.name))
        if not digest:
            raise OSError("Could not verify artifact snapshot bytes.")
        snapshot_path = f".artifacts/{run_id}/{digest}/{artifact.path}"
        destination = _safe_artifact_file(root, session.workspace_path or session.id, snapshot_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            shutil.copyfile(staged.name, destination)
        if compute_file_sha256(destination) != digest:
            raise OSError("Artifact snapshot bytes no longer match their hash.")
        artifact.path = snapshot_path
        artifact.sha256 = digest
        artifact.size_bytes = destination.stat().st_size
    return artifact


def _replay_snapshot(session: ChatSession, storage: FusionStorage) -> dict[str, Any]:
    runs = storage.list_runs(session.id)
    run_events = storage.list_events(session.id)
    traces = [
        event.to_trace().to_dict() for event in run_events if not _is_internal_runtime_trace(event.to_trace())
    ] or [trace.to_dict() for trace in session.traces]
    return {
        "session": session.to_dict(),
        "messages": [message.to_dict() for message in session.messages],
        "traces": traces,
        "plan": _plan_to_dict(session),
        "files": [file.to_dict() for file in session.files],
        "artifacts": [artifact.to_dict() for artifact in session.artifacts],
        "artifact_tree": _artifact_tree(session.artifacts),
        "runs": [run.to_dict() for run in runs],
        "run_events": [event.to_dict() for event in run_events],
        "plan_approval": (
            approval.to_dict()
            if (approval := storage.get_plan_approval(session.id)) is not None
            else {"status": "idle"}
        ),
    }


def _plan_to_dict(session: ChatSession) -> dict[str, Any]:
    return {"steps": [step.to_dict() for step in _active_plan_steps(session)]}


def _is_internal_runtime_trace(trace: StoredTrace) -> bool:
    metadata = trace.payload.get("metadata") if isinstance(trace.payload, dict) else None
    return trace.type == "trace" and isinstance(metadata, dict) and metadata.get("phase") == "runtime_started"


def _is_lifecycle_noise_event(event: AgentEvent) -> bool:
    return event.type == "trace" and isinstance(event.metadata, dict) and event.metadata.get("phase") == "runtime_started"


def _active_plan_steps(session: ChatSession) -> list[StoredPlanStep]:
    return [step for step in session.plan_steps if step.archived_at is None]


def _apply_plan_event(storage: FusionStorage, session_id: str, event: AgentEvent) -> None:
    if event.type == "todo_write":
        _apply_todo_write_event(storage, session_id, event)
        return
    if event.type == "plan_created":
        steps = event.metadata.get("steps") if isinstance(event.metadata, dict) else None
        if not isinstance(steps, list):
            return
        storage.replace_plan_steps(session_id, _steps_from_metadata(steps))
        return
    if event.type == "plan_step_started":
        _update_plan_step_from_event(storage, session_id, event, status="running")
        return
    if event.type == "plan_step_completed":
        _update_plan_step_from_event(storage, session_id, event, status="completed")
        return
    if event.type == "plan_step_failed":
        error = event.metadata.get("error") if isinstance(event.metadata, dict) else None
        _update_plan_step_from_event(storage, session_id, event, status="failed", error=str(error) if error else None)
        return
    if event.type == "done":
        metadata = event.metadata if isinstance(event.metadata, dict) else {}
        if metadata.get("ok") is True:
            _complete_run_plan_steps(storage, session_id, event.run_id)
        return
    if event.type == "enter_plan_mode":
        approval = _approval_from_event(session_id, event)
        if approval is not None:
            storage.save_plan_approval(approval)


def _apply_todo_write_event(storage: FusionStorage, session_id: str, event: AgentEvent) -> None:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    payload = metadata.get("payload") if isinstance(metadata.get("payload"), dict) else metadata
    if not isinstance(payload, dict):
        return
    if payload.get("mode") == "create":
        steps = payload.get("steps")
        if isinstance(steps, list):
            session = storage.get_session(session_id)
            if session is None:
                return
            run_prefix = _todo_run_prefix(event.run_id)
            preserved = [step for step in session.plan_steps if not step.id.startswith(run_prefix)]
            current = _steps_from_todo_payload(steps, event.run_id)
            combined = [*preserved, *current]
            for order_index, step in enumerate(combined):
                step.order_index = order_index
            storage.replace_plan_steps(session_id, combined)
        return
    if payload.get("mode") == "update_step":
        try:
            index = int(payload.get("step_num")) - 1
        except (TypeError, ValueError):
            return
        session = storage.get_session(session_id)
        if session is None or index < 0:
            return
        step_id = f"{_todo_run_prefix(event.run_id)}{index + 1}"
        target = next((step for step in session.plan_steps if step.id == step_id), None)
        if target is None:
            return
        status = _normalize_plan_status(payload.get("status"))
        error = payload.get("error")
        storage.update_plan_step(
            session_id,
            target.id,
            status=status,
            error=str(error) if error else None,
        )


def _steps_from_metadata(steps: list[Any]) -> list[StoredPlanStep]:
    stored: list[StoredPlanStep] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        step_id = str(step.get("id") or f"step-{index + 1}")
        title = str(step.get("title") or step_id)
        status = str(step.get("status") or "pending")
        stored.append(StoredPlanStep(id=step_id, title=title, status=status, order_index=index))
    return stored


def _todo_run_prefix(run_id: str | None) -> str:
    return f"todo-{run_id or 'unscoped'}-"


def _steps_from_todo_payload(steps: list[Any], run_id: str | None) -> list[StoredPlanStep]:
    stored: list[StoredPlanStep] = []
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        step_id = f"{_todo_run_prefix(run_id)}{index + 1}"
        title = str(step.get("title") or step.get("description") or step_id)
        stored.append(
            StoredPlanStep(
                id=step_id,
                title=title,
                status=_normalize_plan_status(step.get("status")),
                order_index=index,
                error=str(step["error"]) if step.get("error") else None,
            )
        )
    return stored


def _normalize_plan_status(value: Any) -> str:
    status = str(value or "pending")
    if status == "running":
        return "in_progress"
    if status == "error":
        return "failed"
    if status in {"pending", "in_progress", "completed", "failed"}:
        return status
    return "pending"


def _complete_run_plan_steps(storage: FusionStorage, session_id: str, run_id: str | None) -> None:
    session = storage.get_session(session_id)
    if session is None:
        return
    active_steps = _active_plan_steps(session)
    scoped_steps = [step for step in active_steps if step.id.startswith(_todo_run_prefix(run_id))]
    for step in scoped_steps:
        if step.status in {"running", "in_progress"}:
            storage.update_plan_step(session_id, step.id, status="completed", error=None)


def _approval_from_event(session_id: str, event: AgentEvent) -> PlanApprovalRecord | None:
    metadata = event.metadata if isinstance(event.metadata, dict) else {}
    approval_id = metadata.get("approval_id")
    if not approval_id or not event.run_id:
        return None
    steps = metadata.get("steps")
    plan_id = metadata.get("plan_id")
    return PlanApprovalRecord(
        approval_id=str(approval_id),
        session_id=session_id,
        run_id=event.run_id,
        plan_id=str(plan_id) if plan_id else None,
        status="pending",
        summary=event.content or "Review the proposed plan before continuing.",
        steps=steps if isinstance(steps, list) else [],
        created_at=event.timestamp,
        updated_at=event.timestamp,
    )


def _append_control_event(
    storage: FusionStorage,
    session_id: str,
    run_id: str,
    event: AgentEvent,
) -> EventRecord:
    record = EventRecord(
        event_id=f"event-{uuid4().hex}",
        run_id=run_id,
        session_id=session_id,
        sequence=0,
        type=event.type,
        payload=event.to_dict(),
        metadata=dict(event.metadata or {}),
        created_at=event.timestamp,
    )
    return storage.append_next_event(record)


def _has_cancellation_request(storage: FusionStorage, session_id: str, run_id: str) -> bool:
    cancellation_phases = [
        event.metadata.get("phase")
        for event in storage.list_events(session_id, run_id)
        if event.metadata.get("phase") in {"cancellation_requested", "cancellation_rejected"}
    ]
    return bool(cancellation_phases and cancellation_phases[-1] == "cancellation_requested")


def _update_plan_step_from_event(
    storage: FusionStorage,
    session_id: str,
    event: AgentEvent,
    *,
    status: str,
    error: str | None = None,
) -> None:
    step_id = event.metadata.get("step_id") if isinstance(event.metadata, dict) else None
    if not step_id:
        return
    storage.update_plan_step(session_id, str(step_id), status=status, error=error)


def _render_replay_html(replay: dict[str, Any]) -> str:
    raw_messages = replay.get("messages")
    messages = raw_messages if isinstance(raw_messages, list) else []
    raw_traces = replay.get("traces")
    traces = raw_traces if isinstance(raw_traces, list) else []
    raw_plan = replay.get("plan")
    plan = raw_plan if isinstance(raw_plan, dict) else {}
    raw_plan_steps = plan.get("steps")
    plan_steps = raw_plan_steps if isinstance(raw_plan_steps, list) else []
    raw_files = replay.get("files")
    files = raw_files if isinstance(raw_files, list) else []
    raw_artifacts = replay.get("artifacts")
    artifacts = raw_artifacts if isinstance(raw_artifacts, list) else []
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Omics Assistant 组学助手 Replay</title>
    <style>
      body {{ margin: 0; font-family: "Aptos", "Segoe UI", system-ui, sans-serif; color: #2A241F; background: #F8F3EA; }}
      main {{ max-width: 1120px; margin: 0 auto; padding: 28px; }}
      .hero, .panel {{ border: 1px solid rgba(77,59,43,.11); border-radius: 24px; padding: 22px; margin-bottom: 18px; background: rgba(255,250,242,.9); box-shadow: 0 18px 60px rgba(76,55,36,.08); }}
      h1 {{ margin: 0; font-family: Georgia, serif; font-size: clamp(34px, 6vw, 64px); }}
      h2 {{ margin: 0 0 12px; color: #4A3526; font-size: .9rem; letter-spacing: .08em; text-transform: uppercase; }}
      .muted {{ color: #75695F; }}
      .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }}
      .item {{ border-radius: 16px; padding: 14px; margin: 10px 0; background: white; overflow-wrap: anywhere; }}
      .role {{ font-weight: 850; color: #9B5B35; }}
      pre {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
      @media (max-width: 800px) {{ .grid {{ grid-template-columns: 1fr; }} main {{ padding: 14px; }} }}
    </style>
  </head>
  <body>
    <main>
      <section class="hero">
        <div class="muted">Omics Assistant · 组学助手 · replay</div>
        <h1>Omics Assistant 组学助手 Replay</h1>
        <p class="muted">Session {escape(str(replay.get("session_id", "")))} · created {escape(str(replay.get("created_at", "")))}</p>
      </section>
      <section class="panel">
        <h2>Messages</h2>
        {_render_replay_messages(messages)}
      </section>
      <section class="panel">
        <h2>Plan / To-Do</h2>
        {_render_replay_plan(plan_steps)}
      </section>
      <section class="grid">
        <div class="panel">
          <h2>Trace stream</h2>
          {_render_replay_traces(traces)}
        </div>
        <div class="panel">
          <h2>Files and artifacts</h2>
          {_render_replay_files("Files", files)}
          {_render_replay_files("Artifacts", artifacts)}
        </div>
      </section>
    </main>
  </body>
</html>"""


def _render_replay_messages(messages: list[Any]) -> str:
    if not messages:
        return '<p class="muted">No messages captured.</p>'
    return "".join(
        f"""<article class="item"><div class="role">{escape(str(message.get("role", "message")))}</div><p>{escape(str(message.get("content", "")))}</p></article>"""
        for message in messages
        if isinstance(message, dict)
    )


def _render_replay_plan(steps: list[Any]) -> str:
    if not steps:
        return '<p class="muted">No plan captured.</p>'
    items = "".join(
        f"""<li><strong>{escape(str(step.get("title", "step")))}</strong> · {escape(str(step.get("status", "pending")))}</li>"""
        for step in steps
        if isinstance(step, dict)
    )
    return f"<ul>{items}</ul>"


def _render_replay_traces(traces: list[Any]) -> str:
    if not traces:
        return '<p class="muted">No trace events captured.</p>'
    return "".join(
        f"""<article class="item"><div class="role">{escape(str(trace.get("type", "trace")))}</div><pre>{escape(json.dumps(trace.get("payload", {}), ensure_ascii=False, indent=2))}</pre></article>"""
        for trace in traces
        if isinstance(trace, dict)
    )


def _render_replay_files(title: str, files: list[Any]) -> str:
    if not files:
        return f'<p class="muted">{escape(title)}: none.</p>'
    items = "".join(
        f"""<li>{escape(str(file.get("name", "file")))} · {escape(str(file.get("path", "")))}</li>"""
        for file in files
        if isinstance(file, dict)
    )
    return f"<h2>{escape(title)}</h2><ul>{items}</ul>"


def _artifact_tree(artifacts: list[StoredFile]) -> list[dict[str, Any]]:
    root: dict[str, dict[str, Any]] = {}
    for artifact in artifacts:
        parts = artifact.path.split("/")
        current = root
        path_parts: list[str] = []
        for directory in parts[:-1]:
            path_parts.append(directory)
            current.setdefault(
                directory,
                {"type": "directory", "name": directory, "path": "/".join(path_parts), "children": {}},
            )
            current = current[directory]["children"]
        current[parts[-1]] = {
            "type": "file",
            "id": artifact.id,
            "name": artifact.name,
            "path": artifact.path,
            "mime_type": artifact.mime_type,
            "size_bytes": artifact.size_bytes,
            "created_at": artifact.created_at,
            "preview_kind": _preview_kind(artifact),
        }
    return [_finalize_tree_node(node) for _name, node in sorted(root.items())]


def _finalize_tree_node(node: dict[str, Any]) -> dict[str, Any]:
    if node["type"] == "directory":
        children = node["children"]
        return {
            "type": "directory",
            "name": node["name"],
            "path": node["path"],
            "children": [_finalize_tree_node(child) for _name, child in sorted(children.items())],
        }
    return node


def _preview_kind(artifact: StoredFile) -> str:
    return preview_kind(artifact)


def _artifact_preview(session_id: str, artifact: StoredFile, path: Path) -> dict[str, Any]:
    return _stored_file_preview(
        artifact,
        path,
        content_url=_artifact_content_url(session_id, artifact.id),
    )


def _stored_file_preview(artifact: StoredFile, path: Path, *, content_url: str) -> dict[str, Any]:
    kind = _preview_kind(artifact)
    if kind == "image":
        return {
            "kind": "image",
            "name": artifact.name,
            "content_url": content_url,
        }
    if kind == "table":
        delimiter = "\t" if artifact.path.lower().endswith(".tsv") else ","
        return _table_preview(artifact.name, path, delimiter=delimiter)
    if kind == "markdown":
        return _text_preview(artifact.name, path, kind="markdown")
    if _is_text_preview(artifact):
        return _text_preview(artifact.name, path)
    return {
        "kind": kind,
        "name": artifact.name,
        "content_url": content_url,
    }


def _artifact_content_url(session_id: str, artifact_id: str) -> str:
    return f"/chat/sessions/{session_id}/artifacts/{artifact_id}/content"


def _file_content_url(session_id: str, file_id: str) -> str:
    return f"/chat/sessions/{session_id}/files/{file_id}/content"


def _table_preview(name: str, path: Path, *, delimiter: str) -> dict[str, Any]:
    text, bytes_truncated = _read_preview_text(path)
    rows = list(csv.reader(StringIO(text), delimiter=delimiter))
    if not rows:
        return {"kind": "table", "name": name, "columns": [], "rows": [], "truncated": bytes_truncated}
    source_columns = rows[0]
    source_body = rows[1 : MAX_PREVIEW_ROWS + 1]
    cell_truncated = any(
        len(cell) > MAX_PREVIEW_CELL_CHARS
        for row in [source_columns, *source_body]
        for cell in row
    )
    columns_truncated = len(source_columns) > MAX_PREVIEW_COLUMNS or any(
        len(row) > MAX_PREVIEW_COLUMNS for row in source_body
    )
    columns = [cell[:MAX_PREVIEW_CELL_CHARS] for cell in source_columns[:MAX_PREVIEW_COLUMNS]]
    body = [
        [cell[:MAX_PREVIEW_CELL_CHARS] for cell in row[:MAX_PREVIEW_COLUMNS]]
        for row in source_body
    ]
    return {
        "kind": "table",
        "name": name,
        "columns": columns,
        "rows": body,
        "truncated": (
            bytes_truncated
            or len(rows) > MAX_PREVIEW_ROWS + 1
            or columns_truncated
            or cell_truncated
        ),
    }


def _text_preview(name: str, path: Path, *, kind: str = "text") -> dict[str, Any]:
    content, truncated = _read_preview_text(path)
    return {"kind": kind, "name": name, "content": content, "truncated": truncated}


def _read_preview_text(path: Path) -> tuple[str, bool]:
    with path.open("rb") as handle:
        payload = handle.read(MAX_PREVIEW_BYTES + 1)
    truncated = len(payload) > MAX_PREVIEW_BYTES
    payload = payload[:MAX_PREVIEW_BYTES]
    return payload.decode("utf-8", errors="replace"), truncated


def _is_text_preview(artifact: StoredFile) -> bool:
    return is_text_preview(artifact)


def _ensure_workspace_dir(root: Path, workspace_path: str) -> Path:
    try:
        if not workspace_path or workspace_path in {".", "./"}:
            raise ValueError("workspace path must not collapse to root")
        workspace = Path(workspace_path)
        if not workspace.is_absolute():
            workspace = root / workspace
        workspace = workspace.resolve()
        workspace.relative_to(root)
        if workspace == root:
            raise ValueError("workspace path must not resolve to root")
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Unsafe workspace path") from None
    try:
        workspace.mkdir(parents=True, exist_ok=True)
    except (FileNotFoundError, PermissionError):
        if not root.exists():
            return workspace
        raise
    return workspace


def _resolved_session_workspace(root: Path, workspace_path: str | None) -> Path | None:
    """Resolve a session workspace only when it is safely inside the root."""
    if not workspace_path:
        return None
    try:
        workspace = Path(workspace_path)
        if not workspace.is_absolute():
            workspace = root / workspace
        workspace = workspace.resolve()
        workspace.relative_to(root)
        if workspace == root:
            return None
    except (OSError, ValueError):
        return None
    return workspace


def _cleanup_session_workspace(storage: FusionStorage, root: Path, session: ChatSession) -> None:
    """Remove a deleted session's files without touching shared or unsafe paths."""
    workspace = _resolved_session_workspace(root, session.workspace_path)
    if workspace is None:
        _logger.warning("session workspace cleanup skipped for unsafe path: %s", session.id)
        return

    # A caller may intentionally reuse a workspace path. Never remove it while
    # another session still references it, even across users.
    for remaining in storage.list_sessions():
        other_workspace = _resolved_session_workspace(root, remaining.workspace_path)
        if other_workspace == workspace:
            _logger.warning("session workspace cleanup skipped because it is still referenced: %s", workspace)
            return

    if not workspace.exists():
        return
    try:
        shutil.rmtree(workspace)
    except OSError:
        _logger.exception("failed to remove deleted session workspace: %s", workspace)


def _safe_artifact_file(root: Path, workspace_path: str | None, artifact_path: str) -> Path:
    try:
        workspace = root if not workspace_path else Path(workspace_path)
        if not workspace.is_absolute():
            workspace = root / workspace
        workspace = workspace.resolve()
        workspace.relative_to(root)
        candidate = workspace / artifact_path
        path = candidate.resolve()
        path.relative_to(workspace)
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Unsafe artifact path") from None
    return path


def _safe_workspace_write_file(root: Path, workspace_path: str | None, relative_path: str) -> Path:
    try:
        workspace = root if not workspace_path else Path(workspace_path)
        if not workspace.is_absolute():
            workspace = root / workspace
        workspace = workspace.resolve()
        workspace.relative_to(root)
        candidate = workspace / relative_path
        parent = candidate.parent.resolve()
        parent.relative_to(workspace)
        if candidate.is_symlink():
            raise ValueError("upload target is a symlink")
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Unsafe path") from None
    return candidate


def _is_safe_relative_path(path: str) -> bool:
    if not path or path.startswith("/") or path.startswith("~"):
        return False
    parts = path.replace("\\", "/").split("/")
    return all(part not in {"", ".", ".."} for part in parts)


def _is_safe_identifier(value: str) -> bool:
    return bool(_SAFE_ID_RE.fullmatch(value))


def _query_validation_primers(workspace_dir: Path, gene: str = "") -> dict[str, Any]:
    """Return primer results produced inside this session, never global demo values."""
    candidates = [
        workspace_dir / "validation_primers.json",
        workspace_dir / "results" / "validation_primers.json",
    ]
    source = next((path for path in candidates if path.is_file()), None)
    if source is None:
        return {"query": gene, "status": "NOT_RUN", "source": None, "total": 0, "targets": []}

    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "query": gene,
            "status": "INVALID",
            "source": str(source.relative_to(workspace_dir)),
            "total": 0,
            "targets": [],
            "error": f"Primer result could not be read: {exc}",
        }

    raw_targets = payload.get("targets", []) if isinstance(payload, dict) else payload
    targets = [
        target
        for target in raw_targets
        if isinstance(target, dict) and isinstance(target.get("gene"), str) and target["gene"].strip()
    ] if isinstance(raw_targets, list) else []
    clean_gene = gene.strip().upper()
    if clean_gene:
        targets = [target for target in targets if target["gene"].strip().upper() == clean_gene]
    return {
        "query": gene,
        "status": "READY",
        "source": str(source.relative_to(workspace_dir)),
        "total": len(targets),
        "targets": targets,
    }

def _format_sse(event: AgentEvent) -> str:
    return f"event: {event.type}\ndata: {json.dumps(event.to_dict(), ensure_ascii=False)}\n\n"


app = create_app()
