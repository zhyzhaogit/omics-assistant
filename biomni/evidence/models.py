"""Models for Multi-Source Evidence Retrieval and Research Briefs."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class Citation:
    """Standard citation record from PubMed, Europe PMC, or Crossref."""

    source: str  # "PubMed", "EuropePMC", "Crossref", "Curated"
    citation_id: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    doi: str | None = None
    pmid: str | None = None
    url: str | None = None
    snippet: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "citation_id": self.citation_id,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "doi": self.doi,
            "pmid": self.pmid,
            "url": self.url,
            "snippet": self.snippet,
        }


@dataclass(slots=True)
class ResearchBrief:
    """Comprehensive scientific brief synthesizing methodology and biological prior knowledge."""

    brief_id: str = field(default_factory=lambda: f"brief-{uuid.uuid4().hex[:8]}")
    session_id: str = ""
    title: str = ""
    research_question: str = ""
    modality: str = "unspecified"
    background_summary: str = ""
    methodological_recommendations: list[str] = field(default_factory=list)
    biological_prior_hypotheses: list[str] = field(default_factory=list)
    key_citations: list[Citation] = field(default_factory=list)
    governed_memories: list[dict[str, Any]] = field(default_factory=list)
    risk_assessment: str = "UNASSESSED"  # "UNASSESSED", "LOW", "MODERATE", "HIGH"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "brief_id": self.brief_id,
            "session_id": self.session_id,
            "title": self.title,
            "research_question": self.research_question,
            "modality": self.modality,
            "background_summary": self.background_summary,
            "methodological_recommendations": self.methodological_recommendations,
            "biological_prior_hypotheses": self.biological_prior_hypotheses,
            "key_citations": [c.to_dict() for c in self.key_citations],
            "governed_memories": self.governed_memories,
            "risk_assessment": self.risk_assessment,
            "created_at": self.created_at,
        }
