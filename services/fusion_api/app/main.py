from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import queue
import re
import threading
import time
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from biomni.agent.events import AgentEvent, error_event
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.failure_tracker import sanitize_failure_message
from biomni.agent.orchestrator import FusionAgentOrchestrator
from biomni.agent.runtime_client import BiomniRuntimeClient
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from services.fusion_api.app.artifact_helpers import (
    _artifact_preview,
    _artifact_tree,
    _cleanup_session_workspace,
    _ensure_workspace_dir,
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
from services.fusion_api.app.auth import current_user_from_request, install_auth_routes, require_csrf_token
from services.fusion_api.app.deps import FusionAppDeps
from services.fusion_api.app.errors import format_error_payload, install_error_handlers
from services.fusion_api.app.governance_pipeline import (
    compute_file_sha256,
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import (
    AuthenticatedUser,
    ChatSession,
    EventRecord,
    ProjectRecord,
    StoredFile,
    StoredTrace,
    default_project_id_for_user,
)
from services.fusion_api.app.plan_sync import (
    _active_plan_steps,
    _plan_to_dict,
)
from services.fusion_api.app.replay_render import _render_replay_html as _render_replay_html
from services.fusion_api.app.routers.compute import build_compute_router
from services.fusion_api.app.routers.files import build_files_router
from services.fusion_api.app.routers.governance import build_governance_router
from services.fusion_api.app.routers.preferences import build_preferences_router
from services.fusion_api.app.routers.preflight import build_preflight_router
from services.fusion_api.app.routers.project_files import build_project_files_router
from services.fusion_api.app.routers.projects import build_projects_router
from services.fusion_api.app.routers.protocols import build_protocols_router
from services.fusion_api.app.routers.runs import build_runs_router
from services.fusion_api.app.routers.session_tools import build_session_tools_router
from services.fusion_api.app.routers.sessions import build_sessions_router
from services.fusion_api.app.routers.skills import build_skills_router
from services.fusion_api.app.run_manager import RunManager
from services.fusion_api.app.schemas import ChatMessageRequest  # noqa: TC001
from services.fusion_api.app.storage import FusionStorage, SQLiteFusionStorage
from services.fusion_api.app.ui import FUSION_FAVICON_SVG

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from services.fusion_api.app.schemas import (
        ExecutorClientFactory,
        ExecutorEnvironmentsFactory,
        OrchestratorToolsFactory,
        RuntimeClientFactory,
    )

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")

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


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "level": record.levelname.lower(),
            "msg": record.getMessage(),
            "logger": record.name,
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
        }
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def _setup_json_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


_setup_json_logging()
_logger = logging.getLogger("biomni.fusion")


def create_app(
    *,
    runtime_client_factory: RuntimeClientFactory | None = None,
    runtime_url: str | None = None,
    storage_path: str | None = None,
    workspace_root: str | None = None,
    max_upload_bytes: int | None = None,
    static_app_dir: str | None = None,
    fusion_web_dist_path: str | None = None,
    executor_client_factory: ExecutorClientFactory | None = None,
    executor_environments_factory: ExecutorEnvironmentsFactory | None = None,
    orchestrator_tools_factory: OrchestratorToolsFactory | None = None,
    runtime_heartbeat_seconds: float | None = None,
    runtime_max_seconds: float | None = None,
    run_watchdog_interval_seconds: float | None = None,
    run_heartbeat_stale_seconds: float | None = None,
) -> FastAPI:
    configured_storage_path = storage_path or os.environ.get("BIOMNI_FUSION_DB_PATH")
    if configured_storage_path:
        storage = SQLiteFusionStorage(configured_storage_path)
    elif os.environ.get("BIOMNI_ALLOW_MEMORY_STORAGE", "").strip().lower() in {"1", "true", "yes", "on"}:
        storage = SQLiteFusionStorage(":memory:")
    else:
        raise RuntimeError("BIOMNI_FUSION_DB_PATH is required; set BIOMNI_ALLOW_MEMORY_STORAGE only for tests")
    run_manager = RunManager()
    worker_instance_id = f"fusion-api-{os.getpid()}-{uuid4().hex[:12]}"
    app_started_at = datetime.now(UTC)
    artifact_workspace_root = Path(
        workspace_root or os.environ.get("BIOMNI_WORKSPACE_ROOT", "/app/workspace")
    ).resolve()
    upload_limit_bytes = _upload_limit_bytes(max_upload_bytes)
    heartbeat_seconds = _runtime_heartbeat_seconds(runtime_heartbeat_seconds)
    runtime_budget_seconds = _runtime_max_seconds(runtime_max_seconds)
    watchdog_interval = _run_watchdog_interval_seconds(run_watchdog_interval_seconds)
    heartbeat_stale_seconds = _run_heartbeat_stale_seconds(run_heartbeat_stale_seconds)
    fusion_web_dist = _fusion_web_dist_path(static_app_dir or fusion_web_dist_path)
    runtime_client_instance: Any | None = None
    runtime_client_lock = threading.Lock()
    # This service owns one process-local runtime registry. Serialize workspace
    # creation with deletion through cleanup, not just the database mutation.
    session_lifecycle_lock = threading.Lock()
    startup_reconciled = False
    startup_reconcile_lock = threading.Lock()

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

    def cancel_active_runtime_stream(session_id: str, run_id: str, *, fence: bool = False) -> dict[str, bool]:
        unconfirmed = {"accepted": False, "terminated": False, "namespace_reset": False}
        try:
            cancel_runtime_run = getattr(make_runtime_client(), "cancel_run", None)
            if not callable(cancel_runtime_run):
                return unconfirmed
            if fence:
                try:
                    acknowledgement = cancel_runtime_run(session_id, run_id, fence=True)
                except TypeError as exc:
                    if "fence" not in str(exc):
                        raise
                    acknowledgement = cancel_runtime_run(session_id, run_id)
            else:
                acknowledgement = cancel_runtime_run(session_id, run_id)
            if not isinstance(acknowledgement, dict):
                return unconfirmed
            return {key: acknowledgement.get(key) is True for key in unconfirmed}
        except Exception:
            _logger.exception("Failed to cancel runtime run %s", run_id)
            return unconfirmed

    def decide_active_runtime_plan_approval(
        session_id: str,
        run_id: str,
        approval_id: str,
        action: str,
        *,
        feedback: str | None = None,
    ) -> dict[str, Any]:
        unconfirmed = {"accepted": False, "resumed": False}
        try:
            decide = getattr(make_runtime_client(), "decide_plan_approval", None)
            if not callable(decide):
                return unconfirmed
            ack = decide(session_id, run_id, approval_id, action, feedback=feedback)
            if not isinstance(ack, dict):
                return unconfirmed
            return {
                "accepted": ack.get("accepted") is True,
                "resumed": ack.get("resumed") is True,
            }
        except Exception:
            _logger.exception("Failed to deliver plan approval %s for run %s", approval_id, run_id)
            return unconfirmed

    def _settle_requested_cancellations_inner(session: ChatSession) -> None:
        for run in storage.list_runs(session.id):
            if run.status not in {"running", "awaiting_approval", "queued"} or not _has_cancellation_request(
                storage, session.id, run.id
            ):
                continue
            acknowledgement = cancel_active_runtime_stream(
                session.id,
                run.id,
                fence=_is_restart_cancellation_request(storage, session.id, run.id),
            )
            if not acknowledgement["terminated"]:
                continue
            if storage.cancel_run(session.id, run.id, error_summary="Cancellation confirmed by runtime.") is None:
                continue
            try:
                _reconcile_workspace_artifacts(
                    storage,
                    session,
                    artifact_workspace_root,
                    _run_workspace_snapshot(run.metadata),
                    run_id=run.id,
                )
            except Exception:
                _logger.exception("Failed to reconcile partial results for cancelled run %s", run.id)
            event = AgentEvent(
                type="run_cancelled",
                session_id=session.id,
                run_id=run.id,
                content="Cancellation confirmed by runtime.",
                metadata=acknowledgement,
            )
            _append_control_event(storage, session.id, run.id, event)
            run_manager.notify(run.id)

    def request_interrupted_run_cancellation(session_id: str, run_id: str, reason: str, source: str) -> None:
        # Persist intent before contacting services: another restart must not
        # release the session while downstream code may still be executing.
        if _has_cancellation_request(storage, session_id, run_id):
            return
        event = AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content=reason,
            metadata={"phase": "cancellation_requested", "cancelled_by": source},
        )
        _append_control_event(storage, session_id, run_id, event)

    def _reconcile_interrupted_runs_sync() -> None:
        """Single indexed query startup reconciliation; preserves checkpointed awaiting_approval runs."""
        active_runs = storage.list_active_runs()
        sessions_to_settle: set[str] = set()
        for run in active_runs:
            if run_manager.is_active(run.id) and run.worker_instance_id == worker_instance_id:
                continue
            started_dt = _parse_iso_utc(run.started_at)
            if started_dt is not None and started_dt > app_started_at:
                # Created after this app instance initialized (e.g. direct storage write before lazy reconcile).
                continue
            if run.status == "awaiting_approval" and _has_valid_checkpoint(run.checkpoint_json):
                pending_approval = storage.get_plan_approval(run.session_id)
                if (
                    pending_approval is not None
                    and pending_approval.run_id == run.id
                    and pending_approval.status == "pending"
                ):
                    continue
            request_interrupted_run_cancellation(
                run.session_id,
                run.id,
                "Fusion API restarted; waiting for runtime termination.",
                "api_restart",
            )
            sessions_to_settle.add(run.session_id)
        for sid in sessions_to_settle:
            session = storage.get_session(sid)
            if session is not None:
                _settle_requested_cancellations_inner(session)

    def _ensure_startup_reconciled() -> None:
        nonlocal startup_reconciled
        if startup_reconciled:
            return
        with startup_reconcile_lock:
            if startup_reconciled:
                return
            _reconcile_interrupted_runs_sync()
            startup_reconciled = True

    def _reconcile_stale_runs_sync() -> None:
        """Fence active running runs whose heartbeat has expired (e.g. runtime OOM)."""
        now = datetime.now(UTC)
        sessions_to_settle: set[str] = set()
        for run in storage.list_active_runs(statuses=("running",)):
            if run_manager.is_active(run.id):
                continue
            last_beat = _parse_iso_utc(run.heartbeat_at) or _parse_iso_utc(run.started_at)
            if last_beat is None:
                continue
            if (now - last_beat).total_seconds() >= heartbeat_stale_seconds:
                request_interrupted_run_cancellation(
                    run.session_id,
                    run.id,
                    "Run heartbeat expired; fencing stale execution.",
                    "heartbeat_watchdog",
                )
                sessions_to_settle.add(run.session_id)
        for sid in sessions_to_settle:
            session = storage.get_session(sid)
            if session is not None:
                _settle_requested_cancellations_inner(session)

    def settle_requested_cancellations(session: ChatSession) -> None:
        """Reconcile a disconnected stream on its next read or submission."""
        _ensure_startup_reconciled()
        _settle_requested_cancellations_inner(session)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await asyncio.to_thread(_ensure_startup_reconciled)
        watchdog_task: asyncio.Task[Any] | None = None
        if watchdog_interval > 0:

            async def _watchdog_loop() -> None:
                while True:
                    await asyncio.sleep(watchdog_interval)
                    try:
                        await asyncio.to_thread(_reconcile_stale_runs_sync)
                    except Exception:
                        _logger.exception("Run heartbeat watchdog sweep failed")

            watchdog_task = asyncio.create_task(_watchdog_loop(), name="fusion-run-watchdog")
        try:
            yield
        finally:
            if watchdog_task is not None:
                watchdog_task.cancel()
                try:
                    await watchdog_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="Omics Assistant API", version="2.1.0", lifespan=lifespan)
    app.state.fusion_storage = storage
    app.state.storage = storage
    app.state.run_manager = run_manager
    app.state.worker_instance_id = worker_instance_id
    app.state.reconcile_stale_runs = _reconcile_stale_runs_sync
    install_error_handlers(app)
    install_auth_routes(app)

    @app.middleware("http")
    async def enforce_chat_auth(request: Request, call_next: Any) -> Response:
        token = None
        path = request.url.path
        is_public_replay_read = path.startswith("/api/v1/replays/") and request.method in {"GET", "HEAD"}
        if path.startswith("/api/v1/") and not path.startswith("/api/v1/auth/") and not is_public_replay_read:
            try:
                current_user = current_user_from_request(request)
                request.state.current_user = current_user
                token = CURRENT_AUTH_USER.set(current_user)
                if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
                    require_csrf_token(request)
            except HTTPException as exc:
                return JSONResponse(
                    format_error_payload(exc.status_code, exc.detail), status_code=exc.status_code, headers=exc.headers
                )
        try:
            return await call_next(request)
        finally:
            if token is not None:
                CURRENT_AUTH_USER.reset(token)

    if fusion_web_dist is not None and (fusion_web_dist / "assets").is_dir():
        static_assets = StaticFiles(directory=str(fusion_web_dist / "assets"))
        app.mount("/assets", static_assets, name="fusion-web-assets-root")
        app.mount("/app/assets", static_assets, name="fusion-web-assets-app")

    def make_executor_client() -> Any | None:
        if executor_client_factory is not None:
            return executor_client_factory()
        executor_url = os.environ.get("BIOMNI_EXECUTOR_URL")
        if not executor_url:
            return None
        return ExecutorClient(executor_url)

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

    @app.get("/app", response_class=HTMLResponse)
    @app.head("/app", include_in_schema=False)
    def fusion_react_app() -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/app/{path:path}", response_class=HTMLResponse)
    @app.head("/app/{path:path}", include_in_schema=False)
    def fusion_react_app_fallback(path: str) -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/login", response_class=HTMLResponse)
    def fusion_login_app() -> Response:
        return _react_index_response(fusion_web_dist)

    @app.get("/login/{path:path}", response_class=HTMLResponse)
    def fusion_login_app_fallback(path: str) -> Response:
        return _react_index_response(fusion_web_dist)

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
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "frame-src 'self'; frame-ancestors 'self'; object-src 'self'; base-uri 'self'",
        )
        if request.url.path.startswith(("/assets/", "/app/assets/")) and response.status_code == 200:
            response.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        duration_ms = round((time.monotonic() - start) * 1000, 1)
        _logger.info(
            "%s %s -> %d (%.1fms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    def session_summary(session: ChatSession) -> dict[str, Any]:
        return _session_summary(session, latest_run_status=_latest_run_status(storage, session.id))

    deps = FusionAppDeps(
        current_user=_current_user,
        is_auth_disabled=_is_auth_disabled,
        get_session_or_404=_get_session_or_404,
        get_session_meta_or_404=_get_session_meta_or_404,
        get_file_or_404=_get_file_or_404,
        get_artifact_or_404=_get_artifact_or_404,
        session_summary=_session_summary,
        title_from_message=_title_from_message,
        is_safe_identifier=_is_safe_identifier,
        is_safe_relative_path=_is_safe_relative_path,
        workspace_path_for_session=_workspace_path_for_session,
        ensure_workspace_dir=_ensure_workspace_dir,
        cleanup_session_workspace=_cleanup_session_workspace,
        safe_artifact_file=_safe_artifact_file,
        safe_workspace_write_file=_safe_workspace_write_file,
        stored_file_preview=_stored_file_preview,
        artifact_preview=_artifact_preview,
        stream_request_body_to_file=_stream_request_body_to_file,
        workspace_file_snapshot=_workspace_file_snapshot,
        run_workspace_snapshot=_run_workspace_snapshot,
        reconcile_workspace_artifacts=_reconcile_workspace_artifacts,
        snapshot_run_artifact=_snapshot_run_artifact,
        has_analysis_evidence=_has_analysis_evidence,
        compute_file_sha256=compute_file_sha256,
        plan_to_dict=_plan_to_dict,
        active_plan_steps=_active_plan_steps,
        append_control_event=_append_control_event,
        has_cancellation_request=_has_cancellation_request,
        use_fusion_orchestrator=_use_fusion_orchestrator,
        use_model_tool_loop=_use_model_tool_loop,
        suppress_lifecycle_noise=_suppress_lifecycle_noise,
        artifact_from_event=_artifact_from_event,
        event_with_run_id=_event_with_run_id,
        is_lifecycle_noise_event=_is_lifecycle_noise_event,
        is_registered_input_artifact=_is_registered_input_artifact,
        is_runtime_provenance_event=_is_runtime_provenance_event,
        sanitize_runtime_event=_sanitize_runtime_event,
        stream_runtime_events_with_recovery=_stream_runtime_events_with_recovery,
        stream_with_runtime_heartbeats=_stream_with_runtime_heartbeats,
        load_executor_environments=_load_executor_environments,
        ensure_session_contract=ensure_session_contract,
        finalize_session_governance=finalize_session_governance,
        orchestrator_cls=FusionAgentOrchestrator,
    )
    app.state.deps = deps

    app.include_router(
        build_sessions_router(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            fusion_web_dist=fusion_web_dist,
            upload_limit_bytes=upload_limit_bytes,
            executor_environments_factory=executor_environments_factory,
            session_lifecycle_lock=session_lifecycle_lock,
            make_runtime_client=make_runtime_client,
            settle_requested_cancellations=settle_requested_cancellations,
            session_summary=session_summary,
            deps=deps,
        )
    )
    app.include_router(
        build_projects_router(
            storage=storage,
            current_user=_current_user,
            project_for_display=_project_for_display,
            session_summary=session_summary,
            executor_client_factory=make_executor_client,
        )
    )
    app.include_router(
        build_files_router(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            upload_limit_bytes=upload_limit_bytes,
            deps=deps,
        )
    )
    app.include_router(
        build_governance_router(
            storage=storage,
            workspace_root=artifact_workspace_root,
            current_user=_current_user,
            get_session_or_404=_get_session_or_404,
            replay_snapshot=_replay_snapshot,
        )
    )
    app.include_router(
        build_runs_router(
            storage=storage,
            run_manager=run_manager,
            artifact_workspace_root=artifact_workspace_root,
            runtime_budget_seconds=runtime_budget_seconds,
            heartbeat_seconds=heartbeat_seconds,
            make_runtime_client=make_runtime_client,
            make_orchestrator_tools=make_orchestrator_tools,
            cancel_active_runtime_stream=cancel_active_runtime_stream,
            decide_active_runtime_plan_approval=decide_active_runtime_plan_approval,
            settle_requested_cancellations=settle_requested_cancellations,
            request_interrupted_run_cancellation=request_interrupted_run_cancellation,
            worker_instance_id=worker_instance_id,
            deps=deps,
        )
    )
    app.include_router(
        build_session_tools_router(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            make_runtime_client=make_runtime_client,
            deps=deps,
        )
    )
    app.include_router(
        build_preflight_router(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            deps=deps,
            executor_client_factory=make_executor_client,
        )
    )
    app.include_router(
        build_project_files_router(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            upload_limit_bytes=upload_limit_bytes,
            deps=deps,
        )
    )
    app.include_router(
        build_preferences_router(
            storage=storage,
            deps=deps,
        )
    )
    app.include_router(
        build_skills_router(
            storage=storage,
            deps=deps,
        )
    )
    app.include_router(
        build_compute_router(
            artifact_workspace_root=artifact_workspace_root,
            executor_client_factory=make_executor_client,
            deps=deps,
        )
    )
    app.include_router(
        build_protocols_router(
            storage=storage,
            run_manager=run_manager,
            artifact_workspace_root=artifact_workspace_root,
            executor_client_factory=make_executor_client,
            deps=deps,
        )
    )

    return app


def _use_fusion_orchestrator(request: ChatMessageRequest) -> bool:
    mode = (request.mode or "").strip().lower()
    return (
        request.orchestrator
        or request.tool_loop
        or mode
        in {
            "orchestrator",
            "fusion_orchestrator",
            "fusion-agent-orchestrator",
            *MODEL_TOOL_LOOP_MODES,
        }
    )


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
    execution_mode: str = "run",
) -> Iterator[AgentEvent]:
    """Stream runtime events, recreating the shadow runtime session after service restarts.

    Fusion persists sessions durably, while the shadow Biomni runtime keeps its
    session registry in memory. After a runtime container restart, sending to an
    existing Fusion session can return a runtime 404. Recreate that internal
    runtime session once and retry without surfacing a false user-visible error.
    """

    event_iter = iter(
        _runtime_stream_message(
            runtime_client,
            session.id,
            message,
            files=files,
            history=history,
            run_id=run_id,
            task_context=task_context,
            execution_mode=execution_mode,
        )
    )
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
    yield from _runtime_stream_message(
        runtime_client,
        session.id,
        message,
        files=files,
        history=history,
        run_id=run_id,
        task_context=task_context,
        execution_mode=execution_mode,
    )


