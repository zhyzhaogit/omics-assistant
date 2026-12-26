"""Scientific Governance Core Models for Agentic Research OS.

Defines ResearchContract and DatasetManifest ensuring explicit inferential
boundaries, study types, replication requirements, and decision rights.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DesignName = Annotated[str, Field(min_length=1)]


class StudyDesign(BaseModel):
    """Exact roles submitted by a user, never inferred from model prose."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    modality: Literal[
        "bulk_rna_seq",
        "metabolomics",
        "proteomics",
        "single_cell",
        "spatial",
        "epigenomics",
        "genomics",
        "clinical_survival",
        "unspecified",
    ]
    organism: DesignName | None = None
    matrix_file_id: DesignName
    metadata_file_id: DesignName
    condition_col: DesignName
    contrast: tuple[DesignName, DesignName]  # test minus reference; raw metadata levels
    subject_col: DesignName | None = None
    covariates: list[DesignName] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_roles(self) -> StudyDesign:
        if self.matrix_file_id == self.metadata_file_id and self.modality != "clinical_survival":
            raise ValueError("Matrix and metadata must be different inputs.")
        if self.contrast[0] == self.contrast[1]:
            raise ValueError("Test and reference levels must differ.")
        if self.condition_col in self.covariates or len(set(self.covariates)) != len(self.covariates):
            raise ValueError("Covariates must be distinct and exclude the condition column.")
        if self.subject_col and self.subject_col not in self.covariates:
            raise ValueError("A paired subject column must also be a covariate.")
        return self


class ResearchContract(BaseModel):
    """Explicit scientific contract governing the inferential scope of an analysis."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    project_id: str = "biomni-general-biology"
    session_id: str
    primary_question: str
    study_type: str = "observational"  # observational | experimental | clinical
    modality: str = "unspecified"
    experimental_unit: str = "unspecified"
    comparison: str = "unspecified"
    organism: str | None = None
    condition_col: str | None = None
    subject_col: str | None = None
    contrast: tuple[str, str] | None = None
    covariates: list[str] = Field(default_factory=list)
    matrix_file_id: str | None = None
    metadata_file_id: str | None = None
    design_input_hashes: dict[str, str] = Field(default_factory=dict)
    design_input_paths: dict[str, str] = Field(default_factory=dict)
    design_confirmed_at: str | None = None
    design_confirmed_by: str | None = None
    known_batches: list[str] = Field(default_factory=list)
    inference_level: str = "association"  # association | causal
    forbidden_claim_types: list[str] = Field(default_factory=lambda: ["direct_causation"])
    minimum_replicates_per_group: int = 0
    required_validation: list[str] = Field(default_factory=list)
    decision_rights: dict[str, str] = Field(
        default_factory=lambda: {
            "exclude_sample": "human_required",
            "modify_primary_contrast": "human_required",
            "routine_plotting": "autonomous",
        }
    )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class DatasetManifest(BaseModel):
    """Structured Scientific Data Object describing an ingested dataset."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    dataset_id: str
    session_id: str
    modality: str = "unspecified"
    data_type: str = "unspecified"
    organism: str = "unspecified"
    sample_count: int = 0
    feature_count: int = 0
    groups: dict[str, int] = Field(default_factory=dict)
    covariates: list[str] = Field(default_factory=list)
    validation_status: str = "PENDING"  # PENDING | NOT_RUN | PASSED | FAILED
    file_hashes: dict[str, str] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()
