"""Scientific Governance Core Models for Agentic Research OS.

Defines ResearchContract and DatasetManifest ensuring explicit inferential
boundaries, study types, replication requirements, and decision rights.
"""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, ConfigDict, Field


class ResearchContract(BaseModel):
    """Explicit scientific contract governing the inferential scope of an analysis."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    project_id: str = "biomni-general-biology"
    session_id: str
    primary_question: str
    study_type: str = "observational"  # observational | experimental | clinical
    modality: str = "bulk_rna_seq"
    experimental_unit: str = "sample"
    comparison: str = "treated_vs_control"
    covariates: list[str] = Field(default_factory=list)
    known_batches: list[str] = Field(default_factory=list)
    inference_level: str = "association"  # association | causal
    forbidden_claim_types: list[str] = Field(
        default_factory=lambda: ["direct_causation"]
    )
    minimum_replicates_per_group: int = 2
    required_validation: list[str] = Field(
        default_factory=lambda: [
            "sample_metadata_match",
            "count_matrix_integrity",
            "biological_replication",
            "design_matrix_full_rank",
            "multiple_testing_control",
        ]
    )
    decision_rights: dict[str, str] = Field(
        default_factory=lambda: {
            "exclude_sample": "human_required",
            "modify_primary_contrast": "human_required",
            "routine_plotting": "autonomous",
        }
    )

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class DatasetManifest(BaseModel):
    """Structured Scientific Data Object describing an ingested dataset."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    dataset_id: str
    session_id: str
    modality: str = "bulk_rna_seq"
    data_type: str = "gene_count_matrix"
    organism: str = "Homo sapiens"
    sample_count: int = 0
    feature_count: int = 0
    groups: dict[str, int] = Field(default_factory=dict)
    covariates: list[str] = Field(default_factory=list)
    validation_status: str = "PENDING"  # PENDING | PASSED | FAILED
    file_hashes: dict[str, str] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()
