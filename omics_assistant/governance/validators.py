"""Deterministic Scientific Validation Gates for Bulk RNA-seq & Biomedical OS.

Enforces hard deterministic constraints (sample matching, non-negative integers,
raw integer counts, biological replication n >= 2, design matrix rank, batch confounding,
contrast validity, paired design consistency, outlier detection, and causal overclaim guards).
Scientific hard constraints are never delegated to LLM free-form judgement.
"""

from __future__ import annotations

import math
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
        if "sample" in metadata.columns and not metadata_samples.intersection(set(counts.columns.astype(str))):
            metadata_samples = set(metadata["sample"].astype(str))
        elif "sample_id" in metadata.columns and not metadata_samples.intersection(set(counts.columns.astype(str))):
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
                all_covariates = [
                    cov for cov in (covariates or []) if cov in metadata.columns and cov != target_cond_col
                ]
                if (
                    batch_col
                    and batch_col in metadata.columns
                    and batch_col not in all_covariates
                    and batch_col != target_cond_col
                ):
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
                                details={
                                    "rank": mat_rank,
                                    "parameters": n_params,
                                    "residual_df": n_samples - n_params,
                                    "levels": list(group_counts.keys()),
                                },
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
        jaccard_index: float | None,
        pearson_r: float | None,
        direction_conflicts: list[str] | int = 0,
        min_jaccard: float = 0.70,
        min_pearson_r: float = 0.85,
    ) -> ValidationResult:
        """Evaluate cross-engine consensus concordance between Python and R logCPM results."""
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

        correlation = f"{pearson_r:.2f}" if pearson_r is not None else "not applicable (constant effects)"
        if jaccard_index is None:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=True,
                severity="INFO",
                message=f"Neither engine reported hits. Jaccard is not applicable. LogCPM effect Pearson r = {correlation}.",
                details={"jaccard_index": None, "pearson_r": pearson_r, "arbitration_status": "NO_DISCOVERIES"},
            )
        if jaccard_index >= min_jaccard and pearson_r is not None and pearson_r >= min_pearson_r:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=True,
                severity="INFO",
                message=f"High cross-engine consensus: Jaccard index {jaccard_index * 100:.1f}%, logCPM effect Pearson r = {correlation}, zero direction conflicts.",
                details={
                    "jaccard_index": jaccard_index,
                    "pearson_r": pearson_r,
                    "arbitration_status": "HIGH_CONCORDANCE",
                },
            )
        elif jaccard_index >= 0.40:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=True,
                severity="WARN",
                message=f"Moderate engine concordance: Jaccard index {jaccard_index * 100:.1f}%, Pearson r = {correlation}. Review engine results.",
                details={
                    "jaccard_index": jaccard_index,
                    "pearson_r": pearson_r,
                    "arbitration_status": "MODERATE_CONCORDANCE",
                },
            )
        else:
            return ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=False,
                severity="HARD_FAIL",
                message=f"Severe engine discordance: Jaccard index {jaccard_index * 100:.1f}% below minimum threshold (40.0%). Human review checkpoint required.",
                details={
                    "jaccard_index": jaccard_index,
                    "pearson_r": pearson_r,
                    "arbitration_status": "DISCORDANT_ARBITRATION_REQUIRED",
                },
            )

    @staticmethod
    def validate_scrna_inputs(
        counts: pd.DataFrame | None,
        metadata: pd.DataFrame,
        condition_col: str = "condition",
        donor_col: str | None = None,
        mt_col: str | None = None,
        doublet_col: str | None = None,
        min_donors_per_group: int = 2,
    ) -> list[ValidationResult]:
        """Deterministic QC & pseudoreplication gates for single-cell RNA-seq (scRNA-seq)."""
        results: list[ValidationResult] = []
        if metadata.empty:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_metadata",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Single-cell metadata / obs table is empty.",
                )
            )
            return results

        working_counts: pd.DataFrame | None = None
        if counts is not None and not counts.empty:
            meta_ids = set(metadata.index.astype(str))
            col_ids = set(counts.columns.astype(str))
            idx_ids = set(counts.index.astype(str))
            if col_ids.issubset(meta_ids) and col_ids:
                working_counts = counts
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="sample_metadata_match",
                        passed=True,
                        severity="INFO",
                        message=f"Matched {len(col_ids)} cell/sample barcodes along matrix columns.",
                    )
                )
            elif idx_ids.issubset(meta_ids) and idx_ids:
                working_counts = counts.T
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="sample_metadata_match",
                        passed=True,
                        severity="INFO",
                        message=f"Matched {len(idx_ids)} cell/sample barcodes along matrix index.",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="sample_metadata_match",
                        passed=False,
                        severity="HARD_FAIL",
                        message="Cell/sample barcodes in matrix do not align with metadata index.",
                    )
                )
                return results

        # 1. Mitochondrial fraction QC
        resolved_mt_col = mt_col or next(
            (c for c in ("pct_counts_mt", "percent.mt", "mito_pct", "mt_frac", "pct_mt") if c in metadata.columns),
            None,
        )
        mt_pct_series: pd.Series | None = None
        if resolved_mt_col and resolved_mt_col in metadata.columns:
            raw_mt = pd.to_numeric(metadata[resolved_mt_col], errors="coerce").dropna()
            if not raw_mt.empty:
                # pct_counts_mt is already a percentage, even when every cell is below 1%.
                is_fraction = resolved_mt_col != "pct_counts_mt" and float(raw_mt.max()) <= 1.0
                mt_pct_series = raw_mt * 100.0 if is_fraction else raw_mt
        elif working_counts is not None:
            num_counts = working_counts.apply(pd.to_numeric, errors="coerce").fillna(0.0)
            gene_names = num_counts.index.astype(str)
            mt_mask = gene_names.str.upper().str.startswith(("MT-", "MT_"))
            if bool(mt_mask.any()):
                totals = num_counts.sum(axis=0)
                nonzero = totals > 0
                if bool(nonzero.any()):
                    mt_pct_series = (num_counts.loc[mt_mask, nonzero].sum(axis=0) / totals[nonzero]) * 100.0

        if mt_pct_series is not None and not mt_pct_series.empty:
            median_mt = float(mt_pct_series.median())
            high_mt_frac = float((mt_pct_series > 20.0).mean())
            if median_mt > 50.0 or high_mt_frac > 0.80:
                results.append(
                    ValidationResult(
                        gate_type="biological",
                        check_name="scrna_mitochondrial_qc",
                        passed=False,
                        severity="HARD_FAIL",
                        message=(
                            f"Severe mitochondrial RNA contamination: median {median_mt:.1f}% "
                            f"({high_mt_frac * 100:.1f}% cells > 20% mtRNA)."
                        ),
                        details={"median_mt_pct": round(median_mt, 2), "high_mt_cell_fraction": round(high_mt_frac, 4)},
                    )
                )
            elif high_mt_frac > 0.15:
                results.append(
                    ValidationResult(
                        gate_type="biological",
                        check_name="scrna_mitochondrial_qc",
                        passed=True,
                        severity="WARN",
                        message=(
                            f"{high_mt_frac * 100:.1f}% of cells exceed 20% mitochondrial reads "
                            f"(median {median_mt:.1f}%); filter dying/ambient-stressed cells prior to DE."
                        ),
                        details={"median_mt_pct": round(median_mt, 2), "high_mt_cell_fraction": round(high_mt_frac, 4)},
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="biological",
                        check_name="scrna_mitochondrial_qc",
                        passed=True,
                        severity="INFO",
                        message=f"Mitochondrial QC passed: median {median_mt:.1f}% ({high_mt_frac * 100:.1f}% cells > 20%).",
                        details={"median_mt_pct": round(median_mt, 2), "high_mt_cell_fraction": round(high_mt_frac, 4)},
                    )
                )

        # 2. Doublet QC
        resolved_dbl_col = doublet_col or next(
            (
                c
                for c in ("predicted_doublet", "is_doublet", "scDblFinder.class", "doublet_score")
                if c in metadata.columns
            ),
            None,
        )
        if resolved_dbl_col and resolved_dbl_col in metadata.columns:
            col_vals = metadata[resolved_dbl_col]
            if resolved_dbl_col == "doublet_score":
                scores = pd.to_numeric(col_vals, errors="coerce").dropna()
                dbl_rate = float((scores > 0.35).mean()) if not scores.empty else 0.0
            else:
                str_vals = col_vals.astype(str).str.strip().str.lower()
                dbl_rate = float(str_vals.isin({"true", "1", "doublet", "yes"}).mean())
            if dbl_rate > 0.35:
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="scrna_doublet_qc",
                        passed=False,
                        severity="HARD_FAIL",
                        message=f"Unfiltered multiplet contamination: {dbl_rate * 100:.1f}% predicted doublets retained.",
                        details={"doublet_fraction": round(dbl_rate, 4)},
                    )
                )
            elif dbl_rate > 0.10:
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="scrna_doublet_qc",
                        passed=True,
                        severity="WARN",
                        message=f"{dbl_rate * 100:.1f}% predicted doublets present in '{resolved_dbl_col}'; filter before clustering/DE.",
                        details={"doublet_fraction": round(dbl_rate, 4)},
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="computational",
                        check_name="scrna_doublet_qc",
                        passed=True,
                        severity="INFO",
                        message=f"Doublet QC verified ({dbl_rate * 100:.1f}% flagged in '{resolved_dbl_col}').",
                        details={"doublet_fraction": round(dbl_rate, 4)},
                    )
                )

        # 3. Condition & Donor Pseudoreplication Guard
        target_cond = next(
            (c for c in (condition_col, "condition", "group", "treatment", "status") if c and c in metadata.columns),
            None,
        )
        resolved_donor = donor_col or next(
            (
                c
                for c in ("donor", "donor_id", "patient", "patient_id", "subject", "individual", "sample_id")
                if c in metadata.columns and c != target_cond
            ),
            None,
        )
        if target_cond is not None:
            if resolved_donor is not None:
                donors_per_group = metadata.groupby(target_cond)[resolved_donor].nunique(dropna=True).to_dict()
                donors_per_group = {str(k): int(v) for k, v in donors_per_group.items()}
                under_replicated = {g: n for g, n in donors_per_group.items() if n < min_donors_per_group}
                if under_replicated:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="scrna_donor_pseudoreplication",
                            passed=False,
                            severity="HARD_FAIL",
                            message=(
                                f"Donor pseudoreplication detected: condition group(s) {under_replicated} have "
                                f"fewer than {min_donors_per_group} biological donors in '{resolved_donor}'. "
                                "Cell-level Wilcox/t-tests across n=1 donor inflate Type I error; use donor pseudobulk with >=2 donors/group."
                            ),
                            details={"donors_per_group": donors_per_group, "donor_column": resolved_donor},
                        )
                    )
                elif any(n == 2 for n in donors_per_group.values()):
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="scrna_donor_pseudoreplication",
                            passed=True,
                            severity="WARN",
                            message=(
                                f"Marginal donor sample size ({donors_per_group} in '{resolved_donor}'); "
                                "aggregate cell counts to donor-level pseudobulk before DE."
                            ),
                            details={"donors_per_group": donors_per_group, "donor_column": resolved_donor},
                        )
                    )
                else:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="scrna_donor_pseudoreplication",
                            passed=True,
                            severity="INFO",
                            message=f"Biological donor replication verified across '{resolved_donor}': {donors_per_group}.",
                            details={"donors_per_group": donors_per_group, "donor_column": resolved_donor},
                        )
                    )
            else:
                cell_counts = {str(k): int(v) for k, v in metadata[target_cond].value_counts().items()}
                if len(metadata) > 20:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="scrna_donor_pseudoreplication",
                            passed=True,
                            severity="WARN",
                            message=(
                                f"No donor/patient column found alongside {len(metadata)} cells ({cell_counts}). "
                                "Verify biological donor IDs to avoid cell-level pseudoreplication."
                            ),
                            details={"cell_counts": cell_counts},
                        )
                    )
                else:
                    insufficient = {g: c for g, c in cell_counts.items() if c < min_donors_per_group}
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="scrna_donor_pseudoreplication",
                            passed=not bool(insufficient),
                            severity="HARD_FAIL" if insufficient else "INFO",
                            message=(
                                f"Insufficient biological replicates {insufficient}."
                                if insufficient
                                else f"Pseudobulk sample replication verified: {cell_counts}."
                            ),
                            details={"group_counts": cell_counts},
                        )
                    )
        return results

    @staticmethod
    def validate_clinical_survival_inputs(
        metadata: pd.DataFrame,
        time_col: str | None = None,
        event_col: str | None = None,
        condition_col: str | None = None,
        covariates: list[str] | None = None,
        min_epv: float = 10.0,
    ) -> list[ValidationResult]:
        """Deterministic EPV, time/event integrity, PH proxy, and covariate checks for clinical survival cohorts."""
        results: list[ValidationResult] = []
        if metadata.empty:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_metadata",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Clinical survival cohort table is empty.",
                )
            )
            return results

        resolved_time = time_col or next(
            (
                c
                for c in (
                    "time",
                    "os_time",
                    "survival_time",
                    "survival_months",
                    "os_months",
                    "futime",
                    "pfs_time",
                    "follow_up_days",
                )
                if c in metadata.columns
            ),
            None,
        )
        resolved_event = event_col or next(
            (
                c
                for c in ("event", "status", "os_event", "vital_status", "deceased", "pfs_event")
                if c in metadata.columns
            ),
            None,
        )
        if resolved_time not in metadata.columns or resolved_event not in metadata.columns:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="survival_time_event_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message=(
                        f"Missing survival follow-up time or event status column in {list(metadata.columns)}. "
                        "Expected columns such as (time/os_time, event/status)."
                    ),
                )
            )
            return results

        times = pd.to_numeric(metadata[resolved_time], errors="coerce")
        raw_ev = metadata[resolved_event]
        if raw_ev.dtype == object or str(raw_ev.dtype).startswith("string"):
            mapped_ev = (
                raw_ev.astype(str)
                .str.strip()
                .str.lower()
                .map({"1": 1, "0": 0, "dead": 1, "deceased": 1, "alive": 0, "living": 0, "true": 1, "false": 0})
            )
            events = pd.to_numeric(mapped_ev, errors="coerce")
        else:
            events = pd.to_numeric(raw_ev, errors="coerce")
            if set(events.dropna().unique()) == {1.0, 2.0}:
                events = events - 1.0

        valid_mask = times.notna() & events.notna() & np.isfinite(times)
        valid_times = times[valid_mask]
        valid_events = events[valid_mask]
        unique_ev = set(valid_events.unique())

        if valid_times.empty or (valid_times < 0).any() or float(valid_times.max()) <= 0:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_time_event_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Invalid survival follow-up times in '{resolved_time}': negative or all-zero durations.",
                )
            )
            return results
        if not unique_ev.issubset({0.0, 1.0}):
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_time_event_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Event indicator '{resolved_event}' contains non-binary values {sorted(unique_ev)}.",
                )
            )
            return results

        total_events = int(valid_events.sum())
        if total_events == 0:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_time_event_integrity",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Zero observed events in '{resolved_event}'; Cox/log-rank hazard estimation is undefined.",
                )
            )
            return results

        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="survival_time_event_integrity",
                passed=True,
                severity="INFO",
                message=(
                    f"Verified {len(valid_times)} subjects with {total_events} events "
                    f"(median follow-up {float(valid_times.median()):.2f})."
                ),
                details={"n_subjects": int(len(valid_times)), "n_events": total_events},
            )
        )

        # EPV check
        predictors = [
            c
            for c in dict.fromkeys([*([condition_col] if condition_col else []), *(covariates or [])])
            if c in metadata.columns and c not in {resolved_time, resolved_event}
        ]
        if predictors:
            dummy_df = pd.get_dummies(metadata.loc[valid_mask, predictors], drop_first=True, dtype=float)
            n_df = max(1, int(dummy_df.shape[1]))
        else:
            n_df = 1
        epv = total_events / float(n_df)
        if total_events < 5 or epv < 2.0:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_events_per_variable",
                    passed=False,
                    severity="HARD_FAIL",
                    message=(
                        f"Insufficient events per variable: {total_events} events across {n_df} model parameter(s) "
                        f"(EPV = {epv:.2f} < 2.0; minimum >= 5 events and EPV >= 2 required)."
                    ),
                    details={"events": total_events, "parameters": n_df, "epv": round(epv, 2)},
                )
            )
        elif epv < min_epv:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_events_per_variable",
                    passed=True,
                    severity="WARN",
                    message=(
                        f"Low events-per-variable ratio: EPV = {epv:.1f} ({total_events} events / {n_df} df < {min_epv:.0f} Peduzzi rule). "
                        "Use penalized Cox regression or parsimonious covariate adjustment."
                    ),
                    details={"events": total_events, "parameters": n_df, "epv": round(epv, 2)},
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_events_per_variable",
                    passed=True,
                    severity="INFO",
                    message=f"Events-per-variable check passed: EPV = {epv:.1f} ({total_events} events / {n_df} df).",
                    details={"events": total_events, "parameters": n_df, "epv": round(epv, 2)},
                )
            )

        # Proportional Hazards Schoenfeld-proxy check among uncensored events
        if predictors and total_events >= 6:
            ev_idx = valid_events[valid_events == 1.0].index
            ev_times_rank = valid_times.loc[ev_idx].rank()
            ph_violations: list[str] = []
            dummy_ev = dummy_df.loc[ev_idx]
            for col in dummy_ev.columns:
                vals = dummy_ev[col].dropna()
                if vals.nunique() >= 2 and len(vals) >= 6:
                    aligned_t = ev_times_rank.loc[vals.index]
                    r_val = float(aligned_t.corr(vals.rank(), method="pearson"))
                    if math.isfinite(r_val):
                        if abs(r_val) >= 0.999999:
                            pval = 0.0
                        else:
                            n_obs = len(vals)
                            z_stat = abs(r_val) * math.sqrt(max(1.0, n_obs - 2.0) / max(1e-12, 1.0 - r_val * r_val))
                            # Normal tail approximation for two-sided |t| on n >= 6
                            pval = math.erfc(z_stat / math.sqrt(2.0))
                        if pval < 0.05:
                            ph_violations.append(f"{col} (p={pval:.3g})")
            if ph_violations:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="survival_ph_assumption",
                        passed=True,
                        severity="WARN",
                        message=(
                            f"Potential non-proportional hazards time-trend detected for {', '.join(ph_violations)}; "
                            "verify Schoenfeld residuals and consider stratified Cox or RMST."
                        ),
                        details={"flagged_terms": ph_violations},
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="survival_ph_assumption",
                        passed=True,
                        severity="INFO",
                        message="No significant rank-time hazard non-proportionality detected across uncensored events.",
                    )
                )

        # Covariate rank & confounding adjustment check
        active_covs = [
            c
            for c in (covariates or [])
            if c in metadata.columns and c not in {resolved_time, resolved_event, condition_col}
        ]
        if predictors:
            design = dummy_df.fillna(0.0)
            if design.shape[1] > 0:
                rank = int(np.linalg.matrix_rank(design.values))
                if rank < design.shape[1]:
                    results.append(
                        ValidationResult(
                            gate_type="statistical",
                            check_name="survival_covariate_adjustment",
                            passed=False,
                            severity="HARD_FAIL",
                            message=f"Collinear survival predictors: rank {rank} < {design.shape[1]} columns across {predictors}.",
                        )
                    )
                    return results
        if not active_covs:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_covariate_adjustment",
                    passed=True,
                    severity="WARN",
                    message="Unadjusted univariate survival model: clinical confounders (e.g., age, stage, sex) are not included as covariates.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="survival_covariate_adjustment",
                    passed=True,
                    severity="INFO",
                    message=f"Multivariable survival covariates verified full-rank: {active_covs}.",
                )
            )
        return results

    @staticmethod
    def validate_proteomics_metabolomics_inputs(
        abundance: pd.DataFrame,
        metadata: pd.DataFrame,
        condition_col: str = "condition",
        covariates: list[str] | None = None,
        batch_col: str | None = None,
        subject_col: str | None = None,
        contrast: tuple[str, str] | None = None,
        min_replicates: int = 2,
    ) -> list[ValidationResult]:
        """Deterministic missingness, MNAR bias, scale, replication, and batch balance gates for proteomics/metabolomics."""
        results: list[ValidationResult] = []
        if abundance.empty or metadata.empty:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_inputs",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Proteomics/metabolomics abundance matrix or metadata is empty.",
                )
            )
            return results

        meta_ids = set(metadata.index.astype(str))
        col_ids = set(abundance.columns.astype(str))
        idx_ids = set(abundance.index.astype(str))
        if col_ids == meta_ids or (col_ids.issubset(meta_ids) and col_ids):
            working = abundance
            sample_series = abundance.columns
            matched_dim = "columns"
        elif idx_ids == meta_ids or (idx_ids.issubset(meta_ids) and idx_ids):
            working = abundance.T
            sample_series = abundance.index
            matched_dim = "index"
        else:
            results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="sample_metadata_match",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Sample identifiers in abundance matrix do not match metadata index.",
                )
            )
            return results

        results.append(
            ValidationResult(
                gate_type="computational",
                check_name="sample_metadata_match",
                passed=True,
                severity="INFO",
                message=f"Aligned {len(sample_series)} samples along abundance matrix {matched_dim}.",
            )
        )

        numeric = working.apply(pd.to_numeric, errors="coerce")
        total_cells = max(1, numeric.size)
        nan_frac = float(numeric.isna().sum().sum()) / total_cells
        zero_frac = float((numeric.fillna(1.0) == 0.0).sum().sum()) / total_cells
        effective_missing = nan_frac + (zero_frac if zero_frac > 0.15 else 0.0)
        has_inf = bool(np.isinf(numeric.fillna(0.0).values).any())

        if has_inf or nan_frac >= 0.80:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="omics_missingness_qc",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Abundance matrix failed integrity check (has_inf={has_inf}, missing={nan_frac * 100:.1f}% >= 80%).",
                )
            )
            return results

        # Check group-biased MNAR missingness
        mnar_features = 0
        if condition_col in metadata.columns:
            meta_by_str = metadata[~metadata.index.astype(str).duplicated(keep="first")].copy()
            meta_by_str.index = meta_by_str.index.astype(str)
            sample_keys = working.columns.astype(str)
            if sample_keys.isin(meta_by_str.index).all():
                aligned_cond = meta_by_str.loc[sample_keys, condition_col].astype(str)
                if aligned_cond.nunique() >= 2:
                    miss_by_group = numeric.isna().T.groupby(aligned_cond.to_numpy()).mean()
                    diff_miss = miss_by_group.max(axis=0) - miss_by_group.min(axis=0)
                    mnar_features = int((diff_miss >= 0.40).sum())

        if effective_missing > 0.25 or mnar_features > max(1, int(0.10 * len(numeric))):
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="omics_missingness_qc",
                    passed=True,
                    severity="WARN",
                    message=(
                        f"Elevated missingness ({effective_missing * 100:.1f}% total, {mnar_features} group-biased MNAR feature(s)); "
                        "apply left-censored MNAR imputation (MinProb/QRILC) and filter high-missingness features."
                    ),
                    details={"missing_fraction": round(effective_missing, 4), "mnar_features": mnar_features},
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="omics_missingness_qc",
                    passed=True,
                    severity="INFO",
                    message=f"Missingness QC passed ({effective_missing * 100:.1f}% missing across {len(numeric)} features).",
                    details={"missing_fraction": round(effective_missing, 4)},
                )
            )

        pos_vals = numeric.values[np.isfinite(numeric.values) & (numeric.values > 0)]
        if pos_vals.size > 0:
            max_v = float(np.max(pos_vals))
            med_v = max(1e-9, float(np.median(pos_vals)))
            if max_v > 1e5 and (max_v / med_v) > 1000.0:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="abundance_scale_check",
                        passed=True,
                        severity="WARN",
                        message=f"Raw unlogged intensity scale detected (max={max_v:.2e}, max/median={max_v / med_v:.0f}x); log2-transform and normalize (VSN/median) prior to limma.",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="abundance_scale_check",
                        passed=True,
                        severity="INFO",
                        message=f"Intensity scale suitable for linear modeling (max={max_v:.2f}, median={med_v:.2f}).",
                    )
                )

        if condition_col not in metadata.columns:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="biological_replication",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Condition column '{condition_col}' not found in metadata.",
                )
            )
            return results

        group_counts = {str(k): int(v) for k, v in metadata[condition_col].value_counts().items()}
        insufficient = {g: c for g, c in group_counts.items() if c < min_replicates}
        if insufficient:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="biological_replication",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Insufficient biological replication: {insufficient} < {min_replicates}.",
                    details={"group_counts": group_counts},
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="biological_replication",
                    passed=True,
                    severity="INFO",
                    message=f"Biological replication verified: {group_counts}.",
                    details={"group_counts": group_counts},
                )
            )

        eff_batch = batch_col or next(
            (c for c in ("batch", "run_batch", "plate") if c in metadata.columns and c != condition_col), None
        )
        if eff_batch and eff_batch in metadata.columns and len(group_counts) >= 2:
            ct = pd.crosstab(metadata[condition_col], metadata[eff_batch])
            if (ct == 0).any().any() and ((ct > 0).sum(axis=0) <= 1).all():
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="confounded_batch_design",
                        passed=False,
                        severity="HARD_FAIL",
                        message=f"Complete MS/assay batch confounding between '{eff_batch}' and '{condition_col}'.",
                    )
                )
            elif (ct == 0).any().any():
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="confounded_batch_design",
                        passed=True,
                        severity="WARN",
                        message=f"Partial batch imbalance across '{eff_batch}'; include batch covariate or ComBat/limma batch adjustment.",
                    )
                )
            else:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="confounded_batch_design",
                        passed=True,
                        severity="INFO",
                        message=f"Assay batch '{eff_batch}' is balanced across condition groups.",
                    )
                )

        if contrast:
            avail = set(metadata[condition_col].astype(str).unique())
            if contrast[0] == contrast[1] or contrast[0] not in avail or contrast[1] not in avail:
                results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="contrast_validity",
                        passed=False,
                        severity="HARD_FAIL",
                        message=f"Invalid contrast {contrast} for available condition levels {sorted(avail)}.",
                    )
                )
        return results

    @staticmethod
    def has_hard_failure(results: list[ValidationResult]) -> bool:
        """Check whether any validation result triggered a HARD_FAIL."""
        return any(not r.passed and r.severity == "HARD_FAIL" for r in results)
