"""Session uploaded files and verified artifacts routes (/api/v1)."""

import hashlib
import mimetypes
import re
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from services.fusion_api.app.artifact_helpers import (
    _artifact_tree,
    _file_content_url,
    _preview_kind,
    _query_tabular_slice,
)
from services.fusion_api.app.artifact_policy import is_core_dump
from services.fusion_api.app.file_publication import (
    check_destination_mutable,
    check_registration_mutable,
    check_session_identity,
    publication_lock,
    publish_file,
    publish_session_file,
    remove_file,
    staged_file,
    validate_input_path,
)
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.input_protection import discard_input_copy, publish_registration
from services.fusion_api.app.main_models import (
    RunRecord,
    StoredFile,
)
from services.fusion_api.app.replay_render import _render_replay_html as _render_replay_html
from services.fusion_api.app.storage import FusionStorage

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")

from services.fusion_api.app.deps import FusionAppDeps
from services.fusion_api.app.example_datasets import resolve_example_dataset
from services.fusion_api.app.schemas import (
    FileMetadataRequest,
    LoadExampleRequest,
)

_SAFE_INLINE_MIME_TYPES = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "image/bmp",
        "text/plain",
    }
)
_DANGEROUS_INLINE_EXTENSIONS = frozenset({".svg", ".svgz", ".xml", ".xhtml", ".html", ".htm", ".mhtml", ".js", ".mjs"})
_PDF_INLINE_CSP = "frame-ancestors 'self'"
_ISOLATED_FILE_CSP = "default-src 'none'; sandbox; frame-ancestors 'self'"


def _sanitize_mime_type(filename: str, client_mime: str | None) -> str:
    normalized = (client_mime or "").split(";", 1)[0].strip().lower()
    guessed = (mimetypes.guess_type(filename)[0] or "").lower()
    ext = Path(filename).suffix.lower()
    if ext in _DANGEROUS_INLINE_EXTENSIONS:
        return guessed or "application/octet-stream"
    if not normalized or normalized == "application/octet-stream":
        return guessed or "application/octet-stream"
    return normalized


@lru_cache(maxsize=256)
def _verified_digest(path: Path, device: int, inode: int, size: int, modified: int, changed: int) -> str:
    """Avoid rehashing a large table for every page. Recheck on any file change."""
    return compute_file_sha256(path)


def _check_stored_content(path: Path, digest: str, label: str) -> None:
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"{label} not found")
    if digest:
        info = path.stat()
        if digest != _verified_digest(path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns):
            raise HTTPException(status_code=409, detail=f"{label} failed integrity verification.")


def _content_file_response(path: Path, *, filename: str, mime_type: str, inline: bool) -> FileResponse:
    resolved_mime = _sanitize_mime_type(filename, mime_type)
    lower_mime = resolved_mime.lower()
    ext = Path(filename).suffix.lower()
    allow_inline = inline and ext not in _DANGEROUS_INLINE_EXTENSIONS and lower_mime in _SAFE_INLINE_MIME_TYPES
    csp = _PDF_INLINE_CSP if (allow_inline and lower_mime == "application/pdf") else _ISOLATED_FILE_CSP
    return FileResponse(
        path,
        media_type=resolved_mime,
        filename=filename,
        content_disposition_type="inline" if allow_inline else "attachment",
        headers={
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": csp,
        },
    )


