"""Phase 3 (v1.6.0) verification suite:

- Server-allowlisted BIOMNI_MODEL_PROFILES_JSON & 422 rejection on unknown profile or client base_url/api_key
- MCP prompt discovery fix for sessions with attached or workspace files
- 20,000+ row paginated, numeric-sorted, and filtered tabular explorer API (/table)
- Read-only Executor /metrics and Fusion API /api/v1/compute/metrics proxy
- RDKit /api/v1/chem/inspect delegation & validation
- Executable Research Protocols Hub (/api/v1/protocols & /launch) running real multi-stage Python code on Executor
"""

from __future__ import annotations

import hashlib
import json
import shutil
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import ExecutorClient
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import StoredFile

if TYPE_CHECKING:
    from pathlib import Path


def test_model_profiles_allowlist_never_leaks_secrets_and_blocks_client_overrides(tmp_path: Path, monkeypatch) -> None:
    profiles_cfg = [
        {
            "id": "fast",
            "label": "Fast Triage",
            "model": "gpt-4o-mini",
            "source": "Custom",
            "base_url": "https://secret-internal-gateway.local/v1",
            "api_key": "sk-top-secret-never-leak",
            "description": "Low-latency exploratory model",
        },
        {
            "id": "deep",
            "label": "Deep Reasoning",
            "model": "claude-sonnet-4-20250514",
            "source": "Anthropic",
            "api_key": "sk-ant-secret-key",
            "default": True,
            "description": "Multi-step omics reasoning",
        },
    ]
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps(profiles_cfg))

    captured_contexts: list[dict[str, Any]] = []

    class DummyRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s1", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, task_context=None, **kwargs):
            captured_contexts.append(dict(task_context or {}))
            yield AgentEvent(type="final_answer", session_id=session_id, content="Done.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=DummyRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)

    caps_resp = client.get("/api/v1/capabilities")
    assert caps_resp.status_code == 200
    raw_text = caps_resp.text
    assert "sk-top-secret-never-leak" not in raw_text
    assert "sk-ant-secret-key" not in raw_text
    assert "secret-internal-gateway.local" not in raw_text

    profiles = caps_resp.json()["runtime"]["model_profiles"]
    assert [p["id"] for p in profiles] == ["fast", "deep"]
    assert profiles[1]["default"] is True

    client.post("/api/v1/sessions", json={"session_id": "sess-mp"})

    # 1. Unknown model_profile_id -> 422
    bad_prof = client.post(
        "/api/v1/sessions/sess-mp/messages",
        json={"message": "Hello", "model_profile_id": "unapproved-model"},
    )
    assert bad_prof.status_code == 422

    # 2. Client attempting to smuggle base_url or api_key -> 422
    smuggle = client.post(
        "/api/v1/sessions/sess-mp/messages",
        json={"message": "Hello", "base_url": "https://attacker.example/v1"},
    )
    assert smuggle.status_code == 422
    smuggle_key = client.post(
        "/api/v1/sessions/sess-mp/messages",
        json={"message": "Hello", "api_key": "sk-attacker"},
    )
    assert smuggle_key.status_code == 422

    # 3. Valid allowlisted profile -> forwarded cleanly in task_context
    ok_resp = client.post(
        "/api/v1/sessions/sess-mp/messages",
        json={"message": "Run fast check", "model_profile_id": "fast"},
    )
    assert ok_resp.status_code == 200
    assert captured_contexts[-1]["model_profile_id"] == "fast"
    assert captured_contexts[-1]["model_profile_model"] == "gpt-4o-mini"


def test_mcp_prompt_discovery_injected_even_when_session_has_attached_or_workspace_files(
    tmp_path: Path, monkeypatch
) -> None:
    mcp_cfg = {
        "servers": [
            {
                "name": "chembl-rdkit",
                "command": ["python3", "-m", "services.chem_mcp"],
                "description": "RDKit & ChEMBL cheminformatics",
                "allowed_tools": ["evaluate_molecule_druglikeness"],
            }
        ]
    }
    monkeypatch.setenv("BIOMNI_MCP_SERVERS", json.dumps(mcp_cfg))

    from langchain_core.messages import AIMessage

    seen_prompts: list[str] = []

    class DummyLLM:
        def bind_tools(self, _tools):
            return self

        def stream(self, messages):
            seen_prompts.append(str(messages[0].content))
            yield AIMessage(content="Checked.")

    ws = tmp_path / "sess_mcp"
    ws.mkdir()
    (ws / "counts.csv").write_text("gene,s1\nEGFR,100\n", encoding="utf-8")

    empty_skills = SkillRegistry(know_how_dir=str(tmp_path / "no_skills"))
    adapter = NativeAgentAdapter(
        session_id="sess-mcp",
        workspace_path=str(ws),
        llm_factory=DummyLLM,
        skill_registry=empty_skills,
        mcp_tools_builder=lambda **_kwargs: ([], ["MCP server `chembl-rdkit` ready"]),
    )
    # Case A: explicit attached files
    list(adapter.stream_message("Screen EGFR inhibitors", files=["counts.csv"]))
    assert "chembl-rdkit" in seen_prompts[-1]
    assert "counts.csv" in seen_prompts[-1]

    # Case B: no attached files, but workspace inventory is non-empty
    list(adapter.stream_message("Summarize available compound screening tools", files=[]))
    assert "chembl-rdkit" in seen_prompts[-1]
    assert "counts.csv" in seen_prompts[-1]
    adapter.close()


def test_20000_row_tabular_explorer_pagination_sorting_and_filtering(tmp_path: Path) -> None:
    class DummyRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s1", "workspace_path": workspace_path}

    app = create_app(runtime_client_factory=DummyRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    storage = app.state.storage

    client.post("/api/v1/sessions", json={"session_id": "sess-big-table"})
    ws = tmp_path / "sess-big-table"
    ws.mkdir(parents=True, exist_ok=True)
    csv_path = ws / "deg_20k.csv"

    lines = ["gene,log2FoldChange,padj"]
    lines.append("TOP_HIT_EGFR,5.42,1e-48")
    for idx in range(1, 20_005):
        lfc = round(((idx % 40) - 20) * 0.12, 3)
        padj = round(min(0.999, 0.0005 + (idx / 25000.0)), 6)
        lines.append(f"GENE_{idx:05d},{lfc},{padj}")
    raw_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    csv_path.write_bytes(raw_bytes)

    art = StoredFile(
        id="art-20k",
        name="deg_20k.csv",
        path="deg_20k.csv",
        mime_type="text/csv",
        size_bytes=len(raw_bytes),
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )
    storage.add_file("sess-big-table", art, kind="artifact")

    # 1. Initial slice + total_rows == 20005
    p1 = client.get("/api/v1/sessions/sess-big-table/artifacts/art-20k/table?offset=0&limit=100")
    assert p1.status_code == 200
    body1 = p1.json()
    assert body1["total_rows"] == 20_005
    assert len(body1["rows"]) == 100
    assert "log2FoldChange" in body1["numeric_columns"]
    assert "padj" in body1["numeric_columns"]

    # 2. Deep offset beyond row 20,000
    deep = client.get("/api/v1/sessions/sess-big-table/artifacts/art-20k/table?offset=20000&limit=20")
    assert deep.status_code == 200
    assert len(deep.json()["rows"]) == 5

    # 3. Numeric descending sort by log2FoldChange puts TOP_HIT_EGFR (5.42) first
    sorted_desc = client.get(
        "/api/v1/sessions/sess-big-table/artifacts/art-20k/table?offset=0&limit=5&sort_by=log2FoldChange&sort_dir=desc"
    )
    assert sorted_desc.status_code == 200
    assert sorted_desc.json()["rows"][0][0] == "TOP_HIT_EGFR"

    # 4. Case-insensitive substring filter
    filtered = client.get("/api/v1/sessions/sess-big-table/artifacts/art-20k/table?q=top_hit_egfr")
    assert filtered.status_code == 200
    assert filtered.json()["filtered_rows"] == 1
    assert filtered.json()["rows"][0][0] == "TOP_HIT_EGFR"


def test_executor_metrics_and_executable_protocol_end_to_end(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", raising=False)
    exec_app = create_executor_app(workspace_root=str(tmp_path))
    exec_http = TestClient(exec_app)

    def _inproc_transport(method: str, url: str, *, json: dict[str, Any] | None = None, timeout: int | None = None):
        path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
        resp = exec_http.request(method, path, json=json)
        # Match ExecutorClient's urllib transport for synchronous HTTP rejections.
        if resp.is_error:
            raise HTTPError(url, resp.status_code, resp.reason_phrase, resp.headers, None)
        return resp.json()

    exec_client = ExecutorClient("http://executor.internal:8010", transport=_inproc_transport)

    class DummyRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s1", "workspace_path": workspace_path}

    app = create_app(
        runtime_client_factory=DummyRuntime,
        executor_client_factory=lambda: exec_client,
        workspace_root=str(tmp_path),
    )
    client = TestClient(app)

    # 1. Compute telemetry proxy returns live metrics without leaking executor.internal URL
    m_resp = client.get("/api/v1/compute/metrics")
    assert m_resp.status_code == 200
    m_body = m_resp.json()
    assert m_body["available"] is True
    assert m_body["cpu_count"] >= 1
    assert m_body["max_concurrent_leases"] >= 1
    assert "executor.internal" not in m_resp.text

    # 2. Protocols catalog
    cat = client.get("/api/v1/protocols")
    assert cat.status_code == 200
    proto_ids = [p["id"] for p in cat.json()["protocols"]]
    assert {
        "dual_engine_consensus_deg",
        "scanpy_scrna_qc_annotation",
        "clinical_survival_cox_km",
        "target_chembl_rdkit_screening",
    }.issubset(set(proto_ids))

    # 3. Launch Dual-Engine Consensus DEG synchronously on the real in-process Python executor
    proj = client.post("/api/v1/projects", json={"title": "Protocol Verification Study"}).json()
    launch = client.post(
        "/api/v1/protocols/dual_engine_consensus_deg/launch",
        json={
            "project_id": proj["id"],
            "use_demo_cohort": True,
            "parameters": {"fdr_threshold": 0.05, "log2fc_threshold": 1.0},
            "run_synchronously": True,
        },
    )
    assert launch.status_code == 200, launch.text
    l_body = launch.json()
    sess_id = l_body["session_id"]
    run_id = l_body["run_id"]

    # A consensus requires a real R stage. No protocol generates validation primers.
    plan = client.get(f"/api/v1/sessions/{sess_id}/plan").json()
    assert len(plan["steps"]) == 3

    arts = client.get(f"/api/v1/sessions/{sess_id}/artifacts").json()["artifacts"]
    art_names = {a["name"] for a in arts}

    primers = client.get(f"/api/v1/sessions/{sess_id}/bio/validation-primers").json()
    assert primers["status"] == "NOT_RUN"
    assert primers["total"] == 0
    assert "validation_primers.json" not in art_names
    assert plan["steps"][0]["status"] == "completed"
    if shutil.which("Rscript") is None:
        run = app.state.storage.get_run(sess_id, run_id)
        assert l_body["status"] == run.status == "failed"
        _, rejected = run.metadata["protocol_execution"]["stages"]
        assert rejected["error_code"] == "executor_execution_rejected"
        assert rejected["http_status"] == 400
        assert not app.state.storage.has_cancellation_request(sess_id, run_id)
        assert plan["steps"][1]["status"] == "failed"
        assert "consensus_de_results.csv" not in art_names
        return
    assert l_body["status"] == "completed"
    assert all(s["status"] == "completed" for s in plan["steps"])
    assert {"consensus_de_results.csv", "consensus_volcano.png", "r_de_results.csv"} <= art_names

    rep = client.get(f"/api/v1/sessions/{sess_id}/scientific-report?run_id={run_id}")
    assert rep.status_code == 200
    assert rep.json()["report"]["run_id"] == run_id
    assert "FKBP5" in rep.json()["report"]["markdown_content"]


def test_tabular_explorer_handles_latin1_duplicate_headers_and_blank_csv(tmp_path: Path) -> None:
    class DummyRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s1", "workspace_path": workspace_path}

    app = create_app(runtime_client_factory=DummyRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    storage = app.state.storage
    client.post("/api/v1/sessions", json={"session_id": "sess-edge-table"})
    ws = tmp_path / "sess-edge-table"
    ws.mkdir(parents=True, exist_ok=True)

    # 1. Latin-1 encoded CSV with micro symbol (0xb5)
    latin_bytes = "gene,dose\nEGFR,10 \xb5M\nALK,5 \xb5M\n".encode("latin-1")
    (ws / "latin.csv").write_bytes(latin_bytes)
    storage.add_file(
        "sess-edge-table",
        StoredFile(
            id="art-latin", name="latin.csv", path="latin.csv", mime_type="text/csv", size_bytes=len(latin_bytes)
        ),
        kind="artifact",
    )
    r_latin = client.get("/api/v1/sessions/sess-edge-table/artifacts/art-latin/table")
    assert r_latin.status_code == 200
    assert r_latin.json()["total_rows"] == 2

    # 2. Duplicate / unnamed column headers (,feature_id,padj)
    dup_bytes = b",feature_id,padj\nEGFR,EGFR_SYM,0.002\nTP53,TP53_SYM,0.015\n"
    (ws / "dup.csv").write_bytes(dup_bytes)
    storage.add_file(
        "sess-edge-table",
        StoredFile(id="art-dup", name="dup.csv", path="dup.csv", mime_type="text/csv", size_bytes=len(dup_bytes)),
        kind="artifact",
    )
    r_dup = client.get("/api/v1/sessions/sess-edge-table/artifacts/art-dup/table?sort_by=feature_id_2&sort_dir=desc")
    assert r_dup.status_code == 200
    assert r_dup.json()["columns"] == ["feature_id", "feature_id_2", "padj"]
    assert r_dup.json()["rows"][0][1] == "TP53_SYM"

    # 3. Whitespace-only non-zero-byte CSV
    blank_bytes = b"   \n\n"
    (ws / "blank.csv").write_bytes(blank_bytes)
    storage.add_file(
        "sess-edge-table",
        StoredFile(
            id="art-blank", name="blank.csv", path="blank.csv", mime_type="text/csv", size_bytes=len(blank_bytes)
        ),
        kind="artifact",
    )
    r_blank = client.get("/api/v1/sessions/sess-edge-table/artifacts/art-blank/table")
    assert r_blank.status_code == 200
    assert r_blank.json()["rows"] == []


def test_model_profiles_malformed_json_graceful_fallback_and_env_key_indirection(tmp_path: Path, monkeypatch) -> None:
    from omics_assistant.model_profiles import resolve_model_profile

    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", "{broken-json-array")
    app = create_app(workspace_root=str(tmp_path))
    client = TestClient(app)

    caps = client.get("/api/v1/capabilities")
    assert caps.status_code == 200
    assert caps.json()["runtime"]["model_profiles"][0]["id"] == "default"
    assert resolve_model_profile(None).id == "default"

    monkeypatch.setenv("CUSTOM_FAST_API_KEY", "sk-resolved-from-env")
    monkeypatch.setenv(
        "BIOMNI_MODEL_PROFILES_JSON",
        json.dumps([{"id": "fast", "label": "Fast", "model": "gpt-4o-mini", "api_key_env": "CUSTOM_FAST_API_KEY"}]),
    )
    resolved = resolve_model_profile("fast")
    assert resolved.api_key == "sk-resolved-from-env"
    assert "sk-resolved-from-env" not in json.dumps(resolved.public_dict())


def test_launch_protocol_uses_project_shared_drive_and_avoids_orphan_sessions(tmp_path: Path) -> None:
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    exec_app = create_executor_app(workspace_root=str(workspace_root))
    exec_http = TestClient(exec_app)

    def _inproc_transport(method: str, url: str, *, json: dict[str, Any] | None = None, timeout: int | None = None):
        path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
        resp = exec_http.request(method, path, json=json)
        resp.raise_for_status()
        return resp.json()

    exec_client = ExecutorClient("http://executor.internal:8010", transport=_inproc_transport)

    class DummyRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "s1", "workspace_path": workspace_path}

    app = create_app(
        runtime_client_factory=DummyRuntime,
        executor_client_factory=lambda: exec_client,
        workspace_root=str(workspace_root),
    )
    client = TestClient(app)
    proj = client.post("/api/v1/projects", json={"title": "Shared Drive Protocol"}).json()
    proj_id = proj["id"]

    # Missing shared file must 404 without creating an orphaned session.
    before_sessions = client.get("/api/v1/sessions").json()["sessions"]
    missing_resp = client.post(
        "/api/v1/protocols/target_chembl_rdkit_screening/launch",
        json={
            "project_id": proj_id,
            "use_demo_cohort": False,
            "matrix_project_file_id": "pfile-does-not-exist",
            "run_synchronously": True,
        },
    )
    assert missing_resp.status_code == 404
    assert client.get("/api/v1/sessions").json()["sessions"] == before_sessions

    # Uploaded shared-drive matrix + metadata must resolve via _project_shared_workspace and launch cleanly.
    matrix_csv = b"gene,s1,s2,s3,s4\nFKBP5,10,12,120,130\nTP53,50,55,48,52\n"
    meta_csv = b"sample_id,condition\ns1,control\ns2,control\ns3,treated\ns4,treated\n"
    mf = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=counts.csv&category=uploads",
        content=matrix_csv,
        headers={"Content-Type": "text/csv"},
    )
    df = client.post(
        f"/api/v1/projects/{proj_id}/files/upload?filename=meta.csv&category=uploads",
        content=meta_csv,
        headers={"Content-Type": "text/csv"},
    )
    assert mf.status_code == 201 and df.status_code == 201

    launch = client.post(
        "/api/v1/protocols/dual_engine_consensus_deg/launch",
        json={
            "project_id": proj_id,
            "use_demo_cohort": False,
            "matrix_project_file_id": mf.json()["id"],
            "metadata_project_file_id": df.json()["id"],
            "run_synchronously": True,
        },
    )
    assert launch.status_code == 200, launch.text
    sess_id = launch.json()["session_id"]
    session_files = client.get(f"/api/v1/sessions/{sess_id}/files").json()["files"]
    assert {f["name"] for f in session_files} == {"counts.csv", "meta.csv"}
