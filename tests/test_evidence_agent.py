"""Unit tests for Evidence Agent, retrieval clients, and research brief generation."""

import httpx
import pytest
from biomni.evidence.models import Citation, ResearchBrief
from biomni.evidence.retrieval import (
    PubMedClient,
    EuropePMCClient,
    CrossrefClient,
    EvidenceAggregator,
    CURATED_BENCHMARK_CITATIONS,
)
from biomni.evidence.agent import EvidenceAgent
from biomni.governance.contract import ResearchContract


@pytest.fixture(autouse=True)
def _offline_retrieval(monkeypatch):
    class OfflineClient:
        def __init__(self, timeout=None):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, *args, **kwargs):
            raise httpx.ConnectError("offline test mode")

    monkeypatch.setattr("biomni.evidence.retrieval.httpx.Client", OfflineClient)


def test_citation_to_dict():
    cit = Citation(
        source="PubMed",
        citation_id="PMID:25516281",
        title="Moderated estimation of fold change and dispersion for RNA-seq data with DESeq2",
        authors=["Love MI", "Huber W", "Anders S"],
        year=2014,
        doi="10.1186/s13059-014-0550-8",
        pmid="25516281",
        url="https://doi.org/10.1186/s13059-014-0550-8",
        snippet="DESeq2 shrinkage test",
    )
    d = cit.to_dict()
    assert d["source"] == "PubMed"
    assert d["pmid"] == "25516281"
    assert len(d["authors"]) == 3


def test_research_brief_to_dict():
    brief = ResearchBrief(
        session_id="sess-123",
        title="Test Brief",
        research_question="Does treatment alter expression?",
        modality="bulk_rna_seq",
        background_summary="Testing background",
        methodological_recommendations=["Recommendation 1"],
        biological_prior_hypotheses=["Hypothesis 1"],
        key_citations=CURATED_BENCHMARK_CITATIONS[:2],
        risk_assessment="LOW",
    )
    d = brief.to_dict()
    assert d["session_id"] == "sess-123"
    assert d["risk_assessment"] == "LOW"
    assert len(d["key_citations"]) == 2
    assert d["key_citations"][0]["citation_id"] == "PMID:25516281"


def test_evidence_aggregator_offline_fallback():
    # Force timeout=0.001 to simulate offline/timeout condition
    agg = EvidenceAggregator()
    agg.pubmed.timeout = 0.001
    agg.europe_pmc.timeout = 0.001
    agg.crossref.timeout = 0.001

    citations = agg.retrieve_citations("bulk rna seq DESeq2", limit=3)
    assert len(citations) >= 1
    assert any("DESeq2" in c.title or "edgeR" in c.title for c in citations)


def test_evidence_agent_generation_with_contract():
    contract = ResearchContract(
        session_id="sess-abc",
        project_id="proj-default",
        primary_question="Investigate differential expression in treated versus control cardiomyocytes",
        modality="bulk_rna_seq",
        minimum_replicates_per_group=3,
        comparison="treated_vs_control",
    )

    agent = EvidenceAgent()
    brief = agent.generate_brief(
        contract=contract,
        candidate_genes=["MYH6", "TNNT2", "NPPA"],
        session_id="sess-abc",
    )

    assert brief.session_id == "sess-abc"
    assert "cardiomyocytes" in brief.research_question or "Investigate" in brief.research_question
    assert brief.risk_assessment == "LOW"
    assert len(brief.methodological_recommendations) >= 3
    assert len(brief.biological_prior_hypotheses) >= 1
    assert len(brief.key_citations) >= 1
    assert any("DESeq2" in c.title or "edgeR" in c.title for c in brief.key_citations)


def test_evidence_agent_high_risk_replicates():
    contract = ResearchContract(
        session_id="sess-risk",
        project_id="proj-default",
        primary_question="Single replicate test",
        modality="bulk_rna_seq",
        minimum_replicates_per_group=1,
    )
    agent = EvidenceAgent()
    brief = agent.generate_brief(contract=contract)
    assert brief.risk_assessment == "HIGH"


def test_evidence_agent_does_not_assume_rna_methods_for_unspecified_modality():
    brief = EvidenceAgent().generate_brief(
        contract={
            "session_id": "sess-generic",
            "primary_question": "Explore structure in the uploaded matrix",
            "modality": "unspecified",
            "comparison": "unspecified",
        }
    )

    assert brief.modality == "unspecified"
    assert brief.risk_assessment == "UNASSESSED"
    assert brief.methodological_recommendations == []
    assert brief.biological_prior_hypotheses == []
    assert "transcriptomic" not in brief.background_summary.lower()
    assert "deseq2" not in brief.background_summary.lower()
