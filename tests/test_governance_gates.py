"""Unit tests for deterministic scientific validation gates and governance models."""

import numpy as np
import pandas as pd
import pytest

from omics_assistant.governance import (
    ArtifactRecord,
    Claim,
    DatasetManifest,
    DeterministicGateRunner,
    ResearchContract,
)


@pytest.fixture
def valid_rna_data():
    samples = ["ctrl_1", "ctrl_2", "ctrl_3", "treat_1", "treat_2", "treat_3"]
    genes = [f"Gene_{i:02d}" for i in range(1, 11)]
    np.random.seed(42)
    counts = pd.DataFrame(
        np.random.randint(50, 1000, size=(len(genes), len(samples))),
        index=genes,
        columns=samples,
    )
    metadata = pd.DataFrame(
        {
            "condition": ["control", "control", "control", "treated", "treated", "treated"],
            "batch": ["b1", "b2", "b1", "b1", "b2", "b2"],
        },
        index=samples,
    )
    return counts, metadata


def test_valid_data_passes_all_gates(valid_rna_data):
    counts, metadata = valid_rna_data
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts, metadata)
    assert not DeterministicGateRunner.has_hard_failure(results)
    assert all(r.passed for r in results)


def test_transposed_matrix_is_supported(valid_rna_data):
    counts, metadata = valid_rna_data
    # Transposed counts (samples as rows, genes as columns)
    counts_transposed = counts.T
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts_transposed, metadata)
    assert not DeterministicGateRunner.has_hard_failure(results)


