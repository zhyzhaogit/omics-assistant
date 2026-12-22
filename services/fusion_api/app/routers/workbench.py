"""Step 2 workbench routes: notes, fork/duplicate, feedback, follow-ups, shared drive, search, prefs, skills."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse  # noqa: TC002

from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _is_safe_identifier,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _stored_file_preview,
)
from services.fusion_api.app.follow_ups import build_follow_up_suggestions
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.main_models import (
    AuthenticatedUser,
    ChatSession,
    StoredFile,
    StoredMessage,
)
from services.fusion_api.app.routers.files import _content_file_response, _sanitize_mime_type
from services.fusion_api.app.schemas import (
    BuiltinSkillToggleRequest,  # noqa: TC001
    CustomInstructionCreateRequest,  # noqa: TC001
    CustomInstructionUpdateRequest,  # noqa: TC001
    DuplicateSessionRequest,  # noqa: TC001
    ForkSessionRequest,  # noqa: TC001
    ImportProjectFileRequest,  # noqa: TC001
    MessageFeedbackRequest,  # noqa: TC001
    SaveProjectFileFromSessionRequest,  # noqa: TC001
    SessionNoteUpdateRequest,  # noqa: TC001
    UserPreferencesUpdateRequest,  # noqa: TC001
    UserSkillCreateRequest,  # noqa: TC001
    UserSkillUpdateRequest,  # noqa: TC001
)
from services.skill_catalog import _extract_skill_summary, audit_catalog, safe_file

if TYPE_CHECKING:
    from collections.abc import Callable

    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")
_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9]+")
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,78}[a-z0-9]?$")


def _normalize_skill_slug(raw_slug: str | None, fallback_name: str) -> str:
    candidate = (raw_slug or fallback_name).strip().lower()
    candidate = _SLUG_SANITIZE_RE.sub("-", candidate).strip("-")
    if not candidate:
        candidate = f"skill-{uuid4().hex[:8]}"
    candidate = candidate[:79].rstrip("-_")
    if not _SAFE_SLUG_RE.fullmatch(candidate):
        raise HTTPException(status_code=400, detail="Invalid skill slug")
    return candidate


def _validate_clean_filename(filename: str) -> str:
    clean = filename.strip()
    if not clean or clean in {".", ".."} or "/" in clean or "\\" in clean or "\x00" in clean:
        raise HTTPException(status_code=400, detail="Unsafe filename")
    return clean


def _know_how_dir() -> Path:
    configured = os.environ.get("BIOMNI_KNOW_HOW_DIR", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[4] / "biomni" / "know_how"


def _load_builtin_skills(overrides: dict[str, bool], *, include_content: bool = False) -> list[dict[str, Any]]:
    skill_dir = _know_how_dir()
    try:
        audit = audit_catalog(skill_dir)
    except (ValueError, OSError, UnicodeError):
        return []
    items: list[dict[str, Any]] = []
    for record in audit["documents"]:
        skill_id = str(record["id"])
        try:
            path = safe_file(skill_dir, record["path"])
            content = path.read_text(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue
        summary = _extract_skill_summary(skill_id, content)
        entry: dict[str, Any] = {
            "id": skill_id,
            "slug": skill_id,
            "name": summary["name"],
            "description": summary["description"],
            "category": "Built-in Know-How",
            "enabled": overrides.get(skill_id, True),
            "source": "builtin",
            "sha256": record.get("sha256", ""),
            "license": record.get("license"),
        }
        if include_content:
            entry["content"] = content
        items.append(entry)
    return items


def _project_shared_workspace(user: AuthenticatedUser, project_id: str) -> str:
    if not _is_safe_identifier(user.id) or not _is_safe_identifier(project_id):
        raise HTTPException(status_code=400, detail="Unsafe project scope identifier")
    return f"users/{user.id}/projects/{project_id}/shared"


def _project_file_content_url(project_id: str, file_id: str) -> str:
    return f"/api/v1/projects/{project_id}/files/{file_id}/content"


def _copy_file_safely(src: Path, dst: Path) -> int:
    if not src.is_file() or src.is_symlink():
        raise HTTPException(status_code=404, detail="Source file not found")
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp_path = dst.with_name(f".{dst.name}.tmp-{uuid4().hex}")
    try:
        shutil.copy2(src, temp_path)
        temp_path.replace(dst)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    return dst.stat().st_size


def _clone_session_record(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    source: ChatSession,
    user: AuthenticatedUser,
    title: str,
    messages: list[StoredMessage],
    copy_artifacts: bool,
    copy_notes: bool,
    parent_session_id: str | None,
    forked_from_message_index: int | None,
    workspace_path_for_session: Callable[..., str],
    make_runtime_client: Callable[[], Any],
) -> ChatSession:
    new_session_id = f"sess-{uuid4().hex}"
    workspace_path = workspace_path_for_session(
        user=user,
        project_id=source.project_id,
        session_id=new_session_id,
        requested_workspace_path=None,
    )
    _ensure_workspace_dir(artifact_workspace_root, workspace_path)
    try:
        make_runtime_client().create_session(workspace_path=workspace_path, session_id=new_session_id)
    except Exception:
        _logger.warning("Runtime create_session skipped/failed during clone for %s", new_session_id, exc_info=True)

    cloned = ChatSession(
        id=new_session_id,
        project_id=source.project_id,
        workspace_path=workspace_path,
        title=title,
        parent_session_id=parent_session_id,
        forked_from_message_index=forked_from_message_index,
        owner_user_id=user.id,
    )
    storage.save_session_for_user(cloned, user)

    for msg in messages:
        storage.add_message(
            new_session_id,
            StoredMessage(role=msg.role, content=msg.content, created_at=msg.created_at),
        )

    for file_item in source.files:
        try:
            src_path = _safe_artifact_file(artifact_workspace_root, source.workspace_path, file_item.path)
            if not src_path.is_file() or src_path.is_symlink():
                _logger.warning(
                    "Skipping missing/unsafe source file %s during clone of session %s",
                    file_item.path,
                    source.id,
                )
                continue
            dst_path = _safe_workspace_write_file(artifact_workspace_root, workspace_path, file_item.path)
            size = _copy_file_safely(src_path, dst_path)
            digest = compute_file_sha256(dst_path)
            storage.add_file_for_user(
                new_session_id,
                StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=file_item.name,
                    path=file_item.path,
                    mime_type=file_item.mime_type,
                    size_bytes=size,
                    sha256=digest,
                ),
                kind="file",
                user_scope=user,
            )
        except HTTPException:
            continue

    if copy_artifacts:
        for art in source.artifacts:
            try:
                src_path = _safe_artifact_file(artifact_workspace_root, source.workspace_path, art.path)
                if not src_path.is_file() or src_path.is_symlink():
                    continue
                dst_path = _safe_workspace_write_file(artifact_workspace_root, workspace_path, art.path)
                size = _copy_file_safely(src_path, dst_path)
                digest = compute_file_sha256(dst_path)
                storage.add_file_for_user(
                    new_session_id,
                    StoredFile(
                        id=f"artifact-{uuid4().hex}",
                        name=art.name,
                        path=art.path,
                        mime_type=art.mime_type,
                        size_bytes=size,
                        sha256=digest,
                    ),
                    kind="artifact",
                    user_scope=user,
                )
            except HTTPException:
                continue

    if copy_notes:
        note = storage.get_session_note_for_user(source.id, user)
        if note and note.get("content"):
            storage.save_session_note_for_user(new_session_id, str(note["content"]), user)

    return storage.get_session_for_user(new_session_id, user) or cloned


def build_workbench_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    upload_limit_bytes: int,
    make_runtime_client: Callable[[], Any],
    main_helpers: dict[str, Any],
) -> APIRouter:
    router = APIRouter(tags=["workbench"])
    _current_user = main_helpers["_current_user"]
    _get_session_or_404 = main_helpers["_get_session_or_404"]
    _get_session_meta_or_404 = main_helpers["_get_session_meta_or_404"]
    _workspace_path_for_session = main_helpers["_workspace_path_for_session"]
    _stream_request_body_to_file = main_helpers["_stream_request_body_to_file"]

    def _require_owned_project(project_id: str) -> AuthenticatedUser:
        user = _current_user()
        if storage.get_project_for_user(project_id, user) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return user

    # --- 1. Session Notes ---

    @router.get("/api/v1/sessions/{session_id}/notes")
    def get_session_note(session_id: str) -> dict[str, Any]:
        user = _current_user()
        note = storage.get_session_note_for_user(session_id, user)
        if note is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return note

    @router.put("/api/v1/sessions/{session_id}/notes")
    def put_session_note(session_id: str, payload: SessionNoteUpdateRequest) -> dict[str, Any]:
        user = _current_user()
        try:
            return storage.save_session_note_for_user(session_id, payload.content, user)
        except KeyError:
            raise HTTPException(status_code=404, detail="Session not found") from None

    # --- 2. Task Fork & Duplicate ---

    @router.post("/api/v1/sessions/{session_id}/fork", status_code=201)
    def fork_session(session_id: str, payload: ForkSessionRequest) -> dict[str, Any]:
        user = _current_user()
        source = _get_session_or_404(storage, session_id)
        if payload.message_index >= len(source.messages):
            raise HTTPException(status_code=400, detail="message_index out of range")
        base_title = source.title or source.id
        title = (payload.title.strip() if payload.title and payload.title.strip() else f"{base_title} (Fork)")[:200]
        cloned = _clone_session_record(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            source=source,
            user=user,
            title=title,
            messages=source.messages[: payload.message_index + 1],
            copy_artifacts=False,
            copy_notes=False,
            parent_session_id=source.id,
            forked_from_message_index=payload.message_index,
            workspace_path_for_session=_workspace_path_for_session,
            make_runtime_client=make_runtime_client,
        )
        return cloned.to_dict()

    @router.post("/api/v1/sessions/{session_id}/duplicate", status_code=201)
    def duplicate_session(session_id: str, payload: DuplicateSessionRequest | None = None) -> dict[str, Any]:
        user = _current_user()
        source = _get_session_or_404(storage, session_id)
        base_title = source.title or source.id
        requested_title = payload.title.strip() if payload and payload.title and payload.title.strip() else None
        title = (requested_title or f"{base_title} (Copy)")[:200]
        cloned = _clone_session_record(
            storage=storage,
            artifact_workspace_root=artifact_workspace_root,
            source=source,
            user=user,
            title=title,
            messages=list(source.messages),
            copy_artifacts=True,
            copy_notes=True,
            parent_session_id=source.id,
            forked_from_message_index=None,
            workspace_path_for_session=_workspace_path_for_session,
            make_runtime_client=make_runtime_client,
        )
        return cloned.to_dict()

    # --- 3. Message Feedback & Follow-ups ---

    @router.put("/api/v1/sessions/{session_id}/messages/{message_index}/feedback")
    def put_message_feedback(session_id: str, message_index: int, payload: MessageFeedbackRequest) -> dict[str, Any]:
        user = _current_user()
        session = _get_session_or_404(storage, session_id)
        if message_index < 0 or message_index >= len(session.messages):
            raise HTTPException(status_code=404, detail="Message not found")
        comment = payload.comment.strip() if payload.comment and payload.comment.strip() else None
        return storage.upsert_message_feedback_for_user(session_id, message_index, payload.rating, comment, user)

    @router.delete("/api/v1/sessions/{session_id}/messages/{message_index}/feedback", status_code=204)
    def delete_message_feedback(session_id: str, message_index: int) -> Response:
        user = _current_user()
        _get_session_meta_or_404(storage, session_id)
        storage.delete_message_feedback_for_user(session_id, message_index, user)
        return Response(status_code=204)

    @router.get("/api/v1/sessions/{session_id}/follow-ups")
    def get_session_follow_ups(session_id: str, lang: str = Query(default="zh")) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"follow_ups": build_follow_up_suggestions(storage, session, lang=lang)}

    # --- 4. Project-Scoped Shared Drive ---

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
        if dest.exists() and not overwrite:
            raise HTTPException(status_code=409, detail="File already exists in project drive")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and overwrite:
            temp_path = dest.with_name(f".{dest.name}.tmp-{uuid4().hex}")
            try:
                size_bytes = await _stream_request_body_to_file(request, temp_path, upload_limit_bytes)
                temp_path.replace(dest)
            except BaseException:
                temp_path.unlink(missing_ok=True)
                raise
        else:
            size_bytes = await _stream_request_body_to_file(request, dest, upload_limit_bytes)
        record = {
            "id": f"pfile-{uuid4().hex}",
            "project_id": project_id,
            "category": category,
            "name": clean_filename,
            "path": relative_path,
            "mime_type": _sanitize_mime_type(clean_filename, request.headers.get("content-type")),
            "size_bytes": size_bytes,
            "sha256": compute_file_sha256(dest),
            "source_session_id": None,
            "source_file_id": None,
            "source_kind": "upload",
        }
        return storage.save_project_file_for_user(record, user)

    @router.post("/api/v1/projects/{project_id}/files/save-from-session", status_code=201)
    def save_project_file_from_session(project_id: str, payload: SaveProjectFileFromSessionRequest) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        session = storage.get_session_for_user(payload.session_id, user)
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
        if dst_path.exists() and not payload.overwrite:
            raise HTTPException(status_code=409, detail="File already exists in project drive")
        size_bytes = _copy_file_safely(src_path, dst_path)
        record = {
            "id": f"pfile-{uuid4().hex}",
            "project_id": project_id,
            "category": category,
            "name": clean_name,
            "path": relative_path,
            "mime_type": _sanitize_mime_type(clean_name, item.mime_type),
            "size_bytes": size_bytes,
            "sha256": compute_file_sha256(dst_path),
            "source_session_id": session.id,
            "source_file_id": item.id,
            "source_kind": payload.source_kind,
        }
        return storage.save_project_file_for_user(record, user)

    @router.post("/api/v1/sessions/{session_id}/files/import-from-project", status_code=201)
    def import_project_file_to_session(session_id: str, payload: ImportProjectFileRequest) -> dict[str, Any]:
        user = _current_user()
        session = _get_session_or_404(storage, session_id)
        project_file = storage.get_project_file_for_user(session.project_id, payload.project_file_id, user)
        if project_file is None:
            raise HTTPException(status_code=404, detail="Project file not found")
        shared_ws = _project_shared_workspace(user, session.project_id)
        src_path = _safe_artifact_file(artifact_workspace_root, shared_ws, project_file["path"])
        clean_name = _validate_clean_filename(project_file["name"])
        relative_path = f"uploads/{clean_name}"
        dst_path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, relative_path)
        if dst_path.exists() and not payload.overwrite:
            raise HTTPException(status_code=409, detail="File already exists in session uploads")
        size_bytes = _copy_file_safely(src_path, dst_path)
        stored = StoredFile(
            id=f"file-{uuid4().hex}",
            name=clean_name,
            path=relative_path,
            mime_type=_sanitize_mime_type(clean_name, project_file["mime_type"]),
            size_bytes=size_bytes,
            sha256=compute_file_sha256(dst_path),
        )
        storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
        refreshed = _get_session_or_404(storage, session_id)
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
        removed = storage.delete_project_file_for_user(project_id, file_id, user)
        if removed is None:
            raise HTTPException(status_code=404, detail="Project file not found")
        shared_ws = _project_shared_workspace(user, project_id)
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

    # --- 5. Server-side Global Search ---

    @router.get("/api/v1/search")
    def global_search(
        q: str = Query(default="", max_length=200),
        scope: Literal["all", "task", "file", "project"] = Query(default="all"),
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        user = _current_user()
        results = storage.search_for_user(user, query=q, scope=scope, limit=limit)
        return {"query": q.strip(), "scope": scope, "results": results, "total": len(results)}

    # --- 6. User Preferences & Custom Instructions ---

    @router.get("/api/v1/preferences")
    def get_preferences() -> dict[str, Any]:
        user = _current_user()
        return {
            "preferences": storage.get_user_preferences(user),
            "instructions": storage.list_custom_instructions(user),
        }

    @router.put("/api/v1/preferences")
    def update_preferences(payload: UserPreferencesUpdateRequest) -> dict[str, Any]:
        user = _current_user()
        updates = payload.model_dump(exclude_none=True)
        return {"preferences": storage.save_user_preferences(user, updates)}

    @router.get("/api/v1/instructions")
    def list_instructions() -> dict[str, Any]:
        return {"instructions": storage.list_custom_instructions(_current_user())}

    @router.post("/api/v1/instructions", status_code=201)
    def create_instruction(payload: CustomInstructionCreateRequest) -> dict[str, Any]:
        title = payload.title.strip()
        content = payload.content.strip()
        if not title or not content:
            raise HTTPException(status_code=400, detail="Instruction title and content cannot be empty")
        return {
            "instruction": storage.create_custom_instruction(
                _current_user(), title=title, content=content, enabled=payload.enabled
            )
        }

    @router.patch("/api/v1/instructions/{instruction_id}")
    def update_instruction(instruction_id: str, payload: CustomInstructionUpdateRequest) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        if "title" in updates:
            updates["title"] = updates["title"].strip()
            if not updates["title"]:
                raise HTTPException(status_code=400, detail="Instruction title cannot be empty")
        if "content" in updates:
            updates["content"] = updates["content"].strip()
            if not updates["content"]:
                raise HTTPException(status_code=400, detail="Instruction content cannot be empty")
        updated = storage.update_custom_instruction(instruction_id, _current_user(), updates)
        if updated is None:
            raise HTTPException(status_code=404, detail="Instruction not found")
        return {"instruction": updated}

    @router.delete("/api/v1/instructions/{instruction_id}", status_code=204)
    def delete_instruction(instruction_id: str) -> Response:
        if not storage.delete_custom_instruction(instruction_id, _current_user()):
            raise HTTPException(status_code=404, detail="Instruction not found")
        return Response(status_code=204)

    # --- 7. Skills Hub CRUD & Built-in Overrides ---

    @router.get("/api/v1/skills")
    def list_skills() -> dict[str, Any]:
        user = _current_user()
        overrides = storage.get_user_skill_overrides(user)
        return {
            "builtin_skills": _load_builtin_skills(overrides, include_content=False),
            "user_skills": storage.list_user_skills(user),
        }

    @router.get("/api/v1/skills/builtin/{skill_id}")
    def get_builtin_skill(skill_id: str) -> dict[str, Any]:
        user = _current_user()
        overrides = storage.get_user_skill_overrides(user)
        item = next(
            (skill for skill in _load_builtin_skills(overrides, include_content=True) if skill["id"] == skill_id),
            None,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="Built-in skill not found")
        return {"skill": item}

    @router.patch("/api/v1/skills/builtin/{skill_id}")
    def toggle_builtin_skill(skill_id: str, payload: BuiltinSkillToggleRequest) -> dict[str, Any]:
        user = _current_user()
        overrides = storage.get_user_skill_overrides(user)
        builtin_ids = {skill["id"] for skill in _load_builtin_skills(overrides, include_content=False)}
        if skill_id not in builtin_ids:
            raise HTTPException(status_code=404, detail="Built-in skill not found")
        storage.set_user_skill_override(skill_id, payload.enabled, user)
        return {"id": skill_id, "enabled": payload.enabled}

    @router.post("/api/v1/skills", status_code=201)
    def create_skill(payload: UserSkillCreateRequest) -> dict[str, Any]:
        user = _current_user()
        name = payload.name.strip()
        content = payload.content.strip()
        if not name or not content:
            raise HTTPException(status_code=400, detail="Skill name and content cannot be empty")
        slug = _normalize_skill_slug(payload.slug, name)
        try:
            created = storage.create_user_skill(
                user,
                slug=slug,
                name=name,
                description=payload.description.strip(),
                category=payload.category.strip() or "Custom",
                content=content,
                enabled=payload.enabled,
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Skill slug already exists") from None
        return {"skill": created}

    @router.patch("/api/v1/skills/{skill_id}")
    def update_skill(skill_id: str, payload: UserSkillUpdateRequest) -> dict[str, Any]:
        user = _current_user()
        updates = payload.model_dump(exclude_none=True)
        if "name" in updates:
            updates["name"] = updates["name"].strip()
            if not updates["name"]:
                raise HTTPException(status_code=400, detail="Skill name cannot be empty")
        if "content" in updates:
            updates["content"] = updates["content"].strip()
            if not updates["content"]:
                raise HTTPException(status_code=400, detail="Skill content cannot be empty")
        if "slug" in updates:
            updates["slug"] = _normalize_skill_slug(updates["slug"], updates.get("name", "skill"))
        if "description" in updates:
            updates["description"] = updates["description"].strip()
        if "category" in updates:
            updates["category"] = updates["category"].strip() or "Custom"
        try:
            updated = storage.update_user_skill(skill_id, user, updates)
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Skill slug already exists") from None
        if updated is None:
            raise HTTPException(status_code=404, detail="Skill not found")
        return {"skill": updated}

    @router.delete("/api/v1/skills/{skill_id}", status_code=204)
    def delete_skill(skill_id: str) -> Response:
        if not storage.delete_user_skill(skill_id, _current_user()):
            raise HTTPException(status_code=404, detail="Skill not found")
        return Response(status_code=204)

    return router
