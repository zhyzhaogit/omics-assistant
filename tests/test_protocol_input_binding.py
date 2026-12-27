"""Exercise the protocol finalizer with the catalog's offline synthetic fixtures."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.fusion_api.app.artifact_helpers import _reconcile_workspace_artifacts, _workspace_file_snapshot
from services.fusion_api.app.governance_pipeline import finalize_session_governance
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredFile
from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG, seed_demo_cohort, stage_scripts
from services.fusion_api.app.protocol_catalog.catalog import validate_parameters
from services.fusion_api.app.protocol_catalog.execution import execute_stages
from services.fusion_api.app.storage import SQLiteFusionStorage
from tests.test_scrna_governance import _execute

DUAL = "dual_engine_consensus_deg"
SINGLE = "scanpy_scrna_qc_annotation"
CLINICAL = "clinical_survival_cox_km"
SCREEN = "target_chembl_rdkit_screening"


def _case(workspace, protocol, *, custom=False):
    storage = SQLiteFusionStorage(":memory:")
    # Exercise a signed-in tenant. File snapshots omit the private owner field.
    session = ChatSession(id="local", workspace_path=workspace.name)
    storage.save_session_for_user(session, "user-protocol-test")
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == protocol)
    params = validate_parameters(spec, {})
    inputs = []
    for index, (name, data) in enumerate(seed_demo_cohort(protocol, workspace)):
        if custom:
            name = f"uploads/table{index}.txt"
            if index == 1:
                data = data.replace(b"condition", b"allocation").replace(b"donor_id", b"unit")
                params["condition_col"] = "allocation"
                if protocol == SINGLE:
                    params["donor_col"] = "unit"
                else:
                    params.update(test_level="control", ref_level="treated")
            (workspace / name).write_bytes(data)
        item = StoredFile(
            id=f"input-{index}",
            name=Path(name).name,
            path=name,
            mime_type="text/csv",
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
        )
        storage.add_file("local", item, kind="file")
        inputs.append(item.to_dict())
    params.update(matrix_path=inputs[0]["path"], metadata_path=inputs[-1]["path"])
    receipt = {
        "session_id": "local",
        "run_id": "current",
        "protocol_id": protocol,
        "inputs": inputs,
        "parameters": params,
    }
    run = RunRecord(
        id="current",
        session_id="local",
        metadata={
            "protocol_id": protocol,
            "parameters": deepcopy(params),
            "protocol_execution": receipt,
            "use_demo_cohort": not custom,
        },
    )
    contract = {"modality": spec["modality"], "condition_col": "condition", "subject_col": "obsolete"}

    def finish(result=None):
        execute_single = result is not None and protocol == SINGLE
        if execute_single:
            # The execution snapshot is write-once and must contain completed stages.
            del run.metadata["protocol_execution"]
        storage.create_run(run)
        events = None
        if execute_single:
            before = _workspace_file_snapshot(workspace.parent, session)
            receipt.update(environment={}, stages=[])
            execute_stages(
                spec,
                receipt,
                session=session,
                workspace=workspace,
                executor=SimpleNamespace(execute=_execute),
                is_cancelled=lambda: False,
                emit=lambda event: storage.append_next_event(EventRecord.from_event(session.id, run.id, event)),
            )
            storage.save_run_snapshot(session.id, run.id, key="protocol_execution", snapshot=receipt)
            run.metadata["protocol_execution"] = receipt
            _reconcile_workspace_artifacts(storage, session, workspace.parent, before, run_id=run.id)
            events = storage.list_evidence_events(session.id, run.id)
            assert any(
                event.type == "artifact_created" and event.payload["metadata"]["name"] == result.name
                for event in events
            )
        elif result is not None:
            archive = workspace / ".artifacts" / run.id / result.name
            archive.parent.mkdir(parents=True)
            archive.write_bytes(result.read_bytes())
            artifact = StoredFile(
                id="output",
                name=result.name,
                path=str(archive.relative_to(workspace)),
                mime_type="text/csv",
                size_bytes=archive.stat().st_size,
                sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
            )
            storage.add_file("local", artifact, kind="artifact")
            storage.append_event(
                EventRecord(
                    event_id="created",
                    run_id=run.id,
                    session_id="local",
                    sequence=1,
                    type="artifact_created",
                    payload={"metadata": artifact.to_dict()},
                )
            )
        return finalize_session_governance(
            storage,
            "local",
            workspace,
            run_id=run.id,
            run_events=events,
            persist=False,
            input_context={
                "inputs": [item.to_dict() for item in storage.get_session("local").files],
                "contract": contract,
                "confirmed_design": None,
            },
        )

    return run, finish


@pytest.mark.parametrize("protocol", [DUAL, SINGLE, CLINICAL, SCREEN])
def test_catalog_inputs_are_accounted_for(tmp_path, protocol):
    run, finish = _case(tmp_path, protocol)
    evidence = finish()
    manifest = evidence["manifest"]
    assert manifest["file_hashes"] == {
        item["name"]: item["sha256"] for item in run.metadata["protocol_execution"]["inputs"]
    }
    if protocol == SCREEN:
        assert manifest["validation_status"] == "NOT_RUN"
    else:
        assert manifest["validation_status"] == "PASSED"
    assert evidence["report"]["data_source"] == "synthetic_demo"


@pytest.mark.parametrize("protocol", [DUAL, SINGLE])
def test_opaque_filenames_and_explicit_roles(tmp_path, protocol):
    _, finish = _case(tmp_path, protocol, custom=True)
    evidence = finish()
    assert evidence["manifest"]["validation_status"] == "PASSED"
    assert evidence["contract"]["condition_col"] == "allocation"
    if protocol == SINGLE:
        assert evidence["contract"]["subject_col"] == "unit"
        gate = next(g for g in evidence["validation_results"] if g["check_name"] == "scrna_donor_pseudoreplication")
        assert gate["details"]["donors_per_group"] == {"control": 3, "stimulated": 3}
    else:
        assert evidence["contract"]["contrast"] == ["control", "treated"]
        assert evidence["manifest"]["groups"] == {"control": 4, "treated": 4}


@pytest.mark.parametrize("protocol", [DUAL, SINGLE, CLINICAL, SCREEN])
@pytest.mark.parametrize("failure", ["session", "digest", "path", "alias", "launch"])
def test_invalid_receipt_never_uses_discoverable_files(tmp_path, protocol, failure):
    run, finish = _case(tmp_path, protocol)
    receipt = run.metadata["protocol_execution"]
    params = receipt["parameters"]
    if failure == "session":
        receipt["session_id"] = "other"
    elif failure == "digest":
        receipt["inputs"][0]["sha256"] = "0" * 64
    elif failure == "path":
        del params["matrix_path"]
        run.metadata["parameters"] = params.copy()
    elif failure == "alias":
        params["matrix_path"] = params["metadata_path"] if protocol in (DUAL, SINGLE) else "uploads/unrelated.csv"
        run.metadata["parameters"] = params.copy()
    else:
        run.metadata["parameters"]["metadata_path"] = "uploads/other.csv"
    _assert_rejected(finish())


def _assert_rejected(evidence):
    assert evidence["manifest"]["validation_status"] == "FAILED"
    assert not evidence["claims"]
    assert any(g["severity"] == "HARD_FAIL" and not g["passed"] for g in evidence["validation_results"])
    assert "Validation status**: `FAILED`" in evidence["report"]["markdown_content"]


@pytest.mark.parametrize("key", ["condition_col", "donor_col"])
def test_missing_explicit_role_fails_closed(tmp_path, key):
    run, finish = _case(tmp_path, SINGLE)
    run.metadata["parameters"][key] = "absent"
    run.metadata["protocol_execution"]["parameters"][key] = "absent"
    _assert_rejected(finish())


@pytest.mark.parametrize("role", ["donor_col", "condition_col"])
@pytest.mark.parametrize("column", [" total_counts ", "N_GENES_BY_COUNTS", "pct_counts_mt", "predicted_doublet"])
def test_scrna_reserved_roles_rejected_at_launch_and_review(tmp_path, role, column):
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == SINGLE)
    with pytest.raises(ValueError, match=role) as error:
        validate_parameters(spec, {role: column})

    run, finish = _case(tmp_path, SINGLE)
    run.metadata["parameters"][role] = column
    run.metadata["protocol_execution"]["parameters"][role] = column
    evidence = finish()
    _assert_rejected(evidence)
    assert any(
        g["check_name"] == "protocol_inputs" and g["message"] == str(error.value)
        for g in evidence["validation_results"]
    )


def test_scrna_same_role_rejected_at_launch_and_in_embedded_qc(tmp_path, monkeypatch):
    spec = next(item for item in PROTOCOL_CATALOG if item["id"] == SINGLE)
    with pytest.raises(ValueError, match="must differ"):
        validate_parameters(spec, {"donor_col": " condition "})

    monkeypatch.chdir(tmp_path)
    run, _ = _case(tmp_path, SINGLE)
    params = run.metadata["parameters"]
    params["donor_col"] = params["condition_col"]
    Path(".protocol_params.json").write_text(json.dumps(params))
    with pytest.raises(ValueError, match="must differ"):
        _execute(code=stage_scripts(SINGLE)[0][1])


@pytest.mark.parametrize("protocol", [DUAL, SINGLE, CLINICAL, SCREEN])
def test_changed_upload_cannot_supply_statistics(tmp_path, protocol):
    run, finish = _case(tmp_path, protocol)
    path = tmp_path / run.metadata["parameters"]["matrix_path"]
    content = path.read_bytes()
    path.write_bytes(b"X" + content[1:])
    _assert_rejected(finish())


@pytest.mark.parametrize(
    ("protocol", "filename"),
    [(SINGLE, "scrna_pseudobulk_de_results.csv"), (CLINICAL, "cox_hazard_ratios.csv")],
)
def test_catalog_output_keeps_verified_statistics(tmp_path, monkeypatch, protocol, filename):
    run, finish = _case(tmp_path, protocol, custom=protocol == SINGLE)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MPLCONFIGDIR", str(tmp_path / "mpl"))
    Path(".protocol_params.json").write_text(json.dumps(run.metadata["parameters"]))
    if protocol == CLINICAL:
        for language, code in stage_scripts(protocol):
            assert language == "python"
            exec(compile(code, protocol, "exec"), {})
    evidence = finish(Path("results") / filename)
    assert evidence["manifest"]["validation_status"] == "PASSED"
    assert not [gate for gate in evidence["validation_results"] if gate["severity"] == "HARD_FAIL"]
    (claim,) = evidence["claims"]
    assert claim["provenance"]["input_hashes"] == {
        item["name"]: item["sha256"] for item in run.metadata["protocol_execution"]["inputs"]
    }
    if protocol == SINGLE:
        assert claim["effect_summary"]["total_degs"] > 0
    else:
        assert claim["effect_summary"]["result_schema"] == "survival_cox"
        assert claim["data_source"] == "synthetic_demo"
