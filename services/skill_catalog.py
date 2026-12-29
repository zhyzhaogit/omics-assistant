"""Inspect document-only skill libraries without executing or installing assets."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

DEFAULT_SKILL_DIR = Path(__file__).resolve().parents[1] / "omics_assistant" / "skills" / "library"
CATALOG_NAME = "catalog.json"
_REFERENCE = re.compile(r"(?<![\w/])(?:\./)?(?:scripts|references|assets|resources)/[^\s`\"'<>\)\]\}]+")
_LICENSE = re.compile(r"^license:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_FRONTMATTER_NAME = re.compile(r"^name:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_FRONTMATTER_DESC = re.compile(r"^description:\s*([^\n]+)$", re.MULTILINE | re.IGNORECASE)
_SHORT_DESC = re.compile(r"^\*\*Short Description\*\*:\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_GUIDE_FIELD = re.compile(r"^(aliases|scope|requirements|version|test_status):[ \t]*(.*)$", re.MULTILINE)
_MAX_DESCRIPTION_CHARS = 240


def skill_catalog_root() -> Path:
    configured = os.environ.get("BIOMNI_KNOW_HOW_DIR", "").strip()
    return Path(configured) if configured else DEFAULT_SKILL_DIR


def safe_file(root: Path, relative: str) -> Path:
    """Reject symlinks as well as lexical and resolved path escapes."""
    decoded = PurePosixPath(unquote(relative))
    if root.is_symlink() or not decoded.parts or decoded.is_absolute() or ".." in decoded.parts:
        raise ValueError(f"Unsafe skill path: {relative}")
    path = root
    for part in decoded.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"Unsafe skill symlink: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Unsafe skill path: {relative}")
    return path


def _split_document(content: str) -> tuple[str, str]:
    normalized = content.replace("\r\n", "\n")
    if normalized.startswith("---\n"):
        metadata, delimiter, body = normalized[4:].partition("\n---\n")
        if delimiter:
            return metadata, body.strip()
    return "", content.strip()


def declared_license(content: str) -> dict:
    """Record an explicit metadata declaration, not software licenses in prose."""
    metadata, _ = _split_document(content)
    match = _LICENSE.search(metadata)
    declaration = match.group(1).strip().strip("\"'") if match else None
    return {"status": "declared" if declaration else "unknown", "declaration": declaration}


def guide_fields(content: str) -> dict[str, str]:
    """Read the single-line fields used by the bundled guides and catalog checks."""
    header, _ = _split_document(content)
    return {key: value.strip().strip("\"'") for key, value in _GUIDE_FIELD.findall(header)}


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
        # The reader decodes URL escapes. Do not advertise ambiguous literal filenames.
        if unquote(rel.as_posix()) != rel.as_posix() or any(
            part.startswith(".") or part == "__pycache__" for part in rel.parts
        ):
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


def audit_catalog(directory: Path, *, include_content: bool = False, only_ids: set[str] | None = None) -> dict:
    """Read actual bytes across standalone *.md files and directory-bundle skills (**/SKILL.md)."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Skill library must be a real directory")
    manifest_path = safe_file(directory, CATALOG_NAME)
    stored = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("schema_version") != 1
            or not isinstance(manifest.get("documents"), list)
        ):
            raise ValueError("Unsupported skill catalog")
        for record in manifest["documents"]:
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                raise ValueError("Invalid skill catalog record")
            if only_ids is not None and record["id"] not in only_ids:
                continue
            if record["id"] in stored:
                raise ValueError("Invalid or duplicate skill catalog record")
            source = record.get("source")
            if source is not None and (
                not isinstance(source, dict)
                or any(
                    key in source and not isinstance(source[key], str)
                    for key in ("author", "origin", "version", "test_status")
                )
            ):
                raise ValueError(f"Invalid attribution for skill {record['id']}")
            if not isinstance(record.get("references", []), list):
                raise ValueError("Invalid skill catalog references")
            stored[record["id"]] = record
    documents = []
    seen_ids: dict[str, str] = {}

    def add_document(relative: str, skill_id: str, bundle_root: Path | None = None) -> dict:
        if skill_id in seen_ids:
            raise ValueError(f"Duplicate skill ID {skill_id}: {seen_ids[skill_id]} and {relative}")
        if skill_id.startswith("custom:"):
            raise ValueError(f"Invalid reserved skill ID: {skill_id}")
        path = safe_file(directory, relative)
        if path.relative_to(directory).as_posix() != relative:
            raise ValueError(f"Invalid skill filename: {relative}")
        data = path.read_bytes()
        record = document_record(directory, relative, data=data, doc_id=skill_id, bundle_root=bundle_root)
        previous = stored.get(skill_id)
        if previous:
            if previous.get("sha256") == record["sha256"] and previous.get("path") == relative:
                if isinstance(previous.get("source"), dict):
                    record["source"] = previous["source"]
                    record["provenance_status"] = "recorded"
                source_refs = {}
                for item in previous.get("references", []):
                    if isinstance(item, dict) and isinstance(item.get("path"), str):
                        key = item["path"]
                        # Ambiguous entries cannot establish ownership of a resource.
                        source_refs[key] = item if key not in source_refs else {}
                for reference in record["references"]:
                    entry = source_refs.get(reference["path"], {})
                    reference["source_present"] = entry.get("source_present", "unknown")
                    digest = entry.get("sha256")
                    if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
                        reference["catalog_sha256"] = digest
            else:
                record["provenance_status"] = "content_changed"
        if include_content:
            record["content"] = data.decode("utf-8")
        seen_ids[skill_id] = relative
        documents.append(record)
        return record

    for path in sorted(directory.glob("*.md")):
        if only_ids is not None and path.stem not in only_ids:
            continue
        if path.stem.isupper() or path.name.startswith(".") or not path.is_file():
            continue
        add_document(path.name, path.stem)

    has_bundles = False
    for skill_md in sorted(directory.rglob("SKILL.md")):
        if only_ids is not None and skill_md.parent.name not in only_ids:
            continue
        if skill_md.is_symlink() or not skill_md.is_file():
            continue
        rel_skill = skill_md.relative_to(directory)
        if any(part.startswith(".") or part == "__pycache__" for part in rel_skill.parts):
            continue
        bundle_root = skill_md.parent
        skill_id = bundle_root.name
        rel_bundle = bundle_root.relative_to(directory)
        record = add_document(rel_skill.as_posix(), skill_id, bundle_root)
        record["bundle_dir"] = rel_bundle.as_posix()
        record["category"] = _format_category_label(rel_bundle.parts[-2]) if len(rel_bundle.parts) >= 2 else "General"
        record["scripts"] = _list_bundle_subfiles(bundle_root, "scripts")
        record["references_files"] = _list_bundle_subfiles(bundle_root, "references")
        record["assets"] = _list_bundle_subfiles(bundle_root, "assets")
        has_bundles = True

    mode = "bundles_and_documents" if has_bundles else "documents_only"
    return {"schema_version": 1, "installation_mode": mode, "documents": documents}


