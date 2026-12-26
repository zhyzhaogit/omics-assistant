"""Read and export immutable, run-scoped analysis evidence."""

from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zipfile import ZIP_DEFLATED, ZipFile

from omics_assistant.report import markdown_to_academic_html
from services.fusion_api.app.artifact_policy import is_core_dump
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import RunRecord
    from services.fusion_api.app.storage import FusionStorage

MAX_DOSSIER_BYTES = 100 * 1024 * 1024
_DEMO_NOTICE = "> **数据来源：模拟数据（Synthetic demo）**。仅供演示。"


def latest_analysis_run(
    storage: FusionStorage, session_id: str, *, runs: list[RunRecord] | None = None
) -> RunRecord | None:
    """Return the newest completed run that published a frozen report."""
    if runs is None:
        return storage.latest_report_run(session_id)
    candidates = (
        run
        for run in runs
        if run.session_id == session_id and run.status == "completed" and run.frozen_report() is not None
    )
    return max(candidates, key=lambda run: (run.started_at, run.id), default=None)


def select_analysis_run(storage: FusionStorage, session_id: str, run_id: str | None = None) -> RunRecord:
    """Select an explicit frozen analysis run, or the latest eligible run."""
    if run_id is None:
        run = latest_analysis_run(storage, session_id)
        if run is None:
            raise ValueError("analysis run unavailable")
        return run
    run = storage.get_run(session_id, run_id)
    if run is None or run.status != "completed" or run.frozen_report() is None:
        raise ValueError("analysis run unavailable")
    return run


def report_for_run(run: RunRecord) -> dict[str, Any]:
    """Return a detached presentation of the frozen report and optional review."""
    frozen = run.frozen_report()
    if run.status != "completed" or frozen is None:
        raise ValueError("analysis run unavailable")
    report = deepcopy(frozen)
    if run.metadata.get("use_demo_cohort") is True:
        markdown = str(frozen.get("markdown_content") or "")
        report.update(use_demo_cohort=True, data_source="synthetic_demo")
        if frozen.get("use_demo_cohort") is not True or not re.search(r"模拟数据|synthetic demo", markdown, re.I):
            # Historical signatures cover the exact original text, excluding the display notice.
            report["frozen_markdown_content"] = markdown
            report["markdown_content"] = f"{_DEMO_NOTICE}\n\n{markdown}"
    if "signoff" not in run.metadata:
        return report
    signoff = run.metadata["signoff"]
    if not isinstance(signoff, dict) or signoff.get("run_id") != run.id or signoff.get("session_id") != run.session_id:
        raise ValueError("signoff identity does not match analysis run")

    review = deepcopy(signoff)
    report["signoff"] = review
    original_markdown = str(report.get("markdown_content") or "")
    separator = "" if original_markdown.endswith("\n") else "\n"
    report["markdown_content"] = (
        f"{original_markdown}{separator}\n"
        "## 已记录人工签署\n\n"
        "> 说明：以上报告正文生成时为未签署版本；以下记录为针对该固定运行结果追加的人工复核，不改写原始报告。\n\n"
        f"- **签署人**：{review.get('signer_name', '')}\n"
        f"- **角色**：{review.get('signer_role', '')}\n"
        f"- **决定**：`{review.get('decision', '')}`\n"
        f"- **签署时间**：{review.get('signed_at', '')}\n"
        f"- **复核意见**：{review.get('review_notes') or '未记录'}\n"
        f"- **签名哈希（SHA-256）**：`{review.get('signature_hash', '')}`\n"
    )
    return report


def _add_with_budget(files: dict[str, bytes], name: str, data: bytes, total: int) -> int:
    new_total = total + len(data)
    if new_total > MAX_DOSSIER_BYTES:
        raise ValueError("dossier exceeds size budget")
    files[name] = data
    return new_total


