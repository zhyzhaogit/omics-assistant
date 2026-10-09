"""A prose guess or stale binding is never a current analysis contrast."""
import io
import json
import zipfile

import pytest
from services.fusion_api.app.governance_pipeline import ensure_session_contract

from tests.test_confirmed_study_design import _client, _send
from tests.test_governance_pipeline import _storage_with_session


@pytest.mark.parametrize("prompt", [
    "RNA-seq: compare treated and control",
    "不要假设 treated 和 control 分组，只检查矩阵",
    "WT vs KO proteomics",
    "比较处理组和对照组的代谢组",
])
def test_prose_does_not_create_comparison_authority(prompt):
    storage, session = _storage_with_session()
    contract = ensure_session_contract(storage, session, prompt)
    assert contract["comparison"] == "unspecified"


@pytest.mark.parametrize("state", ["unconfirmed", "current", "stale"])
def test_current_comparison_used_consistently_without_rewriting_history(tmp_path, monkeypatch, state):
    client, storage, contexts, design, workspace = _client(tmp_path)
    if state == "unconfirmed":
        storage.save_research_contract("study", {
            "session_id": "study", "primary_question": "Question", "modality": "bulk_rna_seq",
            "comparison": "old_guessed_vs_control", "organism": "human",
        })
    else:
        assert _send(client, design).status_code == 200
        if state == "stale":
            with (workspace / "a.csv").open("a") as handle:
                handle.write("g3,1,2,3,4\n")
    saved = storage.get_research_contract("study")
    expected = "treated_1uM_18h_vs_untreated" if state == "current" else "unspecified"
    # Read projections must not destroy old bindings or historical contract fields.
    current = client.get("/chat/sessions/study/contract").json()["contract"]
    assert current["comparison"] == expected
    assert bool(current.get("design_confirmed_at")) == (state == "current")
    assert (current.get("contrast") is not None) == (state == "current")
    report = client.get("/chat/sessions/study/scientific-report").json()["report"]
    assert f"| 分析对比 | `{expected}` |" in report["markdown_content"]
    response = client.get("/chat/sessions/study/export-dossier")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        metadata = json.loads(archive.read("METADATA.json"))
        assert metadata["contract"]["comparison"] == expected
    assert storage.get_research_contract("study") == saved

    queries, distilled = [], []
    from biomni.memory import GovernedMemoryService
    monkeypatch.setattr(GovernedMemoryService, "recall_memories", lambda self, query: queries.append(query) or [])
    assert client.get("/chat/sessions/study/memories").status_code == 200
    assert queries[0].target_condition == expected
    projection = client.get("/chat/sessions/study/projection").json()
    assert projection["governance"]["contract"]["comparison"] == expected
    assert queries[-1].target_condition == expected
    monkeypatch.setattr(GovernedMemoryService, "distill_from_session", lambda self, **kwargs: distilled.append(kwargs))
    storage.save_claim("study", {"claim_id": "claim-test", "statement": "Measured difference", "status": "SUPPORTED"})
    response = client.post("/chat/sessions/study/signoff", json={"signer_name": "Test Scientist"})
    assert response.status_code == 200
    assert distilled[0]["contract"]["comparison"] == expected
    assert f"| 分析对比 | `{expected}` |" in response.json()["report"]["markdown_content"]
    assert _send(client, message="继续说明，不改变原先确认的设计").status_code == 200
    assert contexts[-1]["comparison_hint"] == expected
    assert (contexts[-1]["confirmed_design"] is not None) == (state == "current")


def test_raw_contract_write_cannot_echo_unconfirmed_comparison_as_current(tmp_path):
    client, storage, _, _, _ = _client(tmp_path)
    raw = {"session_id": "study", "primary_question": "Question", "comparison": "WT_vs_KO"}
    response = client.post("/chat/sessions/study/contract", json=raw)
    assert response.status_code == 200
    assert response.json()["contract"]["comparison"] == "unspecified"
    assert storage.get_research_contract("study") == raw
