"""Run catalog scripts offline and govern their frozen, run-scoped outputs."""

import json
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from services.fusion_api.app.artifact_helpers import _reconcile_workspace_artifacts, _workspace_file_snapshot
from services.fusion_api.app.governance_pipeline import finalize_session_governance
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredFile
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG, seed_demo_cohort, stage_scripts
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters
from services.fusion_api.app.protocol_catalog.execution import execute_stages
from services.fusion_api.app.storage import SQLiteFusionStorage

PROTOCOL = "scanpy_scrna_qc_annotation"


def _execute(*, code, **kwargs):
    stdout = StringIO()
    with redirect_stdout(stdout):
        exec(code, {"__name__": "__biomni_session__"})
    return SimpleNamespace(ok=True, stdout=stdout.getvalue(), stderr="", exit_code=0, timed_out=False, cancelled=False)


@pytest.mark.parametrize("role", ["donor_col", "condition_col"])
@pytest.mark.parametrize("column", ["total_counts", "n_genes_by_counts", "pct_counts_mt", "predicted_doublet"])
def test_embedded_qc_rejects_renamed_design_column(tmp_path, monkeypatch, role, column):
    monkeypatch.chdir(tmp_path)
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == PROTOCOL)
    params = validate_parameters(spec, {})
    files = seed_demo_cohort(PROTOCOL, tmp_path)
    params.update(matrix_path=files[0][0], metadata_path=files[1][0])
    obs = pd.read_csv(params["metadata_path"]).drop(columns=[column], errors="ignore")
    obs.rename(columns={params[role]: column}).to_csv(params["metadata_path"], index=False)
    params[role] = column
    Path(".protocol_params.json").write_text(json.dumps(params))

    with pytest.raises(ValueError, match=f"{role}.*{column}"):
        _execute(code=stage_scripts(PROTOCOL)[0][1])
    assert not Path("results/scrna_filtered_obs.csv").exists()
    assert not Path("results/scrna_filtered_counts.csv").exists()


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("ambiguous", "Both matrix axes"),
        ("cell", "Duplicate cell"),
        ("gene", "Duplicate cell or gene"),
        ("predicted_doublet ", "exact QC column name"),
        ("PCT_COUNTS_MT", "exact QC column name"),
    ],
)
def test_ambiguous_single_cell_inputs_stop_before_qc(tmp_path, monkeypatch, case, message):
    monkeypatch.chdir(tmp_path)
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == PROTOCOL)
    params = validate_parameters(spec, {"min_genes": 1})
    params.update(matrix_path="counts.csv", metadata_path="obs.csv")
    Path(".protocol_params.json").write_text(json.dumps(params))
    cells = ["a", "a " if case == "cell" else "b", "c", "d"]
    genes = cells if case == "ambiguous" else ["MT-X", "MT-X " if case == "gene" else "Y"]
    counts = pd.DataFrame([[1, 2, 3, 4], [10, 20, 30, 40]] * (len(genes) // 2), index=genes, columns=cells)
    obs = pd.DataFrame({"condition": ["A", "A", "B", "B"], "donor_id": list("1234")}, index=cells)
    if case == "PCT_COUNTS_MT":
        obs[case] = 95
    else:
        obs["pct_counts_mt"] = 0
    if case == "predicted_doublet ":
        obs[case] = True
    counts.to_csv("counts.csv")
    obs.to_csv("obs.csv")
    with pytest.raises(ValueError, match=message):
        _execute(code=stage_scripts(PROTOCOL)[0][1])
    assert not Path("results/scrna_filtered_obs.csv").exists()


def test_transposed_counts_align_shuffled_cells_by_literal_id(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == PROTOCOL)
    params = validate_parameters(spec, {"min_genes": 1})
    params.update(matrix_path="counts.tsv", metadata_path="obs.csv")
    Path(".protocol_params.json").write_text(json.dumps(params))
    Path("counts.tsv").write_text("cell\tMT-X\tY\n01\t1\t9\n1\t1\t10\n03\t1\t11\n04\t1\t12\n")
    Path("obs.csv").write_text("cell,condition,donor_id\n04,B,D4\n1,A,D2\n01,A,D1\n03,B,D3\n")
    _execute(code=stage_scripts(PROTOCOL)[0][1])
    obs = pd.read_csv("results/scrna_filtered_obs.csv", dtype=str)
    assert obs["donor_id"].tolist() == ["D1", "D2", "D3", "D4"]
    assert obs["total_counts"].tolist() == ["10", "11", "12", "13"]


def _run(tmp_path, monkeypatch, case):
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="local", workspace_path="local")
    storage.save_session(session)
    workspace = tmp_path / session.id
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == PROTOCOL)
    params = validate_parameters(spec, {})
    files = seed_demo_cohort(PROTOCOL, workspace)
    params.update(matrix_path=files[0][0], metadata_path=files[1][0])
    obs = pd.read_csv(params["metadata_path"])
    if case == "donors":
        obs.loc[obs.donor_id.isin(["D3", "D6"]), "pct_counts_mt"] = 30
    elif case == "doublets":
        obs["predicted_doublet"] = obs.index % 2 == 0
    elif case == "computed":
        obs = obs.drop(columns="pct_counts_mt")
    elif case == "near_qc_names":
        obs = obs.rename(columns={"donor_id": "total_counts_id", "condition": "n_genes_by_counts_group"})
        params.update(donor_col="total_counts_id", condition_col="n_genes_by_counts_group")
        obs["total_counts"] = obs["n_genes_by_counts"] = 0
    elif case == "percent":
        obs["pct_counts_mt"] = 0.5
        obs["condition"] = obs.condition.replace({"control": "Z", "stimulated": "A"})
        obs = obs.rename(columns={"condition": "allocation", "donor_id": "unit"})
        params.update(condition_col="allocation", donor_col="unit")
    obs.to_csv(params["metadata_path"], index=False)
    inputs = []
    for name, _ in files:
        data = Path(name).read_bytes()
        item = StoredFile(Path(name).stem, Path(name).name, name, "text/csv", len(data), sha256(data).hexdigest())
        storage.add_file(session.id, item, kind="file")
        inputs.append(item.to_dict())
    Path(".protocol_params.json").write_text(json.dumps(params))
    before = _workspace_file_snapshot(tmp_path, session)
    run = RunRecord(id="current", session_id=session.id, metadata={"protocol_id": PROTOCOL, "parameters": params})
    storage.create_run(run)
    receipt = {
        "session_id": session.id,
        "run_id": run.id,
        "protocol_id": PROTOCOL,
        "parameters": params,
        "inputs": inputs,
        "environment": {},
        "stages": [],
    }
    summaries = execute_stages(
        spec,
        receipt,
        session=session,
        workspace=workspace,
        executor=SimpleNamespace(execute=_execute),
        is_cancelled=lambda: False,
        emit=lambda event: storage.append_next_event(EventRecord.from_event(session.id, run.id, event)),
    )
    if case == "hash":
        receipt["stages"][1]["code_sha256"] = "0" * 64
    storage.save_run_snapshot(session.id, run.id, key="protocol_execution", snapshot=receipt)
    filtered = Path("results/scrna_filtered_obs.csv")
    if case == "donor_mismatch":
        filtered.write_text(filtered.read_text().replace("D3", "D2"))
    elif case == "count_mismatch":
        path = Path("results/scrna_filtered_counts.csv")
        counts = pd.read_csv(path)
        counts.iloc[0, 1] += 1
        counts.to_csv(path, index=False)
    elif case == "result_mismatch":
        path = Path("results/scrna_pseudobulk_de_results.csv")
        de = pd.read_csv(path)
        de["log2FoldChange"] *= -1
        de.to_csv(path, index=False)
    _reconcile_workspace_artifacts(storage, session, tmp_path, before, run_id=run.id)
    filtered.write_text("later workspace data")
    events = storage.list_evidence_events(session.id, run.id)
    if case in {"session_id", "run_id"}:
        event = next(e for e in events if e.payload.get("metadata", {}).get("name") == filtered.name)
        setattr(event, case, "other")
    evidence = finalize_session_governance(
        storage,
        session.id,
        workspace,
        run_id=run.id,
        run_events=events,
        input_context={"inputs": inputs, "contract": {"modality": "single_cell"}, "confirmed_design": None},
        persist=False,
    )
    return evidence, summaries[-1]


