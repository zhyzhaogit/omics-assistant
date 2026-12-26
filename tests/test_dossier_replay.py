"""Offline verification uses a fixed audited calculation, never archived code."""

import json
import subprocess
import sys
from hashlib import sha256
from zipfile import ZipFile, ZipInfo

import pytest

from scripts import replay_dossier
from services.fusion_api.app.main_models import RunRecord
from services.fusion_api.app.protocol_catalog import stage_scripts
from services.fusion_api.app.run_evidence import build_run_dossier


def _file(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": name, "size_bytes": len(data), "sha256": sha256(data).hexdigest()}


@pytest.fixture
def run(tmp_path):
    protocol = "clinical_survival_cox_km"
    source = _file(
        tmp_path,
        "uploads/clinical.csv",
        b"id,t,e,arm\na,2,1,A\nb,6,0,A\nc,1,1,B\n",
    )
    result = b"arm,n_patients,events,median_followup,censoring_rate\nA,2,1,4.0,0.5\nB,1,1,1.0,0.0\n"
    output = _file(tmp_path, f".artifacts/run/{sha256(result).hexdigest()}/results/cohort_baseline_summary.csv", result)
    stages = [
        {"language": language, "code": code, "code_sha256": sha256(code.encode()).hexdigest(), "ok": True}
        for language, code in stage_scripts(protocol)
    ]
    identity = {"run_id": "run", "session_id": "session"}
    packages = {"pandas": "2.2.3", "numpy": "2.0.1", "lifelines": "0.30.0", "matplotlib": "3.9.1"}
    receipt = {
        **identity,
        "protocol_id": protocol,
        "inputs": [source],
        "parameters": {
            "time_col": "t",
            "event_col": "e",
            "arm_col": "arm",
            "covariates": "",
            "matrix_path": source["path"],
            "metadata_path": source["path"],
            "password": "PRIVATE",
        },
        "environment": {"python": "3.11.1", "packages": {**packages, "token": "PRIVATE"}, "api_key": "PRIVATE"},
        "stages": stages,
    }
    return RunRecord(
        id="run",
        session_id="session",
        status="completed",
        metadata={
            "protocol_id": protocol,
            "protocol_execution": receipt,
            "governance": {"report": {**identity, "markdown_content": "# Report"}, "artifacts": [output]},
        },
    )


def _export(run, root):
    path = root / "dossier.zip"
    path.write_bytes(build_run_dossier(run, root))
    return path


def test_export_and_recompute_clinical_summary(run, tmp_path):
    path = _export(run, tmp_path)
    with ZipFile(path) as archive:
        assert all(b"PRIVATE" not in archive.read(name) for name in archive.namelist())
        assert archive.read("inputs/clinical.csv") == (tmp_path / "uploads/clinical.csv").read_bytes()
        for i, stage in enumerate(run.metadata["protocol_execution"]["stages"], 1):
            assert archive.read(f"scripts/stage_{i:02d}.py") == stage["code"].encode()
        lock = json.loads(archive.read("environment_lock.json"))
        assert lock["protocol_execution"]["python"] == "3.11.1"
        assert lock["protocol_execution"]["packages"]["pandas"] == "2.2.3"
    command = [sys.executable, "-I", replay_dossier.__file__, str(path)]
    process = subprocess.run(command, cwd=tmp_path, capture_output=True, check=True, timeout=10)
    assert json.loads(process.stdout) == {
        "status": "verified",
        "scope": "clinical_survival_cox_km/cohort_baseline_summary.csv",
    }


def test_internally_checksummed_wrong_result_fails(run, tmp_path):
    artifact = run.metadata["governance"]["artifacts"][0]
    wrong = (tmp_path / artifact["path"]).read_bytes().replace(b"4.0", b"5.0")
    artifact.update(
        _file(tmp_path, f".artifacts/run/{sha256(wrong).hexdigest()}/results/cohort_baseline_summary.csv", wrong)
    )
    assert replay_dossier.replay_dossier(_export(run, tmp_path)) == {"status": "failed"}


def test_unknown_script_is_never_executed(run, tmp_path):
    marker = tmp_path / "executed"
    code = f"open({str(marker)!r}, 'w').close()"
    run.metadata["protocol_execution"]["stages"][0].update(code=code, code_sha256=sha256(code.encode()).hexdigest())
    assert replay_dossier.replay_dossier(_export(run, tmp_path)) == {"status": "unsupported"}
    assert not marker.exists()


@pytest.mark.parametrize("failure", ["session", "run", "hash", "changed", "symlink", "path"])
def test_export_refuses_untrusted_receipt(run, tmp_path, failure):
    receipt = run.metadata["protocol_execution"]
    source = tmp_path / "uploads/clinical.csv"
    if failure in ("session", "run"):
        receipt[f"{failure}_id"] = "foreign"
    elif failure == "hash":
        receipt["stages"][0]["code"] += "\n"
    elif failure == "changed":
        source.write_bytes(source.read_bytes().replace(b",2,", b",3,"))
    elif failure == "symlink":
        source.rename(tmp_path / "other")
        source.symlink_to(tmp_path / "other")
    else:
        receipt["parameters"]["matrix_path"] = "uploads/../private.csv"
    with pytest.raises(ValueError):
        build_run_dossier(run, tmp_path)


@pytest.mark.parametrize(
    "missing", ["environment", "inputs", "stages", "parameters", "session_id", "run_id", "protocol_id"]
)
def test_partial_receipt_is_incomplete(run, tmp_path, missing):
    del run.metadata["protocol_execution"][missing]
    path = _export(run, tmp_path)
    assert replay_dossier.replay_dossier(path) == {"status": "incomplete"}


def test_receipt_cannot_substitute_an_unselected_upload(run, tmp_path):
    receipt = run.metadata["protocol_execution"]
    run.metadata["parameters"] = receipt["parameters"].copy()
    extra = _file(tmp_path, "uploads/other.csv", b"PRIVATE")
    receipt["inputs"].append(extra)
    receipt["parameters"]["metadata_path"] = extra["path"]
    with pytest.raises(ValueError, match="selected run input"):
        _export(run, tmp_path)


def test_demo_with_complete_receipt_retains_frozen_text_and_replays(run, tmp_path):
    run.metadata["use_demo_cohort"] = True
    path = _export(run, tmp_path)
    with ZipFile(path) as archive:
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["use_demo_cohort"] is True
        assert metadata["data_source"] == "synthetic_demo"
        assert metadata["governance"]["report"]["markdown_content"] == "# Report"
        assert "模拟数据" in archive.read("REPORT.md").decode()
        assert "模拟数据" in archive.read("REPORT.html").decode()
    assert replay_dossier.replay_dossier(path)["status"] == "verified"


@pytest.mark.parametrize("value", [None, False, 4, {}, "", "arm", " t ", "t\nPRIVATE"])
def test_receipt_requires_exact_recorded_columns(run, tmp_path, value):
    run.metadata["protocol_execution"]["parameters"]["time_col"] = value
    with ZipFile(_export(run, tmp_path)) as archive:
        evidence = json.loads(archive.read("METADATA.json"))["reproducibility"]
        assert evidence["status"] == "incomplete" and "parameters" in evidence["missing"]
        assert "time_col" not in evidence["parameters"]


def test_legacy_protocol_does_not_infer_receipt_from_current_files_or_catalog(run, tmp_path):
    receipt = run.metadata.pop("protocol_execution")
    run.metadata["parameters"] = receipt["parameters"]
    with ZipFile(_export(run, tmp_path)) as archive:
        evidence = json.loads(archive.read("METADATA.json"))["reproducibility"]
        assert evidence["status"] == "incomplete" and evidence["missing"] == ["protocol_execution"]
        assert not any(name.startswith(("scripts/", "inputs/")) for name in archive.namelist())


@pytest.mark.parametrize("failure", ["missing_default", "duplicate_input", "empty_input", "bool_size", "bool_ok"])
def test_receipt_requires_unambiguous_execution_fields(run, tmp_path, failure):
    receipt = run.metadata["protocol_execution"]
    if failure == "missing_default":
        del receipt["parameters"]["covariates"]
    elif failure == "duplicate_input":
        receipt["inputs"] *= 2
    elif failure == "empty_input":
        receipt["inputs"] = [_file(tmp_path, "uploads/clinical.csv", b"")]
    elif failure == "bool_size":
        receipt["inputs"][0]["size_bytes"] = True
    else:
        receipt["stages"][0]["ok"] = 1
    assert replay_dossier.replay_dossier(_export(run, tmp_path)) == {"status": "incomplete"}


@pytest.mark.parametrize("name", ["../outside", "inputs/extra.csv"])
def test_replay_rejects_unsafe_or_unlisted_members(run, tmp_path, name):
    path = _export(run, tmp_path)
    with ZipFile(path, "a") as archive:
        archive.writestr(name, b"private")
    assert replay_dossier.replay_dossier(path) == {"status": "failed"}
    assert not (tmp_path.parent / "outside").exists()


def test_replay_catalog_receipt_with_tsv(run, tmp_path):
    receipt = run.metadata["protocol_execution"]
    source = _file(tmp_path, "uploads/example.tsv", b"id\tt\te\tarm\na\t10\t0\tC\nb\t3\t1\tB\nc\t2\t1\tC\n")
    receipt["inputs"] = [source]
    receipt["parameters"].update(matrix_path=source["path"], metadata_path=source["path"])
    assert receipt["stages"][0]["code_sha256"] == replay_dossier.BASELINE_SCRIPT
    data = b"arm,n_patients,events,median_followup,censoring_rate\nB,1,1,3.0,0.0\nC,2,1,6.0,0.5\n"
    run.metadata["governance"]["artifacts"] = [
        _file(tmp_path, f".artifacts/run/{sha256(data).hexdigest()}/results/cohort_baseline_summary.csv", data)
    ]
    assert replay_dossier.replay_dossier(_export(run, tmp_path))["status"] == "verified"


def test_replay_rejects_symlink_with_unchanged_contents(run, tmp_path):
    path = _export(run, tmp_path)
    with ZipFile(path) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    with ZipFile(path, "w") as archive:
        for name, data in members.items():
            member = ZipInfo(name)
            if name == "inputs/clinical.csv":
                member.external_attr = 0o120777 << 16
            archive.writestr(member, data)
    assert replay_dossier.replay_dossier(path) == {"status": "failed"}


def test_exclude_nested_credentials_and_unselected_inputs(run, tmp_path):
    run.metadata["governance"]["contract"] = {"params": [{"api_key": "PRIVATE"}]}
    run.metadata["provenance"] = {"environment": {"model": {"access_token": "PRIVATE"}}}
    extra = _file(tmp_path, "uploads/other.csv", b"PRIVATE")
    run.metadata["protocol_execution"]["inputs"].append(extra)
    run.metadata["protocol_execution"]["environment"]["packages"]["cookie"] = "1.PRIVATE"
    run.metadata["input_context"] = {"nested": {"protocol_execution": {"stdout": "PRIVATE"}}}
    run.metadata["governance"]["protocol_execution"] = {"stderr": "PRIVATE"}
    with ZipFile(_export(run, tmp_path)) as archive:
        assert "inputs/other.csv" not in archive.namelist()
        assert all(b"PRIVATE" not in archive.read(name) for name in archive.namelist())


def test_replay_rejects_corrupt_archive(tmp_path):
    archive = tmp_path / "broken.zip"
    archive.write_bytes(b"not a zip")
    assert replay_dossier.replay_dossier(archive) == {"status": "failed"}


def test_export_endpoint_reads_only_selected_run_receipt(run, tmp_path):
    from fastapi.testclient import TestClient

    from services.fusion_api.app.main import create_app

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    root = tmp_path / "workspaces"
    app = create_app(runtime_client_factory=Runtime, workspace_root=str(root))
    with TestClient(app) as client:
        assert client.post("/api/v1/sessions", json={"session_id": run.session_id}).status_code == 200
        workspace = root / run.session_id
        workspace.mkdir(parents=True, exist_ok=True)
        for name in ("uploads", ".artifacts"):
            (tmp_path / name).rename(workspace / name)
        storage = app.state.storage
        run.status = "running"
        governance = run.metadata.pop("governance")
        storage.create_run(run)
        storage.save_run_snapshot(run.session_id, run.id, key="governance", snapshot=governance)
        storage.complete_run(run.session_id, run.id, status="completed")
        response = client.get(f"/api/v1/sessions/{run.session_id}/export-dossier", params={"run_id": run.id})
        assert response.status_code == 200
        path = tmp_path / "export.zip"
        path.write_bytes(response.content)
        assert replay_dossier.replay_dossier(path)["status"] == "verified"
        (workspace / "uploads/clinical.csv").write_bytes(b"changed")
        rejected = client.get(f"/api/v1/sessions/{run.session_id}/export-dossier", params={"run_id": run.id})
        assert rejected.status_code == 409
