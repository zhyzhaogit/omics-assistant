"""Keep restorable copies of registered inputs on Fusion's private data volume."""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
from contextlib import contextmanager
from dataclasses import replace
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import TYPE_CHECKING

from fastapi import HTTPException

from services.fusion_api.app import file_publication

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import BinaryIO

    from services.fusion_api.app.main_models import ChatSession, StoredFile
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger(__name__)


def _directory(storage: FusionStorage, session: ChatSession) -> Path:
    key = sha256(f"{session.id}\0{session.created_at}".encode()).hexdigest()
    root = storage.input_backup_root
    directory = root / key
    if root.resolve() != root or directory.is_symlink():
        raise ValueError("Unsafe input recovery directory.")
    return directory


def _private_directory(storage: FusionStorage, session: ChatSession, workspace: Path) -> Path:
    directory = _directory(storage, session)
    root = directory.parent.resolve()
    if root.is_relative_to(workspace) or workspace.is_relative_to(root):
        raise ValueError("Recovery storage must be outside the session workspace.")
    for path in (directory.parent, directory):
        path.mkdir(mode=0o700, exist_ok=True)
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError("Unsafe input recovery directory.")
        if stat.S_IMODE(path.stat().st_mode) != 0o700:
            path.chmod(0o700)
    return directory


def _version(item: StoredFile) -> str:
    # A path upsert retains the file ID. Separate versions let a failed publication
    # roll back without replacing the only copy of the previous registration.
    return sha256(f"{item.path}\0{item.created_at}".encode()).hexdigest()


def _slot(directory: Path, item: StoredFile) -> Path:
    return directory / _version(item)


def discard_input_copy(storage: FusionStorage, session: ChatSession, item: StoredFile) -> None:
    try:
        slot = _slot(_directory(storage, session), item)
        slot.unlink(missing_ok=True)
        slot.with_suffix(".json").unlink(missing_ok=True)
        slot.with_suffix(".pending").unlink(missing_ok=True)
    except (OSError, ValueError):
        _logger.exception("Could not retire input recovery copy for %s", item.id)


def discard_session_copies(storage: FusionStorage, session: ChatSession) -> None:
    try:
        directory = _directory(storage, session)
        if directory.exists():
            shutil.rmtree(directory)
    except (OSError, ValueError):
        _logger.exception("Could not retire input recovery directory for %s", session.id)


def _fingerprint(path: Path) -> list[int] | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


@contextmanager
def _open_regular(source: Path) -> Iterator[BinaryIO]:
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as reader:
        if not stat.S_ISREG(os.fstat(reader.fileno()).st_mode):
            raise ValueError("Input is not a regular file.")
        yield reader


def _digest(source: Path, *, copy_to: Path | None = None) -> str:
    with _open_regular(source) as reader:
        if copy_to is None:
            return file_digest(reader, "sha256").hexdigest()
        digest = sha256()
        with copy_to.open("xb") as writer:
            while block := reader.read(1024 * 1024):
                digest.update(block)
                writer.write(block)
    return digest.hexdigest()


def _read_record(slot: Path) -> dict:
    try:
        with _open_regular(slot.with_suffix(".json")) as stream:
            record = json.load(stream)
    except FileNotFoundError:
        if _fingerprint(slot) is not None:
            raise ValueError("Missing input recovery metadata.") from None
        return {}
    if not isinstance(record, dict) or not record.get("run_id") or not record.get("sha256"):
        raise ValueError("Invalid input recovery metadata.")
    return record


def _workspace_file(workspace: Path, relative: str) -> Path:
    path = workspace / relative
    if Path(relative).is_absolute() or not path.is_relative_to(workspace) or path.parent.resolve() != path.parent:
        raise ValueError("Unsafe registered input directory.")
    return path


def _record(slot: Path, run_id: str, source: list[int] | None, digest: str, staged: Path | None = None) -> None:
    if staged is not None:
        staged.chmod(0o600)
        staged.replace(slot)
    metadata = {"run_id": run_id, "source": source, "backup": _fingerprint(slot), "sha256": digest}
    with TemporaryDirectory(dir=slot.parent) as tmp:
        info = Path(tmp) / "metadata"
        info.write_text(json.dumps(metadata))
        info.chmod(0o600)
        info.replace(slot.with_suffix(".json"))
    slot.with_suffix(".pending").unlink(missing_ok=True)


def _active_writer(storage: FusionStorage, session_id: str) -> str | None:
    for run in storage.list_active_runs(session_id=session_id):
        if not run.metadata.get("retry_run_id"):
            return run.id
    return None


