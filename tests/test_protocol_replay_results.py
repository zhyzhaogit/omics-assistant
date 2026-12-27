"""Synthetic v3 dossiers exercise independent stage-3 verification without running protocol code."""

import json
from hashlib import sha256

import pytest

from scripts.replay_dossier import replay_dossier
from services.fusion_api.app.main_models import RunRecord
from services.fusion_api.app.protocol_catalog import stage_scripts
from services.fusion_api.app.run_evidence import build_run_dossier

PROTOCOL = "dual_engine_consensus_deg"
PYTHON = "results/py_de_results.csv"
R = "results/r_de_results.csv"
TABLE = "consensus_de_results.csv"
METRICS = "consensus_metrics.json"


def _write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": name, "size_bytes": len(data), "sha256": sha256(data).hexdigest()}


@pytest.fixture
def dossier(tmp_path):
    inputs = [
        _write(tmp_path, "uploads/counts.csv", b"gene,a,b,c,d\n01,1,2,3,2\nB,3,4,5,4\nC,5,6,7,6\nD,7,8,9,8\n"),
        _write(tmp_path, "uploads/groups.csv", b"id,condition\na,T\nb,T\nc,R\nd,R\n"),
    ]
    receipt = {
        "run_id": "run",
        "session_id": "session",
        "protocol_id": PROTOCOL,
        "inputs": inputs,
        "parameters": {
            "matrix_path": inputs[0]["path"],
            "metadata_path": inputs[1]["path"],
            "condition_col": "condition",
            "test_level": "T",
            "ref_level": "R",
            "fdr_threshold": 0.1,
            "log2fc_threshold": 0.5,
        },
        "stages": [
            {"language": lang, "code": code, "code_sha256": sha256(code.encode()).hexdigest(), "ok": True}
            for lang, code in stage_scripts(PROTOCOL)
        ],
        "environment": {
            "python": "3.11.1",
            "r": "4.4.0",
            "packages": {"pandas": "2.2.3", "numpy": "2.0.1", "matplotlib": "3.9.1"},
        },
    }
    # The first gene is exactly on the inclusive effect cutoff. C is on the strict R FDR boundary.
    outputs = {
        PYTHON: (
            "gene,baseMean,log2FoldChange,pvalue,padj\n"
            "01,2,0.5,0.02,0.08\nB,4,-1,0.03,0.08\nC,6,2,0.06,0.08\nD,8,0.25,0.08,0.08\n"
        ),
        R: ("gene,log2FoldChange_r,pvalue_r,padj_r\nB,1,0.01,0.04\n01,0.5,0.04,0.08\nD,0.25,0.06,0.08\nC,2,0.1,0.1\n"),
        TABLE: (
            "gene,baseMean,log2FoldChange,pvalue,padj,consensus_significant\n"
            "01,2,0.5,0.04,0.08,True\nB,4,0,0.03,0.08,False\nD,8,0.25,0.08,0.08,False\nC,6,2,0.1,0.1,False\n"
        ),
        METRICS: {
            "fdr_threshold": 0.1,
            "log2fc_threshold": 0.5,
            "py_sig_count": 3,
            "r_sig_count": 2,
            "direction_conflicts_count": 1,
            "consensus_sig_count": 1,
            "jaccard_index": 0.6667,
            "log2fc_pearson_r": 0.5849,
        },
    }
    governance = {"report": {"run_id": "run", "session_id": "session", "markdown_content": "# Synthetic"}}

    def replay():
        artifacts = []
        for name, value in outputs.items():
            data = (json.dumps(value) if isinstance(value, dict) else value).encode()
            artifacts.append(_write(tmp_path, f".artifacts/run/{sha256(data).hexdigest()}/{name}", data))
        governance["artifacts"] = artifacts
        run = RunRecord(
            id="run",
            session_id="session",
            status="completed",
            metadata={"protocol_id": PROTOCOL, "protocol_execution": receipt, "governance": governance},
        )
        path = tmp_path / "results.zip"
        path.write_bytes(build_run_dossier(run, tmp_path))
        return replay_dossier(path)

    return receipt, outputs, governance, replay


def test_recompute_with_recorded_thresholds_and_reordered_genes(dossier):
    _, outputs, governance, replay = dossier
    governance["consensus_metrics"] = {
        **outputs[METRICS],
        "jaccard_index": 2 / 3,
        "log2fc_pearson_r": 0.5849090796063492,
    }
    assert replay() == {"status": "verified", "scope": "dual_engine_consensus_deg/consensus_metrics.json"}


def test_zero_effect_cutoff_and_empty_union(dossier):
    receipt, outputs, _, replay = dossier
    receipt["parameters"].update(fdr_threshold=0.04, log2fc_threshold=0)
    outputs[METRICS].update(
        fdr_threshold=0.04,
        log2fc_threshold=0,
        py_sig_count=0,
        r_sig_count=0,
        direction_conflicts_count=0,
        consensus_sig_count=0,
        jaccard_index=None,
    )
    outputs[TABLE] = outputs[TABLE].replace("True", "False")
    assert replay()["status"] == "verified"
    outputs[METRICS]["jaccard_index"] = 1
    assert replay() == {"status": "failed"}