def build_files_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    upload_limit_bytes: int,
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["files"])
    _current_user = deps.current_user
    _get_session_or_404 = deps.get_session_or_404
    _get_file_or_404 = deps.get_file_or_404
    _get_artifact_or_404 = deps.get_artifact_or_404
    _ensure_workspace_dir = deps.ensure_workspace_dir
    _is_safe_relative_path = deps.is_safe_relative_path
    _safe_workspace_write_file = deps.safe_workspace_write_file
    _safe_artifact_file = deps.safe_artifact_file
    _stored_file_preview = deps.stored_file_preview
    _artifact_preview = deps.artifact_preview
    _stream_request_body_to_file = deps.stream_request_body_to_file

    @router.post("/api/v1/sessions/{session_id}/files")
    def register_file(session_id: str, request: FileMetadataRequest) -> dict[str, Any]:
        with publication_lock:
            session = _get_session_or_404(storage, session_id)
            if not _is_safe_relative_path(request.path):
                raise HTTPException(status_code=400, detail="Unsafe path")
            check_registration_mutable(storage, session_id, request.path)
            path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, request.path)
            if path.is_file() and path.stat().st_size != request.size_bytes:
                raise HTTPException(status_code=409, detail="File size does not match the workspace file.")
            existing = next((item for item in session.files if item.path == request.path), None)
            stored = StoredFile(
                id=existing.id if existing else f"file-{uuid4().hex}",
                name=request.name,
                path=request.path,
                mime_type=_sanitize_mime_type(request.name, request.mime_type),
                size_bytes=request.size_bytes,
                sha256=existing.sha256 if existing else "",
            )
            if existing and existing.size_bytes == stored.size_bytes:
                # The same registration may now have bytes for the first time.
                stored.created_at = existing.created_at
        workspace = (artifact_workspace_root / (session.workspace_path or session.id)).resolve()
        with publish_registration(storage, session, stored, path, workspace, metadata_only=True):
            check_destination_mutable(storage, artifact_workspace_root, path, session_id, metadata_only=True)
            storage.add_file_for_user(session_id, stored, kind="file", user_scope=_current_user())
        return stored.to_dict()

    @router.post("/api/v1/sessions/{session_id}/files/upload", status_code=201)
    async def upload_file(session_id: str, request: Request, filename: str, overwrite: bool = False) -> dict[str, Any]:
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
        with staged_file(path, overwrite=overwrite) as staged:
            size_bytes, digest = await _stream_request_body_to_file(request, staged, upload_limit_bytes)
            stored = StoredFile(
                id=f"file-{uuid4().hex}",
                name=clean_filename,
                path=relative_path,
                mime_type=_sanitize_mime_type(clean_filename, request.headers.get("content-type")),
                size_bytes=size_bytes,
                sha256=digest,
            )
            persisted = await run_in_threadpool(
                publish_session_file,
                storage,
                artifact_workspace_root,
                session,
                _current_user(),
                stored,
                staged,
                path,
                overwrite=overwrite,
            )
        return persisted.to_dict()

    @router.post("/api/v1/sessions/{session_id}/load-example")
    def load_example_dataset(
        session_id: str,
        request: LoadExampleRequest | None = None,
    ) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        example_id = (request.example_id if request is not None else "rna_seq_mini").strip()
        resolved = resolve_example_dataset(example_id)
        if resolved is None:
            raise HTTPException(status_code=404, detail="Example dataset not found")
        spec, dataset_files = resolved
        current_user = _current_user()
        targets = []
        registrations = []
        with publication_lock, ExitStack() as batch:
            current = _get_session_or_404(storage, session_id)
            check_session_identity(session, current)
            existing_by_path = {f.path: f for f in current.files}
            for item in dataset_files:
                relative_path = f"uploads/{item.name}"
                targets.append(relative_path)
                dest = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, relative_path)
                digest = hashlib.sha256(item.content).hexdigest()
                existing = existing_by_path.get(relative_path)
                if dest.exists():
                    if compute_file_sha256(dest) != digest:
                        raise HTTPException(status_code=409, detail="Example filename conflicts with an existing file")
                    if existing is not None and existing.sha256 == digest:
                        continue
                    check_destination_mutable(storage, artifact_workspace_root, dest, session_id)
                else:
                    validate_input_path(relative_path)
                    staged = batch.enter_context(staged_file(dest))
                    staged.write_bytes(item.content)
                    batch.enter_context(
                        publish_file(storage, artifact_workspace_root, staged, dest, session_id=session_id)
                    )
                registrations.append(
                    StoredFile(
                        id=existing.id if existing is not None else f"file-{uuid4().hex}",
                        name=item.name,
                        path=relative_path,
                        mime_type=item.mime_type,
                        size_bytes=len(item.content),
                        sha256=digest,
                    )
                )
                workspace = (artifact_workspace_root / (session.workspace_path or session.id)).resolve()
                batch.enter_context(publish_registration(storage, session, registrations[-1], dest, workspace))
            storage.add_files_for_user(session_id, registrations, current_user)
            batch.close()  # Commit the file replacements before reading the receipt.

            refreshed = _get_session_or_404(storage, session_id)
            by_path = {f.path: f.to_dict() for f in refreshed.files}
        return {
            "example_id": spec.example_id,
            "files": [by_path[rel_path] for rel_path in targets],
            "suggested_prompt": spec.suggested_prompt,
        }

    @router.get("/api/v1/sessions/{session_id}/files")
    def list_files(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"files": [file.to_dict() for file in session.files]}

    @router.get("/api/v1/sessions/{session_id}/files/{file_id}/preview")
    def get_file_preview(session_id: str, file_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        stored_file = _get_file_or_404(session, file_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, stored_file.path)
        _check_stored_content(path, stored_file.sha256, "Uploaded file")
        return _stored_file_preview(
            stored_file,
            path,
            content_url=_file_content_url(session_id, stored_file.id),
        )

    @router.get("/api/v1/sessions/{session_id}/files/{file_id}/table")
    def get_file_table_slice(
        session_id: str,
        file_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=200, ge=1, le=1000),
        sort_by: str = Query(default="", max_length=200),
        sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
        q: str = Query(default="", max_length=200),
    ) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        stored_file = _get_file_or_404(session, file_id)
        if _preview_kind(stored_file) != "table":
            raise HTTPException(status_code=422, detail="File is not a tabular CSV/TSV dataset")
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, stored_file.path)
        _check_stored_content(path, stored_file.sha256, "Uploaded file")
        delimiter = "\t" if stored_file.path.lower().endswith(".tsv") else ","
        try:
            return _query_tabular_slice(
                stored_file.name,
                path,
                delimiter=delimiter,
                offset=offset,
                limit=limit,
                sort_by=sort_by,
                sort_dir=sort_dir,
                q=q,
            )
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc

    @router.get("/api/v1/sessions/{session_id}/files/{file_id}/content")
    def get_file_content(session_id: str, file_id: str, inline: bool = False) -> FileResponse:
        session = _get_session_or_404(storage, session_id)
        stored_file = _get_file_or_404(session, file_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, stored_file.path)
        _check_stored_content(path, stored_file.sha256, "Uploaded file")
        return _content_file_response(
            path,
            filename=stored_file.name,
            mime_type=stored_file.mime_type,
            inline=inline,
        )

    @router.delete("/api/v1/sessions/{session_id}/files/{file_id}", status_code=204)
    def delete_file(session_id: str, file_id: str) -> Response:
        with publication_lock:
            session = _get_session_or_404(storage, session_id)
            item = _get_file_or_404(session, file_id)
            if not _is_safe_relative_path(item.path):
                raise HTTPException(status_code=400, detail="Unsafe path")
            validate_input_path(item.path)
            path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, item.path)
            with remove_file(storage, artifact_workspace_root, path, session_id=session_id):
                if storage.delete_file_for_user(session_id, file_id, _current_user()) is None:
                    raise HTTPException(status_code=404, detail="File not found")
            discard_input_copy(storage, session, item)
        return Response(status_code=204)

    @router.get("/api/v1/sessions/{session_id}/artifacts")
    def list_artifacts(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"artifacts": [artifact.to_dict() for artifact in session.artifacts]}

    @router.get("/api/v1/sessions/{session_id}/artifacts/tree")
    def list_artifact_tree(session_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        return {"tree": _artifact_tree(session.artifacts)}

    @router.get("/api/v1/sessions/{session_id}/artifacts/{artifact_id}/preview")
    def get_artifact_preview(session_id: str, artifact_id: str) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, artifact.path)
        _check_stored_content(path, artifact.sha256, "Artifact file")
        if is_core_dump(path):
            raise HTTPException(status_code=403, detail="Process core dumps are not deliverable artifacts")
        return _artifact_preview(session_id, artifact, path)

    @router.get("/api/v1/sessions/{session_id}/artifacts/{artifact_id}/table")
    def get_artifact_table_slice(
        session_id: str,
        artifact_id: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=200, ge=1, le=1000),
        sort_by: str = Query(default="", max_length=200),
        sort_dir: str = Query(default="asc", pattern="^(asc|desc)$"),
        q: str = Query(default="", max_length=200),
    ) -> dict[str, Any]:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        if _preview_kind(artifact) != "table":
            raise HTTPException(status_code=422, detail="Artifact is not a tabular CSV/TSV dataset")
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, artifact.path)
        _check_stored_content(path, artifact.sha256, "Artifact file")
        if is_core_dump(path):
            raise HTTPException(status_code=403, detail="Process core dumps are not deliverable artifacts")
        delimiter = "\t" if artifact.path.lower().endswith(".tsv") else ","
        try:
            return _query_tabular_slice(
                artifact.name,
                path,
                delimiter=delimiter,
                offset=offset,
                limit=limit,
                sort_by=sort_by,
                sort_dir=sort_dir,
                q=q,
            )
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc

    @router.get("/api/v1/sessions/{session_id}/artifacts/{artifact_id}/content")
    def get_artifact_content(session_id: str, artifact_id: str, inline: bool = False) -> FileResponse:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        path = _safe_artifact_file(artifact_workspace_root, session.workspace_path, artifact.path)
        _check_stored_content(path, artifact.sha256, "Artifact file")
        if is_core_dump(path):
            raise HTTPException(status_code=403, detail="Process core dumps are not deliverable artifacts")
        return _content_file_response(
            path,
            filename=artifact.name,
            mime_type=artifact.mime_type,
            inline=inline,
        )

    @router.delete("/api/v1/sessions/{session_id}/artifacts/{artifact_id}", status_code=204)
    def delete_artifact(session_id: str, artifact_id: str) -> Response:
        with publication_lock:
            return _delete_artifact(session_id, artifact_id)

    def _delete_artifact(session_id: str, artifact_id: str) -> Response:
        session = _get_session_or_404(storage, session_id)
        artifact = _get_artifact_or_404(session, artifact_id)
        runs = storage.list_runs(session.id)
        if any(run.status in {"queued", "running", "awaiting_approval"} for run in runs):
            raise HTTPException(
                status_code=409,
                detail="Session has an active run; wait for it to finish or cancel it before deleting artifacts.",
            )
        if _is_artifact_protected_by_signoff(storage, session.id, runs, artifact):
            raise HTTPException(
                status_code=409,
                detail="Cannot delete artifact protected by a signed ScientistSignoff attestation.",
            )
        path = _safe_workspace_write_file(artifact_workspace_root, session.workspace_path, artifact.path)
        with remove_file(storage, artifact_workspace_root, path, session_id=session_id):
            if storage.delete_artifact_for_user(session_id, artifact_id, _current_user()) is None:
                raise HTTPException(status_code=404, detail="Artifact not found")
        discard_input_copy(storage, session, artifact)
        return Response(status_code=204)

    return router


