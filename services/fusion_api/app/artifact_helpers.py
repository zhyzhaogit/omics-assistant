"""Workspace sandboxing, artifact reconciliation, and preview helpers for Fusion API."""

from __future__ import annotations

import csv
import json
import logging
import mimetypes
import re
import shutil
import tempfile
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from biomni.agent.events import AgentEvent
from fastapi import HTTPException

from services.fusion_api.app.artifact_policy import is_core_dump, is_text_preview, preview_kind
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.main_models import ChatSession, EventRecord, StoredFile

if TYPE_CHECKING:
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion_api")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
MAX_PREVIEW_BYTES = 64 * 1024
MAX_PREVIEW_ROWS = 50
MAX_PREVIEW_COLUMNS = 30
MAX_PREVIEW_CELL_CHARS = 500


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
        if before.get(path) != signature and path not in registered_inputs and path not in registered_artifacts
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
            event = AgentEvent(
                type="artifact_created",
                session_id=session.id,
                run_id=run_id,
                metadata={**artifact.to_dict(), "source_path": relative_path},
            )
            storage.append_next_event(
                EventRecord(
                    event_id=f"event-{uuid4().hex}",
                    run_id=run_id,
                    session_id=session.id,
                    sequence=0,
                    type=event.type,
                    payload=event.to_dict(),
                    metadata=event.metadata,
                    created_at=event.timestamp,
                )
            )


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


def _artifact_tree(artifacts: list[StoredFile]) -> list[dict[str, Any]]:
    root: dict[str, dict[str, Any]] = {}
    for artifact in artifacts:
        parts = [part for part in artifact.path.replace("\\", "/").split("/") if part]
        if not parts:
            continue
        current = root
        path_parts: list[str] = []
        valid_parent = True
        for directory in parts[:-1]:
            path_parts.append(directory)
            existing = current.get(directory)
            if existing is not None and existing.get("type") != "directory":
                valid_parent = False
                break
            current.setdefault(
                directory,
                {"type": "directory", "name": directory, "path": "/".join(path_parts), "children": {}},
            )
            current = current[directory]["children"]
        if not valid_parent:
            continue
        current[parts[-1]] = {
            "type": "file",
            "id": artifact.id,
            "name": artifact.name,
            "path": artifact.path,
            "mime_type": artifact.mime_type,
            "size_bytes": artifact.size_bytes,
            "sha256": artifact.sha256,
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
    return f"/api/v1/sessions/{session_id}/artifacts/{artifact_id}/content"


def _file_content_url(session_id: str, file_id: str) -> str:
    return f"/api/v1/sessions/{session_id}/files/{file_id}/content"


def _table_preview(name: str, path: Path, *, delimiter: str) -> dict[str, Any]:
    text, bytes_truncated = _read_preview_text(path)
    rows = list(csv.reader(StringIO(text), delimiter=delimiter))
    if not rows:
        return {"kind": "table", "name": name, "columns": [], "rows": [], "truncated": bytes_truncated}
    source_columns = rows[0]
    source_body = rows[1 : MAX_PREVIEW_ROWS + 1]
    cell_truncated = any(len(cell) > MAX_PREVIEW_CELL_CHARS for row in [source_columns, *source_body] for cell in row)
    columns_truncated = len(source_columns) > MAX_PREVIEW_COLUMNS or any(
        len(row) > MAX_PREVIEW_COLUMNS for row in source_body
    )
    columns = [cell[:MAX_PREVIEW_CELL_CHARS] for cell in source_columns[:MAX_PREVIEW_COLUMNS]]
    body = [[cell[:MAX_PREVIEW_CELL_CHARS] for cell in row[:MAX_PREVIEW_COLUMNS]] for row in source_body]
    return {
        "kind": "table",
        "name": name,
        "columns": columns,
        "rows": body,
        "truncated": (bytes_truncated or len(rows) > MAX_PREVIEW_ROWS + 1 or columns_truncated or cell_truncated),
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
    targets = (
        [
            target
            for target in raw_targets
            if isinstance(target, dict) and isinstance(target.get("gene"), str) and target["gene"].strip()
        ]
        if isinstance(raw_targets, list)
        else []
    )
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
