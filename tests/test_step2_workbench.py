"""Comprehensive offline tests for Step 2 workbench APIs, storage parity, governance guards, and A1 injection."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

import pytest
from biomni.agent.events import AgentEvent
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from fastapi.testclient import TestClient
from services.fusion_api.app.db.base import FUSION_SCHEMA_VERSION
from services.fusion_api.app.db.migrations import migrate_database_file
from services.fusion_api.app.db.schema import apply_schema_v3, apply_schema_v4, apply_schema_v5, create_schema_v2
from services.fusion_api.app.db.sqlite_storage import SQLiteFusionStorage
from services.fusion_api.app.main import create_app
from services.fusion_api.app.main_models import RunRecord, StoredFile, StoredMessage

if TYPE_CHECKING:
    from pathlib import Path


class CaptureRuntimeClient:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-step2", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None, history=None, task_context=None, execution_mode="run"):
        self.calls.append(
            {
                "session_id": session_id,
                "message": message,
                "files": files,
                "task_context": task_context,
                "execution_mode": execution_mode,
            }
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"Processed: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _make_app(kind: str, tmp_path: Path, runtime_factory=CaptureRuntimeClient):
    if kind == "memory":
        app = create_app(workspace_root=str(tmp_path / "ws"), runtime_client_factory=runtime_factory)
    else:
        app = create_app(
            storage_path=str(tmp_path / "fusion.sqlite3"),
            workspace_root=str(tmp_path / "ws"),
            runtime_client_factory=runtime_factory,
        )
    return app, app.state.storage


def _auth_csrf(client: TestClient) -> str:
    resp = client.get("/api/v1/auth/csrf")
    assert resp.status_code == 200
    return resp.json()["csrf_token"]


def _register_user(client: TestClient, username: str, password: str, display_name: str):
    token = _auth_csrf(client)
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": password, "display_name": display_name},
        headers={"X-CSRF-Token": token},
    )
    assert resp.status_code == 200
    return token, resp.json()["user"]


def test_v4_to_v5_migration_is_idempotent_and_preserves_existing_data(tmp_path: Path):
    db_path = tmp_path / "v4.sqlite3"
    conn = sqlite3.connect(str(db_path))
    create_schema_v2(conn)
    apply_schema_v3(conn)
    apply_schema_v4(conn)
    conn.execute(
        "INSERT INTO sessions(id, project_id, owner_user_id, workspace_path, title, created_at, updated_at) "
        "VALUES ('sess-v4', 'biomni-general-biology', 'user-local-dev', 'sess-v4', 'Legacy v4', '2026-01-01', '2026-01-01')"
    )
    conn.execute("PRAGMA user_version = 4")
    conn.commit()
    conn.close()

    res = migrate_database_file(db_path)
    assert res["version"] == FUSION_SCHEMA_VERSION == 6
    assert res["applied"] == ["v5_step2_workbench_features", "v6_run_durability_heartbeat_and_checkpoints"]

    with sqlite3.connect(str(db_path)) as check:
        apply_schema_v5(check)
        tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {
            "session_notes",
            "message_feedback",
            "project_files",
            "user_preferences",
            "custom_instructions",
            "user_skills",
            "user_skill_overrides",
        } <= tables
        session_cols = {row[1] for row in check.execute("PRAGMA table_info(sessions)").fetchall()}
        assert {"parent_session_id", "forked_from_message_index"} <= session_cols
        title = check.execute("SELECT title FROM sessions WHERE id = 'sess-v4'").fetchone()[0]
        assert title == "Legacy v4"


def test_local_register_does_not_synthesize_biomni_local_email(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "AdminPass123!")
    app = create_app(
        storage_path=str(tmp_path / "auth.sqlite3"),
        workspace_root=str(tmp_path / "ws"),
        runtime_client_factory=CaptureRuntimeClient,
    )
    client = TestClient(app)

    _, user = _register_user(client, "alice_bio", "StrongPass1!", "Alice")
    assert user["email"] is None
    me = client.get("/api/v1/auth/me").json()["user"]
    assert me["email"] is None
    assert "@biomni.local" not in str(me)

    # Second local registration with email=None must succeed (NULL uniqueness)
    client.cookies.clear()
    _, bob = _register_user(client, "bob_bio", "StrongPass2!", "Bob")
    assert bob["email"] is None


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_notes_fork_duplicate_feedback_and_follow_ups(tmp_path: Path, storage_kind: str):
    runtime = CaptureRuntimeClient()
    app, storage = _make_app(storage_kind, tmp_path, lambda: runtime)
    client = TestClient(app)

    created = client.post("/api/v1/sessions", json={"session_id": "sess-main"}).json()
    assert created["parent_session_id"] is None

    # Upload an input file & send a message
    up = client.post(
        "/api/v1/sessions/sess-main/files/upload?filename=counts.csv",
        content=b"gene,s1,s2\nTP53,10,50\n",
        headers={"Content-Type": "text/csv"},
    )
    assert up.status_code == 201
    resp = client.post("/api/v1/sessions/sess-main/messages", json={"message": "Analyze counts"})
    assert resp.status_code == 200

    # Notes GET/PUT
    assert client.get("/api/v1/sessions/sess-main/notes").json()["content"] == ""
    note = client.put("/api/v1/sessions/sess-main/notes", json={"content": "Batch covariate noted."}).json()
    assert note["content"] == "Batch covariate noted."
    assert client.get("/api/v1/sessions/sess-main/projection").json()["notes"]["content"] == "Batch covariate noted."

    # Feedback upsert & clear
    fb = client.put(
        "/api/v1/sessions/sess-main/messages/1/feedback",
        json={"rating": "down", "comment": "Need DESeq2 diagnostics"},
    )
    assert fb.status_code == 200
    assert fb.json()["rating"] == "down"
    proj = client.get("/api/v1/sessions/sess-main/projection").json()
    assert proj["feedback"]["1"]["comment"] == "Need DESeq2 diagnostics"
    assert client.delete("/api/v1/sessions/sess-main/messages/1/feedback").status_code == 204
    assert client.get("/api/v1/sessions/sess-main/projection").json()["feedback"] == {}

    # Follow-ups derived from real uploaded counts file (no static filler)
    fups = client.get("/api/v1/sessions/sess-main/follow-ups?lang=en").json()["follow_ups"]
    assert any(item["id"] == "differential-analysis" for item in fups)

    # Add an artifact and a fake signoff to confirm fork/duplicate NEVER copy signoff
    ws_dir = tmp_path / "ws" / "sess-main"
    art_path = ws_dir / "results" / "de_results.csv"
    art_path.parent.mkdir(parents=True, exist_ok=True)
    art_path.write_text("gene,padj\nTP53,0.001\n", encoding="utf-8")
    storage.add_file(
        "sess-main",
        StoredFile(
            id="art-1", name="de_results.csv", path="results/de_results.csv", mime_type="text/csv", size_bytes=20
        ),
        kind="artifact",
    )
    storage.save_signoff("sess-main", {"signoff_id": "sig-1", "signer_name": "PI", "decision": "APPROVED"})

    # Fork at message 0 (user message only): does not copy artifacts, notes, or signoff
    forked = client.post("/api/v1/sessions/sess-main/fork", json={"message_index": 0}).json()
    assert forked["parent_session_id"] == "sess-main"
    assert forked["forked_from_message_index"] == 0
    assert len(forked["messages"]) == 1
    assert len(client.get(f"/api/v1/sessions/{forked['id']}/files").json()["files"]) == 1
    assert client.get(f"/api/v1/sessions/{forked['id']}/artifacts").json()["artifacts"] == []
    assert client.get(f"/api/v1/sessions/{forked['id']}/notes").json()["content"] == ""
    assert storage.get_signoff(forked["id"]) is None

    # Duplicate copies full messages, files, artifacts, and notes, but NOT signoff
    dup = client.post("/api/v1/sessions/sess-main/duplicate").json()
    assert dup["parent_session_id"] == "sess-main"
    assert len(dup["messages"]) == 2
    assert len(client.get(f"/api/v1/sessions/{dup['id']}/artifacts").json()["artifacts"]) == 1
    assert client.get(f"/api/v1/sessions/{dup['id']}/notes").json()["content"] == "Batch covariate noted."
    assert storage.get_signoff(dup["id"]) is None

    # Compact clears message feedback (indices shift)
    storage.add_message("sess-main", StoredMessage(role="user", content="m2"))
    storage.add_message("sess-main", StoredMessage(role="assistant", content="m3"))
    storage.add_message("sess-main", StoredMessage(role="user", content="m4"))
    storage.add_message("sess-main", StoredMessage(role="assistant", content="m5"))
    assert client.put("/api/v1/sessions/sess-main/messages/1/feedback", json={"rating": "up"}).status_code == 200
    comp = client.post("/api/v1/sessions/sess-main/compact", json={"keep_recent_messages": 2})
    assert comp.status_code == 200 and comp.json()["compacted"] is True
    assert client.get("/api/v1/sessions/sess-main/projection").json()["feedback"] == {}


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_project_shared_drive_and_artifact_delete_signoff_protection(tmp_path: Path, storage_kind: str):
    app, storage = _make_app(storage_kind, tmp_path)
    client = TestClient(app)

    proj = client.post("/api/v1/projects", json={"title": "Drive Project"}).json()
    pid = proj["id"]
    sess = client.post("/api/v1/sessions", json={"session_id": "sess-drive", "project_id": pid}).json()
    assert sess["project_id"] == pid

    # Upload directly to project shared drive
    direct = client.post(
        f"/api/v1/projects/{pid}/files/upload?filename=shared_meta.csv&category=uploads",
        content=b"sample,group\ns1,ctrl\n",
        headers={"Content-Type": "text/csv"},
    )
    assert direct.status_code == 201
    pfile_id = direct.json()["id"]
    assert client.get(f"/api/v1/projects/{pid}/files/{pfile_id}/preview").status_code == 200
    assert b"sample,group" in client.get(f"/api/v1/projects/{pid}/files/{pfile_id}/content").content

    # Reject path traversal filename
    bad = client.post(f"/api/v1/projects/{pid}/files/upload?filename=../evil.csv", content=b"bad")
    assert bad.status_code == 400

    # Import project file into session uploads
    imp = client.post(
        "/api/v1/sessions/sess-drive/files/import-from-project",
        json={"project_file_id": pfile_id},
    )
    assert imp.status_code == 201
    assert imp.json()["name"] == "shared_meta.csv"

    # Create unsigned artifact -> save to project -> delete succeeds
    art_file = tmp_path / "ws" / "sess-drive" / "results" / "volcano.png"
    art_file.parent.mkdir(parents=True, exist_ok=True)
    art_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    storage.add_file(
        "sess-drive",
        StoredFile(id="art-u", name="volcano.png", path="results/volcano.png", mime_type="image/png", size_bytes=8),
        kind="artifact",
    )
    saved = client.post(
        f"/api/v1/projects/{pid}/files/save-from-session",
        json={"session_id": "sess-drive", "item_id": "art-u", "source_kind": "artifact", "category": "results"},
    )
    assert saved.status_code == 201
    assert len(client.get(f"/api/v1/projects/{pid}/files?category=results").json()["files"]) == 1

    # Unsigned artifact deletes cleanly
    assert client.delete("/api/v1/sessions/sess-drive/artifacts/art-u").status_code == 204
    assert not art_file.exists()

    # Signed artifact MUST be protected with 409 Conflict
    art_file2 = tmp_path / "ws" / "sess-drive" / "results" / "deg_signed.csv"
    art_file2.write_text("gene,log2fc\nTP53,2.5\n", encoding="utf-8")
    storage.add_file(
        "sess-drive",
        StoredFile(
            id="art-s",
            name="deg_signed.csv",
            path="results/deg_signed.csv",
            mime_type="text/csv",
            size_bytes=22,
            sha256="abc123",
        ),
        kind="artifact",
    )
    storage.create_run(
        RunRecord(
            id="run-signed",
            session_id="sess-drive",
            status="completed",
            metadata={
                "signoff": {"signoff_id": "sig-1", "session_id": "sess-drive", "run_id": "run-signed"},
                "governance": {"report": {"markdown_content": "deg_signed.csv"}},
            },
        )
    )
    blocked = client.delete("/api/v1/sessions/sess-drive/artifacts/art-s")
    assert blocked.status_code == 409
    assert "ScientistSignoff" in blocked.json()["detail"]
    assert art_file2.exists()

    # Delete project file
    assert client.delete(f"/api/v1/projects/{pid}/files/{pfile_id}").status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/files/{pfile_id}/content").status_code == 404


def test_cross_user_isolation_and_global_search_escaping(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "AdminPass123!")
    app = create_app(
        storage_path=str(tmp_path / "iso.sqlite3"),
        workspace_root=str(tmp_path / "ws"),
        runtime_client_factory=CaptureRuntimeClient,
    )

    c1 = TestClient(app)
    c2 = TestClient(app)
    t1, _ = _register_user(c1, "alice_iso", "StrongPass1!", "Alice")
    t2, _ = _register_user(c2, "bob_iso", "StrongPass2!", "Bob")

    h1 = {"X-CSRF-Token": t1}
    h2 = {"X-CSRF-Token": t2}

    p1 = c1.post("/api/v1/projects", json={"title": "Alice Onco 100%"}, headers=h1).json()["id"]
    s1 = c1.post("/api/v1/sessions", json={"session_id": "sess-alice", "project_id": p1}, headers=h1).json()["id"]
    c1.put(f"/api/v1/sessions/{s1}/notes", json={"content": "BRCA1_secret_marker"}, headers=h1)
    inst1 = c1.post("/api/v1/instructions", json={"title": "Style", "content": "Use DESeq2"}, headers=h1).json()[
        "instruction"
    ]["id"]
    skill1 = c1.post("/api/v1/skills", json={"name": "Alice Skill", "content": "# Alice\nSecret"}, headers=h1).json()[
        "skill"
    ]["id"]

    # Bob cannot access Alice's note, fork, instruction, skill, project files, or memories
    assert c2.get(f"/api/v1/sessions/{s1}/notes").status_code == 404
    assert c2.post(f"/api/v1/sessions/{s1}/fork", json={"message_index": 0}, headers=h2).status_code == 404
    assert c2.patch(f"/api/v1/instructions/{inst1}", json={"title": "Hijack"}, headers=h2).status_code == 404
    assert c2.delete(f"/api/v1/skills/{skill1}", headers=h2).status_code == 404
    assert c2.get(f"/api/v1/projects/{p1}/memories").status_code == 404

    # Search escapes % and _ wildcards and enforces owner scope
    hits_alice = c1.get("/api/v1/search?q=100%25&scope=project").json()["results"]
    assert len(hits_alice) == 1
    assert hits_alice[0]["id"] == p1
    assert [r["id"] for r in c1.get("/api/v1/search?q=%25").json()["results"]] == [p1]
    assert c1.get("/api/v1/search?q=%25%25").json()["results"] == []
    assert c1.get("/api/v1/search?q=__").json()["results"] == []
    assert c1.get("/api/v1/search?q=BRCA1_secret_marker&scope=task").json()["results"][0]["id"] == s1
    assert c2.get("/api/v1/search?q=BRCA1_secret_marker").json()["results"] == []
    assert c2.get("/api/v1/search?q=Alice").json()["results"] == []


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_preferences_instructions_skills_crud_and_runtime_injection(tmp_path: Path, storage_kind: str):
    runtime = CaptureRuntimeClient()
    app, storage = _make_app(storage_kind, tmp_path, lambda: runtime)
    client = TestClient(app)

    # Preferences
    assert client.get("/api/v1/preferences").json()["preferences"]["preferred_language"] == "auto"
    updated = client.put(
        "/api/v1/preferences",
        json={"preferred_language": "r", "plot_format": "svg", "theme_mode": "slate", "color_scheme": "dark"},
    ).json()["preferences"]
    assert updated["preferred_language"] == "r"
    assert updated["plot_format"] == "svg"

    # Instructions CRUD
    inst = client.post("/api/v1/instructions", json={"title": "Citation", "content": "Always cite FDR method"}).json()[
        "instruction"
    ]
    assert (
        client.patch(f"/api/v1/instructions/{inst['id']}", json={"enabled": True, "title": "FDR Rule"}).status_code
        == 200
    )
    inst_disabled = client.post(
        "/api/v1/instructions", json={"title": "Ignored", "content": "Do not inject", "enabled": False}
    ).json()["instruction"]

    # Skills CRUD & built-in toggle
    catalog = client.get("/api/v1/skills").json()
    builtin_id = catalog["builtin_skills"][0]["id"]
    assert client.get(f"/api/v1/skills/builtin/{builtin_id}").status_code == 200
    assert client.patch(f"/api/v1/skills/builtin/{builtin_id}", json={"enabled": False}).status_code == 200
    assert client.patch("/api/v1/skills/builtin/nonexistent-skill", json={"enabled": False}).status_code == 404

    skill = client.post(
        "/api/v1/skills",
        json={"name": "Custom QC Skill", "description": "QC steps", "content": "# Custom QC\nRun FastQC first."},
    ).json()["skill"]
    assert skill["slug"] == "custom-qc-skill"
    assert client.post("/api/v1/skills", json={"name": "Custom QC Skill", "content": "# Dup"}).status_code == 409
    assert (
        client.patch(f"/api/v1/skills/{skill['id']}", json={"description": "Updated QC"}).json()["skill"]["description"]
        == "Updated QC"
    )

    # Send message with selected_skills -> verify task_context carries prefs, enabled instructions, and skills
    client.post("/api/v1/sessions", json={"session_id": "sess-ctx"})
    client.post(
        "/api/v1/sessions/sess-ctx/messages",
        json={"message": "Check data", "selected_skills": [f"custom:{skill['slug']}", builtin_id]},
    )
    tc = runtime.calls[-1]["task_context"]
    assert tc["user_preferences"] == {"preferred_language": "r", "plot_format": "svg"}
    assert tc["custom_instructions"] == [{"title": "FDR Rule", "content": "Always cite FDR method"}]
    assert builtin_id in tc["disabled_builtin_skill_ids"]
    assert tc["selected_skill_ids"] == [f"custom:{skill['slug']}"]  # disabled built-in stripped out!
    assert tc["custom_skills"][0]["content"] == "# Custom QC\nRun FastQC first."

    # Verify runtime_started event did NOT bloat custom_skills content into SQLite
    events = client.get("/api/v1/sessions/sess-ctx/events").json()["events"]
    for ev in events:
        assert "Run FastQC first." not in str(ev.get("metadata") or "")

    # Verify BiomniRuntimeAdapter injects prefs + filters loader non-destructively
    class FakeLoader:
        def __init__(self):
            self.documents = {
                builtin_id: {"id": builtin_id, "name": "Builtin", "description": "", "content": "builtin body"},
                "keep_me": {"id": "keep_me", "name": "Keep", "description": "", "content": "keep body"},
            }

    class FakeA1:
        def __init__(self):
            self.know_how_loader = FakeLoader()
            self.seen_prompt = ""
            self.seen_docs: dict[str, dict] = {}

        def go_stream(self, prompt):
            self.seen_prompt = prompt
            self.seen_docs = dict(self.know_how_loader.documents)
            yield "ok"

    fake_a1 = FakeA1()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: fake_a1, session_id="sess-ctx")
    list(adapter.stream_message("Run QC", task_context=tc))
    assert "Preferred analysis language (when scientifically appropriate): R" in fake_a1.seen_prompt
    assert "Preferred figure output format: SVG" in fake_a1.seen_prompt
    assert "FDR Rule: Always cite FDR method" in fake_a1.seen_prompt
    assert f"custom:{skill['slug']}" in fake_a1.seen_docs
    assert builtin_id not in fake_a1.seen_docs
    assert "keep_me" not in fake_a1.seen_docs  # filtered by selected_skill_ids
    # Original loader restored after run!
    assert set(fake_a1.know_how_loader.documents.keys()) == {builtin_id, "keep_me"}

    # Clean up CRUD deletes
    assert client.delete(f"/api/v1/instructions/{inst_disabled['id']}").status_code == 204
    assert client.delete(f"/api/v1/skills/{skill['id']}").status_code == 204


def test_project_memories_list_route(tmp_path: Path):
    app = create_app(
        storage_path=str(tmp_path / "mem.sqlite3"),
        workspace_root=str(tmp_path / "ws"),
        runtime_client_factory=CaptureRuntimeClient,
    )
    client = TestClient(app)

    pid = client.post("/api/v1/projects", json={"title": "Mem Proj"}).json()["id"]
    created = client.post(
        f"/api/v1/projects/{pid}/memories",
        json={"statement": "Always check batch effect by PCA.", "memory_type": "procedural"},
    )
    assert created.status_code == 200
    mem_id = created.json()["memory"]["memory_id"]
    listing = client.get(f"/api/v1/projects/{pid}/memories").json()["memories"]
    assert any(m["memory_id"] == mem_id for m in listing)
    approved = client.post(f"/api/v1/memories/{mem_id}/approve", json={"generalizable": True})
    assert approved.status_code == 200
    assert approved.json()["memory"]["generalizable"] is True


def test_runtime_adapter_non_retriever_skill_filtering_and_content_injection():
    """Disabled built-ins must be removed from non-retriever system prompts and custom skills injected."""
    from biomni.agent.prompt_resources import build_priority_custom_resources_section

    class FakeLoader:
        def __init__(self):
            self.documents = {
                "builtin_off": {
                    "id": "builtin_off",
                    "name": "Disabled Builtin",
                    "description": "off",
                    "content": "FORBIDDEN_BUILTIN_PROTOCOL",
                    "content_without_metadata": "FORBIDDEN_BUILTIN_PROTOCOL",
                    "metadata": {},
                },
                "builtin_keep": {
                    "id": "builtin_keep",
                    "name": "Kept Builtin",
                    "description": "keep",
                    "content": "KEPT_BUILTIN_PROTOCOL",
                    "content_without_metadata": "KEPT_BUILTIN_PROTOCOL",
                    "metadata": {},
                },
            }

    base_section = build_priority_custom_resources_section(
        [
            "📚 Disabled Builtin:\nFORBIDDEN_BUILTIN_PROTOCOL",
            "📚 Kept Builtin:\nKEPT_BUILTIN_PROTOCOL",
        ],
        [],
        [],
        [],
    )

    class NonRetrieverA1:
        def __init__(self):
            self.use_tool_retriever = False
            self.know_how_loader = FakeLoader()
            self.system_prompt = f"BASE HEADER\n{base_section}\nBASE FOOTER"
            self.seen_prompt = ""
            self.seen_system_prompt = ""

        def go_stream(self, prompt):
            self.seen_prompt = prompt
            self.seen_system_prompt = self.system_prompt
            yield "ok"

    a1 = NonRetrieverA1()
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: a1, session_id="sess-nr")
    list(
        adapter.stream_message(
            "Run QC",
            task_context={
                "disabled_builtin_skill_ids": ["builtin_off"],
                "custom_skills": [
                    {
                        "id": "custom:rnaseq-qc",
                        "name": "RNA-seq QC",
                        "description": "Check RIN",
                        "content": "ALWAYS_VERIFY_RIN_SCORE",
                    }
                ],
                "selected_skill_ids": ["custom:rnaseq-qc"],
            },
        )
    )
    assert "FORBIDDEN_BUILTIN_PROTOCOL" not in a1.seen_system_prompt
    assert "ALWAYS_VERIFY_RIN_SCORE" in a1.seen_system_prompt
    assert "ALWAYS_VERIFY_RIN_SCORE" in a1.seen_prompt
    # Original system prompt and loader docs are restored after the run finishes.
    assert "FORBIDDEN_BUILTIN_PROTOCOL" in a1.system_prompt
    assert set(a1.know_how_loader.documents.keys()) == {"builtin_off", "builtin_keep"}


def test_signoff_guard_avoids_substring_false_positives_and_global_memory_isolation(tmp_path: Path, monkeypatch):
    """Unrelated artifacts must not be blocked by substring matches, and global memories must not cross users."""
    from services.fusion_api.app.routers.files import _is_artifact_protected_by_signoff

    mem_store = SQLiteFusionStorage(":memory:")
    signed_run = RunRecord(
        id="run-signed-1",
        session_id="sess-1",
        status="completed",
        metadata={"signoff": {"decision": "APPROVED"}, "governance": {"note": "see my_plot.png"}},
    )
    unrelated = StoredFile(
        id="artifact-unrelated",
        name="plot.png",
        path="artifacts/run-other/plot.png",
        mime_type="image/png",
        size_bytes=12,
        sha256="deadbeef",
    )
    exact_ref = StoredFile(
        id="artifact-ref",
        name="my_plot.png",
        path="results/my_plot.png",
        mime_type="image/png",
        size_bytes=12,
        sha256="cafebabe",
    )
    signed_run.metadata["provenance"] = {"artifact": "results/my_plot.png"}
    assert _is_artifact_protected_by_signoff(mem_store, "sess-1", [signed_run], unrelated) is False
    assert _is_artifact_protected_by_signoff(mem_store, "sess-1", [signed_run], exact_ref) is True

    # Cross-user global memory isolation via local auth mode
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "AdminPass123!")
    app, storage = _make_app("sqlite", tmp_path)
    alice = TestClient(app)
    bob = TestClient(app)
    t1, _ = _register_user(alice, "alice_mem", "StrongPass1!", "Alice")
    t2, _ = _register_user(bob, "bob_mem", "StrongPass2!", "Bob")
    alice_pid = alice.post("/api/v1/projects", json={"title": "Alice Proj"}, headers={"X-CSRF-Token": t1}).json()["id"]
    bob_pid = bob.post("/api/v1/projects", json={"title": "Bob Proj"}, headers={"X-CSRF-Token": t2}).json()["id"]
    storage.save_scientific_memory(
        {
            "memory_id": "mem-alice-global",
            "project_id": alice_pid,
            "scope": "global",
            "statement": "ALICE_PRIVATE_FINDING",
            "memory_type": "semantic",
            "confidence": "high",
            "approved_by": "alice",
        }
    )
    bob_mems = bob.get(f"/api/v1/projects/{bob_pid}/memories?include_global=true").json()["memories"]
    assert all(m["statement"] != "ALICE_PRIVATE_FINDING" for m in bob_mems)
    alice_mems = alice.get(f"/api/v1/projects/{alice_pid}/memories?include_global=true").json()["memories"]
    assert any(m["statement"] == "ALICE_PRIVATE_FINDING" for m in alice_mems)


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_search_balances_scopes_and_clone_skips_missing_files(tmp_path: Path, backend: str, monkeypatch):
    """scope=all must not let 30+ tasks starve files/projects, and clone must skip missing disk files."""
    monkeypatch.setenv("BIOMNI_AUTH_MODE", "local")
    monkeypatch.setenv("BIOMNI_ALLOW_REGISTER", "true")
    monkeypatch.setenv("BIOMNI_LOCAL_PASSWORD", "AdminPass123!")
    app, storage = _make_app(backend, tmp_path)
    client = TestClient(app)
    username = f"search_u_{backend}"
    token, _ = _register_user(client, username, "StrongPass1!", "Searcher")
    headers = {"X-CSRF-Token": token}
    pid = client.post("/api/v1/projects", json={"title": "RNA Cohort Project"}, headers=headers).json()["id"]
    for i in range(35):
        client.post(
            "/api/v1/sessions",
            json={"session_id": f"sess-rna-{i:02d}", "project_id": pid, "title": f"RNA Task {i}"},
            headers=headers,
        )
    user_id = storage.get_user_by_username(username)["id"]
    storage.add_file_for_user(
        "sess-rna-00",
        StoredFile(
            id="file-missing-1",
            name="rna_matrix.csv",
            path="uploads/rna_matrix.csv",
            mime_type="text/csv",
            size_bytes=10,
            sha256="abc",
        ),
        kind="file",
        user_scope=user_id,
    )
    up = client.post(
        f"/api/v1/projects/{pid}/files/upload?filename=rna_shared.csv&category=uploads",
        content=b"gene,val\nBRCA1,1\n",
        headers={**headers, "Content-Type": "text/csv"},
    )
    assert up.status_code == 201
    results = client.get("/api/v1/search?q=RNA&scope=all&limit=30").json()["results"]
    scopes = {item["scope"] for item in results}
    assert scopes == {"task", "file", "project"}
    shared_hit = next(item for item in results if item.get("file_kind") == "project_file")
    assert shared_hit["subtitle"] == "uploads/rna_shared.csv"

    # Fork/duplicate must not carry dangling DB rows for missing disk files.
    dup = client.post("/api/v1/sessions/sess-rna-00/duplicate", json={"title": "Clean Copy"}, headers=headers)
    assert dup.status_code == 201
    dup_body = dup.json()
    assert dup_body["parent_session_id"] == "sess-rna-00"
    assert dup_body["forked_from_message_index"] is None
    assert client.get(f"/api/v1/sessions/{dup_body['id']}/files").json()["files"] == []
