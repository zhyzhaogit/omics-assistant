"""Run identity regression through the in-process API, without a live model."""

import copy
import hashlib
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord, StoredFile
from tests.execution_events import execution_completed


def _setup(tmp_path, disk=False, on_execution=None, done_ok=True):
    workspace = tmp_path / "workspace" / "study"

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, run_id, task_context=None, **kwargs):
            if message.startswith("execution-only"):
                if on_execution is not None:
                    on_execution(storage, workspace)
                yield execution_completed(
                    session_id, run_id, "execute", exit_code=0 if message == "execution-only-success" else 1
                )
            elif message != "discussion":
                yield AgentEvent(
                    type="execution_started",
                    session_id=session_id,
                    run_id=run_id,
                    metadata={"run_id": run_id, "action_id": "calculate"},
                )
                if on_execution is not None:
                    on_execution(storage, workspace)
                sign = 1 if task_context["confirmed_design"]["contrast"][0] == "treated" else -1
                result = workspace / "de_results.csv"
                result.write_text(f"gene,log2FoldChange,padj\ng1,{sign * 2},0.001\ng2,0.2,0.8\n")
                yield execution_completed(session_id, run_id, "calculate")
                yield AgentEvent(
                    type="artifact_created",
                    session_id=session_id,
                    metadata={
                        "name": result.name,
                        "path": result.name,
                        "mime_type": "text/csv",
                        "size_bytes": result.stat().st_size,
                    },
                )
            answer = "Recorded test output."
            if message == "execution-only-failed" and not done_ok:
                answer = "Execution failed with exit code 1."
            yield AgentEvent(type="final_answer", session_id=session_id, content=answer)
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": done_ok})

    app = create_app(
        storage_path=str(tmp_path / "synthetic.db") if disk else None,
        runtime_client_factory=Runtime,
        workspace_root=str(tmp_path / "workspace"),
    )
    storage = app.state.storage
    client = TestClient(app)
    assert client.post("/api/v1/sessions", json={"session_id": "study"}).status_code == 200
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "counts.csv").write_text("gene,s1,s2,s3,s4\ng1,2000,2200,8000,8500\ng2,5000,5100,4900,5050\n")
    (workspace / "metadata.csv").write_text("sample,condition\ns1,control\ns2,control\ns3,treated\ns4,treated\n")
    for name in ("counts.csv", "metadata.csv"):
        storage.add_file(
            "study",
            StoredFile(
                id=name, name=name, path=name, mime_type="text/csv", size_bytes=(workspace / name).stat().st_size
            ),
            kind="file",
        )
    design = {
        "modality": "bulk_rna_seq",
        "organism": "human",
        "matrix_file_id": "counts.csv",
        "metadata_file_id": "metadata.csv",
        "condition_col": "condition",
        "contrast": ["treated", "control"],
    }
    return client, storage, workspace, design


def test_design_cannot_start_after_a_bound_registration_changed(tmp_path, monkeypatch):
    from services.fusion_api.app.routers import runs

    client, storage, workspace, design = _setup(tmp_path, disk=True)
    prepare = runs.prepare_confirmed_design

    def replace_after_confirmation(*args, **kwargs):
        result = prepare(*args, **kwargs)
        path = workspace / "counts.csv"
        path.write_text(path.read_text().replace("2000", "2001"))
        item = next(item for item in storage.get_session("study").files if item.path == path.name)
        item.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        storage.add_file("study", item, kind="file")
        return result

    monkeypatch.setattr(runs, "prepare_confirmed_design", replace_after_confirmation)
    response = client.post("/api/v1/sessions/study/messages", json={"message": "analyze", "design_context": design})
    assert response.status_code == 409
    assert not storage.list_runs("study") and not storage.get_session("study").messages


def _analyze(client, storage, design):
    response = client.post("/api/v1/sessions/study/messages", json={"message": "analyze", "design_context": design})
    assert response.status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.status == "completed"
    return run.id


