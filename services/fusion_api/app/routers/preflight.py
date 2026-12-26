"""Workbench project overview and multi-omics study pre-flight routes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException

from services.fusion_api.app.artifact_helpers import _safe_artifact_file
from services.fusion_api.app.routers.project_files import _project_shared_workspace
from services.fusion_api.app.schemas import StudyPreflightRequest  # noqa: TC001

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from services.fusion_api.app.deps import FusionAppDeps
    from services.fusion_api.app.main_models import AuthenticatedUser
    from services.fusion_api.app.storage import FusionStorage


def _read_tabular_frame(path: Path, *, literal_columns: tuple[str | None, ...] = ()) -> Any:
    import pandas as pd

    if path.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("Tabular file exceeds 50 MB interactive pre-flight limit.")
    sep = "\t" if path.suffix.lower() == ".tsv" else ","
    header_cols = pd.read_csv(path, sep=sep, nrows=0, encoding_errors="replace").columns
    if len(header_cols) == 0:
        raise ValueError("Tabular file has no columns.")
    first_col = str(header_cols[0])
    dtypes = {col: str for col in (first_col, *literal_columns) if col}
    return pd.read_csv(
        path,
        sep=sep,
        index_col=0,
        dtype=dtypes,
        keep_default_na=False,
        na_values=[""],
        encoding_errors="replace",
    )


def _run_multiomics_preflight_checks(
    *,
    matrix_df: Any,
    metadata_df: Any,
    modality: str,
    condition_col: str | None,
    contrast: tuple[str, str] | None,
    subject_col: str | None,
    batch_col: str | None,
    covariates: list[str],
    min_replicates: int,
) -> tuple[list[dict[str, Any]], int, dict[str, int]]:
    import numpy as np
    import pandas as pd

    from omics_assistant.governance import DeterministicGateRunner, ValidationResult

    if matrix_df.empty:
        return (
            [
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_matrix",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Feature matrix is empty.",
                ).to_dict()
            ],
            0,
            {},
        )
    if metadata_df.empty:
        return (
            [
                ValidationResult(
                    gate_type="computational",
                    check_name="non_empty_metadata",
                    passed=False,
                    severity="HARD_FAIL",
                    message="Sample metadata table is empty.",
                ).to_dict()
            ],
            0,
            {},
        )

    meta_ids = set(metadata_df.index.astype(str))
    col_ids = set(matrix_df.columns.astype(str))
    idx_ids = set(matrix_df.index.astype(str))
    matched_samples = (
        len(col_ids & meta_ids) if len(col_ids & meta_ids) >= len(idx_ids & meta_ids) else len(idx_ids & meta_ids)
    )

    if not condition_col:
        align_ok = bool(col_ids.issubset(meta_ids) and col_ids) or bool(idx_ids.issubset(meta_ids) and idx_ids)
        return (
            [
                ValidationResult(
                    gate_type="computational",
                    check_name="sample_metadata_match",
                    passed=align_ok,
                    severity="INFO" if align_ok else "HARD_FAIL",
                    message=(
                        f"Matched {matched_samples} sample identifier(s) between matrix and metadata."
                        if align_ok
                        else "Matrix sample IDs do not align with metadata sample index."
                    ),
                ).to_dict()
            ],
            matched_samples,
            {},
        )

    groups: dict[str, int] = (
        {str(k): int(v) for k, v in metadata_df[condition_col].value_counts().items()}
        if condition_col in metadata_df.columns
        else {}
    )

    if modality == "bulk_rna_seq":
        results = DeterministicGateRunner.validate_bulk_rna_inputs(
            counts=matrix_df,
            metadata=metadata_df,
            condition_col=condition_col,
            covariates=covariates or None,
            batch_col=batch_col,
            subject_col=subject_col,
            contrast=contrast,
            min_replicates=min_replicates,
        )
        return [r.to_dict() for r in results], matched_samples, groups

    if modality == "single_cell":
        results = DeterministicGateRunner.validate_scrna_inputs(
            counts=matrix_df,
            metadata=metadata_df,
            condition_col=condition_col,
            donor_col=subject_col,
            min_donors_per_group=min_replicates,
        )
        return [r.to_dict() for r in results], matched_samples, groups

    if modality == "clinical_survival":
        results = DeterministicGateRunner.validate_clinical_survival_inputs(
            metadata=metadata_df,
            condition_col=condition_col,
            covariates=covariates or None,
        )
        return [r.to_dict() for r in results], len(metadata_df), groups

    if modality in {"proteomics", "metabolomics"}:
        results = DeterministicGateRunner.validate_proteomics_metabolomics_inputs(
            abundance=matrix_df,
            metadata=metadata_df,
            condition_col=condition_col,
            covariates=covariates or None,
            batch_col=batch_col,
            subject_col=subject_col,
            contrast=contrast,
            min_replicates=min_replicates,
        )
        return [r.to_dict() for r in results], matched_samples, groups

    # General multi-omics deterministic pre-flight (proteomics, metabolomics, single_cell, spatial, genomics, epigenomics)
    results: list[ValidationResult] = []
    matched_dim = None
    if col_ids == meta_ids or (col_ids.issubset(meta_ids) and len(col_ids) > 0):
        matched_dim = "columns"
        sample_series = matrix_df.columns
    elif idx_ids == meta_ids or (idx_ids.issubset(meta_ids) and len(idx_ids) > 0):
        matched_dim = "index"
        sample_series = matrix_df.index

    if matched_dim is None:
        results.append(
            ValidationResult(
                gate_type="computational",
                check_name="sample_metadata_match",
                passed=False,
                severity="HARD_FAIL",
                message="Sample identifiers in matrix do not match metadata sample index.",
            )
        )
        return [r.to_dict() for r in results], matched_samples, groups

    results.append(
        ValidationResult(
            gate_type="computational",
            check_name="sample_metadata_match",
            passed=True,
            severity="INFO",
            message=f"Sample identifiers match metadata along matrix {matched_dim} ({len(sample_series)} samples).",
        )
    )
    working = matrix_df if matched_dim == "columns" else matrix_df.T
    numeric = working.apply(pd.to_numeric, errors="coerce")
    total_cells = max(1, numeric.size)
    missing_frac = float(numeric.isna().sum().sum()) / total_cells
    has_inf = bool(np.isinf(numeric.fillna(0.0).values).any())

    if has_inf or missing_frac >= 0.95:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="abundance_matrix_integrity",
                passed=False,
                severity="HARD_FAIL",
                message="Matrix contains Inf values or >=95% non-numeric/missing entries.",
            )
        )
    elif missing_frac > 0.30:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="abundance_matrix_integrity",
                passed=True,
                severity="WARN",
                message=f"Missingness rate is {missing_frac * 100:.1f}% (>30%); MNAR/MAR imputation QC required.",
                details={"missing_fraction": round(missing_frac, 4)},
            )
        )
    else:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="abundance_matrix_integrity",
                passed=True,
                severity="INFO",
                message=f"Numeric abundance matrix verified (missingness {missing_frac * 100:.1f}%).",
                details={"missing_fraction": round(missing_frac, 4)},
            )
        )

    if condition_col not in metadata_df.columns:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="biological_replication",
                passed=False,
                severity="HARD_FAIL",
                message=f"Condition column '{condition_col}' is missing from metadata.",
            )
        )
        return [r.to_dict() for r in results], matched_samples, groups

    insufficient = {g: c for g, c in groups.items() if c < min_replicates}
    if insufficient:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="biological_replication",
                passed=False,
                severity="HARD_FAIL",
                message=f"Group(s) {insufficient} have fewer than {min_replicates} biological replicates.",
                details={"group_counts": groups},
            )
        )
    else:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="biological_replication",
                passed=True,
                severity="INFO",
                message=f"Biological replication satisfied across groups {groups} (n >= {min_replicates}).",
                details={"group_counts": groups},
            )
        )

    if len(groups) < 2:
        results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="design_matrix_full_rank",
                passed=False,
                severity="HARD_FAIL",
                message=f"Condition column '{condition_col}' requires at least 2 distinct levels.",
            )
        )
    else:
        all_covs = [c for c in covariates if c in metadata_df.columns and c != condition_col]
        if batch_col and batch_col in metadata_df.columns and batch_col not in all_covs and batch_col != condition_col:
            all_covs.append(batch_col)
        design_df = pd.get_dummies(metadata_df[[condition_col, *all_covs]], drop_first=True, dtype=float)
        design_df.insert(0, "_intercept", 1.0)
        rank = int(np.linalg.matrix_rank(design_df.values))
        n_samples, n_params = design_df.shape
        if rank < n_params or n_samples <= n_params:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="design_matrix_full_rank",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Design matrix is rank-deficient or saturated (rank={rank}, params={n_params}, samples={n_samples}).",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="design_matrix_full_rank",
                    passed=True,
                    severity="INFO",
                    message=f"Design matrix has full column rank ({rank}/{n_params}) with {n_samples - n_params} residual d.f.",
                )
            )

    if batch_col and batch_col in metadata_df.columns:
        ct = pd.crosstab(metadata_df[condition_col], metadata_df[batch_col])
        if (ct == 0).any().any() and len(ct) > 1 and ((ct > 0).sum(axis=0) <= 1).all():
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="confounded_batch_design",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Complete batch confounding detected between '{batch_col}' and '{condition_col}'.",
                )
            )
        elif (ct == 0).any().any() and len(ct) > 1:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="confounded_batch_design",
                    passed=True,
                    severity="WARN",
                    message=f"Partial batch imbalance between '{batch_col}' and '{condition_col}'; include as covariate.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="confounded_batch_design",
                    passed=True,
                    severity="INFO",
                    message=f"Batch '{batch_col}' is balanced across '{condition_col}'.",
                )
            )

    if contrast:
        avail = set(metadata_df[condition_col].astype(str).unique())
        if contrast[0] == contrast[1] or contrast[0] not in avail or contrast[1] not in avail:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="contrast_validity",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Invalid contrast ({contrast[0]} vs {contrast[1]}) for levels {sorted(avail)}.",
                )
            )
        else:
            results.append(
                ValidationResult(
                    gate_type="statistical",
                    check_name="contrast_validity",
                    passed=True,
                    severity="INFO",
                    message=f"Contrast valid: {contrast[0]} vs {contrast[1]}.",
                )
            )

    return [r.to_dict() for r in results], matched_samples, groups


def build_preflight_router(
    *,
    storage: FusionStorage,
    artifact_workspace_root: Path,
    deps: FusionAppDeps,
    executor_client_factory: Callable[[], Any] | None = None,
) -> APIRouter:
    router = APIRouter(tags=["workbench"])

    def _require_owned_project(project_id: str) -> AuthenticatedUser:
        user = deps.current_user()
        if storage.get_project_for_user(project_id, user) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return user

    @router.get("/api/v1/projects/{project_id}/overview")
    def get_project_overview(project_id: str) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        overview = storage.get_project_overview_for_user(project_id, user)
        if overview is None:
            raise HTTPException(status_code=404, detail="Project not found")
        python_pkgs = 0
        r_pkgs = 0
        if executor_client_factory is not None:
            try:
                client = executor_client_factory()
                if client is not None:
                    pkg_data = client.list_project_packages(project_id)
                    if isinstance(pkg_data, dict):
                        py_info = pkg_data.get("python")
                        r_info = pkg_data.get("r")
                        if isinstance(py_info, dict) and isinstance(py_info.get("packages"), list):
                            python_pkgs = len(py_info["packages"])
                        if isinstance(r_info, dict) and isinstance(r_info.get("packages"), list):
                            r_pkgs = len(r_info["packages"])
            except Exception:
                python_pkgs = 0
                r_pkgs = 0
        return {
            **overview,
            "python_packages_count": python_pkgs,
            "r_packages_count": r_pkgs,
            "locked_packages_count": python_pkgs + r_pkgs,
        }

    @router.post("/api/v1/projects/{project_id}/study-preflight")
    def run_project_study_preflight(project_id: str, payload: StudyPreflightRequest) -> dict[str, Any]:
        user = _require_owned_project(project_id)
        if (
            payload.matrix_project_file_id == payload.metadata_project_file_id
            and payload.modality != "clinical_survival"
        ):
            raise HTTPException(status_code=422, detail="Matrix and metadata must be distinct project files")
        matrix_record = storage.get_project_file_for_user(project_id, payload.matrix_project_file_id, user)
        metadata_record = storage.get_project_file_for_user(project_id, payload.metadata_project_file_id, user)
        if matrix_record is None or metadata_record is None:
            raise HTTPException(status_code=404, detail="Selected project file not found")

        shared_ws = _project_shared_workspace(user, project_id)
        matrix_path = _safe_artifact_file(artifact_workspace_root, shared_ws, matrix_record["path"])
        metadata_path = _safe_artifact_file(artifact_workspace_root, shared_ws, metadata_record["path"])
        if matrix_path.suffix.lower() not in {".csv", ".tsv"} or metadata_path.suffix.lower() not in {".csv", ".tsv"}:
            raise HTTPException(
                status_code=422, detail="Study pre-flight requires CSV or TSV matrix and metadata files"
            )
        if not matrix_path.is_file() or not metadata_path.is_file():
            raise HTTPException(status_code=404, detail="Selected project file is missing on disk")

        try:
            matrix_df = _read_tabular_frame(matrix_path)
            metadata_df = _read_tabular_frame(
                metadata_path,
                literal_columns=(payload.condition_col, payload.subject_col, payload.batch_col),
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Selected CSV/TSV files could not be parsed: {exc}") from exc

        metadata_columns = [str(col) for col in metadata_df.columns]
        column_levels: dict[str, dict[str, int]] = {}
        for col in metadata_columns:
            vc = metadata_df[col].dropna().astype(str).value_counts()
            if 1 <= len(vc) <= 30:
                column_levels[col] = {str(k): int(v) for k, v in vc.items()}

        preferred_names = ("condition", "group", "treatment", "dex", "status", "phenotype", "arm", "cohort")
        suggested_condition_col = next(
            (col for col in preferred_names if col in metadata_columns and len(column_levels.get(col, {})) >= 2),
            next((col for col, lvls in column_levels.items() if 2 <= len(lvls) <= 8), None),
        )

        effective_condition = payload.condition_col.strip() if payload.condition_col else None
        effective_subject = payload.subject_col.strip() if payload.subject_col else None
        effective_batch = payload.batch_col.strip() if payload.batch_col else None
        effective_covariates = list(
            dict.fromkeys(
                c.strip()
                for c in [
                    *payload.covariates,
                    *([effective_subject] if effective_subject else []),
                    *([effective_batch] if effective_batch else []),
                ]
                if c and c.strip() and c.strip() != effective_condition
            )
        )

        checks, matched_samples, groups = _run_multiomics_preflight_checks(
            matrix_df=matrix_df,
            metadata_df=metadata_df,
            modality=payload.modality,
            condition_col=effective_condition,
            contrast=payload.contrast,
            subject_col=effective_subject,
            batch_col=effective_batch,
            covariates=effective_covariates,
            min_replicates=payload.min_replicates,
        )
        has_hard_fail = any(not c["passed"] and c["severity"] == "HARD_FAIL" for c in checks)

        meta_ids = set(metadata_df.index.astype(str))
        samples_are_rows = set(matrix_df.index.astype(str)).issubset(meta_ids) and not set(
            matrix_df.columns.astype(str)
        ).issubset(meta_ids)
        feature_count = int(matrix_df.shape[1] if samples_are_rows else matrix_df.shape[0])
        sample_count = int(len(metadata_df))

        return {
            "ready_to_launch": bool(effective_condition and payload.contrast and not has_hard_fail),
            "has_hard_fail": has_hard_fail,
            "warning_count": sum(1 for c in checks if c["severity"] == "WARN"),
            "feature_count": feature_count,
            "sample_count": sample_count,
            "matched_samples": matched_samples,
            "metadata_columns": metadata_columns,
            "column_levels": column_levels,
            "suggested_condition_col": suggested_condition_col,
            "groups": groups,
            "checks": checks,
            "contract_preview": {
                "project_id": project_id,
                "primary_question": payload.primary_question.strip() or f"{payload.modality} governed study",
                "study_type": payload.study_type,
                "modality": payload.modality,
                "organism": payload.organism,
                "condition_col": effective_condition,
                "contrast": list(payload.contrast) if payload.contrast else None,
                "subject_col": effective_subject,
                "covariates": effective_covariates,
                "minimum_replicates_per_group": payload.min_replicates,
            },
        }

    return router
