"""Regression tests for protocol evidence submitted to Fusion governance."""

import hashlib
import json

import pytest

from services.fusion_api.app.artifact_helpers import _query_validation_primers
from services.fusion_api.app.governance_pipeline import (
    _parse_de_result,
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredFile
from services.fusion_api.app.protocol_catalog import stage_scripts
from services.fusion_api.app.storage import SQLiteFusionStorage


def _file(workspace, name, content):
    path = workspace / name
    path.write_text(content)
    return StoredFile(id=name, name=name, path=name, mime_type="text/csv", size_bytes=path.stat().st_size)


def _protocol_upload(workspace, name, content):
    uploads = workspace / "uploads"
    uploads.mkdir(exist_ok=True)
    item = _file(uploads, name, content)
    item.path = f"uploads/{name}"
    item.sha256 = hashlib.sha256((uploads / name).read_bytes()).hexdigest()
    return item


@pytest.mark.parametrize(
    "config",
    [
        '{"fdr_threshold":null}',
        '{"fdr_threshold":false}',
        '{"fdr_threshold":1.1}',
        '{"log2fc_threshold":"NaN"}',
        '{"log2fc_threshold":-1}',
        '{"log2fc_threshold":"invalid"}',
    ],
)
def test_invalid_thresholds_block_summary(tmp_path, config):
    table = _file(tmp_path, "de_results.csv", "gene,log2FoldChange,padj\nA,2,0.01\n")
    frame, summary, genes, error = _parse_de_result(table, tmp_path, parameters=json.loads(config))
    assert frame is None and summary is None and genes == []
    assert "thresholds" in error


def test_workspace_thresholds_ignored_and_explicit_zero_kept(tmp_path):
    table = _file(tmp_path, "de_results.csv", "gene,log2FoldChange,padj\nA,0,0.01\nB,-0.1,0.06\nC,0.2,0.1\n")
    (tmp_path / ".protocol_params.json").write_text('{"fdr_threshold":0.1,"log2fc_threshold":0}')
    _, summary, genes, error = _parse_de_result(table, tmp_path)
    assert error is None and summary["total_degs"] == 0 and not genes
    _, summary, genes, error = _parse_de_result(
        table, tmp_path, parameters={"fdr_threshold": 0.1, "log2fc_threshold": 0}
    )
    assert error is None
    assert (summary["total_degs"], summary["up"], summary["down"]) == (2, 0, 1)
    assert genes == ["B"]


@pytest.mark.parametrize(
    "failure",
    [
        None,
        "workspace",
        "wrong_run",
        "missing_threshold",
        "discordant",
        "no_hits",
        "constant",
        "fake_overlap",
        "fake_correlation",
        "missing_correlation",
        "fake_count",
        "fake_boolean",
        "fake_pvalue",
        "one_sided",
        "missing_completion",
        "bad_digest",
        "changed_output",
        "missing_r",
        "failed_r",
        "identical",
        "unit_p",
        "rounded_r",
        "bad_python_bh",
        "bad_r_bh",
        "underflow_r",
        "rounded_to_one",
        "r_fdr_crossing",
        "consensus_fdr_crossing",
        "uncertain_completion",
        "uncertain_stage",
        "contradictory_completion",
        "no_metrics",
        "forged",
        "bad_table",
        "bad_flag",
        "bad_receipt",
        "bad_threshold",
    ],
)
def test_dual_engine_requires_independent_current_run_evidence(tmp_path, failure):
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="protocol")
    storage.save_session(session)
    ensure_session_contract(storage, session, "bulk RNA-seq differential expression")
    inputs = []
    counts = "gene,a,b,c,d\nA,2,3,4,5\nB,9,8,7,6\n"
    if failure in {"constant", "fake_correlation"}:
        counts = "gene,a,b,c,d\nA,3,4,3,4\nB,8,7,8,7\n"
    for name, content in {
        "counts.csv": counts,
        "metadata.csv": "sample,condition\na,control\nb,control\nc,treated\nd,treated\n",
    }.items():
        item = _protocol_upload(tmp_path, name, content)
        storage.add_file(session.id, item, kind="file")
        inputs.append(item.to_dict())
    run = RunRecord(id="dual", session_id=session.id, metadata={"protocol_id": "dual_engine_consensus_deg"})
    stages = [
        {"language": lang, "code": code, "code_sha256": hashlib.sha256(code.encode()).hexdigest(), "ok": True}
        for lang, code in stage_scripts(run.metadata["protocol_id"])
    ]
    run.metadata["protocol_execution"] = {
        "protocol_id": run.metadata["protocol_id"],
        "run_id": run.id,
        "session_id": session.id,
        "inputs": inputs,
        "parameters": {
            "matrix_path": "uploads/counts.csv",
            "metadata_path": "uploads/metadata.csv",
            "condition_col": "condition",
            "test_level": "treated",
            "ref_level": "control",
            "fdr_threshold": 0.03,
            "log2fc_threshold": 0,
        },
        "stages": stages,
    }
    run.metadata["parameters"] = run.metadata["protocol_execution"]["parameters"].copy()
    if failure == "bad_receipt":
        stages[1]["ok"] = False
    if failure == "uncertain_stage":
        stages[1]["terminated"] = False
    if failure == "wrong_run":
        run.metadata["protocol_execution"]["run_id"] = "another-run"
    if failure == "missing_threshold":
        del run.metadata["protocol_execution"]["parameters"]["fdr_threshold"]
    if failure == "workspace":
        receipt = run.metadata.pop("protocol_execution")
        (tmp_path / ".protocol_params.json").write_text(json.dumps(receipt["parameters"]))
    storage.create_run(run)

    def emit(kind, metadata):
        storage.append_next_event(
            EventRecord(
                event_id=f"{kind}-{metadata.get('action_id', metadata.get('id'))}",
                session_id=session.id,
                run_id=run.id,
                sequence=0,
                type=kind,
                metadata=metadata,
                payload={"metadata": metadata},
            )
        )

    for index, lang in enumerate(("python", "r", "python"), 1):
        stage = {"language": lang, "action_id": f"exec-dual-{index}"}
        digest = stages[index - 1]["code_sha256"]
        if lang == "r" and failure == "bad_digest":
            digest = "0" * 64
        emit("execution_started", dict(stage, code_sha256=digest))
        if lang == "r" and failure == "missing_completion":
            continue
        ok = not (lang == "r" and failure == "failed_r")
        completion = dict(stage, ok=ok, exit_code=0, cancelled=False, timed_out=False)
        if lang == "r" and failure == "uncertain_completion":
            completion["execution_uncertain"] = True
        if lang == "r" and failure == "contradictory_completion":
            completion["status"] = "failed"
        emit("execution_completed", completion)
    metrics = {
        "jaccard_index": 0.9 if failure == "forged" else 1.0,
        "log2fc_pearson_r": 1.0,
        "direction_conflicts_count": 0,
        "py_sig_count": 2,
        "r_sig_count": 2,
        "consensus_sig_count": 2,
        "fdr_threshold": 0.05 if failure == "bad_threshold" else 0.03,
        "log2fc_threshold": 0,
    }
    py_rows = "A,3.5,2,0.005,0.01\nB,7.5,-2,0.02,0.02\n"
    r_rows = "A,3,0.005,0.01\nB,-3,0.02,0.02\n"
    merged = "A,3.5,2.5,0.005,0.01,True\nB,7.5,-2.5,0.02,0.02,True\n"
    if failure == "identical":
        r_rows = "A,2,0.005,0.01\nB,-2,0.02,0.02\n"
    if failure in {"bad_table", "identical"}:
        merged = merged.replace("2.5", "2")
    if failure == "rounded_r":
        r_rows = r_rows.replace("0.005,0.01", "0.00617283945061728,0.0123456789012346")
        merged = merged.replace("0.005,0.01", "0.00617283945061728,0.0123456789012346")
    if failure == "bad_python_bh":
        py_rows = py_rows.replace("0.005,0.01", "0.005,0.009999999999999998")
    if failure == "bad_r_bh":
        r_rows = r_rows.replace("0.005,0.01", "0.004,0.01")
    if failure == "underflow_r":
        r_rows = r_rows.replace("0.005,0.01", "1e-500,0")
    if failure == "bad_flag":
        merged = merged.replace("True", "False")
    if failure == "discordant":
        r_rows = "A,-3,0.005,0.01\nB,3,0.02,0.02\n"
        merged = "A,3.5,-0.5,0.005,0.01,False\nB,7.5,0.5,0.02,0.02,False\n"
        metrics.update(direction_conflicts_count=2, consensus_sig_count=0)
        metrics["log2fc_pearson_r"] = -1.0
    if failure == "one_sided":
        r_rows = "A,2,0.4,0.5\nB,-2,0.5,0.5\n"
        merged = "A,3.5,2,0.4,0.5,False\nB,7.5,-2,0.5,0.5,False\n"
        metrics.update(jaccard_index=0, r_sig_count=0, consensus_sig_count=0)
    if failure in {
        "no_hits",
        "unit_p",
        "rounded_to_one",
        "r_fdr_crossing",
        "consensus_fdr_crossing",
        "constant",
        "fake_overlap",
        "fake_correlation",
        "missing_correlation",
        "fake_count",
        "fake_boolean",
        "fake_pvalue",
    }:
        py_rows = "A,3.5,2,0.3,0.5\nB,7.5,-2,0.5,0.5\n"
        r_rows = "A,2,0.4,0.5\nB,-2,0.5,0.5\n"
        merged = "A,3.5,2,0.4,0.5,False\nB,7.5,-2,0.5,0.5,False\n"
        metrics.update(jaccard_index=None, py_sig_count=0, r_sig_count=0, consensus_sig_count=0)
        if failure in {"unit_p", "rounded_to_one"}:
            py_rows = "A,3.5,2,1,1\nB,7.5,-2,1,1\n"
            r_rows = "A,2,1,1\nB,-2,1,1\n"
            merged = "A,3.5,2,1,1,False\nB,7.5,-2,1,1,False\n"
            if failure == "rounded_to_one":
                merged = merged.replace(",1,1,False", ",1,1.00000000000000001,False")
        if failure == "r_fdr_crossing":
            r_rows = r_rows.replace("0.4,0.5", "0.01499999999999999,0.03")
            merged = merged.replace("0.4,0.5", "0.3,0.5")
        if failure == "consensus_fdr_crossing":
            py_rows = py_rows.replace("0.3,0.5", "0.015,0.03")
            r_rows = r_rows.replace("0.4,0.5", "0.015,0.03")
            merged = merged.replace("0.4,0.5", "0.015,0.029999999999999995")
        if failure in {"constant", "fake_correlation"}:
            py_rows = "A,3.5,0,1,1\nB,7.5,0,1,1\n"
            r_rows = "A,0,1,1\nB,0,1,1\n"
            merged = "A,3.5,0,1,1,False\nB,7.5,0,1,1,False\n"
            metrics["log2fc_pearson_r"] = 1 if failure == "fake_correlation" else None
        if failure == "fake_overlap":
            metrics["jaccard_index"] = 1
        if failure == "missing_correlation":
            metrics["log2fc_pearson_r"] = None
        if failure == "fake_count":
            metrics["py_sig_count"] = 1
        if failure == "fake_boolean":
            py_rows = py_rows.replace("0.3,0.5", "False,0.5").replace("0.5,0.5", "False,0.5")
        if failure == "fake_pvalue":
            merged = merged.replace("0.4", "0.3")
    outputs = {
        "py_de_results.csv": "gene,baseMean,log2FoldChange,pvalue,padj\n" + py_rows,
        "r_de_results.csv": "gene,log2FoldChange_r,pvalue_r,padj_r\n" + r_rows,
        "consensus_de_results.csv": "gene,baseMean,log2FoldChange,pvalue,padj,consensus_significant\n" + merged,
        "consensus_metrics.json": json.dumps(metrics),
    }
    for name, content in outputs.items():
        artifact = _file(tmp_path, name, content)
        if name == "r_de_results.csv" and failure == "changed_output":
            artifact.sha256 = "0" * 64
        storage.add_file(session.id, artifact, kind="artifact")
        if (failure, name) in {("missing_r", "r_de_results.csv"), ("no_metrics", "consensus_metrics.json")}:
            continue
        emit("artifact_created", artifact.to_dict())
    evidence = finalize_session_governance(storage, session.id, tmp_path, run_id=run.id)
    gate = next(v for v in evidence["validation_results"] if v["check_name"] == "dual_engine_consensus_concordance")
    report = evidence["report"]
    assert report["run_id"] == run.id
    if failure in {"no_hits", "constant", "unit_p"}:
        assert gate["passed"], gate["message"]
        assert gate["details"]["arbitration_status"] == "NO_DISCOVERIES"
        assert "Validation status**: `FAILED`" not in report["markdown_content"]
        assert evidence["consensus_metrics"]["jaccard_index"] is None
        claim = evidence["claims"][0]
        assert claim["effect_summary"]["total_degs"] == 0
        assert "Jaccard: not applicable" in claim["statement"]
        assert "Jaccard index**: `不适用`" in report["markdown_content"]
        expected = "not applicable" if failure == "constant" else "1.00"
        assert f"Pearson r: {expected}" in claim["statement"]
        assert "ENGINE_DISCORDANCE" not in str(evidence["critic_review"])
    elif failure not in {None, "identical", "rounded_r"}:
        assert gate["severity"] == "HARD_FAIL" and not gate["passed"]
        assert not evidence["claims"]
        assert "Validation status**: `FAILED`" in report["markdown_content"]
        assert "Top reported features" not in report["markdown_content"]
        if failure == "discordant":
            assert "Direction conflict" in gate["message"]
        elif failure == "one_sided":
            assert "Severe engine discordance" in gate["message"]
        else:
            assert evidence["consensus_metrics"] is None
    else:
        assert gate["passed"], gate["message"]
        assert "Top reported features" in report["markdown_content"]
        assert evidence["claims"][0]["effect_summary"]["threshold_source"] == "protocol_execution.parameters"
        assert "adjusted p < 0.03 and |log2FC| >= 0.0" in evidence["claims"][0]["statement"]


