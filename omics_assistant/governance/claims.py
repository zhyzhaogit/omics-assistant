"""Structured Scientific Claims binding Result Provenance, Methodological Evidence, and Biological Evidence."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from omics_assistant.governance.evidence import (  # noqa: TC001
    BiologicalEvidence,
    MethodologicalEvidence,
    ResultProvenance,
)


class Claim(BaseModel):
    """A verifiable scientific claim binding computational provenance, methodology, and biological truth."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    claim_id: str
    session_id: str
    statement: str
    claim_type: Literal[
        "differential_expression",
        "differential_abundance",
        "survival_association",
        "pathway_enrichment",
        "quality_control",
        "functional_inference",
        "association",
    ] = "differential_expression"
    status: Literal["supported", "provisional", "refuted"] = "supported"
    confidence: Literal["high", "moderate", "exploratory"] = "high"
    provenance: ResultProvenance | None = None
    methodological_evidence: list[MethodologicalEvidence] = Field(default_factory=list)
    biological_evidence: list[BiologicalEvidence] = Field(default_factory=list)
    effect_summary: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    allowed_inference: Literal["association", "exploratory", "causal"] = "association"
    forbidden_upgrade: Literal["causal", "clinical"] = "causal"

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()