def _read_artifact(workspace: Path, archive_root: Path, artifact: dict[str, Any]) -> tuple[str, bytes, dict[str, Any]]:
    raw_path = artifact.get("path")
    expected_size = artifact.get("size_bytes")
    expected_hash = artifact.get("sha256")
    if (
        not isinstance(raw_path, str)
        or type(expected_size) is not int
        or expected_size < 0
        or not isinstance(expected_hash, str)
    ):
        raise ValueError("artifact snapshot is incomplete")

    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = workspace / candidate
    try:
        resolved = candidate.resolve(strict=True)
        relative = resolved.relative_to(archive_root)
        resolved.relative_to(workspace)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError("artifact path is missing or unsafe") from exc
    if (
        candidate != resolved
        or not resolved.is_file()
        or re.search(r"[\\:\x00-\x1f]", relative.as_posix())
        or any(part.startswith(".") for part in relative.parts)
        or resolved.suffix.lower() in {".key", ".pem", ".p12", ".pfx"}
    ):
        raise ValueError("artifact path is missing or unsafe")
    try:
        actual_size = resolved.stat().st_size
    except OSError as exc:
        raise ValueError("artifact cannot be read") from exc
    if actual_size != expected_size:
        raise ValueError("artifact size does not match snapshot")
    try:
        if is_core_dump(resolved):
            raise ValueError("Process core dumps cannot be exported")
        with resolved.open("rb") as handle:
            data = handle.read(expected_size + 1)
    except OSError as exc:
        raise ValueError("artifact cannot be read") from exc
    if len(data) != expected_size:
        raise ValueError("artifact size does not match snapshot")
    digest = sha256(data).hexdigest()
    if digest != expected_hash:
        raise ValueError("artifact hash does not match snapshot")
    zip_path = f"artifacts/{relative.as_posix()}"
    included = {"path": zip_path, "size_bytes": len(data), "sha256": digest}
    return zip_path, data, included


def _build_environment_lock(run: RunRecord) -> dict[str, Any]:
    provenance = run.metadata.get("provenance") if isinstance(run.metadata.get("provenance"), dict) else {}
    input_context = run.metadata.get("input_context") if isinstance(run.metadata.get("input_context"), dict) else {}
    raw_project_env = provenance.get("project_env") if isinstance(provenance.get("project_env"), dict) else {}
    environment = provenance.get("environment") if isinstance(provenance.get("environment"), dict) else {}
    contract = input_context.get("contract") if isinstance(input_context.get("contract"), dict) else {}
    project_id = raw_project_env.get("env_id") or input_context.get("project_id") or contract.get("project_id")
    runtime_identity: dict[str, Any] = {}
    for key in ("python", "model", "dependencies", "runtime_code"):
        if key in environment:
            runtime_identity[key] = deepcopy(environment[key])
    image_identity = (
        deepcopy(environment["execution_environments"])
        if isinstance(environment.get("execution_environments"), dict)
        else {}
    )
    project_env_summary: dict[str, Any] = {}
    for eco in ("python", "r"):
        eco_data = raw_project_env.get(eco)
        if isinstance(eco_data, dict):
            project_env_summary[eco] = {
                "packages": deepcopy(eco_data.get("packages")) if isinstance(eco_data.get("packages"), list) else [],
                "requested": deepcopy(eco_data.get("requested")) if isinstance(eco_data.get("requested"), list) else [],
                "ready": eco_data.get("ready") is True,
                "generation": eco_data["generation"] if type(eco_data.get("generation")) is int else 0,
            }
    lock: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run.id,
        "session_id": run.session_id,
        "runtime": runtime_identity,
        "image": image_identity,
        "project_env": project_env_summary,
    }
    if isinstance(project_id, str) and project_id:
        lock["project_id"] = project_id
    return lock


def _public_metadata(value: Any) -> Any:
    """Exclude credential fields nested in frozen metadata and package records."""
    if isinstance(value, dict):
        return {
            key: _public_metadata(item)
            for key, item in value.items()
            if key != "protocol_execution"
            and not re.search(
                r"password|secret|credential|token|api[_-]?key|private[_-]?key|authorization|cookie", key, re.I
            )
        }
    if isinstance(value, list):
        return [_public_metadata(item) for item in value]
    return value


def _protocol_environment(value: Any) -> dict[str, Any]:
    """Keep only version and image identifiers from the execution receipt."""
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in ("python", "r"):
        version = value.get(key)
        if isinstance(version, str) and re.fullmatch(r"[0-9][\w.+-]{0,63}", version):
            result[key] = version
    for field, pattern in (("packages", r"[0-9][\w.+-]{0,63}"), ("images", r"sha256:[a-f0-9]{64}")):
        items = value.get(field)
        if isinstance(items, dict):
            result[field] = {
                name: version
                for name, version in items.items()
                if isinstance(name, str)
                and re.fullmatch(r"[\w.-]{1,100}", name)
                and not re.search("secret|token|key|password|credential|authorization|cookie", name, re.I)
                and isinstance(version, str)
                and re.fullmatch(pattern, version)
            }
    return result


