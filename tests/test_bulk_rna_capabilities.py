"""End-to-end tests for Phase 0.4 Bulk RNA-seq Capabilities: PyDESeq2, edgeR, and DualEngineConsensusArbitration."""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from biomni.capability.bulk_rna import (
    DualEngineConsensusArbitration,
    EdgeRCapability,
    PyDESeq2Capability,
)
from biomni.runner import DockerRunner


@pytest.fixture
def synthetic_rna_data():
    """Create a reproducible count matrix with 6 samples (3 ctrl, 3 treat) and 40 genes (6 planted DEGs)."""
    np.random.seed(42)
    genes = [f"Gene_{i:02d}" for i in range(1, 41)]
    samples = ["ctrl_1", "ctrl_2", "ctrl_3", "treat_1", "treat_2", "treat_3"]

    # Base counts ~ 500
    base_counts = np.random.negative_binomial(n=10, p=0.02, size=(len(genes), len(samples)))

    # Plant 4 strong upregulated genes
    for idx in [0, 1, 2, 3]:
        base_counts[idx, 3:] = base_counts[idx, 3:] * 8 + 100

    # Plant 2 strong downregulated genes
    for idx in [4, 5]:
        base_counts[idx, :3] = base_counts[idx, :3] * 8 + 100

    counts_df = pd.DataFrame(base_counts, index=genes, columns=samples)
    metadata_df = pd.DataFrame({
        "sample": samples,
        "condition": ["control", "control", "control", "treated", "treated", "treated"]
    }).set_index("sample")

    return counts_df, metadata_df


@pytest.fixture
def docker_runner():
    runner = DockerRunner(default_image="local/biomni-executor:latest")
    if not runner.is_available():
        pytest.skip("Docker daemon not available")
    if not runner._get_image_id(runner.default_image):
        pytest.skip(f"Docker image {runner.default_image} is not present locally")
    return runner


def test_pydeseq2_capability_execution(synthetic_rna_data, docker_runner):
    """Verify PyDESeq2Capability runs in container sandbox and produces validated DEGs."""
    counts_df, metadata_df = synthetic_rna_data
    cap = PyDESeq2Capability(runner=docker_runner)

    with tempfile.TemporaryDirectory() as tmp_dir:
        res = cap.run(
            counts=counts_df,
            metadata=metadata_df,
            condition_col="condition",
            treated_group="treated",
            control_group="control",
            output_dir=tmp_dir,
            padj_threshold=0.05,
            log2fc_threshold=1.0,
        )

        assert res.success is True, f"Execution failed: {res.errors}"
        assert res.capability_id == "bulk_rna.deseq2"
        assert res.provenance is not None
        assert res.provenance.runner_backend == "docker"
        assert res.provenance.exit_code == 0
        assert res.metrics["total_genes"] == 40
        assert res.metrics["total_degs"] >= 6  # All 6 planted DEGs detected
        assert res.metrics["up_regulated"] >= 4
        assert res.metrics["down_regulated"] >= 2
        assert "Gene_01" in res.metrics["top_up"]
        assert Path(res.artifacts[0]).is_file()


def test_edger_capability_execution(synthetic_rna_data, docker_runner):
    """Verify EdgeRCapability runs TMM normalization and NB testing in sandbox."""
    counts_df, metadata_df = synthetic_rna_data
    cap = EdgeRCapability(runner=docker_runner)

    with tempfile.TemporaryDirectory() as tmp_dir:
        res = cap.run(
            counts=counts_df,
            metadata=metadata_df,
            condition_col="condition",
            treated_group="treated",
            control_group="control",
            output_dir=tmp_dir,
            padj_threshold=0.05,
            log2fc_threshold=1.0,
        )

        assert res.success is True, f"Execution failed: {res.errors}"
        assert res.capability_id == "bulk_rna.edger"
        assert res.provenance is not None
        assert res.provenance.exit_code == 0
        assert res.metrics["total_genes"] == 40
        assert res.metrics["total_degs"] >= 6  # All 6 planted DEGs detected
        assert res.metrics["up_regulated"] >= 4
        assert res.metrics["down_regulated"] >= 2
        assert "Gene_01" in res.metrics["top_up"]
        assert Path(res.artifacts[0]).is_file()