def _runtime_stream_message(
    runtime_client: Any,
    session_id: str,
    message: str,
    *,
    files: list[str],
    history: list[dict[str, str]] | None,
    run_id: str | None = None,
    task_context: dict[str, Any] | None = None,
    execution_mode: str = "run",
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
    if any(
        parameter.name == "task_context" or parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
    ):
        kwargs["task_context"] = task_context
    if any(
        parameter.name == "execution_mode" or parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    ):
        kwargs["execution_mode"] = execution_mode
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


def _get_session_meta_or_404(storage: FusionStorage, session_id: str) -> ChatSession:
    user = CURRENT_AUTH_USER.get()
    session = (
        storage.get_session_meta_for_user(session_id, user) if user is not None else storage.get_session(session_id)
    )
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
        (
            r"^(?:请(?:直接|帮我|协助|指导|完成|执行|进行|做|对)?|"
            r"帮我(?:做一下|分析一下|运行一下|执行一下)?|麻烦(?:帮我)?|我想(?:要)?|"
            r"需要(?:对|进行)?|进行一次|执行一次|开始一次|关于|针对)\s*"
        ),
        r"^(?:任务[:：]|要求[:：]|分析目标[:：]|[0-9]+[、.．:]\s*)+",
        (
            r"^(?:please\s+(?:help\s+me\s+)?(?:to\s+)?"
            r"(?:do|run|perform|execute|analyze|generate|create)?|"
            r"can\s+you\s+(?:please\s+)?(?:help\s+me\s+)?|"
            r"could\s+you|i\s+want\s+to|i\s+need\s+to|run\s+a|perform\s+a)\s+"
        ),
    ]:
        cleaned = re.sub(prefix, "", cleaned, flags=re.IGNORECASE).strip()

    first_sent = re.split(r"[。！？!?\n]", cleaned)[0].strip() or cleaned
    first_sent = re.sub(r"[,，;；:：.\s]+$", "", first_sent)
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", first_sent))
    max_len = 36 if has_cjk else 64
    if len(first_sent) <= max_len:
        return first_sent or "Untitled session"
    clipped = first_sent[: max_len - 1].rstrip("，,;；:：. ")
    return f"{clipped}…"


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
    cancel_event: threading.Event | None = None,
    is_paused: Callable[[], bool] | None = None,
) -> Iterator[AgentEvent]:
    if heartbeat_seconds <= 0 and max_seconds <= 0 and cancel_event is None:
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
    last_tick = started_at
    active_elapsed = 0.0
    last_event_at = started_at
    next_heartbeat_at = started_at + heartbeat_seconds if heartbeat_seconds > 0 else float("inf")

    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return
            now = time.monotonic()
            paused = bool(is_paused()) if is_paused is not None else False
            if not paused:
                active_elapsed += max(0.0, now - last_tick)
            last_tick = now
            if not paused and max_seconds > 0 and active_elapsed >= max_seconds:
                yield from _runtime_stream_timeout_events(
                    session_id=session_id,
                    run_id=run_id,
                    elapsed_seconds=active_elapsed,
                    max_seconds=max_seconds,
                )
                return
            if paused:
                timeout = 0.05
            else:
                timeout = max(0.001, next_heartbeat_at - now) if heartbeat_seconds > 0 else 0.25
                if max_seconds > 0:
                    timeout = max(0.001, min(timeout, max_seconds - active_elapsed))
                if cancel_event is not None:
                    timeout = min(timeout, 0.05)
            try:
                item = event_queue.get(timeout=timeout)
            except queue.Empty:
                if cancel_event is not None and cancel_event.is_set():
                    return
                now = time.monotonic()
                paused = bool(is_paused()) if is_paused is not None else False
                if not paused:
                    active_elapsed += max(0.0, now - last_tick)
                last_tick = now
                if paused:
                    if heartbeat_seconds > 0:
                        next_heartbeat_at = now + heartbeat_seconds
                    continue
                if max_seconds > 0 and active_elapsed >= max_seconds:
                    yield from _runtime_stream_timeout_events(
                        session_id=session_id,
                        run_id=run_id,
                        elapsed_seconds=active_elapsed,
                        max_seconds=max_seconds,
                    )
                    return
                if heartbeat_seconds <= 0 or now < next_heartbeat_at:
                    continue
                next_heartbeat_at = now + heartbeat_seconds
                yield AgentEvent(
                    type="trace",
                    session_id=session_id,
                    run_id=run_id,
                    content=f"Runtime is still working; {round(active_elapsed)}s elapsed.",
                    metadata={
                        "phase": "runtime_heartbeat",
                        "source": "fusion_api",
                        "elapsed_seconds": round(active_elapsed, 3),
                        "idle_seconds": round(now - last_event_at, 3),
                    },
                )
                continue

            if item is sentinel:
                return
            if isinstance(item, BaseException):
                raise item
            last_event_at = time.monotonic()
            last_tick = last_event_at
            if heartbeat_seconds > 0:
                next_heartbeat_at = last_event_at + heartbeat_seconds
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


