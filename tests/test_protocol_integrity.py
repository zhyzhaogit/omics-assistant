"""Regression checks for protocol input provenance and scientific failure handling."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.executor_client import ExecutorClient
from scripts.replay_dossier import replay_dossier
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.governance_pipeline import _clinical_model
from services.fusion_api.app.main import create_app
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG, seed_demo_cohort, stage_scripts
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters

BULK = "dual_engine_consensus_deg"
SINGLE = "scanpy_scrna_qc_annotation"
CLINICAL = "clinical_survival_cox_km"
CHEM = "target_chembl_rdkit_screening"


def prepare_demo(tmp_path, monkeypatch, protocol, **overrides):
    monkeypatch.chdir(tmp_path)
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == protocol)
    params = validate_parameters(spec, overrides)
    files = seed_demo_cohort(protocol, tmp_path)
    params.update(matrix_path=files[0][0], metadata_path=files[-1][0])
    Path(".protocol_params.json").write_text(json.dumps(params))
    return params


def run_stage(protocol, index):
    language, code = stage_scripts(protocol)[index]
    assert language == "python"
    exec(compile(code, f"{protocol}:{index}", "exec"), {})


def test_invalid_launch_creates_no_session(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path), executor_client_factory=object))
    before = client.get("/api/v1/sessions").json()["sessions"]
    for protocol, body in [
        (BULK, {}),
        (BULK, {"use_demo_cohort": "true"}),
        (BULK, {"use_demo_cohort": False}),
        (BULK, {"use_demo_cohort": False, "matrix_project_file_id": "a"}),
        (SINGLE, {"matrix_project_file_id": "a", "metadata_project_file_id": "a"}),
        (CHEM, {"use_demo_cohort": True, "matrix_project_file_id": "a"}),
        (CLINICAL, {"use_demo_cohort": False, "metadata_project_file_id": "a"}),
        (BULK, {"use_demo_cohort": True, "parameters": {"fdr_threshold": 0}}),
    ]:
        response = client.post(f"/api/v1/protocols/{protocol}/launch", json=body)
        assert response.status_code == 422, response.text
    assert client.get("/api/v1/sessions").json()["sessions"] == before


def test_launch_freezes_executed_inputs_and_replays_downloaded_dossier(tmp_path):
    runner = TestClient(create_executor_app(workspace_root=str(tmp_path)))

    def transport(method, url, *, json=None, **kwargs):
        response = runner.request(method, url.removeprefix("http://executor"), json=json)
        response.raise_for_status()
        return response.json()

    executor = ExecutorClient("http://executor", transport=transport)
    app = create_app(workspace_root=str(tmp_path), executor_client_factory=lambda: executor)
    with TestClient(app) as client:
        response = client.post(
            f"/api/v1/protocols/{CLINICAL}/launch",
            json={"use_demo_cohort": True, "run_synchronously": True, "parameters": {"covariates": "age"}},
        )
        assert response.status_code == 200, response.text
        launch = response.json()
        session_id, run_id = launch["session_id"], launch["run_id"]
        run = app.state.storage.get_run(session_id, run_id)
        assert run.status == "completed", run.error_summary
        receipt = run.metadata["protocol_execution"]
        assert receipt["parameters"]["covariates"] == "age"
        assert receipt["inputs"] and all(item["sha256"] for item in receipt["inputs"])
        assert receipt["environment"]["packages"]["lifelines"]
        for stage, (lang, script) in zip(receipt["stages"], stage_scripts(CLINICAL), strict=True):
            assert stage["language"] == lang
            assert stage["ok"] and stage["code"] == script
            assert stage["code_sha256"] == sha256(script.encode()).hexdigest()
        with pytest.raises(ValueError, match="already exists"):
            app.state.storage.save_run_snapshot(session_id, run_id, key="protocol_execution", snapshot=receipt)
        response = client.get(f"/api/v1/sessions/{session_id}/export-dossier", params={"run_id": run_id})
        assert response.status_code == 200, response.text
        archive = tmp_path / "protocol.zip"
        archive.write_bytes(response.content)
        with ZipFile(archive) as zf:
            manifest = json.loads(zf.read("METADATA.json"))
            assert manifest["reproducibility"]["status"] == "complete", manifest["reproducibility"]
            assert manifest["use_demo_cohort"] is True
            assert manifest["governance"]["contract"]["covariates"] == ["age"]
        assert replay_dossier(archive)["status"] == "verified"


def test_successful_exit_without_a_required_result_cannot_publish_a_report(tmp_path):
    executor = SimpleNamespace(
        execute=lambda **kwargs: SimpleNamespace(
            ok=True, exit_code=0, stdout="", stderr="", timed_out=False, cancelled=False
        )
    )
    app = create_app(workspace_root=str(tmp_path), executor_client_factory=lambda: executor)
    with TestClient(app) as client:
        result = client.post(
            f"/api/v1/protocols/{CLINICAL}/launch", json={"use_demo_cohort": True, "run_synchronously": True}
        ).json()
        run = app.state.storage.get_run(result["session_id"], result["run_id"])
        assert run.status == "failed"
        assert "cohort_baseline_summary.csv" in run.error_summary
        assert not run.metadata["protocol_execution"]["stages"][0]["ok"]
        assert "governance" not in run.metadata


@pytest.mark.parametrize(
    ("protocol", "params"),
    [
        (BULK, {"fdr_threshold": 1.1}),
        (BULK, {"log2fc_threshold": -1}),
        (BULK, {"log2fc_threshold": "nan"}),
        (BULK, {"test_level": "control"}),
        (BULK, {"matrix_path": "other.csv"}),
        (SINGLE, {"max_mt_pct": 101}),
        (SINGLE, {"min_genes": 1.5}),
        (SINGLE, {"donor_col": " "}),
        (CLINICAL, {"covariates": "age,age"}),
        (CHEM, {"max_lipinski_violations": False}),
        (CHEM, {"max_mw": "inf"}),
        (CHEM, {"min_qed": 1.01}),
    ],
)
def test_invalid_parameters(protocol, params):
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == protocol)
    with pytest.raises(ValueError):
        validate_parameters(spec, params)


@pytest.mark.parametrize("failure", ["exception", "not_found", "no_output"])
def test_r_failure_stops_consensus(tmp_path, failure):
    languages = []

    def execute(*, language, **kwargs):
        languages.append(language)
        if language == "python":
            results = Path(kwargs["workspace_path"]) / "results"
            results.mkdir()
            for filename in ("sample_qc.csv", "py_de_results.csv"):
                (results / filename).write_text("fixture")
        if language == "r" and failure == "exception":
            raise RuntimeError("R unavailable")
        missing = language == "r" and failure == "not_found"
        return SimpleNamespace(
            ok=not missing,
            exit_code=127 if missing else 0,
            stdout="",
            stderr="Rscript not found" if missing else "",
            timed_out=False,
            cancelled=False,
        )

    executor = SimpleNamespace(execute=execute)
    if failure == "exception":
        fences = []
        confirmed = False

        def cancel_run(run_id, *, fence):
            fences.append((run_id, fence))
            return {"accepted": True, "terminated": confirmed or not run_id.endswith("-s2"), "namespace_reset": False}

        executor.cancel_run = cancel_run
    client = TestClient(create_app(workspace_root=str(tmp_path), executor_client_factory=lambda: executor))
    response = client.post(
        f"/api/v1/protocols/{BULK}/launch", json={"use_demo_cohort": True, "run_synchronously": True}
    )
    assert response.status_code == 200, response.text
    result = response.json()
    if failure == "exception":
        sid, rid = result["session_id"], result["run_id"]
        storage = client.app.state.storage
        assert result["status"] == "running" and storage.has_cancellation_request(sid, rid)
        assert languages == ["python", "r"]
        assert fences == [(f"{rid}-s{i}", True) for i in (1, 2, 3)]
        first, second = storage.get_run(sid, rid).metadata["protocol_execution"]["stages"]
        assert first["ok"] is True and second["execution_uncertain"] is True
        assert not storage.get_session(sid).artifacts
        events = storage.list_events(sid, rid)
        assert [e.metadata["language"] for e in events if e.type == "execution_completed"] == ["python"]
        assert not any(e.type in {"error", "run_cancelled", "done", "final_answer"} for e in events)

        confirmed = True
        detail = client.get(f"/api/v1/sessions/{sid}/runs/{rid}").json()
        assert detail["run"]["status"] == "cancelled"
        assert [e["type"] for e in detail["events"][-2:]] == ["run_cancelled", "done"]
        assert detail["events"][-1]["metadata"]["ok"] is False
        return
    assert result["status"] == "failed"
    assert languages == ["python", "r"]
    events = client.get(f"/api/v1/sessions/{result['session_id']}/runs/{result['run_id']}").json()["events"]
    completed = [e["metadata"] for e in events if e["type"] == "execution_completed"]
    assert completed[-1]["language"] == "r"
    assert completed[-1]["ok"] is False
    assert not any(e["type"] == "final_answer" for e in events)


def test_consensus_requires_matching_r_results(tmp_path, monkeypatch):
    prepare_demo(tmp_path, monkeypatch, BULK, log2fc_threshold=0)
    run_stage(BULK, 0)
    with pytest.raises(FileNotFoundError):
        run_stage(BULK, 2)
    Path("results/r_de_results.csv").write_text("gene,log2FoldChange_r,pvalue_r,padj_r\nOTHER,1,0.1,0.1\n")
    with pytest.raises(ValueError, match="same genes"):
        run_stage(BULK, 2)
    assert not Path("consensus_de_results.csv").exists()
    assert not Path("results/validation_primers.json").exists()


@pytest.mark.parametrize("problem", ["missing", "unbalanced", "shared", "filtered"])
def test_replication_required_after_qc(tmp_path, monkeypatch, problem):
    params = prepare_demo(tmp_path, monkeypatch, SINGLE)
    obs = pd.read_csv(params["metadata_path"])
    if problem == "missing":
        obs = obs.drop(columns="donor_id")
    elif problem == "unbalanced":
        obs.loc[obs.condition == "control", "donor_id"] = "D1"
    elif problem == "shared":
        obs.loc[0, "donor_id"] = "D4"
    else:
        obs.loc[obs.donor_id.isin(["D1", "D2"]), "pct_counts_mt"] = 90
    obs.to_csv(params["metadata_path"], index=False)
    with pytest.raises(ValueError, match="donor"):
        run_stage(SINGLE, 0)
    assert not Path("results/scrna_pseudobulk_de_results.csv").exists()


@pytest.mark.parametrize("sep,extension", [(",", "csv"), ("\t", "tsv")])
def test_clinical_rejects_duplicate_event_before_pandas_renames_it(tmp_path, monkeypatch, sep, extension):
    params = prepare_demo(tmp_path, monkeypatch, CLINICAL, covariates="")
    path = Path(f"cohort.{extension}")
    params["metadata_path"] = str(path)
    Path(".protocol_params.json").write_text(json.dumps(params))
    table = 'id,os_months,os_event,"os_event",treatment_arm\np1,2,1,0,A\np2,4,1,0,B\n'
    path.write_text("   \n" + table.replace(",", sep), encoding="utf-8-sig")
    with pytest.raises(ValueError, match="distinct"):
        run_stage(CLINICAL, 0)
    assert not Path("results/cohort_baseline_summary.csv").exists()
    assert not Path(".scratch/clinical_model.csv").exists()


@pytest.mark.parametrize("value", ["1.0000000000000001", "1e-999"])
def test_clinical_requires_exact_binary_events(tmp_path, monkeypatch, value):
    params = prepare_demo(tmp_path, monkeypatch, CLINICAL, covariates="")
    path = Path(params["metadata_path"])
    path.write_text(f"id,os_months,os_event,treatment_arm\np1,2,{value},A\np2,4,1,B\n")
    with pytest.raises(ValueError, match="binary"):
        run_stage(CLINICAL, 0)


@pytest.mark.parametrize("arms", [("A", "B", "C"), ("01", "02", "03"), ("01", "1", "02")])
def test_clinical_preserves_arm_labels(tmp_path, monkeypatch, arms):
    params = prepare_demo(tmp_path, monkeypatch, CLINICAL, covariates="")
    Path(params["metadata_path"]).write_text(
        "id,os_months,os_event,treatment_arm\n"
        + "".join(f"p{i},{i + 1},{int(i % 4 != 0)},{arms[i % 3]}\n" for i in range(30))
    )
    run_stage(CLINICAL, 0)
    summary = pd.read_csv("results/cohort_baseline_summary.csv", dtype={"treatment_arm": str})
    assert dict(zip(summary.treatment_arm, summary.n_patients, strict=True)) == dict.fromkeys(arms, 10)
    manifest_data = _clinical_model(Path(params["metadata_path"]), {**params, "covariates": []})
    assert manifest_data.treatment_arm.value_counts().to_dict() == dict.fromkeys(arms, 10)
    run_stage(CLINICAL, 1)
    terms = pd.read_csv("results/cox_hazard_ratios.csv").covariate
    assert sorted(terms) == [f"treatment_arm_{arm}" for arm in sorted(arms)[1:]]


def test_distinct_clinical_patient_ids_survive_csv_type_inference(tmp_path, monkeypatch):
    params = prepare_demo(tmp_path, monkeypatch, CLINICAL, covariates="")
    path = Path(params["metadata_path"])
    path.write_text("id,os_months,os_event,treatment_arm\n01,2,1,A\n1,4,1,B\n")
    run_stage(CLINICAL, 0)
    model = _clinical_model(path, {**params, "covariates": []})
    assert list(model.index) == ["01", "1"]


def test_cox_adjustment_preserves_ties_and_never_lowers_a_p_value(tmp_path, monkeypatch):
    import lifelines

    prepare_demo(tmp_path, monkeypatch, CLINICAL)
    run_stage(CLINICAL, 0)
    summary = pd.DataFrame(
        {
            "exp(coef)": [1.0] * 3,
            "exp(coef) lower 95%": [0.8] * 3,
            "exp(coef) upper 95%": [1.2] * 3,
            "p": [0.7, 0.02, 0.02],
        },
        index=["arm", "age", "stage"],
    )
    fitted = SimpleNamespace(fit=lambda *args, **kwargs: None, summary=summary)
    monkeypatch.setattr(lifelines, "CoxPHFitter", lambda **kwargs: fitted)
    run_stage(CLINICAL, 1)
    table = pd.read_csv("results/cox_hazard_ratios.csv", float_precision="round_trip")
    assert (table.padj >= table.p_value).all()
    assert list(table.padj) == pytest.approx([0.03, 0.03, 0.7])


def test_clinical_rejects_missing_arm_in_both_stages(tmp_path, monkeypatch):
    params = prepare_demo(tmp_path, monkeypatch, CLINICAL, covariates="")
    table = "id,os_months,os_event,treatment_arm\np1,2,1,A\np2,4,1,B\np3,6,0,NA\n"
    Path(params["metadata_path"]).write_text(table)
    with pytest.raises(ValueError, match="complete model columns"):
        run_stage(CLINICAL, 0)
    Path(".scratch").mkdir(exist_ok=True)
    Path(".scratch/clinical_model.csv").write_text(table)
    with pytest.raises(ValueError, match="nonempty arms"):
        run_stage(CLINICAL, 1)


def test_cox_fit_failure_is_terminal(tmp_path, monkeypatch):
    from lifelines import CoxPHFitter

    def fail_fit(*args, **kwargs):
        raise RuntimeError("fit failed")

    prepare_demo(tmp_path, monkeypatch, CLINICAL)
    monkeypatch.setattr(CoxPHFitter, "fit", fail_fit)
    run_stage(CLINICAL, 0)
    with pytest.raises(RuntimeError, match="fit failed"):
        run_stage(CLINICAL, 1)
    assert not Path("results/cox_hazard_ratios.csv").exists()


@pytest.mark.parametrize(
    ("protocol", "output"),
    [
        (SINGLE, "scrna_pseudobulk_de_results.csv"),
        (CLINICAL, "cox_hazard_ratios.csv"),
        (CHEM, "compound_screen_results.csv"),
    ],
)
def test_python_demos(tmp_path, monkeypatch, protocol, output):
    prepare_demo(tmp_path, monkeypatch, protocol)
    run_stage(protocol, 0)
    run_stage(protocol, 1)
    result = pd.read_csv(Path("results") / output)
    assert not result.empty
    if protocol == CHEM:
        assert set(result.target_gene) == {"EGFR"}
        assert Path("results/tanimoto_similarity_ranking.csv").stat().st_size
    elif protocol == CLINICAL:
        assert set(result.covariate) == {"age", "stage_numeric", "treatment_arm_Targeted_Combo"}
    else:
        assert result.padj.between(0, 1).all()


@pytest.mark.parametrize("value", ["1.0000000000000001", "1e-999"])
def test_bulk_rejects_fractional_counts_before_float_rounding(tmp_path, monkeypatch, value):
    params = prepare_demo(tmp_path, monkeypatch, BULK)
    path = Path(params["matrix_path"])
    counts = pd.read_csv(path, dtype=str)
    counts.iloc[0, 1] = value
    counts.to_csv(path, index=False)
    with pytest.raises(ValueError, match="integer counts"):
        run_stage(BULK, 0)


def test_counts_cannot_wrap_to_a_positive_library_size(tmp_path, monkeypatch):
    params = prepare_demo(tmp_path, monkeypatch, BULK)
    Path(params["metadata_path"]).write_text("id,condition\na,treated\nb,treated\nc,control\nd,control\n")
    Path(params["matrix_path"]).write_text("gene,a,b,c,d\n" + "".join(f"g{i},{2**62 + 1},1,2,3\n" for i in range(4)))
    with pytest.raises(ValueError, match="exact"):
        run_stage(BULK, 0)
    assert not Path("results/sample_qc.csv").exists()


def test_bulk_bh_lower_bound(tmp_path, monkeypatch):
    params = prepare_demo(tmp_path, monkeypatch, BULK)
    Path(params["metadata_path"]).write_text("id,condition\na,treated\nb,treated\nc,control\nd,control\n")
    Path(params["matrix_path"]).write_text("gene,a,b,c,d\nA,18,9,14,10\nB,6,9,8,12\nC,7,13,16,9\n")
    run_stage(BULK, 0)
    table = pd.read_csv("results/py_de_results.csv", float_precision="round_trip")
    assert (table.padj >= table.pvalue).all()
    assert table.iloc[-1].padj == table.iloc[-1].pvalue


def test_bulk_requires_exactly_one_sample_axis(tmp_path, monkeypatch):
    params = prepare_demo(tmp_path, monkeypatch, BULK)
    Path(params["metadata_path"]).write_text("id,condition\nd,treated\nc,treated\nb,control\na,control\n")
    matrix = Path(params["matrix_path"])
    matrix.write_text("id,a,b,c,d\na,1,2,3,4\nb,4,3,2,1\nc,1,3,2,5\nd,2,1,1,2\n")
    with pytest.raises(ValueError, match="Both matrix axes"):
        run_stage(BULK, 0)
    assert not Path("results/py_de_results.csv").exists()
    matrix.write_text("id,W,X,Y,Z\na,1e0,2.0,3,4\nb,4,3,2,1\nc,1,3,2,5\nd,2,1,1,2\n")
    run_stage(BULK, 0)
    qc = pd.read_csv("results/sample_qc.csv")
    assert qc.sample_id.tolist() == list("abcd")
    assert qc.library_size.tolist() == [10, 10, 11, 6]


@pytest.mark.parametrize("problem", ["negative", "mismatch", "unreplicated"])
def test_invalid_bulk_inputs_stop_before_testing(tmp_path, monkeypatch, problem):
    params = prepare_demo(tmp_path, monkeypatch, BULK)
    counts = pd.read_csv(params["matrix_path"])
    if problem == "negative":
        counts.iloc[0, 1] = -1
    elif problem == "mismatch":
        counts = counts.rename(columns={"ctrl_1": "unknown"})
    else:
        metadata = pd.read_csv(params["metadata_path"])
        metadata.loc[1:3, "condition"] = "other"
        metadata.to_csv(params["metadata_path"], index=False)
    counts.to_csv(params["matrix_path"], index=False)
    with pytest.raises(ValueError):
        run_stage(BULK, 0)
    assert not Path("results/py_de_results.csv").exists()


def test_no_hits_do_not_imply_perfect_concordance(tmp_path, monkeypatch):
    prepare_demo(tmp_path, monkeypatch, BULK, log2fc_threshold=0)
    Path("results").mkdir()
    Path("results/py_de_results.csv").write_text("gene,baseMean,log2FoldChange,pvalue,padj\nA,10,0.5,0.7,0.7\n")
    Path("results/r_de_results.csv").write_text("gene,log2FoldChange_r,pvalue_r,padj_r\nA,0.5,0.8,0.8\n")
    run_stage(BULK, 2)
    metrics = json.loads(Path("consensus_metrics.json").read_text())
    assert metrics["log2fc_threshold"] == 0
    assert metrics["jaccard_index"] is None
    assert metrics["log2fc_pearson_r"] is None
    assert metrics["consensus_sig_count"] == 0
    assert not Path("results/validation_primers.json").exists()
