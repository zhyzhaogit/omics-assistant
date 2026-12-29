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

from omics_assistant.agent.execution_receipts import verified_execution_success
from omics_assistant.report import markdown_to_academic_html
from services.fusion_api.app.artifact_policy import is_core_dump
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters
from services.fusion_api.app.runtime_provenance import _normalize_environment, _normalize_project_env

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import EventRecord, RunRecord, StoredFile
    from services.fusion_api.app.storage import FusionStorage

MAX_DOSSIER_BYTES = 100 * 1024 * 1024
_KM_TABLES = ("km_risk.csv", "km_median_survival.csv")
_KM_PARAMETERS = {"group": "group", "time": "time_months", "event": "event", "id": "patient"}
_ACTION_ID = re.compile(r"[\w.-]{1,128}")
_DEMO_NOTICE = "> **数据来源：模拟数据（Synthetic demo）**。仅供演示。"
_EXECUTOR_LABELS = {
    "python": r"Python \d+\.\d+\.[\w.+-]+",
    "r": r"/(?:[\w.-]+/)*Rscript",
    "bash": r"/(?:[\w.-]+/)*bash",
}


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


def _offline_verification_scope(run: RunRecord) -> str | None:
    """Name the applicable check. Only exporting and replaying the ZIP can verify it."""
    protocol_id = run.metadata.get("protocol_id")
    if protocol_id:
        receipt = run.metadata.get("protocol_execution")
        scopes = {
            "clinical_survival_cox_km": "clinical_survival_cox_km/cohort_baseline_summary.csv",
            "dual_engine_consensus_deg": "dual_engine_consensus_deg/consensus_metrics.json",
        }
        scope = scopes.get(protocol_id)
    else:
        receipt = run.metadata["governance"].get("chat_execution")
        scope = "kaplan_meier/v1"
    if not isinstance(receipt, dict) or receipt.get("session_id") != run.session_id or receipt.get("run_id") != run.id:
        return None
    if protocol_id:
        return scope if receipt.get("protocol_id") == protocol_id else None
    return scope if receipt.get("method") == scope else None


def report_for_run(run: RunRecord) -> dict[str, Any]:
    """Return a detached presentation of the frozen report and optional review."""
    frozen = run.frozen_report()
    if run.status != "completed" or frozen is None:
        raise ValueError("analysis run unavailable")
    report = deepcopy(frozen)
    report["offline_verification_scope"] = _offline_verification_scope(run)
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


def _environment_fields(provenance: dict) -> dict:
    """Project only public runtime identities and package records, never raw trace metadata."""
    runtime = _normalize_environment(provenance.get("environment")) or {}
    project = _normalize_project_env(provenance.get("project_env")) or {}
    for eco in ("python", "r"):
        if eco in project:
            # Only package constraints are public. Exclude URLs, paths and installer arguments.
            project[eco]["requested"] = [
                spec for spec in project[eco]["requested"] if re.fullmatch(r"[\w][\w.*+!<>=~,\[\]-]*", spec)
            ]
    fields = {
        "image": runtime.pop("execution_environments", {}),
        "runtime": runtime,
        "project_env": {eco: project[eco] for eco in ("python", "r") if eco in project},
    }
    if "env_id" in project:
        fields["project_id"] = project["env_id"]
    return fields


def _build_environment_lock(run: RunRecord) -> dict[str, Any]:
    provenance = run.metadata.get("provenance") if isinstance(run.metadata.get("provenance"), dict) else {}
    if provenance.get("run_id") not in (None, run.id) or provenance.get("session_id") not in (None, run.session_id):
        raise ValueError("environment identity does not match analysis run")
    input_context = run.metadata.get("input_context") if isinstance(run.metadata.get("input_context"), dict) else {}
    contract = input_context.get("contract") if isinstance(input_context.get("contract"), dict) else {}
    lock: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run.id,
        "session_id": run.session_id,
        **_environment_fields(provenance),
    }
    project_id = input_context.get("project_id") or contract.get("project_id")
    if isinstance(project_id, str) and project_id:
        lock.setdefault("project_id", project_id)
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


def _references(records: list[dict]) -> list[dict]:
    return [{key: record.get(key) for key in ("id", "path", "size_bytes", "sha256")} for record in records]


def _chat_skill_record(skill: dict) -> dict:
    fields = ("id", "delivery", "tool_call_id", "content_sha256", "delivered_sha256", "truncated")
    record = {key: skill[key] for key in fields if key in skill}
    if skill["id"].startswith("custom:"):
        return record
    for key in ("document_path", "document_sha256", "resource_path", "resource_sha256", "source_status"):
        if key in skill:
            record[key] = skill[key]
    if skill.get("source_status") == "known":
        for section, keys in (("source", ("version", "author", "origin")), ("license", ("status", "declaration"))):
            values = skill.get(section, {})
            if isinstance(values, dict):
                selected = {key: values[key] for key in keys if isinstance(values.get(key), str)}
                if selected:
                    record[section] = selected
    return record


