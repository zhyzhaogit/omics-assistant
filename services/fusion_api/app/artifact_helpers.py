"""Workspace sandboxing, artifact reconciliation, and preview helpers for Fusion API."""

from __future__ import annotations

import csv
import json
import logging
import mimetypes
import os
import re
import shutil
import stat
import tempfile
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import HTTPException

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.execution_receipts import verified_execution_success
from omics_assistant.agent.executor_client import retry_workspace_path
from services.fusion_api.app.artifact_policy import code_language, is_core_dump, is_text_preview, preview_kind
from services.fusion_api.app.file_publication import STAGING_PREFIX, copy_to_stage, overlaps_project_drive
from services.fusion_api.app.governance_pipeline import compute_file_sha256
from services.fusion_api.app.input_protection import restore_changed_inputs
from services.fusion_api.app.main_models import ChatSession, EventRecord, StoredFile

if TYPE_CHECKING:
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion_api")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
MAX_PREVIEW_BYTES = 64 * 1024
MAX_HTML_PREVIEW_BYTES = 1024 * 1024
MAX_NOTEBOOK_PREVIEW_BYTES = 1024 * 1024
MAX_NOTEBOOK_CELLS = 100
MAX_NOTEBOOK_CELL_CHARS = 16 * 1024
MAX_NOTEBOOK_OUTPUTS_PER_CELL = 10
MAX_NOTEBOOK_OUTPUT_CHARS = 8 * 1024
MAX_NOTEBOOK_IMAGE_B64_CHARS = 256 * 1024
MAX_PREVIEW_ROWS = 50
MAX_PREVIEW_COLUMNS = 30
MAX_PREVIEW_CELL_CHARS = 500


_NON_OUTPUT_ROOTS = {".artifacts", ".scratch", ".cache", "uploads", "inputs"}


def _excluded_artifact_path(parts: tuple[str, ...]) -> bool:
    return bool(parts) and (
        parts[0] in _NON_OUTPUT_ROOTS
        or "__pycache__" in parts
        or any(part.startswith((STAGING_PREFIX, ".previous-")) for part in parts)
    )


def _retry_directory(root: Path, session: ChatSession, run_id: str) -> Path:
    relative = retry_workspace_path(".", run_id)
    return _safe_workspace_write_file(root, session.workspace_path or session.id, str(relative))


def prepare_retry_workspace(root: Path, session: ChatSession, run_id: str, inputs: list[dict]) -> Path:
    """Give a retry its own working files and executor namespace, never links to the originals."""
    target = _retry_directory(root, session, run_id)
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=STAGING_PREFIX) as tmp:
        staging = Path(tmp)
        for item in inputs:
            relative = item["path"]
            if not _is_safe_relative_path(relative):
                raise ValueError("Invalid original input path.")
            source = _safe_artifact_file(root, session.workspace_path or session.id, relative)
            destination = staging / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            copy_to_stage(source, destination)
            if not item["sha256"] or compute_file_sha256(destination) != item["sha256"]:
                raise ValueError("Original inputs changed while preparing the retry.")
        staging.chmod(0o750)
        staging.rename(target)
    return target


def discard_retry_workspace(root: Path, session: ChatSession, run_id: str) -> None:
    """Release scratch copies only once the retry is terminal and its outputs are archived."""
    try:
        shutil.rmtree(_retry_directory(root, session, run_id))
    except FileNotFoundError:
        pass
    except (HTTPException, OSError):
        _logger.warning("Could not remove retry working files for %s", run_id, exc_info=True)


def _workspace_file_snapshot(root: Path, session: ChatSession, *, strict: bool = False) -> dict[str, dict[str, int]]:
    """A retry tree is disposable only after the entire output scan succeeds."""

    def on_error(exc: OSError) -> None:
        if strict:
            raise exc

    try:
        workspace = _ensure_workspace_dir(root, session.workspace_path or session.id)
    except (HTTPException, OSError):
        if strict:
            raise
        return {}
    if not strict and not workspace.is_dir():
        return {}
    snapshot: dict[str, dict[str, int]] = {}
    try:
        for directory, dirs, files, dir_fd in os.fwalk(
            workspace, topdown=True, follow_symlinks=False, onerror=on_error
        ):
            parent = Path(directory).relative_to(workspace)
            dirs[:] = [name for name in dirs if not _excluded_artifact_path((*parent.parts, name))]
            for name in files:
                if _excluded_artifact_path((*parent.parts, name)):
                    continue
                try:
                    info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
                except OSError as exc:
                    on_error(exc)
                    continue
                if stat.S_ISREG(info.st_mode):
                    relative = (parent / name).as_posix()
                    snapshot[relative] = {"size_bytes": info.st_size, "mtime_ns": info.st_mtime_ns}
    except OSError as exc:
        on_error(exc)
    return snapshot


