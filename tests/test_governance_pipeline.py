from __future__ import annotations

import json

import pandas as pd
import pytest

from omics_assistant.report import ScientificReportGenerator
from services.fusion_api.app.governance_pipeline import (
    _parse_de_result,
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import ChatSession, EventRecord, RunRecord, StoredFile
from services.fusion_api.app.storage import SQLiteFusionStorage


def _storage_with_session(session_id: str = "sess-governance-pipeline") -> tuple[SQLiteFusionStorage, ChatSession]:
    storage = SQLiteFusionStorage(":memory:")
    session = ChatSession(id=session_id)
    storage.save_session(session)
    return storage, session


def _register_inputs(storage, session, *paths):
    for path in paths:
        storage.add_file(
            session.id,
            StoredFile(
                id=f"input-{path.name}",
                name=path.name,
                path=path.name,
                mime_type="text/csv",
                size_bytes=path.stat().st_size,
            ),
            kind="file",
        )


def test_generic_prompt_does_not_invent_bulk_rna_contract() -> None:
    storage, session = _storage_with_session()

    contract = ensure_session_contract(storage, session, "请检查我上传的数据并告诉我可以做什么")

    assert contract["modality"] == "unspecified"
    assert contract["comparison"] == "unspecified"
    assert contract["experimental_unit"] == "unspecified"
    assert contract["required_validation"] == []


def test_negated_rna_reference_does_not_set_bulk_rna_contract() -> None:
    storage, session = _storage_with_session()

    contract = ensure_session_contract(
        storage,
        session,
        "我有一个数值矩阵。不要假设这是 RNA-seq，不要执行统计检验。",
    )

    assert contract["modality"] == "unspecified"
    assert contract["experimental_unit"] == "unspecified"
    assert contract["minimum_replicates_per_group"] == 0
    assert contract["required_validation"] == []


def test_bulk_rna_prompt_gets_bulk_rna_contract_without_inventing_comparison() -> None:
    storage, session = _storage_with_session()

    contract = ensure_session_contract(storage, session, "分析这个 RNA-seq 基因表达计数矩阵")

    assert contract["modality"] == "bulk_rna_seq"
    assert contract["comparison"] == "unspecified"
    assert contract["required_validation"]


def test_finalize_without_inputs_records_not_run_and_no_claim(tmp_path) -> None:
    storage, _ = _storage_with_session()

    finalize_session_governance(storage, "sess-governance-pipeline", workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest("sess-governance-pipeline")
    assert manifest is not None
    assert manifest["sample_count"] == 0
    assert manifest["feature_count"] == 0
    assert manifest["groups"] == {}
    assert manifest["validation_status"] == "NOT_RUN"

    results = storage.get_validation_results("sess-governance-pipeline")
    assert results
    assert not any(result["passed"] for result in results)
    assert all(result["details"]["status"] == "NOT_RUN" for result in results)
    assert storage.get_claims("sess-governance-pipeline") == []
    assert storage.get_evidences("sess-governance-pipeline") == []
    assert storage.get_research_brief("sess-governance-pipeline") is None
    assert storage.get_critic_review("sess-governance-pipeline") is None


def test_generic_matrix_manifest_does_not_call_it_a_gene_count_matrix(tmp_path) -> None:
    storage, session = _storage_with_session()
    ensure_session_contract(storage, session, "只检查这个通用数值矩阵的结构")
    (tmp_path / "generic_matrix.csv").write_text(
        "feature,s1,s2\nf1,1,2\nf2,3,4\n",
        encoding="utf-8",
    )
    _register_inputs(storage, session, tmp_path / "generic_matrix.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest is not None
    assert manifest["modality"] == "unspecified"
    assert manifest["data_type"] == "numeric_matrix"


def test_metabolomics_inputs_are_summarized_without_bulk_rna_validation(tmp_path) -> None:
    storage, session = _storage_with_session()
    ensure_session_contract(
        storage,
        session,
        "比较 treated 和 control 的代谢组丰度；不要使用 RNA-seq 或 DESeq2。",
    )
    (tmp_path / "metabolomics_abundance.csv").write_text(
        "metabolite,control_1,control_2,treated_1,treated_2\nM1,10,12,20,22\nM2,100,90,50,45\n",
        encoding="utf-8",
    )
    (tmp_path / "sample_metadata.csv").write_text(
        "sample,group\ncontrol_1,control\ncontrol_2,control\ntreated_1,treated\ntreated_2,treated\n",
        encoding="utf-8",
    )
    _register_inputs(storage, session, tmp_path / "metabolomics_abundance.csv", tmp_path / "sample_metadata.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest is not None
    assert manifest["modality"] == "metabolomics"
    assert manifest["data_type"] == "metabolite_abundance_matrix"
    assert manifest["sample_count"] == 4
    assert manifest["feature_count"] == 2
    assert manifest["groups"] == {"control": 2, "treated": 2}
    assert manifest["validation_status"] == "PASSED"
    results = storage.get_validation_results(session.id)
    assert any(result["check_name"] == "omics_missingness_qc" for result in results)
    assert not any(result["check_name"] == "count_matrix_integrity" for result in results)


def test_not_run_status_survives_sqlite_persistence(tmp_path) -> None:
    storage = SQLiteFusionStorage(str(tmp_path / "fusion.sqlite3"))
    session = ChatSession(id="sess-governance-sqlite")
    storage.save_session(session)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    finalize_session_governance(storage, session.id, workspace_dir=workspace)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest is not None
    assert manifest["validation_status"] == "NOT_RUN"
    results = storage.get_validation_results(session.id)
    assert results
    assert all(result["passed"] is False for result in results)
    assert all(result["details"]["status"] == "NOT_RUN" for result in results)
    assert storage.get_claims(session.id) == []


def test_finalize_with_inputs_but_without_results_does_not_invent_scientific_output(tmp_path) -> None:
    storage, session = _storage_with_session()
    ensure_session_contract(
        storage,
        session,
        "比较 treated 和 control 的 bulk RNA-seq 差异表达",
    )
    counts = pd.DataFrame(
        {
            "control_1": [10, 20],
            "control_2": [11, 19],
            "treated_1": [30, 8],
            "treated_2": [32, 7],
        },
        index=["GeneA", "GeneB"],
    )
    metadata = pd.DataFrame(
        {"condition": ["control", "control", "treated", "treated"]},
        index=["control_1", "control_2", "treated_1", "treated_2"],
    )
    counts.to_csv(tmp_path / "counts.csv")
    metadata.to_csv(tmp_path / "metadata.csv")
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest is not None
    assert manifest["sample_count"] == 4
    assert manifest["feature_count"] == 2
    assert manifest["groups"] == {"control": 2, "treated": 2}
    assert manifest["validation_status"] == "PASSED"

    results = storage.get_validation_results(session.id)
    consensus = next(result for result in results if result["check_name"] == "dual_engine_consensus_concordance")
    assert consensus["passed"] is False
    assert consensus["details"]["status"] == "NOT_RUN"
    assert storage.get_claims(session.id) == []


@pytest.mark.parametrize(
    ("parameters", "total", "up", "down"),
    [
        ({}, 2, 1, 1),
        ({"fdr_threshold": 0, "log2fc_threshold": 0}, 0, 0, 0),
        ({"fdr_threshold": 0.9, "log2fc_threshold": 0}, 3, 2, 1),
        ({"fdr_threshold": 0.01, "log2fc_threshold": 2.1}, 1, 1, 0),
    ],
)
def test_finalize_claim_uses_only_real_result_values(tmp_path, parameters, total, up, down) -> None:
    storage, session = _storage_with_session()
    ensure_session_contract(
        storage,
        session,
        "比较 treated 和 control 的 bulk RNA-seq 差异表达",
    )
    pd.DataFrame(
        {
            "control_1": [10, 20, 5],
            "control_2": [11, 19, 6],
            "treated_1": [30, 8, 5],
            "treated_2": [32, 7, 6],
        },
        index=["GeneA", "GeneB", "GeneC"],
    ).to_csv(tmp_path / "counts.csv")
    pd.DataFrame(
        {"condition": ["control", "control", "treated", "treated"]},
        index=["control_1", "control_2", "treated_1", "treated_2"],
    ).to_csv(tmp_path / "metadata.csv")
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")
    pd.DataFrame(
        {
            "gene": ["GeneA", "GeneB", "GeneC"],
            "log2FoldChange": [2.1, -1.4, 0.2],
            "padj": [0.001, 0.01, 0.8],
        }
    ).to_csv(tmp_path / "de_results.csv", index=False)

    if parameters:
        (tmp_path / ".protocol_params.json").write_text(json.dumps({"fdr_threshold": 0.6}))
    run = RunRecord(id="run-result", session_id=session.id, metadata={"parameters": parameters})
    storage.create_run(run)
    artifact = StoredFile(
        id="artifact-result", name="de_results.csv", path="de_results.csv", mime_type="text/csv", size_bytes=1
    )
    storage.add_file(session.id, artifact, kind="artifact")
    storage.append_event(
        EventRecord(
            event_id="event-result",
            run_id=run.id,
            session_id=session.id,
            sequence=1,
            type="artifact_created",
            payload={"metadata": artifact.to_dict()},
        )
    )
    finalize_session_governance(storage, session.id, workspace_dir=tmp_path, run_id=run.id)

    claims = storage.get_claims(session.id)
    assert len(claims) == 1
    claim = claims[0]
    summary = claim["effect_summary"]
    assert (summary["total_degs"], summary["up"], summary["down"]) == (total, up, down)
    assert summary.get("top_up") == ("GeneA" if up else None)
    assert summary.get("top_down") == ("GeneB" if down else None)
    fdr = float(parameters.get("fdr_threshold", 0.05))
    lfc = float(parameters.get("log2fc_threshold", 1))
    assert f"adjusted p < {fdr} and |log2FC| >= {lfc}" in claim["statement"]
    assert claim["provenance"]["parameters"] == {"fdr_threshold": fdr, "log2fc_threshold": lfc}
    assert "Dual-engine" not in claim["statement"]
    assert claim["confidence"] == "moderate"
    assert claim["status"] == "provisional"
    assert any("execution" in limitation.lower() for limitation in claim["limitations"])
    assert claim["provenance"]["runner_backend"] == "unknown"
    assert claim["provenance"]["image"] is None
    assert claim["provenance"]["image_digest"] is None
    assert claim["provenance"]["code_hash"] is None
    assert claim["provenance"]["execution_id"] == run.id
    assert claim["provenance"]["executed_at"] == run.started_at
    fdr_gate = next(
        item for item in storage.get_validation_results(session.id) if item["check_name"] == "multiple_testing_control"
    )
    assert fdr_gate["passed"] is False
    assert fdr_gate["details"]["status"] == "NOT_RUN"
    assert "fdr_applied" not in claim["effect_summary"]
    assert "fdr_threshold" not in claim["effect_summary"]


def test_de_result_uses_gene_id_as_feature_identity_without_changing_source(tmp_path):
    source = tmp_path / "de_results.csv"
    source.write_text("gene_id,log2FoldChange,padj\nENSG000001,2.1,0.001\nENSG000002,-1.4,0.01\n")
    original = source.read_bytes()
    artifact = StoredFile(
        id="result",
        name=source.name,
        path=source.name,
        mime_type="text/csv",
        size_bytes=source.stat().st_size,
    )

    frame, summary, candidates, error = _parse_de_result(artifact, tmp_path)

    assert error is None
    assert frame is not None
    assert frame.index.tolist() == ["ENSG000001", "ENSG000002"]
    assert summary is not None
    assert summary["top_up"] == "ENSG000001"
    assert summary["top_down"] == "ENSG000002"
    assert candidates == ["ENSG000001", "ENSG000002"]
    report = ScientificReportGenerator().generate(session_id="study", de_results=frame)
    assert "ENSG000001" in report.markdown_content
    assert "ENSG000002" in report.markdown_content
    assert "| **0** |" not in report.markdown_content
    assert "| **1** |" not in report.markdown_content
    assert source.read_bytes() == original


def test_de_result_without_trustworthy_feature_id_never_uses_range_index_as_gene(tmp_path):
    source = tmp_path / "de_results.csv"
    source.write_text("log2FoldChange,padj\n2.1,0.001\n-1.4,0.01\n")
    artifact = StoredFile(
        id="result",
        name=source.name,
        path=source.name,
        mime_type="text/csv",
        size_bytes=source.stat().st_size,
    )

    frame, summary, candidates, error = _parse_de_result(artifact, tmp_path)

    assert error is None
    assert frame is None
    assert summary is not None
    assert "top_up" not in summary
    assert "top_down" not in summary
    assert candidates == []


def test_invalid_result_without_feature_ids_never_exposes_range_index_to_report(tmp_path):
    source = tmp_path / "de_results.csv"
    source.write_text("log2FoldChange\n2.1\n-1.4\n")
    artifact = StoredFile(
        id="result",
        name=source.name,
        path=source.name,
        mime_type="text/csv",
        size_bytes=source.stat().st_size,
    )

    frame, summary, candidates, error = _parse_de_result(artifact, tmp_path)

    assert frame is None
    assert summary is None
    assert candidates == []
    assert "lacks" in error.lower()


def test_duplicate_feature_ids_are_not_used_as_report_row_identity(tmp_path):
    source = tmp_path / "de_results.csv"
    source.write_text("gene_id,log2FoldChange,padj\nENSG000001,2.1,0.001\nENSG000001,-1.4,0.01\n")
    artifact = StoredFile(
        id="result",
        name=source.name,
        path=source.name,
        mime_type="text/csv",
        size_bytes=source.stat().st_size,
    )

    frame, summary, candidates, error = _parse_de_result(artifact, tmp_path)

    assert error is None
    assert frame is None
    assert summary is not None
    assert candidates == []


def test_de_result_with_no_finite_effect_adjusted_pairs_cannot_support_claim(tmp_path):
    source = tmp_path / "de_results.csv"
    source.write_text("gene_id,log2FoldChange,padj\nENSG000001,,\nENSG000002,,\n")
    artifact = StoredFile(
        id="result",
        name=source.name,
        path=source.name,
        mime_type="text/csv",
        size_bytes=source.stat().st_size,
    )

    frame, summary, candidates, error = _parse_de_result(artifact, tmp_path)

    assert frame is not None
    assert summary is None
    assert candidates == []
    assert "finite" in error.lower()


def test_unregistered_workspace_csvs_are_not_inputs(tmp_path):
    storage, session = _storage_with_session()
    ensure_session_contract(storage, session, "bulk RNA-seq")
    (tmp_path / "counts.csv").write_text("gene,s1,s2\nG1,1,2\n")
    (tmp_path / "metadata.csv").write_text("sample,condition\ns1,control\ns2,treated\n")
    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)
    assert storage.get_dataset_manifest(session.id)["validation_status"] == "NOT_RUN"
    assert storage.get_dataset_manifest(session.id)["sample_count"] == 0


def test_explicit_missing_condition_column_is_not_replaced(tmp_path):
    storage, session = _storage_with_session()
    contract = ensure_session_contract(storage, session, "bulk RNA-seq")
    contract["condition_col"] = "arm"
    storage.save_research_contract(session.id, contract)
    (tmp_path / "counts.csv").write_text("gene,c1,c2,t1,t2\nG1,1,2,3,4\n")
    (tmp_path / "metadata.csv").write_text("sample,condition\nc1,control\nc2,control\nt1,treated\nt2,treated\n")
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")
    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)
    assert storage.get_dataset_manifest(session.id)["validation_status"] == "FAILED"
    results = storage.get_validation_results(session.id)
    failure = next(item for item in results if item["check_name"] == "condition_column_available")
    assert failure["passed"] is False
    assert failure["severity"] == "HARD_FAIL"
    assert failure["details"]["status"] == "FAILED"
    assert not any(item["check_name"] == "input_files_readable" for item in results)


def test_unmapped_condition_role_is_not_run_not_unreadable(tmp_path):
    storage, session = _storage_with_session()
    ensure_session_contract(storage, session, "比较 treated 和 control 的 bulk RNA-seq 差异表达")
    pd.DataFrame(
        {
            "s1": [10, 20],
            "s2": [11, 19],
            "s3": [12, 21],
            "s4": [9, 18],
            "s5": [30, 8],
            "s6": [32, 7],
            "s7": [29, 9],
            "s8": [31, 6],
        },
        index=["GeneA", "GeneB"],
    ).to_csv(tmp_path / "counts.csv")
    pd.DataFrame(
        {
            "donor_id": ["d1", "d2", "d3", "d4", "d1", "d2", "d3", "d4"],
            "dexamethasone": ["untreated"] * 4 + ["treated_1uM_18h"] * 4,
        },
        index=[f"s{i}" for i in range(1, 9)],
    ).to_csv(tmp_path / "metadata.csv")
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest["sample_count"] == 8
    assert manifest["feature_count"] == 2
    assert manifest["groups"] == {}
    assert manifest["validation_status"] == "NOT_RUN"
    results = storage.get_validation_results(session.id)
    mapping = next(item for item in results if item["check_name"] == "condition_column_mapping")
    assert mapping["passed"] is False
    assert mapping["severity"] == "INFO"
    assert mapping["details"]["status"] == "NOT_RUN"
    assert not any(item["check_name"] == "input_files_readable" for item in results)


def test_explicit_condition_and_paired_roles_run_deterministic_validation(tmp_path):
    storage, session = _storage_with_session()
    contract = ensure_session_contract(storage, session, "比较 treated 和 control 的 bulk RNA-seq 差异表达")
    contract.update(
        condition_col="dexamethasone",
        subject_col="donor_id",
        covariates=["donor_id"],
        contrast=["treated_1uM_18h", "untreated"],
    )
    storage.save_research_contract(session.id, contract)
    pd.DataFrame(
        {
            "s1": [10, 20],
            "s2": [11, 19],
            "s3": [12, 21],
            "s4": [9, 18],
            "s5": [30, 8],
            "s6": [32, 7],
            "s7": [29, 9],
            "s8": [31, 6],
        },
        index=["GeneA", "GeneB"],
    ).to_csv(tmp_path / "counts.csv")
    pd.DataFrame(
        {
            "donor_id": ["d1", "d2", "d3", "d4", "d1", "d2", "d3", "d4"],
            "dexamethasone": ["untreated"] * 4 + ["treated_1uM_18h"] * 4,
        },
        index=[f"s{i}" for i in range(1, 9)],
    ).to_csv(tmp_path / "metadata.csv")
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest["groups"] == {"untreated": 4, "treated_1uM_18h": 4}
    assert manifest["validation_status"] == "PASSED"
    results = storage.get_validation_results(session.id)
    assert next(item for item in results if item["check_name"] == "paired_design_consistency")["passed"] is True
    assert next(item for item in results if item["check_name"] == "contrast_validity")["passed"] is True


def test_csv_parser_error_is_input_files_readable_hard_failure(tmp_path):
    storage, session = _storage_with_session()
    ensure_session_contract(storage, session, "比较 treated 和 control 的 bulk RNA-seq 差异表达")
    (tmp_path / "counts.csv").write_text('gene,s1,s2\nGeneA,"10,20\n', encoding="utf-8")
    (tmp_path / "metadata.csv").write_text(
        "sample,condition\ns1,control\ns2,treated\n",
        encoding="utf-8",
    )
    _register_inputs(storage, session, tmp_path / "counts.csv", tmp_path / "metadata.csv")

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    assert storage.get_dataset_manifest(session.id)["validation_status"] == "FAILED"
    results = storage.get_validation_results(session.id)
    failure = next(item for item in results if item["check_name"] == "input_files_readable")
    assert failure["passed"] is False
    assert failure["severity"] == "HARD_FAIL"
    assert failure["details"]["status"] == "FAILED"
