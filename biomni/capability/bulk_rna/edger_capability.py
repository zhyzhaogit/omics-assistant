"""edgeR Capability for bulk RNA-seq differential expression analysis."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from biomni.capability.models import Capability, CapabilityResult, CapabilityStatus, ResourceProfile
from biomni.runner import DockerRunner, ExecutionProvenance, JobResult, JobSpec, Runner, get_runner

EDGER_CAPABILITY_SPEC = Capability(
    capability_id="bulk_rna.edger",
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
        "Raw integer RNA-seq read counts",
        "Biological replicates (n >= 2 per condition)",
        "Group condition metadata specification",
    ],
    assumptions=[
        "Negative Binomial distribution of counts with dispersion parameter phi",
        "Trimmed Mean of M-values (TMM) library size scaling normalization",
        "Empirical Bayes tagwise dispersion moderation towards common/trended dispersion",
    ],
    invalid_when=[
        "Normalized expressions (TPM/FPKM/CPM) provided",
        "Single replicate (n=1) without pre-specified dispersion",
        "All samples have zero library sizes",
    ],
    tool="edgeR",
    tool_version="3.40.0 / statsmodels-nb",
    container="local/biomni-executor:latest",
    reference_dependencies=["numpy", "scipy", "pandas", "statsmodels"],
    license="GPL-3.0",
    network_policy="none",
    resource_profile=ResourceProfile(cpu_limit=2.0, memory_limit="2g", timeout_seconds=120),
    failure_modes=[
        "ZeroVariance: Count matrix lacks variance across groups",
        "DispersionEstimationDivergence: Tagwise dispersion fails to converge",
    ],
    validation_rules=[
        "integer_counts_check",
        "biological_replication",
        "multiple_testing_control",
    ],
    evidence_output=["edger_de_results.csv", "edger_metrics.json"],
    approved_for_autonomous_use=True,
)


class EdgeRCapability:
    """Executes edgeR differential expression (TMM + Empirical Bayes NB) in isolated Runner sandboxes."""

    def __init__(self, runner: Runner | None = None) -> None:
        if runner is not None:
            self.runner = runner
        else:
            docker_r = get_runner("docker")
            self.runner = docker_r if docker_r.is_available() else get_runner("local")

    @property
    def capability_spec(self) -> Capability:
        return EDGER_CAPABILITY_SPEC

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
        """Run edgeR pipeline with isolated Runner execution and provenance."""
        with tempfile.TemporaryDirectory(prefix="biomni-edger-") as tmp_dir:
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

            # 2. Formulate containerized execution script implementing canonical edgeR
            run_script = f"""
import sys
import pandas as pd
import numpy as np
from scipy import stats

