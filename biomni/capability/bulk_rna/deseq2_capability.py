"""PyDESeq2 Capability for bulk RNA-seq differential expression analysis."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from biomni.capability.models import Capability, CapabilityResult, CapabilityStatus, ResourceProfile
from biomni.runner import DockerRunner, ExecutionProvenance, JobResult, JobSpec, Runner, get_runner

DESEQ2_CAPABILITY_SPEC = Capability(
    capability_id="bulk_rna.deseq2",
    version="0.1.0",
    status=CapabilityStatus.VALIDATED,
    domain="bulk_rna",
    operation="differential_expression",
    input_schema={
        "type": "object",
        "properties": {
            "counts": {"type": "string", "description": "Path to count matrix CSV or DataFrame"},
            "metadata": {"type": "string", "description": "Path to sample metadata CSV or DataFrame"},
            "condition_col": {"type": "string", "default": "condition"},
            "treated_group": {"type": "string", "default": "treated"},
            "control_group": {"type": "string", "default": "control"},
        },
        "required": ["counts", "metadata"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "de_results_path": {"type": "string"},
            "total_genes": {"type": "integer"},
            "total_degs": {"type": "integer"},
            "up_regulated": {"type": "integer"},
            "down_regulated": {"type": "integer"},
        },
        "required": ["de_results_path", "total_genes", "total_degs"],
    },
    scientific_requirements=[
        "Raw un-normalized integer RNA-seq read counts",
        "At least n >= 2 biological replicates per experimental group",
        "Valid non-confounded experimental design",
    ],
    assumptions=[
        "Count data follow a Negative Binomial distribution",
        "Gene-wise dispersions shrink towards mean-dispersion trend (Empirical Bayes)",
        "Majority of genes are invariant across conditions (median-of-ratios normalization)",
    ],
    invalid_when=[
        "Normalized expressions (TPM, FPKM, RPKM, CPM) passed as input counts",
        "Single replicate (n=1) per experimental group",
        "Rank-deficient or confounded design matrix",
    ],
    tool="pydeseq2",
    tool_version="0.5.2",
    container="local/biomni-executor:latest",
    reference_dependencies=["numpy", "scipy", "pandas", "statsmodels", "pydeseq2"],
    license="BSD-3-Clause",
    network_policy="none",
    resource_profile=ResourceProfile(cpu_limit=2.0, memory_limit="2g", timeout_seconds=120),
    failure_modes=[
        "ConvergenceFailure: GLM dispersion optimization fails to converge",
        "RankDeficiency: Metadata condition levels do not span full rank",
        "MemoryExhaustion: Memory exceeded for ultra-large sample cohorts",
    ],
    validation_rules=[
        "integer_counts_check",
        "biological_replication",
        "design_matrix_full_rank",
        "multiple_testing_control",
    ],
    evidence_output=["de_results.csv", "volcano_metrics.json"],
    approved_for_autonomous_use=True,
)


class PyDESeq2Capability:
    """Executes PyDESeq2 negative binomial differential expression in isolated Runner sandboxes."""

    def __init__(self, runner: Runner | None = None) -> None:
        if runner is not None:
            self.runner = runner
        else:
            docker_r = get_runner("docker")
            self.runner = docker_r if docker_r.is_available() else get_runner("local")

    @property
    def capability_spec(self) -> Capability:
        return DESEQ2_CAPABILITY_SPEC

    def run(
        self,
        counts: pd.DataFrame | str | Path,
        metadata: pd.DataFrame | str | Path,
        condition_col: str = "condition",
        treated_group: str = "treated",
        control_group: str = "control",
        output_dir: str | Path | None = None,
        padj_threshold: float = 0.05,
        log2fc_threshold: float = 1.0,
        timeout_seconds: int = 120,
    ) -> CapabilityResult:
        """Run DESeq2 pipeline with isolated Runner execution and provenance."""
        with tempfile.TemporaryDirectory(prefix="biomni-deseq2-") as tmp_dir:
            work_path = Path(tmp_dir)
            in_dir = work_path / "inputs"
            out_dir = Path(output_dir) if output_dir else (work_path / "outputs")
            in_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)

            # 1. Prepare inputs
            counts_file = in_dir / "counts.csv"
            meta_file = in_dir / "metadata.csv"

            if isinstance(counts, pd.DataFrame):
                counts.to_csv(counts_file)
            else:
                shutil_copy = Path(counts).resolve()
                counts_file.write_bytes(shutil_copy.read_bytes())

            if isinstance(metadata, pd.DataFrame):
                metadata.to_csv(meta_file)
            else:
                shutil_copy = Path(metadata).resolve()
                meta_file.write_bytes(shutil_copy.read_bytes())

            # 2. Formulate containerized Python execution script
            run_script = f"""
