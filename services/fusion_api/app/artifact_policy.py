from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from services.fusion_api.app.main_models import StoredFile


def is_core_dump(path: Path) -> bool:
    """Recognize ELF ET_CORE bytes, regardless of filename or MIME type."""
    with path.open("rb") as handle:
        header = handle.read(18)
    if len(header) < 18 or header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        return False
    byteorder = "little" if header[5] == 1 else "big"
    return int.from_bytes(header[16:18], byteorder) == 4


def preview_kind(artifact: StoredFile) -> str:
    path = artifact.path.lower()
    mime_type = artifact.mime_type.lower()
    if mime_type.startswith("image/"):
        return "image"
    if path.endswith(".ipynb") or "ipynb" in mime_type:
        return "notebook"
    if path.endswith((".md", ".markdown")) or mime_type == "text/markdown":
        return "markdown"
    if path.endswith((".csv", ".tsv")) or mime_type in {"text/csv", "text/tab-separated-values"}:
        return "table"
    if mime_type == "application/pdf" or path.endswith(".pdf"):
        return "pdf"
    if mime_type == "text/html" or path.endswith((".html", ".htm")):
        return "html"
    return "file"


def is_text_preview(artifact: StoredFile) -> bool:
    mime_type = artifact.mime_type.lower()
    path = artifact.path.lower()
    return mime_type.startswith("text/") or path.endswith((".txt", ".md", ".markdown", ".json", ".log"))
