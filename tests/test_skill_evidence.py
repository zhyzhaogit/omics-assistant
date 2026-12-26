"""Offline checks for selection intent, actual prompt delivery and run-scoped evidence."""

import hashlib
import json

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.fusion_api.app.main import create_app
from services.fusion_api.app.runtime_provenance import normalize_runtime_provenance


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def test_selection_intent_and_owner_feedback(tmp_path):
    contexts = []

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, task_context=None, **kwargs):
            contexts.append(task_context)
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path), storage_path=str(tmp_path / "db"))
    with TestClient(app) as client:
        client.post("/api/v1/sessions", json={"session_id": "selection"})
        for name in ("one", "two", "off"):
            skill = client.post("/api/v1/skills", json={"name": name, "content": f"private-{name}"}).json()["skill"]
        client.patch(f"/api/v1/skills/{skill['id']}", json={"enabled": False})
        url = "/api/v1/sessions/selection/messages"

        def send(ids):
            response = client.post(url, json={"message": "check", "selected_skills": ids})
            assert response.status_code == 200
            context = contexts[-1]
            _, preload = SkillRegistry().build_run_view(context)
            assert context["skill_selection_explicit"] is bool(ids)
            return [doc["id"] for doc in preload]

        assert set(send([])) == {"custom:one", "custom:two"}
        assert send(["custom:two", "custom:off", "custom:one", "custom:two"]) == ["custom:two", "custom:one"]
        assert send(["missing", "custom:off", " ", "missing"]) == []
        assert contexts[-1]["invalid_selected_skills"] == [
            {"id": "missing", "reason": "unavailable"},
            {"id": "custom:off", "reason": "disabled"},
            {"id": "", "reason": "empty_id"},
        ]
        events = client.get("/api/v1/sessions/selection/events").json()["events"]
        warnings = [event for event in events if event["metadata"].get("phase") == "skill_selection_warning"]
        assert len(warnings) == 2
        assert warnings[-1]["metadata"]["selected_skill_ids"] == []
        assert "private-one" not in str(events)
        assert send(["custom:one"] * 20) == ["custom:one"]
        assert client.post(url, json={"message": "check", "selected_skills": ["x"] * 21}).status_code == 422

        original = next(row for row in client.get("/api/v1/skills").json()["user_skills"] if row["slug"] == "one")
        request = {
            "message": "check",
            "selected_skills": ["custom:one"],
            "selected_custom_skill_ids": {"custom:one": original["id"]},
        }
        assert client.post(url, json=request).status_code == 200
        assert contexts[-1]["selected_skill_ids"] == ["custom:one"]
        assert client.delete(f"/api/v1/skills/{original['id']}").is_success
        replacement = client.post("/api/v1/skills", json={"name": "one", "content": "new-owner-document"}).json()[
            "skill"
        ]
        assert replacement["slug"] == original["slug"] and replacement["id"] != original["id"]
        assert client.post(url, json=request).status_code == 200
        assert contexts[-1]["invalid_selected_skills"] == [{"id": "custom:one", "reason": "unavailable"}]
        view, preload = SkillRegistry().build_run_view(contexts[-1])
        assert not preload and "custom:one" not in view.documents
        assert "new-owner-document" not in str(contexts[-1])