@contextmanager
def _stage_publication(
    storage: FusionStorage,
    session: ChatSession,
    workspace: Path,
    item: StoredFile,
    source: Path,
    *,
    metadata_only: bool,
) -> Iterator[tuple[Path, str] | None]:
    """Yield under the publication lock. Stage large copies outside the lock."""
    with file_publication.publication_lock:
        if not source.is_relative_to(workspace) or source.parent.resolve() != source.parent or source.is_symlink():
            raise HTTPException(status_code=409, detail="Input location changed during publication.")
        run_id = _active_writer(storage, session.id)
        if not run_id or not source.exists():
            yield None
            return
        if metadata_only:
            # Renaming a draft must never bless a modification by the running tool.
            current = storage.get_run(session.id, run_id)
            known = current.metadata.get("input_recovery", {}).get(_version(item)) if current else None
            if known or _read_record(_slot(_directory(storage, session), item)).get("run_id") == run_id:
                yield None
                return
    directory = _private_directory(storage, session, workspace)
    with TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / "input"
        signature = _fingerprint(source)
        digest = _digest(source, copy_to=staged)
        with file_publication.publication_lock:
            if (
                source.parent.resolve() != source.parent
                or _fingerprint(source) != signature
                or (item.sha256 and digest != item.sha256)
            ):
                raise HTTPException(status_code=409, detail="Input changed during publication.")
            yield staged, digest


@contextmanager
def publish_registration(
    storage: FusionStorage,
    session: ChatSession,
    item: StoredFile,
    source: Path,
    workspace: Path,
    *,
    metadata_only: bool = False,
) -> Iterator[None]:
    """Install the current draft's recovery version before it becomes visible to an active writer."""
    with _stage_publication(storage, session, workspace, item, source, metadata_only=metadata_only) as staged:
        current = storage.get_session_for_user(session.id, session.owner_user_id, include_traces=False)
        file_publication.check_session_identity(session, current)
        file_publication.check_registration_mutable(storage, session.id, item.path)
        previous = next((entry for entry in current.files if entry.path == item.path), None)
        if metadata_only:
            original = next((entry for entry in session.files if entry.path == item.path), None)
            if previous != original or (source.is_file() and source.stat().st_size != item.size_bytes):
                raise HTTPException(status_code=409, detail="File changed during registration.")
            if (
                previous
                and previous.size_bytes != item.size_bytes
                and (previous.sha256 or _active_writer(storage, session.id))
            ):
                raise HTTPException(status_code=409, detail="Use an upload to replace the registered bytes.")
        if previous:
            item.id = previous.id
        new_version = previous is None or previous.created_at != item.created_at
        pending = metadata_only and staged is None and new_version and not source.exists()
        run_id = _active_writer(storage, session.id) if staged or pending else None
        try:
            if run_id and pending:
                # Only an explicitly byte-less draft may lack a copy after admission.
                directory = _private_directory(storage, session, workspace)
                with _slot(directory, item).with_suffix(".pending").open("x") as marker:
                    marker.write(run_id)
            elif run_id and staged:
                copy, digest = staged
                # Moving a staged upload changes its inode timestamps, so verify bytes at the end.
                _record(_slot(_directory(storage, session), item), run_id, None, digest, copy)
            yield
        except BaseException:
            if run_id:
                discard_input_copy(storage, session, item)
            raise
        if previous and new_version:
            discard_input_copy(storage, session, previous)


def _protect_file(
    storage: FusionStorage,
    session: ChatSession,
    directory: Path,
    path: Path,
    item: StoredFile,
    run_id: str,
    expected: str | None,
) -> str | None:
    signature = _fingerprint(path)
    if signature is None:
        # Metadata-only registrations may precede the workspace bytes.
        if expected:
            raise ValueError("Run input missing during recovery preparation.")
        return
    slot = _slot(directory, item)
    old = _read_record(slot)
    cached = old and _fingerprint(slot) == old["backup"]
    with TemporaryDirectory(dir=directory) as tmp:
        staged = None
        if cached and signature == old["source"]:
            digest = old["sha256"]
        elif cached:
            digest = _digest(path)
            if not item.sha256 and digest != old["sha256"]:
                # A metadata-only registration can be edited between runs.
                staged = Path(tmp) / "input"
                if _digest(path, copy_to=staged) != digest:
                    raise ValueError("Registered input changed during recovery preparation.")
        else:
            staged = Path(tmp) / "input"
            digest = _digest(path, copy_to=staged)

        with file_publication.publication_lock:
            if not storage.is_current_registration(session, item):
                if expected:
                    raise ValueError("Run input changed during recovery preparation.")
                return
            if signature != _fingerprint(path) or (expected and digest != expected):
                raise ValueError("Run input changed during recovery preparation.")
            if item.sha256 and item.sha256 != digest:
                # An unrelated draft may already have drifted outside the API.
                # Never replace its verified recovery copy with those bytes.
                if expected:
                    raise ValueError("Registered input integrity mismatch.")
                return
            _record(slot, run_id, signature, digest, staged)
            return digest