def retry_input_paths(storage: FusionStorage, session_id: str, run_id: str) -> set[str]:
    """Only the frozen inputs were staged in this retry's private workspace."""
    run = storage.get_run(session_id, run_id)
    context = run.metadata.get("input_context") if run else None
    inputs = context.get("inputs") if isinstance(context, dict) else None
    if not isinstance(inputs, list):
        raise ValueError("Missing frozen retry inputs.")
    paths = {item["path"] for item in inputs}
    if any(not isinstance(path, str) or not _is_safe_relative_path(path) for path in paths):
        raise ValueError("Invalid frozen retry input path.")
    return paths


def _reconcile_workspace_artifacts(
    storage: FusionStorage,
    session: ChatSession,
    workspace_root: Path,
    before: dict[str, dict[str, int]],
    *,
    run_id: str | None = None,
    retry: bool = False,
) -> None:
    source_session = session
    if retry:
        if not run_id:
            raise ValueError("A retry requires a run identifier.")
        directory = _retry_directory(workspace_root, session, run_id)
        try:
            if not stat.S_ISDIR(directory.stat(follow_symlinks=False).st_mode):
                raise NotADirectoryError("Invalid retry workspace.")
        except FileNotFoundError:
            # A pending cancellation may precede input staging.
            return
        source_session = replace(session, workspace_path=str(directory))
    stored_session = storage.get_session(session.id, include_traces=False) or session
    restored = False
    if run_id and not retry:
        workspace = _ensure_workspace_dir(workspace_root, stored_session.workspace_path or session.id)
        restored = restore_changed_inputs(storage, stored_session, workspace, run_id)
    current = _workspace_file_snapshot(workspace_root, source_session, strict=retry)
    registered_inputs = (
        retry_input_paths(storage, session.id, run_id)
        if retry and run_id
        else {stored_file.path for stored_file in stored_session.files}
    )
    registered_artifacts = {artifact.path for artifact in stored_session.artifacts}
    changed_paths = [
        path
        for path, signature in current.items()
        if before.get(path) != signature
        and path not in registered_inputs
        and (retry or path not in registered_artifacts)
    ]
    for relative_path in sorted(changed_paths):
        path = _safe_artifact_file(workspace_root, source_session.workspace_path, relative_path)
        if retry and not stat.S_ISREG(path.stat(follow_symlinks=False).st_mode):
            raise OSError("Retry output changed during archival.")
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
            artifact = _snapshot_run_artifact(workspace_root, session, artifact, run_id, retry=retry)
            if artifact is None:
                continue
        # A retry shares only its archive paths with the session, never its working paths.
        if artifact.path in registered_artifacts:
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

    if restored:
        raise ValueError("Input integrity check failed. A changed input was restored. Write results to a new path.")


def _has_analysis_evidence(
    storage: FusionStorage, session_id: str, run_id: str, *, run_events: list[EventRecord] | None = None
) -> bool:
    """Conversation prose is not proof of analysis; observed execution/outputs are."""
    if run_events is None:
        run_events = storage.list_evidence_events(session_id, run_id)
    artifact_ids = {
        event.payload.get("metadata", {}).get("id") for event in run_events if event.type == "artifact_created"
    }
    session = storage.get_session(session_id, include_traces=False)
    if any(
        artifact.id in artifact_ids and artifact.sha256 and artifact.path.startswith(f".artifacts/{run_id}/")
        for artifact in session.artifacts
    ):
        return True  # Exact archive bytes are verified in the final publication gate.
    return any(
        event.type == "execution_completed"
        and event.session_id == session_id
        and event.run_id == run_id
        and event.metadata.get("session_id") in (None, session_id)
        and verified_execution_success(event.metadata, run_id)
        for event in run_events
    )