def _run(monkeypatch, root, context, stream):
    adapter = NativeAgentAdapter(
        session_id="session",
        run_id="run",
        skill_registry=SkillRegistry(know_how_dir=str(root)),
        llm_factory=object,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("run")
    adapter._runtime_provenance_tracker = tracker
    monkeypatch.setattr("services.agent_runtime.app.native_agent.adapter.stream_native_agent_events", stream)
    try:
        events = list(adapter.stream_message("check", task_context=context))
    finally:
        adapter.close()
    assert events[-1].type == "done" and events[-1].metadata["ok"], events
    evidence = normalize_runtime_provenance(tracker.snapshot(), run_id="run")["retrieval"]
    return events, evidence


def test_preload_budget_and_private_read(monkeypatch, tmp_path):
    docs = [{"id": f"custom:{letter}", "name": letter, "content": letter * 32000} for letter in "abc"]
    docs[0]["content"] += "tail"

    def stream(*, system_prompt, tools, ctx, **kwargs):
        assert "a" * 32000 in system_prompt and "b" * 32000 in system_prompt
        assert "c" * 32000 not in system_prompt
        ctx.active_tool_call_id = "call-1"
        read = next(tool for tool in tools if tool.name == "read_skill")
        result = read.invoke({"skill_id": "custom:a"})
        assert "a" * 32000 in result and "tail" not in result
        yield {"type": "tool_result", "content": result[:4000], "metadata": {"tool_name": "read_skill", "ok": True}}
        yield {"type": "final_answer", "content": "done"}

    events, evidence = _run(monkeypatch, tmp_path, {"custom_skills": docs}, stream)
    assert "a" * 100 not in str(events) + json.dumps(evidence)
    first, second, read = evidence["skills"]
    assert [item["delivery"] for item in evidence["skills"]] == ["preload", "preload", "read"]
    assert all(item["source_status"] == "custom" for item in evidence["skills"])
    assert first["truncated"] and not second["truncated"] and read["truncated"]
    assert first["content_sha256"] == _sha(docs[0]["content"])
    assert first["delivered_sha256"] == read["delivered_sha256"] == _sha("a" * 32000)
    assert read["tool_call_id"] == "call-1"
    assert [item["id"] for item in evidence["omitted"]] == ["custom:c"]


def test_search_and_resource_calls(monkeypatch, tmp_path):
    bundle = tmp_path / "review"
    refs = bundle / "references"
    refs.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Review")
    (refs / "a.txt").write_text("first")
    (refs / "b.txt").write_text("长" * 100000)

    def stream(*, tools, ctx, **kwargs):
        registered = {tool.name: tool for tool in tools}
        ctx.active_tool_call_id = "search"
        registered["search_skills"].invoke({"query": "review"})
        for call_id, name in (("a", "a"), ("a", "a"), ("b", "b"), ("c", "a")):
            if call_id == "c":
                (refs / "a.txt").write_text("changed")
            ctx.active_tool_call_id = call_id
            registered["read_skill"].invoke({"skill_id": "review", "resource_path": f"references/{name}.txt"})
        yield {"type": "final_answer", "content": "done"}

    _, evidence = _run(monkeypatch, tmp_path, {}, stream)
    assert evidence["searches"] == [{"tool_call_id": "search", "ids": ["review"]}]
    first, second, third = evidence["skills"]
    assert [item["tool_call_id"] for item in evidence["skills"]] == ["a", "b", "c"]
    assert all(item["document_path"] == "review/SKILL.md" for item in evidence["skills"])
    assert first["resource_path"] == third["resource_path"] == "references/a.txt"
    assert first["resource_sha256"] == _sha("first")
    assert third["resource_sha256"] == _sha("changed")
    assert second["resource_sha256"] == _sha("长" * 100000)
    assert second["truncated"] and second["delivered_sha256"] == _sha("长" * 64000)


def test_frozen_sources_survive_different_api_and_runtime_mounts(tmp_path, monkeypatch):
    from services.skill_snapshot import prepare_skills, run_documents

    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    sid = "verify-analysis-outputs"
    _, documents = prepare_skills({})
    token = run_documents.set(documents)
    try:
        view, _ = SkillRegistry(know_how_dir=str(tmp_path / "runtime")).build_run_view()
    finally:
        run_documents.reset(token)
    _, doc = view.read(sid)
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("independent-mounts")
    tracker.record_loaded_skills([doc], view.documents, view.know_how_dir)
    skill = tracker.snapshot()["retrieval"]["skills"][0]
    assert skill["source_status"] == "known"
    assert skill["document_path"] == f"verification/{sid}/SKILL.md"
    assert skill["document_sha256"] == _sha(documents[sid]["content"])
    view.documents[sid]["document_path"] = "../outside.md"
    tracker.record_loaded_skills([doc], view.documents, view.know_how_dir, replace=True)
    assert tracker.snapshot()["retrieval"]["skills"][0]["source_status"] == "not_reported"


def test_frozen_resource_uses_original_prefix_and_full_digest(tmp_path, monkeypatch):
    from services.skill_snapshot import prepare_skills, run_documents

    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    bundle = tmp_path / "review"
    refs = bundle / "references"
    refs.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Review")
    file = refs / "note.txt"
    original = "x" * 300000
    file.write_text(original)
    _, docs = prepare_skills({})
    token = run_documents.set(docs)
    try:
        view, _ = SkillRegistry().build_run_view()
    finally:
        run_documents.reset(token)
    file.write_text("changed")
    text, evidence = view.read("review", resource_path="references/note.txt")
    assert original[:64000] in text and "changed" not in text
    assert evidence["resource_sha256"] == _sha(original)
    assert evidence["delivered_sha256"] == _sha(original[:64000])


def test_resume_appends_evidence_once_and_preserves_snapshot(tmp_path):
    from omics_assistant.agent.events import enter_plan_mode

    def provenance(call):
        skill = {
            "id": "custom:review",
            "name": "Review",
            "content_sha256": _sha("private"),
            "source_status": "custom",
            "delivery": "read",
            "tool_call_id": call,
            "truncated": False,
            "delivered_sha256": _sha("private"),
            "content": "private",
        }
        return AgentEvent(
            type="trace",
            session_id="resume",
            metadata={
                "phase": "runtime_provenance",
                "provenance": {
                    "schema_version": 1,
                    "retrieval": {"status": "known", "skills": [skill]},
                    "environment": {},
                },
            },
        )

    class Runtime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            yield provenance("before")
            yield enter_plan_mode(
                summary="Check table",
                steps=[{"id": "one", "title": "Check totals"}],
                approval_id="approval",
                session_id=session_id,
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

        def resume_run(self, session_id, run_id, **kwargs):
            yield provenance("after")
            yield provenance("after")
            yield AgentEvent(type="final_answer", session_id=session_id, content="done")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    def client():
        return TestClient(
            create_app(runtime_client_factory=Runtime, workspace_root=str(tmp_path), storage_path=str(tmp_path / "db"))
        )

    url = "/api/v1/sessions/resume"
    with client() as api:
        api.post("/api/v1/sessions", json={"session_id": "resume"})
        api.post(f"{url}/messages", json={"message": "check"})
        run = api.get(f"{url}/runs").json()["runs"][0]
        run_url = f"{url}/runs/{run['id']}"
        original = run["metadata"]["provenance"]
        assert original["retrieval"]["skills"][0]["tool_call_id"] == "before"
    with client() as api:
        response = api.post(f"{run_url}/plan-approval", json={"approval_id": "approval", "action": "approve"})
        assert response.status_code == 200, response.text
        assert "event: done" in api.get(f"{run_url}/stream").text
    with client() as api:
        detail = api.get(run_url).json()
        assert detail["run"]["status"] == "completed"
        assert detail["run"]["metadata"]["provenance"] == original
        reports = [e["metadata"] for e in detail["events"] if e["metadata"].get("phase") == "runtime_provenance"]
        assert len(reports) == 2
        assert reports[1]["resumed"] and reports[1]["approval_id"] == "approval"
        assert reports[1]["provenance"]["retrieval"]["skills"][0]["tool_call_id"] == "after"
        assert "private" not in str(reports)


def test_same_slug_and_reinstalled_builtin_follow_owner_switches(tmp_path, monkeypatch):
    from services.fusion_api.app.main_models import ChatSession
    from services.fusion_api.app.run_context import build_task_context
    from services.fusion_api.app.schemas import ChatMessageRequest
    from services.fusion_api.app.storage import SQLiteFusionStorage

    library = tmp_path / "catalog"
    library.mkdir()
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(library))
    store = SQLiteFusionStorage(str(tmp_path / "owners.sqlite3"))
    registry = SkillRegistry()
    inputs = {"contract": {"comparison": ""}, "confirmed_design": {}, "inputs": [], "validation_results": []}
    for owner in ("alice", "bob"):
        store.set_user_skill_override("review", owner == "alice", owner)
        skill = store.create_user_skill(owner, slug="same", name="Same", description="", category="", content=owner)

    def resolve(owner, choices):
        context = build_task_context(
            store,
            ChatSession(id=owner, owner_user_id=owner),
            ChatMessageRequest(message="check", selected_skills=choices),
            inputs,
            None,
        )
        return registry.build_run_view(context)

    choices = ["review", "custom:same"]
    assert resolve("alice", choices)[1][0]["content"] == "alice"
    (library / "review.md").write_text("# Review")
    assert [doc["id"] for doc in resolve("alice", choices)[1]] == choices
    view, preload = resolve("bob", choices)
    assert [doc["content"] for doc in preload] == ["bob"]
    assert not view.search("review") and view.read("review")[1] is None
    store.update_user_skill(skill["id"], "bob", {"slug": "changed"})
    assert resolve("bob", choices)[1] == []
    assert resolve("bob", ["custom:changed"])[1][0]["content"] == "bob"
    store.delete_user_skill(skill["id"], "bob")
    assert resolve("bob", ["custom:changed"])[1] == []
    assert resolve("alice", ["custom:same"])[1][0]["content"] == "alice"
