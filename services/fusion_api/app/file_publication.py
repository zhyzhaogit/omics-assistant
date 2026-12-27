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

if TYPE_CHECKING:
    from collections.abc import Iterator


publication_lock = RLock()
STAGING_PREFIX = ".upload-"


@contextmanager
def staged_file(destination: Path, *, overwrite: bool = False) -> Iterator[Path]:
    if not overwrite and destination.exists():
        raise HTTPException(status_code=409, detail="File already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=STAGING_PREFIX) as directory:
        yield Path(directory) / "payload"


@contextmanager
def publish_file(staged: Path, destination: Path, *, overwrite: bool = False) -> Iterator[None]:
    """Keep the critical section synchronous and short. Roll back on a failed database write."""
    with publication_lock:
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


def copy_to_stage(source: Path, staged: Path) -> int:
    if not source.is_file() or source.is_symlink():
        raise HTTPException(status_code=404, detail="Source file not found")
    with source.open("rb") as reader, staged.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
    return staged.stat().st_size