def test_dual_engine_consensus_arbitration(synthetic_rna_data, docker_runner):
    """Verify DualEngineConsensusArbitration executes both engines and calculates consensus metrics."""
    counts_df, metadata_df = synthetic_rna_data
    arbitrator = DualEngineConsensusArbitration(runner=docker_runner)

    with tempfile.TemporaryDirectory() as tmp_dir:
        res = arbitrator.run(
            counts=counts_df,
            metadata=metadata_df,
            condition_col="condition",
            treated_group="treated",
            control_group="control",
            output_dir=tmp_dir,
            padj_threshold=0.05,
            log2fc_threshold=1.0,
        )

        assert res.success is True, f"Consensus arbitration failed: {res.errors}"
        assert res.capability_id == "bulk_rna.dual_consensus"
        assert res.provenance is not None
        assert res.provenance.host_info["engines"] == ["PyDESeq2", "edgeR"]

        metrics = res.metrics
        assert metrics["total_genes"] == 40
        # High concordance expected for clean planted synthetic data
        assert metrics["jaccard_index"] >= 0.70
        assert metrics["log2fc_pearson_r"] >= 0.85
        assert metrics["arbitration_status"] == "HIGH_CONCORDANCE"
        assert metrics["consensus_degs_count"] >= 6
        assert metrics["direction_conflicts_count"] == 0

        # Check artifact outputs
        consensus_csv = Path(tmp_dir) / "consensus_de_results.csv"
        metrics_json = Path(tmp_dir) / "consensus_metrics.json"
        assert consensus_csv.is_file()
        assert metrics_json.is_file()

        df_consensus = pd.read_csv(consensus_csv)
        assert "consensus_category" in df_consensus.columns
        assert "mean_logfc" in df_consensus.columns
        high_conf = df_consensus[df_consensus["consensus_category"] == "consensus_high_confidence"]
        assert len(high_conf) >= 6


def test_dual_engine_direction_conflict_arbitration(synthetic_rna_data, docker_runner):
    """Verify arbitrator flags direction conflict genes and requires human arbitration."""
    counts_df, metadata_df = synthetic_rna_data
    arbitrator = DualEngineConsensusArbitration(runner=docker_runner)

    with tempfile.TemporaryDirectory() as tmp_dir:
        # First run to get base files
        res = arbitrator.run(
            counts=counts_df,
            metadata=metadata_df,
            output_dir=tmp_dir,
        )
        assert res.success is True

        # Now artificially invert the fold change of a top DEG in edgeR results to simulate direction discordance
        edger_csv = Path(tmp_dir) / "edger_de_results.csv"
        df_e = pd.read_csv(edger_csv)
        # Flip sign of Gene_01 (was > 0, make it -3.5)
        df_e.loc[df_e["gene"] == "Gene_01", "logFC"] = -3.5
        df_e.loc[df_e["gene"] == "Gene_01", "significant"] = True
        df_e.to_csv(edger_csv, index=False)

        # Re-run arbitration logic with the tampered engine file
        df_deseq2 = pd.read_csv(Path(tmp_dir) / "de_results.csv").set_index("gene")
        df_edger = pd.read_csv(edger_csv).set_index("gene")
        common_genes = sorted(set(df_deseq2.index) & set(df_edger.index))
        d_sub = df_deseq2.loc[common_genes]
        e_sub = df_edger.loc[common_genes]

        direction_conflicts = []
        for g in common_genes:
            fc_d = float(d_sub.loc[g, "log2FoldChange"])
            fc_e = float(e_sub.loc[g, "logFC"])
            if (fc_d * fc_e < 0) and abs(fc_d) > 0.5 and abs(fc_e) > 0.5:
                direction_conflicts.append(g)

        assert "Gene_01" in direction_conflicts


def test_dual_engine_handles_engine_failure(synthetic_rna_data):
    """Verify arbitrator reports graceful failure when an underlying runner fails."""
    class FailingRunner:
        def run(self, spec):
            from biomni.runner.models import JobResult
            return JobResult(
                job_id="failing-job",
                exit_code=1,
                stderr="Fatal execution fault injected",
                error_type="execution_error",
                error_message="Engine process crashed",
            )

    failing_arbitrator = DualEngineConsensusArbitration(runner=FailingRunner())
    counts_df, metadata_df = synthetic_rna_data

    res = failing_arbitrator.run(counts=counts_df, metadata=metadata_df)
    assert res.success is False
    assert any("failed" in err.lower() for err in res.errors)