@pytest.mark.parametrize("disk", [False, True])
def test_discussion_preserves_frozen_report_and_analysis_evidence(tmp_path, disk):
    client, storage, _, design = _setup(tmp_path, disk)
    run_id = _analyze(client, storage, design)
    report = client.get(f"/api/v1/sessions/study/scientific-report?run_id={run_id}").json()["report"]
    assert report["run_id"] == run_id
    evidence = copy.deepcopy(storage.get_run("study", run_id).metadata["governance"])
    validations = storage.get_validation_results("study")
    assert client.post("/api/v1/sessions/study/messages", json={"message": "discussion"}).status_code == 200
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == report
    assert storage.get_run("study", run_id).metadata["governance"] == evidence
    assert storage.get_validation_results("study") == validations
    assert client.get("/api/v1/sessions/study/projection").json()["governance"]["analysis_run_id"] == run_id


def test_two_contrasts_have_distinct_reports_and_export_only_selected_outputs(tmp_path):
    client, storage, workspace, design = _setup(tmp_path)
    a = _analyze(client, storage, design)
    old_report = client.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"]
    reversed_design = {**design, "contrast": ["control", "treated"]}
    b = _analyze(client, storage, reversed_design)
    assert b != a
    assert old_report["governance"]["analysis_run_id"] == a
    assert old_report["governance"]["contract"]["contrast"] == design["contrast"]
    assert "governance" not in storage.get_run("study", a).frozen_report()
    assert client.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"] == old_report
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"]["run_id"] == b
    assert storage.get_run("study", a).metadata["governance"]["contract"]["contrast"] == design["contrast"]
    assert storage.get_run("study", b).metadata["governance"]["contract"]["contrast"] == reversed_design["contrast"]
    (workspace / "unrelated.csv").write_text("secret,not a registered output\n")
    response = client.get(f"/api/v1/sessions/study/export-dossier?run_id={a}")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["run_id"] == a
        assert metadata["contract"]["contrast"] == design["contrast"]
        assert archive.read("REPORT.md").decode() == old_report["markdown_content"]
        tables = [archive.read(name).decode() for name in archive.namelist() if name.endswith("de_results.csv")]
        assert tables == ["gene,log2FoldChange,padj\ng1,2,0.001\ng2,0.2,0.8\n"]
        assert not any("unrelated" in name for name in archive.namelist())


def test_changed_inputs_and_current_contract_cannot_rewrite_old_report(tmp_path):
    client, storage, workspace, design = _setup(tmp_path, True)
    a = _analyze(client, storage, design)
    old = client.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"]
    (workspace / "counts.csv").write_text("gene,s1,s2,s3,s4\ng1,1,2,3,4\n")
    storage.save_research_contract(
        "study", {"primary_question": "Changed current question", "modality": "metabolomics"}
    )
    assert client.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"] == old
    # Reopen only the synthetic database; raw/current files are irrelevant to historical report reads.
    recovered = TestClient(
        create_app(storage_path=str(tmp_path / "synthetic.db"), workspace_root=str(tmp_path / "workspace"))
    )
    assert recovered.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"] == old


REVIEW = {"signer_name": "Reviewer", "signer_role": "Editor", "decision": "APPROVED_FOR_PUBLICATION"}


def _review_digest(review, markdown):
    fields = ("session_id", "run_id", "signer_name", "signer_role", "decision", "review_notes", "signed_at")
    payload = {key: review[key] for key in fields}
    payload["markdown_content"] = markdown
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def test_signoff_requires_explicit_run_and_does_not_sign_a_later_analysis(tmp_path):
    client, storage, _, design = _setup(tmp_path)
    a = _analyze(client, storage, design)
    original = client.get(f"/api/v1/sessions/study/scientific-report?run_id={a}").json()["report"]
    b = _analyze(client, storage, {**design, "contrast": ["control", "treated"]})
    assert client.post("/api/v1/sessions/study/signoff", json=REVIEW).status_code == 422
    response = client.post("/api/v1/sessions/study/signoff", json={**REVIEW, "run_id": a})
    assert response.status_code == 200
    signoff = response.json()["signoff"]
    assert signoff["run_id"] == a
    assert signoff["signature_hash"] == _review_digest(signoff, original["markdown_content"])
    assert client.get(f"/api/v1/sessions/study/scientific-report?run_id={b}").json()["report"]["signoff"] is None
    frozen = storage.get_run("study", a).metadata["governance"]["report"]
    assert "offline_verification_scope" not in frozen
    assert original.pop("governance")["analysis_run_id"] == a
    assert original == {**frozen, "offline_verification_scope": None}


