from __future__ import annotations

"""Project and prompt-template routes for Fusion API."""

import inspect
import json
import logging
import re
from typing import TYPE_CHECKING, Any, Literal
from urllib.error import HTTPError, URLError
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from omics_assistant.agent.executor_client import tenant_uid_for_user
from omics_assistant.agent.failure_tracker import sanitize_failure_message
from services.fusion_api.app.artifact_helpers import _is_safe_identifier
from services.fusion_api.app.main_models import AuthenticatedUser, ChatSession, ProjectRecord
from services.fusion_api.app.schemas import ProjectPackageInstallRequest  # noqa: TC001

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")
_URL_RE = re.compile(r"https?://[^\s'\",)>]+")


class CreateProjectRequest(BaseModel):
    project_id: str | None = None
    title: str = Field(min_length=1)
    description: str | None = None


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    description: str | None = None


class CreateTemplateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    prompt: str = Field(min_length=1)
    category: str | None = None


def _sanitize_executor_error_message(message: str, base_url: str | None) -> str:
    cleaned = message
    if base_url:
        cleaned = cleaned.replace(base_url.rstrip("/"), "[redacted-url]")
        cleaned = cleaned.replace(base_url, "[redacted-url]")
    cleaned = _URL_RE.sub("[redacted-url]", cleaned)
    cleaned = sanitize_failure_message(cleaned).strip()
    return cleaned[:400]


def _extract_http_error_detail(exc: HTTPError, base_url: str | None) -> str | None:
    try:
        raw = exc.read()
    except Exception:
        return None
    finally:
        try:
            exc.close()
        except Exception:
            pass
    if not raw:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None
    if isinstance(parsed, dict):
        detail = parsed.get("detail")
        if isinstance(detail, str) and detail.strip():
            return _sanitize_executor_error_message(detail, base_url)
        error = parsed.get("error")
        if isinstance(error, str) and error.strip():
            return _sanitize_executor_error_message(error, base_url)
        if isinstance(error, dict) and isinstance(error.get("message"), str) and error["message"].strip():
            return _sanitize_executor_error_message(error["message"], base_url)
    return None


def _translate_executor_error(exc: Exception, *, base_url: str | None = None) -> HTTPException:
    if isinstance(exc, HTTPError):
        status = int(exc.code)
        detail = _extract_http_error_detail(exc, base_url)
        if status == 409:
            return HTTPException(status_code=409, detail=detail or "Environment operation already in progress.")
        if status == 422:
            return HTTPException(status_code=422, detail=detail or "Invalid package request.")
        if status == 507:
            return HTTPException(status_code=507, detail=detail or "Project environment disk quota exceeded.")
        if status == 503:
            return HTTPException(status_code=503, detail="Package executor service is unavailable.")
        return HTTPException(status_code=502, detail="Package executor request failed.")
    if isinstance(exc, (URLError, TimeoutError, OSError)):
        return HTTPException(status_code=503, detail="Package executor service is unavailable.")
    _logger.exception("Unexpected executor package operation failure")
    return HTTPException(status_code=502, detail="Package executor request failed.")


def _optional_tenant_uid_kwargs(fn: Any, user_id: str | None) -> dict[str, int]:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    if "tenant_uid" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return {"tenant_uid": tenant_uid_for_user(user_id)}
    return {}


