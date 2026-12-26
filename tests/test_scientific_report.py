"""Unit tests for Scientific Report Generator and Human Sign-off."""

from dataclasses import replace

import pandas as pd

from omics_assistant.critic.models import CriticReview, CriticVerdict
from omics_assistant.governance.contract import ResearchContract
from omics_assistant.report.generator import ScientificReportGenerator
from omics_assistant.report.models import ScientistSignoff


def test_scientist_signoff_hash_and_dict():
    signoff = ScientistSignoff(
        run_id="run-1",
        signed_at="2026-01-01T00:00:00Z",
        session_id="sess-rep-001",
        signer_name="Dr. Jane Doe",
        signer_role="Principal Investigator",
        decision="APPROVED_FOR_PUBLICATION",
        review_notes="Methodology verified, ready for publication.",
    )
    content = "Report markdown content"
    sig_hash = signoff.compute_signature_hash(content)
    assert sig_hash == signoff.compute_signature_hash(content)
    assert sig_hash != signoff.compute_signature_hash(content + " ")
    for key in ("run_id", "session_id", "signer_name", "signer_role", "decision", "signed_at", "review_notes"):
        changed = replace(signoff, **{key: getattr(signoff, key) + ":changed"})
        assert sig_hash != changed.compute_signature_hash(content), key
    signoff.signature_hash = sig_hash

    d = signoff.to_dict()
    assert d["session_id"] == "sess-rep-001"
    assert d["signer_name"] == "Dr. Jane Doe"
    assert d["signer_role"] == "Principal Investigator"
    assert d["decision"] == "APPROVED_FOR_PUBLICATION"
    assert len(d["signature_hash"]) == 64  # SHA-256 length


def test_scientific_report_generator_unsigned():
    gen = ScientificReportGenerator()
    contract = ResearchContract(
        session_id="sess-unsigned",
        primary_question="Differential expression analysis between treated and control cells",
        modality="bulk_rna_seq",
    )
    manifest = {
        "sample_count": 6,
        "feature_count": 50,
        "validation_status": "PASSED",
        "groups": {"control": 3, "treated": 3},
    }
    validation_results = [
        {
            "gate_type": "statistical",
            "check_name": "biological_replication",
            "passed": True,
            "severity": "INFO",
            "message": "Replicates n=3 per group satisfied.",
        }
    ]

    report = gen.generate(
        session_id="sess-unsigned",
        contract=contract,
        manifest=manifest,
        validation_results=validation_results,
        consensus_metrics={"jaccard_index": 0.88, "log2fc_pearson_r": 0.95, "arbitration_status": "HIGH_CONCORDANCE"},
    )

    assert report.session_id == "sess-unsigned"
    assert "Scientific Investigation Report" in report.title
    assert "0.88" in report.markdown_content
    assert "Validation status**: `PASSED`" in report.markdown_content
    assert "双引擎" not in report.markdown_content
    assert "未签署" in report.markdown_content
    assert report.signoff is None


def test_scientific_report_generator_signed():
    gen = ScientificReportGenerator()
    contract = ResearchContract(
        session_id="sess-signed",
        primary_question="Transcriptomic analysis",
    )
    signoff = ScientistSignoff(
        run_id="run-1",
        signed_at="2026-01-01T00:00:00Z",
        session_id="sess-signed",
        signer_name="Prof. John Smith",
        signer_role="Senior Bioinformatician",
        decision="APPROVED_FOR_PUBLICATION",
        review_notes="Strict FDR control confirmed.",
    )
    sig_hash = signoff.compute_signature_hash("Transcriptomic analysis")
    signoff.signature_hash = sig_hash

    de_df = pd.DataFrame(
        {
            "log2FoldChange": [2.4, -1.8],
            "pvalue": [1e-5, 2e-4],
            "padj": [1e-4, 1.5e-3],
        },
        index=["Gene_A", "Gene_B"],
    )

    critic = CriticReview(
        session_id="sess-signed",
        verdict=CriticVerdict.APPROVED,
        summary="All adversarial checks passed.",
        risk_score=0.05,
    )

    report = gen.generate(
        session_id="sess-signed",
        contract=contract,
        signoff=signoff,
        de_results=de_df,
        critic_review=critic,
    )

    assert report.signoff is not None
    assert "已记录人工签署" in report.markdown_content
    assert "Prof. John Smith" in report.markdown_content
    assert sig_hash in report.markdown_content
    assert "Gene_A" in report.markdown_content
    assert "Gene_B" in report.markdown_content
    assert "All adversarial checks passed" in report.markdown_content


def test_scientific_report_missing_inputs_remain_not_run_without_rna_defaults():
    report = ScientificReportGenerator().generate(session_id="sess-empty")

    assert "Validation status**: `NOT_RUN`" in report.markdown_content
    assert "`unspecified`" in report.markdown_content
    assert "No analysis result table was available" in report.abstract
    assert "treated_vs_control" not in report.markdown_content
    assert "bulk_rna_seq" not in report.markdown_content
    assert "PyDESeq2" not in report.markdown_content
    assert "edgeR" not in report.markdown_content
    assert "0.857" not in report.markdown_content
    assert "0.94" not in report.markdown_content
    assert "DockerRunner" not in report.markdown_content
    assert "所有 CSV" not in report.markdown_content
    assert "当前没有由结果与来源记录支持的科学声明" in report.markdown_content


def test_clinical_report_labels_raw_p_and_hazard_ratio():
    report = ScientificReportGenerator().generate(
        session_id="survival",
        contract={"modality": "clinical_survival", "use_demo_cohort": True},
        de_results=pd.DataFrame({"covariate": ["arm_B"], "hazard_ratio": [1.7], "p_value": [0.02]}),
    )
    assert "合成演示" in report.abstract
    assert "hazard_ratio | Raw P | padj" in report.markdown_content
    assert "| **arm_B** | 1.7 | 0.02 |  |" in report.markdown_content