@pytest.mark.parametrize("marked", [False, True])
def test_demo_review_preserves_signed_text_and_skips_scientific_memory(tmp_path, marked):
    client, storage, _, design = _setup(tmp_path)
    run = RunRecord(id="demo", session_id="study", metadata={"use_demo_cohort": True})
    storage.create_run(run)
    markdown = "# Report\n\nFrozen results.  \n"
    report = {"session_id": "study", "run_id": run.id, "markdown_content": markdown}
    label = "Synthetic demo cohort" if marked else "模拟数据"
    if marked:
        report.update(use_demo_cohort=True, data_source="synthetic_demo", markdown_content=f"> {label}\n\n{markdown}")
    governance = {
        "report": report,
        "contract": {},
        "artifacts": [],
        "claims": [{"claim_id": "demo-claim", "statement": "Synthetic finding"}],
    }
    storage.save_run_snapshot("study", run.id, key="governance", snapshot=governance)
    storage.complete_run("study", run.id, status="completed")
    storage.save_dataset_manifest("study", {"dataset_id": "current-input"})
    storage.save_validation_results("study", [{"check_name": "current-check", "passed": True}])
    projection = client.get("/api/v1/sessions/study/projection").json()["governance"]
    assert projection["analysis_run_id"] == run.id
    assert projection["claims"] == governance["claims"]
    assert projection["manifest"] is None
    assert projection["validation_results"] == projection["evidences"] == []
    assert projection["research_brief"] is projection["critic_review"] is None
    real_id = _analyze(client, storage, design)
    base = "/api/v1/sessions/study"
    original = client.get(f"{base}/scientific-report?run_id=demo").json()["report"]
    assert original["use_demo_cohort"] is True
    assert original["data_source"] == "synthetic_demo"
    assert original["markdown_content"].count(label) == 1
    if marked:
        assert original.pop("governance")["claims"] == governance["claims"]
        assert original == {**report, "offline_verification_scope": None}
    else:
        assert original["frozen_markdown_content"] == markdown
    result = client.post(f"{base}/signoff", json={**REVIEW, "run_id": "demo"}).json()
    assert result["status"] == "ok" and result["memory_status"] == "skipped_demo"
    assert result["warnings"] and result["signoff"]["use_demo_cohort"] is True
    assert storage.list_scientific_memories(include_global=False) == []
    assert result["report"] == client.get(f"{base}/scientific-report?run_id=demo").json()["report"]
    assert storage.get_run("study", run.id).metadata["governance"]["report"] == report
    with zipfile.ZipFile(io.BytesIO(client.get(f"{base}/export-dossier?run_id=demo").content)) as archive:
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["use_demo_cohort"] is True and metadata["data_source"] == "synthetic_demo"
        assert metadata["reproducibility"]["status"] == "incomplete"
        assert label in archive.read("REPORT.html").decode()
        assert archive.read("REPORT.md").decode() == result["report"]["markdown_content"]
        review = metadata["signoff"]
        frozen = metadata["governance"]["report"]["markdown_content"]
        assert frozen == report["markdown_content"]
        assert review["signature_hash"] == _review_digest(review, frozen)

    real = client.post(f"{base}/signoff", json={**REVIEW, "run_id": real_id}).json()
    assert real["status"] == "ok" and real["warnings"] == []
    memories = storage.list_scientific_memories(include_global=False)
    assert memories and all(item["metadata"]["signoff_hash"] == real["signoff"]["signature_hash"] for item in memories)


def test_unknown_or_missing_snapshot_never_falls_back_to_latest(tmp_path):
    client, storage, _, design = _setup(tmp_path)
    _analyze(client, storage, design)
    for path in ("scientific-report", "export-dossier"):
        assert client.get(f"/api/v1/sessions/study/{path}?run_id=foreign").status_code == 404


