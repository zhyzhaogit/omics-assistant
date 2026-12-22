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


def _format_category_label(raw: str) -> str:
    return " ".join(part.capitalize() for part in raw.replace("_", "-").split("-") if part)


def _list_bundle_subfiles(bundle_root: Path, subdir: str) -> list[str]:
    target = bundle_root / subdir
    if not target.is_dir() or target.is_symlink():
        return []
    files: list[str] = []
    for item in sorted(target.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        rel = item.relative_to(bundle_root)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        files.append(rel.as_posix())
    return files


def document_record(
    root: Path,
    relative: str,
    *,
    source_root: Path | None = None,
    data: bytes | None = None,
    doc_id: str | None = None,
    bundle_root: Path | None = None,
) -> dict:
    path = safe_file(root, relative)
    data = path.read_bytes() if data is None else data
    content = data.decode("utf-8", errors="replace")
    ref_root = bundle_root if bundle_root is not None else root
    references = []
    for reference in sorted(
        {unquote(item.rstrip(".,;:#").split("#", 1)[0]).removeprefix("./") for item in _REFERENCE.findall(content)}
    ):
        try:
            installed = safe_file(ref_root, reference).is_file()
        except ValueError:
            installed = False
            if source_root is not None:
                raise
        source_present: bool | str = "unknown"
        if source_root is not None:
            source_present = safe_file(source_root, reference).is_file()
        references.append({"path": reference, "source_present": source_present, "installed_present": installed})
    return {
        "id": doc_id or path.stem,
        "path": relative,
        "sha256": hashlib.sha256(data).hexdigest(),
        "source": None,
        "license": declared_license(content),
        "status": "bundle_readonly" if bundle_root is not None else "readable_only",
        "provenance_status": "unrecorded",
        "references": references,
    }


def audit_catalog(directory: Path) -> dict:
    """Read actual bytes across standalone *.md files and directory-bundle skills (**/SKILL.md)."""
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
    seen_ids: set[str] = set()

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
        seen_ids.add(record["id"])
        documents.append(record)

    has_bundles = False
    for skill_md in sorted(directory.rglob("SKILL.md")):
        if skill_md.is_symlink() or not skill_md.is_file():
            continue
        rel_skill = skill_md.relative_to(directory)
        if any(part.startswith(".") or part == "__pycache__" for part in rel_skill.parts):
            continue
        bundle_root = skill_md.parent
        skill_id = bundle_root.name
        if not skill_id or skill_id in seen_ids:
            continue
        rel_bundle = bundle_root.relative_to(directory)
        record = document_record(
            directory,
            rel_skill.as_posix(),
            doc_id=skill_id,
            bundle_root=bundle_root,
        )
        record["bundle_dir"] = rel_bundle.as_posix()
        record["category"] = (
            _format_category_label(rel_bundle.parts[-2]) if len(rel_bundle.parts) >= 2 else "Built-in Know-How"
        )
        record["scripts"] = _list_bundle_subfiles(bundle_root, "scripts")
        record["references_files"] = _list_bundle_subfiles(bundle_root, "references")
        record["assets"] = _list_bundle_subfiles(bundle_root, "assets")
        has_bundles = True
        seen_ids.add(skill_id)
        documents.append(record)

    mode = "bundles_and_documents" if has_bundles else "documents_only"
    return {"schema_version": 1, "installation_mode": mode, "documents": documents}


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