def _chat_provenance(run: RunRecord, events: list[EventRecord]) -> dict[str, list[dict]]:
    snapshots = []
    for event in events:
        meta = event.metadata
        if (
            event.type != "trace"
            or meta.get("phase") != "runtime_provenance"
            or event.session_id != run.session_id
            or event.run_id != run.id
            or meta.get("unverified_run_id")
            or any(
                source.get("run_id") not in (None, run.id) or source.get("session_id") not in (None, run.session_id)
                for source in (event.payload, meta)
            )
        ):
            continue
        snapshot = meta.get("provenance")
        if not isinstance(snapshot, dict) or meta.get("provenance_status") == "not_reported":
            snapshot = {}
        elif snapshot.get("run_id") != run.id or snapshot.get("session_id") not in (None, run.session_id):
            continue
        snapshots.append((event.sequence, meta.get("resumed") is True, snapshot))

    # The write-once snapshot normally duplicates the first valid trace.
    first = run.metadata.get("provenance")
    if (
        isinstance(first, dict)
        and first.get("run_id") == run.id
        and first.get("session_id") in (None, run.session_id)
        and not any(snapshot == first for _, _, snapshot in snapshots)
    ):
        snapshots.insert(0, (None, False, first))

    evidence = {"skills": [], "omitted": [], "searches": [], "environment_stages": []}
    ecosystems = set()
    for sequence, resumed, snapshot in snapshots:
        stage = _environment_fields(snapshot)
        project = stage["project_env"]
        ecosystems.update(project)
        missing = [] if any(stage["runtime"].values()) else ["runtime"]
        for eco in sorted(ecosystems):
            if "generation" not in project.get(eco, {}):
                missing.append(f"project_env.{eco}.generation")
        stage.update(sequence=sequence, resumed=resumed, missing=missing)
        evidence["environment_stages"].append(stage)
        retrieval = snapshot.get("retrieval", {})
        for field in ("skills", "omitted"):
            for skill in retrieval.get(field, []):
                record = _chat_skill_record(skill)
                if record not in evidence[field]:
                    evidence[field].append(record)
        for search in retrieval.get("searches", []):
            match = {"tool_call_id": search.get("tool_call_id"), "ids": search["ids"]}
            if match not in evidence["searches"]:
                evidence["searches"].append(match)
    return evidence


