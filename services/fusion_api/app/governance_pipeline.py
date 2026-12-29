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
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from omics_assistant.critic import CriticAgent
from omics_assistant.governance import (
    ArtifactRecord,
    Claim,
    DatasetManifest,
    DeterministicGateRunner,
    ResearchContract,
    ResultProvenance,
    ValidationResult,
)
from omics_assistant.governance.contract import StudyDesign
from omics_assistant.memory import GovernedMemoryService, MemoryRecallQuery
from omics_assistant.report import ScientificReportGenerator
from services.fusion_api.app.main_models import StoredFile
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG, stage_scripts
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters
from services.fusion_api.app.protocol_catalog.scripts.clinical_survival_stage1 import read_clinical_model
from services.fusion_api.app.protocol_catalog.scripts.count_inputs import count_inputs, read_table
from services.fusion_api.app.protocol_catalog.scripts.scrna_qc_stage1 import filter_cells
from services.fusion_api.app.run_evidence import chat_execution_receipt

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord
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
        ("clinical_survival", ("kaplan-meier", "cox", "hazard ratio", "survival", "生存分析", "风险比", "预后模型")),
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


def _primary_question(user_prompt: str) -> str:
    lines = [line.strip() for line in user_prompt.splitlines() if line.strip()]
    first_line = lines[0] if lines else "Untitled analysis"
    if len(first_line) > 240:
        clipped = first_line[:240]
        for sep in ("。", "；", "！", "？", ". ", "; ", "，", ", ", " "):
            cut = clipped.rfind(sep)
            if cut >= 120:
                clipped = clipped[: cut + (1 if sep in ("。", "！", "？") else 0)]
                break
        return clipped.rstrip("，,;； ") + ("" if clipped.endswith(("。", "！", "？", ".")) else "…")
    return first_line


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

    contract = ResearchContract(
        session_id=session.id,
        project_id=session.project_id,
        primary_question=_primary_question(user_prompt),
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


def _tabular_sep(path: Path) -> str:
    return "\t" if path.suffix.lower() == ".tsv" else ","


def _read_metadata(path: Path, condition_col: str | None, subject_col: str | None) -> pd.DataFrame:
    # Identity and categorical role labels are literal; numeric covariates retain inferred types.
    sep = _tabular_sep(path)
    first_column = pd.read_csv(path, sep=sep, nrows=0).columns[0]
    literal_columns = {column: str for column in (first_column, condition_col, subject_col) if column}
    return pd.read_csv(path, sep=sep, index_col=0, dtype=literal_columns, keep_default_na=False, na_values=[""])


def prepare_confirmed_design(
    design: StudyDesign,
    session: ChatSession,
    workspace: Path,
    *,
    user_id: str,
) -> dict[str, Any]:
    """Validate human-requested binding before accepting a run; stamp server facts."""
    by_id = {item.id: item for item in session.files}
    ids = (design.matrix_file_id, design.metadata_file_id)
    if any(fid not in by_id for fid in ids):
        raise ValueError("Both selected inputs must belong to this session.")
    paths = [_registered_input_path(workspace, by_id[fid]) for fid in ids]
    if any(path.suffix.lower() not in {".csv", ".tsv"} for path in paths):
        raise ValueError("Select CSV or TSV input files.")
    if paths[0] == paths[1] and design.modality != "clinical_survival":
        raise ValueError("Select two distinct CSV/TSV input files.")
    try:
        # Full statistical/content checks remain the gate's job; inspect matrix readability here.
        pd.read_csv(paths[0], sep=_tabular_sep(paths[0]), index_col=0, nrows=5)
        metadata = _read_metadata(paths[1], design.condition_col, design.subject_col)
    except Exception as exc:
        raise ValueError("Selected CSV/TSV inputs could not be read.") from exc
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
    contract: dict[str, Any],
    session: ChatSession,
    workspace: Path | None,
    *,
    input_hashes: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Return only an unchanged selected binding, not keyword or raw-contract hints."""
    if workspace is None or not contract.get("design_confirmed_at"):
        return None
    try:
        design = StudyDesign.model_validate({key: contract.get(key) for key in StudyDesign.model_fields})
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
    storage: FusionStorage,
    session: ChatSession,
    workspace: Path | None,
) -> dict[str, Any] | None:
    """Read current design authority without rewriting stored historical bindings."""
    stored = storage.get_research_contract(session.id)
    if stored is None:
        return None
    contract = dict(stored)
    design = current_confirmed_design(contract, session, workspace)
    contract["comparison"] = f"{design['contrast'][0]}_vs_{design['contrast'][1]}" if design else "unspecified"
    if design is None:
        for key in (
            *StudyDesign.model_fields,
            "design_input_hashes",
            "design_input_paths",
            "design_confirmed_at",
            "design_confirmed_by",
        ):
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


def _workspace_csv_inputs(
    workspace_dir: Path | None, registered_inputs: list[StoredFile] | None = None
) -> tuple[Path | None, Path | None]:
    if workspace_dir is None:
        return None, None
    matrix_path: Path | None = None
    metadata_path: Path | None = None
    candidates = (
        [workspace_dir / item.path for item in registered_inputs]
        if registered_inputs is not None
        else [*workspace_dir.rglob("*.csv"), *workspace_dir.rglob("*.tsv")]
    )
    matrices: list[Path] = []
    metadata_files: list[Path] = []
    for path in sorted(candidates):
        relative = path.relative_to(workspace_dir)
        if (
            not path.is_file()
            or path.suffix.lower() not in {".csv", ".tsv"}
            or relative.parts[0] in {".artifacts", "results"}
        ):
            continue
        filename = path.name.lower()
        is_metadata = bool(
            re.search(r"(?:^|[_.-])(?:meta(?:data)?|pheno(?:type)?|cohort|clinical|survival|obs)(?:[_.-]|$)", filename)
        ) or filename in {"samples.csv", "sample_info.csv"}
        if is_metadata:
            metadata_files.append(path)
            continue
        if any(token in filename for token in ("count", "matrix", "abundance", "intensity", "expression", "raw")):
            matrices.append(path)
    matrix_path = matrices[0] if len(matrices) == 1 else None
    metadata_path = metadata_files[0] if len(metadata_files) == 1 else None
    return matrix_path, metadata_path


def _matrix_data_type(modality: str, matrix_path: Path | None) -> str:
    if matrix_path is None:
        return "clinical_cohort_table" if modality == "clinical_survival" else "unspecified"
    return {
        "bulk_rna_seq": "gene_count_matrix",
        "single_cell": "single_cell_count_matrix",
        "metabolomics": "metabolite_abundance_matrix",
        "proteomics": "protein_abundance_matrix",
        "clinical_survival": "clinical_biomarker_matrix",
    }.get(modality, "numeric_matrix")


def _de_thresholds(parameters: dict[str, Any]) -> tuple[float, float]:
    defaults = {"fdr_threshold": 0.05, "log2fc_threshold": 1.0}
    thresholds = {}
    for key, default in defaults.items():
        value = parameters.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError(f"Invalid {key}.")
        number = float(value)
        if not math.isfinite(number) or number < 0 or (key == "fdr_threshold" and number > 1):
            raise ValueError(f"Invalid {key}.")
        thresholds[key] = number
    return thresholds["fdr_threshold"], thresholds["log2fc_threshold"]


def _protocol_parameters(run: RunRecord) -> dict[str, Any] | None:
    receipt = run.metadata.get("protocol_execution")
    if (
        not isinstance(receipt, dict)
        or receipt.get("run_id") != run.id
        or receipt.get("session_id") != run.session_id
        or receipt.get("protocol_id") != run.metadata["protocol_id"]
        or not isinstance(receipt.get("parameters"), dict)
    ):
        return None
    return receipt["parameters"]


def _protocol_inputs(
    run: RunRecord,
    params: dict[str, Any] | None,
    files: list[StoredFile],
    workspace: Path | None,
    contract: dict[str, Any],
) -> tuple[Path | None, Path | None]:
    """Bind the executor's selected roles to the registered, byte-verified inputs."""
    spec = next((item for item in PROTOCOL_CATALOG if item["id"] == run.metadata["protocol_id"]), None)
    if spec is None or params is None or workspace is None:
        raise ValueError("Missing current-run protocol receipt or workspace.")
    if "parameters" in run.metadata and run.metadata["parameters"] != params:
        raise ValueError("Protocol receipt parameters differ from the launch selection.")
    fields = {field["key"] for field in spec["parameters"]}
    if params.keys() != fields | {"matrix_path", "metadata_path"}:
        raise ValueError("Incomplete or unexpected protocol receipt parameters.")
    validate_parameters(spec, {key: params[key] for key in fields})

    modality = spec["modality"]
    two_files = modality in {"bulk_rna_seq", "single_cell"}
    matrix, metadata = params["matrix_path"], params["metadata_path"]
    if not isinstance(matrix, str) or not isinstance(metadata, str) or two_files != (matrix != metadata):
        raise ValueError("Protocol input paths do not match the required file roles.")
    records = run.metadata["protocol_execution"].get("inputs")
    if not isinstance(records, list):
        raise ValueError("Missing protocol receipt inputs.")
    paths = {}
    for raw in dict.fromkeys((matrix, metadata)):
        path = Path(raw)
        if (
            path.parent != Path("uploads")
            or path.as_posix() != raw
            or path.name.startswith(".")
            or path.suffix.lower() not in {".csv", ".tsv", ".txt"}
        ):
            raise ValueError("Invalid protocol upload path.")
        registered = [item for item in files if item.path == raw]
        matches = [item for item in records if isinstance(item, dict) and item.get("path") == raw]
        if len(registered) != 1 or len(matches) != 1:
            raise ValueError("Protocol input must identify one registered file and one receipt entry.")
        item = registered[0]
        record = matches[0]
        resolved = _registered_input_path(workspace, item)
        if (
            resolved != workspace.resolve() / raw
            or record.get("id") != item.id
            or record.get("name") != item.name
            or item.name != path.name
            or record.get("sha256") != item.sha256
            or record.get("size_bytes") != item.size_bytes
            or not item.sha256
            or resolved.stat().st_size != item.size_bytes
            or compute_file_sha256(resolved) != item.sha256
        ):
            raise ValueError("Protocol input does not match the registered file.")
        paths[raw] = resolved

    contract.update(modality=modality, subject_col=None, contrast=None, covariates=[], known_batches=[])
    if two_files:
        contract["condition_col"] = params["condition_col"]
        if modality == "single_cell":
            contract["subject_col"] = params["donor_col"]
        else:
            contract["contrast"] = [params["test_level"], params["ref_level"]]
            contract["comparison"] = f"{params['test_level']}_vs_{params['ref_level']}"
        return paths[matrix], paths[metadata]
    if modality == "clinical_survival":
        contract.update(
            time_col=params["time_col"],
            event_col=params["event_col"],
            arm_col=params["arm_col"],
            condition_col=params["arm_col"],
            covariates=[name.strip() for name in params["covariates"].split(",") if name.strip()],
        )
        return None, paths[metadata]
    return paths[matrix], None


def _scrna_cohort(
    workspace: Path,
    artifacts: list[StoredFile],
    params: dict[str, Any],
    counts: pd.DataFrame,
    obs: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    def archived(filename: str) -> Path:
        matches = [item for item in artifacts if item.name == filename and Path(item.path).name == filename]
        if len(matches) != 1:
            raise ValueError(f"Expected one current-run archive for {filename}.")
        return workspace / matches[0].path

    expected_counts, expected_obs = filter_cells(counts, obs, params)
    retained = read_table(archived("scrna_filtered_counts.csv")).apply(pd.to_numeric)
    metadata = read_table(archived("scrna_filtered_obs.csv"))
    if not retained.equals(expected_counts) or not metadata.equals(expected_obs.astype(str)):
        raise ValueError("Archived filtered cells, counts or metadata disagree with protocol QC on registered inputs.")
    return retained, metadata


def _completed_protocol_stages(events: list[EventRecord], run: RunRecord) -> bool:
    from omics_assistant.agent.execution_receipts import completion_succeeded

    scripts = stage_scripts(run.metadata["protocol_id"])
    receipt = run.metadata.get("protocol_execution")
    if not isinstance(receipt, dict):
        return False
    stages = receipt.get("stages")
    if not isinstance(stages, list) or len(stages) != len(scripts) or len(events) != 2 * len(scripts):
        return False
    for index, (language, code) in enumerate(scripts, start=1):
        stage = stages[index - 1]
        start, end = events[2 * index - 2 : 2 * index]
        completion = end.metadata
        if (
            not isinstance(stage, dict)
            or stage.get("language") != language
            or stage.get("ok") is not True
            or stage.get("code") != code
            or stage.get("code_sha256") != start.metadata.get("code_sha256")
        ):
            return False
        if (
            start.type != "execution_started"
            or end.type != "execution_completed"
            or start.metadata.get("code_sha256") != hashlib.sha256(code.encode()).hexdigest()
            or any(
                event.metadata.get("action_id") != f"exec-{run.id}-{index}"
                or event.metadata.get("language") != language
                for event in (start, end)
            )
            or completion.get("ok") is not True
            or completion.get("unverified_run_id")
            or stage.get("unverified_run_id")
            or not completion_succeeded(completion)
            or not completion_succeeded(completion | stage)
        ):
            return False
    return True


def _read_consensus_csv(path: Path, suffix: str = "") -> pd.DataFrame:
    from decimal import Decimal

    def probability(token: str) -> float:
        value = float(token)
        if not token.isascii() or "_" in token or not 0 <= value <= 1:
            raise ValueError("Invalid probability.")
        if value in (0, 1) and Decimal(token) != value:
            raise ValueError("Probability rounded to an endpoint.")
        return value

    return pd.read_csv(
        path,
        dtype={"gene": str},
        keep_default_na=False,
        float_precision="round_trip",
        converters={field + suffix: probability for field in ("pvalue", "padj")},
    )


def _read_consensus_metrics(
    metrics_path: Path,
    python_path: Path,
    r_path: Path,
    result: pd.DataFrame,
    summary: dict[str, Any],
) -> dict[str, Any]:
    """Recompute concordance from the two archived stage outputs before trusting metrics."""
    from scipy.stats import false_discovery_control

    def unique_metrics(pairs: list) -> dict:
        metrics = dict(pairs)
        if len(metrics) != len(pairs):
            raise ValueError("Duplicate consensus metric.")
        return metrics

    raw = json.loads(metrics_path.read_text(encoding="utf-8"), object_pairs_hook=unique_metrics)
    py = _read_consensus_csv(python_path).set_index("gene")
    r = _read_consensus_csv(r_path, "_r").set_index("gene")
    if result.index.name != "gene" or list(result.columns) != [
        "baseMean",
        "log2FoldChange",
        "pvalue",
        "padj",
        "consensus_significant",
    ]:
        raise ValueError("Invalid consensus table.")
    for frame, suffix in ((py, ""), (r, "_r")):
        fields = [field + suffix for field in ("log2FoldChange", "pvalue", "padj")]
        if list(frame.columns) != (fields if suffix else ["baseMean", *fields]):
            raise ValueError("Invalid engine columns.")
        if frame.empty or not frame.index.is_unique or set(frame.index) != set(result.index):
            raise ValueError("Consensus features do not match paired engine outputs.")
    for numeric in (py, r, result.drop(columns="consensus_significant")):
        if not numeric.select_dtypes(include="bool").empty:
            raise ValueError("Boolean values in numeric consensus columns.")
    paired = py.join(r).loc[result.index].astype(float)
    if not paired.apply(lambda col: col.map(math.isfinite).all()).all() or (paired["baseMean"] < 0).any():
        raise ValueError("Invalid engine results.")
    x, y = paired["log2FoldChange"], paired["log2FoldChange_r"]
    p, q = paired["padj"], paired["padj_r"]
    python_p, r_p = paired["pvalue"], paired["pvalue_r"]
    fdr, lfc = summary["adjusted_p_threshold"], summary["abs_log2fc_threshold"]
    # R write.csv rounds raw and adjusted probabilities independently to 15 significant digits.
    for raw_p, adjusted, tolerance in ((python_p, p, 0.0), (r_p, q, 1.1e-14)):
        expected_bh = false_discovery_control(raw_p.to_numpy(), method="bh")
        if (
            (adjusted < raw_p).any()
            or ((adjusted < fdr) != (expected_bh < fdr)).any()
            or not all(
                math.isclose(actual, expected, rel_tol=tolerance)
                for actual, expected in zip(adjusted, expected_bh, strict=True)
            )
        ):
            raise ValueError("Inconsistent engine BH adjustment.")
    expected_columns = {
        "baseMean": paired["baseMean"],
        "log2FoldChange": (x + y) / 2,
        "pvalue": paired[["pvalue", "pvalue_r"]].max(axis=1),
        "padj": paired[["padj", "padj_r"]].max(axis=1),
    }
    for column, values in expected_columns.items():
        if column == "padj" and ((result[column].to_numpy() < fdr) != (values.to_numpy() < fdr)).any():
            raise ValueError("Consensus FDR classification disagrees with engine outputs.")
        tolerance = 1e-15 if column == "log2FoldChange" else 0.0
        if not all(
            math.isclose(observed, expected, rel_tol=1e-12, abs_tol=tolerance)
            for observed, expected in zip(result[column], values, strict=True)
        ):
            raise ValueError("Consensus table disagrees with engine outputs.")
    py_sig = (p < fdr) & (x.abs() >= lfc)
    r_sig = (q < fdr) & (y.abs() >= lfc)
    both = py_sig & r_sig
    consensus = both & (x * y > 0)
    flags_match = (consensus.to_numpy() == result["consensus_significant"].to_numpy()).all()
    if not flags_match or summary["total_degs"] != int(consensus.sum()):
        raise ValueError("Consensus significance disagrees with engine outputs.")
    for key, threshold in (("fdr_threshold", fdr), ("log2fc_threshold", lfc)):
        if type(raw[key]) not in (int, float) or raw[key] != threshold:
            raise ValueError(f"Recorded {key} disagrees with consensus metrics.")
    union = int((py_sig | r_sig).sum())
    pearson = float(x.corr(y)) if x.nunique() > 1 and y.nunique() > 1 else None
    expected = {
        "jaccard_index": float(both.sum() / union) if union else None,
        "log2fc_pearson_r": pearson,
        "direction_conflicts_count": int((both & ~consensus).sum()),
        "py_sig_count": int(py_sig.sum()),
        "r_sig_count": int(r_sig.sum()),
        "consensus_sig_count": int(consensus.sum()),
    }
    for key, value in expected.items():
        actual = raw[key]
        if value is None:
            if actual is not None:
                raise ValueError(f"Invalid {key}.")
        elif isinstance(value, int):
            if type(actual) is not int or actual != value:
                raise ValueError(f"Invalid {key}.")
        elif (
            type(actual) not in (int, float)
            or not (-1 if key == "log2fc_pearson_r" else 0) <= actual <= 1
            or actual != round(value, 4)
        ):
            raise ValueError(f"Invalid {key}.")
    return expected


_EXCLUDED_RESULT_FILENAMES = frozenset(
    {
        "sample_qc.csv",
        "cell_qc.csv",
        "wetlab_qpcr_primers.csv",
        "metadata.csv",
        "sample_metadata.csv",
        "samples.csv",
        "counts.csv",
    }
)
_FEATURE_COLS = (
    "gene_id",
    "gene",
    "feature",
    "protein",
    "protein_id",
    "metabolite",
    "pathway",
    "variable",
    "covariate",
    "term",
)
_LFC_COLS = (
    "mean_logfc",
    "log2FoldChange",
    "deseq2_log2fc",
    "logFC",
    "log2fc",
    "log2_fc",
    "avg_log2FC",
    "diff",
    "effect_size",
)
_PADJ_COLS = (
    "deseq2_padj",
    "padj",
    "mean_padj",
    "adj.P.Val",
    "fdr",
    "q_value",
    "qval",
    "pvals_adj",
    "p_val_adj",
)
_HR_COLS = ("hr", "hazard_ratio", "exp(coef)")
_SURV_P_COLS = ("padj", "fdr", "q_value", "p_value", "pvalue", "p", "Pr(>|z|)")


def _discover_result_artifact(
    artifacts: list[StoredFile],
    workspace_dir: Path | None,
    *,
    excluded_paths: set[str] | None = None,
) -> StoredFile | None:
    """Discover the primary statistical result table by canonical name or column schema."""
    if not artifacts:
        return None
    for exact_name in ("consensus_de_results.csv", "de_results.csv"):
        found = next(
            (art for art in reversed(artifacts) if art.name == exact_name or Path(art.path).name == exact_name),
            None,
        )
        if found is not None:
            return found

    if workspace_dir is None:
        return None
    excl = excluded_paths or set()
    best_artifact: StoredFile | None = None
    best_score = 0
    for art in reversed(artifacts):
        if art.path in excl:
            continue
        base = Path(art.path).name
        lower_base = base.lower()
        if lower_base in _EXCLUDED_RESULT_FILENAMES:
            continue
        if Path(base).suffix.lower() not in {".csv", ".tsv"}:
            continue
        disk_path = workspace_dir / art.path
        if not disk_path.is_file():
            continue
        try:
            sep = "\t" if disk_path.suffix.lower() == ".tsv" else ","
            cols = set(pd.read_csv(disk_path, sep=sep, nrows=2, encoding_errors="replace").columns.astype(str))
        except Exception:
            continue
        has_lfc = any(c in cols for c in _LFC_COLS)
        has_padj = any(c in cols for c in _PADJ_COLS)
        has_hr = any(c in cols for c in (*_HR_COLS, "coef", "log_hr"))
        has_surv_p = any(c in cols for c in _SURV_P_COLS)
        has_feat = any(c in cols for c in _FEATURE_COLS)
        score = 0
        if has_lfc and has_padj:
            score = 10 + (3 if has_feat else 0)
        elif has_hr and has_surv_p:
            score = 9 + (3 if has_feat else 0)
        if score > 0 and any(
            tok in lower_base for tok in ("result", "deg", "marker", "cox", "survival", "diff", "limma")
        ):
            score += 2
        if score > best_score:
            best_score = score
            best_artifact = art
    return best_artifact


def _parse_de_result(
    result_file: StoredFile | None,
    workspace_dir: Path | None,
    *,
    parameters: dict[str, Any] | None = None,
    clinical_protocol: bool = False,
    expected_pseudobulk: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame | None, dict[str, Any] | None, list[str], str | None]:
    if result_file is None or workspace_dir is None:
        return None, None, [], None
    csv_path = workspace_dir / result_file.path
    if not csv_path.is_file():
        return None, None, [], "Registered differential-expression result is missing on disk."
    try:
        sep = "\t" if csv_path.suffix.lower() == ".tsv" else ","
        if expected_pseudobulk is not None:
            result = pd.read_csv(csv_path, dtype={"gene": str}, keep_default_na=False, float_precision="round_trip")
            if not result.columns.equals(expected_pseudobulk.columns):
                return None, None, [], "Unexpected single-cell pseudobulk result columns."
            observed = result.set_index("gene").sort_index()
            expected = expected_pseudobulk.set_index("gene").sort_index()
            if not observed.index.equals(expected.index) or not np.allclose(
                observed.to_numpy(dtype=float), expected.to_numpy(), rtol=1e-8, atol=1e-12
            ):
                return None, None, [], "Archived pseudobulk result disagrees with retained donors' Welch tests or BH."
        elif csv_path.name == "consensus_de_results.csv":
            result = _read_consensus_csv(csv_path)
        else:
            result = pd.read_csv(csv_path, sep=sep, encoding_errors="replace")
    except Exception as exc:
        return None, None, [], f"Differential-expression result could not be read: {exc}"

    feature_column = next((column for column in _FEATURE_COLS if column in result.columns), None)
    has_trustworthy_feature_ids = False
    if feature_column is not None:
        feature_ids = result[feature_column].astype("string").str.strip()
        has_trustworthy_feature_ids = bool(
            feature_ids.notna().all() and feature_ids.ne("").all() and feature_ids.is_unique
        )
        if has_trustworthy_feature_ids:
            result = result.assign(**{feature_column: feature_ids}).set_index(feature_column)
    display_result = result if has_trustworthy_feature_ids else None

    lfc_column = next((column for column in _LFC_COLS if column in result.columns), None)
    padj_column = next((column for column in _PADJ_COLS if column in result.columns), None)

    # Support clinical survival Cox PH hazard-ratio result tables seamlessly
    hr_column = next((column for column in _HR_COLS if column in result.columns), None)
    coef_column = next((column for column in ("coef", "log_hr") if column in result.columns), None)
    surv_p_column = next((column for column in _SURV_P_COLS if column in result.columns), None)

    if clinical_protocol:
        if (
            feature_column != "covariate"
            or not has_trustworthy_feature_ids
            or hr_column != "hazard_ratio"
            or lfc_column is not None
            or not {"p_value", "padj"} <= set(result.columns)
        ):
            return None, None, [], "Expected Cox covariates, hazard_ratio, raw p_value and BH padj."
        from scipy.stats import false_discovery_control

        raw = pd.to_numeric(result["p_value"], errors="coerce")
        adjusted = pd.to_numeric(result["padj"], errors="coerce")
        if result.empty or not raw.between(0, 1).all() or not adjusted.between(0, 1).all():
            return None, None, [], "Invalid Cox p_value or padj."
        expected = false_discovery_control(raw.to_numpy(), method="bh")
        if not all(math.isclose(a, b, abs_tol=1e-12) for a, b in zip(adjusted, expected, strict=True)):
            return None, None, [], "Cox padj disagrees with BH correction of p_value."

    if lfc_column is None and (hr_column is not None or coef_column is not None) and surv_p_column is not None:
        pvals = pd.to_numeric(result[surv_p_column], errors="coerce")
        if hr_column is not None:
            hrs = pd.to_numeric(result[hr_column], errors="coerce")
            log_hrs = hrs.map(lambda v: math.log2(v) if pd.notna(v) and v > 0 and math.isfinite(v) else math.nan)
        else:
            coefs = pd.to_numeric(result[coef_column], errors="coerce")
            log_hrs = coefs / math.log(2.0)
            hrs = coefs.map(lambda v: math.exp(v) if pd.notna(v) and math.isfinite(v) and abs(v) < 50 else math.nan)

        if ((pvals.dropna() < 0) | (pvals.dropna() > 1)).any():
            return display_result, None, [], "Survival result table contains invalid p-values."
        valid = log_hrs.notna() & pvals.notna() & pvals.map(lambda v: math.isfinite(v) if pd.notna(v) else False)
        if not valid.any():
            return display_result, None, [], "Survival result table contains no finite hazard-ratio and p-value pairs."
        if clinical_protocol and not valid.all():
            return None, None, [], "Cox hazard_ratio must be finite and positive."
        adjusted_test = surv_p_column in _PADJ_COLS
        try:
            cutoff = _de_thresholds(parameters or {})[0] if adjusted_test else 0.05
        except (ValueError, OverflowError) as exc:
            return None, None, [], f"Invalid survival threshold: {exc}"
        sig = result.loc[valid & (pvals < cutoff)].copy()
        sig_lhr = log_hrs.loc[sig.index]
        sig_p = pvals.loc[sig.index]
        risk_terms = sig.loc[sig_lhr > 0]
        prot_terms = sig.loc[sig_lhr < 0]
        top_up = (
            risk_terms.assign(_p=sig_p.loc[risk_terms.index]).sort_values("_p").index.astype(str).tolist()
            if has_trustworthy_feature_ids
            else []
        )
        top_down = (
            prot_terms.assign(_p=sig_p.loc[prot_terms.index]).sort_values("_p").index.astype(str).tolist()
            if has_trustworthy_feature_ids
            else []
        )
        summary: dict[str, Any] = {
            "result_schema": "survival_cox",
            "total_degs": int(len(sig)),
            "significant_terms": int(len(sig)),
            "up": int(len(risk_terms)),
            "down": int(len(prot_terms)),
            "significance_column": surv_p_column,
            "adjusted_p_threshold" if adjusted_test else "p_threshold": cutoff,
        }
        if clinical_protocol:
            summary["adjustment_method"] = "BH"
        if top_up:
            summary["top_up"] = top_up[0]
            if pd.notna(hrs.loc[top_up[0]]):
                summary["top_risk_hr"] = round(float(hrs.loc[top_up[0]]), 3)
        if top_down:
            summary["top_down"] = top_down[0]
        return display_result, summary, (top_up + top_down)[:10], None

    if lfc_column is None or padj_column is None:
        return display_result, None, [], "Differential-expression result lacks fold-change or adjusted-p-value columns."

    lfc = pd.to_numeric(result[lfc_column], errors="coerce")
    padj = pd.to_numeric(result[padj_column], errors="coerce")
    if ((padj.dropna() < 0) | (padj.dropna() > 1)).any() or not lfc.dropna().map(math.isfinite).all():
        return (
            display_result,
            None,
            [],
            "Differential-expression result contains invalid adjusted p-values or fold changes.",
        )
    finite_lfc = lfc.map(lambda value: math.isfinite(value) if pd.notna(value) else False)
    finite_padj = padj.map(lambda value: math.isfinite(value) if pd.notna(value) else False)
    valid = lfc.notna() & padj.notna() & finite_lfc & finite_padj
    if not valid.any():
        return (
            display_result,
            None,
            [],
            "Differential-expression result contains no finite effect and adjusted-p-value pairs.",
        )
    try:
        fdr_cut, lfc_cut = _de_thresholds(parameters if parameters is not None else {})
    except (OSError, ValueError, OverflowError) as exc:
        return None, None, [], f"Invalid differential-expression thresholds: {exc}"
    selected = valid & (padj < fdr_cut) & (lfc.abs() >= lfc_cut)
    if csv_path.name == "consensus_de_results.csv":
        if fdr_cut == 0:
            return None, None, [], "Consensus FDR threshold must be positive."
        flags = result.get("consensus_significant")
        if flags is None or flags.dtype != bool:
            return None, None, [], "Missing or invalid consensus significance flags."
        selected &= flags
    significant = result.loc[selected].copy()
    sig_lfc = pd.to_numeric(significant[lfc_column], errors="coerce")
    sig_padj = pd.to_numeric(significant[padj_column], errors="coerce")
    up = significant.loc[sig_lfc > 0]
    down = significant.loc[sig_lfc < 0]
    top_up = (
        up.assign(_padj=sig_padj.loc[up.index]).sort_values("_padj").index.astype(str).tolist()
        if has_trustworthy_feature_ids
        else []
    )
    top_down = (
        down.assign(_padj=sig_padj.loc[down.index]).sort_values("_padj").index.astype(str).tolist()
        if has_trustworthy_feature_ids
        else []
    )

    summary = {
        "total_degs": int(len(significant)),
        "up": int(len(up)),
        "down": int(len(down)),
        "adjusted_p_threshold": fdr_cut,
        "abs_log2fc_threshold": lfc_cut,
    }
    if top_up:
        summary["top_up"] = top_up[0]
    if top_down:
        summary["top_down"] = top_down[0]
    return display_result, summary, (top_up + top_down)[:10], None


def _clinical_model(path: Path, contract: dict[str, Any]) -> pd.DataFrame:
    time, event, arm = (contract[key] for key in ("time_col", "event_col", "arm_col"))
    model = read_clinical_model(path, time, event, arm, contract["covariates"])
    # Stage 2 dummy-encodes the arm even when its labels are numeric.
    model[arm] = model[arm].astype("category")
    return model


def _chat_fingerprints(
    inputs: list[StoredFile], digests: dict[str, str], outputs: list[StoredFile]
) -> tuple[dict[str, str], dict[str, str]]:
    """Use verified run digests. Preserve snapshot identity and disambiguate duplicate filenames."""
    input_counts = Counter(Path(item.path).name for item in inputs)
    output_counts = Counter(item.name for item in outputs)
    frozen = {}
    for item in inputs:
        name = Path(item.path).name
        if item.path.startswith(".artifacts/") or input_counts[name] > 1 or name in output_counts:
            name = item.path
        if digest := digests.get(item.id):
            frozen[name] = digest
    published = {}
    for item in outputs:
        name = item.path if output_counts[item.name] > 1 or item.name in frozen else item.name
        if item.sha256:
            published[name] = item.sha256
    return frozen, published


def finalize_session_governance(
    storage: FusionStorage,
    session_id: str,
    workspace_dir: Path | None = None,
    *,
    run_id: str | None = None,
    run_events: list[EventRecord] | None = None,
    input_hashes: dict[str, str] | None = None,
    input_context: dict[str, Any] | None = None,
    persist: bool = True,
) -> dict[str, Any] | None:
    """Collect current-run evidence, optionally updating the session's input view.

    A final run uses its frozen input context, never a later session contract.
    Report publication and run lifecycle are owned by the caller.
    """
    session = storage.get_session(session_id, include_traces=False)
    if session is None:
        return
    run = storage.get_run(session_id, run_id) if run_id else None
    run_metadata = run.metadata if run else {}
    protocol_id = run_metadata.get("protocol_id")
    registered_files = session.files
    if input_context is not None and input_context.get("validation_context_invalidated") is True:
        raise ValueError("Run input context was invalidated before execution; no analysis report was published.")
    if input_context is not None:
        # StoredFile.to_dict() omits the owner. Restore it from the persisted
        # session so the frozen records can be checked against its registrations.
        session = replace(
            session,
            files=[StoredFile(**{**item, "owner_user_id": session.owner_user_id}) for item in input_context["inputs"]],
        )
    elif input_hashes is not None:
        # At first admission the digest map contains exactly the reserved input IDs,
        # including an empty set. A concurrent upload belongs to a later turn.
        session = replace(session, files=[item for item in registered_files if item.id in input_hashes])
    if input_context is not None and not protocol_id:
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
    is_dual = protocol_id == "dual_engine_consensus_deg"
    is_scrna = protocol_id == "scanpy_scrna_qc_annotation"
    is_clinical = protocol_id == "clinical_survival_cox_km"
    demo = run_metadata.get("use_demo_cohort") is True
    source = {"use_demo_cohort": True, "data_source": "synthetic_demo"} if demo else {}
    parameters = _protocol_parameters(run) if run and protocol_id else run_metadata.get("parameters", {})
    if run_events is None:
        run_events = storage.list_evidence_events(session_id, run_id) if run_id else []
    if is_scrna:
        run_events = [event for event in run_events if event.session_id == session_id and event.run_id == run_id]
    current_ids = {
        (event.payload.get("metadata") or {}).get("id") for event in run_events if event.type == "artifact_created"
    }
    artifacts = [artifact for artifact in artifacts if artifact.id in current_ids]
    if (input_context is not None or is_scrna) and workspace_dir is not None:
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

    consensus_table = find_registered("consensus_de_results.csv")
    if is_dual:
        target_result = consensus_table
    elif is_scrna:
        results = [item for item in artifacts if item.name == Path(item.path).name == "scrna_pseudobulk_de_results.csv"]
        target_result = results[0] if len(results) == 1 else None
    elif is_clinical:
        target_result = find_registered("cox_hazard_ratios.csv")
    else:
        target_result = _discover_result_artifact(
            artifacts, workspace_dir, excluded_paths={item.path for item in session.files}
        )

    contract = deepcopy(
        input_context["contract"] if input_context is not None else storage.get_research_contract(session_id) or {}
    )
    if input_context is not None and run_id and not protocol_id:
        # Follow-ups reuse input bindings, but the question belongs to this chat run.
        prompt = next((m.content for m in session.messages if m.run_id == run_id and m.role == "user"), "")
        contract["primary_question"] = _primary_question(prompt)
    contract.update(source)
    has_confirmation = bool(contract.get("design_confirmed_at"))
    confirmed = current_confirmed_design(contract, session, workspace_dir, input_hashes=input_hashes)
    if input_context is not None and confirmed != input_context["confirmed_design"]:
        raise ValueError("Confirmed study design changed during execution. No analysis report was published.")
    protocol_error = None
    if protocol_id:
        matrix_path = metadata_path = None
        try:
            if input_context is not None and any(item not in registered_files for item in session.files):
                raise ValueError("Protocol input is not registered in the current session.")
            matrix_path, metadata_path = _protocol_inputs(run, parameters, session.files, workspace_dir, contract)
        except (ValueError, OSError, RuntimeError) as exc:
            protocol_error = str(exc)
    elif has_confirmation:
        # A stale binding must never be rescued by guessing other files from their names.
        by_id = {item.id: item for item in session.files}
        matrix_path = _registered_input_path(workspace_dir, by_id[confirmed["matrix_file_id"]]) if confirmed else None
        metadata_path = (
            _registered_input_path(workspace_dir, by_id[confirmed["metadata_file_id"]]) if confirmed else None
        )
    else:
        matrix_path, metadata_path = _workspace_csv_inputs(workspace_dir, session.files)
    chat_execution = None
    if run and input_context is not None and not protocol_id:
        chat_execution = chat_execution_receipt(run, run_events, session.files, artifacts)
    km_chat = chat_execution is not None and chat_execution.get("method") == "kaplan_meier/v1"
    modality = contract.get("modality") or "unspecified"
    sample_count = 0
    feature_count = 0
    groups: dict[str, int] = {}
    input_status = "NOT_RUN"
    validation_results: list[dict[str, Any]] = []
    if has_confirmation and confirmed is None:
        validation_results.append(
            _not_run_validation(
                "confirmed_design_current",
                "Selected inputs changed or are missing. Reconfirm the study design before validation.",
                gate_type="computational",
            )
        )
    counts_frame: pd.DataFrame | None = None
    metadata_frame: pd.DataFrame | None = None

    execution_records = [event for event in run_events if event.type in {"execution_started", "execution_completed"}]
    expected_de = None
    donor_groups = None
    if protocol_error:
        input_status = "FAILED"
        validation_results.append(
            ValidationResult(
                gate_type="computational",
                check_name="clinical_protocol_inputs" if is_clinical else "protocol_inputs",
                passed=False,
                severity="HARD_FAIL",
                message=protocol_error,
            ).to_dict()
        )
    elif (
        matrix_path is not None
        and metadata_path is not None
        and not (matrix_path == metadata_path and modality == "clinical_survival")
    ):
        try:
            if protocol_id:
                counts_frame, metadata_frame = count_inputs(
                    {**parameters, "matrix_path": matrix_path, "metadata_path": metadata_path}
                )
                if is_dual:
                    metadata_frame = metadata_frame.loc[
                        metadata_frame[contract["condition_col"]].isin(contract["contrast"])
                    ]
                    counts_frame = counts_frame.loc[:, metadata_frame.index]
                elif is_scrna and (artifacts or execution_records or run.metadata["protocol_execution"].get("stages")):
                    from services.fusion_api.app.protocol_catalog.scripts.scrna_qc_stage2 import pseudobulk_de

                    if not _completed_protocol_stages(execution_records, run):
                        raise ValueError("Missing or invalid single-cell stage receipt or execution events.")
                    counts_frame, metadata_frame = _scrna_cohort(
                        workspace_dir, artifacts, parameters, counts_frame, metadata_frame
                    )
                    condition, donor = contract["condition_col"], contract["subject_col"]
                    expected_de, levels = pseudobulk_de(counts_frame, metadata_frame, condition, donor)
                    donor_groups = metadata_frame.groupby(condition)[donor].nunique().to_dict()
                    contract.update(
                        experimental_unit="donor",
                        minimum_replicates_per_group=max(2, int(contract.get("minimum_replicates_per_group", 2))),
                        contrast=[levels[1], levels[0]],
                        comparison=f"{levels[1]}_vs_{levels[0]}",
                    )
                else:
                    subject = contract["subject_col"]
                    if subject not in metadata_frame:
                        raise ValueError(f"Missing protocol donor column '{subject}'.")
                    labels = metadata_frame[subject].str.strip()
                    if labels.str.lower().isin({"", "na", "nan", "null", "n/a"}).any():
                        raise ValueError("Missing protocol donor identifiers.")
                    metadata_frame[subject] = labels
            else:
                counts_frame = pd.read_csv(matrix_path, sep=_tabular_sep(matrix_path), index_col=0)
                metadata_frame = _read_metadata(
                    metadata_path, contract.get("condition_col"), contract.get("subject_col")
                )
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
            if not protocol_id and set(counts_frame.index.astype(str)) == metadata_ids:
                counts_frame = counts_frame.T

            sample_count = len(metadata_frame)
            feature_count = len(counts_frame)
            condition_candidates = [
                column
                for column in ("condition", "dex", "treatment", "group", "status")
                if column in metadata_frame.columns
            ]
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
                        message=(f"Specified condition column '{explicit_condition_column}' is missing from metadata."),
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
                    str(group): int(count) for group, count in metadata_frame[condition_column].value_counts().items()
                }
                covariates = list(contract.get("covariates") or [])
                subject_column = contract.get("subject_col")
                known_batches = [str(b).strip() for b in (contract.get("known_batches") or []) if str(b).strip()]
                batch_column = known_batches[0] if known_batches else None
                if modality == "bulk_rna_seq":
                    input_validations = DeterministicGateRunner.validate_bulk_rna_inputs(
                        counts=counts_frame,
                        metadata=metadata_frame,
                        condition_col=condition_column,
                        covariates=covariates or None,
                        batch_col=batch_column,
                        subject_col=subject_column,
                        contrast=tuple(contract["contrast"]) if contract.get("contrast") else None,
                        min_replicates=int(contract.get("minimum_replicates_per_group", 2)),
                    )
                    validation_results.extend(result.to_dict() for result in input_validations)
                    input_status = "FAILED" if DeterministicGateRunner.has_hard_failure(input_validations) else "PASSED"
                elif modality == "single_cell":
                    input_validations = DeterministicGateRunner.validate_scrna_inputs(
                        counts=counts_frame,
                        metadata=metadata_frame,
                        condition_col=condition_column,
                        donor_col=subject_column,
                        min_donors_per_group=max(2, int(contract.get("minimum_replicates_per_group", 2))),
                    )
                    validation_results.extend(result.to_dict() for result in input_validations)
                    input_status = "FAILED" if DeterministicGateRunner.has_hard_failure(input_validations) else "PASSED"
                elif modality == "clinical_survival":
                    input_validations = DeterministicGateRunner.validate_clinical_survival_inputs(
                        metadata=metadata_frame,
                        condition_col=condition_column,
                        covariates=covariates or None,
                    )
                    validation_results.extend(result.to_dict() for result in input_validations)
                    input_status = "FAILED" if DeterministicGateRunner.has_hard_failure(input_validations) else "PASSED"
                elif modality in {"proteomics", "metabolomics"}:
                    input_validations = DeterministicGateRunner.validate_proteomics_metabolomics_inputs(
                        abundance=counts_frame,
                        metadata=metadata_frame,
                        condition_col=condition_column,
                        covariates=covariates or None,
                        batch_col=batch_column,
                        subject_col=subject_column,
                        contrast=tuple(contract["contrast"]) if contract.get("contrast") else None,
                        min_replicates=max(2, int(contract.get("minimum_replicates_per_group", 2))),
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
    elif (
        km_chat
        and modality == "unspecified"
        and metadata_path is not None
        and "cohort.csv" not in chat_execution["missing"]
    ):
        # Summarise only the registered cohort. Outcome verification belongs to offline replay.
        try:
            cohort = _read_metadata(metadata_path, "group", "patient")
            patients = cohort.index.astype("string").str.strip()
            if (
                cohort.index.name != "patient"
                or list(cohort.columns) != ["group", "time_months", "event"]
                or cohort.empty
                or patients.isna().any()
                or (patients == "").any()
                or not patients.is_unique
                or cohort["group"].isna().any()
                or cohort["group"].str.strip().eq("").any()
            ):
                raise ValueError("invalid cohort")
            sample_count = len(cohort)
            groups = cohort["group"].value_counts().to_dict()
        except (ValueError, OSError, IndexError, pd.errors.ParserError):
            chat_execution["missing"].append("cohort_schema")
        validation_results.append(
            _not_run_validation("kaplan_meier_replay", "报告仅登记队列与归档产物。风险集和中位生存期需用卷宗独立复算。")
        )
    elif metadata_path is not None and modality == "clinical_survival":
        try:
            metadata_frame = (
                _clinical_model(metadata_path, contract)
                if is_clinical
                else _read_metadata(metadata_path, contract.get("condition_col"), contract.get("subject_col"))
            )
        except Exception as exc:
            input_status = "FAILED"
            validation_results.append(
                ValidationResult(
                    gate_type="computational",
                    check_name="input_files_readable",
                    passed=False,
                    severity="HARD_FAIL",
                    message=f"Clinical cohort file could not be read: {exc}",
                    details={"status": "FAILED"},
                ).to_dict()
            )
        else:
            sample_count = len(metadata_frame)
            feature_count = len(metadata_frame.columns)
            condition_column = contract.get("condition_col") or next(
                (c for c in ("condition", "group", "arm", "treatment", "risk_group") if c in metadata_frame.columns),
                None,
            )
            if condition_column and condition_column in metadata_frame.columns:
                groups = {
                    str(group): int(count) for group, count in metadata_frame[condition_column].value_counts().items()
                }
            input_validations = DeterministicGateRunner.validate_clinical_survival_inputs(
                metadata=metadata_frame,
                time_col=contract.get("time_col"),
                event_col=contract.get("event_col"),
                condition_col=condition_column,
                covariates=list(contract.get("covariates") or []) or None,
            )
            validation_results.extend(result.to_dict() for result in input_validations)
            input_status = "FAILED" if DeterministicGateRunner.has_hard_failure(input_validations) else "PASSED"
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

    if not protocol_id and input_hashes is not None:
        input_fingerprints, output_fingerprints = _chat_fingerprints(session.files, input_hashes, artifacts)
    else:
        input_fingerprints = {}
        output_fingerprints = {artifact.name: artifact.sha256 for artifact in artifacts if artifact.sha256}
        for kind, input_path in (("matrix", matrix_path), ("metadata", metadata_path)):
            if input_path is None:
                continue
            if protocol_id:
                # _protocol_inputs verified the selected bytes against this registration.
                digest = next(item.sha256 for item in session.files if item.path == parameters[f"{kind}_path"])
            elif confirmed:
                digest = confirmed["design_input_hashes"][confirmed[f"{kind}_file_id"]]
            else:
                digest = compute_file_sha256(input_path)
            if digest:
                input_fingerprints[input_path.name] = digest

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
        file_hashes={**output_fingerprints, **input_fingerprints},
    )

    execution_metadata = next(
        (event.metadata for event in reversed(execution_records) if event.type == "execution_completed"), {}
    )
    de_results = effect_summary = result_error = None
    if not isinstance(parameters, dict):
        result_error = (
            "Missing or invalid current-run protocol receipt parameters." if protocol_id else "Invalid run parameters."
        )
    elif is_dual and not {"fdr_threshold", "log2fc_threshold"} <= parameters.keys():
        result_error = "Missing differential-expression thresholds in the current run receipt."
    elif is_dual and not _completed_protocol_stages(execution_records, run):
        result_error = "Missing or invalid current-run protocol stage receipt or execution events."
    elif is_scrna and target_result is None:
        result_error = "Expected one registered single-cell pseudobulk result for this run."
    elif is_clinical and target_result is None:
        result_error = "Missing registered Cox hazard-ratio result for this run."
    elif (
        is_clinical
        and workspace_dir
        and target_result.sha256 != compute_file_sha256(workspace_dir / target_result.path)
    ):
        result_error = "Registered Cox hazard-ratio result is missing or changed."
    elif input_status != "FAILED":
        de_results, effect_summary, _, result_error = _parse_de_result(
            target_result,
            workspace_dir,
            parameters=parameters,
            clinical_protocol=is_clinical,
            expected_pseudobulk=expected_de,
        )
    if effect_summary is not None:
        keys = {"fdr_threshold", "log2fc_threshold"} if "result_schema" not in effect_summary else {"fdr_threshold"}
        if "p_threshold" in effect_summary or not keys.intersection(parameters):
            effect_summary["threshold_source"] = "governance_default"
        else:
            source_name = "protocol_execution.parameters" if protocol_id else "run.metadata.parameters"
            if not keys <= parameters.keys():
                source_name += " + governance_default"
            effect_summary["threshold_source"] = source_name
    consensus_metrics = None
    consensus_error = None
    metrics_artifact = find_registered("consensus_metrics.json")
    if is_dual or consensus_table or metrics_artifact:
        python_table = find_registered("py_de_results.csv")
        r_table = find_registered("r_de_results.csv")
        if (
            not is_dual
            or run is None
            or workspace_dir is None
            or consensus_table is None
            or metrics_artifact is None
            or python_table is None
            or r_table is None
            or de_results is None
            or counts_frame is None
            or set(de_results.index) != set(counts_frame.index)
            or effect_summary is None
            or any(
                not artifact.sha256 or compute_file_sha256(workspace_dir / artifact.path) != artifact.sha256
                for artifact in (consensus_table, metrics_artifact, python_table, r_table)
            )
        ):
            consensus_error = (
                result_error or "Consensus requires successful stages and all verified registered outputs."
            )
        else:
            try:
                consensus_metrics = _read_consensus_metrics(
                    workspace_dir / metrics_artifact.path,
                    workspace_dir / python_table.path,
                    workspace_dir / r_table.path,
                    de_results,
                    effect_summary,
                )
            except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
                consensus_error = f"Consensus metrics could not be validated: {exc}"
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
                details={"status": "FAILED"},
            ).to_dict()
        )
    elif not km_chat or target_result is not None:
        validation_results.append(
            _not_run_validation(
                "dual_engine_consensus_concordance",
                "Dual-engine consensus was not run because no validated consensus metrics were produced.",
            )
        )

    if result_error and not is_dual:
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
    elif is_scrna and effect_summary is not None:
        validation_results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="multiple_testing_control",
                passed=True,
                severity="INFO",
                message="Donor pseudobulk Welch tests and BH adjustment verified against the archived QC cohort.",
            ).to_dict()
        )
    elif is_clinical and effect_summary is not None:
        validation_results.append(
            ValidationResult(
                gate_type="statistical",
                check_name="multiple_testing_control",
                passed=True,
                severity="INFO",
                message="Cox padj verified against Benjamini-Hochberg (BH) correction of raw p_value.",
            ).to_dict()
        )
    elif (not km_chat or target_result is not None) and not any(
        item["check_name"] == "multiple_testing_control" for item in validation_results
    ):
        if effect_summary is None:
            message = "Multiple-testing control was not verified because no usable result was produced."
        elif "p_threshold" in effect_summary:
            message = "Only raw P values were available. Multiple-testing control was not verified."
        else:
            message = "Adjusted p-values were present, but the correction method was not independently verified."
        validation_results.append(_not_run_validation("multiple_testing_control", message))

    if result_error or consensus_error or (consensus_gate is not None and not consensus_gate.passed):
        effect_summary = None
        de_results = None
    claim: Claim | None = None
    critic_review = None
    if run is not None and input_status == "PASSED" and effect_summary is not None and target_result is not None:
        if effect_summary.get("result_schema") != "survival_cox":
            thresholds = (
                f"adjusted p < {effect_summary['adjusted_p_threshold']} and "
                f"|log2FC| >= {effect_summary['abs_log2fc_threshold']}"
            )
            parameters = {
                **parameters,
                "fdr_threshold": effect_summary["adjusted_p_threshold"],
                "log2fc_threshold": effect_summary["abs_log2fc_threshold"],
            }
        if consensus_metrics is not None:
            effect_summary.update(
                jaccard_index=consensus_metrics["jaccard_index"],
                pearson_r=consensus_metrics["log2fc_pearson_r"],
                arbitration_status=(consensus_gate.details.get("arbitration_status") if consensus_gate else "UNKNOWN"),
            )
            jaccard = effect_summary["jaccard_index"]
            pearson = effect_summary["pearson_r"]
            overlap = f"{jaccard:.1%}" if jaccard is not None else "not applicable (neither engine reported hits)"
            correlation = f"{pearson:.2f}" if pearson is not None else "not applicable (constant effects)"
            statement = (
                "Dual-engine consensus analysis identified "
                f"{effect_summary['total_degs']} genes meeting {thresholds} in both engines with matching direction "
                f"({effect_summary['up']} upregulated, {effect_summary['down']} downregulated). "
                f"Jaccard: {overlap}. LogCPM effect Pearson r: {correlation}."
            )
            confidence = "moderate"
        elif effect_summary.get("result_schema") == "survival_cox":
            column = effect_summary["significance_column"]
            if "adjusted_p_threshold" in effect_summary:
                label = "BH-adjusted" if is_clinical else "adjusted"
                criterion = f"{label} {column} < {effect_summary['adjusted_p_threshold']}"
            else:
                criterion = f"raw P ({column}) < {effect_summary['p_threshold']}"
            statement = (
                f"Survival regression identified {effect_summary['significant_terms']} association(s) "
                f"at {criterion} ({effect_summary['up']} hazard_ratio > 1, {effect_summary['down']} hazard_ratio < 1)."
            )
            confidence = "moderate"
        else:
            statement = (
                "Differential-expression analysis identified "
                f"{effect_summary['total_degs']} genes meeting {thresholds} "
                f"({effect_summary['up']} upregulated, {effect_summary['down']} downregulated)."
            )
            confidence = "moderate"

        statement += f" Threshold source: {effect_summary['threshold_source']}."
        if demo:
            statement = f"Synthetic demo cohort (合成演示队列, use_demo_cohort=true). {statement}"
            parameters = {**parameters, **source}
        claim_validations = DeterministicGateRunner.validate_claim_scientific_integrity(
            statement=statement,
            effect_summary=None,
            study_type=contract.get("study_type", "unspecified"),
            inference_level=contract.get("inference_level", "exploratory"),
        )
        validation_results.extend(result.to_dict() for result in claim_validations)

        execution_id = run.id
        code_hashes = [
            event.metadata.get("code_sha256") for event in execution_records if event.metadata.get("code_sha256")
        ]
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
            input_hashes=input_fingerprints,
            output_artifacts=output_records,
            parameters=parameters,
            executed_at=run.started_at,
            host_info={"provenance_status": "PARTIAL", "execution_metadata": execution_metadata},
        )
        limitations = ["No causal inference is supported by this association alone."]
        # CSV contents do not prove which execution generated an individual output.
        claim_status = "provisional"
        limitations.append("Execution provenance is partial; the generating execution is not verified for each output.")
        if donor_groups:
            limitations.append(f"Retained cells: {groups}. Independent donors: {donor_groups}.")
        elif groups:
            limitations.append(f"Observed group sizes: {groups}.")
        if consensus_metrics is None and effect_summary.get("result_schema") != "survival_cox":
            limitations.append("No validated dual-engine consensus metrics were available.")

        claim_kind = (
            "survival_association"
            if effect_summary.get("result_schema") == "survival_cox"
            else ("differential_abundance" if modality in {"proteomics", "metabolomics"} else "differential_expression")
        )
        claim = Claim(
            claim_id=f"CLAIM-{run.id}",
            session_id=session_id,
            statement=statement,
            claim_type=claim_kind,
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
        recalled_memories: list[dict[str, Any]] = []
        try:
            owner_scope = getattr(session, "owner_user_id", None)
            owned_projects = (
                {p.id for p in storage.list_projects_for_user(owner_scope)}
                if owner_scope
                else ({session.project_id} if session.project_id else set())
            )
            mem_svc = GovernedMemoryService(storage)
            recalled = mem_svc.recall_memories(
                MemoryRecallQuery(
                    project_id=session.project_id,
                    session_id=session_id,
                    target_organism=contract.get("organism") or "unspecified",
                    target_assay=modality if modality != "unspecified" else None,
                    target_condition=contract.get("comparison"),
                    approved_only=True,
                )
            )
            for mem in recalled:
                md = mem.to_dict()
                if owner_scope:
                    m_proj = md.get("project_id")
                    m_sess = md.get("session_id")
                    if m_proj and str(m_proj) in owned_projects:
                        recalled_memories.append(md)
                    elif (
                        not m_proj
                        and m_sess
                        and storage.get_session_meta_for_user(str(m_sess), owner_scope) is not None
                    ):
                        recalled_memories.append(md)
                else:
                    recalled_memories.append(md)
        except Exception:
            recalled_memories = []

        critic_review = CriticAgent().review(
            session_id=session_id,
            contract=contract,
            claims=[claim.to_dict()],
            consensus_metrics=consensus_metrics or {},
            de_results=de_results,
            groups=donor_groups if is_scrna else groups,
            memories=recalled_memories,
        )
    evidence = {
        **source,
        "contract": contract,
        "confirmed_design": confirmed,
        "manifest": manifest.to_dict(),
        "validation_results": validation_results,
        "claims": [{**claim.to_dict(), **source}] if claim else [],
        "evidences": [],
        "research_brief": None,
        "critic_review": critic_review.to_dict() if critic_review else None,
        "consensus_metrics": consensus_metrics,
        "artifacts": [artifact.to_dict() for artifact in artifacts],
    }
    if chat_execution is not None:
        evidence["chat_execution"] = chat_execution
    if input_context is not None or protocol_id:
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
                de_results=de_results if claim else None,
                chat_execution=chat_execution,
            )
            .to_dict()
        )
        report.update(source)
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
