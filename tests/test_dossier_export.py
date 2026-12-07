"""Unit and integration tests for Research Dossier ZIP Export."""

import hashlib
import io
import json
import zipfile
from pathlib import Path

from biomni.report import (
    ResearchDossierExporter,
    ScientificReportGenerator,
    ScientistSignoff,
    markdown_to_academic_html,
)
from fastapi.testclient import TestClient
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


def test_research_dossier_exporter_build_zip(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    # Create mock result files
    (workspace / "consensus_de_results.csv").write_text("gene,log2FoldChange,padj\nCRISP3,4.82,0.001\n")
    (workspace / "sample_qc.csv").write_text("sample,total_reads,aligned\ns1,20000000,19500000\n")
    (workspace / "unrelated.tmp").write_text("should be ignored")

    generator = ScientificReportGenerator()
    signoff = ScientistSignoff(
        session_id="sess-zip-test",
        signer_name="Prof. John Smith",
        decision="APPROVED_FOR_PUBLICATION",
    )
    report = generator.generate(
        session_id="sess-zip-test",
        contract={"primary_question": "Airway smooth muscle response to dexamethasone"},
        signoff=signoff,
    )

    exporter = ResearchDossierExporter()
    zip_bytes = exporter.build_dossier_zip(
        session_id="sess-zip-test",
        workspace_dir=workspace,
        report=report,
        storage_metadata={
            "signoff": signoff,
            "contract": {"primary_question": "Airway smooth muscle response to dexamethasone"},
        },
    )

    assert isinstance(zip_bytes, bytes)
    assert len(zip_bytes) > 0

    # Unpack and verify zip contents
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        namelist = zf.namelist()
        assert "REPORT.html" in namelist
        assert "REPORT.md" in namelist
        assert "METADATA.json" in namelist
        assert "CHECKSUMS_SHA256.txt" in namelist
        assert "data/consensus_de_results.csv" in namelist
        assert "data/sample_qc.csv" in namelist
        assert "data/unrelated.tmp" not in namelist

        # Verify metadata
        meta = json.loads(zf.read("METADATA.json").decode("utf-8"))
        assert meta["session_id"] == "sess-zip-test"
        assert meta["signoff"]["signer_name"] == "Prof. John Smith"

        # Verify sha256 checksums
        checksum_text = zf.read("CHECKSUMS_SHA256.txt").decode("utf-8")
        lines = [l.strip() for l in checksum_text.strip().splitlines() if l.strip()]
        assert len(lines) >= 5

        for line in lines:
            parts = line.split("  ", 1)
            assert len(parts) == 2, f"Invalid checksum line: {line}"
            expected_sha, file_path = parts
            file_data = zf.read(file_path)
            actual_sha = hashlib.sha256(file_data).hexdigest()
            assert actual_sha == expected_sha, f"Hash mismatch for {file_path}"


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
    assert f"omics_assistant_research_dossier_{session_id}_{run_id}.zip" in export_resp.headers.get("content-disposition", "")

    # Check zip validity
    with zipfile.ZipFile(io.BytesIO(export_resp.content), "r") as zf:
        assert "REPORT.html" in zf.namelist()
        assert "CHECKSUMS.sha256" in zf.namelist()
        metadata = json.loads(zf.read("METADATA.json"))
        assert metadata["run_id"] == run_id

    # 404 for unknown session
    resp_404 = client.get("/api/v1/sessions/unknown-session-12345/export-dossier")
    assert resp_404.status_code == 404


def test_research_dossier_exporter_bundles_wetlab_validation_assets(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    # Create mock refseq json
    (workspace / "verified_refseq_mrna.json").write_text(json.dumps({
        "CRISPLD2": {"accession": "NM_031476.4", "definition": "CRISPLD2 mRNA transcript"},
        "DUSP1": {"accession": "NM_004417.4", "definition": "DUSP1 mRNA transcript"},
    }))
    (workspace / "consensus_de_results.csv").write_text("gene,log2FoldChange,padj\nCRISPLD2,2.62,1e-20\n")

    generator = ScientificReportGenerator()
    signoff = ScientistSignoff(
        session_id="sess-wetlab-test",
        signer_name="Prof. John Smith",
        decision="APPROVED_FOR_PUBLICATION",
    )
    report = generator.generate(
        session_id="sess-wetlab-test",
        contract={"primary_question": "Dexamethasone airway smooth muscle validation"},
        signoff=signoff,
    )
    validation_primers = {
        "status": "READY",
        "targets": [
            {
                "gene": "CRISPLD2",
                "refseq_accession": "NM_031476.4",
                "role": "Recorded session target",
                "regulation": "up",
                "forward_primer": {"name": "CRISPLD2-qF", "sequence": "CAAGATCGGTTGTGCTGTGA", "length": 20},
                "reverse_primer": {"name": "CRISPLD2-qR", "sequence": "CTCCCAAACTTCTCCCCAGA", "length": 20},
                "amplicon_size": 114,
                "exon_junction_spanning": True,
            }
        ],
    }

    exporter = ResearchDossierExporter()
    zip_bytes = exporter.build_dossier_zip(
        session_id="sess-wetlab-test",
        workspace_dir=workspace,
        report=report,
        storage_metadata={
            "signoff": signoff,
            "contract": {"primary_question": "Dexamethasone airway smooth muscle validation"},
            "validation_primers": validation_primers,
        },
    )

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        namelist = zf.namelist()
        assert "data/WETLAB_QPCR_PRIMERS.csv" in namelist
        assert "data/WETLAB_QPCR_SOP.md" in namelist
        assert "data/verified_refseq_mrna.json" in namelist

        primers_content = zf.read("data/WETLAB_QPCR_PRIMERS.csv").decode("utf-8")
        assert "CRISPLD2,Forward" in primers_content
        assert "CAAGATCGGTTGTGCTGTGA" in primers_content
        assert "DUSP1,Forward" not in primers_content
        assert "GAPDH,Forward" not in primers_content
        assert "25nmol,DESALT" in primers_content

        sop_content = zf.read("data/WETLAB_QPCR_SOP.md").decode("utf-8")
        assert "RT-qPCR 分子验证标准操作规程" in sop_content
        assert "SYBR Green qPCR Master Mix" in sop_content
        assert "20.0 μL" in sop_content

        # Verify checksums include both files
        checksums = zf.read("CHECKSUMS_SHA256.txt").decode("utf-8")
        assert "data/WETLAB_QPCR_PRIMERS.csv" in checksums
        assert "data/WETLAB_QPCR_SOP.md" in checksums
