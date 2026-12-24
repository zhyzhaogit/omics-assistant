"""Workbench Skills Hub CRUD and built-in know-how override routes."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response

from services.fusion_api.app.schemas import (
    BuiltinSkillToggleRequest,  # noqa: TC001
    UserSkillCreateRequest,  # noqa: TC001
    UserSkillUpdateRequest,  # noqa: TC001
)
from services.skill_catalog import _extract_skill_summary, audit_catalog, safe_file

if TYPE_CHECKING:
    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.storage import FusionStorage

_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9]+")
_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,78}[a-z0-9]?$")


def _normalize_skill_slug(raw_slug: str | None, fallback_name: str) -> str:
    candidate = (raw_slug or fallback_name).strip().lower()
    candidate = _SLUG_SANITIZE_RE.sub("-", candidate).strip("-")
    if not candidate:
        candidate = f"skill-{uuid4().hex[:8]}"
    candidate = candidate[:79].rstrip("-_")
    if not _SAFE_SLUG_RE.fullmatch(candidate):
        raise HTTPException(status_code=400, detail="Invalid skill slug")
    return candidate


def _know_how_dir() -> Path:
    configured = os.environ.get("BIOMNI_KNOW_HOW_DIR", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[4] / "biomni" / "know_how"


def _load_builtin_skills(overrides: dict[str, bool], *, include_content: bool = False) -> list[dict[str, Any]]:
    skill_dir = _know_how_dir()
    try:
        audit = audit_catalog(skill_dir)
    except (ValueError, OSError, UnicodeError):
        return []
    items: list[dict[str, Any]] = []
    for record in audit["documents"]:
        skill_id = str(record["id"])
        try:
            path = safe_file(skill_dir, record["path"])
            content = path.read_text(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue
        summary = _extract_skill_summary(skill_id, content)
        scripts = list(record.get("scripts") or [])
        references_files = list(record.get("references_files") or [])
        assets = list(record.get("assets") or [])
        bundle_dir = record.get("bundle_dir")
        entry: dict[str, Any] = {
            "id": skill_id,
            "slug": skill_id,
            "name": summary["name"],
            "description": summary["description"],
            "category": str(record.get("category") or "Built-in Know-How"),
            "enabled": overrides.get(skill_id, True),
            "source": "builtin",
            "sha256": record.get("sha256", ""),
            "license": record.get("license"),
            "scripts_count": len(scripts),
            "references_count": len(references_files),
            "assets_count": len(assets),
        }
        if isinstance(bundle_dir, str) and bundle_dir:
            entry["bundle_dir"] = bundle_dir
        if include_content:
            entry["content"] = content
            if isinstance(bundle_dir, str) and bundle_dir:
                entry["skill_dir"] = str((skill_dir / bundle_dir).resolve())
            entry["scripts"] = scripts
            entry["references"] = references_files
            entry["assets"] = assets
        items.append(entry)
    return items


def build_skills_router(
    *,
    storage: FusionStorage,
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workbench"])

    @router.get("/api/v1/skills")
    def list_skills() -> dict[str, Any]:
        user = deps.current_user()
        overrides = storage.get_user_skill_overrides(user)
        return {
            "builtin_skills": _load_builtin_skills(overrides, include_content=False),
            "user_skills": storage.list_user_skills(user),
        }

    @router.get("/api/v1/skills/builtin/{skill_id}")
    def get_builtin_skill(skill_id: str) -> dict[str, Any]:
        user = deps.current_user()
        overrides = storage.get_user_skill_overrides(user)
        item = next(
            (skill for skill in _load_builtin_skills(overrides, include_content=True) if skill["id"] == skill_id),
            None,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="Built-in skill not found")
        return {"skill": item}

    @router.patch("/api/v1/skills/builtin/{skill_id}")
    def toggle_builtin_skill(skill_id: str, payload: BuiltinSkillToggleRequest) -> dict[str, Any]:
        user = deps.current_user()
        overrides = storage.get_user_skill_overrides(user)
        builtin_ids = {skill["id"] for skill in _load_builtin_skills(overrides, include_content=False)}
        if skill_id not in builtin_ids:
            raise HTTPException(status_code=404, detail="Built-in skill not found")
        storage.set_user_skill_override(skill_id, payload.enabled, user)
        return {"id": skill_id, "enabled": payload.enabled}

    @router.post("/api/v1/skills", status_code=201)
    def create_skill(payload: UserSkillCreateRequest) -> dict[str, Any]:
        user = deps.current_user()
        name = payload.name.strip()
        content = payload.content.strip()
        if not name or not content:
            raise HTTPException(status_code=400, detail="Skill name and content cannot be empty")
        slug = _normalize_skill_slug(payload.slug, name)
        try:
            created = storage.create_user_skill(
                user,
                slug=slug,
                name=name,
                description=payload.description.strip(),
                category=payload.category.strip() or "Custom",
                content=content,
                enabled=payload.enabled,
            )
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Skill slug already exists") from None
        return {"skill": created}

    @router.patch("/api/v1/skills/{skill_id}")
    def update_skill(skill_id: str, payload: UserSkillUpdateRequest) -> dict[str, Any]:
        user = deps.current_user()
        updates = payload.model_dump(exclude_none=True)
        if "name" in updates:
            updates["name"] = updates["name"].strip()
            if not updates["name"]:
                raise HTTPException(status_code=400, detail="Skill name cannot be empty")
        if "content" in updates:
            updates["content"] = updates["content"].strip()
            if not updates["content"]:
                raise HTTPException(status_code=400, detail="Skill content cannot be empty")
        if "slug" in updates:
            updates["slug"] = _normalize_skill_slug(updates["slug"], updates.get("name", "skill"))
        if "description" in updates:
            updates["description"] = updates["description"].strip()
        if "category" in updates:
            updates["category"] = updates["category"].strip() or "Custom"
        try:
            updated = storage.update_user_skill(skill_id, user, updates)
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="Skill slug already exists") from None
        if updated is None:
            raise HTTPException(status_code=404, detail="Skill not found")
        return {"skill": updated}

    @router.delete("/api/v1/skills/{skill_id}", status_code=204)
    def delete_skill(skill_id: str) -> Response:
        if not storage.delete_user_skill(skill_id, deps.current_user()):
            raise HTTPException(status_code=404, detail="Skill not found")
        return Response(status_code=204)

    return router
