from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import StoredFile

_CODE_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".r": "r",
    ".sh": "bash",
    ".bash": "bash",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".sql": "sql",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".css": "css",
    ".xml": "xml",
}


def is_core_dump(path: Path) -> bool:
    """Recognize ELF ET_CORE bytes, regardless of filename or MIME type."""
    with path.open("rb") as handle:
        header = handle.read(18)
    if len(header) < 18 or header[:4] != b"\x7fELF" or header[5] not in (1, 2):
        return False
    byteorder = "little" if header[5] == 1 else "big"
    return int.from_bytes(header[16:18], byteorder) == 4


def code_language(artifact: StoredFile) -> tuple[str | None, str | None]:
    """Return `(language, extension)` for recognized code/structured-config files."""
    ext = Path(artifact.path).suffix.lower() or Path(artifact.name).suffix.lower()
    language = _CODE_EXTENSIONS.get(ext)
    if language is not None:
        return language, ext
    mime_type = artifact.mime_type.lower()
    if mime_type == "application/json":
        return "json", ext or ".json"
    if mime_type in {"text/x-python", "application/x-python-code"}:
        return "python", ext or ".py"
    if mime_type in {"text/x-r-source", "text/x-r"}:
        return "r", ext or ".r"
    if mime_type in {"application/x-sh", "text/x-shellscript"}:
        return "bash", ext or ".sh"
    if mime_type in {"application/x-yaml", "text/yaml"}:
        return "yaml", ext or ".yaml"
    return None, None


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
    if code_language(artifact)[0] is not None:
        return "code"
    return "file"


def is_text_preview(artifact: StoredFile) -> bool:
    mime_type = artifact.mime_type.lower()
    path = artifact.path.lower()
    if mime_type == "text/html" or path.endswith((".html", ".htm")):
        return False
    return (
        mime_type.startswith("text/")
        or path.endswith((".txt", ".md", ".markdown", ".json", ".log"))
        or code_language(artifact)[0] is not None
    )