def protect_run_inputs(
    storage: FusionStorage, session: ChatSession, workspace: Path, run_id: str, inputs: list[dict]
) -> None:
    """Reuse private copies across turns and restarts, including unselected drafts."""
    expected = {item["path"]: item.get("sha256") for item in inputs}
    current = storage.get_session(session.id, include_traces=False)
    file_publication.check_session_identity(session, current)
    items = current.files + [item for item in current.artifacts if item.path in expected]
    recovery = {}
    if items:
        directory = _private_directory(storage, current, workspace)
    for item in items:
        path = _workspace_file(workspace, item.path)
        try:
            recovery[_version(item)] = _protect_file(
                storage, current, directory, path, item, run_id, expected.get(item.path)
            )
        except (OSError, ValueError):
            # Publication can retire an unselected version while it is being read.
            if item.path in expected or storage.is_current_registration(current, item):
                raise
    # Persist obligations separately from the private volume. An empty map still
    # requires a recovery record for each subsequent publication in this run.
    storage.save_run_snapshot(session.id, run_id, key="input_recovery", snapshot=recovery)


def _replace_damaged_path(staged: Path, target: Path) -> None:
    if target.is_symlink() or not target.is_dir():
        staged.replace(target)
        return
    # A tool may have replaced a file with a nonempty directory. Preserve its contents.
    quarantine = Path(mkdtemp(prefix=".previous-", dir=target.parent))
    displaced = quarantine / "contents"
    target.rename(displaced)
    try:
        staged.replace(target)
    except BaseException:
        displaced.rename(target)
        raise


def _restore_file(
    storage: FusionStorage,
    session: ChatSession,
    item: StoredFile,
    workspace: Path,
    run_id: str,
    recovery: dict[str, str | None] | None,
) -> bool:
    slot = _slot(_directory(storage, session), item)
    expected = recovery.get(slot.name) if recovery is not None else None
    try:
        metadata = _read_record(slot)
    except (OSError, ValueError):
        if not expected:
            raise
        metadata = {}
    if metadata.get("run_id") != run_id or (expected and metadata["sha256"] != expected):
        if not expected:
            if recovery is None or slot.name in recovery:
                # No dispatch yet, or a draft explicitly skipped during admission.
                return False
            pending = slot.with_suffix(".pending")
            if not item.sha256 and _fingerprint(pending) is not None:
                with _open_regular(pending) as marker:
                    if marker.read() == run_id.encode():
                        return False
            raise ValueError("Missing recovery record for a draft published during execution.")
        # SQLite can still authenticate a surviving copy after metadata loss.
        if _digest(slot) != expected:
            raise ValueError("Recovery copy failed integrity verification.")
        with file_publication.publication_lock:
            if not storage.is_current_registration(session, item):
                return False
            _record(slot, run_id, None, expected)
        metadata = _read_record(slot)
    if _fingerprint(slot) != metadata["backup"] and _digest(slot) != metadata["sha256"]:
        raise ValueError("Recovery copy failed integrity verification.")
    target = _workspace_file(workspace, item.path)
    signature = _fingerprint(target)
    if signature is not None:
        if signature == metadata["source"]:
            return False
        try:
            if _digest(target) == metadata["sha256"]:
                return False
        except PermissionError:
            # The writer changed the mode. Restore from the private volume.
            pass

    with file_publication.staged_file(target, overwrite=True) as staged:
        if _digest(slot, copy_to=staged) != metadata["sha256"]:
            raise ValueError("Recovery copy failed integrity verification.")
        with file_publication.publication_lock:
            if not storage.is_current_registration(session, item):
                return False
            _workspace_file(workspace, item.path)
            _replace_damaged_path(staged, target)
            return True


def restore_changed_inputs(storage: FusionStorage, session: ChatSession, workspace: Path, run_id: str) -> bool:
    """Check each registration even if a different recovery copy is damaged."""
    run = storage.get_run(session.id, run_id)
    context = run.metadata.get("input_context") if run else None
    recovery = run.metadata.get("input_recovery") if run else None
    bound = {item["path"] for item in context["inputs"]} if context else set()
    items = session.files + [item for item in session.artifacts if item.path in bound]
    restored = False
    failures = 0
    for item in items:
        try:
            restored |= _restore_file(storage, session, item, workspace, run_id, recovery)
        except (OSError, ValueError, KeyError, TypeError, HTTPException):
            with file_publication.publication_lock:
                if not storage.is_current_registration(session, item):
                    continue
                # A metadata-only registration has no upload checksum. After a
                # failed recovery, pin its verified digest until the user replaces it.
                expected = recovery.get(_version(item)) if recovery else None
                if expected and not item.sha256 and item in session.files:
                    storage.add_file(session.id, replace(item, sha256=expected), kind="file")
            failures += 1
            _logger.exception("Could not restore registered input %s", item.id)
    if failures:
        raise ValueError(f"Input integrity check failed for {failures} file(s). Recovery incomplete.")
    return restored
