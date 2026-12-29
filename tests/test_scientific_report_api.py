"""Integration tests for Scientific Report API and Scientist Sign-off."""

from fastapi.testclient import TestClient

from omics_assistant.report import ScientificReportGenerator
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, RunRecord


class DummyRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-rep", "workspace_path": workspace_path}


def _create_test_client():
    app = create_app(runtime_client_factory=lambda: DummyRuntimeClient())
    return TestClient(app), app.state.storage


def _publish_report_snapshot(storage, session_id, run_id, *, contract, manifest, validation_results):
    report = (
        ScientificReportGenerator()
        .generate(
            session_id=session_id,
            contract=contract,
            manifest=manifest,
            validation_results=validation_results,
        )
        .to_dict()
    )
    report["run_id"] = run_id
    storage.create_run(RunRecord(id=run_id, session_id=session_id))
    storage.save_run_snapshot(
        session_id,
        run_id,
        key="governance",
        snapshot={
            "contract": contract,
            "manifest": manifest,
            "validation_results": validation_results,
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
    return report


def test_scientific_report_api_unsigned_and_signoff():
    client, storage = _create_test_client()

    # 1. Create session
    resp = client.post("/api/v1/sessions", json={"session_id": "sess-report-test", "title": "Bulk RNA Study"})
    assert resp.status_code == 200

    # Save mock research contract and manifest
    contract = {
        "session_id": "sess-report-test",
        "primary_question": "Differential expression in macrophage activation",
        "modality": "bulk_rna_seq",
        "comparison": "lps_treated_vs_control",
        "inference_level": "observational_association",
    }
    manifest = {
        "dataset_id": "ds-test-01",
        "session_id": "sess-report-test",
        "sample_count": 6,
        "feature_count": 100,
        "validation_status": "PASSED",
        "groups": {"control": 3, "treated": 3},
    }
    validation_results = [
        {
            "gate_type": "statistical",
            "check_name": "biological_replication",
            "passed": True,
            "severity": "INFO",
            "message": "Replication verified.",
        }
    ]
    run_id = "run-report-test"
    unsigned_report = _publish_report_snapshot(
        storage,
        "sess-report-test",
        run_id,
        contract=contract,
        manifest=manifest,
        validation_results=validation_results,
    )

    # 2. GET scientific-report before signoff
    report_resp = client.get(f"/api/v1/sessions/sess-report-test/scientific-report?run_id={run_id}")
    assert report_resp.status_code == 200
    report_data = report_resp.json()["report"]
    evidence = report_data.pop("governance")
    assert evidence["analysis_run_id"] == run_id
    assert evidence["manifest"] == manifest
    assert evidence["validation_results"] == validation_results
    assert report_data == {**unsigned_report, "offline_verification_scope": None}
    assert report_data["run_id"] == run_id
    assert "macrophage activation" in report_data["title"]
    assert "未签署" in report_data["markdown_content"]
    assert report_data["signoff"] is None

    # Check projection has signoff: None
    proj_resp = client.get("/api/v1/sessions/sess-report-test/projection")
    assert proj_resp.status_code == 200
    assert proj_resp.json()["governance"]["analysis_run_id"] == run_id
    assert proj_resp.json()["governance"]["signoff"] is None

    # 3. POST signoff
    signoff_payload = {
        "run_id": run_id,
        "signer_name": "Dr. Sarah Connor",
        "signer_role": "Lead Bioinformatician",
        "decision": "APPROVED_FOR_PUBLICATION",
        "review_notes": "Dual-engine consensus verified; methodology adheres to SEQC standards.",
    }
    signoff_resp = client.post("/api/v1/sessions/sess-report-test/signoff", json=signoff_payload)
    assert signoff_resp.status_code == 200
    signoff_data = signoff_resp.json()["signoff"]
    assert signoff_data["run_id"] == run_id
    assert signoff_data["signer_name"] == "Dr. Sarah Connor"
    assert signoff_data["decision"] == "APPROVED_FOR_PUBLICATION"
    assert len(signoff_data["signature_hash"]) == 64
    assert signoff_resp.json()["report"]["run_id"] == run_id

    # 4. GET scientific-report after signoff
    report_resp2 = client.get(f"/api/v1/sessions/sess-report-test/scientific-report?run_id={run_id}")
    assert report_resp2.status_code == 200
    report_data2 = report_resp2.json()["report"]
    assert report_data2["signoff"] is not None
    assert report_data2["signoff"]["signer_name"] == "Dr. Sarah Connor"
    assert report_data2["markdown_content"].startswith(unsigned_report["markdown_content"])
    assert "已记录人工签署" in report_data2["markdown_content"]
    assert signoff_data["signature_hash"] in report_data2["markdown_content"]

    # 5. GET projection after signoff
    proj_resp2 = client.get("/api/v1/sessions/sess-report-test/projection")
    assert proj_resp2.status_code == 200
    assert proj_resp2.json()["governance"]["analysis_run_id"] == run_id
    assert proj_resp2.json()["governance"]["signoff"]["run_id"] == run_id
    assert proj_resp2.json()["governance"]["signoff"]["signer_name"] == "Dr. Sarah Connor"
    assert proj_resp2.json()["governance"]["signoff"]["signature_hash"] == signoff_data["signature_hash"]


def test_scientific_report_api_404():
    client, _ = _create_test_client()
    assert client.post("/api/v1/sessions", json={"session_id": "no-published-report"}).status_code == 200
    assert client.get("/api/v1/sessions/no-published-report/scientific-report").status_code == 404

    resp = client.get("/api/v1/sessions/non-existent-session/scientific-report")
    assert resp.status_code == 404

    resp2 = client.post(
        "/api/v1/sessions/non-existent-session/signoff",
        json={
            "run_id": "run-missing",
            "signer_name": "Dr. Smith",
            "signer_role": "Reviewer",
            "decision": "REVISION_REQUESTED",
        },
    )
    assert resp2.status_code == 404


def test_signoff_requires_explicit_review_and_session_owner(monkeypatch):
    from tests.test_fusion_api_auth import _client, _csrf

    client = _client(monkeypatch, mode="local")
    storage = client.app.state.storage
    storage.save_session_for_user(ChatSession(id="private", title="Private"), "other-user")
    _publish_report_snapshot(storage, "private", "r1", contract={}, manifest={}, validation_results=[])
    url = "/api/v1/sessions/private/signoff"
    payload = {"run_id": "r1", "signer_name": "Reviewer", "signer_role": "Editor", "decision": "REVISION_REQUESTED"}
    assert client.post(url, json=payload).status_code == 401
    headers = {"X-CSRF-Token": _csrf(client)}
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "researcher", "password": "correct horse battery staple"},
        headers=headers,
    )
    assert login.status_code == 200
    assert client.post(url, json=payload).status_code == 403
    client.headers.update(headers)
    assert client.post(url, json=payload).status_code == 404
    for key in payload:
        assert client.post(url, json={k: v for k, v in payload.items() if k != key}).status_code == 422
        assert client.post(url, json={**payload, key: "  "}).status_code == 422
    assert client.post(url, json={**payload, "decision": "UNKNOWN"}).status_code == 422
    assert client.post(url, json={**payload, "signed_at": "forged"}).status_code == 422
    assert "signoff" not in storage.get_run("private", "r1").metadata
