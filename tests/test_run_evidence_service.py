from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest

from services.fusion_api.app import run_evidence
from services.fusion_api.app.main_models import ChatSession, RunRecord
from services.fusion_api.app.storage import SQLiteFusionStorage


def _storage(runs: list[RunRecord]) -> SQLiteFusionStorage:
    storage = SQLiteFusionStorage(":memory:")
    storage.save_session(ChatSession(id="session-a"))
    for run in runs:
        storage.create_run(run)
    return storage


def _report(run_id: str) -> dict:
    return {
        "report_id": f"report-{run_id}",
        "run_id": run_id,
        "session_id": "session-a",
        "title": "Frozen report",
        "abstract": "Frozen abstract",
        "markdown_content": "# Frozen report\n\n状态：未签署\n",
        "signoff": None,
        "generated_at": "2026-01-01T00:00:00+00:00",
    }


def _run(run_id: str, *, status: str = "completed", report: bool = True, started_at: str = "2026-01-01") -> RunRecord:
    metadata = {}
    if report:
        metadata["governance"] = {
            "contract": {"contrast": ["treated", "control"]},
            "artifacts": [],
            "report": _report(run_id),
        }
    return RunRecord(
        id=run_id,
        session_id="session-a",
        status=status,
        started_at=started_at,
        metadata=metadata,
    )


def test_selects_latest_completed_snapshotted_run_and_never_falls_back():
    old = _run("old", started_at="2026-01-01")
    discussion = _run("discussion", report=False, started_at="2026-01-02")
    failed = _run("failed", status="failed", started_at="2026-01-03")
    latest = _run("latest", started_at="2026-01-04")
    swapped = _run("wrong-session", started_at="2026-01-05")
    swapped.metadata["governance"]["report"]["session_id"] = "session-b"
    storage = _storage([old, discussion, failed, latest, swapped])
    assert run_evidence.latest_analysis_run(storage, "session-a", runs=storage.list_runs("session-a")).id == "latest"

    assert run_evidence.latest_analysis_run(storage, "session-a").id == "latest"
    assert run_evidence.select_analysis_run(storage, "session-a", "old").id == "old"
    for run_id in ("missing", "discussion", "failed"):
        with pytest.raises(ValueError, match="unavailable"):
            run_evidence.select_analysis_run(storage, "session-a", run_id)
    assert run_evidence.latest_analysis_run(_storage([]), "session-a") is None
    with pytest.raises(ValueError, match="unavailable"):
        run_evidence.select_analysis_run(_storage([]), "session-a")

    malformed = _run("malformed")
    malformed.metadata["governance"]["report"]["run_id"] = "another-run"
    assert run_evidence.latest_analysis_run(_storage([malformed]), "session-a") is None
    with pytest.raises(ValueError, match="unavailable"):
        run_evidence.select_analysis_run(_storage([malformed]), "session-a", "malformed")


def test_report_for_run_returns_copy_and_appends_run_signoff_without_rewriting_prefix():
    run = _run("signed")
    original = run.metadata["governance"]["report"].copy()
    run.metadata["signoff"] = {
        "run_id": run.id,
        "session_id": run.session_id,
        "signer_name": "Reviewer",
        "signer_role": "PI",
        "decision": "APPROVED_FOR_PUBLICATION",
        "review_notes": "Checked.",
        "signature_hash": "abc123",
        "signed_at": "2026-01-02T00:00:00+00:00",
    }

    rendered = run_evidence.report_for_run(run)

    assert rendered["report_id"] == original["report_id"]
    assert rendered["generated_at"] == original["generated_at"]
    assert rendered["markdown_content"].startswith(original["markdown_content"])
    assert "已记录人工签署" in rendered["markdown_content"]
    assert "生成时为未签署版本" in rendered["markdown_content"]
    assert "abc123" in rendered["markdown_content"]
    assert rendered["signoff"] == run.metadata["signoff"]
    rendered["signoff"]["signer_name"] = "mutated"
    assert run.metadata["signoff"]["signer_name"] == "Reviewer"
    assert run.metadata["governance"]["report"] == original


@pytest.mark.parametrize("operation", ["report", "export"])
def test_mismatched_signoff_identity_fails_closed(tmp_path, operation):
    run = _run("signed")
    run.metadata["signoff"] = {
        "run_id": "another-run",
        "session_id": run.session_id,
        "signer_name": "Reviewer",
    }

    with pytest.raises(ValueError, match="signoff identity does not match analysis run"):
        if operation == "report":
            run_evidence.report_for_run(run)
        else:
            run_evidence.build_run_dossier(run, tmp_path)