def _latest_run_status(storage: FusionStorage, session_id: str) -> str | None:
    return storage.latest_run_statuses([session_id]).get(session_id)


def _session_summary(session: ChatSession, *, latest_run_status: str | None = None) -> dict[str, Any]:
    return {
        "id": session.id,
        "project_id": session.project_id,
        "workspace_path": session.workspace_path,
        "title": session.title or session.id,
        "parent_session_id": session.parent_session_id,
        "forked_from_message_index": session.forked_from_message_index,
        "message_count": len(session.messages),
        "file_count": len(session.files),
        "artifact_count": len(session.artifacts),
        "latest_run_status": latest_run_status,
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


_REPLAY_ALLOWED_METADATA_KEYS = frozenset(
    {
        "phase",
        "ok",
        "exit_code",
        "timed_out",
        "cancelled",
        "profile_id",
        "language",
        "tool_name",
        "name",
        "path",
        "mime_type",
        "size_bytes",
        "sha256",
        "step_id",
        "steps",
        "approval_id",
        "status",
        "error_code",
        "retryable",
        "rejected",
    }
)
_REPLAY_REDACTED_CONTENT_TYPES = frozenset(
    {
        "execution_started",
        "execution_stdout",
        "execution_stderr",
        "tool_call_started",
        "tool_result",
    }
)
_REPLAY_INTERNAL_PHASES = frozenset({"runtime_started", "runtime_provenance"})


def _sanitize_replay_metadata(metadata: Any) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        return {}
    return {k: v for k, v in metadata.items() if k in _REPLAY_ALLOWED_METADATA_KEYS}


def _sanitize_replay_payload(event_type: str, payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"type": event_type}
    sanitized: dict[str, Any] = {
        "type": str(payload.get("type") or event_type),
        "metadata": _sanitize_replay_metadata(payload.get("metadata")),
    }
    for field in ("session_id", "run_id", "timestamp"):
        if field in payload and payload[field] is not None:
            sanitized[field] = payload[field]
    if "content" in payload and event_type not in _REPLAY_REDACTED_CONTENT_TYPES:
        sanitized["content"] = payload["content"]
    return sanitized


def _is_internal_replay_metadata(metadata: Any) -> bool:
    return isinstance(metadata, dict) and metadata.get("phase") in _REPLAY_INTERNAL_PHASES


def _replay_snapshot(session: ChatSession, storage: FusionStorage) -> dict[str, Any]:
    runs = storage.list_runs(session.id)
    run_events = [
        event for event in storage.list_events(session.id) if not _is_internal_replay_metadata(event.metadata)
    ]
    sanitized_events = [
        {
            "event_id": event.event_id,
            "run_id": event.run_id,
            "session_id": event.session_id,
            "sequence": event.sequence,
            "type": event.type,
            "payload": _sanitize_replay_payload(event.type, event.payload),
            "error_summary": event.error_summary,
            "metadata": _sanitize_replay_metadata(event.metadata),
            "created_at": event.created_at,
        }
        for event in run_events
    ]
    traces = [
        {"type": event["type"], "payload": event["payload"], "created_at": event["created_at"]}
        for event in sanitized_events
    ] or [
        {
            "type": trace.type,
            "payload": _sanitize_replay_payload(trace.type, trace.payload),
            "created_at": trace.created_at,
        }
        for trace in session.traces
        if not _is_internal_runtime_trace(trace)
        and not _is_internal_replay_metadata(trace.payload.get("metadata") if isinstance(trace.payload, dict) else None)
    ]
    approval = storage.get_plan_approval(session.id)
    sanitized_approval: dict[str, Any] = (
        {
            "approval_id": approval.approval_id,
            "status": approval.status,
            "summary": approval.summary,
            "steps": approval.steps,
            "created_at": approval.created_at,
            "updated_at": approval.updated_at,
            "decided_at": approval.decided_at,
        }
        if approval is not None
        else {"status": "idle"}
    )
    return {
        "session": {
            "id": session.id,
            "title": session.title or session.id,
            "message_count": len(session.messages),
            "created_at": session.created_at,
            "updated_at": session.updated_at,
        },
        "messages": [
            {"role": message.role, "content": message.content, "created_at": message.created_at}
            for message in session.messages
        ],
        "traces": traces,
        "plan": _plan_to_dict(session),
        "files": [
            {
                "id": file.id,
                "name": file.name,
                "path": file.path,
                "mime_type": file.mime_type,
                "size_bytes": file.size_bytes,
                "sha256": file.sha256,
                "created_at": file.created_at,
            }
            for file in session.files
        ],
        "artifacts": [
            {
                "id": artifact.id,
                "name": artifact.name,
                "path": artifact.path,
                "mime_type": artifact.mime_type,
                "size_bytes": artifact.size_bytes,
                "sha256": artifact.sha256,
                "created_at": artifact.created_at,
            }
            for artifact in session.artifacts
        ],
        "artifact_tree": _artifact_tree(session.artifacts),
        "runs": [
            {
                "id": run.id,
                "session_id": run.session_id,
                "status": run.status,
                "started_at": run.started_at,
                "ended_at": run.ended_at,
                "error_summary": run.error_summary,
            }
            for run in runs
        ],
        "run_events": sanitized_events,
        "plan_approval": sanitized_approval,
    }


def _is_internal_runtime_trace(trace: StoredTrace) -> bool:
    metadata = trace.payload.get("metadata") if isinstance(trace.payload, dict) else None
    return trace.type == "trace" and isinstance(metadata, dict) and metadata.get("phase") == "runtime_started"


def _is_lifecycle_noise_event(event: AgentEvent) -> bool:
    return (
        event.type == "trace" and isinstance(event.metadata, dict) and event.metadata.get("phase") == "runtime_started"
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
    return storage.has_cancellation_request(session_id, run_id)


def _has_valid_checkpoint(raw_json: str | None) -> bool:
    if not raw_json:
        return False
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError):
        return False
    return isinstance(parsed, dict) and bool(parsed)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _run_watchdog_interval_seconds(configured: float | None = None) -> float:
    if configured is not None:
        return float(configured)
    raw = os.environ.get("BIOMNI_RUN_WATCHDOG_INTERVAL_SECONDS", "").strip()
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            pass
    return 15.0


def _run_heartbeat_stale_seconds(configured: float | None = None) -> float:
    if configured is not None:
        return max(0.01, float(configured))
    raw = os.environ.get("BIOMNI_RUN_HEARTBEAT_STALE_SECONDS", "").strip()
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    return 90.0


def _is_restart_cancellation_request(storage: FusionStorage, session_id: str, run_id: str) -> bool:
    requests = [
        event.metadata
        for event in storage.list_events(session_id, run_id)
        if event.metadata.get("phase") == "cancellation_requested"
    ]
    return bool(requests and requests[-1].get("cancelled_by") in {"api_restart", "heartbeat_watchdog"})


def _format_sse(event: AgentEvent) -> str:
    return f"event: {event.type}\ndata: {json.dumps(event.to_dict(), ensure_ascii=False)}\n\n"


app = create_app()