def _snapshot_run_artifact(
    root: Path, session: ChatSession, artifact: StoredFile, run_id: str, retry: bool = False
) -> StoredFile | None:
    """Freeze downloadable output bytes without changing the agent's working paths."""
    source_parts = Path(artifact.path).parts
    if _excluded_artifact_path(source_parts):
        return None
    workspace = (
        _retry_directory(root, session, run_id)
        if retry
        else _safe_artifact_file(root, session.workspace_path or session.id, ".")
    )
    source = _safe_artifact_file(root, str(workspace), artifact.path)
    if not source.is_file() or is_core_dump(source):
        return None
    if _excluded_artifact_path(source.relative_to(workspace).parts):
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
    if kind == "html":
        return _html_preview(artifact.name, path, content_url=content_url)
    if kind == "pdf":
        return {
            "kind": "pdf",
            "name": artifact.name,
            "content_url": f"{content_url}?inline=1",
            "download_url": content_url,
        }
    if kind == "notebook":
        return _notebook_preview(artifact.name, path, content_url=content_url)
    if kind == "code":
        return _code_preview(artifact, path)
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


MAX_TABLE_EXPLORER_BYTES = 50 * 1024 * 1024


def _query_tabular_slice(
    name: str,
    path: Path,
    *,
    delimiter: str = ",",
    offset: int = 0,
    limit: int = 200,
    sort_by: str = "",
    sort_dir: str = "asc",
    q: str = "",
) -> dict[str, Any]:
    """Paginated, numeric-aware sorted, and substring-filtered tabular query for 20k+ row tables."""
    import numpy as np
    import pandas as pd

    stat_size = path.stat().st_size
    if stat_size > MAX_TABLE_EXPLORER_BYTES:
        raise ValueError(f"Tabular file exceeds {MAX_TABLE_EXPLORER_BYTES // (1024 * 1024)} MB interactive limit")
    if stat_size == 0:
        return {
            "name": name,
            "columns": [],
            "numeric_columns": [],
            "rows": [],
            "total_rows": 0,
            "filtered_rows": 0,
            "offset": offset,
            "limit": limit,
            "sort_by": None,
            "sort_dir": sort_dir,
            "q": q,
        }

    try:
        df = pd.read_csv(
            path,
            sep=delimiter,
            dtype=str,
            keep_default_na=False,
            on_bad_lines="skip",
            encoding_errors="replace",
        )
    except pd.errors.EmptyDataError:
        return {
            "name": name,
            "columns": [],
            "numeric_columns": [],
            "rows": [],
            "total_rows": 0,
            "filtered_rows": 0,
            "offset": max(0, int(offset)),
            "limit": max(1, min(1000, int(limit))),
            "sort_by": None,
            "sort_dir": "asc" if sort_dir.strip().lower() != "desc" else "desc",
            "q": q,
        }

    # Normalize unnamed columns and guarantee unique 1D column names
    raw_cols = [str(c) for c in df.columns]
    if raw_cols and (not raw_cols[0].strip() or raw_cols[0].startswith("Unnamed:")):
        raw_cols[0] = "feature_id"
    unique_cols: list[str] = []
    seen_cols: dict[str, int] = {}
    for idx, col_name in enumerate(raw_cols):
        base = col_name.strip() or f"column_{idx + 1}"
        count = seen_cols.get(base, 0) + 1
        seen_cols[base] = count
        unique_cols.append(base if count == 1 else f"{base}_{count}")
    raw_cols = unique_cols
    df.columns = raw_cols

    total_rows = int(len(df))
    numeric_cols: list[str] = []
    for col in raw_cols:
        sample = df[col].iloc[:500]
        non_empty = sample[sample != ""]
        if len(non_empty) > 0:
            parsed = pd.to_numeric(non_empty, errors="coerce")
            if float(parsed.notna().mean()) >= 0.80:
                numeric_cols.append(col)

    clean_q = q.strip().lower()
    if clean_q and total_rows > 0:
        mask = pd.Series(False, index=df.index)
        for col in raw_cols:
            mask = mask | df[col].str.lower().str.contains(clean_q, regex=False, na=False)
        df = df.loc[mask]

    filtered_rows = int(len(df))
    clean_sort = sort_by.strip()
    ascending = sort_dir.strip().lower() != "desc"
    resolved_sort: str | None = None
    if clean_sort and clean_sort in df.columns and filtered_rows > 1:
        resolved_sort = clean_sort
        if clean_sort in numeric_cols:
            num_key = pd.to_numeric(df[clean_sort], errors="coerce")
            num_key = num_key.where(np.isfinite(num_key), np.nan)
            order = num_key.argsort(kind="mergesort")
            if not ascending:
                valid_mask = num_key.notna().to_numpy()
                valid_idx = np.flatnonzero(valid_mask)
                nan_idx = np.flatnonzero(~valid_mask)
                valid_sorted = valid_idx[np.argsort(-num_key.to_numpy()[valid_idx], kind="mergesort")]
                order = np.concatenate([valid_sorted, nan_idx])
            df = df.iloc[order]
        else:
            df = df.sort_values(
                by=clean_sort,
                ascending=ascending,
                kind="mergesort",
                key=lambda s: s.str.lower(),
            )

    safe_offset = max(0, int(offset))
    safe_limit = max(1, min(1000, int(limit)))
    page_df = df.iloc[safe_offset : safe_offset + safe_limit]
    sliced_rows = [
        [str(cell)[:MAX_PREVIEW_CELL_CHARS] for cell in row] for row in page_df.itertuples(index=False, name=None)
    ]
    return {
        "name": name,
        "columns": [c[:MAX_PREVIEW_CELL_CHARS] for c in raw_cols],
        "numeric_columns": numeric_cols,
        "rows": sliced_rows,
        "total_rows": total_rows,
        "filtered_rows": filtered_rows,
        "offset": safe_offset,
        "limit": safe_limit,
        "sort_by": resolved_sort,
        "sort_dir": "asc" if ascending else "desc",
        "q": q,
    }


