"""Scientific Evidence and Provenance Domain Models.

Decouples:
1. Result Provenance: Execution trace, container runtime digest, code hash, artifact SHA-256 fingerprints.
2. Methodological Evidence: Statistical theorems, consortium standards, algorithmic methods.
3. Biological Evidence: In vivo/in vitro functional validations, pathway annotations, disease literature.
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


MethodologyHierarchy = Literal[
    "STATISTICAL_THEOREM",      # Formal mathematical/statistical theorem (e.g. Benjamini-Hochberg 1995)
    "CONSORTIUM_STANDARD",      # International consortium standard (e.g. SEQC / MAQC-III)
    "PEER_REVIEWED_METHOD",     # Peer-reviewed algorithmic method (e.g. DESeq2, edgeR)
    "SOFTWARE_IMPLEMENTATION",  # Verified algorithmic implementation (e.g. PyDESeq2)
    "COMMUNITY_BEST_PRACTICE",  # Established empirical rule (e.g. padj < 0.05, |log2FC| > 1)
]

BiologicalHierarchy = Literal[
    "IN_VIVO_VALIDATION",       # In vivo animal model knockout / rescue
    "IN_VITRO_ASSAY",           # In vitro cellular functional assay (qPCR, Western, luciferase)
    "HIGH_THROUGHPUT_SCREEN",   # CRISPR screen, ChIP-seq, Perturb-seq
    "CLINICAL_COHORT",          # Patient cohort / ClinVar / TCGA correlation
    "PATHWAY_ANNOTATION",       # Curated pathway database (KEGG, Reactome, GO)
    "LITERATURE_ASSOCIATION",   # Prior published PubMed peer-reviewed finding
    "BIOINFORMATIC_PREDICTION", # In silico motif, sequence homology, PPI prediction
]


class ArtifactRecord(BaseModel):
    """Metadata record for a registered research artifact with SHA-256 provenance."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    artifact_id: str = "art-default"
    session_id: str = ""
    path: str = ""
    filename: str = ""
    sha256: str = ""
    size_bytes: int = 0
    mime_type: str = "text/plain"
    derived_from_job: str | None = None
    software: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    validation_status: Literal["PASSED", "WARNING", "UNCHECKED"] = "UNCHECKED"

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class ResultProvenance(BaseModel):
    """Computational and environmental reproducibility provenance for an analysis result."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    execution_id: str
    runner_backend: str = "docker"  # 'docker', 'local', 'singularity', 'slurm'
    image: str | None = None
    image_digest: str | None = None
    code_hash: str | None = None
    input_hashes: dict[str, str] = Field(default_factory=dict)  # filename -> sha256
    output_artifacts: list[ArtifactRecord] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    duration_seconds: float = 0.0
    exit_code: int = 0
    executed_at: str | None = None
    host_info: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class MethodologicalEvidence(BaseModel):
    """Statistical, mathematical, and algorithmic rigor supporting the analysis."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    id: str
    hierarchy: MethodologyHierarchy
    title: str
    authors: list[str] = Field(default_factory=list)
    source: str
    year: int | None = None
    doi: str | None = None
    pmid: str | None = None
    statistical_hypothesis: str
    methodology_statement: str
    url: str | None = None
    confidence: float = 0.95

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()

    @property
    def citation_str(self) -> str:
        lead_author = self.authors[0].split()[0] if self.authors else "Anon"
        author_text = f"{lead_author} et al." if len(self.authors) > 1 else lead_author
        year_text = f"({self.year})" if self.year else ""
        source_text = f"_{self.source}_" if self.source else ""
        return " ".join([p for p in [author_text, year_text, source_text] if p])


class BiologicalEvidence(BaseModel):
    """Biological domain truth, experimental validation, and pathway grounding."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    id: str
    hierarchy: BiologicalHierarchy
    gene_or_feature: str
    biological_context: str
    title: str
    authors: list[str] = Field(default_factory=list)
    source: str
    year: int | None = None
    doi: str | None = None
    pmid: str | None = None
    findings_summary: str
    validation_statement: str
    url: str | None = None
    confidence: float = 0.90

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()

    @property
    def citation_str(self) -> str:
        lead_author = self.authors[0].split()[0] if self.authors else "Anon"
        author_text = f"{lead_author} et al." if len(self.authors) > 1 else lead_author
        year_text = f"({self.year})" if self.year else ""
        source_text = f"_{self.source}_" if self.source else ""
        return " ".join([p for p in [author_text, year_text, source_text] if p])
