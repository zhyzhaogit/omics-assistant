"""Evidence-backed governance finalization for Fusion analysis sessions.

The pipeline records only facts that can be derived from real inputs, result
artifacts, or execution metadata. Missing evidence is recorded as NOT_RUN;
it is never replaced with demonstration values.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd
from biomni.critic import CriticAgent
from biomni.governance import (
    ArtifactRecord,
    Claim,
    DatasetManifest,
    DeterministicGateRunner,
    ResearchContract,
    ResultProvenance,
    ValidationResult,
)
from biomni.governance.contract import StudyDesign
from biomni.report import ScientificReportGenerator

from services.fusion_api.app.main_models import StoredFile

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import ChatSession
    from services.fusion_api.app.storage import FusionStorage

_BULK_RNA_REQUIRED_VALIDATION = [
    "sample_metadata_match",
    "count_matrix_integrity",
    "biological_replication",
    "design_matrix_full_rank",
    "multiple_testing_control",
]

_NEGATED_KEYWORD_SEGMENT_RE = re.compile(
    r"(?:"
    r"不要(?:假设|使用|采用|执行|推断|运行|认为)?|"
    r"请勿(?:假设|使用|采用|执行|推断|运行)?|"
    r"不得(?:假设|使用|采用|执行|推断|运行)?|"
    r"避免(?:假设|使用|采用|执行|推断|运行)?|"
    r"无需(?:假设|使用|采用|执行|推断|运行)?|"
    r"不应(?:假设|使用|采用|执行|推断|运行)?|"
    r"不能(?:假设|使用|采用|执行|推断|运行)?|"
    r"不可(?:假设|使用|采用|执行|推断|运行)?|"
    r"不是|并非|"
    r"do\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"don't(?:\s+(?:assume|use|run|infer|treat))?|"
    r"should\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"must\s+not(?:\s+(?:assume|use|run|infer|treat))?|"
    r"without(?:\s+(?:assuming|using|running|inferring|treating))?|"
    r"not\s+|no\s+"
    r")[^,，。！？!?\n;；]*",
    re.IGNORECASE,
)


def _positive_keyword_context(prompt: str) -> str:
    """Remove explicitly negated clauses before deterministic keyword inference."""
    return _NEGATED_KEYWORD_SEGMENT_RE.sub(" ", prompt).lower().replace("_", " ")


def _infer_modality(prompt: str) -> str:
    text = _positive_keyword_context(prompt)
    modality_terms = [
        ("single_cell", ("single-cell", "single cell", "scrna", "单细胞")),
        ("spatial", ("spatial", "空间转录", "空间组学")),
        ("proteomics", ("proteom", "蛋白组")),
        ("metabolomics", ("metabolom", "代谢组")),
        ("epigenomics", ("epigen", "atac-seq", "chip-seq", "表观组")),
        ("genomics", ("genom", "variant", "vcf", "基因组")),
        ("bulk_rna_seq", ("bulk rna", "rna-seq", "rnaseq", "转录组", "表达计数矩阵")),
    ]
    for modality, terms in modality_terms:
        if any(term in text for term in terms):
            return modality
    return "unspecified"


def _contract_values(prompt: str) -> dict[str, Any]:
    modality = _infer_modality(prompt)
    is_bulk_rna = modality == "bulk_rna_seq"
    return {
        "modality": modality,
        "comparison": "unspecified",
        "study_type": "unspecified",
        "experimental_unit": "sample" if is_bulk_rna else "unspecified",
        "minimum_replicates_per_group": 2 if is_bulk_rna else 0,
        "inference_level": "exploratory",
        "required_validation": list(_BULK_RNA_REQUIRED_VALIDATION) if is_bulk_rna else [],
    }


def ensure_session_contract(
    storage: FusionStorage,
    session: ChatSession,
    user_prompt: str,
    *,
    confirmed_design: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record modality routing hints; only confirmed input roles establish contrast.

    Later prose may fill an unspecified modality, never confirm a comparison.
    """
    inferred = _contract_values(user_prompt)
    existing = storage.get_research_contract(session.id)
    if existing is not None:
        updated = dict(existing)
        changed = False
        if updated.get("modality") in (None, "", "unspecified") and inferred["modality"] != "unspecified":
            updated["modality"] = inferred["modality"]
            changed = True
        if updated.get("modality") == "bulk_rna_seq" and not updated.get("required_validation"):
            updated.update(
                experimental_unit="sample",
                minimum_replicates_per_group=2,
                required_validation=list(_BULK_RNA_REQUIRED_VALIDATION),
            )
            changed = True
        if changed:
            storage.save_research_contract(session.id, updated)
        if confirmed_design is not None:
            updated = _merge_confirmed_design(updated, confirmed_design)
            storage.save_research_contract(session.id, updated)
        return updated

    lines = [line.strip() for line in user_prompt.splitlines() if line.strip()]
    first_line = lines[0] if lines else "Untitled analysis"
    if len(first_line) > 240:
        clipped = first_line[:240]
        for sep in ("。", "；", "！", "？", ". ", "; ", "，", ", ", " "):
            cut = clipped.rfind(sep)
            if cut >= 120:
                clipped = clipped[: cut + (1 if sep in ("。", "！", "？") else 0)]
                break
        primary_question = clipped.rstrip("，,;； ") + ("" if clipped.endswith(("。", "！", "？", ".")) else "…")
    else:
        primary_question = first_line
    contract = ResearchContract(
        session_id=session.id,
        project_id=session.project_id,
        primary_question=primary_question,
        **inferred,
        forbidden_claim_types=["direct_causation"],
        decision_rights={
            "exclude_sample": "human_required",
            "modify_primary_contrast": "human_required",
            "routine_plotting": "autonomous",
        },
    )
    values = contract.to_dict()
    if confirmed_design is not None:
        values = _merge_confirmed_design(values, confirmed_design)
    storage.save_research_contract(session.id, values)
    return values