def test_identical_null_contrasts_and_undefined_scores(dossier, tmp_path):
    receipt, outputs, governance, replay = dossier
    receipt["inputs"][0] = _write(tmp_path, "uploads/counts.csv", b"gene,a,b,c,d\n01,2,2,2,2\nB,4,4,4,4\n")
    outputs[PYTHON] = "gene,baseMean,log2FoldChange,pvalue,padj\n01,2,0,1,1\nB,4,0,1,1\n"
    outputs[R] = "gene,log2FoldChange_r,pvalue_r,padj_r\nB,0,1,1\n01,0,1,1\n"
    outputs[TABLE] = (
        "gene,baseMean,log2FoldChange,pvalue,padj,consensus_significant\n01,2,0,1,1,False\nB,4,0,1,1,False\n"
    )
    outputs[METRICS].update(
        py_sig_count=0,
        r_sig_count=0,
        direction_conflicts_count=0,
        consensus_sig_count=0,
        jaccard_index=None,
        log2fc_pearson_r=None,
    )
    governance["consensus_metrics"] = outputs[METRICS].copy()
    assert replay()["status"] == "verified"
    governance["consensus_metrics"]["log2fc_pearson_r"] = 1
    assert replay()["status"] == "failed"
    governance["consensus_metrics"]["log2fc_pearson_r"] = None
    outputs[METRICS]["log2fc_pearson_r"] = 0
    assert replay()["status"] == "failed"


def test_shared_effects_and_adjusted_values_require_independent_raw_evidence(dossier):
    _, outputs, _, replay = dossier
    outputs[R] = (
        "gene,log2FoldChange_r,pvalue_r,padj_r\n01,0.5,0.03,0.08\nB,-1,0.03,0.08\nC,2,0.06,0.08\nD,0.25,0.08,0.08\n"
    )
    outputs[TABLE] = (
        "gene,baseMean,log2FoldChange,pvalue,padj,consensus_significant\n"
        "01,2,0.5,0.03,0.08,True\nB,4,-1,0.03,0.08,True\nC,6,2,0.06,0.08,True\nD,8,0.25,0.08,0.08,False\n"
    )
    outputs[METRICS].update(
        r_sig_count=3, direction_conflicts_count=0, consensus_sig_count=3, jaccard_index=1, log2fc_pearson_r=1
    )
    assert replay()["status"] == "verified"
    outputs[R] = outputs[R].replace("0.5,0.03", "0.5,0.02")
    outputs[TABLE] = outputs[TABLE].replace("0.5,0.03", "0.5,0.02")
    assert replay()["status"] == "failed"


@pytest.mark.parametrize("key,value", [("fdr_threshold", 0), ("log2fc_threshold", False), ("log2fc_threshold", -1)])
def test_invalid_matching_thresholds(dossier, key, value):
    receipt, outputs, _, replay = dossier
    receipt["parameters"][key] = outputs[METRICS][key] = value
    assert replay() == {"status": "failed"}


def test_transposed_input_and_inconsistent_gene_identifiers(dossier, tmp_path):
    receipt, _, _, replay = dossier
    matrix = b"sample\t01\tB\tC\tD\na\t1\t3\t5\t7\nb\t2\t4\t6\t8\nc\t3\t5\t7\t9\nd\t2\t4\t6\t8\n"
    name = "uploads/transposed.tsv"
    receipt["parameters"]["matrix_path"] = name
    receipt["inputs"][0] = _write(tmp_path, name, matrix)
    assert replay()["status"] == "verified"
    receipt["inputs"][0] = _write(tmp_path, name, matrix.replace(b"01", b"02"))
    assert replay() == {"status": "failed"}


@pytest.mark.parametrize("name", [PYTHON, R, TABLE, METRICS])
def test_missing_result(dossier, name):
    _, outputs, _, replay = dossier
    del outputs[name]
    assert replay() == {"status": "failed"}


@pytest.mark.parametrize(
    "key,value",
    [
        ("fdr_threshold", 0.10000000001),
        ("log2fc_threshold", 0),
        ("jaccard_index", 0.6666),
        ("log2fc_pearson_r", 1),
        ("direction_conflicts_count", True),
        ("consensus_sig_count", 2),
        ("py_sig_count", 2),
        ("r_sig_count", 3),
    ],
)
def test_rehashed_metrics_must_match(dossier, key, value):
    _, outputs, _, replay = dossier
    outputs[METRICS][key] = value
    assert replay() == {"status": "failed"}


@pytest.mark.parametrize(
    "name,old,new",
    [
        (PYTHON, "01,2", "B,2"),
        (R, "01,", "1,"),
        (R, "0.25", "NaN"),
        (R, "0.01", "-1"),
        (TABLE, "True", "False"),
        (TABLE, "B,4,0", "B,4,1"),
        (TABLE, "0.04", "0.02"),
        (TABLE, "C,6,2,0.1,0.1,False\n", ""),
        (TABLE, "D,8", "D,9"),
    ],
)
def test_rehashed_invalid_rows(dossier, name, old, new):
    _, outputs, _, replay = dossier
    outputs[name] = outputs[name].replace(old, new)
    assert replay() == {"status": "failed"}


def test_reject_conflicting_governance_summary(dossier):
    _, outputs, governance, replay = dossier
    governance["consensus_metrics"] = {**outputs[METRICS], "py_sig_count": 0}
    assert replay() == {"status": "failed"}


def test_reject_incomplete_inputs(dossier):
    receipt, _, _, replay = dossier
    receipt["inputs"].pop()
    assert replay() == {"status": "incomplete"}


def test_unknown_consensus_script_is_inert(dossier, tmp_path):
    receipt, _, _, replay = dossier
    marker = tmp_path / "executed"
    code = f"open({str(marker)!r}, 'w').close()"
    receipt["stages"][2].update(code=code, code_sha256=sha256(code.encode()).hexdigest())
    assert replay() == {"status": "unsupported"}
    assert not marker.exists()