def build_projects_router(
    *,
    storage: FusionStorage,
    current_user: Callable[[], AuthenticatedUser],
    project_for_display: Callable[[ProjectRecord], dict[str, Any]],
    session_summary: Callable[[ChatSession], dict[str, Any]],
    executor_client_factory: Callable[[], Any] | None = None,
) -> APIRouter:
    router = APIRouter()

    def _get_executor_client() -> Any:
        if executor_client_factory is None:
            raise HTTPException(
                status_code=503,
                detail="Package management is unavailable: executor is not configured.",
            )
        client = executor_client_factory()
        if client is None:
            raise HTTPException(
                status_code=503,
                detail="Package management is unavailable: executor is not configured.",
            )
        return client

    def _require_owned_project(project_id: str) -> None:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if not _is_safe_identifier(project_id):
            raise HTTPException(status_code=400, detail="Unsafe project id")

    @router.get("/api/v1/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": [project_for_display(p) for p in storage.list_projects_for_user(current_user())]}

    @router.post("/api/v1/projects", status_code=201)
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
            owner_user_id=current_user().id,
        )
        storage.save_project(project)
        return project.to_dict()

    @router.patch("/api/v1/projects/{project_id}")
    def update_project(project_id: str, request: UpdateProjectRequest) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        project = storage.update_project(project_id, title=request.title, description=request.description)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.to_dict()

    @router.delete("/api/v1/projects/{project_id}", status_code=204)
    def archive_project(project_id: str) -> Response:
        if project_id == storage.ensure_default_project(current_user()).id:
            raise HTTPException(status_code=400, detail="Default project cannot be archived")
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if not storage.archive_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return Response(status_code=204)

    @router.get("/api/v1/projects/{project_id}/tasks")
    def list_project_tasks(project_id: str) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return {
            "tasks": [
                session_summary(session)
                for session in storage.list_sessions_for_user(current_user(), project_id=project_id)
            ]
        }

    @router.get("/api/v1/projects/{project_id}/packages")
    def list_project_packages(project_id: str) -> dict[str, Any]:
        _require_owned_project(project_id)
        client = _get_executor_client()
        base_url = getattr(client, "base_url", None)
        try:
            return client.list_project_packages(project_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise _translate_executor_error(exc, base_url=base_url if isinstance(base_url, str) else None) from exc

    @router.post("/api/v1/projects/{project_id}/packages")
    def install_project_packages(project_id: str, request: ProjectPackageInstallRequest) -> dict[str, Any]:
        _require_owned_project(project_id)
        client = _get_executor_client()
        base_url = getattr(client, "base_url", None)
        try:
            return client.install_project_packages(
                project_id,
                ecosystem=request.ecosystem,
                packages=request.packages,
                source=request.source,
                timeout_seconds=request.timeout_seconds,
                **_optional_tenant_uid_kwargs(client.install_project_packages, current_user().id),
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise _translate_executor_error(exc, base_url=base_url if isinstance(base_url, str) else None) from exc

    @router.post(
        "/api/v1/projects/{project_id}/packages/stream",
        responses={200: {"content": {"text/event-stream": {}}}},
    )
    def stream_install_project_packages(project_id: str, request: ProjectPackageInstallRequest) -> StreamingResponse:
        _require_owned_project(project_id)
        client = _get_executor_client()
        base_url = getattr(client, "base_url", None)
        safe_base_url = base_url if isinstance(base_url, str) else None
        stream_fn = getattr(client, "stream_install_project_packages", None)
        if not callable(stream_fn):
            raise HTTPException(
                status_code=503,
                detail="Streaming package installation is unavailable.",
            )
        try:
            event_iter = iter(
                stream_fn(
                    project_id,
                    ecosystem=request.ecosystem,
                    packages=request.packages,
                    source=request.source,
                    timeout_seconds=request.timeout_seconds,
                    **_optional_tenant_uid_kwargs(stream_fn, current_user().id),
                )
            )
            first_event = next(event_iter, None)
        except HTTPException:
            raise
        except Exception as exc:
            raise _translate_executor_error(exc, base_url=safe_base_url) from exc

        def _serialize_event(raw: Any) -> str:
            if isinstance(raw, dict):
                event_type = str(raw.get("type") or "install_stdout")
                content = raw.get("content")
                metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
            else:
                event_type = str(getattr(raw, "type", "") or "install_stdout")
                content = getattr(raw, "content", None)
                raw_meta = getattr(raw, "metadata", None)
                metadata = dict(raw_meta) if isinstance(raw_meta, dict) else {}
            payload: dict[str, Any] = {"type": event_type}
            if content is not None:
                text = str(content)
                if event_type == "error":
                    text = _sanitize_executor_error_message(text, safe_base_url)
                payload["content"] = text
            if metadata:
                payload["metadata"] = metadata
            return f"event: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        def _generate() -> Iterator[str]:
            if first_event is not None:
                yield _serialize_event(first_event)
            try:
                for raw in event_iter:
                    yield _serialize_event(raw)
            except Exception as exc:
                translated = _translate_executor_error(exc, base_url=safe_base_url)
                yield _serialize_event(
                    {
                        "type": "error",
                        "content": str(translated.detail),
                        "metadata": {"error_code": "install_stream_failed", "http_status": translated.status_code},
                    }
                )

        return StreamingResponse(
            _generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.delete("/api/v1/projects/{project_id}/packages")
    def reset_project_packages(
        project_id: str,
        ecosystem: Literal["all", "python", "r"] = Query(default="all"),
    ) -> dict[str, Any]:
        _require_owned_project(project_id)
        client = _get_executor_client()
        base_url = getattr(client, "base_url", None)
        try:
            return client.reset_project_packages(project_id, ecosystem=ecosystem)
        except HTTPException:
            raise
        except Exception as exc:
            raise _translate_executor_error(exc, base_url=base_url if isinstance(base_url, str) else None) from exc

    @router.get("/api/v1/templates")
    def list_templates() -> dict[str, Any]:
        return {"templates": storage.list_templates(owner_user_id=current_user().id)}

    @router.post("/api/v1/templates", status_code=201)
    def create_template(request: CreateTemplateRequest) -> dict[str, Any]:
        template_id = f"tpl-{uuid4().hex[:12]}"
        storage.save_template(
            template_id=template_id,
            owner_user_id=current_user().id,
            title=request.title,
            description=request.description,
            prompt=request.prompt,
            category=request.category,
        )
        return {"id": template_id, "title": request.title}

    @router.delete("/api/v1/templates/{template_id}", status_code=204)
    def delete_template(template_id: str) -> Response:
        if not storage.delete_template(template_id, current_user().id):
            raise HTTPException(status_code=404, detail="Template not found")
        return Response(status_code=204)

    return router