@pytest.mark.parametrize(
    ("case", "cells"),
    [("donors", 30), ("doublets", 22), ("percent", 47), ("demo", 45), ("computed", 45), ("near_qc_names", 45)],
)
def test_retained_cohort_drives_report(tmp_path, monkeypatch, case, cells):
    evidence, summary = _run(tmp_path, monkeypatch, case)
    gates = {gate["check_name"]: gate for gate in evidence["validation_results"]}
    assert evidence["manifest"]["sample_count"] == cells, gates
    assert sum(evidence["manifest"]["groups"].values()) == cells
    assert gates["scrna_doublet_qc"]["details"]["doublet_fraction"] == 0
    assert gates["multiple_testing_control"]["passed"]
    (claim,) = evidence["claims"]
    markdown = evidence["report"]["markdown_content"]
    assert f"质控后细胞数**: {cells}" in markdown
    if case == "donors":
        gate = gates["scrna_donor_pseudoreplication"]
        assert gate["severity"] == "WARN"
        assert gate["details"]["donors_per_group"] == {"control": 2, "stimulated": 2}
        assert any(f["category"] == "UNDERPOWERED_DESIGN" for f in evidence["critic_review"]["findings"])
    elif case == "percent":
        assert gates["scrna_mitochondrial_qc"]["details"]["median_mt_pct"] == 0.5
        assert "Z_vs_A" in markdown and "Z vs A" in summary
    elif case in {"demo", "near_qc_names"}:
        assert gates["scrna_donor_pseudoreplication"]["details"]["donors_per_group"] == {"control": 3, "stimulated": 3}
        assert "16 genes with BH-adjusted p < 0.05" in summary
        assert "6 of these also meet |log2FC| >= 1" in summary
        assert claim["effect_summary"]["total_degs"] == 6
        assert "stimulated_vs_control" in markdown


@pytest.mark.parametrize(
    "case", ["run_id", "session_id", "donor_mismatch", "count_mismatch", "result_mismatch", "hash"]
)
def test_missing_or_inconsistent_run_evidence_rejects_findings(tmp_path, monkeypatch, case):
    evidence, _ = _run(tmp_path, monkeypatch, case)
    assert not evidence["claims"]
    assert any(g["severity"] == "HARD_FAIL" and not g["passed"] for g in evidence["validation_results"])
