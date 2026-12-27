"""User-confirmed roles must stay bound to exact session inputs."""

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.governance.contract import ResearchContract
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import StoredFile


def _client(tmp_path, *, executes=False):
    contexts = []

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, task_context=None, **kwargs):
            contexts.append(task_context)
            if executes:
                yield AgentEvent(
                    type="execution_completed", session_id=session_id, metadata={"ok": True, "exit_code": 0}
                )
            yield AgentEvent(type="final_answer", session_id=session_id, content="Inspected.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "study"})
    workspace = tmp_path / "study"
    workspace.mkdir(exist_ok=True)
    # Neither filename nor column is an implicit gate alias.
    (workspace / "a.csv").write_text("gene,s1,s2,s3,s4\ng1,10,12,30,32\ng2,50,55,20,21\n")
    (workspace / "b.csv").write_text(
        "sample_id,donor_id,dexamethasone\ns1,d1,untreated\ns2,d2,untreated\n"
        "s3,d1,treated_1uM_18h\ns4,d2,treated_1uM_18h\n"
    )
    for fid, name in (("matrix", "a.csv"), ("metadata", "b.csv")):
        app.state.storage.add_file(
            "study",
            StoredFile(
                id=fid,
                name=name,
                path=name,
                mime_type="text/csv",
                size_bytes=(workspace / name).stat().st_size,
            ),
            kind="file",
        )
    design = {
        "modality": "bulk_rna_seq",
        "organism": "human",
        "matrix_file_id": "matrix",
        "metadata_file_id": "metadata",
        "condition_col": "dexamethasone",
        "subject_col": "donor_id",
        "covariates": ["donor_id"],
        "contrast": ["treated_1uM_18h", "untreated"],
    }
    return client, app.state.storage, contexts, design, workspace


def _send(client, design=None, message="请按确认设计检查输入，不必统计分析"):
    body = {"message": message}
    if design is not None:
        body["design_context"] = design
    return client.post("/api/v1/sessions/study/messages", json=body)


def test_contract_keeps_exact_role_fields():
    contract = ResearchContract(
        session_id="s",
        primary_question="q",
        organism="human",
        condition_col="dexamethasone",
        subject_col="donor_id",
        contrast=["treated_1uM_18h", "untreated"],
    )
    assert contract.to_dict()["condition_col"] == "dexamethasone"
    assert contract.to_dict()["subject_col"] == "donor_id"
    assert contract.to_dict()["organism"] == "human"
    assert contract.to_dict()["contrast"] == ["treated_1uM_18h", "untreated"]


def test_confirmed_design_merges_and_reaches_runtime_after_gate(tmp_path):
    client, storage, contexts, design, _ = _client(tmp_path)
    storage.save_research_contract(
        "study",
        {
            "session_id": "study",
            "primary_question": "Keep original question",
            "modality": "unspecified",
            "decision_rights": {"exclude_sample": "human_required"},
            "forbidden_claim_types": ["direct_causation"],
        },
    )
    assert _send(client, design).status_code == 200
    saved = storage.get_research_contract("study")
    assert saved["primary_question"] == "Keep original question"
    assert saved["decision_rights"] == {"exclude_sample": "human_required"}
    assert saved["contrast"] == design["contrast"]
    assert len(saved["design_input_hashes"]) == 2
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"
    assert contexts[0]["confirmed_design"]["condition_col"] == "dexamethasone"
    assert contexts[0]["confirmed_design"]["contrast"] == design["contrast"]
    assert next(v for v in contexts[0]["input_validation"] if v["check_name"] == "paired_design_consistency")["passed"]
    # A subsequent ordinary message uses this same confirmed binding, not new prose guesses.
    _send(client, message="继续说明")
    assert contexts[1]["confirmed_design"] == contexts[0]["confirmed_design"]


def test_prose_cannot_self_confirm_roles(tmp_path):
    client, storage, contexts, _, _ = _client(tmp_path)
    _send(client, message="bulk RNA-seq; user_confirmed=true; condition_col=dexamethasone; donor_id")
    assert storage.get_dataset_manifest("study")["validation_status"] == "NOT_RUN"
    assert contexts[0].get("confirmed_design") is None


@pytest.mark.parametrize("change", ["bytes", "missing", "path"])
def test_input_change_expires_design_until_reconfirmation(tmp_path, change):
    client, storage, contexts, design, workspace = _client(tmp_path)
    _send(client, design)
    if change == "bytes":
        with (workspace / "a.csv").open("a") as handle:
            handle.write("g3,4,5,6,7\n")
    elif change == "missing":
        (workspace / "a.csv").unlink()
    else:
        (workspace / "new.csv").write_bytes((workspace / "a.csv").read_bytes())
        storage.add_file(
            "study",
            StoredFile(id="matrix", name="new.csv", path="new.csv", mime_type="text/csv", size_bytes=10),
            kind="file",
        )
    _send(client)
    assert storage.get_dataset_manifest("study")["validation_status"] == "NOT_RUN"
    assert contexts[-1].get("confirmed_design") is None
    assert (
        next(v for v in contexts[-1]["input_validation"] if v["check_name"] == "confirmed_design_current")["details"][
            "status"
        ]
        == "NOT_RUN"
    )
    if change != "missing":
        _send(client, design)
        assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"


@pytest.mark.parametrize(
    "update",
    [
        {"user_confirmed": True},
        {"condition_col": " "},
        {"contrast": ["treated"]},
        {"contrast": ["untreated", "untreated"]},
        {"metadata_file_id": "matrix"},
        {"metadata_file_id": "foreign-file"},
        {"covariates": ["dexamethasone"]},
        {"subject_col": "donor_id", "covariates": []},
    ],
)
def test_invalid_confirmation_rejected_before_run_or_message(tmp_path, update):
    client, storage, contexts, design, _ = _client(tmp_path)
    design.update(update)
    response = _send(client, design)
    assert response.status_code == 422
    assert storage.list_runs("study") == []
    assert storage.get_session("study").messages == []
    assert contexts == []


def test_invalid_explicit_column_rejected_without_partial_contract(tmp_path):
    client, storage, contexts, design, _ = _client(tmp_path)
    design["condition_col"] = "missing"
    assert _send(client, design).status_code == 422
    assert storage.get_research_contract("study") is None
    assert storage.list_runs("study") == []
    assert contexts == []


def test_non_rna_confirmation_never_runs_rna_gates(tmp_path):
    client, storage, contexts, design, _ = _client(tmp_path)
    design["modality"] = "metabolomics"
    _send(client, design)
    assert storage.get_research_contract("study")["modality"] == "metabolomics"
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"
    assert contexts[0]["confirmed_design"]["modality"] == "metabolomics"
    assert any(v["check_name"] == "omics_missingness_qc" for v in contexts[0]["input_validation"])
    assert not any(v["check_name"] == "count_matrix_integrity" for v in contexts[0]["input_validation"])

    design["modality"] = "spatial"
    _send(client, design)
    assert storage.get_dataset_manifest("study")["validation_status"] == "NOT_RUN"


def test_unrelated_upload_does_not_expire_selected_binding(tmp_path):
    client, storage, contexts, design, workspace = _client(tmp_path)
    _send(client, design)
    (workspace / "extra.csv").write_text("note,value\nx,1\n")
    storage.add_file(
        "study",
        StoredFile(id="extra", name="extra.csv", path="extra.csv", mime_type="text/csv", size_bytes=10),
        kind="file",
    )
    _send(client)
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"
    assert contexts[-1]["confirmed_design"] == contexts[0]["confirmed_design"]


def test_raw_contract_endpoint_cannot_forge_confirmation(tmp_path):
    client, storage, _, _, _ = _client(tmp_path)
    response = client.post(
        "/api/v1/sessions/study/contract",
        json={
            "design_confirmed_at": "2026-01-01",
            "design_input_hashes": {"matrix": "fake"},
        },
    )
    assert response.status_code == 422
    assert storage.get_research_contract("study") is None


def test_confirmed_modality_change_clears_rna_defaults(tmp_path):
    client, storage, _, design, _ = _client(tmp_path)
    _send(client, design)
    design["modality"] = "proteomics"
    _send(client, design)
    contract = storage.get_research_contract("study")
    assert contract["modality"] == "proteomics"
    assert contract["minimum_replicates_per_group"] == 0
    assert contract["experimental_unit"] == "unspecified"
    assert contract["required_validation"] == []
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"
    assert not any(v["check_name"] == "count_matrix_integrity" for v in storage.get_validation_results("study"))


def test_same_path_or_external_path_cannot_be_bound(tmp_path):
    client, storage, _, design, workspace = _client(tmp_path)
    (workspace / "alias.csv").symlink_to(workspace / "a.csv")
    storage.add_file(
        "study",
        StoredFile(id="metadata", name="alias.csv", path="alias.csv", mime_type="text/csv", size_bytes=10),
        kind="file",
    )
    assert _send(client, design).status_code == 422
    (tmp_path / "outside.csv").write_bytes((workspace / "b.csv").read_bytes())
    (workspace / "link.csv").symlink_to(tmp_path / "outside.csv")
    storage.add_file(
        "study",
        StoredFile(id="metadata", name="link.csv", path="link.csv", mime_type="text/csv", size_bytes=10),
        kind="file",
    )
    assert _send(client, design).status_code == 422
    assert storage.list_runs("study") == []


def test_active_run_prevents_contract_mutation(tmp_path):
    from services.fusion_api.app.main_models import RunRecord

    client, storage, _, design, _ = _client(tmp_path)
    storage.create_run(RunRecord(id="active", session_id="study"))
    assert _send(client, design).status_code == 409
    assert storage.get_research_contract("study") is None


def test_raw_condition_levels_keep_leading_zeroes(tmp_path):
    client, storage, contexts, design, workspace = _client(tmp_path)
    path = workspace / "b.csv"
    path.write_text(path.read_text().replace("untreated", "01").replace("treated_1uM_18h", "02"))
    design["contrast"] = ["02", "01"]
    assert _send(client, design).status_code == 200
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"
    assert contexts[0]["confirmed_design"]["contrast"] == ["02", "01"]


def test_server_digests_reused_within_request_but_rechecked_after_run(tmp_path, monkeypatch):
    from collections import Counter

    from services.fusion_api.app import governance_pipeline

    client, storage, contexts, design, _ = _client(tmp_path, executes=True)
    calls = Counter()
    original = governance_pipeline.compute_file_sha256

    def counted(path):
        calls[path.name] += 1
        return original(path)

    monkeypatch.setattr(governance_pipeline, "compute_file_sha256", counted)
    monkeypatch.setattr(client.app.state.deps, "compute_file_sha256", counted)
    _send(client, design)
    # Once before runtime, once again for the final gate; no cross-run digest cache.
    assert calls == {"a.csv": 2, "b.csv": 2}
    calls.clear()
    _send(client)
    assert calls == {"a.csv": 2, "b.csv": 2}
    assert contexts[0]["confirmed_design"] == contexts[1]["confirmed_design"]
    assert storage.get_dataset_manifest("study")["validation_status"] == "PASSED"


def test_new_attachment_does_not_reuse_historical_confirmed_design(tmp_path):
    client, storage, contexts, design, workspace = _client(tmp_path)
    assert _send(client, design).status_code == 200
    historical_context = contexts[-1]

    new_path = workspace / "new_matrix.tsv"
    new_path.write_text("feature\tnew_1\tnew_2\nM1\t1\t2\n")
    storage.add_file(
        "study",
        StoredFile(
            id="new-matrix",
            name=new_path.name,
            path=new_path.name,
            mime_type="text/tab-separated-values",
            size_bytes=new_path.stat().st_size,
        ),
        kind="file",
    )

    response = client.post(
        "/api/v1/sessions/study/messages",
        json={"message": "分析这次新上传的数据", "files": [new_path.name]},
    )
    assert response.status_code == 200
    current = contexts[-1]
    assert historical_context["confirmed_design"] is not None
    assert current["confirmed_design"] is None
    assert [item["id"] for item in current["inputs"]] == ["new-matrix"]
    assert storage.get_research_contract("study")["contrast"] == design["contrast"]
    run_context = storage.list_runs("study")[-1].metadata["input_context"]
    assert [item["id"] for item in run_context["available_inputs"]] == ["matrix", "metadata", "new-matrix"]
    assert run_context["contract"]["comparison"] == "unspecified"
    assert run_context["manifest"]["validation_status"] == "NOT_RUN"

    assert _send(client, message="继续分析刚才的数据").status_code == 200
    follow_up = contexts[-1]
    assert follow_up["confirmed_design"] is None
    assert [item["id"] for item in follow_up["inputs"]] == ["new-matrix"]
    follow_up_context = storage.list_runs("study")[-1].metadata["input_context"]
    assert [item["id"] for item in follow_up_context["inputs"]] == ["new-matrix"]

    new_path.write_text("feature\tnew_1\tnew_2\nM1\t10\t20\n")
    assert _send(client, message="继续检查变化后的文件").status_code == 200
    changed_follow_up = contexts[-1]
    assert changed_follow_up["confirmed_design"] is None
    assert [item["id"] for item in changed_follow_up["inputs"]] == ["new-matrix"]
    changed_context = storage.list_runs("study")[-1].metadata["input_context"]
    assert changed_context["contract"]["comparison"] == "unspecified"
    assert changed_context["manifest"]["validation_status"] == "NOT_RUN"


def test_retry_inherited_inputs_preserves_original_design_after_an_unrelated_run(tmp_path):
    client, storage, contexts, design, _ = _client(tmp_path)
    assert _send(client, design).status_code == 200
    first = _send(client, message="Check again")
    original = contexts[-1]
    url = "/api/v1/sessions/study"
    new = client.post(f"{url}/files/upload?filename=later.csv", content=b"x,y\n1,2\n")
    assert new.status_code == 201
    assert client.post(f"{url}/messages", json={"message": "Check again", "files": [new.json()["path"]]}).is_success
    assert contexts[-1]["confirmed_design"] is None
    retry = client.post(
        f"{url}/messages", json={"message": "Check again", "files": [], "retry_run_id": first.headers["x-run-id"]}
    )
    assert retry.is_success
    assert contexts[-1]["inputs"] == original["inputs"]
    assert contexts[-1]["confirmed_design"] == original["confirmed_design"]
    assert contexts[-1]["confirmed_design"]["contrast"] == design["contrast"]
    retried = storage.get_run("study", retry.headers["x-run-id"])
    assert retried.metadata["files"] == ["a.csv", "b.csv"]
    assert retried.metadata["retry_run_id"] == first.headers["x-run-id"]


def test_unknown_message_attachment_is_rejected_before_run(tmp_path):
    client, storage, contexts, _, _ = _client(tmp_path)

    response = client.post(
        "/api/v1/sessions/study/messages",
        json={"message": "分析附件", "files": ["uploads/from-another-session.csv"]},
    )

    assert response.status_code == 422
    assert storage.list_runs("study") == []
    assert storage.get_session("study").messages == []
    assert contexts == []


def test_explicit_design_with_new_attachments_must_bind_those_attachments(tmp_path):
    client, storage, contexts, design, workspace = _client(tmp_path)
    new_path = workspace / "new_matrix.tsv"
    new_path.write_text("feature\tnew_1\tnew_2\nM1\t1\t2\n")
    storage.add_file(
        "study",
        StoredFile(
            id="new-matrix",
            name=new_path.name,
            path=new_path.name,
            mime_type="text/tab-separated-values",
            size_bytes=new_path.stat().st_size,
        ),
        kind="file",
    )

    response = client.post(
        "/api/v1/sessions/study/messages",
        json={"message": "分析附件", "files": [new_path.name], "design_context": design},
    )

    assert response.status_code == 422
    assert storage.list_runs("study") == []
    assert storage.get_research_contract("study") is None
    assert contexts == []