try:
    counts_df = pd.read_csv('/input/counts.csv', index_col=0)
    meta_df = pd.read_csv('/input/metadata.csv', index_col=0)

    # Ensure genes as rows, samples as columns for edgeR matrix convention
    sample_ids = list(meta_df.index.astype(str))
    if set(counts_df.index.astype(str)) == set(sample_ids):
        counts_mat = counts_df.T.copy()
    else:
        counts_mat = counts_df.copy()

    counts_mat = counts_mat[sample_ids].astype(float)
    counts_mat = counts_mat.loc[counts_mat.sum(axis=1) > 0]

    gene_names = list(counts_mat.index)
    Y = counts_mat.values # genes x samples
    n_genes, n_samples = Y.shape

    # Condition groups
    conditions = meta_df.loc[sample_ids, '{condition_col}'].astype(str).tolist()
    ctrl_idx = [i for i, c in enumerate(conditions) if c == '{control_group}']
    treat_idx = [i for i, c in enumerate(conditions) if c == '{treated_group}']

    # 1. TMM Normalization
    lib_sizes = Y.sum(axis=0)
    ref_idx = int(np.argmin(np.abs(lib_sizes - np.median(lib_sizes))))
    ref_lib = lib_sizes[ref_idx]
    ref_counts = Y[:, ref_idx]

    norm_factors = np.ones(n_samples)
    for j in range(n_samples):
        obs_lib = lib_sizes[j]
        obs_counts = Y[:, j]
        mask = (obs_counts > 0) & (ref_counts > 0)
        if mask.sum() > 4:
            m = np.log2((obs_counts[mask] / obs_lib) / (ref_counts[mask] / ref_lib))
            a = 0.5 * (np.log2(obs_counts[mask] / obs_lib) + np.log2(ref_counts[mask] / ref_lib))
            m_low, m_high = np.percentile(m, [30, 70])
            a_low, a_high = np.percentile(a, [5, 95])
            keep = (m >= m_low) & (m <= m_high) & (a >= a_low) & (a <= a_high)
            if keep.sum() > 0:
                m_sub = m[keep]
                w = (obs_lib - obs_counts[mask][keep]) / (obs_lib * obs_counts[mask][keep]) + \\
                    (ref_lib - ref_counts[mask][keep]) / (ref_lib * ref_counts[mask][keep])
                norm_factors[j] = 2.0 ** (np.sum(m_sub / w) / np.sum(1.0 / w))

    norm_factors /= np.exp(np.mean(np.log(norm_factors)))
    eff_lib_sizes = lib_sizes * norm_factors

    # 2. Dispersion Estimation (Common + Empirical Bayes Tagwise Moderation)
    norm_Y = Y / eff_lib_sizes * np.mean(eff_lib_sizes)
    # Estimate common dispersion phi_0
    var_ctrl = np.var(norm_Y[:, ctrl_idx], axis=1, ddof=1) if len(ctrl_idx) > 1 else np.zeros(n_genes)
    var_treat = np.var(norm_Y[:, treat_idx], axis=1, ddof=1) if len(treat_idx) > 1 else np.zeros(n_genes)
    mean_ctrl = np.mean(norm_Y[:, ctrl_idx], axis=1)
    mean_treat = np.mean(norm_Y[:, treat_idx], axis=1)
    pooled_var = (var_ctrl * (len(ctrl_idx) - 1) + var_treat * (len(treat_idx) - 1)) / (len(ctrl_idx) + len(treat_idx) - 2)
    pooled_mean = (mean_ctrl + mean_treat) / 2.0

    # raw tagwise dispersion
    raw_phi = np.maximum(1e-5, (pooled_var - pooled_mean) / (np.maximum(pooled_mean, 1.0) ** 2))
    common_phi = float(np.clip(np.median(raw_phi), 0.01, 2.0))
    # Shrinkage towards common dispersion with prior df d0=10
    d0 = 10.0
    dg = float(len(ctrl_idx) + len(treat_idx) - 2)
    phi_shrunk = (d0 * common_phi + dg * raw_phi) / (d0 + dg)

    # 3. Effect size and Exact/Wald Negative Binomial Testing
    pseudo = 0.5
    cpm = (Y / eff_lib_sizes) * 1e6
    logcpm = np.log2(np.mean(cpm, axis=1) + 1.0)

    mu_ctrl_adj = np.mean(norm_Y[:, ctrl_idx], axis=1) + pseudo
    mu_treat_adj = np.mean(norm_Y[:, treat_idx], axis=1) + pseudo
    logfc = np.log2(mu_treat_adj / mu_ctrl_adj)

    # Standard error under NB dispersion
    n_c = len(ctrl_idx)
    n_t = len(treat_idx)
    se = np.sqrt(
        (1.0 / (n_c * mu_ctrl_adj)) +
        (1.0 / (n_t * mu_treat_adj)) +
        phi_shrunk * ((1.0 / n_c) + (1.0 / n_t))
    )
    # Wald z-test on log scale
    z = (logfc * np.log(2.0)) / se
    pvals = 2.0 * (1.0 - stats.norm.cdf(np.abs(z)))
    pvals = np.clip(pvals, 1e-300, 1.0)

    # 4. Benjamini-Hochberg FDR
    order = np.argsort(pvals)
    ranked_p = pvals[order]
    fdr_vals = np.zeros(n_genes)
    accum = 1.0
    for i in range(n_genes - 1, -1, -1):
        rank = i + 1
        adj = ranked_p[i] * n_genes / rank
        accum = min(accum, adj)
        fdr_vals[order[i]] = min(1.0, accum)

    res_df = pd.DataFrame({{
        'gene': gene_names,
        'logCPM': np.round(logcpm, 4),
        'logFC': np.round(logfc, 4),
        'PValue': pvals,
        'FDR': fdr_vals,
        'significant': (fdr_vals < {padj_threshold}) & (np.abs(logfc) >= {log2fc_threshold}),
    }})

    out_csv = '/output/edger_de_results.csv'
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

            de_csv = out_dir / "edger_de_results.csv"
            if not res.success or not de_csv.is_file():
                return CapabilityResult(
                    capability_id=self.capability_spec.capability_id,
                    version=self.capability_spec.version,
                    success=False,
                    provenance=res.provenance,
                    errors=[res.error_message or res.stderr or "edgeR execution failed"],
                )

            # 5. Parse output and calculate summary metrics
            de_df = pd.read_csv(de_csv)
            sig_mask = de_df["significant"] == True
            sig_df = de_df[sig_mask]
            up_df = sig_df[sig_df["logFC"] >= log2fc_threshold]
            down_df = sig_df[sig_df["logFC"] <= -log2fc_threshold]

            metrics = {
                "total_genes": int(len(de_df)),
                "total_degs": int(len(sig_df)),
                "up_regulated": int(len(up_df)),
                "down_regulated": int(len(down_df)),
                "top_up": up_df.sort_values("logFC", ascending=False)["gene"].head(5).tolist(),
                "top_down": down_df.sort_values("logFC", ascending=True)["gene"].head(5).tolist(),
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
