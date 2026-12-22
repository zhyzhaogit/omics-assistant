"""Phase 2 (v1.5.0) verification suite:

- Schema-based result table discovery (limma/Scanpy/Cox HR CSVs without hardcoded filenames)
- Multi-omics deterministic statistical/QC gates (scRNA-seq, clinical survival, proteomics/metabolomics)
- Dynamic CriticAgent x ScientificMemories contradiction & confounder detection (zero hardcoded demo gene list)
- Multi-tenant memory recall isolation & A1 run prompt injection
- End-to-end PI Scientist Sign-off, artifact delete protection (409), and Research Dossier ZIP export
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pandas as pd
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from biomni.critic import CriticAgent
from biomni.governance import DeterministicGateRunner
from biomni.report import ScientificReportGenerator
from fastapi.testclient import TestClient
from services.fusion_api.app.governance_pipeline import (
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredFile
from services.fusion_api.app.storage import SQLiteFusionStorage

if TYPE_CHECKING:
    from pathlib import Path


def _stored_file(file_id: str, path: Path, workspace: Path) -> StoredFile:
    raw = path.read_bytes()
    rel = path.relative_to(workspace).as_posix()
    return StoredFile(
        id=file_id,
        name=path.name,
        path=rel,
        mime_type="text/csv",
        size_bytes=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
    )


def test_schema_based_discovery_finds_limma_and_cox_tables_without_fixed_names(tmp_path: Path) -> None:
    # 1. limma/Scanpy style table (logFC + adj.P.Val) under custom filename
    ws_limma = tmp_path / "ws_limma"
    (ws_limma / "results").mkdir(parents=True)
    limma_csv = ws_limma / "results" / "proteome_limma_contrast_t_vs_c.csv"
    limma_csv.write_text(
        "protein_id,logFC,adj.P.Val,AveExpr\nSLC7A11,2.45,0.0004,14.2\nGPX4,-1.85,0.0021,15.1\nACTB,0.05,0.88,18.0\n",
        encoding="utf-8",
    )
    # Also place a raw abundance matrix in workspace to ensure it is NOT mistaken for a result table
    abund_csv = ws_limma / "proteomics_intensity_matrix.csv"
    abund_csv.write_text(
        "protein_id,c1,c2,c3,t1,t2,t3\nSLC7A11,11.1,11.3,11.0,13.6,13.5,13.7\nGPX4,15.2,15.0,15.1,13.2,13.4,13.3\n",
        encoding="utf-8",
    )
    meta_csv = ws_limma / "sample_metadata.csv"
    meta_csv.write_text(
        "sample,condition\nc1,control\nc2,control\nc3,control\nt1,treated\nt2,treated\nt3,treated\n",
        encoding="utf-8",
    )

    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="sess-limma-disc")
    storage.save_session(session)
    for fid, fp in (("in-1", abund_csv), ("in-2", meta_csv)):
        storage.add_file(session.id, _stored_file(fid, fp, ws_limma), kind="file")
    art_limma = _stored_file("art-limma", limma_csv, ws_limma)
    storage.add_file(session.id, art_limma, kind="artifact")

    ensure_session_contract(storage, session, "Run proteomics differential abundance analysis")
    run = RunRecord(id="run-limma-1", session_id=session.id, status="completed")
    storage.create_run(run)
    storage.append_event(
        EventRecord(
            event_id="ev-limma-art",
            run_id=run.id,
            session_id=session.id,
            sequence=1,
            type="artifact_created",
            payload={"metadata": art_limma.to_dict()},
        )
    )

    evidence = finalize_session_governance(storage, session.id, workspace_dir=ws_limma, run_id=run.id)
    assert evidence is not None
    assert len(evidence["claims"]) == 1
    claim = evidence["claims"][0]
    assert claim["claim_type"] == "differential_abundance"
    assert claim["effect_summary"]["total_degs"] == 2
    assert claim["effect_summary"]["up"] == 1
    assert claim["effect_summary"]["down"] == 1

    # 2. Clinical Cox survival table (hazard_ratio + p_value)
    ws_cox = tmp_path / "ws_cox"
    ws_cox.mkdir()
    cohort_csv = ws_cox / "clinical_cohort.csv"
    lines = ["patient_id,os_months,os_event,arm,age"]
    for idx in range(40):
        arm = "Experimental" if idx % 2 == 0 else "Standard"
        ev = 1 if idx < 24 else 0
        lines.append(f"P{idx:03d},{6.5 + idx * 0.8:.1f},{ev},{arm},{52 + (idx % 15)}")
    cohort_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cox_csv = ws_cox / "multivariable_cox_summary.csv"
    cox_csv.write_text(
        "covariate,hazard_ratio,ci_lower,ci_upper,p_value,padj\n"
        "EGFR_high,2.35,1.42,3.88,0.0008,0.0016\n"
        "CD8A_score,0.52,0.31,0.87,0.012,0.018\n",
        encoding="utf-8",
    )
    sess_cox = ChatSession(id="sess-cox-disc")
    storage.save_session(sess_cox)
    storage.add_file(sess_cox.id, _stored_file("in-cohort", cohort_csv, ws_cox), kind="file")
    art_cox = _stored_file("art-cox", cox_csv, ws_cox)
    storage.add_file(sess_cox.id, art_cox, kind="artifact")
    ensure_session_contract(storage, sess_cox, "Fit multivariable Cox hazard ratio survival model")
    run_cox = RunRecord(id="run-cox-1", session_id=sess_cox.id, status="completed")
    storage.create_run(run_cox)
    storage.append_event(
        EventRecord(
            event_id="ev-cox-art",
            run_id=run_cox.id,
            session_id=sess_cox.id,
            sequence=1,
            type="artifact_created",
            payload={"metadata": art_cox.to_dict()},
        )
    )

    cox_ev = finalize_session_governance(storage, sess_cox.id, workspace_dir=ws_cox, run_id=run_cox.id)
    assert cox_ev is not None
    assert cox_ev["contract"]["modality"] == "clinical_survival"
    assert len(cox_ev["claims"]) == 1
    cox_claim = cox_ev["claims"][0]
    assert cox_claim["claim_type"] == "survival_association"
    assert cox_claim["effect_summary"]["result_schema"] == "survival_cox"
    assert cox_claim["effect_summary"]["up"] == 1
    assert cox_claim["effect_summary"]["down"] == 1
    check_names = {c["check_name"] for c in cox_ev["validation_results"]}
    assert "survival_events_per_variable" in check_names


def test_scrna_survival_and_proteomics_deterministic_gates() -> None:
    # A. scRNA-seq donor pseudoreplication (n=1 donor per condition -> HARD_FAIL) + high mtRNA + doublets
    obs_bad = pd.DataFrame(
        {
            "condition": ["disease"] * 15 + ["healthy"] * 15,
            "donor_id": ["D1"] * 15 + ["D2"] * 15,
            "pct_counts_mt": [28.0] * 10 + [5.0] * 20,
            "predicted_doublet": [True] * 6 + [False] * 24,
        },
        index=[f"cell_{i}" for i in range(30)],
    )
    scrna_res = DeterministicGateRunner.validate_scrna_inputs(counts=None, metadata=obs_bad, condition_col="condition")
    by_name = {r.check_name: r for r in scrna_res}
    assert by_name["scrna_donor_pseudoreplication"].passed is False
    assert by_name["scrna_donor_pseudoreplication"].severity == "HARD_FAIL"
    assert by_name["scrna_mitochondrial_qc"].severity == "WARN"
    assert by_name["scrna_doublet_qc"].severity == "WARN"

    # B. Clinical survival underpowered EPV (<5 events -> HARD_FAIL)
    surv_bad = pd.DataFrame(
        {
            "os_time": [12.0, 18.0, 24.0, 30.0, 36.0, 42.0],
            "os_event": [1, 0, 1, 0, 1, 0],
            "group": ["high", "low", "high", "low", "high", "low"],
            "age": [61, 58, 70, 64, 55, 62],
            "stage": ["III", "II", "IV", "II", "III", "I"],
        },
        index=[f"pt_{i}" for i in range(6)],
    )
    surv_res = DeterministicGateRunner.validate_clinical_survival_inputs(
        surv_bad, condition_col="group", covariates=["age", "stage"]
    )
    surv_map = {r.check_name: r for r in surv_res}
    assert surv_map["survival_events_per_variable"].passed is False
    assert surv_map["survival_events_per_variable"].severity == "HARD_FAIL"

    # C. Proteomics high missingness (>25% WARN) + raw unlogged intensity scale (WARN) + confounded batch (HARD_FAIL)
    abund = pd.DataFrame(
        {
            "s1": [1.2e8, None, 4.5e4, None],
            "s2": [1.5e8, 3.1e4, None, 2.0e4],
            "s3": [2.2e8, 5.0e4, 6.1e4, 3.2e4],
            "s4": [2.4e8, None, 5.9e4, 3.5e4],
        },
        index=["P1", "P2", "P3", "P4"],
    )
    meta_conf = pd.DataFrame(
        {
            "condition": ["ctrl", "ctrl", "drug", "drug"],
            "batch": ["B1", "B1", "B2", "B2"],
        },
        index=["s1", "s2", "s3", "s4"],
    )
    prot_res = DeterministicGateRunner.validate_proteomics_metabolomics_inputs(
        abund, meta_conf, condition_col="condition", batch_col="batch"
    )
    prot_map = {r.check_name: r for r in prot_res}
    assert prot_map["omics_missingness_qc"].severity == "WARN"
    assert prot_map["abundance_scale_check"].severity == "WARN"
    assert prot_map["confounded_batch_design"].passed is False
    assert prot_map["confounded_batch_design"].severity == "HARD_FAIL"


def test_dynamic_critic_detects_memory_contradiction_and_confounder_on_arbitrary_genes() -> None:
    # Uses arbitrary genes (SLC7A11, NFE2L2) never present in any legacy static list
    de_df = pd.DataFrame(
        {
            "gene": ["SLC7A11", "NFE2L2", "HMOX1"],
            "log2FoldChange": [-2.8, -1.9, 2.1],
            "padj": [1e-6, 4e-4, 2e-5],
        }
    )
    memories = [
        {
            "memory_id": "mem-dir-1",
            "memory_type": "semantic",
            "statement": "Prior validated cohort showed SLC7A11 was strongly upregulated under erastin resistance.",
            "approved_by": "Prof. Lin",
            "confidence": "high",
        },
        {
            "memory_id": "mem-conf-2",
            "memory_type": "project_constraint",
            "statement": "Batch confounder warning: sequencing_lane must be adjusted as a covariate in all DE runs.",
            "approved_by": "Prof. Lin",
            "confidence": "high",
        },
    ]
    review = CriticAgent().review(
        session_id="sess-dyn-critic",
        contract={"modality": "bulk_rna_seq", "study_type": "observational", "covariates": ["age"]},
        claims=[
            {
                "claim_id": "c-1",
                "statement": "SLC7A11 is downregulated while HMOX1 is upregulated.",
                "allowed_inference": "association",
            }
        ],
        de_results=de_df,
        groups={"control": 4, "treated": 4},
        memories=memories,
    )
    categories = {f.category for f in review.findings}
    assert "MEMORY_CONTRADICTION" in categories
    assert "UNADJUSTED_MEMORY_CONFOUNDER" in categories
    contradiction = next(f for f in review.findings if f.category == "MEMORY_CONTRADICTION")
    assert "SLC7A11" in contradiction.target_gene_or_claim


def test_runtime_adapter_injects_recalled_memories_note_cleanly() -> None:
    dummy_a1 = SimpleNamespace(
        use_tool_retriever=True,
        require_execution=False,
        execution_mode="run",
        env_id=None,
    )
    rs = BiomniRuntimeAdapter(a1_factory=lambda: dummy_a1, session_id="sess-mem-note")
    note = rs._format_user_preferences_note(
        {
            "recalled_memories": [
                {
                    "memory_id": "mem-1",
                    "memory_type": "semantic",
                    "confidence": "high",
                    "statement": "Donor smoking_status is a major confounder for airway CXCL8 expression.",
                }
            ]
        },
        active_skill_docs=[],
    )
    assert "Approved Scientific Memories" in note
    assert "smoking_status" in note


def test_signoff_protects_artifacts_and_preflight_supports_clinical_survival(tmp_path: Path) -> None:
    class DummyRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-1", "workspace_path": workspace_path}

    app = create_app(
        runtime_client_factory=lambda: DummyRuntimeClient(),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app)
    storage = app.state.storage

    # 1. Create project + upload clinical survival CSV and run preflight with single cohort file
    proj = client.post("/api/v1/projects", json={"title": "LUAD Survival Study"}).json()
    cohort_bytes = (
        "patient_id,os_months,os_event,arm\n"
        + "\n".join(
            f"PT{i:02d},{8 + i * 1.5:.1f},{1 if i < 14 else 0},{'Combo' if i % 2 == 0 else 'Mono'}" for i in range(24)
        )
        + "\n"
    ).encode("utf-8")
    up = client.post(
        f"/api/v1/projects/{proj['id']}/files/upload?filename=luad_survival_cohort.csv&overwrite=true",
        content=cohort_bytes,
        headers={"Content-Type": "text/csv"},
    )
    assert up.status_code in {200, 201}, up.text
    up_json = up.json()
    f_id = up_json["file"]["id"] if "file" in up_json else up_json["id"]

    pf = client.post(
        f"/api/v1/projects/{proj['id']}/study-preflight",
        json={
            "modality": "clinical_survival",
            "study_type": "clinical",
            "matrix_project_file_id": f_id,
            "metadata_project_file_id": f_id,
            "condition_col": "arm",
            "contrast": ["Combo", "Mono"],
        },
    )
    assert pf.status_code == 200, pf.text
    pf_body = pf.json()
    assert pf_body["ready_to_launch"] is True
    assert any(c["check_name"] == "survival_events_per_variable" for c in pf_body["checks"])

    # 2. Create governed session with result artifact, sign off, verify 409 artifact delete protection & dossier ZIP
    sess = client.post(
        "/api/v1/sessions",
        json={"session_id": "sess-signoff-guard", "title": "Signed Survival Session", "project_id": proj["id"]},
    ).json()
    sess_ws = tmp_path / (sess["workspace_path"] or sess["id"])
    sess_ws.mkdir(parents=True, exist_ok=True)
    run_id = "run-surv-signed"
    in_file = sess_ws / "clinical_cohort.csv"
    in_file.write_bytes(cohort_bytes)
    run_art_dir = sess_ws / ".artifacts" / run_id
    run_art_dir.mkdir(parents=True, exist_ok=True)
    res_file = run_art_dir / "cox_results.csv"
    res_file.write_text(
        "term,hazard_ratio,ci_lower,ci_upper,p_value,padj\nCombo_vs_Mono,0.48,0.25,0.91,0.014,0.014\n",
        encoding="utf-8",
    )

    storage.add_file("sess-signoff-guard", _stored_file("file-cohort", in_file, sess_ws), kind="file")
    art_stored = _stored_file("artifact-cox", res_file, sess_ws)
    storage.add_file("sess-signoff-guard", art_stored, kind="artifact")

    session_obj = storage.get_session("sess-signoff-guard")
    assert session_obj is not None
    contract = ensure_session_contract(storage, session_obj, "Clinical Cox survival analysis of Combo vs Mono")
    storage.create_run(RunRecord(id=run_id, session_id="sess-signoff-guard"))
    storage.append_event(
        EventRecord(
            event_id="ev-cox-signed",
            run_id=run_id,
            session_id="sess-signoff-guard",
            sequence=1,
            type="artifact_created",
            payload={"metadata": art_stored.to_dict()},
        )
    )
    evidence = finalize_session_governance(storage, "sess-signoff-guard", workspace_dir=sess_ws, run_id=run_id)
    assert evidence is not None
    report = (
        ScientificReportGenerator()
        .generate(
            session_id="sess-signoff-guard",
            contract=contract,
            manifest=evidence["manifest"],
            validation_results=evidence["validation_results"],
            claims=evidence["claims"],
            critic_review=evidence["critic_review"],
        )
        .to_dict()
    )
    report["run_id"] = run_id
    storage.save_run_snapshot(
        "sess-signoff-guard",
        run_id,
        key="governance",
        snapshot={**evidence, "report": report},
    )
    storage.complete_run("sess-signoff-guard", run_id, status="completed")

    sign_resp = client.post(
        "/api/v1/sessions/sess-signoff-guard/signoff",
        json={
            "run_id": run_id,
            "signer_name": "Prof. Chen",
            "signer_role": "Principal Investigator",
            "decision": "APPROVED_FOR_PUBLICATION",
            "review_notes": "Verified proportional hazards and censoring balance.",
        },
    )
    assert sign_resp.status_code == 200, sign_resp.text
    sig_hash = sign_resp.json()["signoff"]["signature_hash"]
    assert len(sig_hash) == 64

    # Deleting an artifact referenced by a signed run must be blocked with 409
    del_resp = client.delete(f"/api/v1/sessions/sess-signoff-guard/artifacts/{art_stored.id}")
    assert del_resp.status_code == 409
    assert "ScientistSignoff" in del_resp.json()["detail"]

    # Export Research Dossier ZIP and verify contents
    dossier_resp = client.get(f"/api/v1/sessions/sess-signoff-guard/export-dossier?run_id={run_id}")
    assert dossier_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(dossier_resp.content), "r") as zf:
        names = set(zf.namelist())
        assert {"REPORT.html", "METADATA.json", "CHECKSUMS.sha256", "environment_lock.json"}.issubset(names)
        report_html = zf.read("REPORT.html").decode("utf-8")
        assert sig_hash in report_html
        assert "Prof. Chen" in report_html
        assert "environment_lock.json" in report_html
        assert "Tabular Statistical Result" in report_html
        assert " B</td>" in report_html or " KB</td>" in report_html


def test_tsv_inputs_single_table_survival_and_integer_proteomics_index(tmp_path: Path) -> None:
    from biomni.governance.contract import StudyDesign
    from services.fusion_api.app.governance_pipeline import prepare_confirmed_design
    from services.fusion_api.app.main_models import ChatSession

    # 1. Proteomics gate handles integer metadata index without KeyError
    abund = pd.DataFrame(
        {"101": [12.0, None], "102": [11.5, 9.2], "103": [24.0, 21.0], "104": [23.5, 20.1]},
        index=["PROT_A", "PROT_B"],
    )
    meta_int = pd.DataFrame({"condition": ["ctrl", "ctrl", "trt", "trt"]}, index=[101, 102, 103, 104])
    prot_res = DeterministicGateRunner.validate_proteomics_metabolomics_inputs(
        abundance=abund,
        metadata=meta_int,
        condition_col="condition",
    )
    assert not DeterministicGateRunner.has_hard_failure(prot_res)

    # 2. TSV matrix + metadata pass prepare_confirmed_design and finalize_session_governance
    app = create_app(workspace_root=str(tmp_path))
    storage = app.state.storage
    ws = tmp_path / "sess-tsv-surv"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "counts.tsv").write_text(
        "gene\ts1\ts2\ts3\ts4\nEGFR\t10\t12\t90\t95\nTP53\t40\t42\t38\t41\n",
        encoding="utf-8",
    )
    (ws / "meta.tsv").write_text(
        "sample\tcondition\ns1\tctrl\ns2\tctrl\ns3\ttrt\ns4\ttrt\n",
        encoding="utf-8",
    )
    (ws / "cohort.tsv").write_text(
        "patient\tos_months\tos_event\tarm\tstage\n"
        "p1\t14\t1\tCombo\tII\np2\t22\t0\tCombo\tII\np3\t18\t1\tCombo\tIII\n"
        "p4\t6\t1\tMono\tII\np5\t8\t1\tMono\tIII\np6\t9\t1\tMono\tIII\n",
        encoding="utf-8",
    )
    sess = ChatSession(id="sess-tsv-surv", workspace_path="sess-tsv-surv")
    storage.save_session(sess)
    f_counts = _stored_file("f-counts-tsv", ws / "counts.tsv", ws)
    f_meta = _stored_file("f-meta-tsv", ws / "meta.tsv", ws)
    f_cohort = _stored_file("f-cohort-tsv", ws / "cohort.tsv", ws)
    for item in (f_counts, f_meta, f_cohort):
        storage.add_file("sess-tsv-surv", item, kind="file")
    sess = storage.get_session("sess-tsv-surv")
    assert sess is not None

    confirmed_tsv = prepare_confirmed_design(
        StudyDesign(
            modality="bulk_rna_seq",
            matrix_file_id="f-counts-tsv",
            metadata_file_id="f-meta-tsv",
            condition_col="condition",
            contrast=("trt", "ctrl"),
        ),
        sess,
        ws,
        user_id="u-tsv",
    )
    ensure_session_contract(storage, sess, "Bulk RNA TSV check", confirmed_design=confirmed_tsv)
    ev_tsv = finalize_session_governance(storage, "sess-tsv-surv", workspace_dir=ws)
    assert ev_tsv is not None
    assert ev_tsv["manifest"]["validation_status"] == "PASSED"

    # 3. Single-table clinical_survival cohort (matrix_file_id == metadata_file_id) passes end-to-end
    confirmed_surv = prepare_confirmed_design(
        StudyDesign(
            modality="clinical_survival",
            matrix_file_id="f-cohort-tsv",
            metadata_file_id="f-cohort-tsv",
            condition_col="arm",
            contrast=("Combo", "Mono"),
            covariates=["stage"],
        ),
        sess,
        ws,
        user_id="u-tsv",
    )
    ensure_session_contract(storage, sess, "Clinical survival TSV check", confirmed_design=confirmed_surv)
    ev_surv = finalize_session_governance(storage, "sess-tsv-surv", workspace_dir=ws)
    assert ev_surv is not None
    assert ev_surv["manifest"]["validation_status"] == "PASSED"
    assert any(
        v["check_name"] == "survival_time_event_integrity" and v["passed"] for v in ev_surv["validation_results"]
    )