def test_changed_archived_output_is_rejected_without_changing_frozen_report(tmp_path):
    client, storage, workspace, design = _setup(tmp_path)
    run_id = _analyze(client, storage, design)
    original = client.get(f"/api/v1/sessions/study/scientific-report?run_id={run_id}").json()["report"]
    artifact = storage.get_run("study", run_id).metadata["governance"]["artifacts"][0]
    (workspace / artifact["path"]).write_text("tampered\n")
    assert client.get(f"/api/v1/sessions/study/export-dossier?run_id={run_id}").status_code == 409
    assert client.get(f"/api/v1/sessions/study/scientific-report?run_id={run_id}").json()["report"] == original


@pytest.mark.parametrize("status", ["running", "failed", "cancelled", "legacy"])
def test_explicit_unpublished_run_is_unavailable_for_all_endpoints(tmp_path, status):
    client, storage, _, design = _setup(tmp_path)
    analysis_id = _analyze(client, storage, design)
    original = storage.get_run("study", analysis_id).metadata["governance"]
    run_id = f"run-{status}"
    storage.create_run(RunRecord(id=run_id, session_id="study"))
    if status != "legacy":
        partial = copy.deepcopy(original)
        partial["report"]["run_id"] = run_id
        storage.save_run_snapshot("study", run_id, key="governance", snapshot=partial)
    if status != "running":
        storage.complete_run("study", run_id, status="completed" if status == "legacy" else status)
    for endpoint in ("scientific-report", "export-dossier"):
        assert client.get(f"/api/v1/sessions/study/{endpoint}?run_id={run_id}").status_code == 404
    assert client.post("/api/v1/sessions/study/signoff", json={**REVIEW, "run_id": run_id}).status_code == 404
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"]["run_id"] == analysis_id


@pytest.mark.parametrize(
    "message,status,available",
    [
        ("discussion", "completed", False),
        ("execution-only-failed", "failed", False),
        ("execution-only-success", "completed", True),
    ],
)
def test_publication_requires_successful_execution_or_registered_output(tmp_path, message, status, available):
    client, storage, _, _ = _setup(tmp_path)
    assert client.post("/api/v1/sessions/study/messages", json={"message": message}).status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.status == status
    assert ("governance" in run.metadata) is available
    assert client.get("/api/v1/sessions/study/scientific-report").status_code == (200 if available else 404)


def test_explained_execution_failure_persists_answer_without_report(tmp_path):
    client, storage, _, _ = _setup(tmp_path, done_ok=False)
    response = client.post("/api/v1/sessions/study/messages", json={"message": "execution-only-failed"})
    assert response.status_code == 200
    run = storage.get_run("study", response.headers["x-run-id"])
    assert run.status == "failed"
    answer = storage.get_session("study").messages[-1]
    assert answer.role == "assistant"
    assert answer.content == "Execution failed with exit code 1."
    assert "governance" not in run.metadata
    assert client.get("/api/v1/sessions/study/scientific-report").status_code == 404


def test_failed_run_with_outputs_does_not_publish_report(tmp_path):
    client, storage, _, design = _setup(tmp_path, done_ok=False)
    assert (
        client.post(
            "/api/v1/sessions/study/messages", json={"message": "analyze", "design_context": design}
        ).status_code
        == 200
    )
    run = storage.list_runs("study")[-1]
    assert run.status == "failed"
    assert storage.get_session("study").artifacts
    assert "governance" not in run.metadata
    assert client.get("/api/v1/sessions/study/scientific-report").status_code == 404


def test_changed_inputs_expire_new_context_without_erasing_analysis(tmp_path):
    client, storage, workspace, design = _setup(tmp_path, True)
    run_id = _analyze(client, storage, design)
    old = client.get("/api/v1/sessions/study/scientific-report").json()["report"]
    (workspace / "counts.csv").write_text("gene,s1,s2,s3,s4\ng1,1,2,3,4\n")
    assert client.post("/api/v1/sessions/study/messages", json={"message": "discussion"}).status_code == 200
    discussion = storage.list_runs("study")[-1]
    assert discussion.metadata["input_context"]["confirmed_design"] is None
    assert discussion.metadata["input_context"]["contract"]["comparison"] == "unspecified"
    checks = discussion.metadata["input_context"]["validation_results"]
    assert any(item["check_name"] == "confirmed_design_current" and not item["passed"] for item in checks)
    projection = client.get("/api/v1/sessions/study/projection").json()["governance"]
    assert projection["contract"]["comparison"] == "unspecified"
    assert projection["analysis_contract"]["contrast"] == design["contrast"]
    assert projection["analysis_run_id"] == run_id
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == old