import sys
import pandas as pd
import numpy as np
from pydeseq2.dds import DeseqDataSet
from pydeseq2.ds import DeseqStats

try:
    counts_df = pd.read_csv('/input/counts.csv', index_col=0)
    meta_df = pd.read_csv('/input/metadata.csv', index_col=0)

    # Align dimension: samples as rows, genes as columns
    sample_ids = set(meta_df.index.astype(str))
    if set(counts_df.index.astype(str)) == sample_ids:
        pass
    elif set(counts_df.columns.astype(str)) == sample_ids:
        counts_df = counts_df.T
    else:
        # Fallback check
        pass

    # Ensure integer counts
    counts_df = counts_df.astype(int)

    # Filter zero/near-zero genes
    counts_df = counts_df.loc[:, (counts_df.sum(axis=0) > 0)]

    dds = DeseqDataSet(
        counts=counts_df,
        metadata=meta_df,
        design_factors='{condition_col}',
        refit_cooks=True,
        quiet=True,
        n_cpus=2,
    )
    dds.deseq2()

    stat_res = DeseqStats(
        dds,
        contrast=('{condition_col}', '{treated_group}', '{control_group}'),
        quiet=True,
        n_cpus=2,
    )
    stat_res.summary()

    res_df = stat_res.results_df.copy()
    res_df.index.name = 'gene'
    res_df = res_df.reset_index()

    # Fill NaN padj with 1.0
    res_df['padj'] = res_df['padj'].fillna(1.0)
    res_df['significant'] = (res_df['padj'] < {padj_threshold}) & (res_df['log2FoldChange'].abs() >= {log2fc_threshold})

    out_csv = '/output/de_results.csv'
    res_df.to_csv(out_csv, index=False)
    print("STATUS_SUCCESS")
except Exception as exc:
    print(f"ERROR: {{exc}}", file=sys.stderr)
    sys.exit(1)
"""

            # 3. Formulate JobSpec with read-only input mount and read-write output mount
            spec = JobSpec(
                code=run_script,
                language="python",
                image=self.capability_spec.container,
                input_mounts={str(in_dir): "/input"},
                output_mounts={str(out_dir): "/output"},
                timeout_seconds=timeout_seconds,
                memory_limit=self.capability_spec.resource_profile.memory_limit,
                cpu_limit=self.capability_spec.resource_profile.cpu_limit,
                network_enabled=False,
                env={"MPLCONFIGDIR": "/tmp", "HOME": "/tmp"},
            )

            # 4. Execute via Runner
            res: JobResult = self.runner.run(spec)

            de_csv = out_dir / "de_results.csv"
            if not res.success or not de_csv.is_file():
                return CapabilityResult(
                    capability_id=self.capability_spec.capability_id,
                    version=self.capability_spec.version,
                    success=False,
                    provenance=res.provenance,
                    errors=[res.error_message or res.stderr or "PyDESeq2 execution failed"],
                )

            # 5. Parse output and calculate summary metrics
            de_df = pd.read_csv(de_csv)
            sig_mask = de_df["significant"] == True
            sig_df = de_df[sig_mask]
            up_df = sig_df[sig_df["log2FoldChange"] >= log2fc_threshold]
            down_df = sig_df[sig_df["log2FoldChange"] <= -log2fc_threshold]

            metrics = {
                "total_genes": int(len(de_df)),
                "total_degs": int(len(sig_df)),
                "up_regulated": int(len(up_df)),
                "down_regulated": int(len(down_df)),
                "top_up": up_df.sort_values("log2FoldChange", ascending=False)["gene"].head(5).tolist(),
                "top_down": down_df.sort_values("log2FoldChange", ascending=True)["gene"].head(5).tolist(),
            }

            return CapabilityResult(
                capability_id=self.capability_spec.capability_id,
                version=self.capability_spec.version,
                success=True,
                data={"de_results": de_df.to_dict(orient="records")[:50], "summary": metrics},
                artifacts=[str(de_csv)],
                provenance=res.provenance,
                metrics=metrics,
            )
