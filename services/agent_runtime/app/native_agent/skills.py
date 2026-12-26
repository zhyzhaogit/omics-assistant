"""Progressive on-demand access to Omics Assistant skills and per-user documents."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Protocol

from services.skill_catalog import load_skill_documents, safe_file, skill_catalog_root
from services.skill_snapshot import run_documents

_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")
_COMMON = frozenset(
    "an and are as at be between by can could do does for from has have how in into is it its may my of on or our "
    "should than that the these this to two was we were what when which will with would you your".split()
)
_MAX_L1_DESC_CHARS = 120
_MAX_L2_BODY_CHARS = 32_000
_MAX_L3_FILE_CHARS = 64_000
_MAX_L3_FILE_BYTES = _MAX_L3_FILE_CHARS * 4 + 1
_MAX_L1_CATALOG_ITEMS = 120


def _normalize(text: str) -> str:
    return " ".join(_TOKEN_RE.findall(unicodedata.normalize("NFKC", text).casefold()))


def _terms(text: str) -> set[str]:
    """Keep English words whole and allow matching inside unsegmented Chinese questions."""
    words = set()
    for word in text.split():
        if word in _COMMON or (len(word) < 2 and word != "r"):
            continue
        if word.isascii():
            # Match "donor" with "donors" while keeping e.g. "analysis" and "omics" intact.
            if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is", "ics")):
                word = word[:-1]
            words.add(word)
        else:
            words.update(word[i : i + 2] for i in range(len(word) - 1))
    return words


def _matches_phrase(phrase: str, query: str) -> bool:
    if phrase.isascii():
        return f" {phrase} " in f" {query} "
    return phrase in query


def _compact_desc(text: Any, *, max_chars: int = _MAX_L1_DESC_CHARS) -> str:
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + "…"


class SkillSource(Protocol):
    know_how_dir: str
    documents: dict[str, dict[str, Any]]


class SkillRegistry:
    """Read-only progressive skill store implementing L1 index, L2 body, and L3 subfiles."""

    def __init__(self, loader: SkillSource | None = None, *, know_how_dir: str | None = None) -> None:
        self._loader = loader
        self.know_how_dir = str(loader.know_how_dir if loader else know_how_dir or skill_catalog_root())

    def build_run_view(self, task_context: dict[str, Any] | None = None) -> tuple[RunSkillView, list[dict[str, Any]]]:
        """Construct an immutable per-run skill view without mutating shared base docs."""
        # The runtime shares registries across runs. A new install takes effect on the next run.
        documents = run_documents.get()
        if documents is None:
            try:
                documents = self._loader.documents if self._loader else load_skill_documents(Path(self.know_how_dir))
            except (ValueError, OSError):
                documents = {}
        if not task_context:
            return RunSkillView(documents, self.know_how_dir), []

        disabled = {
            str(item).strip() for item in (task_context.get("disabled_builtin_skill_ids") or []) if str(item).strip()
        }
        custom_skills = [
            item
            for item in (task_context.get("custom_skills") or [])
            if isinstance(item, dict)
            and item.get("enabled", True)
            and str(item.get("id") or "").strip().startswith("custom:")
            and str(item.get("content") or "").strip()
        ]
        selected_order: list[str] = []
        seen: set[str] = set()
        for item in task_context.get("selected_skill_ids") or []:
            sid = str(item).strip()
            if sid and sid not in seen:
                seen.add(sid)
                selected_order.append(sid)

        filtered = {doc_id: doc for doc_id, doc in documents.items() if doc_id not in disabled}
        custom_docs: list[dict[str, Any]] = []
        for skill in custom_skills:
            sid = str(skill["id"]).strip()
            name = str(skill.get("name") or sid).strip()
            desc = str(skill.get("description") or "").strip()
            content = str(skill["content"])
            doc_entry: dict[str, Any] = {
                "id": sid,
                "name": name,
                "description": desc,
                "content": content,
                "content_without_metadata": content,
                "filepath": None,
                "category": "Custom",
                "metadata": {"source": "custom"},
            }
            filtered[sid] = doc_entry
            custom_docs.append(doc_entry)

        if selected_order or task_context.get("skill_selection_explicit"):
            preloaded = [filtered[sid] for sid in selected_order if sid in filtered]
        else:
            preloaded = custom_docs

        return RunSkillView(filtered, self.know_how_dir), preloaded


class RunSkillView:
    """Per-run isolated view over active built-in and custom skills."""

    def __init__(self, documents: dict[str, dict[str, Any]], know_how_dir: str) -> None:
        self.documents = dict(documents)
        self.know_how_dir = know_how_dir

    def format_l1_index(self, *, max_items: int = _MAX_L1_CATALOG_ITEMS) -> str:
        """Render a compact L1 index (ID, category, short description, resource flags)."""
        if not self.documents:
            return ""
        if len(self.documents) > 12 and max_items == _MAX_L1_CATALOG_ITEMS:
            counts = Counter(str(doc.get("category") or "general") for doc in self.documents.values())
            summary = ", ".join(f"{cat} ({n})" for cat, n in sorted(counts.items()))
            return (
                f"{len(self.documents)} enabled guides: {summary}.\n"
                "Use search_skills with Chinese or English method names and data types, then read_skill for the "
                "matching method. Only load relevant guides. A guide does not attest to an installed package."
            )
        lines: list[str] = []
        for doc_id in sorted(self.documents)[:max_items]:
            doc = self.documents[doc_id]
            cat = str(doc.get("category") or "general").strip()
            desc = _compact_desc(doc.get("description") or doc.get("name") or doc_id)
            extras: list[str] = []
            for key, label in (("scripts", "scripts"), ("references", "refs"), ("assets", "assets")):
                items = doc.get(key)
                if isinstance(items, list) and items:
                    extras.append(f"{len(items)}{label[0]}")
            extra_tag = f" [{','.join(extras)}]" if extras else ""
            lines.append(f"- `{doc_id}` ({cat}){extra_tag}: {desc}")
        if len(self.documents) > max_items:
            lines.append(f"- ... (+{len(self.documents) - max_items} more; use `search_skills` to find them)")
        return "\n".join(lines)

    def search(self, query: str, *, category: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
        """Rank active skills by lexical overlap against ID, name, category, and description (L1)."""
        capped_limit = max(1, min(int(limit or 8), 25))
        raw_query = (query or "").strip().casefold()
        q_norm = _normalize(raw_query)
        q_tokens = _terms(q_norm)
        cat_norm = (category or "").strip().lower()
        scored: list[tuple[float, str, dict[str, Any]]] = []

        for doc_id, doc in self.documents.items():
            doc_cat = str(doc.get("category") or "general").strip()
            if cat_norm and cat_norm not in doc_cat.lower():
                continue
            name = str(doc.get("name") or doc_id)
            desc = str(doc.get("description") or "")
            if not raw_query:
                scored.append((1.0, doc_id, doc))
                continue
            if raw_query == doc_id.casefold():
                scored.append((10000.0, doc_id, doc))
                continue
            if not q_norm:
                continue
            aliases = {_normalize(label) for label in doc.get("metadata", {}).get("aliases", [])}
            aliases.discard("")
            phrases = [label for label in aliases if _matches_phrase(label, q_norm)]
            title = _normalize(f"{doc_id} {name}")
            summary = _normalize(desc)
            score = 80.0 if q_norm in aliases else 0.0
            score += sum(10 + min(len(label), 18) for label in phrases)
            if _matches_phrase(q_norm, title):
                score += 30.0
            if _matches_phrase(q_norm, summary):
                score += 10.0
            score += 5 * len(q_tokens & _terms(title))
            score += 3 * len(q_tokens & _terms(" ".join(aliases)))
            score += 2 * len(q_tokens & _terms(summary))
            score += len(q_tokens & _terms(_normalize(doc_cat)))
            if score > 0:
                scored.append((score, doc_id, doc))

        scored.sort(key=lambda item: (-item[0], item[1]))
        results: list[dict[str, Any]] = []
        for score, doc_id, doc in scored[:capped_limit]:
            results.append(
                {
                    "id": doc_id,
                    "name": str(doc.get("name") or doc_id),
                    "category": str(doc.get("category") or "general"),
                    "description": _compact_desc(doc.get("description") or "", max_chars=240),
                    "scope": doc.get("metadata", {}).get("scope", ""),
                    "requirements": doc.get("metadata", {}).get("requirements", ""),
                    "scripts": list(doc.get("scripts") or []),
                    "references": list(doc.get("references") or []),
                    "assets": list(doc.get("assets") or []),
                    "score": round(score, 2),
                }
            )
        return results

    def read(self, skill_id: str, *, resource_path: str | None = None) -> tuple[str, dict[str, Any] | None]:
        """Load L2 SKILL.md body or an L3 bundle subfile safely.

        Returns ``(text_for_model, doc_for_provenance)``. On validation or lookup
        failure, returns an explanatory message with ``doc_for_provenance=None``.
        """
        import hashlib

        from services.agent_runtime.app.provenance import skill_delivery
        from services.skill_snapshot import frozen_resource

        sid = (skill_id or "").strip()
        if not sid:
            return "ERROR: skill_id is required.", None
        doc = self.documents.get(sid)
        if doc is None:
            suggestions = self.search(sid, limit=3)
            hint = (
                " Closest matches: " + ", ".join(item["id"] for item in suggestions)
                if suggestions
                else " Call `search_skills` to list available skill IDs."
            )
            return f"ERROR: Unknown skill_id `{sid}`.{hint}", None

        rel = (resource_path or "").strip()
        if not rel:
            body = str(doc.get("content_without_metadata", doc.get("content", ""))).strip()
            truncated = len(body) > _MAX_L2_BODY_CHARS
            body = body[:_MAX_L2_BODY_CHARS]
            provenance_doc = skill_delivery(doc, "read", body, truncated=truncated)
            if truncated:
                body += "\n... [SKILL.md truncated; inspect specific L3 files if needed]"
            subfiles_lines: list[str] = []
            for key, label in (("scripts", "scripts"), ("references", "references"), ("assets", "assets")):
                entries = doc.get(key)
                if isinstance(entries, list) and entries:
                    shown = ", ".join(entries[:25])
                    more = f" (+{len(entries) - 25} more)" if len(entries) > 25 else ""
                    subfiles_lines.append(f"- {label}: {shown}{more}")
            header = f"# Skill: {doc.get('name') or sid} (`{sid}`)\n\n"
            provenance_doc["_body_span"] = (len(header), len(header) + min(len(body), _MAX_L2_BODY_CHARS))
            if subfiles_lines:
                bundle_section = (
                    "\n\n## Available Bundle Resources (L3 — load via `read_skill(skill_id, resource_path)`)\n"
                    + "\n".join(subfiles_lines)
                )
            else:
                bundle_section = ""
            return f"{header}{body}{bundle_section}", provenance_doc

        skill_dir_raw = doc.get("skill_dir")
        if not skill_dir_raw:
            return f"ERROR: Skill `{sid}` is a standalone document with no bundle resource `{rel}`.", None
        if not any(rel in doc.get(key, []) for key in ("scripts", "references", "assets")):
            return f"ERROR: Unknown resource `{rel}` for skill `{sid}`.", None
        try:
            frozen = frozen_resource(doc, rel)
            if frozen is not None:
                raw_bytes, file_size, resource_sha256 = frozen
            else:
                root = Path(self.know_how_dir)
                relative = Path(skill_dir_raw).relative_to(root)
                bundle_root = safe_file(root, relative.as_posix()) if relative.parts else root
                target = safe_file(bundle_root, rel)
                if target.relative_to(bundle_root).as_posix() != rel:
                    return f"ERROR: Invalid resource path `{rel}`.", None
                if not target.is_file():
                    return f"ERROR: Resource `{rel}` was not found inside skill `{sid}`.", None
                with target.open("rb") as fh:
                    raw_bytes = fh.read(_MAX_L3_FILE_BYTES)
                    digest = hashlib.sha256(raw_bytes)
                    while chunk := fh.read(_MAX_L3_FILE_BYTES):
                        digest.update(chunk)
                    file_size = fh.tell()
                    resource_sha256 = digest.hexdigest()
        except (ValueError, OSError):
            return f"ERROR: Unable to read `{rel}` in skill `{sid}`.", None
        if b"\x00" in raw_bytes[:1024]:
            return f"ERROR: Resource `{rel}` in skill `{sid}` appears to be binary ({file_size} bytes).", None
        byte_truncated = file_size > len(raw_bytes)
        text = raw_bytes.decode("utf-8", errors="replace")
        provenance_doc = skill_delivery(
            doc, "resource", text[:_MAX_L3_FILE_CHARS], truncated=byte_truncated or len(text) > _MAX_L3_FILE_CHARS
        )
        provenance_doc.update(resource_path=rel, resource_sha256=resource_sha256)
        if len(text) > _MAX_L3_FILE_CHARS:
            text = (
                text[:_MAX_L3_FILE_CHARS] + f"\n... [truncated at {_MAX_L3_FILE_CHARS} chars; file {file_size} bytes]"
            )
        elif byte_truncated:
            text = text + f"\n... [truncated; file {file_size} bytes]"
        header = f"# Skill Resource: `{sid}` / `{rel}`\n\n"
        provenance_doc["_body_span"] = (len(header), len(header) + min(len(text), _MAX_L3_FILE_CHARS))
        return header + text, provenance_doc
