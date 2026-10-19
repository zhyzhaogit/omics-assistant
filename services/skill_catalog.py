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
    for reference in sorted({unquote(item.rstrip(".,;:#").split("#", 1)[0]).removeprefix("./") for item in _REFERENCE.findall(content)}):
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
        "id": path.stem, "path": relative,
        "sha256": hashlib.sha256(data).hexdigest(), "source": None,
        "license": declared_license(content), "status": "readable_only",
        "provenance_status": "unrecorded", "references": references,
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
                source_refs = {item["path"]: item.get("source_present", "unknown") for item in previous.get("references", [])}
                for reference in record["references"]:
                    reference["source_present"] = source_refs.get(reference["path"], "unknown")
            else:
                record["provenance_status"] = "content_changed"
        documents.append(record)
    return {"schema_version": 1, "installation_mode": "documents_only", "documents": documents}
