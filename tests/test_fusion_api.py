import json

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import _title_from_message, create_app


def test_fusion_api_openapi_schema_builds_with_template_request_model():
    schema = create_app().openapi()

    template_operation = schema["paths"]["/api/v1/templates"]["post"]
    request_schema = template_operation["requestBody"]["content"]["application/json"]["schema"]
    assert request_schema["$ref"].endswith("/CreateTemplateRequest")


def test_fusion_api_health_does_not_call_runtime():
    called = []

    class FakeRuntimeClient:
        def __init__(self):
            called.append(True)

    client = TestClient(create_app(runtime_client_factory=FakeRuntimeClient))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "omics-assistant-api"}
    assert called == []


def test_fusion_api_create_session_creates_runtime_session_and_stores_local_session():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            assert workspace_path == "workspace/sess-1"
            assert session_id == "sess-1"
            return {"session_id": "sess-1", "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.post("/api/v1/sessions", json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"})

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "sess-1"
    assert body["workspace_path"] == "workspace/sess-1"
    assert body["message_count"] == 0


def test_fusion_api_rejects_duplicate_active_session_id():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    first = client.post("/api/v1/sessions", json={"session_id": "sess-dup", "workspace_path": "workspace/original"})
    assert first.status_code == 200

    duplicate = client.post(
        "/api/v1/sessions", json={"session_id": "sess-dup", "workspace_path": "workspace/overwrite"}
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Session already exists"
    assert client.get("/api/v1/sessions/sess-dup").json()["workspace_path"] == "workspace/original"


def test_fusion_api_defaults_workspace_path_to_session_id_for_executor_ready_sessions():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            assert session_id == "sess-1"
            assert workspace_path == "sess-1"
            return {"session_id": session_id, "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    assert response.status_code == 200
    assert response.json()["workspace_path"] == "sess-1"


def test_fusion_api_rejects_path_unsafe_session_id_before_runtime_creation():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            raise AssertionError("runtime should not be called for invalid session id")

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.post("/api/v1/sessions", json={"session_id": "bad/session"})

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe session id"


def test_fusion_api_rejects_workspace_path_that_collapses_to_workspace_root():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            raise AssertionError("runtime should not be called for unsafe workspace path")

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    for workspace_path in ("", "."):
        response = client.post(
            "/api/v1/sessions",
            json={"session_id": f"sess-root-{workspace_path or 'empty'}", "workspace_path": workspace_path},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Unsafe workspace path"


def test_fusion_api_rejects_workspace_path_that_resolves_to_workspace_root(tmp_path):
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            raise AssertionError("runtime should not be called for unsafe workspace path")

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))

    for workspace_path in ("subdir/..", str(tmp_path)):
        response = client.post(
            "/api/v1/sessions",
            json={"session_id": "sess-root-resolved", "workspace_path": workspace_path},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Unsafe workspace path"


def test_fusion_api_lists_sessions_ordered_by_recent_activity():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-old", "workspace_path": "workspace/old"})
    client.post("/api/v1/sessions", json={"session_id": "sess-new", "workspace_path": "workspace/new"})
    client.post(
        "/api/v1/sessions/sess-old/files",
        json={"name": "input.csv", "path": "uploads/input.csv", "mime_type": "text/csv", "size_bytes": 12},
    )

    response = client.get("/api/v1/sessions")

    assert response.status_code == 200
    sessions = response.json()["sessions"]
    assert [session["id"] for session in sessions] == ["sess-old", "sess-new"]
    assert sessions[0]["workspace_path"] == "workspace/old"
    assert sessions[0]["file_count"] == 1
    assert sessions[0]["artifact_count"] == 0
    assert sessions[0]["message_count"] == 0


def test_fusion_api_streams_runtime_events_and_persists_messages_and_traces(tmp_path):
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": "sess-1", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            assert session_id == "sess-1"
            assert message == "hello"
            assert files == ["workspace/input.csv"]
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="working")
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-1"})
    input_path = tmp_path / "sess-1" / "workspace" / "input.csv"
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_text("feature,value\nx,1\n")
    registered = client.post(
        "/api/v1/sessions/sess-1/files",
        json={
            "name": "input.csv",
            "path": "workspace/input.csv",
            "mime_type": "text/csv",
            "size_bytes": input_path.stat().st_size,
        },
    )
    assert registered.status_code == 200

    response = client.post(
        "/api/v1/sessions/sess-1/messages",
        json={"message": "hello", "files": ["workspace/input.csv"]},
    )

    assert response.status_code == 200
    assert "event: assistant_delta" in response.text
    assert "event: final_answer" in response.text
    assert "event: done" in response.text

    session = client.get("/api/v1/sessions/sess-1").json()
    assert [message["role"] for message in session["messages"]] == ["user", "assistant"]
    assert session["messages"][0]["content"] == "hello"
    assert session["messages"][1]["content"] == "done"

    traces = client.get("/api/v1/sessions/sess-1/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == ["assistant_delta", "final_answer", "done"]


def test_fusion_api_unknown_session_returns_404():
    client = TestClient(create_app())

    response = client.post("/api/v1/sessions/missing/messages", json={"message": "hello"})

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_fusion_api_runtime_error_event_is_persisted_as_trace():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": "sess-1", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(
                type="error",
                session_id=session_id,
                content="Runtime unavailable",
                metadata={"error_code": "runtime_unavailable"},
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    response = client.post("/api/v1/sessions/sess-1/messages", json={"message": "hello"})

    assert response.status_code == 200
    assert "event: error" in response.text
    traces = client.get("/api/v1/sessions/sess-1/traces").json()["traces"]
    failure = next(trace for trace in traces if trace["type"] == "error")
    assert failure["payload"]["metadata"]["error_code"] == "runtime_unavailable"
    assert any(trace["payload"]["metadata"].get("phase") == "cancellation_requested" for trace in traces)
    assert client.app.state.storage.list_runs("sess-1")[0].status == "running"
    assert "event: done" not in response.text


def test_fusion_api_create_session_creates_workspace_directory_for_executor(tmp_path):
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))

    response = client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    assert response.status_code == 200
    assert (tmp_path / "sess-1").is_dir()