def _text_preview(name: str, path: Path, *, kind: str = "text") -> dict[str, Any]:
    content, truncated = _read_preview_text(path)
    return {"kind": kind, "name": name, "content": content, "truncated": truncated}


def _html_preview(name: str, path: Path, *, content_url: str) -> dict[str, Any]:
    content, truncated = _read_preview_text(path, max_bytes=MAX_HTML_PREVIEW_BYTES)
    return {
        "kind": "html",
        "name": name,
        "content_url": content_url,
        "html_content": content,
        "content": content,
        "truncated": truncated,
    }


def _code_preview(artifact: StoredFile, path: Path) -> dict[str, Any]:
    content, truncated = _read_preview_text(path)
    language, extension = code_language(artifact)
    return {
        "kind": "code",
        "name": artifact.name,
        "language": language or "text",
        "extension": extension or Path(artifact.name).suffix.lower(),
        "content": content,
        "truncated": truncated,
    }


def _join_notebook_lines(value: Any, *, max_chars: int) -> tuple[str, bool]:
    if isinstance(value, list):
        text = "".join(str(item) for item in value)
    elif isinstance(value, str):
        text = value
    else:
        text = ""
    if len(text) > max_chars:
        return text[:max_chars], True
    return text, False


def _serialize_notebook_output(raw_output: Any) -> tuple[dict[str, Any] | None, bool]:
    if not isinstance(raw_output, dict):
        return None, False
    output_type = str(raw_output.get("output_type") or "unknown")
    truncated = False
    if output_type == "stream":
        text, text_trunc = _join_notebook_lines(raw_output.get("text"), max_chars=MAX_NOTEBOOK_OUTPUT_CHARS)
        return {
            "output_type": "stream",
            "name": str(raw_output.get("name") or "stdout"),
            "text": text,
        }, text_trunc
    if output_type in {"execute_result", "display_data"}:
        data = raw_output.get("data")
        if not isinstance(data, dict):
            return {"output_type": output_type}, False
        payload: dict[str, Any] = {"output_type": output_type}
        if "text/plain" in data:
            text, text_trunc = _join_notebook_lines(data.get("text/plain"), max_chars=MAX_NOTEBOOK_OUTPUT_CHARS)
            payload["text"] = text
            truncated = truncated or text_trunc
        if "image/png" in data:
            raw_img = data.get("image/png")
            img_b64 = "".join(raw_img) if isinstance(raw_img, list) else str(raw_img or "")
            img_b64 = img_b64.strip()
            if img_b64 and len(img_b64) <= MAX_NOTEBOOK_IMAGE_B64_CHARS:
                payload["image_png"] = img_b64
            elif img_b64:
                truncated = True
        return payload, truncated
    if output_type == "error":
        raw_tb = raw_output.get("traceback")
        tb_lines: list[str] = []
        if isinstance(raw_tb, list):
            for line in raw_tb[:30]:
                text = str(line)
                if len(text) > 500:
                    text = text[:500]
                    truncated = True
                tb_lines.append(text)
            if len(raw_tb) > 30:
                truncated = True
        return {
            "output_type": "error",
            "ename": str(raw_output.get("ename") or "Error"),
            "evalue": str(raw_output.get("evalue") or "")[:1000],
            "traceback": tb_lines,
        }, truncated
    return {"output_type": output_type}, False