@pytest.mark.parametrize("failure", ["template", "generated", "missing", "unsupported", "nonfinite", "empty"])
def test_unsupported_primers_are_never_ready(tmp_path, failure):
    target = {
        "gene": "A",
        "refseq_accession": "NM_TEST.1",
        "amplicon_size": 120,
        "forward_primer": {"sequence": "ACGTACGTACGTACGTAC", "length": 18},
        "reverse_primer": {"sequence": "TGCATGCATGCATGCATG", "length": 18},
    }
    payload = {"targets": [target]}
    if failure == "template":
        target["forward_primer"] = {"sequence": "CGCAGGACCTGAACTGCTGA", "length": 20}
    elif failure == "generated":
        payload["source"] = "generated"
    elif failure == "missing":
        del target["reverse_primer"]
    elif failure == "unsupported":
        payload["status"] = "UNSUPPORTED"
    elif failure == "nonfinite":
        target["forward_primer"]["tm"] = float("nan")
    else:
        payload["targets"] = []
    (tmp_path / "validation_primers.json").write_text(json.dumps(payload))
    result = _query_validation_primers(tmp_path)
    assert result["status"] == "INVALID"
    assert result["targets"] == [] and result["total"] == 0


@pytest.mark.parametrize("failure", [None, "missing_column", "wrong_file", "wrong_run", "bad_bh", "few_events"])
def test_clinical_receipt_binds_model_and_report(tmp_path, failure):
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="clinical")
    storage.save_session(session)
    ensure_session_contract(storage, session, "Cox survival model")
    rows = ["id,time,event,group,days,endpoint,allocation,age"]
    for i in range(24):
        event = int(failure != "few_events" or i < 4)
        rows.append(f"{i},0,0,other,{i + 1},{event},{i % 3},{50 + i % 5}")
    cohort = _protocol_upload(tmp_path, "selected.csv", "\n".join(rows))
    storage.add_file(session.id, cohort, kind="file")
    protocol = "clinical_survival_cox_km"
    params = {
        "time_col": "days",
        "event_col": "missing" if failure == "missing_column" else "endpoint",
        "arm_col": "allocation",
        "covariates": "age",
        "matrix_path": cohort.path,
        "metadata_path": cohort.path,
    }
    receipt = {
        "protocol_id": protocol,
        "run_id": "other" if failure == "wrong_run" else "cox",
        "session_id": session.id,
        "inputs": [cohort.to_dict()],
        "parameters": params.copy(),
    }
    if failure == "wrong_file":
        receipt["parameters"]["metadata_path"] = "uploads/wrong.csv"
    run = RunRecord(
        id="cox",
        session_id=session.id,
        metadata={
            "protocol_id": protocol,
            "parameters": params,
            "protocol_execution": receipt,
            "use_demo_cohort": True,
        },
    )
    storage.create_run(run)
    table = _file(
        tmp_path,
        "cox_hazard_ratios.csv",
        "covariate,hazard_ratio,p_value,padj\n"
        "allocation_1,2,0.01,0.03\n"
        "allocation_2,0.5,0.04,0.06\n"
        f"age,1.2,0.2,{0.4 if failure == 'bad_bh' else 0.2}\n",
    )
    storage.add_file(session.id, table, kind="artifact")
    storage.append_event(
        EventRecord(
            event_id="cox-output",
            session_id=session.id,
            run_id=run.id,
            sequence=1,
            type="artifact_created",
            payload={"metadata": table.to_dict()},
        )
    )
    evidence = finalize_session_governance(storage, session.id, tmp_path, run_id=run.id, persist=False)
    report = evidence["report"]
    contract = evidence["contract"]
    for item in (evidence, contract, report, *evidence["claims"]):
        assert item["use_demo_cohort"] is True and item["data_source"] == "synthetic_demo"
    markdown = report["markdown_content"]
    assert markdown.count("模拟数据") == 1 and "use_demo_cohort=true" in markdown
    if failure:
        assert not evidence["claims"]
        assert "Validation status**: `FAILED`" in markdown and "Top reported features" not in markdown
        return
    assert contract["time_col"] == "days" and contract["event_col"] == "endpoint"
    assert contract["condition_col"] == contract["arm_col"] == "allocation"
    assert contract["covariates"] == ["age"]
    assert evidence["manifest"]["groups"] == {"0": 8, "1": 8, "2": 8}
    gates = {item["check_name"]: item for item in evidence["validation_results"]}
    assert gates["survival_events_per_variable"]["details"] == {"events": 24, "parameters": 3, "epv": 8.0}
    assert gates["multiple_testing_control"]["passed"]
    claim = evidence["claims"][0]
    assert claim["effect_summary"]["significant_terms"] == 1
    assert "BH-adjusted padj < 0.05" in claim["statement"] and "Synthetic demo" in claim["statement"]
    assert "| **allocation_2** | 0.5 | 0.04 | 0.06 |" in markdown