def _protocol_evidence(
    run: RunRecord, workspace: Path, files: dict[str, bytes], total: int, lock: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    protocol_id = run.metadata.get("protocol_id")
    receipt = run.metadata.get("protocol_execution")
    spec = next((item for item in PROTOCOL_CATALOG if item["id"] == protocol_id), None)
    missing: list[str] = []
    evidence: dict[str, Any] = {"status": "incomplete", "missing": missing}
    if spec is not None:
        evidence["protocol_id"] = protocol_id
    if spec is None or not isinstance(receipt, dict):
        missing.append("protocol_execution")
        return evidence, total
    identity = {"run_id": run.id, "session_id": run.session_id, "protocol_id": protocol_id}
    for key, expected in identity.items():
        if key not in receipt:
            missing.append(key)
        elif receipt[key] != expected:
            raise ValueError("protocol execution identity does not match analysis run")
    if missing:
        return evidence, total

    environment = _protocol_environment(receipt.get("environment"))
    lock["protocol_execution"] = environment
    stages = receipt.get("stages")
    scripts = []
    if not isinstance(stages, list):
        stages = []
    if len(stages) != len(spec["stages"]):
        missing.append("stages")
    for index, stage in enumerate(stages, 1):
        if (
            not isinstance(stage, dict)
            or index > len(spec["stages"])
            or stage.get("language") != spec["stages"][index - 1]["language"]
        ):
            missing.append(f"stage_{index}")
            continue
        code = stage.get("code")
        if not isinstance(code, str) or not code.strip() or not stage.get("code_sha256"):
            missing.append(f"stage_{index}")
            continue
        data = code.encode("utf-8")
        digest = sha256(data).hexdigest()
        if digest != stage["code_sha256"]:
            raise ValueError("protocol script hash does not match snapshot")
        language = stage["language"]
        suffix = "py" if language == "python" else "R"
        path = f"scripts/stage_{index:02d}.{suffix}"
        total = _add_with_budget(files, path, data, total)
        ok = stage.get("ok") is True
        scripts.append({"path": path, "language": language, "sha256": digest, "ok": ok})
        if not ok:
            missing.append(f"stage_{index}_success")
    languages = {stage["language"] for stage in scripts}
    required_packages = {"pandas"}
    if protocol_id == "target_chembl_rdkit_screening":
        required_packages.add("rdkit")
    else:
        required_packages.update(("numpy", "matplotlib"))
    if protocol_id == "clinical_survival_cox_km":
        required_packages.add("lifelines")
    if not languages.issubset(environment) or not required_packages.issubset(environment.get("packages", {})):
        missing.append("environment")

    params = receipt.get("parameters")
    if not isinstance(params, dict):
        params = {}
    # Never supply launch defaults or coerce strings when inspecting a frozen receipt.
    parameters = {}
    for field in spec["parameters"]:
        key = field["key"]
        value = params.get(key)
        if field["type"] == "string":
            if (
                not isinstance(value, str)
                or (not value and key != "covariates")
                or value != value.strip()
                or re.search(r"[\x00-\x1f]", value)
            ):
                continue
        elif not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
            continue
        parameters[key] = value
    if len(parameters) != len(spec["parameters"]):
        parameters.clear()
        missing.append("parameters")
    else:
        try:
            validate_parameters(spec, parameters)
        except ValueError:
            evidence["parameter_validation"] = "failed"
            # Replay audits the two consensus thresholds itself. Preserve explicit invalid
            # values so it can distinguish a failed check from absent evidence.
            if protocol_id != "dual_engine_consensus_deg" or parameters["test_level"] == parameters["ref_level"]:
                parameters.clear()
                missing.append("parameters")
    inputs = receipt.get("inputs")
    if not isinstance(inputs, list):
        inputs = []
    selected = {}
    launch_params = run.metadata.get("parameters")
    if spec["modality"] in {"bulk_rna_seq", "single_cell"} and params.get("matrix_path") == params.get("metadata_path"):
        missing.append("distinct_inputs")
    for role in ("matrix_path", "metadata_path"):
        raw = params.get(role)
        if not isinstance(raw, str) or not raw:
            missing.append(role)
            continue
        if isinstance(launch_params, dict) and role in launch_params and launch_params[role] != raw:
            raise ValueError("protocol input does not match selected run input")
        path = Path(raw)
        if (
            path.parent != Path("uploads")
            or raw != path.as_posix()
            or re.search(r"[\\:\x00-\x1f]", raw)
            or path.name.startswith(".")
            or path.suffix.lower() not in (".csv", ".tsv", ".txt")
        ):
            raise ValueError("unsafe protocol input path")
        records = [item for item in inputs if isinstance(item, dict) and item.get("path") == raw]
        if (
            len(records) != 1
            or not records[0].get("sha256")
            or type(records[0].get("size_bytes")) is not int
            or records[0]["size_bytes"] <= 0
        ):
            missing.append(role)
            continue
        record = records[0]
        name = f"inputs/{path.name}"
        if name not in files:
            if total + record["size_bytes"] > MAX_DOSSIER_BYTES:
                raise ValueError("dossier exceeds size budget")
            _, data, _ = _read_artifact(workspace, workspace / "uploads", record)
            total = _add_with_budget(files, name, data, total)
        selected[role] = {"path": name, "sha256": record["sha256"], "size_bytes": record["size_bytes"]}
        parameters[role] = raw
    if not any(name.startswith("artifacts/") and data for name, data in files.items()):
        missing.append("outputs")
    evidence.update(scripts=scripts, inputs=selected, parameters=parameters)
    if not missing:
        evidence["status"] = "complete"
    return evidence, total


def build_run_dossier(run: RunRecord, workspace_dir: str | Path) -> bytes:
    """Build a bounded ZIP from one run's frozen report and verified artifacts."""
    report = report_for_run(run)
    governance = run.metadata.get("governance")
    if not isinstance(governance, dict):
        raise ValueError("analysis run unavailable")
    artifacts = governance.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("artifact snapshot is unavailable")

    if run.id in ("", ".", "..") or Path(run.id).name != run.id:
        raise ValueError("unsafe run identity")
    try:
        workspace = Path(workspace_dir).resolve(strict=True)
        declared_archive_root = workspace / ".artifacts" / run.id
        archive_root = declared_archive_root.resolve()
    except OSError as exc:
        raise ValueError("workspace is unavailable") from exc
    if archive_root != declared_archive_root:
        raise ValueError("artifact archive root is unsafe")
    files: dict[str, bytes] = {}
    included: list[dict[str, Any]] = []
    total = 0
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise ValueError("artifact snapshot is incomplete")
        expected_size = artifact.get("size_bytes")
        if not isinstance(expected_size, int) or expected_size < 0:
            raise ValueError("artifact snapshot is incomplete")
        if total + expected_size > MAX_DOSSIER_BYTES:
            raise ValueError("dossier exceeds size budget")
        name, data, item = _read_artifact(workspace, archive_root, artifact)
        if name in files:
            raise ValueError("duplicate artifact path")
        total = _add_with_budget(files, name, data, total)
        included.append(item)

    lock = _public_metadata(_build_environment_lock(run))
    reproducibility, total = _protocol_evidence(run, workspace, files, total, lock)
    for name, data in files.items():
        if not name.startswith("artifacts/"):
            included.append({"path": name, "size_bytes": len(data), "sha256": sha256(data).hexdigest()})
    env_lock_bytes = json.dumps(lock, indent=2, ensure_ascii=False).encode("utf-8")
    total = _add_with_budget(files, "environment_lock.json", env_lock_bytes, total)
    included.append(
        {
            "path": "environment_lock.json",
            "size_bytes": len(env_lock_bytes),
            "sha256": sha256(env_lock_bytes).hexdigest(),
        }
    )

    markdown = str(report.get("markdown_content") or "")
    report_bytes = markdown.encode("utf-8")
    total = _add_with_budget(files, "REPORT.md", report_bytes, total)
    included.append({"path": "REPORT.md", "size_bytes": len(report_bytes), "sha256": sha256(report_bytes).hexdigest()})

    html_bytes = markdown_to_academic_html(
        title=str(report.get("title") or f"Scientific Investigation Report ({run.session_id})"),
        markdown_content=markdown,
        session_id=run.session_id,
        signoff=report.get("signoff"),
        included_files=included,
    ).encode("utf-8")
    total = _add_with_budget(files, "REPORT.html", html_bytes, total)
    included.append({"path": "REPORT.html", "size_bytes": len(html_bytes), "sha256": sha256(html_bytes).hexdigest()})

    metadata = {
        "dossier_version": "3.0",
        "reproducibility": reproducibility,
        "run_id": run.id,
        "session_id": run.session_id,
        "contract": deepcopy(governance.get("contract")),
        "governance": governance,
        "input_context": deepcopy(run.metadata.get("input_context")),
        "signoff": deepcopy(run.metadata.get("signoff")),
        "files_included": included,
    }
    if type(run.metadata.get("use_demo_cohort")) is bool:
        metadata["use_demo_cohort"] = run.metadata["use_demo_cohort"]
    if run.metadata.get("use_demo_cohort") is True:
        metadata["data_source"] = "synthetic_demo"
    metadata_bytes = json.dumps(_public_metadata(metadata), indent=2, ensure_ascii=False).encode("utf-8")
    total = _add_with_budget(files, "METADATA.json", metadata_bytes, total)
    checksums = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())).encode("utf-8")
    _add_with_budget(files, "CHECKSUMS.sha256", checksums, total)

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(name, data)
    return buffer.getvalue()