def test_final_evidence_uses_frozen_contract_not_concurrent_session_update(tmp_path):
    def change_contract(storage, workspace):
        storage.save_research_contract(
            "study", {"primary_question": "Different question", "modality": "proteomics", "comparison": "wrong"}
        )

    client, storage, _, design = _setup(tmp_path, on_execution=change_contract)
    run_id = _analyze(client, storage, design)
    governance = storage.get_run("study", run_id).metadata["governance"]
    assert governance["contract"]["modality"] == "bulk_rna_seq"
    assert governance["contract"]["contrast"] == design["contrast"]
    assert governance["manifest"]["validation_status"] == "PASSED"
    assert "Different question" not in governance["report"]["markdown_content"]
    assert storage.get_research_contract("study")["modality"] == "proteomics"


def test_changed_inputs_during_new_execution_do_not_replace_prior_report(tmp_path):
    def change_input(storage, workspace):
        if len(storage.list_runs("study")) > 1:
            (workspace / "counts.csv").write_text("gene,s1,s2,s3,s4\ng1,1,2,3,4\n")

    client, storage, _, design = _setup(tmp_path, on_execution=change_input)
    first_run = _analyze(client, storage, design)
    old = client.get("/api/v1/sessions/study/scientific-report").json()["report"]
    response = client.post("/api/v1/sessions/study/messages", json={"message": "analyze"})
    assert response.status_code == 200
    new_run = storage.list_runs("study")[-1]
    assert new_run.status == "failed"
    assert "governance" not in new_run.metadata
    assert '"ok": false' in response.text
    assert "event: error" in response.text
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == old
    assert client.get("/api/v1/sessions/study/projection").json()["governance"]["analysis_run_id"] == first_run


def test_duplicate_signoff_cannot_replace_original_review(tmp_path):
    client, storage, _, design = _setup(tmp_path, True)
    run_id = _analyze(client, storage, design)
    payload = {**REVIEW, "run_id": run_id}
    first = client.post("/api/v1/sessions/study/signoff", json=payload)
    assert first.status_code == 200
    assert client.post("/api/v1/sessions/study/signoff", json={**payload, "signer_name": "Other"}).status_code == 409
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == first.json()["report"]
    recovered = TestClient(
        create_app(storage_path=str(tmp_path / "synthetic.db"), workspace_root=str(tmp_path / "workspace"))
    )
    assert recovered.get("/api/v1/sessions/study/scientific-report").json()["report"] == first.json()["report"]


def test_secondary_cache_failure_does_not_hide_successful_terminal_event(tmp_path, monkeypatch):
    client, storage, _, design = _setup(tmp_path)
    _analyze(client, storage, design)

    def broken(*args, **kwargs):
        raise OSError("secondary cache unavailable")

    monkeypatch.setattr(storage, "save_dataset_manifest", broken)
    response = client.post("/api/v1/sessions/study/messages", json={"message": "analyze"})
    assert response.status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.status == "completed"
    assert '"phase": "session_cache_sync_failed"' in response.text
    assert '"ok": true' in response.text
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"]["run_id"] == run.id


def test_secondary_memory_failure_does_not_reject_persisted_signoff(tmp_path, monkeypatch):
    from omics_assistant.memory import GovernedMemoryService

    def broken(*args, **kwargs):
        raise OSError("secondary memory unavailable")

    client, storage, _, design = _setup(tmp_path)
    run_id = _analyze(client, storage, design)
    assert storage.get_run("study", run_id).metadata["governance"]["claims"]
    monkeypatch.setattr(GovernedMemoryService, "distill_from_session", broken)
    response = client.post("/api/v1/sessions/study/signoff", json={**REVIEW, "run_id": run_id})
    assert response.status_code == 200
    assert response.json()["warnings"]
    assert response.json()["report"]["signoff"]["run_id"] == run_id
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == response.json()["report"]