def _artifact(workspace: Path, run: RunRecord, relative_name: str, content: bytes) -> dict:
    path = workspace / ".artifacts" / run.id / relative_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return {
        "name": Path(relative_name).name,
        "path": str(path.relative_to(workspace)),
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def test_dossier_includes_only_verified_run_artifacts_and_scripts(tmp_path):
    run = _run("run-a")
    csv_artifact = _artifact(tmp_path, run, "tables/result.csv", b"a,b\n1,2\n")
    script_artifact = _artifact(tmp_path, run, "scripts/reproduce.py", b"print('ok')\n")
    (tmp_path / "unrelated.txt").write_text("secret")
    run.metadata["governance"]["artifacts"] = [csv_artifact, script_artifact]
    run.metadata["input_context"] = {"inputs": [{"name": "counts.csv", "sha256": "input-hash"}]}

    payload = run_evidence.build_run_dossier(run, tmp_path)

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = archive.namelist()
        assert "artifacts/tables/result.csv" in names
        assert "artifacts/scripts/reproduce.py" in names
        assert not any("unrelated" in name for name in names)
        assert archive.read("REPORT.md").decode() == _report(run.id)["markdown_content"]
        report_html = archive.read("REPORT.html")
        assert report_html.startswith(b"<!DOCTYPE html>")
        assert b"Omics Assistant Research Dossier" in report_html
        assert b"Omics Assistant \xc2\xb7 Generated Session" in report_html
        assert b"Biomni Research Dossier" not in report_html
        assert b"BioMesh Next" not in report_html
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["run_id"] == run.id
        assert metadata["contract"] == {"contrast": ["treated", "control"]}
        assert metadata["input_context"] == run.metadata["input_context"]
        assert {item["path"] for item in metadata["files_included"]} >= {
            "artifacts/tables/result.csv",
            "artifacts/scripts/reproduce.py",
        }
        assert "CHECKSUMS.sha256" in names


def test_dossier_rebrands_only_exporter_chrome_and_preserves_frozen_report_language(tmp_path):
    run = _run("run-brand-boundary")
    report = run.metadata["governance"]["report"]
    report["title"] = "Biomni Research Dossier"
    report["markdown_content"] = (
        "# Historical wording\n\nThe frozen record cites Biomni Research Dossier and BioMesh Next exactly.\n"
    )

    payload = run_evidence.build_run_dossier(run, tmp_path)

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        markdown = archive.read("REPORT.md").decode()
        rendered = archive.read("REPORT.html").decode()

    assert "Biomni Research Dossier and BioMesh Next exactly" in markdown
    assert "Biomni Research Dossier and BioMesh Next exactly" in rendered
    assert "<title>Biomni Research Dossier - Omics Assistant Research Dossier</title>" in rendered
    assert "<span>Omics Assistant Research Dossier</span>" in rendered
    assert "<span>Omics Assistant · Generated Session: <code>" in rendered


@pytest.mark.parametrize("failure", ["missing", "tampered", "size", "unsafe"])
def test_dossier_rejects_missing_tampered_or_unsafe_artifacts(tmp_path, failure):
    run = _run("run-a")
    artifact = _artifact(tmp_path, run, "result.txt", b"trusted")
    run.metadata["governance"]["artifacts"] = [artifact]
    path = tmp_path / artifact["path"]
    if failure == "missing":
        path.unlink()
    elif failure == "tampered":
        path.write_bytes(b"changed")
    elif failure == "size":
        artifact["size_bytes"] += 1
    else:
        outside = tmp_path / "outside.txt"
        outside.write_bytes(b"trusted")
        artifact["path"] = "outside.txt"

    with pytest.raises(ValueError):
        run_evidence.build_run_dossier(run, tmp_path)


def test_dossier_rejects_total_size_over_budget(tmp_path, monkeypatch):
    run = _run("run-a")
    artifact = _artifact(tmp_path, run, "large.bin", b"12345")
    run.metadata["governance"]["artifacts"] = [artifact]
    monkeypatch.setattr(run_evidence, "MAX_DOSSIER_BYTES", 4)

    with pytest.raises(ValueError, match="size budget"):
        run_evidence.build_run_dossier(run, tmp_path)


def test_dossier_rejects_symlinked_run_archive_root(tmp_path):
    run = _run("run-a")
    other = tmp_path / ".artifacts" / "other-run"
    other.mkdir(parents=True)
    content = b"trusted"
    (other / "result.txt").write_bytes(content)
    (tmp_path / ".artifacts" / run.id).symlink_to(other, target_is_directory=True)
    run.metadata["governance"]["artifacts"] = [
        {
            "path": f".artifacts/{run.id}/result.txt",
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    ]

    with pytest.raises(ValueError, match="archive root is unsafe"):
        run_evidence.build_run_dossier(run, tmp_path)
