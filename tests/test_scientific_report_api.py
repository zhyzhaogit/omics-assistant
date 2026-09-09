"""Integration tests for Scientific Report API and Scientist Sign-off."""

from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app
from services.fusion_api.app.storage import MemoryFusionStorage


class DummyRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-rep", "workspace_path": workspace_path}


def _create_test_client():
    app = create_app(runtime_client_factory=lambda: DummyRuntimeClient())
    return TestClient(app), app.state.storage


def test_scientific_report_api_unsigned_and_signoff():
    client, storage = _create_test_client()

    # 1. Create session
    resp = client.post("/chat/sessions", json={"session_id": "sess-report-test", "title": "Bulk RNA Study"})
    assert resp.status_code == 200

    # Save mock research contract and manifest
    storage.save_research_contract("sess-report-test", {
        "session_id": "sess-report-test",
        "primary_question": "Differential expression in macrophage activation",
        "modality": "bulk_rna_seq",
        "comparison": "lps_treated_vs_control",
        "inference_level": "observational_association",
    })
    storage.save_dataset_manifest("sess-report-test", {
        "dataset_id": "ds-test-01",
        "session_id": "sess-report-test",
        "sample_count": 6,
        "feature_count": 100,
        "validation_status": "PASSED",
        "groups": {"control": 3, "treated": 3},
    })
    storage.save_validation_results("sess-report-test", [
        {
            "gate_type": "statistical",
            "check_name": "biological_replication",
            "passed": True,
            "severity": "INFO",
            "message": "Replication verified.",
        }
    ])

    # 2. GET scientific-report before signoff
    report_resp = client.get("/chat/sessions/sess-report-test/scientific-report")
    assert report_resp.status_code == 200
    report_data = report_resp.json()["report"]
    assert "macrophage activation" in report_data["title"]
    assert "待科学家同行签署" in report_data["markdown_content"]
    assert report_data["signoff"] is None

    # Check projection has signoff: None
    proj_resp = client.get("/chat/sessions/sess-report-test/projection")
    assert proj_resp.status_code == 200
    assert proj_resp.json()["governance"]["signoff"] is None

    # 3. POST signoff
    signoff_payload = {
        "signer_name": "Dr. Sarah Connor",
        "signer_role": "Lead Bioinformatician",
        "decision": "APPROVED_FOR_PUBLICATION",
        "review_notes": "Dual-engine consensus verified; methodology adheres to SEQC standards.",
    }
    signoff_resp = client.post("/chat/sessions/sess-report-test/signoff", json=signoff_payload)
    assert signoff_resp.status_code == 200
    signoff_data = signoff_resp.json()["signoff"]
    assert signoff_data["signer_name"] == "Dr. Sarah Connor"
    assert signoff_data["decision"] == "APPROVED_FOR_PUBLICATION"
    assert len(signoff_data["signature_hash"]) == 64

    # 4. GET scientific-report after signoff
    report_resp2 = client.get("/chat/sessions/sess-report-test/scientific-report")
    assert report_resp2.status_code == 200
    report_data2 = report_resp2.json()["report"]
    assert report_data2["signoff"] is not None
    assert report_data2["signoff"]["signer_name"] == "Dr. Sarah Connor"
    assert "已由科学家正式签署归档" in report_data2["markdown_content"]
    assert signoff_data["signature_hash"] in report_data2["markdown_content"]

    # 5. GET projection after signoff
    proj_resp2 = client.get("/chat/sessions/sess-report-test/projection")
    assert proj_resp2.status_code == 200
    assert proj_resp2.json()["governance"]["signoff"]["signer_name"] == "Dr. Sarah Connor"
    assert proj_resp2.json()["governance"]["signoff"]["signature_hash"] == signoff_data["signature_hash"]


def test_scientific_report_api_404():
    client, _ = _create_test_client()
    resp = client.get("/chat/sessions/non-existent-session/scientific-report")
    assert resp.status_code == 404

    resp2 = client.post("/chat/sessions/non-existent-session/signoff", json={
        "signer_name": "Dr. Smith",
    })
    assert resp2.status_code == 404
