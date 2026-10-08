from __future__ import annotations

import pandas as pd

from services.fusion_api.app.governance_pipeline import (
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import ChatSession
from services.fusion_api.app.storage import MemoryFusionStorage, SQLiteFusionStorage


def _storage_with_session(session_id: str = "sess-governance-pipeline") -> tuple[MemoryFusionStorage, ChatSession]:
    storage = MemoryFusionStorage()
    session = ChatSession(id=session_id)
    storage.save_session(session)
    return storage, session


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
        "metabolite,control_1,control_2,treated_1,treated_2\n"
        "M1,10,12,20,22\n"
        "M2,100,90,50,45\n",
        encoding="utf-8",
    )
    (tmp_path / "sample_metadata.csv").write_text(
        "sample,group\n"
        "control_1,control\n"
        "control_2,control\n"
        "treated_1,treated\n"
        "treated_2,treated\n",
        encoding="utf-8",
    )

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    manifest = storage.get_dataset_manifest(session.id)
    assert manifest is not None
    assert manifest["modality"] == "metabolomics"
    assert manifest["data_type"] == "metabolite_abundance_matrix"
    assert manifest["sample_count"] == 4
    assert manifest["feature_count"] == 2
    assert manifest["groups"] == {"control": 2, "treated": 2}
    assert manifest["validation_status"] == "NOT_RUN"
    results = storage.get_validation_results(session.id)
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


def test_finalize_claim_uses_only_real_result_values(tmp_path) -> None:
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
    pd.DataFrame(
        {
            "gene": ["GeneA", "GeneB", "GeneC"],
            "log2FoldChange": [2.1, -1.4, 0.2],
            "padj": [0.001, 0.01, 0.8],
        }
    ).to_csv(tmp_path / "de_results.csv", index=False)

    finalize_session_governance(storage, session.id, workspace_dir=tmp_path)

    claims = storage.get_claims(session.id)
    assert len(claims) == 1
    claim = claims[0]
    assert claim["effect_summary"]["total_degs"] == 2
    assert claim["effect_summary"]["up"] == 1
    assert claim["effect_summary"]["down"] == 1
    assert claim["effect_summary"]["top_up"] == "GeneA"
    assert claim["effect_summary"]["top_down"] == "GeneB"
    assert "Dual-engine" not in claim["statement"]
    assert claim["confidence"] == "moderate"
    assert claim["provenance"]["runner_backend"] == "unknown"
    assert claim["provenance"]["image"] is None
    assert claim["provenance"]["image_digest"] is None
    assert claim["provenance"]["code_hash"] is None
