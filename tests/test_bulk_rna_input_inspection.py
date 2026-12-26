"""Comprehensive 14-Gate Bulk RNA-seq Input Inspection Benchmark Suite.

Verifies deterministic scientific gates for Phase 0.3:
1. Sample ID mismatch rejection
2. Duplicate sample names rejection
3. Non-integer counts rejection (TPM/FPKM float values)
4. Negative counts rejection
5. Zero library size rejection
6. Insufficient replication (n=1) rejection
7. Single condition level rejection
8. Collinear covariate confounding rejection
9. Complete batch effect confounding rejection
10. Incomplete paired design observations rejection
11. Invalid contrast levels rejection
12. Inter-sample correlation outlier warning
13. Missing multiple testing FDR correction rejection
14. Observational-to-causal overclaim rejection
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from omics_assistant.governance import DeterministicGateRunner


@pytest.fixture
def baseline_rna_data():
    samples = ["ctrl_1", "ctrl_2", "ctrl_3", "treat_1", "treat_2", "treat_3"]
    genes = [f"Gene_{i:02d}" for i in range(1, 21)]
    np.random.seed(42)
    counts = pd.DataFrame(
        np.random.randint(50, 2000, size=(len(genes), len(samples))),
        index=genes,
        columns=samples,
    )
    metadata = pd.DataFrame(
        {
            "condition": ["control", "control", "control", "treated", "treated", "treated"],
            "batch": ["b1", "b2", "b1", "b1", "b2", "b2"],
            "subject": ["s1", "s2", "s3", "s1", "s2", "s3"],
        },
        index=samples,
    )
    return counts, metadata


def test_valid_bulk_rna_full_pipeline_passes(baseline_rna_data):
    """Verify that a compliant dataset passes all gates without any hard failure."""
    counts, metadata = baseline_rna_data
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts,
        metadata,
        condition_col="condition",
        batch_col="batch",
        subject_col="subject",
        contrast=("treated", "control"),
        min_replicates=2,
    )
    assert not DeterministicGateRunner.has_hard_failure(results)
    check_names = {r.check_name for r in results}
    assert "sample_metadata_match" in check_names
    assert "duplicate_samples" in check_names
    assert "count_matrix_integrity" in check_names
    assert "integer_counts_check" in check_names
    assert "library_size_qc" in check_names
    assert "biological_replication" in check_names
    assert "design_matrix_full_rank" in check_names
    assert "confounded_batch_design" in check_names
    assert "paired_design_consistency" in check_names
    assert "contrast_validity" in check_names
    assert "sample_outlier_detection" in check_names


def test_non_integer_counts_detected_and_rejected(baseline_rna_data):
    """Gate 5: Reject floating point values (TPM/FPKM/CPM) with HARD_FAIL."""
    counts, metadata = baseline_rna_data
    float_counts = counts.astype(float).copy()
    float_counts.iloc[0, 0] = 124.75  # fractional read count
    results = DeterministicGateRunner.validate_bulk_rna_inputs(float_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "integer_counts_check")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "non-integer floating-point entries" in gate.message


def test_negative_counts_hard_fails(baseline_rna_data):
    """Gate 4: Reject negative entries with HARD_FAIL."""
    counts, metadata = baseline_rna_data
    neg_counts = counts.copy()
    neg_counts.iloc[1, 1] = -10
    results = DeterministicGateRunner.validate_bulk_rna_inputs(neg_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "count_matrix_integrity")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "negative values" in gate.message


def test_sample_metadata_mismatch_hard_fails(baseline_rna_data):
    """Gate 2: Sample identifier mismatch between counts and metadata."""
    counts, metadata = baseline_rna_data
    bad_counts = counts.copy()
    bad_counts.columns = [f"unknown_sample_{i}" for i in range(len(counts.columns))]
    results = DeterministicGateRunner.validate_bulk_rna_inputs(bad_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "sample_metadata_match")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"


def test_duplicate_samples_hard_fails(baseline_rna_data):
    """Gate 3: Duplicate sample names in counts."""
    counts, metadata = baseline_rna_data
    dup_counts = counts.copy()
    dup_counts.columns = ["ctrl_1", "ctrl_1", "ctrl_3", "treat_1", "treat_2", "treat_3"]
    # Realign metadata to match
    bad_meta = pd.DataFrame(
        {"condition": ["control"] * 3 + ["treated"] * 3},
        index=dup_counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(dup_counts, bad_meta)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "duplicate_samples")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"


def test_zero_library_size_hard_fails(baseline_rna_data):
    """Gate 6: Zero sequencing depth sample."""
    counts, metadata = baseline_rna_data
    empty_sample_counts = counts.copy()
    empty_sample_counts["ctrl_2"] = 0
    results = DeterministicGateRunner.validate_bulk_rna_inputs(empty_sample_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "library_size_qc")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "zero total sequenced counts" in gate.message


def test_insufficient_replicates_n1_hard_fails(baseline_rna_data):
    """Gate 7: n=1 biological replicate."""
    counts, _ = baseline_rna_data
    meta_n1 = pd.DataFrame(
        {"condition": ["control", "treated", "treated", "treated", "treated", "treated"]},
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts, meta_n1, min_replicates=2)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "biological_replication")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "fewer than 2 replicates" in gate.message


def test_single_condition_level_hard_fails(baseline_rna_data):
    """Gate 8: Design matrix with only 1 condition level."""
    counts, _ = baseline_rna_data
    meta_single = pd.DataFrame(
        {"condition": ["control"] * len(counts.columns)},
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts, meta_single)
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "design_matrix_full_rank")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"


def test_batch_confounding_detected_hard_fails(baseline_rna_data):
    """Gate 9: Complete confounding between batch and condition (all controls in b1, all treated in b2)."""
    counts, _ = baseline_rna_data
    meta_confounded = pd.DataFrame(
        {
            "condition": ["control", "control", "control", "treated", "treated", "treated"],
            "batch": ["batch_A", "batch_A", "batch_A", "batch_B", "batch_B", "batch_B"],
        },
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts,
        meta_confounded,
        condition_col="condition",
        batch_col="batch",
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "confounded_batch_design")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "Complete batch confounding detected" in gate.message


def test_paired_design_missing_subject_samples_hard_fails(baseline_rna_data):
    """Gate 10: Incomplete paired subject observations (e.g. subject s1 only has treated, lacks control)."""
    counts, _ = baseline_rna_data
    meta_unpaired = pd.DataFrame(
        {
            "condition": ["control", "control", "control", "treated", "treated", "treated"],
            # s4 has only treated, s1 has only control
            "subject": ["s1", "s2", "s3", "s4", "s2", "s3"],
        },
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts,
        meta_unpaired,
        condition_col="condition",
        subject_col="subject",
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "paired_design_consistency")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "Paired design inconsistency" in gate.message


def test_invalid_contrast_level_hard_fails(baseline_rna_data):
    """Gate 11: Contrast level missing from dataset."""
    counts, metadata = baseline_rna_data
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts,
        metadata,
        contrast=("knockout", "control"),  # "knockout" does not exist in condition
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "contrast_validity")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "Invalid contrast" in gate.message


def test_sample_outlier_detection_warns(baseline_rna_data):
    """Gate 12: Inter-sample correlation outlier triggers a non-blocking WARN."""
    counts, metadata = baseline_rna_data
    outlier_counts = counts.copy()
    # Replace treat_3 with pure noise with near-zero correlation with treated group
    np.random.seed(999)
    outlier_counts["treat_3"] = np.random.randint(0, 10, size=len(outlier_counts))
    results = DeterministicGateRunner.validate_bulk_rna_inputs(outlier_counts, metadata)
    # Does not hard fail, but emits WARN
    assert not DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "sample_outlier_detection")
    assert gate.passed
    assert gate.severity == "WARN"
    assert "Potential sample outlier" in gate.message


def test_claim_missing_fdr_hard_fails():
    """Gate 13: Claim reporting DEGs without FDR correction is rejected."""
    results = DeterministicGateRunner.validate_claim_scientific_integrity(
        statement="Identified 15 DEGs using raw p-value < 0.01.",
        effect_summary={"fdr_applied": False, "total_degs": 15},
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "multiple_testing_control")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"


def test_claim_causal_overclaim_guard_hard_fails():
    """Gate 14: Observational RNA-seq asserting definitive causality or curative efficacy is rejected."""
    # 1. Causal overclaim
    causal_statement = (
        "Differential expression analysis proves that CXCL8 directly causes tumor metastasis and cures inflammation."
    )
    results = DeterministicGateRunner.validate_claim_scientific_integrity(
        statement=causal_statement,
        inference_level="association",
        study_type="observational",
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    gate = next(r for r in results if r.check_name == "overclaim_guard")
    assert not gate.passed
    assert gate.severity == "HARD_FAIL"
    assert "Overclaim detected" in gate.message

    # 2. Legitimate associative claim passes
    valid_statement = "Differential expression analysis identified significant upregulation of CXCL8 associated with treated conditions."
    valid_results = DeterministicGateRunner.validate_claim_scientific_integrity(
        statement=valid_statement,
        inference_level="association",
        study_type="observational",
    )
    assert not DeterministicGateRunner.has_hard_failure(valid_results)


def test_validate_dual_engine_consensus_gate():
    """Gate 15: Dual-engine consensus gate validates high concordance, warns moderate, and rejects discordance."""
    # 1. High concordance passes INFO
    r1 = DeterministicGateRunner.validate_dual_engine_consensus(
        jaccard_index=0.85, pearson_r=0.92, direction_conflicts=0
    )
    assert r1.passed is True
    assert r1.severity == "INFO"
    assert "High cross-engine consensus" in r1.message

    # 2. Moderate concordance passes with WARN
    r2 = DeterministicGateRunner.validate_dual_engine_consensus(
        jaccard_index=0.55, pearson_r=0.78, direction_conflicts=0
    )
    assert r2.passed is True
    assert r2.severity == "WARN"
    assert "Moderate engine concordance" in r2.message

    # 3. Low concordance (<0.40) triggers HARD_FAIL
    r3 = DeterministicGateRunner.validate_dual_engine_consensus(
        jaccard_index=0.30, pearson_r=0.50, direction_conflicts=0
    )
    assert r3.passed is False
    assert r3.severity == "HARD_FAIL"
    assert "Severe engine discordance" in r3.message

    # 4. Direction conflict triggers HARD_FAIL
    r4 = DeterministicGateRunner.validate_dual_engine_consensus(
        jaccard_index=0.85, pearson_r=0.92, direction_conflicts=["Gene_01"]
    )
    assert r4.passed is False
    assert r4.severity == "HARD_FAIL"
    assert "Direction conflict" in r4.message
