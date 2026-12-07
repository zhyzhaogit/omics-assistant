"""Inspect document-only skill libraries without executing or installing assets."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

CATALOG_NAME = "catalog.json"
_REFERENCE = re.compile(r"(?<![\w/])(?:\./)?(?:scripts|references|assets|resources)/[^\s`\"'<>\)\]\}]+")
_LICENSE = re.compile(r"^license:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_FRONTMATTER_NAME = re.compile(r"^name:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_FRONTMATTER_DESC = re.compile(r"^description:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_SHORT_DESC = re.compile(r"^\*\*Short Description\*\*:\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_MAX_DESCRIPTION_CHARS = 240


def safe_file(root: Path, relative: str) -> Path:
    """Reject symlinks as well as lexical and resolved path escapes."""
    parts = PurePosixPath(unquote(relative)).parts
    if not parts or PurePosixPath(relative).is_absolute() or any(part in {"..", ""} for part in parts):
        raise ValueError(f"Unsafe skill path: {relative}")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Unsafe skill symlink: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Unsafe skill path: {relative}")
    return path


def declared_license(content: str) -> dict:
    """Record an explicit metadata declaration, not software licenses in prose."""
    metadata = content.split("---", 2)[1] if content.startswith("---\n") and content.count("---") >= 2 else ""
    match = _LICENSE.search(metadata)
    declaration = match.group(1).strip().strip("\"'") if match else None
    return {"status": "declared" if declaration else "unknown", "declaration": declaration}


def document_record(root: Path, relative: str, *, source_root: Path | None = None, data: bytes | None = None) -> dict:
    path = safe_file(root, relative)
    data = path.read_bytes() if data is None else data
    content = data.decode("utf-8")
    references = []
    for reference in sorted(
        {unquote(item.rstrip(".,;:#").split("#", 1)[0]).removeprefix("./") for item in _REFERENCE.findall(content)}
    ):
        try:
            installed = safe_file(root, reference).is_file()
        except ValueError:
            installed = False
            if source_root is not None:
                raise
        source_present: bool | str = "unknown"
        if source_root is not None:
            source_present = safe_file(source_root, reference).is_file()
        references.append({"path": reference, "source_present": source_present, "installed_present": installed})
    return {
        "id": path.stem,
        "path": relative,
        "sha256": hashlib.sha256(data).hexdigest(),
        "source": None,
        "license": declared_license(content),
        "status": "readable_only",
        "provenance_status": "unrecorded",
        "references": references,
    }


def audit_catalog(directory: Path) -> dict:
    """Read actual bytes; stale metadata cannot attest changed documents."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Skill library must be a real directory")
    manifest_path = safe_file(directory, CATALOG_NAME)
    stored = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("schema_version") != 1 or not isinstance(manifest.get("documents"), list):
            raise ValueError("Unsupported skill catalog")
        for record in manifest["documents"]:
            if not isinstance(record, dict) or not isinstance(record.get("id"), str) or record["id"] in stored:
                raise ValueError("Invalid or duplicate skill catalog record")
            stored[record["id"]] = record
    documents = []
    for path in sorted(directory.glob("*.md")):
        if path.stem.isupper():
            continue
        record = document_record(directory, path.name)
        previous = stored.get(record["id"])
        if previous:
            if previous.get("sha256") == record["sha256"] and previous.get("path") == record["path"]:
                record["source"] = previous.get("source")
                record["provenance_status"] = "recorded"
                source_refs = {
                    item["path"]: item.get("source_present", "unknown") for item in previous.get("references", [])
                }
                for reference in record["references"]:
                    reference["source_present"] = source_refs.get(reference["path"], "unknown")
            else:
                record["provenance_status"] = "content_changed"
        documents.append(record)
    return {"schema_version": 1, "installation_mode": "documents_only", "documents": documents}


def _extract_skill_summary(doc_id: str, content: str) -> dict[str, str]:
    """Extract a read-only display name and short description from a skill markdown file."""
    frontmatter = ""
    body = content
    if content.startswith("---\n") and content.count("---") >= 2:
        parts = content.split("---", 2)
        frontmatter = parts[1]
        body = parts[2]

    name: str | None = None
    body_lines = body.splitlines()
    title_index = -1
    for idx, line in enumerate(body_lines):
        stripped = line.strip()
        if stripped.startswith("# "):
            name = stripped[2:].strip()
            title_index = idx
            break
    if not name:
        fm_name = _FRONTMATTER_NAME.search(frontmatter)
        name = fm_name.group(1).strip().strip("\"'") if fm_name else doc_id

    description = ""
    short_desc = _SHORT_DESC.search(body)
    if short_desc:
        description = short_desc.group(1).strip()
    else:
        fm_desc = _FRONTMATTER_DESC.search(frontmatter)
        if fm_desc:
            description = fm_desc.group(1).strip().strip("\"'")

    if not description:
        paragraph: list[str] = []
        for line in body_lines[title_index + 1 :]:
            stripped = line.strip()
            if not stripped:
                if paragraph:
                    break
                continue
            if stripped.startswith("#"):
                break
            if stripped == "---":
                if paragraph:
                    break
                continue
            paragraph.append(stripped)
        description = " ".join(paragraph)

    description = " ".join(description.split())
    if len(description) > _MAX_DESCRIPTION_CHARS:
        description = description[: _MAX_DESCRIPTION_CHARS - 1].rstrip() + "…"
    return {"name": name or doc_id, "description": description}


def summarize_catalog(directory: Path) -> dict[str, object]:
    """Return a read-only count and list of {name, description} for a skill directory."""
    directory = Path(directory)
    audit = audit_catalog(directory)
    items: list[dict[str, str]] = []
    for record in audit["documents"]:
        path = safe_file(directory, record["path"])
        content = path.read_text(encoding="utf-8", errors="replace")
        items.append(_extract_skill_summary(record["id"], content))
    return {"count": len(items), "items": items}