def _merge_confirmed_design(contract: dict[str, Any], design: dict[str, Any]) -> dict[str, Any]:
    updated = {**contract, **design}
    updated["comparison"] = f"{design['contrast'][0]}_vs_{design['contrast'][1]}"
    if contract.get("modality") != design["modality"]:
        is_rna = design["modality"] == "bulk_rna_seq"
        updated.update(
            experimental_unit="sample" if is_rna else "unspecified",
            minimum_replicates_per_group=2 if is_rna else 0,
            required_validation=list(_BULK_RNA_REQUIRED_VALIDATION) if is_rna else [],
        )
    return updated


def _registered_input_path(workspace: Path, item: StoredFile) -> Path:
    path = (workspace / item.path).resolve()
    if not path.is_relative_to(workspace.resolve()) or not path.is_file():
        raise ValueError("Selected input is missing or outside the session workspace.")
    return path


def _read_metadata(path: Path, condition_col: str | None, subject_col: str | None) -> pd.DataFrame:
    # Identity and categorical role labels are literal; numeric covariates retain inferred types.
    first_column = pd.read_csv(path, nrows=0).columns[0]
    literal_columns = {column: str for column in (first_column, condition_col, subject_col) if column}
    return pd.read_csv(path, index_col=0, dtype=literal_columns, keep_default_na=False, na_values=[""])


def prepare_confirmed_design(
    design: StudyDesign, session: ChatSession, workspace: Path, *, user_id: str,
) -> dict[str, Any]:
    """Validate human-requested binding before accepting a run; stamp server facts."""
    by_id = {item.id: item for item in session.files}
    ids = (design.matrix_file_id, design.metadata_file_id)
    if any(fid not in by_id for fid in ids):
        raise ValueError("Both selected inputs must belong to this session.")
    paths = [_registered_input_path(workspace, by_id[fid]) for fid in ids]
    if paths[0] == paths[1] or any(path.suffix.lower() != ".csv" for path in paths):
        raise ValueError("Select two distinct CSV input files.")
    try:
        # Full statistical/content checks remain the gate's job; inspect matrix readability here.
        pd.read_csv(paths[0], index_col=0, nrows=5)
        metadata = _read_metadata(paths[1], design.condition_col, design.subject_col)
    except Exception as exc:
        raise ValueError("Selected CSV inputs could not be read.") from exc
    columns = [design.condition_col, *design.covariates]
    if any(column not in metadata.columns for column in columns):
        raise ValueError("A selected condition, subject or covariate column is missing from metadata.")
    levels = set(metadata[design.condition_col].dropna().astype(str))
    if not set(design.contrast).issubset(levels):
        raise ValueError("Test and reference must be exact levels present in the metadata condition column.")
    hashes = {fid: compute_file_sha256(path) for fid, path in zip(ids, paths, strict=True)}
    if not all(hashes.values()):
        raise ValueError("Selected input hashes could not be read.")
    return {
        **design.model_dump(mode="json"),
        "design_input_hashes": hashes,
        "design_input_paths": {fid: by_id[fid].path for fid in ids},
        "design_confirmed_at": datetime.now(UTC).isoformat(),
        "design_confirmed_by": user_id,
    }


