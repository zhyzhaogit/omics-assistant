"""Progressive on-demand access to Omics Assistant skills and per-user documents."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Protocol

from services.skill_catalog import load_skill_documents, safe_file, skill_catalog_root

_TOKEN_RE = re.compile(r"[a-z0-9\u4e00-\u9fff]+")
_MAX_L1_DESC_CHARS = 120
_MAX_L2_BODY_CHARS = 32_000
_MAX_L3_FILE_CHARS = 64_000
_MAX_L3_FILE_BYTES = _MAX_L3_FILE_CHARS * 4 + 1
_MAX_L1_CATALOG_ITEMS = 120


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 2 or "\u4e00" <= tok <= "\u9fff"}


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

        if selected_order:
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
        q_norm = (query or "").strip().lower()
        q_tokens = _tokenize(q_norm)
        cat_norm = (category or "").strip().lower()
        scored: list[tuple[float, str, dict[str, Any]]] = []

        for doc_id, doc in self.documents.items():
            doc_cat = str(doc.get("category") or "general").strip()
            if cat_norm and cat_norm not in doc_cat.lower():
                continue
            name = str(doc.get("name") or doc_id)
            desc = str(doc.get("description") or "")
            if not q_norm:
                scored.append((1.0, doc_id, doc))
                continue
            score = 0.0
            id_lower = doc_id.lower()
            name_lower = name.lower()
            desc_lower = desc.lower()
            if q_norm == id_lower:
                score += 100.0
            elif q_norm in id_lower:
                score += 40.0
            if q_norm in name_lower:
                score += 25.0
            if q_norm in desc_lower:
                score += 12.0
            for tok in q_tokens:
                if tok in id_lower:
                    score += 8.0
                if tok in name_lower:
                    score += 5.0
                if tok in doc_cat.lower():
                    score += 3.0
                if tok in desc_lower:
                    score += 2.0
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
            body = str(doc.get("content_without_metadata") or doc.get("content") or "").strip()
            if len(body) > _MAX_L2_BODY_CHARS:
                body = body[:_MAX_L2_BODY_CHARS] + "\n... [SKILL.md truncated; inspect specific L3 files if needed]"
            subfiles_lines: list[str] = []
            for key, label in (("scripts", "scripts"), ("references", "references"), ("assets", "assets")):
                entries = doc.get(key)
                if isinstance(entries, list) and entries:
                    shown = ", ".join(entries[:25])
                    more = f" (+{len(entries) - 25} more)" if len(entries) > 25 else ""
                    subfiles_lines.append(f"- {label}: {shown}{more}")
            header = f"# Skill: {doc.get('name') or sid} (`{sid}`)"
            if subfiles_lines:
                bundle_section = (
                    "\n\n## Available Bundle Resources (L3 — load via `read_skill(skill_id, resource_path)`)\n"
                    + "\n".join(subfiles_lines)
                )
            else:
                bundle_section = ""
            provenance_doc = {
                "id": doc["id"],
                "name": doc["name"],
                "content": str(doc.get("content_without_metadata", doc.get("content", ""))),
                "metadata": doc.get("metadata") or {},
            }
            return f"{header}\n\n{body}{bundle_section}", provenance_doc

        skill_dir_raw = doc.get("skill_dir")
        if not skill_dir_raw:
            return f"ERROR: Skill `{sid}` is a standalone document with no bundle resource `{rel}`.", None
        if not any(rel in doc.get(key, []) for key in ("scripts", "references", "assets")):
            return f"ERROR: Unknown resource `{rel}` for skill `{sid}`.", None
        try:
            root = Path(self.know_how_dir)
            relative = Path(skill_dir_raw).relative_to(root)
            bundle_root = safe_file(root, relative.as_posix()) if relative.parts else root
            target = safe_file(bundle_root, rel)
            if target.relative_to(bundle_root).as_posix() != rel:
                return f"ERROR: Invalid resource path `{rel}`.", None
        except ValueError as exc:
            return f"ERROR: {exc}", None
        if not target.is_file():
            return f"ERROR: Resource `{rel}` was not found inside skill `{sid}`.", None
        try:
            file_size = target.stat().st_size
            with target.open("rb") as fh:
                raw_bytes = fh.read(_MAX_L3_FILE_BYTES)
            if b"\x00" in raw_bytes[:1024]:
                return f"ERROR: Resource `{rel}` in skill `{sid}` appears to be binary ({file_size} bytes).", None
            byte_truncated = len(raw_bytes) >= _MAX_L3_FILE_BYTES or file_size > len(raw_bytes)
            text = raw_bytes.decode("utf-8", errors="replace")
        except OSError as exc:
            return f"ERROR: Unable to read `{rel}` in skill `{sid}`: {exc}", None
        if len(text) > _MAX_L3_FILE_CHARS:
            text = (
                text[:_MAX_L3_FILE_CHARS] + f"\n... [truncated at {_MAX_L3_FILE_CHARS} chars; file {file_size} bytes]"
            )
        elif byte_truncated:
            text = text + f"\n... [truncated; file {file_size} bytes]"
        provenance_doc = {
            "id": doc["id"],
            "name": doc["name"],
            "content": str(doc.get("content_without_metadata", doc.get("content", ""))),
            "metadata": doc.get("metadata") or {},
        }
        return f"# Skill Resource: `{sid}` / `{rel}`\n\n{text}", provenance_doc