def test_sample_metadata_mismatch_hard_fails(valid_rna_data):
    counts, metadata = valid_rna_data
    # Corrupt column names
    corrupt_counts = counts.copy()
    corrupt_counts.columns = [f"unknown_{i}" for i in range(len(counts.columns))]
    results = DeterministicGateRunner.validate_bulk_rna_inputs(corrupt_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    fail = next(r for r in results if r.check_name == "sample_metadata_match")
    assert not fail.passed
    assert fail.severity == "HARD_FAIL"


def test_insufficient_biological_replicates_n1_hard_fails(valid_rna_data):
    counts, _ = valid_rna_data
    # 1 control, 5 treated
    metadata_n1 = pd.DataFrame(
        {"condition": ["control", "treated", "treated", "treated", "treated", "treated"]},
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts, metadata_n1, min_replicates=2)
    assert DeterministicGateRunner.has_hard_failure(results)
    fail = next(r for r in results if r.check_name == "biological_replication")
    assert not fail.passed
    assert fail.severity == "HARD_FAIL"
    assert "Insufficient biological replication" in fail.message


def test_negative_counts_hard_fails(valid_rna_data):
    counts, metadata = valid_rna_data
    corrupt_counts = counts.copy()
    corrupt_counts.iloc[0, 0] = -50
    results = DeterministicGateRunner.validate_bulk_rna_inputs(corrupt_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    fail = next(r for r in results if r.check_name == "count_matrix_integrity")
    assert not fail.passed
    assert "negative values" in fail.message


def test_single_condition_level_hard_fails(valid_rna_data):
    counts, _ = valid_rna_data
    metadata_single = pd.DataFrame(
        {"condition": ["control"] * len(counts.columns)},
        index=counts.columns,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(counts, metadata_single)
    assert DeterministicGateRunner.has_hard_failure(results)
    fail = next(r for r in results if r.check_name == "design_matrix_full_rank")
    assert not fail.passed
    assert "has only 1 level" in fail.message


def test_zero_library_size_hard_fails(valid_rna_data):
    counts, metadata = valid_rna_data
    corrupt_counts = counts.copy()
    corrupt_counts["ctrl_1"] = 0
    results = DeterministicGateRunner.validate_bulk_rna_inputs(corrupt_counts, metadata)
    assert DeterministicGateRunner.has_hard_failure(results)
    fail = next(r for r in results if r.check_name == "library_size_qc")
    assert not fail.passed
    assert "zero total sequenced counts" in fail.message


def test_research_contract_and_claim_models():
    contract = ResearchContract(
        session_id="sess-001",
        primary_question="Differential expression between tumor and normal",
        modality="bulk_rna_seq",
        comparison="tumor_vs_normal",
        covariates=["age", "sex"],
        minimum_replicates_per_group=2,
    )
    assert contract.primary_question == "Differential expression between tumor and normal"
    assert contract.minimum_replicates_per_group == 2
    assert "direct_causation" in contract.forbidden_claim_types
    assert contract.decision_rights["exclude_sample"] == "human_required"

    claim = Claim(
        claim_id="C001",
        session_id="sess-001",
        statement="Significant upregulation of inflammatory markers observed in treated group.",
        claim_type="association",
        supporting_artifacts=["de_results.csv", "volcano_plot.png"],
        effect_summary={"degs": 13, "up": 8, "down": 5},
    )
    assert claim.allowed_inference == "association"
    assert claim.forbidden_upgrade == "causal"


def test_governance_models_do_not_default_to_rna_or_verified_state():
    contract = ResearchContract(session_id="sess-generic", primary_question="Inspect an uploaded matrix")
    manifest = DatasetManifest(dataset_id="ds-generic", session_id="sess-generic")
    artifact = ArtifactRecord(session_id="sess-generic", filename="result.csv")

    assert contract.modality == "unspecified"
    assert contract.comparison == "unspecified"
    assert contract.minimum_replicates_per_group == 0
    assert contract.required_validation == []
    assert manifest.modality == "unspecified"
    assert manifest.data_type == "unspecified"
    assert manifest.organism == "unspecified"
    assert artifact.validation_status == "UNCHECKED"


def test_paired_design_passes_full_rank():
    """Verify that a paired randomized block design (e.g. 4 donors x 2 conditions) passes full rank check."""
    samples = [f"s_{d}_{c}" for d in ["d1", "d2", "d3", "d4"] for c in ["ctrl", "trt"]]
    counts = pd.DataFrame(
        np.random.randint(10, 500, size=(10, len(samples))),
        index=[f"G_{i}" for i in range(10)],
        columns=samples,
    )
    metadata = pd.DataFrame(
        {
            "condition": [c for _ in range(4) for c in ["ctrl", "trt"]],
            "donor": [d for d in ["d1", "d2", "d3", "d4"] for _ in range(2)],
        },
        index=samples,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts=counts,
        metadata=metadata,
        condition_col="condition",
        covariates=["donor"],
        subject_col="donor",
    )
    assert not DeterministicGateRunner.has_hard_failure(results)
    rank_check = next(r for r in results if r.check_name == "design_matrix_full_rank")
    assert rank_check.passed
    assert rank_check.details["rank"] == 5
    assert rank_check.details["parameters"] == 5
    assert rank_check.details["residual_df"] == 3


def test_completely_confounded_batch_hard_fails():
    """Verify that a batch completely collinear with condition triggers hard failure."""
    samples = ["s1", "s2", "s3", "s4"]
    counts = pd.DataFrame(
        np.random.randint(10, 500, size=(10, 4)),
        index=[f"G_{i}" for i in range(10)],
        columns=samples,
    )
    metadata = pd.DataFrame(
        {
            "condition": ["ctrl", "ctrl", "trt", "trt"],
            "batch": ["b1", "b1", "b2", "b2"],
        },
        index=samples,
    )
    results = DeterministicGateRunner.validate_bulk_rna_inputs(
        counts=counts,
        metadata=metadata,
        condition_col="condition",
        batch_col="batch",
    )
    assert DeterministicGateRunner.has_hard_failure(results)
    conf_check = next(
        r for r in results if r.check_name in ("design_matrix_full_rank", "confounded_batch_design") and not r.passed
    )
    assert not conf_check.passed
    assert conf_check.severity == "HARD_FAIL"