def _extract_skill_summary(doc_id: str, content: str) -> dict[str, str]:
    """Extract a read-only display name and short description from a skill markdown file."""
    frontmatter, body = _split_document(content)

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


def load_skill_documents(directory: Path | None = None, *, only_ids: set[str] | None = None) -> dict[str, dict]:
    """Build a fresh run or API snapshot from the same bytes used for the audit."""
    root = directory if directory is not None else skill_catalog_root()
    documents = {}
    for record in audit_catalog(root, include_content=True, only_ids=only_ids)["documents"]:
        skill_id = record["id"]
        content = record["content"]
        _, body = _split_document(content)
        fields = guide_fields(content)
        source = record["source"] or {}
        metadata = {
            "source": "builtin",
            "provenance_status": record["provenance_status"],
            "license": record["license"],
            "sha256": record["sha256"],
            "version": source.get("version"),
            "test_status": source.get("test_status", "unknown"),
            "provenance": source.get("origin"),
            "aliases": [s.strip() for s in fields.get("aliases", "").split(",") if s.strip()],
            "scope": fields.get("scope", ""),
            "requirements": fields.get("requirements", ""),
        }
        bundle = record.get("bundle_dir")
        documents[skill_id] = {
            "id": skill_id,
            **_extract_skill_summary(skill_id, content),
            "category": record.get("category", "General"),
            "catalog_source": source,
            "document_path": record["path"],
            "content": content,
            "content_without_metadata": body,
            "filepath": str(root / record["path"]),
            "metadata": metadata,
            "bundle_dir": bundle,
            "skill_dir": str(root / bundle) if bundle else None,
            "scripts": record.get("scripts", []),
            "references": record.get("references_files", []),
            "assets": record.get("assets", []),
        }
        hashes = {ref["path"]: ref["catalog_sha256"] for ref in record["references"] if "catalog_sha256" in ref}
        if hashes:
            documents[skill_id]["catalog_resource_hashes"] = hashes
    return documents


def _enabled_builtin_documents(overrides: dict[str, bool], directory: Path | None = None) -> dict[str, dict]:
    try:
        documents = load_skill_documents(directory)
    except (ValueError, OSError):
        return {}
    return {sid: doc for sid, doc in documents.items() if overrides.get(sid, True)}


def enabled_builtin_skill_ids(overrides: dict[str, bool]) -> set[str]:
    """Resolve requested IDs against the current installed catalog and user switches."""
    return set(_enabled_builtin_documents(overrides))


def summarize_catalog(
    directory: Path | None = None, *, overrides: dict[str, bool] | None = None, user_skills: list[dict] | None = None
) -> dict[str, object]:
    """Expose only enabled skill names and descriptions from one user's snapshot."""
    documents = _enabled_builtin_documents(overrides or {}, directory)
    items = [{"name": doc["name"], "description": doc["description"]} for doc in documents.values()]
    items.extend(
        {"name": skill["name"], "description": skill["description"]}
        for skill in user_skills or ()
        if skill["enabled"] and skill["content"].strip()
    )
    return {"count": len(items), "items": items}
