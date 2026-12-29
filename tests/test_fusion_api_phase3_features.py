"""Offline tests for Phase 3 Fusion API features: example loader, context compaction, and auth isolation."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.context_compaction import RESEARCH_MEMO_HEADER
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord, StoredFile, StoredMessage

EXAMPLES_RNA_SEQ_DIR = Path("examples/rna_seq_mini")


class RecordingRuntimeClient:
    def __init__(self) -> None:
        self.received_histories: list[list[dict[str, str]]] = []

    def create_session(self, *, workspace_path: str | None = None, session_id: str | None = None) -> dict[str, Any]:
        return {"session_id": session_id or "sess-p3", "workspace_path": workspace_path}

    def stream_message(
        self,
        session_id: str,
        message: str,
        *,
        files: list[str] | None = None,
        history: list[dict[str, str]] | None = None,
        run_id: str | None = None,
        task_context: dict[str, Any] | None = None,
        execution_mode: str = "run",
    ):
        del files, run_id, task_context, execution_mode
        self.received_histories.append(list(history or []))
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"Reply to: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


@pytest.mark.parametrize("operation", ["compact", "messages"])
def test_concurrent_completed_turn_survives_stale_session_snapshot(tmp_path, monkeypatch, operation):
    app = create_app(
        storage_path=str(tmp_path / "race.sqlite3"),
        workspace_root=str(tmp_path),
        runtime_client_factory=RecordingRuntimeClient,
    )
    storage = app.state.storage
    client = TestClient(app)
    base = "/api/v1/sessions/race"
    assert client.post("/api/v1/sessions", json={"session_id": "race"}).is_success
    for text in ("first", "second"):
        assert client.post(f"{base}/messages", json={"message": text}).is_success
    method = "replace_messages_for_user" if operation == "compact" else "latest_input_context"
    write = getattr(storage, method)

    def concurrent_turn(*args, **kwargs):
        # The other request finished between the read and the write transaction.
        monkeypatch.setattr(storage, method, write)
        assert client.post(f"{base}/messages", json={"message": "newest"}).is_success
        assert client.put(f"{base}/messages/5/feedback", json={"rating": "up"}).is_success
        return write(*args, **kwargs)

    monkeypatch.setattr(storage, method, concurrent_turn)
    payload = {"keep_recent_messages": 2} if operation == "compact" else {"message": "stale"}
    response = client.post(f"{base}/{operation}", json=payload)
    assert response.status_code == 409
    projection = client.get(f"{base}/projection").json()
    assert [m["content"] for m in projection["messages"] if m["role"] == "user"] == ["first", "second", "newest"]
    assert projection["feedback"]["5"]["rating"] == "up"
    assert len(projection["runs"]) == 3


def _storage_path(backend: str, tmp_path: Path) -> str | None:
    if backend == "sqlite":
        return str(tmp_path / "fusion-p3.sqlite3")
    return None


def _login(monkeypatch: pytest.MonkeyPatch, client: TestClient, *, username: str, user_id: str) -> str:
    monkeypatch.setenv("BIOMNI_LOCAL_USERNAME", username)
    monkeypatch.setenv("BIOMNI_LOCAL_EMAIL", f"{username}@example.org")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "correct horse battery staple")
    monkeypatch.setenv("BIOMNI_LOCAL_USER_ID", user_id)
    csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "correct horse battery staple"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return csrf


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_load_example_copies_real_rna_seq_mini_files_and_is_idempotent(tmp_path: Path, backend: str) -> None:
    workspace_root = tmp_path / "workspace"
    app = create_app(
        storage_path=_storage_path(backend, tmp_path),
        workspace_root=str(workspace_root),
        runtime_client_factory=lambda: RecordingRuntimeClient(),
    )
    client = TestClient(app)
    created = client.post("/api/v1/sessions", json={"session_id": "sess-ex-1"})
    assert created.status_code == 200
    session_workspace = workspace_root / created.json()["workspace_path"]

    # First call with default body (empty JSON) loads rna_seq_mini
    first = client.post("/api/v1/sessions/sess-ex-1/load-example", json={})
    assert first.status_code == 200, first.text
    payload = first.json()
    assert payload["example_id"] == "rna_seq_mini"
    assert [item["name"] for item in payload["files"]] == ["counts.csv", "metadata.csv"]
    assert [item["path"] for item in payload["files"]] == ["uploads/counts.csv", "uploads/metadata.csv"]
    assert "counts.csv" in payload["suggested_prompt"]
    assert "metadata.csv" in payload["suggested_prompt"]
    assert "de_results.csv" in payload["suggested_prompt"]

    expected_counts = (EXAMPLES_RNA_SEQ_DIR / "counts.csv").read_bytes()
    expected_meta = (EXAMPLES_RNA_SEQ_DIR / "metadata.csv").read_bytes()
    assert (session_workspace / "uploads/counts.csv").read_bytes() == expected_counts
    assert (session_workspace / "uploads/metadata.csv").read_bytes() == expected_meta
    assert payload["files"][0]["size_bytes"] == len(expected_counts)
    assert payload["files"][0]["sha256"] == hashlib.sha256(expected_counts).hexdigest()
    assert payload["files"][1]["size_bytes"] == len(expected_meta)
    assert payload["files"][1]["sha256"] == hashlib.sha256(expected_meta).hexdigest()

    # Second call is overwrite-safe and idempotent (no duplicate registrations)
    second = client.post("/api/v1/sessions/sess-ex-1/load-example", json={"example_id": "rna_seq_mini"})
    assert second.status_code == 200
    listed = client.get("/api/v1/sessions/sess-ex-1/files").json()["files"]
    assert len(listed) == 2
    assert [item["id"] for item in second.json()["files"]] == [item["id"] for item in payload["files"]]

    # Unknown example_id returns 404
    unknown = client.post("/api/v1/sessions/sess-ex-1/load-example", json={"example_id": "nonexistent_dataset"})
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == "Example dataset not found"

    # Unknown session returns 404
    missing_sess = client.post("/api/v1/sessions/sess-missing/load-example", json={})
    assert missing_sess.status_code == 404


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_compact_summarizes_older_turns_and_preserves_workspace_and_artifacts(tmp_path: Path, backend: str) -> None:
    workspace_root = tmp_path / "workspace"
    runtime = RecordingRuntimeClient()
    app = create_app(
        storage_path=_storage_path(backend, tmp_path),
        workspace_root=str(workspace_root),
        runtime_client_factory=lambda: runtime,
    )
    storage = app.state.storage
    client = TestClient(app)
    created = client.post("/api/v1/sessions", json={"session_id": "sess-compact"})
    assert created.status_code == 200
    session_workspace = workspace_root / created.json()["workspace_path"]

    # Load example input files
    loaded = client.post("/api/v1/sessions/sess-compact/load-example")
    assert loaded.status_code == 200

    # Create a real artifact file + SHA-256 ledger entry + completed run
    artifact_file = session_workspace / "de_results.csv"
    artifact_bytes = b"gene,log2FoldChange,padj\nISG15,3.12,1.2e-8\nCOL1A1,-2.05,4.1e-6\n"
    artifact_file.write_bytes(artifact_bytes)
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    storage.add_file(
        "sess-compact",
        StoredFile(
            id="art-de-1",
            name="de_results.csv",
            path="de_results.csv",
            mime_type="text/csv",
            size_bytes=len(artifact_bytes),
            sha256=artifact_sha,
        ),
        kind="artifact",
    )
    storage.create_run(RunRecord(id="run-hist-1", session_id="sess-compact", status="running"))
    storage.complete_run("sess-compact", "run-hist-1", status="completed")

    # Populate 8 messages (4 turns) with verbose earlier turns
    long_filler = "Additional diagnostic notes on dispersion estimation and quality control. " * 25
    turns = [
        ("user", "Run DESeq2 differential expression on uploads/counts.csv and uploads/metadata.csv."),
        (
            "assistant",
            f"Completed DESeq2 analysis accounting for batch. ISG15 and MX1 were significantly upregulated (padj < 0.01, log2FC > 2.5). {long_filler}",
        ),
        ("user", "Check batch confounding and run PCA on normalized counts."),
        (
            "assistant",
            f"PCA confirmed condition explains 78% variance while batch B1/B2/B3 is balanced with no confounding. Results written to de_results.csv. {long_filler}",
        ),
        ("user", "Now filter downregulated fibrotic markers with padj < 0.05."),
        ("assistant", "Found COL1A1, FN1, ACTA2, and TGFB1 significantly downregulated."),
        ("user", "Generate volcano plot at 300 DPI."),
        ("assistant", "Generated volcano plot highlighting top interferon and fibrotic genes."),
    ]
    for role, content in turns:
        storage.add_message("sess-compact", StoredMessage(role=role, content=content))

    res = client.post("/api/v1/sessions/sess-compact/compact", json={"keep_recent_messages": 4})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["compacted"] is True
    assert body["compacted_message_count"] == 4
    assert body["remaining_message_count"] == 5
    assert body["estimated_tokens_before"] > body["estimated_tokens_after"] > 0
    assert body["summary"].startswith(RESEARCH_MEMO_HEADER)
    assert "uploads/counts.csv" in body["summary"]
    assert "DESeq2" in body["summary"]
    assert "de_results.csv" in body["summary"]
    assert artifact_sha[:12] in body["summary"]

    # Verify stored session state: memo + last 4 messages intact
    projection = client.get("/api/v1/sessions/sess-compact/projection").json()
    messages = projection["messages"]
    assert len(messages) == 5
    assert messages[0]["role"] == "assistant"
    assert messages[0]["content"] == body["summary"]
    assert [(m["role"], m["content"]) for m in messages[1:]] == turns[-4:]

    # Verify workspace physical files, uploaded inputs, runs, and SHA-256 artifacts are 100% untouched
    assert (session_workspace / "uploads/counts.csv").is_file()
    assert (session_workspace / "uploads/metadata.csv").is_file()
    assert artifact_file.read_bytes() == artifact_bytes
    assert len(projection["files"]) == 2
    assert len(projection["artifacts"]) == 1
    assert projection["artifacts"][0]["sha256"] == artifact_sha
    assert [r["id"] for r in projection["runs"]] == ["run-hist-1"]

    # Verify context_compacted trace was recorded
    traces = client.get("/api/v1/sessions/sess-compact/traces").json()["traces"]
    assert any(t["type"] == "context_compacted" for t in traces)

    # Re-compacting immediately with same keep_recent_messages is a clean idempotent no-op
    again = client.post("/api/v1/sessions/sess-compact/compact", json={"keep_recent_messages": 4})
    assert again.status_code == 200
    assert again.json()["compacted"] is False
    assert again.json()["compacted_message_count"] == 0
    assert again.json()["remaining_message_count"] == 5

    # Subsequent message run receives the compacted history (5 messages, not 8)
    chat = client.post("/api/v1/sessions/sess-compact/messages", json={"message": "Summarize key takeaways."})
    assert chat.status_code == 200
    assert len(runtime.received_histories) == 1
    assert len(runtime.received_histories[0]) == 5
    assert runtime.received_histories[0][0]["content"].startswith(RESEARCH_MEMO_HEADER)


@pytest.mark.parametrize("active_status", ["running", "awaiting_approval"])
def test_compact_rejects_active_run_with_409_and_handles_short_sessions(tmp_path: Path, active_status: str) -> None:
    app = create_app(
        storage_path=str(tmp_path / "fusion-active.sqlite3"),
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=lambda: RecordingRuntimeClient(),
    )
    storage = app.state.storage
    client = TestClient(app)
    assert client.post("/api/v1/sessions", json={"session_id": "sess-short"}).status_code == 200

    # Short session (2 messages <= default keep_recent_messages=4) returns compacted=False
    storage.add_message("sess-short", StoredMessage(role="user", content="Hello"))
    storage.add_message("sess-short", StoredMessage(role="assistant", content="Hi there"))
    short = client.post("/api/v1/sessions/sess-short/compact")
    assert short.status_code == 200
    assert short.json()["compacted"] is False
    assert short.json()["summary"] == ""
    assert short.json()["compacted_message_count"] == 0
    assert short.json()["remaining_message_count"] == 2
    assert short.json()["estimated_tokens_before"] == short.json()["estimated_tokens_after"]

    # Active run blocks compaction with 409 Conflict
    storage.create_run(RunRecord(id="run-active-1", session_id="sess-short", status="running"))
    if active_status == "awaiting_approval":
        storage.update_run_status("sess-short", "run-active-1", status="awaiting_approval")
    blocked = client.post("/api/v1/sessions/sess-short/compact", json={"keep_recent_messages": 0})
    assert blocked.status_code == 409
    assert "active run" in blocked.json()["detail"].lower()


def test_load_example_and_compact_enforce_auth_csrf_and_owner_isolation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    app = create_app(
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=lambda: RecordingRuntimeClient(),
    )
    storage = app.state.storage

    anon = TestClient(app)
    assert anon.post("/api/v1/sessions/sess-owner/load-example", json={}).status_code == 401
    assert anon.post("/api/v1/sessions/sess-owner/compact", json={}).status_code == 401

    alice = TestClient(app)
    alice_csrf = _login(monkeypatch, alice, username="alice", user_id="user-alice")
    created = alice.post(
        "/api/v1/sessions",
        json={"session_id": "sess-owner"},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert created.status_code == 200

    # Missing CSRF rejected with 403
    assert alice.post("/api/v1/sessions/sess-owner/load-example", json={}).status_code == 403
    assert alice.post("/api/v1/sessions/sess-owner/compact", json={}).status_code == 403

    # Owner succeeds with CSRF
    for idx in range(6):
        storage.add_message(
            "sess-owner", StoredMessage(role="user" if idx % 2 == 0 else "assistant", content=f"Turn {idx}")
        )
    assert (
        alice.post(
            "/api/v1/sessions/sess-owner/load-example",
            json={"example_id": "rna_seq_mini"},
            headers={"X-CSRF-Token": alice_csrf},
        ).status_code
        == 200
    )

    # Cross-user Bob gets 404 on both endpoints and cannot mutate Alice's session
    bob = TestClient(app)
    bob_csrf = _login(monkeypatch, bob, username="bob", user_id="user-bob")
    assert (
        bob.post(
            "/api/v1/sessions/sess-owner/load-example",
            json={"example_id": "rna_seq_mini"},
            headers={"X-CSRF-Token": bob_csrf},
        ).status_code
        == 404
    )
    assert (
        bob.post(
            "/api/v1/sessions/sess-owner/compact",
            json={"keep_recent_messages": 2},
            headers={"X-CSRF-Token": bob_csrf},
        ).status_code
        == 404
    )

    # Alice's messages remain untouched (still 6) until Alice compacts
    assert len(alice.get("/api/v1/sessions/sess-owner").json()["messages"]) == 6
    compacted = alice.post(
        "/api/v1/sessions/sess-owner/compact",
        json={"keep_recent_messages": 2},
        headers={"X-CSRF-Token": alice_csrf},
    )
    assert compacted.status_code == 200
    assert compacted.json()["compacted"] is True
    assert compacted.json()["remaining_message_count"] == 3


def test_templates_crud_and_builtin_delete_guard_in_memory_storage(tmp_path: Path) -> None:
    app = create_app(
        workspace_root=str(tmp_path / "workspace"),
        runtime_client_factory=lambda: RecordingRuntimeClient(),
    )
    storage = app.state.storage
    storage.save_template(
        template_id="tpl-builtin-1",
        owner_user_id="user-local-dev",
        title="Built-in RNA-seq",
        description="Built-in workflow",
        prompt="Run DESeq2 on counts.csv and metadata.csv",
        category="RNA-seq",
        is_builtin=True,
    )
    client = TestClient(app)

    # Built-in template cannot be deleted
    assert client.delete("/api/v1/templates/tpl-builtin-1").status_code == 404

    # Custom template create -> list -> delete round-trip
    created = client.post(
        "/api/v1/templates",
        json={"title": "Custom QC", "description": "QC check", "prompt": "Run QC on uploads/", "category": "QC"},
    )
    assert created.status_code == 201
    tpl_id = created.json()["id"]
    listed = client.get("/api/v1/templates").json()["templates"]
    assert {t["id"] for t in listed} >= {"tpl-builtin-1", tpl_id}
    assert client.delete(f"/api/v1/templates/{tpl_id}").status_code == 204
    assert client.delete(f"/api/v1/templates/{tpl_id}").status_code == 404
