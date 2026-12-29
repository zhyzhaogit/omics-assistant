"""Workbench session collaboration routes: notes, fork/duplicate, feedback, follow-ups, and global search."""

from __future__ import annotations

import logging
import shutil
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Response

from services.fusion_api.app.artifact_helpers import (
    _is_safe_relative_path,
    _safe_artifact_file,
    _safe_workspace_write_file,
)
from services.fusion_api.app.file_publication import copy_to_stage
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
    cloned = ChatSession(
        id=new_session_id,
        project_id=source.project_id,
        workspace_path=workspace_path,
        title=title,
        parent_session_id=parent_session_id,
        forked_from_message_index=forked_from_message_index,
        owner_user_id=user.id,
    )
    cloned.messages = [StoredMessage(role=m.role, content=m.content, created_at=m.created_at) for m in messages]
    note = storage.get_session_note_for_user(source.id, user) if copy_notes else None
    workspace = _safe_workspace_write_file(artifact_workspace_root, None, workspace_path)
    try:
        workspace.mkdir(parents=True, mode=0o750)
    except FileExistsError:
        raise HTTPException(status_code=409, detail="Session workspace already exists") from None

    # Only this request owns the new directory. Publish the session after all copies succeed.
    try:
        groups = [("file", source.files, cloned.files)]
        if copy_artifacts:
            groups.append(("artifact", source.artifacts, cloned.artifacts))
        for kind, items, copies in groups:
            for item in items:
                if not _is_safe_relative_path(item.path):
                    raise HTTPException(status_code=400, detail="Unsafe artifact path")
                src = _safe_artifact_file(artifact_workspace_root, source.workspace_path, item.path)
                if not src.is_file():
                    _logger.warning("Skipping missing source file %s during clone of %s", item.path, source.id)
                    continue
                dst = workspace / item.path
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    size = copy_to_stage(src, dst)
                except FileExistsError:
                    raise HTTPException(status_code=409, detail="Conflicting paths in session") from None
                except (FileNotFoundError, HTTPException) as exc:
                    if isinstance(exc, HTTPException) and exc.status_code != 404:
                        raise
                    raise HTTPException(status_code=409, detail="Source file missing during clone") from None
                digest = compute_file_sha256(dst)
                if not digest or (item.sha256 and item.sha256 != digest):
                    raise HTTPException(status_code=409, detail="Source file changed during clone")
                copies.append(
                    StoredFile(
                        id=f"{kind}-{uuid4().hex}",
                        name=item.name,
                        path=item.path,
                        mime_type=item.mime_type,
                        size_bytes=size,
                        sha256=digest,
                    )
                )
        storage.save_cloned_session(cloned, note.get("content") if note else None)
    except BaseException:
        try:
            shutil.rmtree(workspace)
        except OSError:
            _logger.exception("Failed to remove workspace for failed clone %s", new_session_id)
        raise

    try:
        make_runtime_client().create_session(workspace_path=workspace_path, session_id=new_session_id)
    except Exception:
        _logger.warning("Runtime create_session skipped/failed during clone for %s", new_session_id, exc_info=True)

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
