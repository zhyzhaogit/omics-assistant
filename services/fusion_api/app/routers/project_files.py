"""Workbench project-scoped shared drive routes."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse  # noqa: TC002

from services.fusion_api.app.artifact_helpers import (
    _is_safe_identifier,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _stored_file_preview,
)
from services.fusion_api.app.file_publication import copy_to_stage, publication_lock, publish_file, staged_file
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.main_models import AuthenticatedUser, StoredFile
from services.fusion_api.app.routers.files import _content_file_response, _sanitize_mime_type
from services.fusion_api.app.schemas import (
    ImportProjectFileRequest,  # noqa: TC001
    SaveProjectFileFromSessionRequest,  # noqa: TC001
)

if TYPE_CHECKING:
    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")


def _validate_clean_filename(filename: str) -> str:
    clean = filename.strip()
    if not clean or clean in {".", ".."} or "/" in clean or "\\" in clean or "\x00" in clean:
        raise HTTPException(status_code=400, detail="Unsafe filename")
    return clean


def _project_shared_workspace(user: AuthenticatedUser, project_id: str) -> str:
    if not _is_safe_identifier(user.id) or not _is_safe_identifier(project_id):
        raise HTTPException(status_code=400, detail="Unsafe project scope identifier")
    return f"users/{user.id}/projects/{project_id}/shared"


def _project_file_content_url(project_id: str, file_id: str) -> str:
    return f"/api/v1/projects/{project_id}/files/{file_id}/content"


def build_project_files_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    upload_limit_bytes: int,
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workbench"])

    def _require_owned_project(project_id: str) -> AuthenticatedUser:
        user = deps.current_user()
        if storage.get_project_for_user(project_id, user) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return user

    @router.get("/api/v1/projects/{project_id}/files")
    def list_project_files(
        project_id: str,
        category: Literal["uploads", "results"] | None = Query(default=None),
    ) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        files = storage.list_project_files_for_user(project_id, user, category=category)
        return {"files": files}

    @router.post("/api/v1/projects/{project_id}/files/upload", status_code=201)
    async def upload_project_file(
        project_id: str,
        request: Request,
        filename: str,
        category: Literal["uploads", "results"] = Query(default="uploads"),
        overwrite: bool = Query(default=False),
    ) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        clean_filename = _validate_clean_filename(filename)
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > upload_limit_bytes:
                    raise HTTPException(status_code=413, detail="Upload exceeds size limit")
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid content length") from None
        shared_ws = _project_shared_workspace(user, project_id)
        relative_path = f"{category}/{clean_filename}"
        dest = _safe_workspace_write_file(artifact_workspace_root, shared_ws, relative_path)
        with staged_file(dest, overwrite=overwrite) as staged:
            size_bytes, digest = await deps.stream_request_body_to_file(request, staged, upload_limit_bytes)
            record = {
                "id": f"pfile-{uuid4().hex}",
                "project_id": project_id,
                "category": category,
                "name": clean_filename,
                "path": relative_path,
                "mime_type": _sanitize_mime_type(clean_filename, request.headers.get("content-type")),
                "size_bytes": size_bytes,
                "sha256": digest,
                "source_session_id": None,
                "source_file_id": None,
                "source_kind": "upload",
            }
            with publish_file(staged, dest, overwrite=overwrite):
                return storage.save_project_file_for_user(record, user)

    @router.post("/api/v1/projects/{project_id}/files/save-from-session", status_code=201)
    def save_project_file_from_session(project_id: str, payload: SaveProjectFileFromSessionRequest) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        session = storage.get_session_for_user(payload.session_id, user, include_traces=False)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        pool = session.files if payload.source_kind == "file" else session.artifacts
        item = next((entry for entry in pool if entry.id == payload.item_id), None)
        if item is None:
            raise HTTPException(status_code=404, detail="Source item not found")
        category = payload.category or ("uploads" if payload.source_kind == "file" else "results")
        clean_name = _validate_clean_filename(Path(item.name).name)
        src_path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, item.path)
        shared_ws = _project_shared_workspace(user, project_id)
        relative_path = f"{category}/{clean_name}"
        dst_path = _safe_workspace_write_file(artifact_workspace_root, shared_ws, relative_path)
        with staged_file(dst_path, overwrite=payload.overwrite) as staged:
            size_bytes = copy_to_stage(src_path, staged)
            digest = compute_file_sha256(staged)
            if not digest or (item.sha256 and digest != item.sha256):
                raise HTTPException(status_code=409, detail="Source file changed during copy")
            record = {
                "id": f"pfile-{uuid4().hex}",
                "project_id": project_id,
                "category": category,
                "name": clean_name,
                "path": relative_path,
                "mime_type": _sanitize_mime_type(clean_name, item.mime_type),
                "size_bytes": size_bytes,
                "sha256": digest,
                "source_session_id": session.id,
                "source_file_id": item.id,
                "source_kind": payload.source_kind,
            }
            with publish_file(staged, dst_path, overwrite=payload.overwrite):
                return storage.save_project_file_for_user(record, user)

    @router.post("/api/v1/sessions/{session_id}/files/import-from-project", status_code=201)
    def import_project_file_to_session(session_id: str, payload: ImportProjectFileRequest) -> dict[str, Any]:
        user = deps.current_user()
        session = deps.get_session_or_404(storage, session_id)
        project_file = storage.get_project_file_for_user(session.project_id, payload.project_file_id, user)
        if project_file is None:
            raise HTTPException(status_code=404, detail="Project file not found")
        shared_ws = _project_shared_workspace(user, session.project_id)
        src_path = _safe_artifact_file(artifact_workspace_root, shared_ws, project_file["path"])
        clean_name = _validate_clean_filename(project_file["name"])
        relative_path = f"uploads/{clean_name}"
        dst_path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, relative_path)
        with staged_file(dst_path, overwrite=payload.overwrite) as staged:
            size_bytes = copy_to_stage(src_path, staged)
            stored = StoredFile(
                id=f"file-{uuid4().hex}",
                name=clean_name,
                path=relative_path,
                mime_type=_sanitize_mime_type(clean_name, project_file["mime_type"]),
                size_bytes=size_bytes,
                sha256=compute_file_sha256(staged),
            )
            if not stored.sha256 or (project_file["sha256"] and stored.sha256 != project_file["sha256"]):
                raise HTTPException(status_code=409, detail="Project file changed during import")
            with publish_file(staged, dst_path, overwrite=payload.overwrite):
                storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
        refreshed = deps.get_session_or_404(storage, session_id)
        persisted = next((f for f in refreshed.files if f.path == relative_path), stored)
        return persisted.to_dict()

    @router.get("/api/v1/projects/{project_id}/files/{file_id}/preview")
    def preview_project_file(project_id: str, file_id: str) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        record = storage.get_project_file_for_user(project_id, file_id, user)
        if record is None:
            raise HTTPException(status_code=404, detail="Project file not found")
        shared_ws = _project_shared_workspace(user, project_id)
        path = _safe_artifact_file(artifact_workspace_root, shared_ws, record["path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Project file not found")
        stored = StoredFile(
            id=record["id"],
            name=record["name"],
            path=record["path"],
            mime_type=record["mime_type"],
            size_bytes=int(record["size_bytes"]),
            sha256=record["sha256"],
            created_at=record["created_at"],
            owner_user_id=user.id,
        )
        return _stored_file_preview(stored, path, content_url=_project_file_content_url(project_id, file_id))

    @router.get("/api/v1/projects/{project_id}/files/{file_id}/content")
    def get_project_file_content(project_id: str, file_id: str, inline: bool = False) -> FileResponse:
        user = _require_owned_project(project_id)
        record = storage.get_project_file_for_user(project_id, file_id, user)
        if record is None:
            raise HTTPException(status_code=404, detail="Project file not found")
        shared_ws = _project_shared_workspace(user, project_id)
        path = _safe_artifact_file(artifact_workspace_root, shared_ws, record["path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Project file not found")
        return _content_file_response(
            path,
            filename=record["name"],
            mime_type=record["mime_type"],
            inline=inline,
        )

    @router.delete("/api/v1/projects/{project_id}/files/{file_id}", status_code=204)
    def delete_project_file(project_id: str, file_id: str) -> Response:
        user = _require_owned_project(project_id)
        shared_ws = _project_shared_workspace(user, project_id)
        with publication_lock:
            removed = storage.delete_project_file_for_user(project_id, file_id, user)
            if removed is None:
                raise HTTPException(status_code=404, detail="Project file not found")
            try:
                path = _safe_workspace_write_file(artifact_workspace_root, shared_ws, removed["path"])
                if path.is_file():
                    path.unlink()
            except (HTTPException, OSError):
                _logger.warning(
                    "Failed to unlink deleted project file %s (%s)",
                    file_id,
                    removed["path"],
                    exc_info=True,
                )
        return Response(status_code=204)

    return router
