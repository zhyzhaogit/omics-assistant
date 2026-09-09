"""Evidence Agent module: Multi-source literature retrieval, citations, and research briefs."""

from biomni.evidence.agent import EvidenceAgent
from biomni.evidence.models import Citation, ResearchBrief
from biomni.evidence.retrieval import (
    CrossrefClient,
    EuropePMCClient,
    EvidenceAggregator,
    PubMedClient,
    CURATED_BENCHMARK_CITATIONS,
)

__all__ = [
    "Citation",
    "ResearchBrief",
    "PubMedClient",
    "EuropePMCClient",
    "CrossrefClient",
    "EvidenceAggregator",
    "EvidenceAgent",
    "CURATED_BENCHMARK_CITATIONS",
]
