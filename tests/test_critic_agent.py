"""Unit tests for Scientific Critic Agent and adversarial review rules."""

import pandas as pd
import pytest

from omics_assistant.critic.agent import CriticAgent
from omics_assistant.critic.models import CriticFinding, CriticReview, CriticVerdict
from omics_assistant.governance.contract import ResearchContract


def test_critic_models_to_dict():
    finding = CriticFinding(
        severity="HIGH",
        category="CAUSAL_OVERCLAIM",
        target_gene_or_claim="CLAIM-01: 'causes'",
        description="Observational correlation cannot claim causation",
        recommendation="Hedging statement to association",
    )
    d = finding.to_dict()
    assert d["severity"] == "HIGH"
    assert d["category"] == "CAUSAL_OVERCLAIM"

    rev = CriticReview(
        session_id="sess-001",
        verdict=CriticVerdict.REVISE_REQUIRED,
        summary="Revision required due to causal overclaim",
        findings=[finding],
        risk_score=0.68,
    )
    rd = rev.to_dict()
    assert rd["verdict"] == "REVISE_REQUIRED"
    assert rd["risk_score"] == 0.68
    assert len(rd["findings"]) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "The analysis controls for donor effects.",
        "模型控制供体效应并校正批次差异。",
        "These observational results do not establish that treatment causes apoptosis.",
        "Treatment causes downregulation of MYH6 and drives apoptosis.",
    ],
)
def test_critic_does_not_mechanically_adjudicate_causal_vocabulary(statement):
    agent = CriticAgent()
    contract = ResearchContract(
        session_id="sess-lexical-claim",
        project_id="proj-1",
        primary_question="Transcriptomic analysis of treatment",
        study_type="observational",
    )
    claims = [{"claim_id": "CLAIM-1", "statement": statement}]

    review = agent.review(contract=contract, claims=claims, groups={"control": 3, "treated": 3})
    assert review.verdict == CriticVerdict.APPROVED
    assert not any(f.category == "CAUSAL_OVERCLAIM" for f in review.findings)
    assert "performed deterministic checks" in review.summary
    assert "not independent scientific peer review or validation of causal language" in review.summary


def test_critic_preserves_quantitative_findings_when_claim_contains_causal_vocabulary():
    agent = CriticAgent()
    contract = ResearchContract(
        session_id="sess-quantitative-rules",
        project_id="proj-1",
        primary_question="Transcriptomic analysis of treatment",
        study_type="observational",
    )
    claims = [{"claim_id": "CLAIM-1", "statement": "Treatment causes apoptosis."}]
    consensus_bad = {
        "jaccard_index": 0.45,
        "arbitration_status": "DISCORDANT_ARBITRATION_REQUIRED",
        "direction_conflicts_count": 2,
    }

    review = agent.review(
        contract=contract,
        claims=claims,
        groups={"control": 2, "treated": 2},
        consensus_metrics=consensus_bad,
    )
    assert review.verdict == CriticVerdict.REVISE_REQUIRED
    categories = {finding.category for finding in review.findings}
    assert "UNDERPOWERED_DESIGN" in categories
    assert "ENGINE_DISCORDANCE" in categories
    assert "CAUSAL_OVERCLAIM" not in categories


def test_critic_underpowered_critical_and_high():
    agent = CriticAgent()
    contract = ResearchContract(session_id="sess-n1", primary_question="Underpowered test", study_type="observational")

    # n < 2 -> CRITICAL -> MANDATORY_HUMAN_CHECKPOINT
    review_n1 = agent.review(contract=contract, groups={"control": 1, "treated": 1})
    assert review_n1.verdict == CriticVerdict.MANDATORY_HUMAN_CHECKPOINT
    assert review_n1.risk_score >= 0.85
    assert any(f.severity == "CRITICAL" for f in review_n1.findings)

    # n == 2 -> HIGH -> REVISE_REQUIRED
    review_n2 = agent.review(contract=contract, groups={"control": 2, "treated": 2})
    assert review_n2.verdict == CriticVerdict.REVISE_REQUIRED
    assert any(f.severity == "HIGH" and f.category == "UNDERPOWERED_DESIGN" for f in review_n2.findings)


def test_critic_dual_engine_discordance_rules():
    agent = CriticAgent()
    contract = ResearchContract(session_id="sess-disc", primary_question="Discordance test", study_type="observational")

    # Discordant status
    consensus_bad = {
        "jaccard_index": 0.45,
        "arbitration_status": "DISCORDANT_ARBITRATION_REQUIRED",
        "direction_conflicts_count": 2,
    }
    review = agent.review(
        contract=contract,
        groups={"control": 3, "treated": 3},
        consensus_metrics=consensus_bad,
    )
    assert review.verdict == CriticVerdict.REVISE_REQUIRED
    disc_findings = [f for f in review.findings if f.category == "ENGINE_DISCORDANCE"]
    assert len(disc_findings) >= 1

    # Moderate concordance
    consensus_mod = {
        "jaccard_index": 0.72,
        "arbitration_status": "MODERATE_CONCORDANCE",
        "direction_conflicts_count": 0,
    }
    review_mod = agent.review(
        contract=contract,
        groups={"control": 3, "treated": 3},
        consensus_metrics=consensus_mod,
    )
    assert review_mod.verdict == CriticVerdict.APPROVED_WITH_WARNINGS
    assert any(f.severity == "MODERATE" and f.category == "ENGINE_DISCORDANCE" for f in review_mod.findings)


def test_critic_borderline_calls_and_ideal_approved():
    agent = CriticAgent()
    contract = ResearchContract(session_id="sess-ok", primary_question="Approved test", study_type="observational")

    # Valid supported non-causal claim
    claims = [
        {
            "claim_id": "CLAIM-01",
            "statement": "Dual-engine consensus identified 13 robust DEGs correlated with treatment.",
        }
    ]
    consensus_good = {
        "jaccard_index": 0.92,
        "arbitration_status": "HIGH_CONCORDANCE",
        "direction_conflicts_count": 0,
    }

    # Borderline DE results
    df = pd.DataFrame(
        {
            "log2FoldChange": [1.02, 2.5, -3.1],
            "padj": [0.048, 0.001, 0.002],
        },
        index=["Gene_Borderline", "Gene_Strong1", "Gene_Strong2"],
    )

    review = agent.review(
        contract=contract,
        claims=claims,
        groups={"control": 3, "treated": 3},
        consensus_metrics=consensus_good,
        de_results=df,
    )

    # Should have a LOW finding for borderline calls, but overall APPROVED
    assert review.verdict == CriticVerdict.APPROVED
    assert any(f.category == "BORDERLINE_CALL" for f in review.findings)
    assert "1 LOW" in review.summary
    assert "no flagged findings" not in review.summary
    assert review.risk_score < 0.20
