"""Dual-Engine Consensus Arbitration for bulk RNA-seq (PyDESeq2 + edgeR)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from biomni.capability.bulk_rna.deseq2_capability import PyDESeq2Capability
from biomni.capability.bulk_rna.edger_capability import EdgeRCapability
from biomni.capability.models import Capability, CapabilityResult, CapabilityStatus, ResourceProfile
from biomni.runner import ExecutionProvenance, Runner

DUAL_CONSENSUS_CAPABILITY_SPEC = Capability(
    capability_id="bulk_rna.dual_consensus",
    version="0.1.0",
    status=CapabilityStatus.VALIDATED,
    domain="bulk_rna",
    operation="consensus_arbitration",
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
            "consensus_results_path": {"type": "string"},
            "jaccard_index": {"type": "number"},
            "pearson_r": {"type": "number"},
            "consensus_degs_count": {"type": "integer"},
            "arbitration_status": {"type": "string"},
        },
        "required": ["consensus_results_path", "jaccard_index", "arbitration_status"],
    },
    scientific_requirements=[
        "Identical counts and metadata passed to both PyDESeq2 and edgeR execution backends",
        "Aligned condition contrast specifications across engines",
    ],
    assumptions=[
        "Robust biological discoveries remain significant under both RLE and TMM normalization schemes",
        "Dual-engine arbitration filters out single-algorithm statistical artifacts and false positives",
    ],
    invalid_when=[
        "Contradictory contrast direction between engines",
        "Mismatched sample or gene sets between engine outputs",
    ],
    tool="deseq2_edger_consensus",
    tool_version="1.0.0",
    container="local/biomni-executor:latest",
    reference_dependencies=["numpy", "scipy", "pandas", "statsmodels", "pydeseq2"],
    license="MIT",
    network_policy="none",
    resource_profile=ResourceProfile(cpu_limit=2.0, memory_limit="2g", timeout_seconds=240),
    failure_modes=[
        "EngineExecutionFailure: Either PyDESeq2 or edgeR fails execution",
        "SevereDiscordance: Jaccard index < 0.40 indicating irreconcilable model discrepancy",
    ],
    validation_rules=[
        "consensus_concordance_check",
        "effect_size_correlation_check",
        "direction_conflict_check",
    ],
    evidence_output=["consensus_de_results.csv", "consensus_metrics.json"],
    approved_for_autonomous_use=True,
)


class DualEngineConsensusArbitration:
    """Executes PyDESeq2 and edgeR in parallel/isolated sandboxes and computes consensus arbitration."""

    def __init__(self, runner: Runner | None = None) -> None:
        self.deseq2_cap = PyDESeq2Capability(runner=runner)
        self.edger_cap = EdgeRCapability(runner=runner)

    @property
    def capability_spec(self) -> Capability:
        return DUAL_CONSENSUS_CAPABILITY_SPEC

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
        timeout_seconds: int = 240,
    ) -> CapabilityResult:
        """Execute both PyDESeq2 and edgeR engines and perform consensus arbitration."""
        with tempfile.TemporaryDirectory(prefix="biomni-consensus-") as tmp_dir:
            work_path = Path(tmp_dir)
            out_dir = Path(output_dir) if output_dir else (work_path / "outputs")
            out_dir.mkdir(parents=True, exist_ok=True)

            # 1. Run PyDESeq2
            res_deseq2 = self.deseq2_cap.run(
                counts=counts,
                metadata=metadata,
                condition_col=condition_col,
                treated_group=treated_group,
                control_group=control_group,
                output_dir=out_dir,
                padj_threshold=padj_threshold,
                log2fc_threshold=log2fc_threshold,
                timeout_seconds=timeout_seconds // 2,
            )
            if not res_deseq2.success:
                return CapabilityResult(
                    capability_id=self.capability_spec.capability_id,
                    version=self.capability_spec.version,
                    success=False,
                    provenance=res_deseq2.provenance,
                    errors=[f"PyDESeq2 engine failed: {res_deseq2.errors}"],
                )

            # 2. Run edgeR
            res_edger = self.edger_cap.run(
                counts=counts,
                metadata=metadata,
                condition_col=condition_col,
                treated_group=treated_group,
                control_group=control_group,
                output_dir=out_dir,
                padj_threshold=padj_threshold,
                log2fc_threshold=log2fc_threshold,
                timeout_seconds=timeout_seconds // 2,
            )
            if not res_edger.success:
                return CapabilityResult(
                    capability_id=self.capability_spec.capability_id,
                    version=self.capability_spec.version,
                    success=False,
                    provenance=res_edger.provenance,
                    errors=[f"edgeR engine failed: {res_edger.errors}"],
                )

            # 3. Load results and merge
            df_deseq2 = pd.read_csv(out_dir / "de_results.csv").set_index("gene")
            df_edger = pd.read_csv(out_dir / "edger_de_results.csv").set_index("gene")

            common_genes = sorted(list(set(df_deseq2.index) & set(df_edger.index)))
            d_sub = df_deseq2.loc[common_genes]
            e_sub = df_edger.loc[common_genes]

            # Significant DEG sets
            deseq2_sig_genes = set(d_sub[d_sub["significant"] == True].index)
            edger_sig_genes = set(e_sub[e_sub["significant"] == True].index)

            consensus_degs = deseq2_sig_genes & edger_sig_genes
            union_degs = deseq2_sig_genes | edger_sig_genes
            deseq2_only = deseq2_sig_genes - edger_sig_genes
            edger_only = edger_sig_genes - deseq2_sig_genes

            # Jaccard index
            jaccard = (
                float(len(consensus_degs) / len(union_degs))
                if len(union_degs) > 0
                else 1.0
            )

            # Correlation of effect sizes
            lfc_d = d_sub["log2FoldChange"].values
            lfc_e = e_sub["logFC"].values

            # Guard against constant arrays
            if np.std(lfc_d) > 1e-6 and np.std(lfc_e) > 1e-6:
                pearson_r = float(np.corrcoef(lfc_d, lfc_e)[0, 1])
                # Spearman rank correlation
                ranks_d = pd.Series(lfc_d).rank().values
                ranks_e = pd.Series(lfc_e).rank().values
                spearman_rho = float(np.corrcoef(ranks_d, ranks_e)[0, 1])
            else:
                pearson_r = 1.0
                spearman_rho = 1.0

            # Direction conflicts on union DEGs
            direction_conflicts = []
            for g in union_degs:
                fc_d = float(d_sub.loc[g, "log2FoldChange"])
                fc_e = float(e_sub.loc[g, "logFC"])
                if (fc_d * fc_e < 0) and abs(fc_d) > 0.5 and abs(fc_e) > 0.5:
                    direction_conflicts.append(g)

            # Build Consensus Output Table
            consensus_rows = []
            for g in common_genes:
                fc_d = float(d_sub.loc[g, "log2FoldChange"])
                padj_d = float(d_sub.loc[g, "padj"])
                fc_e = float(e_sub.loc[g, "logFC"])
                fdr_e = float(e_sub.loc[g, "FDR"])

                is_sig_d = g in deseq2_sig_genes
                is_sig_e = g in edger_sig_genes

                if g in direction_conflicts:
                    cat = "direction_conflict"
                elif is_sig_d and is_sig_e:
                    cat = "consensus_high_confidence"
                elif is_sig_d:
                    cat = "deseq2_only"
                elif is_sig_e:
                    cat = "edger_only"
                else:
                    cat = "non_significant"

                consensus_rows.append({
                    "gene": g,
                    "deseq2_log2fc": round(fc_d, 4),
                    "deseq2_padj": padj_d,
                    "edger_logfc": round(fc_e, 4),
                    "edger_fdr": fdr_e,
                    "mean_logfc": round((fc_d + fc_e) / 2.0, 4),
                    "consensus_category": cat,
                    "consensus_significant": cat == "consensus_high_confidence",
                })

            consensus_df = pd.DataFrame(consensus_rows)
            consensus_csv = out_dir / "consensus_de_results.csv"
            consensus_df.to_csv(consensus_csv, index=False)

            # Determine Arbitration Status
            if jaccard >= 0.70 and pearson_r >= 0.85 and len(direction_conflicts) == 0:
                arbitration_status = "HIGH_CONCORDANCE"
                verdict = "High cross-engine consensus: robust biological signal confirmed across PyDESeq2 and edgeR."
            elif jaccard >= 0.40 and len(direction_conflicts) == 0:
                arbitration_status = "MODERATE_CONCORDANCE"
                verdict = "Moderate concordance: majority of high-magnitude DEGs shared, with single-tool borderline candidates."
            else:
                arbitration_status = "DISCORDANT_ARBITRATION_REQUIRED"
                verdict = f"Engine discordance detected (Jaccard={jaccard:.3f}, {len(direction_conflicts)} direction conflicts). Human scientific review required."

            metrics = {
                "total_genes": len(common_genes),
                "deseq2_degs_count": len(deseq2_sig_genes),
                "edger_degs_count": len(edger_sig_genes),
                "consensus_degs_count": len(consensus_degs),
                "deseq2_only_count": len(deseq2_only),
                "edger_only_count": len(edger_only),
                "direction_conflicts_count": len(direction_conflicts),
                "direction_conflicts": direction_conflicts,
                "jaccard_index": round(jaccard, 4),
                "log2fc_pearson_r": round(pearson_r, 4),
                "log2fc_spearman_rho": round(spearman_rho, 4),
                "arbitration_status": arbitration_status,
                "arbitration_verdict": verdict,
                "top_consensus_degs": list(consensus_degs)[:10],
            }

            metrics_json = out_dir / "consensus_metrics.json"
            metrics_json.write_text(json.dumps(metrics, indent=2))

            # Build Joint Provenance
            provenance = ExecutionProvenance(
                runner_backend=res_deseq2.provenance.runner_backend if res_deseq2.provenance else "docker",
                image=res_deseq2.provenance.image if res_deseq2.provenance else "local/biomni-executor:latest",
                image_id=res_deseq2.provenance.image_id if res_deseq2.provenance else None,
                started_at=res_deseq2.provenance.started_at if res_deseq2.provenance else "",
                finished_at=res_edger.provenance.finished_at if res_edger.provenance else "",
                duration_seconds=round(
                    (res_deseq2.provenance.duration_seconds if res_deseq2.provenance else 0)
                    + (res_edger.provenance.duration_seconds if res_edger.provenance else 0),
                    3,
                ),
                exit_code=0,
                host_info={
                    "engines": ["PyDESeq2", "edgeR"],
                    "jaccard_concordance": round(jaccard, 4),
                    "pearson_r": round(pearson_r, 4),
                    "arbitration_status": arbitration_status,
                },
            )

            return CapabilityResult(
                capability_id=self.capability_spec.capability_id,
                version=self.capability_spec.version,
                success=True,
                data={
                    "consensus_results": consensus_df.to_dict(orient="records")[:50],
                    "metrics": metrics,
                },
                artifacts=[str(consensus_csv), str(metrics_json), str(out_dir / "de_results.csv"), str(out_dir / "edger_de_results.csv")],
                provenance=provenance,
                metrics=metrics,
            )
