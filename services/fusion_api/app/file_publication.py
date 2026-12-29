"""Publish complete uploads and project copies together with their registrations."""

from __future__ import annotations

import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import TYPE_CHECKING

from fastapi import HTTPException

from omics_assistant.agent.executor_client import retry_workspace_path

if TYPE_CHECKING:
    from collections.abc import Iterator

    from services.fusion_api.app.storage import AuthenticatedUser, ChatSession, FusionStorage, RunRecord, StoredFile


publication_lock = RLock()
STAGING_PREFIX = ".upload-"
_RESERVED_INPUT_ROOTS = {".artifacts", ".scratch", ".cache", ".protocol_params.json"}


def check_session_identity(session: ChatSession, current: ChatSession | None) -> None:
    if (
        current is None
        or current.id != session.id
        or current.owner_user_id != session.owner_user_id
        or current.created_at != session.created_at
        or current.workspace_path != session.workspace_path
    ):
        raise HTTPException(status_code=409, detail="Session changed during file publication.")


def validate_input_path(path: str) -> None:
    parts = path.replace("\\", "/").split("/")
    if (
        parts[0] in _RESERVED_INPUT_ROOTS
        or "__pycache__" in parts
        or any(part.startswith((STAGING_PREFIX, ".previous-")) for part in parts[:-1])
    ):
        raise HTTPException(status_code=400, detail="Unsafe path")


def overlaps_project_drive(relative: Path) -> bool:
    """Reserve the drive, its ancestors and descendants even for archived projects."""
    shared = ("users", None, "projects", None, "shared")
    return all(expected is None or part == expected for part, expected in zip(relative.parts, shared, strict=False))


def _check_run_input(storage: FusionStorage, run: RunRecord, path: str) -> None:
    context = run.metadata.get("input_context")
    if isinstance(context, dict):
        bound = any(item["path"] == path for item in context["inputs"])
    elif "files" in run.metadata:
        # Admission reserves the paths before hashing the inputs.
        bound = path in run.metadata["files"]
    else:
        # Protocols reserve all registered inputs.
        session = storage.get_session_for_user(run.session_id, run.owner_user_id, include_traces=False)
        bound = session is not None and any(item.path == path for item in session.files)
    if bound:
        raise HTTPException(status_code=409, detail="This file is an input to an active run.")


def check_registration_mutable(storage: FusionStorage, session_id: str, path: str) -> None:
    """Metadata-only changes affect just the registering session."""
    validate_input_path(path)
    for run in storage.list_active_runs(session_id=session_id):
        _check_run_input(storage, run, path)


def check_destination_mutable(
    storage: FusionStorage, root: Path, destination: Path, session_id: str | None, *, metadata_only: bool = False
) -> None:
    """Under publication_lock, compare the resolved write target with each active workspace."""
    from services.fusion_api.app.artifact_helpers import _resolved_session_workspace

    if destination.parent.resolve() != destination.parent or destination.is_symlink():
        raise HTTPException(status_code=409, detail="File location changed during publication.")
    for run in storage.list_active_runs():
        session = storage.get_session_meta_for_user(run.session_id, run.owner_user_id)
        if session is None:
            continue
        workspace = _resolved_session_workspace(root, session.workspace_path or session.id)
        if workspace is None or not destination.is_relative_to(workspace):
            continue
        relative = destination.relative_to(workspace).as_posix()
        if run.metadata.get("retry_run_id"):
            if destination.is_relative_to(retry_workspace_path(workspace, run.id)):
                raise HTTPException(status_code=409, detail="This workspace is reserved for a retry.")
        elif session_id != run.session_id:
            # A second registration of a bound input shares its existing recovery protection.
            context = run.metadata.get("input_context")
            if metadata_only and context and any(item["path"] == relative for item in context["inputs"]):
                continue
            raise HTTPException(status_code=409, detail="Another session is running in this workspace.")
        _check_run_input(storage, run, relative)


@contextmanager
def staged_file(destination: Path, *, overwrite: bool = False) -> Iterator[Path]:
    if not overwrite and destination.exists():
        raise HTTPException(status_code=409, detail="File already exists")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent, prefix=STAGING_PREFIX) as directory:
            yield Path(directory) / "payload"
    except FileNotFoundError as exc:
        # Session cleanup can remove the staging directory during streaming or copying.
        if not exc.filename or not Path(exc.filename).is_relative_to(destination.parent):
            raise
        raise HTTPException(status_code=409, detail="File changed during staging.") from exc


def publish_session_file(
    storage: FusionStorage,
    root: Path,
    session: ChatSession,
    user: AuthenticatedUser,
    stored: StoredFile,
    staged: Path,
    destination: Path,
    *,
    overwrite: bool,
) -> StoredFile:
    from services.fusion_api.app.input_protection import publish_registration

    validate_input_path(stored.path)
    workspace = (root / (session.workspace_path or session.id)).resolve()
    with publish_registration(storage, session, stored, staged, workspace):
        with _replace_file(storage, root, staged, destination, overwrite=overwrite, session_id=session.id):
            storage.add_file_for_user(session.id, stored, kind="file", user_scope=user)
        return stored


@contextmanager
def publish_file(
    storage: FusionStorage,
    root: Path,
    staged: Path,
    destination: Path,
    *,
    overwrite: bool = False,
    session_id: str | None = None,
) -> Iterator[None]:
    """Keep the critical section synchronous and short. Roll back on a failed database write."""
    with (
        publication_lock,
        _replace_file(storage, root, staged, destination, overwrite=overwrite, session_id=session_id),
    ):
        yield


@contextmanager
def _replace_file(
    storage: FusionStorage, root: Path, staged: Path, destination: Path, *, overwrite: bool, session_id: str | None
) -> Iterator[None]:
    check_destination_mutable(storage, root, destination, session_id)
    if staged.parent.resolve() != staged.parent or staged.is_symlink():
        raise HTTPException(status_code=409, detail="Staged file location changed during publication.")
    previous = None
    if overwrite and destination.exists():
        previous = staged.with_name("previous")
        os.link(destination, previous, follow_symlinks=False)
        try:
            staged.replace(destination)
        except BaseException:
            previous.unlink()
            raise
    else:
        # A competing upload may have finished after the initial existence check.
        try:
            os.link(staged, destination)
        except FileExistsError:
            raise HTTPException(status_code=409, detail="File already exists") from None
    try:
        yield
    except BaseException:
        if previous is None:
            destination.unlink(missing_ok=True)
        else:
            previous.replace(destination)
        raise
    if previous is not None:
        previous.unlink()


@contextmanager
def remove_file(storage: FusionStorage, root: Path, path: Path, *, session_id: str | None = None) -> Iterator[None]:
    """Hold a recovery link until the caller commits the registration removal under publication_lock."""
    check_destination_mutable(storage, root, path, session_id)
    try:
        path.stat()
    except FileNotFoundError:
        yield
        return
    except OSError as exc:
        raise HTTPException(status_code=409, detail="Cannot access the file for deletion.") from exc
    with staged_file(path, overwrite=True) as backup:
        try:
            os.link(path, backup, follow_symlinks=False)
            path.unlink()
        except OSError as exc:
            raise HTTPException(status_code=409, detail="Cannot remove the file from the workspace.") from exc
        try:
            yield
        except BaseException:
            backup.replace(path)
            raise


def copy_to_stage(source: Path, staged: Path) -> int:
    if not source.is_file() or source.is_symlink():
        raise HTTPException(status_code=404, detail="Source file not found")
    with source.open("rb") as reader, staged.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
    return staged.stat().st_size
