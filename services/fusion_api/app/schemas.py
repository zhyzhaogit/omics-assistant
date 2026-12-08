"""Pydantic request schemas for Fusion API v1."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from biomni.governance.contract import StudyDesign  # noqa: TC002
from pydantic import BaseModel, Field, model_validator


class CreateChatSessionRequest(BaseModel):
    session_id: str | None = None
    project_id: str | None = None
    workspace_path: str | None = None


class UpdateChatSessionRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class CreateProjectRequest(BaseModel):
    project_id: str | None = None
    title: str = Field(min_length=1)
    description: str | None = None


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1)
    description: str | None = None


class ChatMessageRequest(BaseModel):
    message: str = Field(min_length=1)
    files: list[str] = Field(default_factory=list)
    design_context: StudyDesign | None = None
    orchestrator: bool = False
    tool_loop: bool = False
    mode: str | None = None
    execution_mode: Literal["run", "plan"] = "run"


class FileMetadataRequest(BaseModel):
    name: str = Field(min_length=1)
    path: str = Field(min_length=1)
    mime_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=0)


class LoadExampleRequest(BaseModel):
    example_id: str = Field(default="rna_seq_mini", min_length=1, max_length=64)


class CompactSessionRequest(BaseModel):
    keep_recent_messages: int = Field(default=4, ge=0, le=50)


class CreateTemplateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    prompt: str = Field(min_length=1)
    category: str | None = None


class PlanApprovalDecisionRequest(BaseModel):
    approval_id: str = Field(min_length=1)
    action: Literal["approve", "edit_and_resume", "reject"]
    feedback: str | None = None

    @model_validator(mode="after")
    def _validate_edit_feedback(self) -> PlanApprovalDecisionRequest:
        if self.action == "edit_and_resume" and not (self.feedback and self.feedback.strip()):
            raise ValueError("feedback is required when action is edit_and_resume")
        return self


class ScientistSignoffRequest(BaseModel):
    run_id: str = Field(min_length=1)
    signer_name: str = Field(min_length=1)
    signer_role: str = Field(default="Principal Investigator")
    decision: str = Field(default="APPROVED_FOR_PUBLICATION")
    review_notes: str = Field(default="")


RuntimeClientFactory = Callable[[], Any]
ExecutorEnvironmentsFactory = Callable[[], dict[str, Any]]
OrchestratorToolsFactory = Callable[[], dict[str, Any]]


# Structured JSON logging