def test_fusion_api_stream_emits_runtime_started_trace_before_runtime_events():
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": "sess-1", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-1"})

    response = client.post("/api/v1/sessions/sess-1/messages", json={"message": "hello"})

    assert response.text.index("event: trace") < response.text.index("event: final_answer")
    assert "Runtime request started" in response.text


def test_fusion_api_sets_session_title_from_first_user_message():
    class TitleRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id or "sess-title", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            from omics_assistant.agent.events import AgentEvent

            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    client = TestClient(create_app(runtime_client_factory=lambda: TitleRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-title"})

    client.post("/api/v1/sessions/sess-title/messages", json={"message": "Analyze tumor counts and report top markers"})

    session = client.get("/api/v1/sessions/sess-title").json()
    assert session["title"] == "Analyze tumor counts and report top markers"
    sessions = client.get("/api/v1/sessions").json()["sessions"]
    assert sessions[0]["title"] == "Analyze tumor counts and report top markers"


def test_fusion_api_title_preserves_specific_prompt_content_without_hardcoded_template():
    title = _title_from_message("请直接调用 cBioPortal 公开 API 获取 TCGA-LUAD 驱动基因突变与生存数据。")
    assert "cBioPortal" in title
    assert title != "临床队列 Kaplan-Meier 生存分析"
    assert len(title) <= 36


def test_fusion_api_async_llm_title_generation_deduplicates_and_respects_manual_rename(tmp_path):
    import threading
    import time

    release_manual = threading.Event()
    called_prompts: list[str] = []

    class FakeTitleRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def generate_title(self, message: str):
            called_prompts.append(message)
            if "manual" in message:
                release_manual.wait(timeout=2)
                return "异步不应覆盖的标题"
            return "TCGA-LUAD 驱动基因与生存分析"

        def stream_message(self, session_id, message, **_kwargs):
            yield AgentEvent(type="final_answer", content="ok", session_id=session_id)
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: FakeTitleRuntimeClient(), workspace_root=str(tmp_path))
    client = TestClient(app)

    # First session gets LLM-generated title asynchronously
    client.post("/api/v1/sessions", json={"session_id": "sess-llm-1"})
    client.post("/api/v1/sessions/sess-llm-1/messages", json={"message": "分析 TCGA-LUAD 驱动基因与生存"})
    for _ in range(30):
        if client.get("/api/v1/sessions/sess-llm-1").json()["title"] == "TCGA-LUAD 驱动基因与生存分析":
            break
        time.sleep(0.05)
    assert client.get("/api/v1/sessions/sess-llm-1").json()["title"] == "TCGA-LUAD 驱动基因与生存分析"

    # Second session with identical generated title gets deduplicated with (2)
    client.post("/api/v1/sessions", json={"session_id": "sess-llm-2"})
    client.post("/api/v1/sessions/sess-llm-2/messages", json={"message": "分析 TCGA-LUAD 驱动基因与生存"})
    for _ in range(30):
        if client.get("/api/v1/sessions/sess-llm-2").json()["title"] == "TCGA-LUAD 驱动基因与生存分析 (2)":
            break
        time.sleep(0.05)
    assert client.get("/api/v1/sessions/sess-llm-2").json()["title"] == "TCGA-LUAD 驱动基因与生存分析 (2)"

    # Manual rename while async title is in flight must NOT be overwritten
    client.post("/api/v1/sessions", json={"session_id": "sess-llm-3"})
    client.post("/api/v1/sessions/sess-llm-3/messages", json={"message": "manual rename race check"})
    client.patch("/api/v1/sessions/sess-llm-3", json={"title": "我手动改好的标题"})
    release_manual.set()
    time.sleep(0.15)
    assert client.get("/api/v1/sessions/sess-llm-3").json()["title"] == "我手动改好的标题"


def test_fusion_api_retires_guessed_gene_expression_lookup(tmp_path):
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    app = create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-gene"})
    workspace = tmp_path / "sess-gene"
    # Neither tutorial filenames nor arbitrary matrices grant an API permission to
    # infer experimental roles; shared batches are not paired donor identities.
    for name in ("airway_raw_counts.csv", "study_counts.csv", "measurements.csv"):
        (workspace / name).write_text("gene,S1,S2\nGENE1,1.5,3.2\n")
    for name in ("airway_metadata.csv", "study_metadata.csv", "samples.csv"):
        (workspace / name).write_text("id,condition,batch\nS1,WT,B1\nS2,KO,B1\n")

    response = client.get("/api/v1/sessions/sess-gene/bio/gene-expression?gene=GENE1")
    assert response.status_code == 404
    assert "/api/v1/sessions/{session_id}/bio/gene-expression" not in app.openapi()["paths"]


def test_validation_primers_endpoint(tmp_path):
    class FakeRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-primer", "workspace_path": "workspace/primer"})
    workspace = tmp_path / "workspace/primer"

    missing = client.get("/api/v1/sessions/sess-primer/bio/validation-primers").json()
    assert missing == {"query": "", "status": "NOT_RUN", "source": None, "total": 0, "targets": []}

    (workspace / "validation_primers.json").write_text(
        json.dumps(
            {
                "targets": [
                    {
                        "gene": "GENE1",
                        "refseq_accession": "NM_TEST.1",
                        "forward_primer": {"sequence": "ACGTACGTACGTACGTAC", "length": 18},
                        "reverse_primer": {"sequence": "TGCATGCATGCATGCATG", "length": 18},
                        "amplicon_size": 120,
                        "exon_junction_spanning": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    res_all = client.get("/api/v1/sessions/sess-primer/bio/validation-primers").json()
    assert res_all["status"] == "READY"
    assert res_all["source"] == "validation_primers.json"
    assert [target["gene"] for target in res_all["targets"]] == ["GENE1"]

    res_gene = client.get("/api/v1/sessions/sess-primer/bio/validation-primers?gene=GENE1").json()
    assert res_gene["total"] == 1
    t = res_gene["targets"][0]
    assert t["gene"] == "GENE1"
    assert t["refseq_accession"].startswith("NM_")
    assert t["forward_primer"]["length"] >= 18
    assert t["reverse_primer"]["length"] >= 18
    assert t["amplicon_size"] > 50
    assert t["exon_junction_spanning"] is True