def test_corrupt_signoff_is_never_presented_as_valid_in_projection(tmp_path):
    client, storage, _, design = _setup(tmp_path)
    run_id = _analyze(client, storage, design)
    # Simulate malformed persisted metadata, bypassing the write guard directly in SQLite.
    with storage._connection_context() as conn:
        row = conn.execute("SELECT metadata FROM runs WHERE id = ?", (run_id,)).fetchone()
        corrupt = json.loads(row["metadata"])
        corrupt["signoff"] = {"run_id": "foreign", "session_id": "study"}
        conn.execute("UPDATE runs SET metadata = ? WHERE id = ?", (json.dumps(corrupt), run_id))
    assert client.get("/api/v1/sessions/study/scientific-report").status_code == 409
    assert client.get("/api/v1/sessions/study/export-dossier").status_code == 409
    projection = client.get("/api/v1/sessions/study/projection")
    assert projection.status_code == 200
    evidence = projection.json()["governance"]
    assert evidence["signoff"] is None
    assert evidence["warnings"] == ["signoff identity does not match analysis run"]


def test_runtime_cannot_restore_unconfirmed_binding_and_publish_new_authority(tmp_path):
    def restore_metadata(storage, workspace):
        if not (workspace / "metadata.csv").exists():
            (workspace / "metadata.csv").write_text(
                "sample,condition\ns1,control\ns2,control\ns3,treated\ns4,treated\n"
            )

    client, storage, workspace, design = _setup(tmp_path, on_execution=restore_metadata)
    _analyze(client, storage, design)
    old = client.get("/api/v1/sessions/study/scientific-report").json()["report"]
    (workspace / "metadata.csv").unlink()
    response = client.post("/api/v1/sessions/study/messages", json={"message": "execution-only-success"})
    assert response.status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.metadata["input_context"]["confirmed_design"] is None
    assert (workspace / "metadata.csv").is_file()  # The runtime actually restored the missing bytes.
    assert run.status == "failed"
    assert "governance" not in run.metadata
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == old


def test_unreadable_input_digest_cannot_publish_a_verified_run(tmp_path, monkeypatch):
    from services.fusion_api.app import governance_pipeline

    original = governance_pipeline.compute_file_sha256

    def unreadable_digest(path):
        return "" if path.name == "counts.csv" else original(path)

    client, storage, _, _ = _setup(tmp_path)
    monkeypatch.setattr(governance_pipeline, "compute_file_sha256", unreadable_digest)
    monkeypatch.setattr(client.app.state.deps, "compute_file_sha256", unreadable_digest)
    response = client.post("/api/v1/sessions/study/messages", json={"message": "execution-only-success"})
    assert response.status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.status == "failed"
    assert "governance" not in run.metadata
    assert client.get("/api/v1/sessions/study/scientific-report").status_code == 404


def test_final_confirmation_cannot_upgrade_an_unconfirmed_admission(tmp_path):
    from services.fusion_api.app.governance_pipeline import finalize_session_governance

    client, storage, workspace, design = _setup(tmp_path)
    original_id = _analyze(client, storage, design)
    context = copy.deepcopy(storage.get_run("study", original_id).metadata["input_context"])
    context["confirmed_design"] = None
    storage.create_run(RunRecord(id="run-unconfirmed", session_id="study"))
    with pytest.raises(ValueError, match="Confirmed study design changed"):
        finalize_session_governance(
            storage, "study", workspace_dir=workspace, run_id="run-unconfirmed", input_context=context, persist=False
        )
    assert "governance" not in storage.get_run("study", "run-unconfirmed").metadata


def test_discussion_with_missing_input_does_not_run_analysis_publication_gate(tmp_path):
    client, storage, workspace, design = _setup(tmp_path)
    _analyze(client, storage, design)
    old = client.get("/api/v1/sessions/study/scientific-report").json()["report"]
    (workspace / "counts.csv").unlink()
    response = client.post("/api/v1/sessions/study/messages", json={"message": "discussion"})
    assert response.status_code == 200
    run = storage.list_runs("study")[-1]
    assert run.status == "completed"
    assert "governance" not in run.metadata
    assert '"ok": true' in response.text
    assert "event: error" not in response.text
    assert client.get("/api/v1/sessions/study/scientific-report").json()["report"] == old
