"""Scientific Critic Agent for adversarial methodology and claims review."""

from __future__ import annotations

import logging
import re
from typing import Any
import pandas as pd

from biomni.critic.models import CriticFinding, CriticReview, CriticVerdict

logger = logging.getLogger(__name__)

# Causal trigger patterns
CAUSAL_VERBS = [
    r"\bcauses?\b",
    r"\bcaused\b",
    r"\bcausing\b",
    r"\bdrives?\b",
    r"\bdriven\b",
    r"\bdriving\b",
    r"\binduces?\b",
    r"\binduced\b",
    r"\binducing\b",
    r"\brepress(?:es|ed|ing)?\b",
    r"\btriggers?\b",
    r"\btriggered\b",
    r"\btriggering\b",
    r"\bleads?\s+to\b",
    r"\bled\s+to\b",
    r"\binhibits?\b",
    r"\binhibited\b",
    r"\bcontrols?\b",
    r"\bcontrolled\b",
]
CAUSAL_ZH_WORDS = ["导致", "引起", "驱动", "诱导", "促使", "决定", "控制", "抑制"]


class CriticAgent:
    """Adversarial Scientific Critic Agent.

    Conducts rigorous peer-review evaluation on study designs, consensus metrics,
    differential expression calls, and causal claim statements.
    """

    def __init__(self) -> None:
        self._compiled_causal = [re.compile(p, re.IGNORECASE) for p in CAUSAL_VERBS]

    def review(
        self,
        session_id: str = "",
        contract: Any | None = None,
        claims: list[Any] | None = None,
        consensus_metrics: dict[str, Any] | None = None,
        de_results: pd.DataFrame | None = None,
        groups: dict[str, int] | None = None,
        memories: list[Any] | None = None,
    ) -> CriticReview:
        """Run full adversarial review suite and output CriticReview."""
        findings: list[CriticFinding] = []

        # 1. Normalize contract dictionary
        c_dict: dict[str, Any] = {}
        if contract is not None:
            if hasattr(contract, "to_dict"):
                c_dict = contract.to_dict()
            elif isinstance(contract, dict):
                c_dict = contract

        sid = session_id or c_dict.get("session_id", "")
        study_type = c_dict.get("study_type", "observational")

        # Extract group sample counts
        group_counts: dict[str, int] = groups or c_dict.get("groups") or {}
        min_reps = c_dict.get("minimum_replicates_per_group")

        # 2. Rule 1: Causal Overclaim Verification
        raw_claims: list[dict[str, Any]] = []
        if claims:
            for cl in claims:
                if hasattr(cl, "to_dict"):
                    raw_claims.append(cl.to_dict())
                elif isinstance(cl, dict):
                    raw_claims.append(cl)

        for cl in raw_claims:
            stmt = cl.get("statement", "")
            cid = cl.get("claim_id", "CLAIM")
            detected_causal = self._detect_causal_language(stmt)
            if detected_causal and study_type in ("observational", "transcriptomic"):
                findings.append(
                    CriticFinding(
                        severity="HIGH",
                        category="CAUSAL_OVERCLAIM",
                        target_gene_or_claim=f"{cid}: '{detected_causal}'",
                        description=(
                            f"Claim '{cid}' asserts causal mechanism using verb '{detected_causal}' "
                            f"based on observational transcriptomic count data without functional perturbation."
                        ),
                        recommendation=(
                            "Replace causal language with associative phrasing "
                            "(e.g., 'is associated with', 'shows elevated expression in', 'correlates with')."
                        ),
                    )
                )

        # 3. Rule 2: Replicate Power & Sample Size Review
        all_counts = list(group_counts.values()) if group_counts else ([min_reps] if min_reps else [])
        if any(c < 2 for c in all_counts if c is not None):
            findings.append(
                CriticFinding(
                    severity="CRITICAL",
                    category="UNDERPOWERED_DESIGN",
                    target_gene_or_claim="Experimental Replicates",
                    description=(
                        f"Group sample size ({group_counts}) has n < 2 replicates. "
                        "Residual variance cannot be estimated, invalidating statistical dispersion modeling."
                    ),
                    recommendation="Acquire biological replicates (n >= 3) prior to differential expression testing.",
                )
            )
        elif any(c == 2 for c in all_counts if c is not None):
            findings.append(
                CriticFinding(
                    severity="HIGH",
                    category="UNDERPOWERED_DESIGN",
                    target_gene_or_claim="Biological Replication",
                    description=(
                        f"Sample size n=2 per condition ({group_counts}) is marginally powered. "
                        "SEQC benchmark establishes that n=2 incurs high risk of false discovery and unstable dispersion shrinkage."
                    ),
                    recommendation="Treat results as exploratory and require orthogonal experimental validation (RT-qPCR, Western blot).",
                )
            )

        # 4. Rule 3: Dual-Engine Discordance Arbitration
        if consensus_metrics:
            jaccard = float(consensus_metrics.get("jaccard_index", 1.0))
            status = str(consensus_metrics.get("arbitration_status", "HIGH_CONCORDANCE"))
            conflicts = int(consensus_metrics.get("direction_conflicts_count", 0))

            if status == "DISCORDANT_ARBITRATION_REQUIRED" or jaccard < 0.60:
                findings.append(
                    CriticFinding(
                        severity="HIGH",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Cross-Engine Concordance",
                        description=(
                            f"PyDESeq2 and edgeR exhibit low concordance (Jaccard index: {jaccard*100:.1f}%, status: {status}). "
                            "Significant algorithm-specific divergence detected."
                        ),
                        recommendation="Prioritize consensus high-confidence partition and withhold claims on discordant single-engine DEGs.",
                    )
                )
            elif conflicts > 0:
                findings.append(
                    CriticFinding(
                        severity="HIGH",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Directional Concordance",
                        description=f"{conflicts} genes display conflicting fold change directions between PyDESeq2 and edgeR.",
                        recommendation="Exclude directionally conflicting genes from downstream biological conclusions.",
                    )
                )
            elif status == "MODERATE_CONCORDANCE" or (0.60 <= jaccard < 0.80):
                findings.append(
                    CriticFinding(
                        severity="MODERATE",
                        category="ENGINE_DISCORDANCE",
                        target_gene_or_claim="Cross-Engine Concordance",
                        description=(
                            f"Moderate cross-engine concordance observed (Jaccard index: {jaccard*100:.1f}%). "
                            "A subset of genes are engine-specific."
                        ),
                        recommendation="Explicitly report consensus high-confidence genes separately from engine-specific hits.",
                    )
                )

        # 5. Rule 4: Borderline Statistical Calls
        if de_results is not None and not de_results.empty:
            borderline_genes: list[str] = []
            if "padj" in de_results.columns:
                p_border = de_results[(de_results["padj"] >= 0.035) & (de_results["padj"] <= 0.050)]
                borderline_genes.extend(p_border.index.astype(str).tolist()[:3])
            if "log2FoldChange" in de_results.columns:
                fc_border = de_results[(de_results["log2FoldChange"].abs() >= 1.0) & (de_results["log2FoldChange"].abs() <= 1.15)]
                borderline_genes.extend(fc_border.index.astype(str).tolist()[:3])

            borderline_genes = list(dict.fromkeys(borderline_genes))
            if borderline_genes:
                findings.append(
                    CriticFinding(
                        severity="LOW",
                        category="BORDERLINE_CALL",
                        target_gene_or_claim=f"Borderline DEGs: {', '.join(borderline_genes[:4])}",
                        description=(
                            f"{len(borderline_genes)} genes have borderline significance "
                            "(padj near 0.05 or |log2FC| near 1.0 cutoff)."
                        ),
                        recommendation="Conduct sensitivity analysis with varied threshold cutoffs to assess stability.",
                    )
                )

        # 6. Rule 5: Group Balance & Technical Confounding
        if len(group_counts) >= 2:
            counts_list = list(group_counts.values())
            max_c = max(counts_list)
            min_c = min(counts_list)
            if min_c > 0 and (max_c / min_c) >= 3.0:
                findings.append(
                    CriticFinding(
                        severity="MODERATE",
                        category="TECHNICAL_CONFOUND",
                        target_gene_or_claim="Sample Allocation Ratio",
                        description=(
                            f"Group sample counts are severely imbalanced ({group_counts}, ratio {max_c/min_c:.1f}:1), "
                            "potentially straining homoscedasticity assumptions."
                        ),
                        recommendation="Verify dispersion trend plots and consider permutation calibration.",
                    )
                )

        # 6. Rule 6: Memory Concordance & Anti-Generalization Review
        if memories and raw_claims:
            for mem in memories:
                m_dict = mem.to_dict() if hasattr(mem, "to_dict") else (mem if isinstance(mem, dict) else {})
                mem_stmt = m_dict.get("statement", "").lower()
                for cl in raw_claims:
                    c_stmt = cl.get("statement", "").lower()
                    cid = cl.get("claim_id", "CLAIM")
                    for g in ["crispld2", "dusp1", "vcam1", "zbtb16", "il6", "cxcl8"]:
                        if g in mem_stmt and g in c_stmt:
                            mem_up = any(w in mem_stmt for w in ["upregulat", "induc", "elevat", "increas"])
                            cl_down = any(w in c_stmt for w in ["downregulat", "suppress", "decreas", "repress"])
                            mem_down = any(w in mem_stmt for w in ["downregulat", "suppress", "decreas", "repress"])
                            cl_up = any(w in c_stmt for w in ["upregulat", "induc", "elevat", "increas"])
                            if (mem_up and cl_down) or (mem_down and cl_up):
                                findings.append(
                                    CriticFinding(
                                        severity="HIGH",
                                        category="MEMORY_CONTRADICTION",
                                        target_gene_or_claim=f"{cid}: '{g.upper()}'",
                                        description=(
                                            f"Claim '{cid}' asserts regulation direction conflicting with verified scientific memory "
                                            f"({m_dict.get('memory_id', 'mem')}: '{m_dict.get('statement', '')[:70]}...')."
                                        ),
                                        recommendation=(
                                            f"Re-evaluate differential expression call for {g.upper()} against verified prior "
                                            f"or provide orthogonal justification for the discordance."
                                        ),
                                    )
                                )

        # 7. Synthesize Verdict and Overall Risk Score
        sev_counts = {"CRITICAL": 0, "HIGH": 0, "MODERATE": 0, "LOW": 0}
        for f in findings:
            if f.severity in sev_counts:
                sev_counts[f.severity] += 1

        if sev_counts["CRITICAL"] > 0:
            verdict = CriticVerdict.MANDATORY_HUMAN_CHECKPOINT
            risk_score = min(0.98, 0.85 + 0.05 * sev_counts["CRITICAL"])
            summary = (
                f"Adversarial review flagged {sev_counts['CRITICAL']} CRITICAL finding(s). "
                "Analysis cannot proceed autonomously without human scientist intervention."
            )
        elif sev_counts["HIGH"] > 0:
            verdict = CriticVerdict.REVISE_REQUIRED
            risk_score = min(0.85, 0.60 + 0.08 * sev_counts["HIGH"])
            summary = (
                f"Adversarial review identified {sev_counts['HIGH']} HIGH severity challenge(s). "
                "Methodological or claim revision is required before finalization."
            )
        elif sev_counts["MODERATE"] > 0:
            verdict = CriticVerdict.APPROVED_WITH_WARNINGS
            risk_score = min(0.55, 0.30 + 0.07 * sev_counts["MODERATE"])
            summary = (
                f"Adversarial review approved study design and claims with {sev_counts['MODERATE']} cautionary warning(s)."
            )
        else:
            verdict = CriticVerdict.APPROVED
            risk_score = max(0.05, 0.05 * sev_counts["LOW"])
            summary = "Adversarial review completed successfully. Methodology, replication, and claims adhere to rigorous scientific standards."

        return CriticReview(
            session_id=sid,
            verdict=verdict,
            summary=summary,
            findings=findings,
            risk_score=risk_score,
        )

    def _detect_causal_language(self, text: str) -> str | None:
        """Scan string for causal assertion patterns."""
        if not text:
            return None
        # Check English regex patterns
        for p in self._compiled_causal:
            match = p.search(text)
            if match:
                return match.group(0)
        # Check Chinese keywords
        for w in CAUSAL_ZH_WORDS:
            if w in text:
                return w
        return None
