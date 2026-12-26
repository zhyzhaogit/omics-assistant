"""Workbench session collaboration routes: notes, fork/duplicate, feedback, follow-ups, and global search."""

from __future__ import annotations

import logging
import shutil
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response

from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _safe_artifact_file,
    _safe_workspace_write_file,
)
from services.fusion_api.app.follow_ups import build_follow_up_suggestions
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.main_models import (
    AuthenticatedUser,
    ChatSession,
    StoredFile,
    StoredMessage,
)
from services.fusion_api.app.schemas import (
    DuplicateSessionRequest,  # noqa: TC001
    ForkSessionRequest,  # noqa: TC001
    MessageFeedbackRequest,  # noqa: TC001
    SessionNoteUpdateRequest,  # noqa: TC001
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion")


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

    return storage.get_session_for_user(new_session_id, user, include_traces=False) or cloned


def build_session_tools_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    make_runtime_client: Callable[[], Any],
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workbench"])

    @router.get("/api/v1/sessions/{session_id}/notes")
    def get_session_note(session_id: str) -> dict[str, Any]:
        user = deps.current_user()
        note = storage.get_session_note_for_user(session_id, user)
        if note is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return note

    @router.put("/api/v1/sessions/{session_id}/notes")
    def put_session_note(session_id: str, payload: SessionNoteUpdateRequest) -> dict[str, Any]:
        user = deps.current_user()
        try:
            return storage.save_session_note_for_user(session_id, payload.content, user)
        except KeyError:
            raise HTTPException(status_code=404, detail="Session not found") from None

    @router.post("/api/v1/sessions/{session_id}/fork", status_code=201)
    def fork_session(session_id: str, payload: ForkSessionRequest) -> dict[str, Any]:
        user = deps.current_user()
        source = deps.get_session_or_404(storage, session_id)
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
            workspace_path_for_session=deps.workspace_path_for_session,
            make_runtime_client=make_runtime_client,
        )
        return cloned.to_dict()

    @router.post("/api/v1/sessions/{session_id}/duplicate", status_code=201)
    def duplicate_session(session_id: str, payload: DuplicateSessionRequest | None = None) -> dict[str, Any]:
        user = deps.current_user()
        source = deps.get_session_or_404(storage, session_id)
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
            workspace_path_for_session=deps.workspace_path_for_session,
            make_runtime_client=make_runtime_client,
        )
        return cloned.to_dict()

    @router.put("/api/v1/sessions/{session_id}/messages/{message_index}/feedback")
    def put_message_feedback(session_id: str, message_index: int, payload: MessageFeedbackRequest) -> dict[str, Any]:
        user = deps.current_user()
        session = deps.get_session_or_404(storage, session_id)
        if message_index < 0 or message_index >= len(session.messages):
            raise HTTPException(status_code=404, detail="Message not found")
        comment = payload.comment.strip() if payload.comment and payload.comment.strip() else None
        return storage.upsert_message_feedback_for_user(session_id, message_index, payload.rating, comment, user)

    @router.delete("/api/v1/sessions/{session_id}/messages/{message_index}/feedback", status_code=204)
    def delete_message_feedback(session_id: str, message_index: int) -> Response:
        user = deps.current_user()
        deps.get_session_meta_or_404(storage, session_id)
        storage.delete_message_feedback_for_user(session_id, message_index, user)
        return Response(status_code=204)

    @router.get("/api/v1/sessions/{session_id}/follow-ups")
    def get_session_follow_ups(session_id: str, lang: str = Query(default="zh")) -> dict[str, Any]:
        session = deps.get_session_or_404(storage, session_id)
        return {"follow_ups": build_follow_up_suggestions(storage, session, lang=lang)}

    @router.get("/api/v1/search")
    def global_search(
        q: str = Query(default="", max_length=200),
        scope: Literal["all", "task", "file", "project"] = Query(default="all"),
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, Any]:
        user = deps.current_user()
        results = storage.search_for_user(user, query=q, scope=scope, limit=limit)
        return {"query": q.strip(), "scope": scope, "results": results, "total": len(results)}

    return router
