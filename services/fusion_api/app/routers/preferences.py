"""Workbench user preferences and custom instructions routes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Response

from services.fusion_api.app.schemas import (
    CustomInstructionCreateRequest,  # noqa: TC001
    CustomInstructionUpdateRequest,  # noqa: TC001
    UserPreferencesUpdateRequest,  # noqa: TC001
)

if TYPE_CHECKING:
    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.storage import FusionStorage


def build_preferences_router(
    *,
    storage: FusionStorage,
    deps: FusionAppDeps,
) -> APIRouter:
    router = APIRouter(tags=["workbench"])

    @router.get("/api/v1/preferences")
    def get_preferences() -> dict[str, Any]:
        user = deps.current_user()
        return {
            "preferences": storage.get_user_preferences(user),
            "instructions": storage.list_custom_instructions(user),
        }

    @router.put("/api/v1/preferences")
    def update_preferences(payload: UserPreferencesUpdateRequest) -> dict[str, Any]:
        user = deps.current_user()
        updates = payload.model_dump(exclude_none=True)
        return {"preferences": storage.save_user_preferences(user, updates)}

    @router.get("/api/v1/instructions")
    def list_instructions() -> dict[str, Any]:
        return {"instructions": storage.list_custom_instructions(deps.current_user())}

    @router.post("/api/v1/instructions", status_code=201)
    def create_instruction(payload: CustomInstructionCreateRequest) -> dict[str, Any]:
        title = payload.title.strip()
        content = payload.content.strip()
        if not title or not content:
            raise HTTPException(status_code=400, detail="Instruction title and content cannot be empty")
        return {
            "instruction": storage.create_custom_instruction(
                deps.current_user(), title=title, content=content, enabled=payload.enabled
            )
        }

    @router.patch("/api/v1/instructions/{instruction_id}")
    def update_instruction(instruction_id: str, payload: CustomInstructionUpdateRequest) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        if "title" in updates:
            updates["title"] = updates["title"].strip()
            if not updates["title"]:
                raise HTTPException(status_code=400, detail="Instruction title cannot be empty")
        if "content" in updates:
            updates["content"] = updates["content"].strip()
            if not updates["content"]:
                raise HTTPException(status_code=400, detail="Instruction content cannot be empty")
        updated = storage.update_custom_instruction(instruction_id, deps.current_user(), updates)
        if updated is None:
            raise HTTPException(status_code=404, detail="Instruction not found")
        return {"instruction": updated}

    @router.delete("/api/v1/instructions/{instruction_id}", status_code=204)
    def delete_instruction(instruction_id: str) -> Response:
        if not storage.delete_custom_instruction(instruction_id, deps.current_user()):
            raise HTTPException(status_code=404, detail="Instruction not found")
        return Response(status_code=204)

    return router
