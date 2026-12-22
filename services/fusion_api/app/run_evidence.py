"""Read and export immutable, run-scoped analysis evidence."""

from __future__ import annotations

import json
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from zipfile import ZIP_DEFLATED, ZipFile

from biomni.report import markdown_to_academic_html

from services.fusion_api.app.artifact_policy import is_core_dump

if TYPE_CHECKING:
    from services.fusion_api.app.main_models import RunRecord
    from services.fusion_api.app.storage import FusionStorage

MAX_DOSSIER_BYTES = 100 * 1024 * 1024
_DOSSIER_SHELL_BRAND_REPLACEMENTS = (
    (" - Biomni Research Dossier</title>", " - Omics Assistant Research Dossier</title>"),
    ("<span>Biomni Research Dossier</span>", "<span>Omics Assistant Research Dossier</span>"),
    (
        "<span>BioMesh Next · Generated Session: <code>",
        "<span>Omics Assistant · Generated Session: <code>",
    ),
)


def _brand_dossier_shell(rendered_html: str) -> str:
    """Rebrand exporter chrome while leaving frozen report content untouched."""
    for retired_label, current_label in _DOSSIER_SHELL_BRAND_REPLACEMENTS:
        rendered_html = rendered_html.replace(retired_label, current_label, 1)
    return rendered_html


def _frozen_report(run: RunRecord) -> dict[str, Any] | None:
    governance = run.metadata.get("governance")
    if not isinstance(governance, dict):
        return None
    report = governance.get("report")
    if not isinstance(report, dict):
        return None
    if report.get("run_id") != run.id or report.get("session_id") != run.session_id:
        return None
    return report


def latest_analysis_run(storage: FusionStorage, session_id: str) -> RunRecord | None:
    """Return the newest completed run that published a frozen report."""
    candidates = [
        run for run in storage.list_runs(session_id) if run.status == "completed" and _frozen_report(run) is not None
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda run: (run.started_at, run.id))


def select_analysis_run(storage: FusionStorage, session_id: str, run_id: str | None = None) -> RunRecord:
    """Select an explicit frozen analysis run, or the latest eligible run."""
    if run_id is None:
        run = latest_analysis_run(storage, session_id)
        if run is None:
            raise ValueError("analysis run unavailable")
        return run
    run = storage.get_run(session_id, run_id)
    if run is None or run.status != "completed" or _frozen_report(run) is None:
        raise ValueError("analysis run unavailable")
    return run


def report_for_run(run: RunRecord) -> dict[str, Any]:
    """Return a detached presentation of the frozen report and optional review."""
    frozen = _frozen_report(run)
    if run.status != "completed" or frozen is None:
        raise ValueError("analysis run unavailable")
    report = deepcopy(frozen)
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
        or not isinstance(expected_size, int)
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
    if candidate.is_symlink() or not resolved.is_file():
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


def build_run_dossier(run: RunRecord, workspace_dir: str | Path) -> bytes:
    """Build a bounded ZIP from one run's frozen report and verified artifacts."""
    report = report_for_run(run)
    governance = run.metadata.get("governance")
    if not isinstance(governance, dict):
        raise ValueError("analysis run unavailable")
    artifacts = governance.get("artifacts")
    if not isinstance(artifacts, list):
        raise ValueError("artifact snapshot is unavailable")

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

    env_lock_bytes = json.dumps(_build_environment_lock(run), indent=2, ensure_ascii=False).encode("utf-8")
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

    html_bytes = _brand_dossier_shell(
        markdown_to_academic_html(
            title=str(report.get("title") or f"Scientific Investigation Report ({run.session_id})"),
            markdown_content=markdown,
            session_id=run.session_id,
            signoff=report.get("signoff"),
            included_files=included,
        )
    ).encode("utf-8")
    total = _add_with_budget(files, "REPORT.html", html_bytes, total)
    included.append({"path": "REPORT.html", "size_bytes": len(html_bytes), "sha256": sha256(html_bytes).hexdigest()})

    metadata = {
        "dossier_version": "2.0",
        "run_id": run.id,
        "session_id": run.session_id,
        "contract": deepcopy(governance.get("contract")),
        "governance": deepcopy(governance),
        "input_context": deepcopy(run.metadata.get("input_context")),
        "signoff": deepcopy(run.metadata.get("signoff")),
        "files_included": included,
    }
    metadata_bytes = json.dumps(metadata, indent=2, ensure_ascii=False).encode("utf-8")
    total = _add_with_budget(files, "METADATA.json", metadata_bytes, total)
    checksums = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())).encode("utf-8")
    _add_with_budget(files, "CHECKSUMS.sha256", checksums, total)

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(name, data)
    return buffer.getvalue()
