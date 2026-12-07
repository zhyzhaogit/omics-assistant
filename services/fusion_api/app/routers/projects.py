from __future__ import annotations
"""Project and prompt-template routes for Fusion API."""


from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from services.fusion_api.app.artifact_helpers import _is_safe_identifier
from services.fusion_api.app.main_models import AuthenticatedUser, ChatSession, ProjectRecord

if TYPE_CHECKING:
    from collections.abc import Callable

    from services.fusion_api.app.storage import FusionStorage


class CreateProjectRequest(BaseModel):
    project_id: str | None = None
    title: str = Field(min_length=1)
    description: str | None = None


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    description: str | None = None


class CreateTemplateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    prompt: str = Field(min_length=1)
    category: str | None = None


def build_projects_router(
    *,
    storage: FusionStorage,
    current_user: Callable[[], AuthenticatedUser],
    project_for_display: Callable[[ProjectRecord], dict[str, Any]],
    session_summary: Callable[[ChatSession], dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": [project_for_display(p) for p in storage.list_projects_for_user(current_user())]}

    @router.post("/api/v1/projects", status_code=201)
    def create_project(request: CreateProjectRequest) -> dict[str, Any]:
        project_id = request.project_id or f"project-{uuid4().hex}"
        if not _is_safe_identifier(project_id):
            raise HTTPException(status_code=400, detail="Unsafe project id")
        if storage.get_project(project_id) is not None:
            raise HTTPException(status_code=409, detail="Project already exists")
        project = ProjectRecord(
            id=project_id,
            title=request.title,
            description=request.description,
            owner_user_id=current_user().id,
        )
        storage.save_project(project)
        return project.to_dict()

    @router.patch("/api/v1/projects/{project_id}")
    def update_project(project_id: str, request: UpdateProjectRequest) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        project = storage.update_project(project_id, title=request.title, description=request.description)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.to_dict()

    @router.delete("/api/v1/projects/{project_id}", status_code=204)
    def archive_project(project_id: str) -> Response:
        if project_id == storage.ensure_default_project(current_user()).id:
            raise HTTPException(status_code=400, detail="Default project cannot be archived")
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if not storage.archive_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return Response(status_code=204)

    @router.get("/api/v1/projects/{project_id}/tasks")
    def list_project_tasks(project_id: str) -> dict[str, Any]:
        if storage.get_project_for_user(project_id, current_user()) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return {
            "tasks": [
                session_summary(session)
                for session in storage.list_sessions_for_user(current_user(), project_id=project_id)
            ]
        }

    @router.get("/api/v1/templates")
    def list_templates() -> dict[str, Any]:
        return {"templates": storage.list_templates(owner_user_id=current_user().id)}

    @router.post("/api/v1/templates", status_code=201)
    def create_template(request: CreateTemplateRequest) -> dict[str, Any]:
        template_id = f"tpl-{uuid4().hex[:12]}"
        storage.save_template(
            template_id=template_id,
            owner_user_id=current_user().id,
            title=request.title,
            description=request.description,
            prompt=request.prompt,
            category=request.category,
        )
        return {"id": template_id, "title": request.title}

    @router.delete("/api/v1/templates/{template_id}", status_code=204)
    def delete_template(template_id: str) -> Response:
        if not storage.delete_template(template_id, current_user().id):
            raise HTTPException(status_code=404, detail="Template not found")
        return Response(status_code=204)

    return router
