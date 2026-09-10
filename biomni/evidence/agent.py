"""Evidence Agent for synthesizing methodology recommendations and biological priors."""

from __future__ import annotations

import logging
from typing import Any

from biomni.evidence.models import Citation, ResearchBrief
from biomni.evidence.retrieval import EvidenceAggregator

logger = logging.getLogger(__name__)


class EvidenceAgent:
    """Scientific Evidence Agent that synthesizes research briefs and multi-source literature."""

    def __init__(self, aggregator: EvidenceAggregator | None = None) -> None:
        self.aggregator = aggregator or EvidenceAggregator()

    def generate_brief(
        self,
        contract: Any,
        candidate_genes: list[str] | None = None,
        session_id: str = "",
        memories: list[Any] | None = None,
    ) -> ResearchBrief:
        """Synthesize a comprehensive ResearchBrief given study contract and candidate genes."""
        # Extract contract parameters
        if hasattr(contract, "to_dict"):
            c_dict = contract.to_dict()
        elif isinstance(contract, dict):
            c_dict = contract
        else:
            c_dict = {}

        sid = session_id or c_dict.get("session_id", "")
        question = c_dict.get("primary_question", "Biomedical differential expression analysis")
        modality = c_dict.get("modality", "bulk_rna_seq")
        min_reps = c_dict.get("minimum_replicates_per_group", 2)
        comparison = c_dict.get("comparison", "treated_vs_control")

        # 1. Retrieve both methodological and domain-specific biological citations
        method_query = f"{modality} differential expression DESeq2 edgeR SEQC"
        method_citations = self.aggregator.retrieve_citations(method_query, limit=2)

        bio_query = f"{question}"
        if candidate_genes:
            bio_query += f" {' '.join(candidate_genes[:3])}"
        bio_citations = self.aggregator.retrieve_citations(bio_query, limit=2)

        # Merge and deduplicate citations
        seen = set()
        merged_citations: list[Citation] = []
        for c in method_citations + bio_citations:
            key = c.doi or c.pmid or c.title.lower()
            if key not in seen:
                seen.add(key)
                merged_citations.append(c)

        # 2. Formulate background summary
        background_summary = (
            f"The study investigates '{question}' using {modality.replace('_', ' ')} with contrast '{comparison}'. "
            f"Transcriptomic count data exhibit inherent overdispersion and technical sampling variation, "
            f"necessitating specialized statistical distributional modeling and rigorous FDR control."
        )

        # 3. Methodological recommendations
        methodological_recommendations = [
            "Fit negative binomial generalized linear models with Empirical Bayes shrinkage for dispersion (Love et al., 2014; Robinson et al., 2010).",
            "Apply Dual-Engine Consensus Arbitration (PyDESeq2 + edgeR) to mitigate single-algorithm estimation bias (Soneson & Delorenzi, 2013).",
            "Enforce Benjamini-Hochberg False Discovery Rate (FDR padj < 0.05) control to limit false positive inflation across high-dimensional feature space.",
            "Verify adequate biological replication (SEQC consortium recommendation: n >= 3 per experimental group).",
        ]

        # 4. Biological prior hypotheses
        genes_str = ", ".join(candidate_genes) if candidate_genes else "key inflammatory and signaling pathways"
        biological_prior_hypotheses = [
            f"Experimental perturbation in '{comparison}' induces statistically significant transcriptional rewiring in {genes_str}.",
            "Consensus DEGs exhibit concordant directionality between independent parametric and empirical Bayes dispersion estimates.",
        ]

        # Inject governed scientific memories into hypotheses
        governed_mems_dict: list[dict[str, Any]] = []
        if memories:
            for m in memories:
                m_dict = m.to_dict() if hasattr(m, "to_dict") else (m if isinstance(m, dict) else {})
                if m_dict:
                    governed_mems_dict.append(m_dict)
                    stmt = m_dict.get("statement", "")
                    approver = m_dict.get("approved_by")
                    prefix = f"[Governed Prior · Approved by {approver}]" if approver else "[Governed Prior]"
                    biological_prior_hypotheses.append(f"{prefix} {stmt}")

        # 5. Risk Assessment
        if min_reps >= 3:
            risk_assessment = "LOW"
        elif min_reps == 2:
            risk_assessment = "MODERATE"
        else:
            risk_assessment = "HIGH"

        title = f"Scientific Research Brief: {question[:60]}"

        return ResearchBrief(
            session_id=sid,
            title=title,
            research_question=question,
            modality=modality,
            background_summary=background_summary,
            methodological_recommendations=methodological_recommendations,
            biological_prior_hypotheses=biological_prior_hypotheses,
            key_citations=merged_citations,
            governed_memories=governed_mems_dict,
            risk_assessment=risk_assessment,
        )