def _metadata_references_artifact(value: Any, *, art_path: str, art_sha: str, art_name: str) -> bool:
    if isinstance(value, str):
        if art_path and value == art_path:
            return True
        if art_sha and value == art_sha:
            return True
        if art_name and (value == art_name or value.endswith(f"/{art_name}")):
            return True
        return False
    if isinstance(value, dict):
        return any(
            _metadata_references_artifact(k, art_path=art_path, art_sha=art_sha, art_name=art_name)
            or _metadata_references_artifact(v, art_path=art_path, art_sha=art_sha, art_name=art_name)
            for k, v in value.items()
        )
    if isinstance(value, (list, tuple, set)):
        return any(
            _metadata_references_artifact(item, art_path=art_path, art_sha=art_sha, art_name=art_name) for item in value
        )
    return False


def _is_artifact_protected_by_signoff(
    storage: FusionStorage,
    session_id: str,
    runs: list[RunRecord],
    artifact: StoredFile,
) -> bool:
    """Protect any artifact referenced by or belonging to a signed ScientistSignoff run."""
    has_session_signoff = storage.get_signoff(session_id) is not None
    if has_session_signoff:
        return True
    signed_runs = [
        run for run in runs if isinstance(run.metadata, dict) and isinstance(run.metadata.get("signoff"), dict)
    ]
    if not signed_runs:
        return False
    art_path = artifact.path
    art_name = artifact.name
    art_sha = artifact.sha256
    for run in signed_runs:
        if f"/{run.id}/" in art_path:
            return True
        scoped_meta = {
            "governance": run.metadata.get("governance"),
            "provenance": run.metadata.get("provenance"),
            "signoff": run.metadata.get("signoff"),
            "workspace_snapshot": run.metadata.get("workspace_snapshot"),
        }
        if _metadata_references_artifact(scoped_meta, art_path=art_path, art_sha=art_sha, art_name=art_name):
            return True
    return False
