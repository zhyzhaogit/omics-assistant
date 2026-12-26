"""Unit and integration tests for Research Dossier ZIP Export."""

import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from omics_assistant.report import (
    ScientificReportGenerator,
    ScientistSignoff,
    markdown_to_academic_html,
)
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord


def test_markdown_to_academic_html():
    markdown = """# Test Title
> Protocol Header

## 1. Introduction
This is a test paragraph with `inline code` and **bold text**.

| Gene | log2FC | p_adj |
| :--- | :--- | :--- |
| CRISP3 | 4.82 | 1.2e-5 |
| ARG1 | -3.15 | 4.5e-4 |
"""
    signoff = ScientistSignoff(
        session_id="sess-01",
        signer_name="Dr. Jane Doe",
        signer_role="Principal Investigator",
        decision="APPROVED_FOR_PUBLICATION",
        review_notes="Validated according to guidelines.",
        signature_hash="abcd1234ef5678" * 4,
    )
    included_files = [
        {
            "path": "data/consensus_de_results.csv",
            "size_str": "1.2 KB",
            "sha256": "1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
            "description": "Consensus table",
        }
    ]

    html_out = markdown_to_academic_html(
        title="Test Report",
        markdown_content=markdown,
        session_id="sess-01",
        signoff=signoff,
        included_files=included_files,
    )

    assert "<!DOCTYPE html>" in html_out
    assert "Test Report" in html_out
    assert "Dr. Jane Doe" in html_out
    assert "APPROVED_FOR_PUBLICATION" in html_out
    assert "academic-table" in html_out
    assert "CRISP3" in html_out
    assert "data/consensus_de_results.csv" in html_out
    assert "@media print" in html_out
    assert "window.print()" in html_out


def test_export_dossier_api_endpoint(tmp_path: Path):
    class DummyRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-rep", "workspace_path": workspace_path}

    app = create_app(
        runtime_client_factory=lambda: DummyRuntimeClient(),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app)
    storage = app.state.storage

    session_id = "sess-api-export-test"
    resp = client.post("/api/v1/sessions", json={"session_id": session_id, "title": "Export Test"})
    assert resp.status_code == 200

    run_id = "run-api-export-test"
    contract = {
        "session_id": session_id,
        "primary_question": "Dexamethasone anti-inflammatory pathway verification",
    }
    report = ScientificReportGenerator().generate(session_id=session_id, contract=contract).to_dict()
    report["run_id"] = run_id
    storage.create_run(RunRecord(id=run_id, session_id=session_id))
    storage.save_run_snapshot(
        session_id,
        run_id,
        key="governance",
        snapshot={
            "contract": contract,
            "manifest": None,
            "validation_results": [],
            "claims": [],
            "evidences": [],
            "research_brief": None,
            "critic_review": None,
            "consensus_metrics": {},
            "artifacts": [],
            "report": report,
        },
    )
    storage.complete_run(session_id, run_id, status="completed")

    # Call /api/v1/sessions/{session_id}/export-dossier
    export_resp = client.get(f"/api/v1/sessions/{session_id}/export-dossier?run_id={run_id}")
    assert export_resp.status_code == 200
    assert export_resp.headers["content-type"] == "application/zip"
    assert f"omics_assistant_research_dossier_{session_id}_{run_id}.zip" in export_resp.headers.get(
        "content-disposition", ""
    )

    # Check zip validity
    with zipfile.ZipFile(io.BytesIO(export_resp.content), "r") as zf:
        assert "REPORT.html" in zf.namelist()
        assert "CHECKSUMS.sha256" in zf.namelist()
        metadata = json.loads(zf.read("METADATA.json"))
        assert metadata["run_id"] == run_id
        assert metadata["reproducibility"] == {"status": "incomplete", "missing": ["protocol_execution"]}

    # 404 for unknown session
    resp_404 = client.get("/api/v1/sessions/unknown-session-12345/export-dossier")
    assert resp_404.status_code == 404


def test_historical_signoff_has_neutral_missing_fields():
    for record in ({"signer_name": "Reviewer"}, {"signer_name": "Reviewer", "signer_role": " ", "decision": None}):
        rendered = markdown_to_academic_html("Title", "Body", "study", signoff=record)
        assert "Reviewer" in rendered
        assert "(未记录 / Not recorded)" in rendered
        assert '<span class="decision-tag">未记录 / Not recorded</span>' in rendered
        assert "Principal Investigator" not in rendered
        assert "APPROVED_FOR_PUBLICATION" not in rendered