def current_confirmed_design(
    contract: dict[str, Any], session: ChatSession, workspace: Path | None,
    *, input_hashes: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Return only an unchanged selected binding, not keyword or raw-contract hints."""
    if workspace is None or not contract.get("design_confirmed_at"):
        return None
    try:
        design = StudyDesign.model_validate({
            key: contract.get(key) for key in StudyDesign.model_fields
        })
        ids = (design.matrix_file_id, design.metadata_file_id)
        by_id = {item.id: item for item in session.files}
        hashes = contract.get("design_input_hashes") or {}
        stored_paths = contract.get("design_input_paths") or {}
        if set(hashes) != set(ids) or set(stored_paths) != set(ids):
            return None
        for fid in ids:
            item = by_id[fid]
            path = _registered_input_path(workspace, item)
            digest = input_hashes.get(fid, "") if input_hashes is not None else compute_file_sha256(path)
            if item.path != stored_paths[fid] or digest != hashes[fid]:
                return None
    except (KeyError, ValueError, OSError):
        return None
    return {
        **design.model_dump(mode="json"),
        "design_input_hashes": hashes,
        "design_input_paths": stored_paths,
        "design_confirmed_at": contract["design_confirmed_at"],
    }


def current_session_contract(
    storage: FusionStorage, session: ChatSession, workspace: Path | None,
) -> dict[str, Any] | None:
    """Read current design authority without rewriting stored historical bindings."""
    stored = storage.get_research_contract(session.id)
    if stored is None:
        return None
    contract = dict(stored)
    design = current_confirmed_design(contract, session, workspace)
    contract["comparison"] = f"{design['contrast'][0]}_vs_{design['contrast'][1]}" if design else "unspecified"
    if design is None:
        for key in (*StudyDesign.model_fields, "design_input_hashes", "design_input_paths",
                    "design_confirmed_at", "design_confirmed_by"):
            if key not in ("modality", "organism"):
                contract.pop(key, None)
    return contract


def compute_file_sha256(filepath: Path) -> str:
    """Compute a SHA-256 hex digest, returning an empty value on read failure."""
    if not filepath.is_file():
        return ""
    hasher = hashlib.sha256()
    try:
        with filepath.open("rb") as handle:
            while chunk := handle.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError:
        return ""


def _not_run_validation(check_name: str, message: str, *, gate_type: str = "statistical") -> dict[str, Any]:
    return ValidationResult(
        gate_type=gate_type,
        check_name=check_name,
        passed=False,
        severity="INFO",
        message=message,
        details={"status": "NOT_RUN"},
    ).to_dict()


def _workspace_csv_inputs(workspace_dir: Path | None, registered_inputs: list[StoredFile] | None = None) -> tuple[Path | None, Path | None]:
    if workspace_dir is None:
        return None, None
    matrix_path: Path | None = None
    metadata_path: Path | None = None
    candidates = (
        [workspace_dir / item.path for item in registered_inputs]
        if registered_inputs is not None else list(workspace_dir.rglob("*.csv"))
    )
    matrices: list[Path] = []
    metadata_files: list[Path] = []
    for path in sorted(candidates):
        relative = path.relative_to(workspace_dir)
        if not path.is_file() or path.suffix.lower() != ".csv" or relative.parts[0] in {".artifacts", "results"}:
            continue
        filename = path.name.lower()
        is_metadata = bool(
            re.search(r"(?:^|[_.-])(?:meta(?:data)?|pheno(?:type)?)(?:[_.-]|$)", filename)
        ) or filename in {"samples.csv", "sample_info.csv"}
        if is_metadata:
            metadata_files.append(path)
            continue
        if any(
            token in filename
            for token in ("count", "matrix", "abundance", "intensity", "expression", "raw")
        ):
            matrices.append(path)
    matrix_path = matrices[0] if len(matrices) == 1 else None
    metadata_path = metadata_files[0] if len(metadata_files) == 1 else None
    return matrix_path, metadata_path


def _matrix_data_type(modality: str, matrix_path: Path | None) -> str:
    if matrix_path is None:
        return "unspecified"
    return {
        "bulk_rna_seq": "gene_count_matrix",
        "metabolomics": "metabolite_abundance_matrix",
        "proteomics": "protein_abundance_matrix",
    }.get(modality, "numeric_matrix")


def _read_consensus_metrics(workspace_dir: Path | None) -> tuple[dict[str, Any] | None, str | None]:
    if workspace_dir is None:
        return None, None
    candidates = [workspace_dir / "consensus_metrics.json", workspace_dir / "results" / "consensus_metrics.json"]
    metrics_path = next((path for path in candidates if path.is_file()), None)
    if metrics_path is None:
        return None, None
    try:
        raw = json.loads(metrics_path.read_text())
        jaccard = float(raw["jaccard_index"])
        pearson_r = float(raw["log2fc_pearson_r"])
        conflicts = int(raw.get("direction_conflicts_count", 0))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        return None, f"Consensus metrics could not be validated: {exc}"
    return {
        "jaccard_index": jaccard,
        "log2fc_pearson_r": pearson_r,
        "direction_conflicts_count": conflicts,
    }, None


def _parse_de_result(
    result_file: StoredFile | None,
    workspace_dir: Path | None,
) -> tuple[pd.DataFrame | None, dict[str, Any] | None, list[str], str | None]:
    if result_file is None or workspace_dir is None:
        return None, None, [], None
    csv_path = workspace_dir / result_file.path
    if not csv_path.is_file():
        return None, None, [], "Registered differential-expression result is missing on disk."
    try:
        result = pd.read_csv(csv_path)
    except Exception as exc:
        return None, None, [], f"Differential-expression result could not be read: {exc}"

    feature_column = next(
        (column for column in ("gene_id", "gene", "feature") if column in result.columns),
        None,
    )
    has_trustworthy_feature_ids = False
    if feature_column is not None:
        feature_ids = result[feature_column].astype("string").str.strip()
        has_trustworthy_feature_ids = bool(
            feature_ids.notna().all() and feature_ids.ne("").all() and feature_ids.is_unique
        )
        if has_trustworthy_feature_ids:
            result = result.assign(**{feature_column: feature_ids}).set_index(feature_column)
    display_result = result if has_trustworthy_feature_ids else None
    lfc_column = next(
        (column for column in ("mean_logfc", "log2FoldChange", "deseq2_log2fc") if column in result.columns),
        None,
    )
    padj_column = next(
        (column for column in ("deseq2_padj", "padj", "mean_padj") if column in result.columns),
        None,
    )
    if lfc_column is None or padj_column is None:
        return display_result, None, [], "Differential-expression result lacks fold-change or adjusted-p-value columns."

    lfc = pd.to_numeric(result[lfc_column], errors="coerce")
    padj = pd.to_numeric(result[padj_column], errors="coerce")
    if ((padj.dropna() < 0) | (padj.dropna() > 1)).any() or not lfc.dropna().map(math.isfinite).all():
        return display_result, None, [], "Differential-expression result contains invalid adjusted p-values or fold changes."
    finite_lfc = lfc.map(lambda value: math.isfinite(value) if pd.notna(value) else False)
    finite_padj = padj.map(lambda value: math.isfinite(value) if pd.notna(value) else False)
    valid = lfc.notna() & padj.notna() & finite_lfc & finite_padj
    if not valid.any():
        return display_result, None, [], "Differential-expression result contains no finite effect and adjusted-p-value pairs."
    significant = result.loc[valid & (padj < 0.05) & (lfc.abs() >= 1.0)].copy()
    sig_lfc = pd.to_numeric(significant[lfc_column], errors="coerce")
    sig_padj = pd.to_numeric(significant[padj_column], errors="coerce")
    up = significant.loc[sig_lfc >= 1.0]
    down = significant.loc[sig_lfc <= -1.0]
    top_up = (
        up.assign(_padj=sig_padj.loc[up.index]).sort_values("_padj").index.astype(str).tolist()
        if has_trustworthy_feature_ids else []
    )
    top_down = (
        down.assign(_padj=sig_padj.loc[down.index]).sort_values("_padj").index.astype(str).tolist()
        if has_trustworthy_feature_ids else []
    )

    summary: dict[str, Any] = {
        "total_degs": int(len(significant)),
        "up": int(len(up)),
        "down": int(len(down)),
        "adjusted_p_threshold": 0.05,
        "abs_log2fc_threshold": 1.0,
    }
    if top_up:
        summary["top_up"] = top_up[0]
    if top_down:
        summary["top_down"] = top_down[0]
    return display_result, summary, (top_up + top_down)[:10], None


def finalize_session_governance(
    storage: FusionStorage,
    session_id: str,
    workspace_dir: Path | None = None,
    *,
    run_id: str | None = None,
    input_hashes: dict[str, str] | None = None,
    input_context: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any] | None:
    """Collect current-run evidence, optionally updating the session's input view.

    A final run uses its frozen input context, never a later session contract.
    Report publication and run lifecycle are owned by the caller.
    """
    session = storage.get_session(session_id)
    if session is None:
        return
    if input_context is not None and input_context.get("validation_context_invalidated") is True:
        raise ValueError("Run input context was invalidated before execution; no analysis report was published.")
    if input_context is not None:
        session = replace(session, files=[StoredFile(**item) for item in input_context["inputs"]])
        # Recheck actual bytes at completion, reusing these digests only within
        # this final gate. Later session registrations do not change run inputs.
        verified_hashes: dict[str, str] = {}
        for item in session.files:
            digest = (input_hashes or {}).get(item.id) or compute_file_sha256(
                _registered_input_path(workspace_dir, item)
            )
            verified_hashes[item.id] = digest
            if not item.sha256 or not digest or digest != item.sha256:
                raise ValueError(
                    "Run inputs changed or could not be verified. Reconfirm the design before another analysis."
                )
        input_hashes = verified_hashes

    artifacts = list(session.artifacts)
    run = storage.get_run(session_id, run_id) if run_id else None
    run_events = storage.list_events(session_id, run_id) if run_id else []
    current_ids = {
        (event.payload.get("metadata") or {}).get("id")
        for event in run_events if event.type == "artifact_created"
    }
    artifacts = [artifact for artifact in artifacts if artifact.id in current_ids]
    if input_context is not None and workspace_dir is not None:
        for artifact in artifacts:
            path = (workspace_dir / artifact.path).resolve()
            if (
                not path.is_relative_to(workspace_dir.resolve() / ".artifacts" / run_id)
                or not artifact.sha256
                or compute_file_sha256(path) != artifact.sha256
                or path.stat().st_size != artifact.size_bytes
            ):
                raise ValueError("Registered run output is missing, changed or outside its archive.")
    for artifact in artifacts:
        if artifact.sha256 or workspace_dir is None:
            continue
        disk_path = workspace_dir / artifact.path
        if disk_path.is_file():
            artifact.sha256 = compute_file_sha256(disk_path)
            artifact.size_bytes = disk_path.stat().st_size
            storage.add_file(session_id, artifact, kind="artifact")

    def find_registered(filename: str) -> StoredFile | None:
        return next(
            (
                artifact
                for artifact in reversed(artifacts)
                if artifact.name == filename or Path(artifact.path).name == filename
            ),
            None,
        )

    consensus_file = find_registered("consensus_de_results.csv")
    de_file = find_registered("de_results.csv")

    contract = deepcopy(
        input_context["contract"] if input_context is not None else storage.get_research_contract(session_id) or {}
    )
    has_confirmation = bool(contract.get("design_confirmed_at"))
    confirmed = current_confirmed_design(contract, session, workspace_dir, input_hashes=input_hashes)
    if input_context is not None and confirmed != input_context["confirmed_design"]:
        raise ValueError("Confirmed study design changed during execution. No analysis report was published.")
    if has_confirmation:
        # A stale binding must never be rescued by guessing other files from their names.
        by_id = {item.id: item for item in session.files}
        matrix_path = _registered_input_path(workspace_dir, by_id[confirmed["matrix_file_id"]]) if confirmed else None
        metadata_path = _registered_input_path(workspace_dir, by_id[confirmed["metadata_file_id"]]) if confirmed else None
    else:
        matrix_path, metadata_path = _workspace_csv_inputs(workspace_dir, session.files)
    modality = contract.get("modality") or "unspecified"
    sample_count = 0
    feature_count = 0
    groups: dict[str, int] = {}
    input_status = "NOT_RUN"
    validation_results: list[dict[str, Any]] = []
    if has_confirmation and confirmed is None:
        validation_results.append(_not_run_validation(
            "confirmed_design_current",
            "Selected inputs changed or are missing. Reconfirm the study design before validation.",
            gate_type="computational",
        ))
    counts_frame: pd.DataFrame | None = None
    metadata_frame: pd.DataFrame | None = None

    if matrix_path is not None and metadata_path is not None:
        try:
            counts_frame = pd.read_csv(matrix_path, index_col=0)
            metadata_frame = _read_metadata(metadata_path, contract.get("condition_col"), contract.get("subject_col"))
        except Exception as exc:
            input_status = "FAILED"
            validation_results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="input_files_readable",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Input files could not be read: {exc}",
                    details={"status": "FAILED"},
                ).to_dict()
            )
        else:
            metadata_ids = set(metadata_frame.index.astype(str))
            if set(counts_frame.index.astype(str)) == metadata_ids:
                counts_frame = counts_frame.T

            sample_count = len(metadata_frame)
            feature_count = len(counts_frame)
            condition_candidates = [column for column in ("condition", "dex", "treatment", "group", "status") if column in metadata_frame.columns]
            explicit_condition_column = contract.get("condition_col")
            condition_column = explicit_condition_column
            if not explicit_condition_column and len(condition_candidates) == 1:
                condition_column = condition_candidates[0]
            if explicit_condition_column and explicit_condition_column not in metadata_frame.columns:
                input_status = "FAILED"
                validation_results.append(
                    ValidationResult(
                        gate_type="statistical",
                        check_name="condition_column_available",
                        passed=False,
                        severity="HARD_FAIL",
                        message=(
                            f"Specified condition column '{explicit_condition_column}' is missing from metadata."
                        ),
                        details={"status": "FAILED"},
                    ).to_dict()
                )
            elif condition_column is None:
                validation_results.append(
                    _not_run_validation(
                        "condition_column_mapping",
                        "Deterministic input validation was not run because the metadata has no explicit or unambiguous condition-column mapping.",
                    )
                )
            else:
                groups = {
                    str(group): int(count)
                    for group, count in metadata_frame[condition_column].value_counts().items()
                }
                covariates = list(contract.get("covariates") or [])
                subject_column = contract.get("subject_col")
                if modality == "bulk_rna_seq":
                    input_validations = DeterministicGateRunner.validate_bulk_rna_inputs(
                        counts=counts_frame,
                        metadata=metadata_frame,
                        condition_col=condition_column,
                        covariates=covariates or None,
                        subject_col=subject_column,
                        contrast=tuple(contract["contrast"]) if contract.get("contrast") else None,
                        min_replicates=int(contract.get("minimum_replicates_per_group", 2)),
                    )
                    validation_results.extend(result.to_dict() for result in input_validations)
                    input_status = "FAILED" if DeterministicGateRunner.has_hard_failure(input_validations) else "PASSED"
                else:
                    validation_results.append(
                        _not_run_validation(
                            "modality_specific_input_validation",
                            f"No deterministic input validator is configured for modality '{modality}'.",
                            gate_type="computational",
                        )
                    )
    else:
        required_checks = contract.get("required_validation") or ["input_dataset_available"]
        validation_results.extend(
            _not_run_validation(
                check_name,
                "Validation was not run because the required input dataset and metadata were not both available.",
                gate_type="computational" if check_name == "sample_metadata_match" else "statistical",
            )
            for check_name in required_checks
        )

    file_hashes: dict[str, str] = {
        artifact.name: artifact.sha256 for artifact in artifacts if artifact.sha256
    }
    for kind, input_path in (("matrix", matrix_path), ("metadata", metadata_path)):
        if input_path is not None:
            digest = confirmed["design_input_hashes"][confirmed[f"{kind}_file_id"]] if confirmed else compute_file_sha256(input_path)
            if digest:
                file_hashes[input_path.name] = digest

    manifest = DatasetManifest(
        dataset_id=f"ds-{session_id[:8]}",
        session_id=session_id,
        modality=modality,
        data_type=_matrix_data_type(modality, matrix_path),
        organism=contract.get("organism") or "unspecified",
        sample_count=sample_count,
        feature_count=feature_count,
        groups=groups,
        validation_status=input_status,
        file_hashes=file_hashes,
    )

    metrics_artifact = find_registered("consensus_metrics.json")
    consensus_metrics, consensus_error = (
        _read_consensus_metrics((workspace_dir / metrics_artifact.path).parent)
        if metrics_artifact is not None and workspace_dir is not None else (None, None)
    )
    consensus_gate: ValidationResult | None = None
    if consensus_metrics is not None:
        consensus_gate = DeterministicGateRunner.validate_dual_engine_consensus(
            jaccard_index=consensus_metrics["jaccard_index"],
            pearson_r=consensus_metrics["log2fc_pearson_r"],
            direction_conflicts=consensus_metrics["direction_conflicts_count"],
        )
        validation_results.append(consensus_gate.to_dict())
    elif consensus_error:
        validation_results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="dual_engine_consensus_concordance",
                passed=False,
                severity="HARD_FAIL",
                message=consensus_error,
                details={"status": "UNKNOWN"},
            ).to_dict()
        )
    else:
        validation_results.append(
            _not_run_validation(
                "dual_engine_consensus_concordance",
                "Dual-engine consensus was not run because no validated consensus metrics were produced.",
            )
        )

    target_result = consensus_file or de_file
    de_results, effect_summary, candidate_genes, result_error = _parse_de_result(target_result, workspace_dir)
    if result_error:
        validation_results.append(
            ValidationResult(
                gate_type="computational",
                check_name="result_artifact_structure",
                passed=False,
                severity="HARD_FAIL",
                message=result_error,
                details={"status": "FAILED"},
            ).to_dict()
        )
    elif effect_summary is None:
        existing_checks = {result["check_name"] for result in validation_results}
        if "multiple_testing_control" not in existing_checks:
            validation_results.append(
                _not_run_validation(
                    "multiple_testing_control",
                    "Multiple-testing control was not verified because no differential-expression result was produced.",
                )
            )
    else:
        existing_checks = {result["check_name"] for result in validation_results}
        if "multiple_testing_control" not in existing_checks:
            validation_results.append(
                _not_run_validation(
                    "multiple_testing_control",
                    "An adjusted-p-value column was present, but the correction method was not independently verified.",
                )
            )

    claim: Claim | None = None
    critic_review = None
    if run is not None and input_status == "PASSED" and effect_summary is not None and target_result is not None:
        if consensus_metrics is not None:
            effect_summary.update(
                jaccard_index=consensus_metrics["jaccard_index"],
                pearson_r=consensus_metrics["log2fc_pearson_r"],
                arbitration_status=(consensus_gate.details.get("arbitration_status") if consensus_gate else "UNKNOWN"),
            )
            statement = (
                "Dual-engine consensus analysis identified "
                f"{effect_summary['total_degs']} differential genes "
                f"({effect_summary['up']} upregulated, {effect_summary['down']} downregulated) "
                f"with Jaccard {consensus_metrics['jaccard_index'] * 100:.1f}% and "
                f"fold-change Pearson r={consensus_metrics['log2fc_pearson_r']:.2f}."
            )
            confidence = "moderate"
        else:
            statement = (
                "Differential-expression analysis identified "
                f"{effect_summary['total_degs']} genes meeting adjusted p < 0.05 and |log2FC| >= 1 "
                f"({effect_summary['up']} upregulated, {effect_summary['down']} downregulated)."
            )
            confidence = "moderate"

        claim_validations = DeterministicGateRunner.validate_claim_scientific_integrity(
            statement=statement,
            # The artifact proves thresholded adjusted values, not which
            # multiple-testing procedure generated them. Keep that gate NOT_RUN.
            effect_summary=None,
            study_type=contract.get("study_type", "unspecified"),
            inference_level=contract.get("inference_level", "exploratory"),
        )
        validation_results.extend(result.to_dict() for result in claim_validations)

        execution_id = run.id
        execution_records = [event for event in run_events if event.type in {"execution_started", "execution_completed"}]
        execution_metadata = next((event.metadata for event in reversed(execution_records) if event.type == "execution_completed"), {})
        code_hashes = [event.metadata.get("code_sha256") for event in execution_records if event.metadata.get("code_sha256")]
        output_records = [
            ArtifactRecord(
                artifact_id=artifact.id,
                session_id=session_id,
                path=artifact.path,
                filename=artifact.name,
                sha256=artifact.sha256,
                size_bytes=artifact.size_bytes,
                mime_type=artifact.mime_type,
                validation_status="PASSED" if artifact.path == target_result.path else "UNCHECKED",
            )
            for artifact in artifacts
        ]
        provenance = ResultProvenance(
            execution_id=execution_id,
            runner_backend="executor" if execution_records else "unknown",
            code_hash=code_hashes[-1] if code_hashes else None,
            input_hashes={
                name: digest
                for name, digest in file_hashes.items()
                if name in {path.name for path in (matrix_path, metadata_path) if path is not None}
            },
            output_artifacts=output_records,
            parameters=dict(execution_metadata.get("parameters") or {}),
            executed_at=run.started_at,
            host_info={"provenance_status": "PARTIAL", "execution_metadata": execution_metadata},
        )
        limitations = ["No causal inference is supported by this differential-expression result alone."]
        # CSV contents do not prove which execution generated an individual output.
        claim_status = "provisional"
        limitations.append("Execution provenance is partial; the generating execution is not verified for each output.")
        if groups:
            limitations.append(f"Observed group sizes: {groups}.")
        if consensus_metrics is None:
            limitations.append("No validated dual-engine consensus metrics were available.")

        claim = Claim(
            claim_id=f"CLAIM-{run.id}",
            session_id=session_id,
            statement=statement,
            claim_type="differential_expression",
            status=claim_status,
            confidence=confidence,
            provenance=provenance,
            methodological_evidence=[],
            biological_evidence=[],
            effect_summary=effect_summary,
            limitations=limitations,
            allowed_inference="association",
            forbidden_upgrade="causal",
        )
        critic_review = CriticAgent().review(
            session_id=session_id,
            contract=contract,
            claims=[claim.to_dict()],
            consensus_metrics=consensus_metrics or {},
            de_results=de_results,
            groups=groups,
            memories=[],
        )
    evidence = {
        "contract": contract,
        "confirmed_design": confirmed,
        "manifest": manifest.to_dict(),
        "validation_results": validation_results,
        "claims": [claim.to_dict()] if claim else [],
        "evidences": [],
        "research_brief": None,
        "critic_review": critic_review.to_dict() if critic_review else None,
        "consensus_metrics": consensus_metrics,
        "artifacts": [artifact.to_dict() for artifact in artifacts],
    }
    if input_context is not None:
        # Render once from these exact registered outputs, not live filename searches.
        report = (
            ScientificReportGenerator()
            .generate(
                session_id=session_id,
                contract=contract,
                manifest=evidence["manifest"],
                validation_results=validation_results,
                claims=evidence["claims"],
                consensus_metrics=consensus_metrics,
                critic_review=evidence["critic_review"],
                de_results=de_results,
            )
            .to_dict()
        )
        report["run_id"] = run_id
        report["markdown_content"] += f"\n\n> **Analysis Run ID**: `{run_id}`\n"
        evidence["report"] = report
    if persist:
        persist_session_evidence(storage, session_id, evidence)
    return evidence


def persist_session_evidence(storage: FusionStorage, session_id: str, evidence: dict[str, Any]) -> None:
    """Keep the session summary useful without making it report authority."""
    storage.save_dataset_manifest(session_id, evidence["manifest"])
    storage.save_validation_results(session_id, evidence["validation_results"])
    for claim in evidence["claims"]:
        storage.save_claim(session_id, claim)
    storage.save_evidences(session_id, evidence["evidences"])
    if evidence["critic_review"] is not None:
        storage.save_critic_review(session_id, evidence["critic_review"])
