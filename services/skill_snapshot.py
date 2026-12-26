"""Bind an approval to its run's visible catalog, keeping bodies off the event stream."""

from __future__ import annotations

import base64
import hashlib
import json
from contextvars import ContextVar
from typing import TYPE_CHECKING

from services.skill_catalog import load_skill_documents, safe_file, skill_catalog_root

if TYPE_CHECKING:
    from pathlib import Path

# Private API-to-runtime transport. The adapter receives only the ordinary task context.
DOCUMENTS_KEY = "_run_skill_documents"
run_documents: ContextVar[dict[str, dict] | None] = ContextVar("run_documents", default=None)
# Match the maximum prefix consumed by RunSkillView.read, even for a large bundle.
_RESOURCE_PREFIX = 64_000 * 4 + 1
# Per-run wire budget for the private documents, custom content and binding.
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


def frozen_resource(doc: dict, relative: str) -> tuple[bytes, int, str] | None:
    resources = doc.get("_resources")
    if resources is None:
        return None
    if relative not in resources:
        raise ValueError("Resource outside frozen skill catalog")
    item = resources[relative]
    return base64.b64decode(item["prefix"], validate=True), item["size"], item["sha256"]


def _freeze_resource(bundle: Path, relative: str, remaining: int) -> dict:
    target = safe_file(bundle, relative)
    if target.relative_to(bundle).as_posix() != relative or not target.is_file():
        raise ValueError("Invalid skill resource")
    if target.stat().st_size > remaining:
        raise SkillSnapshotTooLarge("Skill resources exceed the 8 MiB read limit.")
    with target.open("rb") as stream:
        prefix = stream.read(min(_RESOURCE_PREFIX, remaining + 1))
        digest = hashlib.sha256(prefix)
        # Recheck at the read boundary in case a resource grew after stat().
        while stream.tell() <= remaining:
            block = stream.read(min(_RESOURCE_PREFIX, remaining - stream.tell() + 1))
            if not block:
                break
            digest.update(block)
        if stream.tell() > remaining:
            raise SkillSnapshotTooLarge("Skill resources exceed the 8 MiB read limit.")
        return {
            "prefix": base64.b64encode(prefix).decode("ascii"),
            "size": stream.tell(),
            "sha256": digest.hexdigest(),
        }


class SkillSnapshotTooLarge(ValueError):
    """The frozen skill payload exceeds the per-run transport budget."""


def _encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _check_size(size: int) -> None:
    if size > MAX_SNAPSHOT_BYTES:
        raise SkillSnapshotTooLarge("Skill snapshot exceeds the 8 MiB transport limit.")


def _entry_bytes(key: str, value: dict, *, first: bool) -> int:
    """Bytes added to an existing JSON object, including colon and optional comma."""
    return len(_encode(key)) + len(_encode(value)) + (1 if first else 2)


def _skill_manifest(context: dict, documents: dict) -> dict:
    """Bind the exact private delivery and selection without consulting a local catalog."""
    ids = list(documents)  # Canonical JSON sorts object keys, but catalog order matters.
    payload = _encode({DOCUMENTS_KEY: documents, "custom_skills": context.get("custom_skills", [])})
    selection = {
        "ids": ids,
        "explicit": context.get("skill_selection_explicit", False),
        "selected": context.get("selected_skill_ids", []),
        "invalid": context.get("invalid_selected_skills", []),
        "disabled": context.get("disabled_builtin_skill_ids", []),
    }
    digest = hashlib.sha256(payload)
    digest.update(_encode(selection))
    manifest = {"ids": ids, "sha256": digest.hexdigest()}
    _check_size(len(payload) + _entry_bytes("skill_snapshot", manifest, first=False))
    return manifest


def verify_skill_snapshot(context: dict, expected: object) -> None:
    documents = context.get(DOCUMENTS_KEY)
    if not isinstance(documents, dict) or any(
        not isinstance(doc, dict)
        or doc.get("id") != sid
        or not isinstance(doc.get("content"), str)
        or not isinstance(doc.get("_resources"), dict)
        for sid, doc in documents.items()
    ):
        raise ValueError("Missing or inconsistent frozen skill documents")
    if _skill_manifest(context, documents) != expected:
        raise ValueError("Skill version conflict")


def prepare_skills(context: dict, expected: dict | None = None, *, catalog: dict | None = None) -> tuple[dict, dict]:
    """Return a durable digest manifest and a single-use, JSON-safe runtime view."""
    root = skill_catalog_root()
    disabled = set(context.get("disabled_builtin_skill_ids", []))
    if expected is not None:
        ids = expected["ids"]
        if not isinstance(ids, list) or any(not isinstance(sid, str) or sid in disabled for sid in ids):
            raise ValueError("Invalid skill IDs")
        catalog = load_skill_documents(root, only_ids=set(ids)) if ids else {}
        if set(catalog) != set(ids):
            raise ValueError("Missing skill version")
    else:
        if catalog is None:
            catalog = load_skill_documents(root)
        ids = [sid for sid in catalog if sid not in disabled]

    documents = {}
    custom = context.get("custom_skills", [])
    # Count each encoded entry once, including the key, colon and separators.
    size = len(_encode({DOCUMENTS_KEY: {}, "custom_skills": custom}))
    remaining = MAX_SNAPSHOT_BYTES
    _check_size(size)
    for sid in ids:
        doc = catalog[sid].copy()
        # Frozen reads use relative catalog paths, independent of the API worker's mount.
        doc["filepath"] = doc.get("document_path")
        doc["skill_dir"] = doc.get("bundle_dir")
        resources = {}
        size += _entry_bytes(sid, {**doc, "_resources": {}}, first=not documents)
        _check_size(size)
        if doc.get("bundle_dir"):
            bundle = safe_file(root, doc["bundle_dir"])
            for key in ("scripts", "references", "assets"):
                for relative in doc[key]:
                    resource = _freeze_resource(bundle, relative, remaining)
                    remaining -= resource["size"]
                    size += _entry_bytes(relative, resource, first=not resources)
                    _check_size(size)
                    resources[relative] = resource
        documents[sid] = {**doc, "_resources": resources}

    manifest = _skill_manifest(context, documents)
    if expected is not None and manifest != expected:
        raise ValueError("Skill version conflict")
    return manifest, documents
