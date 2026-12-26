"""Workbench Skills Hub CRUD and built-in skill override routes."""

from __future__ import annotations

import re
import sqlite3
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response

from services.fusion_api.app.schemas import (
    BuiltinSkillToggleRequest,  # noqa: TC001
    UserSkillCreateRequest,  # noqa: TC001
    UserSkillUpdateRequest,  # noqa: TC001
)
from services.skill_catalog import load_skill_documents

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


def _load_builtin_skills(
    overrides: dict[str, bool], *, include_content: bool = False, report_failure: bool = False
) -> list[dict[str, Any]]:
    try:
        documents = load_skill_documents()
    except (ValueError, OSError) as exc:
        if report_failure:
            raise HTTPException(status_code=503, detail="The built-in skill catalog could not be loaded.") from exc
        return []
    items = []
    for skill_id, doc in documents.items():
        entry = {
            "id": skill_id,
            "slug": skill_id,
            "name": doc["name"],
            "description": doc["description"],
            "category": doc["category"],
            "enabled": overrides.get(skill_id, True),
            **doc["metadata"],
        }
        author = doc["catalog_source"].get("author")
        if isinstance(author, str) and author.strip():
            entry["author"] = author
        for key in ("scripts", "references", "assets"):
            entry[f"{key}_count"] = len(doc[key])
            if include_content:
                entry[key] = doc[key]
        if doc["bundle_dir"]:
            entry["bundle_dir"] = doc["bundle_dir"]
            if include_content:
                entry["skill_dir"] = doc["skill_dir"]
        if include_content:
            entry["content"] = doc["content"]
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
        custom = storage.list_user_skills(user)
        try:
            builtin = _load_builtin_skills(overrides, report_failure=True)
        except HTTPException as exc:
            return {"builtin_skills": [], "user_skills": custom, "catalog_error": exc.detail}
        return {"builtin_skills": builtin, "user_skills": custom}

    @router.get("/api/v1/skills/builtin/{skill_id}")
    def get_builtin_skill(skill_id: str) -> dict[str, Any]:
        user = deps.current_user()
        overrides = storage.get_user_skill_overrides(user)
        item = next(
            (
                skill
                for skill in _load_builtin_skills(overrides, include_content=True, report_failure=True)
                if skill["id"] == skill_id
            ),
            None,
        )
        if item is None:
            raise HTTPException(status_code=404, detail="Built-in skill not found")
        return {"skill": item}

    @router.patch("/api/v1/skills/builtin/{skill_id}")
    def toggle_builtin_skill(skill_id: str, payload: BuiltinSkillToggleRequest) -> dict[str, Any]:
        user = deps.current_user()
        overrides = storage.get_user_skill_overrides(user)
        builtin_ids = {skill["id"] for skill in _load_builtin_skills(overrides, report_failure=True)}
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
