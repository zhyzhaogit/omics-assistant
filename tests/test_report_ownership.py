"""Frozen report text and archived files must belong to the same chat request."""

import io
import json
import zipfile

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.governance_pipeline import finalize_session_governance
from services.fusion_api.app.main import create_app
from tests.execution_events import execution_completed
from tests.test_run_evidence_reports import _setup

BASE = "/api/v1/sessions/study"


def test_chat_report_question_and_export_follow_the_owning_run(tmp_path):
    class Runtime:
        def create_session(self, *, session_id, workspace_path):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, run_id, **kwargs):
            if message.startswith("Calculate"):
                yield AgentEvent(
                    type="execution_started",
                    session_id=session_id,
                    run_id=run_id,
                    metadata={"run_id": run_id, "action_id": "calculate"},
                )
                result = tmp_path / session_id / f"{message[-1]}.csv"
                result.write_text(f"value\n{message[-1]}\n")
                yield execution_completed(session_id, run_id, "calculate")
                yield AgentEvent(
                    type="artifact_created",
                    session_id=session_id,
                    metadata={
                        "name": result.name,
                        "path": result.name,
                        "mime_type": "text/csv",
                        "size_bytes": result.stat().st_size,
                    },
                )
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path), storage_path=str(tmp_path / "db"))
    with TestClient(app) as client:
        assert client.post("/api/v1/sessions", json={"session_id": "study"}).is_success
        snapshots = {}
        for label in ("A", "B"):
            response = client.post(f"{BASE}/messages", json={"message": f"Calculate {label}"})
            run_id = response.headers["x-run-id"]
            report = client.get(f"{BASE}/scientific-report?run_id={run_id}").json()["report"]
            assert report["run_id"] == run_id
            snapshots[label] = report

        assert client.post(f"{BASE}/messages", json={"message": "Discuss C"}).is_success
        for label, report in snapshots.items():
            run_id = report["run_id"]
            question = f"Calculate {label}"
            assert client.get(f"{BASE}/scientific-report?run_id={run_id}").json()["report"] == report
            assert report["title"] == f"Scientific Investigation Report: {question}"
            assert f"| 研究问题 | {question} |" in report["markdown_content"]
            response = client.get(f"{BASE}/export-dossier?run_id={run_id}")
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                metadata = json.loads(archive.read("METADATA.json"))
                assert metadata["run_id"] == run_id
                assert metadata["contract"]["primary_question"] == question
                assert archive.read("REPORT.md").decode() == report["markdown_content"]
                tables = [name for name in archive.namelist() if name.endswith(".csv")]
                assert len(tables) == 1 and tables[0].endswith(f"{label}.csv")
                assert archive.read(tables[0]).decode() == f"value\n{label}\n"


def test_followup_question_preserves_confirmed_comparison(tmp_path):
    client, storage, _, design = _setup(tmp_path)
    assert client.post(f"{BASE}/messages", json={"message": "Initial analysis", "design_context": design}).is_success
    response = client.post(f"{BASE}/messages", json={"message": "Calculate B"})
    run_id = response.headers["x-run-id"]
    evidence = storage.get_run("study", run_id).metadata["governance"]
    assert evidence["contract"]["primary_question"] == "Calculate B"
    assert evidence["confirmed_design"]["contrast"] == design["contrast"]
    assert "| 分析对比 | `treated_vs_control` |" in evidence["report"]["markdown_content"]
    assert storage.get_research_contract("study")["primary_question"] == "Initial analysis"


def test_delayed_generation_uses_the_requested_run_even_after_newer_messages(tmp_path):
    client, storage, workspace, design = _setup(tmp_path)
    assert client.post(f"{BASE}/messages", json={"message": "Calculate A", "design_context": design}).is_success
    run_id = client.post(f"{BASE}/messages", json={"message": "Calculate B"}).headers["x-run-id"]
    context = storage.get_run("study", run_id).metadata["input_context"]
    assert client.post(f"{BASE}/messages", json={"message": "discussion"}).is_success

    evidence = finalize_session_governance(
        storage, "study", workspace_dir=workspace, run_id=run_id, input_context=context, persist=False
    )
    assert evidence["report"]["title"] == "Scientific Investigation Report: Calculate B"