@pytest.mark.parametrize("survival", [True, False])
def test_frozen_nonprotocol_report_uses_governance_defaults(tmp_path, survival):
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id="analysis")
    storage.save_session(session)
    run = RunRecord(id="current", session_id=session.id)
    storage.create_run(run)
    (tmp_path / ".protocol_params.json").write_text('{"fdr_threshold":0.001}')
    archive = tmp_path / ".artifacts" / run.id
    archive.mkdir(parents=True)
    if survival:
        inputs = {"cohort.csv": "id,time,event,arm\n" + "".join(f"{i},{i + 1},1,{i % 2}\n" for i in range(12))}
        contract = {"modality": "clinical_survival", "condition_col": "arm"}
        output = _file(archive, "cox.csv", "covariate,hazard_ratio,p_value\narm_B,1.8,0.02\n")
    else:
        inputs = {
            "counts.csv": "gene,a,b,c,d\nA,2,3,4,5\nB,9,8,7,6\n",
            "metadata.csv": "sample,condition\na,control\nb,control\nc,treated\nd,treated\n",
        }
        contract = {"modality": "bulk_rna_seq", "condition_col": "condition"}
        output = _file(archive, "de_results.csv", "gene,log2FoldChange,padj\nA,2,0.02\n")
    files = []
    for name, content in inputs.items():
        item = _file(tmp_path, name, content)
        item.sha256 = hashlib.sha256(content.encode()).hexdigest()
        files.append(item.to_dict())
    output.path = str((archive / output.name).relative_to(tmp_path))
    output.sha256 = hashlib.sha256((tmp_path / output.path).read_bytes()).hexdigest()
    storage.add_file(session.id, output, kind="artifact")
    storage.append_event(
        EventRecord(
            event_id="result",
            session_id=session.id,
            run_id=run.id,
            sequence=1,
            type="artifact_created",
            payload={"metadata": output.to_dict()},
        )
    )
    evidence = finalize_session_governance(
        storage,
        session.id,
        tmp_path,
        run_id=run.id,
        input_context={"inputs": files, "contract": contract, "confirmed_design": None},
        persist=False,
    )
    claim = evidence["claims"][0]
    assert claim["effect_summary"]["threshold_source"] == "governance_default"
    markdown = evidence["report"]["markdown_content"]
    assert "governance_default" in markdown and "use_demo_cohort" not in markdown
    if survival:
        assert "raw P (p_value) < 0.05" in markdown and "Only raw P" in markdown
    else:
        assert claim["effect_summary"]["total_degs"] == 1
        assert "adjusted p < 0.05 and |log2FC| >= 1.0" in claim["statement"]