def _notebook_preview(name: str, path: Path, *, content_url: str) -> dict[str, Any]:
    raw_text, bytes_truncated = _read_preview_text(path, max_bytes=MAX_NOTEBOOK_PREVIEW_BYTES)
    if bytes_truncated:
        snippet, _ = _read_preview_text(path, max_bytes=MAX_PREVIEW_BYTES)
        return {
            "kind": "notebook",
            "name": name,
            "content_url": content_url,
            "language": "python",
            "nbformat": None,
            "cell_count": 0,
            "cells": [],
            "content": snippet,
            "truncated": True,
            "parse_error": "Notebook exceeds inline preview byte limit.",
        }
    try:
        notebook = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        snippet = raw_text[:MAX_PREVIEW_BYTES]
        return {
            "kind": "notebook",
            "name": name,
            "content_url": content_url,
            "language": "python",
            "nbformat": None,
            "cell_count": 0,
            "cells": [],
            "content": snippet,
            "truncated": len(raw_text) > MAX_PREVIEW_BYTES,
            "parse_error": f"Invalid notebook JSON: {exc.msg}",
        }
    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        snippet = raw_text[:MAX_PREVIEW_BYTES]
        return {
            "kind": "notebook",
            "name": name,
            "content_url": content_url,
            "language": "python",
            "nbformat": notebook.get("nbformat") if isinstance(notebook, dict) else None,
            "cell_count": 0,
            "cells": [],
            "content": snippet,
            "truncated": len(raw_text) > MAX_PREVIEW_BYTES,
            "parse_error": "Notebook JSON is missing a valid cells array.",
        }

    metadata = notebook.get("metadata") if isinstance(notebook.get("metadata"), dict) else {}
    kernelspec = metadata.get("kernelspec") if isinstance(metadata.get("kernelspec"), dict) else {}
    language_info = metadata.get("language_info") if isinstance(metadata.get("language_info"), dict) else {}
    language = str(kernelspec.get("language") or language_info.get("name") or "python").strip().lower() or "python"

    raw_cells = notebook["cells"]
    truncated = len(raw_cells) > MAX_NOTEBOOK_CELLS
    cells: list[dict[str, Any]] = []
    for index, raw_cell in enumerate(raw_cells[:MAX_NOTEBOOK_CELLS]):
        if not isinstance(raw_cell, dict):
            continue
        cell_type = str(raw_cell.get("cell_type") or "code")
        source, source_trunc = _join_notebook_lines(raw_cell.get("source"), max_chars=MAX_NOTEBOOK_CELL_CHARS)
        truncated = truncated or source_trunc
        raw_outputs = raw_cell.get("outputs") if isinstance(raw_cell.get("outputs"), list) else []
        if len(raw_outputs) > MAX_NOTEBOOK_OUTPUTS_PER_CELL:
            truncated = True
        outputs: list[dict[str, Any]] = []
        for raw_output in raw_outputs[:MAX_NOTEBOOK_OUTPUTS_PER_CELL]:
            serialized, out_trunc = _serialize_notebook_output(raw_output)
            truncated = truncated or out_trunc
            if serialized is not None:
                outputs.append(serialized)
        execution_count = raw_cell.get("execution_count")
        cells.append(
            {
                "index": index,
                "cell_type": cell_type,
                "source": source,
                "execution_count": execution_count if isinstance(execution_count, int) else None,
                "outputs": outputs,
            }
        )

    return {
        "kind": "notebook",
        "name": name,
        "content_url": content_url,
        "language": language,
        "nbformat": notebook.get("nbformat") if isinstance(notebook.get("nbformat"), int) else None,
        "cell_count": len(raw_cells),
        "cells": cells,
        "truncated": truncated,
    }


