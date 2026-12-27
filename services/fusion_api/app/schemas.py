"""Pydantic request schemas for Fusion API v1."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from omics_assistant.governance.contract import StudyDesign  # noqa: TC001

_PYTHON_PACKAGE_SPEC_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}"
    r"(\[[A-Za-z0-9._,-]{1,64}\])?"
    r"(([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40}(,([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40})*)?$"
)
_R_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9.]{0,99}$")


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
    retry_run_id: str | None = Field(default=None, min_length=1, max_length=128)
    files: list[str] = Field(default_factory=list)
    design_context: StudyDesign | None = None
    orchestrator: bool = False
    tool_loop: bool = False
    mode: str | None = None
    execution_mode: Literal["run", "plan"] = "run"
    selected_skills: list[str] = Field(default_factory=list, max_length=20)
    selected_custom_skill_ids: dict[str, str] = Field(default_factory=dict, max_length=20)
    model_profile_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def _forbid_client_llm_credentials(cls, data: Any) -> Any:
        if isinstance(data, dict):
            forbidden = {"base_url", "api_key", "llm_base_url", "llm_api_key"} & set(data.keys())
            if forbidden:
                raise ValueError("Client-supplied LLM base_url or api_key overrides are forbidden")
        return data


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


class ProjectPackageInstallRequest(BaseModel):
    ecosystem: Literal["python", "r"]
    packages: list[str] = Field(min_length=1, max_length=20)
    source: Literal["pypi", "cran", "bioconductor"] | None = None
    timeout_seconds: int = Field(default=300, ge=30, le=600)

    @model_validator(mode="after")
    def _validate_packages_and_source(self) -> ProjectPackageInstallRequest:
        if self.source == "pypi" and self.ecosystem != "python":
            raise ValueError("source 'pypi' is only valid for ecosystem 'python'")
        if self.source in {"cran", "bioconductor"} and self.ecosystem != "r":
            raise ValueError(f"source '{self.source}' is only valid for ecosystem 'r'")
        pattern = _PYTHON_PACKAGE_SPEC_RE if self.ecosystem == "python" else _R_PACKAGE_NAME_RE
        for spec in self.packages:
            if not isinstance(spec, str) or not pattern.fullmatch(spec):
                raise ValueError(f"Invalid {self.ecosystem} package specification: {spec!r}")
        return self


class SessionNoteUpdateRequest(BaseModel):
    content: str = Field(default="", max_length=100_000)


class ForkSessionRequest(BaseModel):
    message_index: int = Field(ge=0)
    title: str | None = Field(default=None, max_length=200)


class DuplicateSessionRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class MessageFeedbackRequest(BaseModel):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=2000)


class SaveProjectFileFromSessionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    item_id: str = Field(min_length=1, max_length=128)
    source_kind: Literal["file", "artifact"]
    category: Literal["uploads", "results"] | None = None
    overwrite: bool = False


class ImportProjectFileRequest(BaseModel):
    project_file_id: str = Field(min_length=1, max_length=128)
    overwrite: bool = False


class UserPreferencesUpdateRequest(BaseModel):
    preferred_language: Literal["auto", "python", "r"] | None = None
    plot_format: Literal["png", "svg", "pdf"] | None = None
    theme_mode: Literal["paper", "slate"] | None = None
    color_scheme: Literal["light", "dark"] | None = None
    ui_locale: Literal["zh", "en"] | None = None


class StudyPreflightRequest(BaseModel):
    modality: Literal[
        "bulk_rna_seq",
        "single_cell",
        "clinical_survival",
        "metabolomics",
        "proteomics",
        "spatial",
        "epigenomics",
        "genomics",
        "unspecified",
    ] = "bulk_rna_seq"
    organism: str | None = Field(default="Homo sapiens", max_length=120)
    primary_question: str = Field(default="", max_length=1000)
    study_type: Literal["observational", "experimental", "clinical"] = "observational"
    matrix_project_file_id: str = Field(min_length=1, max_length=128)
    metadata_project_file_id: str = Field(min_length=1, max_length=128)
    condition_col: str | None = Field(default=None, max_length=120)
    contrast: tuple[str, str] | None = None
    subject_col: str | None = Field(default=None, max_length=120)
    batch_col: str | None = Field(default=None, max_length=120)
    covariates: list[str] = Field(default_factory=list, max_length=20)
    min_replicates: int = Field(default=2, ge=1, le=50)


class CustomInstructionCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=8000)
    enabled: bool = True


class CustomInstructionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    enabled: bool | None = None
    order_index: int | None = Field(default=None, ge=0, le=1000)


class UserSkillCreateRequest(BaseModel):
    slug: str | None = Field(default=None, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    category: str = Field(default="Custom", max_length=80)
    content: str = Field(min_length=1, max_length=65_536)
    enabled: bool = True


class UserSkillUpdateRequest(BaseModel):
    slug: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=80)
    content: str | None = Field(default=None, min_length=1, max_length=65_536)
    enabled: bool | None = None


class BuiltinSkillToggleRequest(BaseModel):
    enabled: bool


class ChemInspectRequest(BaseModel):
    smiles: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=120)


class ProtocolLaunchRequest(BaseModel):
    project_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=200)
    use_demo_cohort: bool = Field(default=False, strict=True)
    matrix_project_file_id: str | None = Field(default=None, max_length=128)
    metadata_project_file_id: str | None = Field(default=None, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    run_synchronously: bool = False


RuntimeClientFactory = Callable[[], Any]
ExecutorClientFactory = Callable[[], Any]
ExecutorEnvironmentsFactory = Callable[[], dict[str, Any]]
OrchestratorToolsFactory = Callable[[], dict[str, Any]]


# Structured JSON logging