def _chat_missing(receipt: dict) -> set[str]:
    """Recheck frozen evidence at export, even if the recorded missing list is empty."""
    missing = set()
    for role in ("inputs", "outputs"):
        records = receipt[role]
        if not records or any(not isinstance(item.get("id"), str) or not item["id"].strip() for item in records):
            missing.add(role)
    if not any(item["size_bytes"] for item in receipt["outputs"]):
        missing.add("outputs")
    if receipt.get("method") == "kaplan_meier/v1":
        if receipt.get("parameters") != _KM_PARAMETERS:
            missing.add("parameters")
        inputs = receipt["inputs"]
        if len(inputs) != 1 or inputs[0]["path"] != "uploads/cohort.csv" or not inputs[0]["size_bytes"]:
            missing.add("cohort.csv")
        for name in _KM_TABLES:
            matches = [item for item in receipt["outputs"] if Path(item["path"]).name == name]
            if len(matches) != 1 or not matches[0]["size_bytes"]:
                missing.add(name)
    if "environment_stages" in receipt:
        stages = receipt["environment_stages"]
        if (
            not isinstance(stages, list)
            or not stages
            or any(
                not isinstance(stage, dict) or stage.get("missing") != [] or not stage.get("runtime")
                for stage in stages
            )
        ):
            missing.add("environment_stages")
    calls = receipt.get("calls")
    if not isinstance(calls, list) or not calls or not all(isinstance(call, dict) for call in calls):
        missing.add("successful_execution")
        return missing
    seen = set()
    for call in calls:
        action = call.get("action_id")
        if (
            not isinstance(action, str)
            or not _ACTION_ID.fullmatch(action)
            or action in seen
            or call.get("unverified_run_id")
        ):
            missing.add("execution_identity")
        else:
            seen.add(action)
        if not isinstance(call.get("language"), str) or call["language"] not in _EXECUTOR_LABELS:
            missing.add("language")
        if not isinstance(call.get("environment"), str) or not call["environment"].strip():
            missing.add("environment")
        if not isinstance(call.get("code_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", call["code_sha256"]):
            missing.add("code_sha256")
        if type(call.get("ok")) is not bool:
            missing.add("successful_execution")
    if calls[-1].get("ok") is not True:
        missing.add("successful_execution")
    return missing


def chat_execution_receipt(
    run: RunRecord, events: list[EventRecord], inputs: list[StoredFile], artifacts: list[StoredFile]
) -> dict[str, Any]:
    """Bind run-level evidence. An execution does not establish which files it read or wrote."""
    missing = set()
    calls: dict[str, dict] = {}
    for event in events:
        if event.type not in ("execution_started", "execution_completed"):
            continue
        meta = event.metadata
        action = meta.get("action_id")
        if (
            event.session_id != run.session_id
            or event.run_id != run.id
            or event.payload.get("session_id") not in (None, run.session_id)
            or event.payload.get("run_id") not in (None, run.id)
            or meta.get("session_id") not in (None, run.session_id)
            or meta.get("run_id") != run.id
            or meta.get("unverified_run_id")
            or not isinstance(action, str)
            or not _ACTION_ID.fullmatch(action)
        ):
            missing.add("execution_identity")
            continue
        if event.type == "execution_started":
            code = event.payload.get("content")
            if action in calls or not isinstance(code, str) or not code.strip():
                missing.add("execution_started")
                continue
            digest = sha256(code.encode()).hexdigest()
            if digest != meta.get("code_sha256"):
                missing.add("code_sha256")
            language = meta.get("language")
            environment = meta.get("environment")
            if not isinstance(language, str) or language not in _EXECUTOR_LABELS:
                missing.add("language")
                continue
            if not isinstance(environment, str) or not re.fullmatch(_EXECUTOR_LABELS[language], environment):
                missing.add("environment")
                environment = None
            calls[action] = {
                "action_id": action,
                "language": language,
                "environment": environment,
                "code_sha256": digest,
            }
            continue
        call = calls.get(action)
        if not call or "ok" in call or any(meta.get(k) != call[k] for k in ("language", "code_sha256", "environment")):
            missing.add("execution_completed")
            continue
        call["ok"] = verified_execution_success(meta, run.id)
    receipt = {
        "session_id": run.session_id,
        "run_id": run.id,
        "inputs": _references([item.to_dict() for item in inputs]),
        "outputs": _references([item.to_dict() for item in artifacts]),
        "calls": list(calls.values()),
        **_chat_provenance(run, events),
    }
    # The table contract selects a verifier. It makes no claim about the implementation used.
    if any(Path(item.path).name in _KM_TABLES for item in artifacts):
        receipt["method"] = "kaplan_meier/v1"
        receipt["parameters"] = _KM_PARAMETERS.copy()
    receipt["missing"] = sorted(missing | _chat_missing(receipt))
    return receipt


def _chat_evidence(
    run: RunRecord, workspace: Path, files: dict[str, bytes], total: int, lock: dict
) -> tuple[dict, int]:
    governance = run.metadata["governance"]
    receipt = governance["chat_execution"]
    if (
        not isinstance(receipt, dict)
        or not run.id.strip()
        or not run.session_id.strip()
        or receipt.get("run_id") != run.id
        or receipt.get("session_id") != run.session_id
    ):
        raise ValueError("chat execution identity does not match analysis run")
    inputs = run.metadata["input_context"]["inputs"]
    if receipt.get("inputs") != _references(inputs) or receipt.get("outputs") != _references(governance["artifacts"]):
        raise ValueError("chat execution file references disagree with snapshot")
    calls = receipt.get("calls")
    lock["chat_execution"] = [
        {"action_id": call.get("action_id"), "environment": call.get("environment")}
        for call in (calls if isinstance(calls, list) else [])
        if isinstance(call, dict)
    ]
    if "environment_stages" in receipt:
        lock["environment_stages"] = _public_metadata(receipt["environment_stages"])
    recorded = receipt.get("missing")
    if not isinstance(recorded, list) or not all(isinstance(item, str) for item in recorded):
        recorded = ["chat_execution"]
    missing = sorted(set(recorded) | _chat_missing(receipt))
    supported = receipt.get("method") == "kaplan_meier/v1"
    if supported and "cohort.csv" not in missing and "inputs" not in missing:
        if total + inputs[0]["size_bytes"] > MAX_DOSSIER_BYTES:
            raise ValueError("dossier exceeds size budget")
        if not (workspace / "uploads/cohort.csv").exists():
            missing.append("cohort.csv")
        else:
            _, data, _ = _read_artifact(workspace, workspace / "uploads", inputs[0])
            total = _add_with_budget(files, "inputs/cohort.csv", data, total)
    evidence = {"source": "chat", "status": "incomplete" if missing else "complete", "missing": missing}
    if supported:
        evidence["replay_status"] = "incomplete" if missing else "ready"
        evidence["replay_scope"] = receipt["method"]
    else:
        evidence["replay_status"] = "unsupported"
        evidence["replay_missing"] = ["verifier", "input_files"]
        if not receipt.get("parameters"):
            evidence["replay_missing"].append("parameters")
    return evidence, total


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
    launch_params = run.metadata.get("parameters")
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
        if isinstance(launch_params, dict) and key in launch_params and launch_params[key] != value:
            raise ValueError("protocol execution does not match selected run parameter")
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
    if not run.metadata.get("protocol_id") and "chat_execution" in governance:
        reproducibility, total = _chat_evidence(run, workspace, files, total, lock)
    else:
        reproducibility, total = _protocol_evidence(run, workspace, files, total, lock)
        if run.metadata.get("protocol_id"):
            reproducibility["source"] = "protocol"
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