def _read_preview_text(path: Path, *, max_bytes: int = MAX_PREVIEW_BYTES) -> tuple[str, bool]:
    with path.open("rb") as handle:
        payload = handle.read(max_bytes + 1)
    truncated = len(payload) > max_bytes
    payload = payload[:max_bytes]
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
    existed = workspace.exists()
    try:
        workspace.mkdir(parents=True, exist_ok=True, mode=0o750)
        if not existed:
            os.chmod(workspace, 0o750)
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
    except (OSError, RuntimeError, ValueError):
        return None
    return workspace


def _cleanup_session_workspace(storage: FusionStorage, root: Path, session: ChatSession) -> None:
    """Remove a deleted session's files without touching shared or unsafe paths."""
    workspace = _resolved_session_workspace(root, session.workspace_path)
    # A redirected path does not establish ownership of its target.
    if not session.workspace_path or workspace is None or workspace != root / session.workspace_path:
        _logger.warning("session workspace cleanup skipped for unsafe path: %s", session.id)
        return

    # Reserve the shared drive and its ancestors even for archived projects.
    if overlaps_project_drive(workspace.relative_to(root)):
        _logger.warning("session workspace cleanup skipped for overlapping project drive: %s", workspace)
        return

    # Protect both the directory entry used to reach a workspace and its target,
    # across all projects and owners. Either workspace can contain the other.
    for remaining in storage.list_sessions():
        other_path = remaining.workspace_path or remaining.id
        other_workspace = _resolved_session_workspace(root, other_path)
        if (root / other_path).is_relative_to(workspace) or (
            other_workspace is not None
            and (other_workspace.is_relative_to(workspace) or workspace.is_relative_to(other_workspace))
        ):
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
        if candidate.is_symlink() or parent != candidate.parent:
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


def _supported_primer_target(target: Any) -> bool:
    if not isinstance(target, dict) or not _supported_primer_source(target):
        return False
    for key in ("gene", "refseq_accession"):
        if not isinstance(target.get(key), str) or not target[key].strip():
            return False
    if type(target.get("amplicon_size")) is not int or target["amplicon_size"] <= 0:
        return False
    for key in ("forward_primer", "reverse_primer"):
        primer = target.get(key)
        if not isinstance(primer, dict) or not _supported_primer_source(primer):
            return False
        sequence = primer.get("sequence")
        if not isinstance(sequence, str) or not re.fullmatch("[ACGT]+", sequence.upper()):
            return False
        if type(primer.get("length")) is not int or primer["length"] != len(sequence):
            return False
        # Historical protocol templates used fixed flanks around a rotating nine-base motif.
        if re.fullmatch("CG[ACGT]{9}AACTGCTGA|GC[ACGT]{9}TTCGACTCG", sequence.upper()):
            return False
    return True


def _supported_primer_source(record: dict[str, Any]) -> bool:
    if record.get("status", "READY") != "READY":
        return False
    if any(record.get(key) for key in ("generated", "is_generated", "template", "is_template", "synthetic", "demo")):
        return False
    return not any(
        re.search("template|generated|synthetic|demo|placeholder|mock", str(record.get(key, "")), re.IGNORECASE)
        for key in ("source", "method", "provenance", "generated_by")
    )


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
        if not source.resolve().is_relative_to(workspace_dir.resolve()):
            raise ValueError("Primer result is outside the workspace.")
        payload = json.loads(source.read_text(encoding="utf-8"))
        json.dumps(payload, allow_nan=False)
    except (OSError, ValueError) as exc:
        return {
            "query": gene,
            "status": "INVALID",
            "source": str(source.relative_to(workspace_dir)),
            "total": 0,
            "targets": [],
            "error": f"Primer result could not be read: {exc}",
        }

    targets = payload.get("targets") if isinstance(payload, dict) else None
    if (
        not isinstance(targets, list)
        or not targets
        or not _supported_primer_source(payload)
        or not all(_supported_primer_target(target) for target in targets)
    ):
        return {
            "query": gene,
            "status": "INVALID",
            "source": str(source.relative_to(workspace_dir)),
            "total": 0,
            "targets": [],
            "error": "Unsupported or incomplete primer result.",
        }
    clean_gene = gene.strip().upper()
    if clean_gene:
        targets = [target for target in targets if target["gene"].strip().upper() == clean_gene]
    return {
        "query": gene,
        "status": "READY" if targets else "NOT_FOUND",
        "source": str(source.relative_to(workspace_dir)),
        "total": len(targets),
        "targets": targets,
    }
