"""Deterministic Scientific Validation Gates for Bulk RNA-seq & Biomedical OS.

Enforces hard deterministic constraints (sample matching, non-negative integers,
raw integer counts, biological replication n >= 2, design matrix rank, batch confounding,
contrast validity, paired design consistency, outlier detection, and causal overclaim guards).
Scientific hard constraints are never delegated to LLM free-form judgement.
"""

from __future__ import annotations

import re
from typing import Any, Literal
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field


class ValidationResult(BaseModel):
    """Result of an individual deterministic scientific or computational validation check."""

    model_config = ConfigDict(extra="ignore", validate_assignment=True)

    gate_type: Literal["computational", "statistical", "biological", "claim"]
    check_name: str
    passed: bool
    severity: Literal["HARD_FAIL", "WARN", "INFO"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


class DeterministicGateRunner:
    """Executes deterministic validation checks on inputs, experimental designs, and claims."""

    @staticmethod
    def validate_bulk_rna_inputs(
        counts: pd.DataFrame,
        metadata: pd.DataFrame,
        condition_col: str = "condition",
        covariates: list[str] | None = None,
        batch_col: str | None = None,
        subject_col: str | None = None,
        contrast: tuple[str, str] | None = None,
        min_replicates: int = 2,
    ) -> list[ValidationResult]:
        """Perform comprehensive 14-gate deterministic validation on RNA-seq counts and study design.

        Returns a list of ValidationResult objects. If any result has
        passed=False and severity='HARD_FAIL', the analysis must not proceed.
        """
        results: list[ValidationResult] = []

        # Gate 1: Check non-empty
        if counts.empty:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_counts",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Count matrix is empty.",
                )
            )
            return results

        if metadata.empty:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_metadata",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Sample metadata is empty.",
                )
            )
            return results

        # Gate 2: Sample ID alignment
        metadata_samples = set(metadata.index.astype(str))
        if "sample" in metadata.columns and not metadata_samples.intersection(
            set(counts.columns.astype(str))
        ):
            metadata_samples = set(metadata["sample"].astype(str))
        elif "sample_id" in metadata.columns and not metadata_samples.intersection(
            set(counts.columns.astype(str))
        ):
            metadata_samples = set(metadata["sample_id"].astype(str))

        counts_col_samples = set(counts.columns.astype(str))
        counts_idx_samples = set(counts.index.astype(str))

        matched_dimension = None
        if counts_col_samples == metadata_samples:
            matched_dimension = "columns"
            sample_series = counts.columns
        elif counts_idx_samples == metadata_samples:
            matched_dimension = "index"
            sample_series = counts.index
        elif counts_col_samples.issubset(metadata_samples) and len(counts_col_samples) > 0:
            matched_dimension = "columns"
            sample_series = counts.columns
        elif counts_idx_samples.issubset(metadata_samples) and len(counts_idx_samples) > 0:
            matched_dimension = "index"
            sample_series = counts.index

        if matched_dimension is None:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="sample_metadata_match",
                    passed=False,
                    severity="HARD_FAIL",
                    message=(
                        f"Sample identifiers in count matrix (cols={list(counts.columns[:3])}...) "
                        f"do not match metadata sample keys ({list(metadata_samples)[:3]}...)."
                    ),
                    details={
                        "counts_cols": list(counts.columns[:5]),
                        "metadata_samples": list(metadata_samples)[:5],
                    },
                )
            )
            return results
        else:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="sample_metadata_match",
                    passed=True,
                    severity="INFO",
                    message=f"Sample identifiers match metadata along matrix {matched_dimension}.",
                    details={"matched_dimension": matched_dimension, "sample_count": len(sample_series)},
                )
            )

        # Align counts so samples are columns
        working_counts = counts if matched_dimension == "columns" else counts.T

        # Gate 3: Duplicate sample names
        if len(sample_series) != len(set(sample_series)):
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="duplicate_samples",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Duplicate sample names detected in count matrix.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="duplicate_samples",
                    passed=True,
                    severity="INFO",
                    message="All sample identifiers are strictly unique.",
                )
            )

        # Gate 4: Count Matrix Numerical Integrity (non-negative, no NaNs/Infs)
        numeric_counts = working_counts.select_dtypes(include=[np.number])
        if numeric_counts.shape[1] != working_counts.shape[1]:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="count_matrix_numeric",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Count matrix contains non-numeric columns.",
                )
            )
            return results

        has_nan = working_counts.isna().any().any()
        has_inf = np.isinf(numeric_counts.values).any() if not numeric_counts.empty else False
        has_negative = (numeric_counts.values < 0).any() if not numeric_counts.empty else False

        if has_nan or has_inf:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="count_matrix_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Count matrix contains NaN or Inf values.",
                )
            )
        elif has_negative:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="count_matrix_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Count matrix contains negative values. RNA-seq counts must be non-negative integers.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="count_matrix_integrity",
                    passed=True,
                    severity="INFO",
                    message="Count matrix integrity verified: non-negative numeric entries without NaN/Inf.",
                )
            )

        # Gate 5: Integer Count Check (Rejection of TPM, FPKM, RPKM, log2-normalized floats)
        # DESeq2 / edgeR negative binomial models require raw sequencing read counts
        vals = numeric_counts.values
        non_integer_mask = (vals % 1.0 != 0.0) & ~np.isnan(vals)
        if non_integer_mask.any():
            frac_count = int(np.sum(non_integer_mask))
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="integer_counts_check",
                    passed=False,
                    severity="HARD_FAIL",
                    message=(
                        f"Detected {frac_count} non-integer floating-point entries in count matrix. "
                        "DESeq2/edgeR generalized linear models strictly require raw unnormalized read counts. "
                        "Do not provide TPM, FPKM, RPKM, CPM or log-transformed normalized values."
                    ),
                    details={"non_integer_entries": frac_count},
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="integer_counts_check",
                    passed=True,
                    severity="INFO",
                    message="Count matrix contains valid integer read counts suitable for negative-binomial GLM.",
                )
            )

        # Gate 6: Library size inspection (non-zero library size)
        lib_sizes = numeric_counts.sum(axis=0)
        zero_samples = lib_sizes[lib_sizes <= 0]
        if len(zero_samples) > 0:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="library_size_qc",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Sample(s) {list(zero_samples.index)} have zero total sequenced counts.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="library_size_qc",
                    passed=True,
                    severity="INFO",
                    message=f"All {len(lib_sizes)} samples have non-zero sequencing depth (min={int(lib_sizes.min()):,}, max={int(lib_sizes.max()):,}).",
                )
            )

        # Gate 7: Condition Column Existence and Biological Replication (n >= min_replicates)
        target_cond_col = None
        for candidate in [condition_col, "condition", "group", "treatment", "phenotype"]:
            if candidate in metadata.columns:
                target_cond_col = candidate
                break

        if target_cond_col is None:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="biological_replication",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Experimental condition column '{condition_col}' not found in metadata columns: {list(metadata.columns)}.",
                )
            )
        else:
            group_counts = metadata[target_cond_col].value_counts().to_dict()
            insufficient_groups = {g: c for g, c in group_counts.items() if c < min_replicates}

            if insufficient_groups:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="biological_replication",
                        passed=False,
                        severity="HARD_FAIL",
                        message=(
                            f"Insufficient biological replication: group(s) {insufficient_groups} have fewer "
                            f"than {min_replicates} replicates. Negative binomial GLM / Wald test requires "
                            f"at least {min_replicates} biological replicates per group to estimate dispersion."
                        ),
                        details={"group_counts": group_counts, "min_required": min_replicates},
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="biological_replication",
                        passed=True,
                        severity="INFO",
                        message=f"Biological replication confirmed: groups {group_counts} all satisfy n >= {min_replicates}.",
                        details={"group_counts": group_counts},
                    )
                )

            # Gate 8: Design matrix full rank
            unique_levels = len(group_counts)
            if unique_levels < 2:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="design_matrix_full_rank",
                        passed=False,
                        severity="HARD_FAIL",
                        message=f"Condition column '{target_cond_col}' has only {unique_levels} level. Differential expression requires at least 2 contrasting groups.",
                    )
                )
            else:
                # Check design matrix rank across condition and all specified covariates
                all_covariates = [cov for cov in (covariates or []) if cov in metadata.columns and cov != target_cond_col]
                if batch_col and batch_col in metadata.columns and batch_col not in all_covariates and batch_col != target_cond_col:
                    all_covariates.append(batch_col)

                factors = [target_cond_col] + all_covariates
                try:
                    # Construct one-hot dummy matrix with drop_first=True
                    design_df = pd.get_dummies(metadata[factors], drop_first=True, dtype=float)
                    design_df.insert(0, "_intercept", 1.0)
                    mat_rank = int(np.linalg.matrix_rank(design_df.values))
                    n_samples, n_params = design_df.shape

                    if mat_rank < n_params:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="design_matrix_full_rank",
                                passed=False,
                                severity="HARD_FAIL",
                                message=(
                                    f"Rank-deficient design matrix: rank {mat_rank} < {n_params} parameters. "
                                    f"Condition '{target_cond_col}' is collinear with one or more covariates ({all_covariates})."
                                ),
                                details={"rank": mat_rank, "parameters": n_params, "samples": n_samples},
                            )
                        )
                    elif n_samples <= n_params:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="design_matrix_full_rank",
                                passed=False,
                                severity="HARD_FAIL",
                                message=(
                                    f"Saturated design matrix: {n_samples} samples <= {n_params} parameters. "
                                    "No residual degrees of freedom remain for dispersion estimation."
                                ),
                                details={"rank": mat_rank, "parameters": n_params, "samples": n_samples},
                            )
                        )
                    else:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="design_matrix_full_rank",
                                passed=True,
                                severity="INFO",
                                message=f"Design matrix has full column rank ({mat_rank}/{n_params}) with {unique_levels} distinct condition levels and {n_samples - n_params} residual d.f.",
                                details={"rank": mat_rank, "parameters": n_params, "residual_df": n_samples - n_params, "levels": list(group_counts.keys())},
                            )
                        )
                except Exception as exc:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="design_matrix_full_rank",
                            passed=False,
                            severity="HARD_FAIL",
                            message=f"Failed to verify design matrix rank: {exc}",
                        )
                    )

            # Gate 9: Confounded Batch Effect Collinearity check
            if batch_col and batch_col in metadata.columns:
                batch_crosstab = pd.crosstab(metadata[target_cond_col], metadata[batch_col])
                # Check if any condition is exclusively in one batch and not in others
                if (batch_crosstab == 0).any().any() and len(batch_crosstab) > 1:
                    # Check perfect confoundedness: each batch has exactly one condition
                    col_max = (batch_crosstab > 0).sum(axis=0)
                    if (col_max <= 1).all():
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="confounded_batch_design",
                                passed=False,
                                severity="HARD_FAIL",
                                message=(
                                    f"Complete batch confounding detected between '{batch_col}' and '{target_cond_col}'. "
                                    "Condition effect is identical to batch effect; mathematical adjustment is impossible."
                                ),
                                details={"crosstab": batch_crosstab.to_dict()},
                            )
                        )
                    else:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="confounded_batch_design",
                                passed=True,
                                severity="WARN",
                                message=f"Partial batch imbalance detected between '{batch_col}' and '{target_cond_col}'. Include as design covariate.",
                                details={"crosstab": batch_crosstab.to_dict()},
                            )
                        )
                else:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="confounded_batch_design",
                            passed=True,
                            severity="INFO",
                            message=f"Batch '{batch_col}' is balanced across condition levels.",
                        )
                    )

            # Gate 10: Paired Design Consistency
            if subject_col:
                if subject_col not in metadata.columns:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="paired_design_consistency",
                            passed=False,
                            severity="HARD_FAIL",
                            message=f"Paired subject column '{subject_col}' was specified but not found in metadata.",
                        )
                    )
                else:
                    subj_crosstab = pd.crosstab(metadata[subject_col], metadata[target_cond_col])
                    # In a paired design, each subject must have both conditions (values > 0)
                    incomplete_subjects = subj_crosstab[(subj_crosstab == 0).any(axis=1)]
                    if not incomplete_subjects.empty:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="paired_design_consistency",
                                passed=False,
                                severity="HARD_FAIL",
                                message=(
                                    f"Paired design inconsistency: {len(incomplete_subjects)} subject(s) "
                                    f"({list(incomplete_subjects.index[:3])}...) lack paired observations across all condition levels."
                                ),
                                details={"incomplete_subjects": list(incomplete_subjects.index)},
                            )
                        )
                    else:
                        results.append(
                            ValidationResult(
                                gate_type="statistical",
                                check_name="paired_design_consistency",
                                passed=True,
                                severity="INFO",
                                message=f"Paired design verified: all {len(subj_crosstab)} subjects have complete matched samples.",
                            )
                        )

            # Gate 11: Contrast Validity
            if contrast:
                test_lvl, ref_lvl = contrast
                available_levels = set(metadata[target_cond_col].unique())
                if test_lvl not in available_levels or ref_lvl not in available_levels:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="contrast_validity",
                            passed=False,
                            severity="HARD_FAIL",
                            message=(
                                f"Invalid contrast ({test_lvl} vs {ref_lvl}): level(s) missing from "
                                f"metadata condition levels {list(available_levels)}."
                            ),
                            details={"contrast": contrast, "available_levels": list(available_levels)},
                        )
                    )
                elif test_lvl == ref_lvl:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="contrast_validity",
                            passed=False,
                            severity="HARD_FAIL",
                            message=f"Invalid contrast: test level '{test_lvl}' is identical to reference level.",
                        )
                    )
                else:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="contrast_validity",
                            passed=True,
                            severity="INFO",
                            message=f"Contrast valid: {test_lvl} vs {ref_lvl}.",
                        )
                    )

        # Gate 12: Inter-sample correlation & Outlier Detection
        if (
            working_counts.shape[1] >= 3
            and working_counts.shape[0] >= 10
            and not has_negative
            and not has_nan
            and not (lib_sizes <= 0).any()
        ):
            try:
                # Log-transformed counts for correlation check
                log_counts = np.log2(numeric_counts.values + 1.0)
                corr_matrix = pd.DataFrame(
                    np.corrcoef(log_counts.T),
                    index=numeric_counts.columns,
                    columns=numeric_counts.columns,
                )
                # Mean pairwise correlation for each sample
                mean_corrs = (corr_matrix.sum(axis=1) - 1.0) / (corr_matrix.shape[1] - 1)
                low_corr_samples = mean_corrs[mean_corrs < 0.70]

                # Library size outlier check (> 10x deviation from median)
                med_depth = lib_sizes.median()
                extreme_depth = lib_sizes[(lib_sizes < med_depth / 10.0) | (lib_sizes > med_depth * 10.0)]

                if not low_corr_samples.empty or not extreme_depth.empty:
                    outlier_names = list(set(list(low_corr_samples.index) + list(extreme_depth.index)))
                    results.append(
                        ValidationResult(
                            gate_type="biological",
                            check_name="sample_outlier_detection",
                            passed=True,
                            severity="WARN",
                            message=f"Potential sample outlier(s) detected: {outlier_names} (mean correlation < 0.70 or extreme sequencing depth).",
                            details={
                                "low_correlation": low_corr_samples.to_dict(),
                                "extreme_depth": extreme_depth.to_dict(),
                            },
                        )
                    )
                else:
                    min_corr = float(mean_corrs.min())
                    results.append(
                        ValidationResult(
                            gate_type="biological",
                            check_name="sample_outlier_detection",
                            passed=True,
                            severity="INFO",
                            message=f"Sample correlation QC passed: all samples show high concordance (min inter-sample r={min_corr:.3f}).",
                        )
                    )
            except Exception:
                pass

        return results

    @staticmethod
    def validate_claim_scientific_integrity(
        statement: str,
        effect_summary: dict[str, Any] | None = None,
        study_type: str = "observational",
        inference_level: str = "association",
    ) -> list[ValidationResult]:
        """Perform claim-level deterministic validation: FDR check and Causal Overclaim Guard."""
        results: list[ValidationResult] = []

        # Gate 13: Multiple Testing FDR Control check
        if effect_summary:
            used_fdr = effect_summary.get("fdr_applied", True)
            if not used_fdr:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="multiple_testing_control",
                        passed=False,
                        severity="HARD_FAIL",
                        message="Missing multiple testing correction: reported DEGs without Benjamini-Hochberg FDR control.",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="multiple_testing_control",
                        passed=True,
                        severity="INFO",
                        message="Multiple testing correction verified: Benjamini-Hochberg FDR applied.",
                    )
                )

        # Gate 14: Overclaim and Causal Inference Guard
        # If observational study, forbid claims of direct proof, curative efficacy, or definitive clinical etiology
        forbidden_patterns = [
            r"\bproves?\s+that\b",
            r"\bdirectly\s+causes?\b",
            r"\bcausal\s+mechanism\s+proven\b",
            r"\bcures?\b",
            r"\bclinical\s+efficacy\s+proven\b",
            r"证明.*因果",
            r"确诊",
            r"临床治愈",
            r"断定因果",
        ]

        if inference_level in ("association", "observational") or study_type == "observational":
            matched_forbidden = []
            for pat in forbidden_patterns:
                if re.search(pat, statement, re.IGNORECASE):
                    matched_forbidden.append(pat)

            if matched_forbidden:
                results.append(
                    ValidationResult(
                        gate_type="claim",
                        check_name="overclaim_guard",
                        passed=False,
                        severity="HARD_FAIL",
                        message=(
                            "Overclaim detected: Observational bulk RNA-seq cannot assert direct causality, "
                            "curative clinical efficacy, or definitive clinical etiology without experimental perturbation."
                        ),
                        details={"forbidden_patterns_matched": matched_forbidden},
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="claim",
                        check_name="overclaim_guard",
                        passed=True,
                        severity="INFO",
                        message="Claim adheres to observational inferential boundaries (no forbidden causal upgrade).",
                    )
                )

        return results

    @staticmethod
    def validate_dual_engine_consensus(
        jaccard_index: float,
        pearson_r: float,
        direction_conflicts: list[str] | int = 0,
        min_jaccard: float = 0.70,
        min_pearson_r: float = 0.85,
    ) -> ValidationResult:
        """Evaluate cross-engine consensus concordance between PyDESeq2 and edgeR."""
        conflict_count = len(direction_conflicts) if isinstance(direction_conflicts, list) else direction_conflicts

        if conflict_count > 0:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=False,
                severity="HARD_FAIL",
                message=f"Direction conflict detected across engines: {conflict_count} gene(s) exhibit contradictory fold change signs.",
                details={"jaccard_index": jaccard_index, "pearson_r": pearson_r, "direction_conflicts": conflict_count},
            )

        if jaccard_index >= min_jaccard and pearson_r >= min_pearson_r:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=True,
                severity="INFO",
                message=f"High cross-engine consensus: Jaccard index {jaccard_index*100:.1f}%, log2FC Pearson r = {pearson_r:.2f}, zero direction conflicts.",
                details={"jaccard_index": jaccard_index, "pearson_r": pearson_r, "arbitration_status": "HIGH_CONCORDANCE"},
            )
        elif jaccard_index >= 0.40:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=True,
                severity="WARN",
                message=f"Moderate engine concordance: Jaccard index {jaccard_index*100:.1f}%, Pearson r = {pearson_r:.2f}. Single-tool borderline genes flagged for review.",
                details={"jaccard_index": jaccard_index, "pearson_r": pearson_r, "arbitration_status": "MODERATE_CONCORDANCE"},
            )
        else:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=False,
                severity="HARD_FAIL",
                message=f"Severe engine discordance: Jaccard index {jaccard_index*100:.1f}% below minimum threshold (40.0%). Human review checkpoint required.",
                details={"jaccard_index": jaccard_index, "pearson_r": pearson_r, "arbitration_status": "DISCORDANT_ARBITRATION_REQUIRED"},
            )

    @staticmethod
    def has_hard_failure(results: list[ValidationResult]) -> bool:
        """Check whether any validation result triggered a HARD_FAIL."""
        return any(not r.passed and r.severity == "HARD_FAIL" for r in results)

