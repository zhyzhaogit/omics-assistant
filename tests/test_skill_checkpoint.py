"""Exercise frozen skill versions through chat, durable approval and a cold runtime."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent, enter_plan_mode
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.agent_runtime.app.main import create_app as create_runtime
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.fusion_api.app.main import create_app as create_api
from services.fusion_api.app.main_models import EventRecord
from services.skill_snapshot import DOCUMENTS_KEY, SkillSnapshotTooLarge, prepare_skills

SESSION = "/api/v1/sessions/review"
DECISION = {"approval_id": "review-1", "action": "approve"}


@contextmanager
def stack(tmp_path, observations):
    class Adapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, *, task_context, **kwargs):
            view, _ = SkillRegistry().build_run_view(task_context)
            observations.append((task_context, view))
            if task_context.get("resumed_from_checkpoint") or message == "next":
                yield AgentEvent(type="final_answer", content="Reviewed totals")
            else:
                yield enter_plan_mode(
                    summary="Check totals",
                    steps=[{"title": "Sum rows"}],
                    approval_id="review-1",
                    session_id="review",
                    run_id=self.run_id,
                )
            yield AgentEvent(type="done", metadata={"ok": True})

    with TestClient(create_runtime(adapter_factory=lambda **kwargs: Adapter())) as runtime:

        def transport(method, url, *, json, stream):
            response = runtime.request(method, url, json=json)
            response.raise_for_status()
            return response.text.splitlines(keepends=True) if stream else response.json()

        app = create_api(
            storage_path=str(tmp_path / "review.db"),
            workspace_root=str(tmp_path / "workspace"),
            runtime_client_factory=lambda: AgentRuntimeClient("http://testserver", transport=transport),
            run_watchdog_interval_seconds=0,
        )
        with TestClient(app) as client:
            yield client, app.state.storage


@pytest.fixture
def pending(tmp_path, monkeypatch):
    root = tmp_path / "library"
    bundle = root / "totals"
    (bundle / "references").mkdir(parents=True)
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(root))
    doc = bundle / "SKILL.md"
    ref = bundle / "references" / "table.txt"
    doc.write_text("# Totals\n\nOriginal private body")
    ref.write_text("Original table")
    observations = []
    with stack(tmp_path, observations) as (client, storage):
        assert client.post("/api/v1/sessions", json={"session_id": "review"}).status_code == 200
        response = client.post(f"{SESSION}/messages", json={"message": "check", "selected_skills": ["totals"]})
        assert "event: enter_plan_mode" in response.text, response.text
        run_id = storage.list_runs("review")[0].id
        checkpoint = storage.get_run_checkpoint("review", run_id)
        assert checkpoint["skill_snapshot"]["ids"] == ["totals"]
        assert "Original private body" not in json.dumps(checkpoint)
        assert DOCUMENTS_KEY not in observations[0][0]
        assert "Original private body" not in response.text
    with stack(tmp_path, observations) as (client, storage):
        yield client, storage, run_id, doc, ref, observations


def test_skill_change_conflicts_then_exactly_one_cold_resume(pending, monkeypatch):
    client, storage, run_id, doc, ref, observations = pending
    path = f"{SESSION}/runs/{run_id}"
    url = f"{path}/plan-approval"
    original = storage.get_run_checkpoint("review", run_id)
    for target in (doc, ref):
        content = target.read_bytes()
        for replacement in (b"revision", None):
            if replacement is None:
                target.unlink()
            else:
                target.write_bytes(replacement)
            response = client.post(url, json=DECISION)
            assert response.status_code == 409, response.text
            assert "Skill version conflict" in response.text
            assert storage.get_plan_approval("review").status == "pending"
            assert storage.get_run_checkpoint("review", run_id) == original
            assert storage.get_run_status("review", run_id) == "awaiting_approval"
            assert len(observations) == 1
        target.write_bytes(content)

    (doc.parent.parent / "later.md").write_text("# Later")
    claim = storage.claim_checkpoint

    def replace_after_verification(*args, **kwargs):
        doc.write_text("Replacement body")
        ref.write_text("Replacement table")
        return claim(*args, **kwargs)

    monkeypatch.setattr(storage, "claim_checkpoint", replace_after_verification)
    response = client.post(url, json=DECISION)
    assert response.status_code == 200, response.text
    assert client.post(url, json=DECISION).status_code == 409
    assert "Reviewed totals" in client.get(f"{path}/stream").text
    assert storage.get_run_checkpoint("review", run_id) is None
    assert len(observations) == 2
    context, view = observations[-1]
    assert DOCUMENTS_KEY not in context
    assert "Original private body" not in client.get(path).text
    assert set(view.documents) == {"totals"}
    assert "Original private body" in view.read("totals")[0]
    assert "Original table" in view.read("totals", resource_path="references/table.txt")[0]
    assert client.post(f"{SESSION}/messages", json={"message": "next"}).status_code == 200
    assert "later" in observations[-1][1].documents


@pytest.mark.parametrize("race", ["checkpoint", "cancel"])
def test_changed_checkpoint_or_cancellation_cannot_be_claimed(pending, monkeypatch, race):
    client, storage, run_id, _, _, observations = pending
    claim = storage.claim_checkpoint
    replacement = storage.get_run_checkpoint("review", run_id)

    def change_checkpoint(*args, **kwargs):
        if race == "checkpoint":
            replacement["skill_snapshot"]["sha256"] = "0" * 64
            storage.save_run_checkpoint("review", run_id, replacement)
        else:
            event = AgentEvent(type="trace", metadata={"phase": "cancellation_requested"})
            storage.append_next_event(EventRecord.from_event("review", run_id, event))
        return claim(*args, **kwargs)

    monkeypatch.setattr(storage, "claim_checkpoint", change_checkpoint)
    response = client.post(f"{SESSION}/runs/{run_id}/plan-approval", json=DECISION)
    assert response.status_code == 409
    assert storage.get_plan_approval("review").status == "pending"
    assert storage.get_run_checkpoint("review", run_id) == replacement
    assert len(observations) == 1


def test_simultaneous_skill_approvals_resume_once(pending, monkeypatch):
    client, storage, run_id, _, _, observations = pending
    path = f"{SESSION}/runs/{run_id}"
    gate = Barrier(2)
    decide = AgentRuntimeClient.decide_plan_approval

    def concurrent_release(*args, **kwargs):
        gate.wait(timeout=5)
        return decide(*args, **kwargs)

    monkeypatch.setattr(AgentRuntimeClient, "decide_plan_approval", concurrent_release)
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(client.post, f"{path}/plan-approval", json=DECISION) for _ in range(2)]
        assert sorted(request.result().status_code for request in requests) == [200, 409]
    assert "Reviewed totals" in client.get(f"{path}/stream").text
    assert len(observations) == 2
    assert sum(event.type == "plan_approved" for event in storage.list_events("review", run_id)) == 1


def test_historical_approval_without_checkpoint_uses_existing_gate(pending, monkeypatch):
    client, storage, run_id, doc, _, observations = pending
    storage.save_run_checkpoint("review", run_id, None)
    doc.unlink()
    actions = []

    def accept(self, session_id, run_id, approval_id, action, **kwargs):
        actions.append(action)
        return {"accepted": True, "resumed": True}

    monkeypatch.setattr(AgentRuntimeClient, "decide_plan_approval", accept)
    response = client.post(f"{SESSION}/runs/{run_id}/plan-approval", json=DECISION)
    assert response.status_code == 200, response.text
    assert actions == ["approve"]
    assert storage.get_plan_approval("review").status == "approved"
    assert len(observations) == 1


def test_historical_v1_checkpoint_resumes_without_snapshot(pending):
    client, storage, run_id, _, _, observations = pending
    storage.save_run_checkpoint("review", run_id, {"version": 1, "message": "check"})
    path = f"{SESSION}/runs/{run_id}"
    assert client.post(f"{path}/plan-approval", json=DECISION).status_code == 200
    assert "Reviewed totals" in client.get(f"{path}/stream").text
    assert len(observations) == 2
    assert storage.get_run_status("review", run_id) == "completed"


def test_skill_binding_includes_aliases_and_custom_content_but_skips_disabled(monkeypatch):
    catalog = {
        "table": {"metadata": {"sha256": "digest", "aliases": ["汇总", "summary"]}},
        "disabled": {"metadata": {"sha256": "other"}},
    }
    monkeypatch.setattr("services.skill_snapshot.load_skill_documents", lambda root, **kwargs: catalog)
    context = {
        "disabled_builtin_skill_ids": ["disabled"],
        "custom_skills": [{"id": "custom:note", "content": "private"}],
    }
    binding, _ = prepare_skills(context)
    del catalog["disabled"]
    assert prepare_skills(context, binding)[0] == binding
    with pytest.raises(ValueError, match="version conflict"):
        prepare_skills({**context, "custom_skills": []}, binding)
    catalog["table"]["metadata"]["aliases"].append("totals")
    with pytest.raises(ValueError, match="version conflict"):
        prepare_skills(context, binding)


def test_gate_closes_before_worker_retirement_then_approval_retries(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    observations = []
    with stack(tmp_path, observations) as (client, storage):
        assert client.post("/api/v1/sessions", json={"session_id": "review"}).status_code == 200
        manager = client.app.state.run_manager
        finished = manager.mark_finished
        closing, release = Event(), Event()

        def pause_retirement(run_id):
            closing.set()
            assert release.wait(5)
            finished(run_id)

        monkeypatch.setattr(manager, "mark_finished", pause_retirement)
        with ThreadPoolExecutor(1) as pool:
            message = pool.submit(client.post, f"{SESSION}/messages", json={"message": "check"})
            try:
                assert closing.wait(5)
                run_id = storage.list_runs("review")[0].id
                path = f"{SESSION}/runs/{run_id}"
                checkpoint = storage.get_run_checkpoint("review", run_id)
                assert checkpoint["skill_snapshot"]["ids"] == []
                response = client.post(f"{path}/plan-approval", json=DECISION)
                assert response.status_code == 409
                assert storage.get_run_status("review", run_id) == "awaiting_approval"
                assert storage.get_plan_approval("review").status == "pending"
                assert storage.get_run_checkpoint("review", run_id) == checkpoint
            finally:
                release.set()
            assert message.result().status_code == 200
        assert client.post(f"{path}/plan-approval", json=DECISION).status_code == 200
        assert "Reviewed totals" in client.get(f"{path}/stream").text
        assert len(observations) == 2


def test_selection_and_delivery_share_one_catalog_read(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    guide = tmp_path / "totals.md"
    guide.write_text("# Totals\n\nFirst revision")
    original = type(guide).read_bytes
    reads = []

    def replace_after_read(path):
        data = original(path)
        if path == guide:
            reads.append(data)
            guide.write_text("# Totals\n\nSecond revision")
        return data

    monkeypatch.setattr(type(guide), "read_bytes", replace_after_read)
    observations = []
    with stack(tmp_path, observations) as (client, storage):
        assert client.post("/api/v1/sessions", json={"session_id": "review"}).status_code == 200
        response = client.post(f"{SESSION}/messages", json={"message": "check", "selected_skills": ["totals"]})
        assert "event: enter_plan_mode" in response.text
        assert len(reads) == 1
        context, view = observations[0]
        assert context["selected_skill_ids"] == ["totals"]
        assert "First revision" in view.read("totals")[0]
        run_id = storage.list_runs("review")[0].id
        assert client.post(f"{SESSION}/runs/{run_id}/plan-approval", json=DECISION).status_code == 409
        assert storage.get_plan_approval("review").status == "pending"


def test_unrelated_broken_document_only_affects_next_run(pending, tmp_path, monkeypatch):
    client, storage, run_id, doc, _, observations = pending
    remounted = doc.parent.parent.rename(tmp_path / "remounted")
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(remounted))
    (remounted / "unrelated.md").write_bytes(b"\xff")
    path = f"{SESSION}/runs/{run_id}"
    assert client.post(f"{path}/plan-approval", json=DECISION).status_code == 200
    assert "Reviewed totals" in client.get(f"{path}/stream").text
    assert set(observations[-1][1].documents) == {"totals"}
    assert storage.get_run_status("review", run_id) == "completed"
    result = client.post(f"{SESSION}/messages", json={"message": "next", "selected_skills": ["totals"]})
    assert "skill_catalog_error" in result.text
    assert "skill_selection_warning" in result.text
    assert observations[-1][0]["selected_skill_ids"] == []
    assert observations[-1][1].documents == {}


def test_snapshot_wire_budget_includes_custom_utf8_and_resource_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    bundle = tmp_path / "sample"
    refs = bundle / "references"
    refs.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# 数据")
    (refs / "file.txt").write_bytes(b"a" * 256002)
    (refs / "rate%20table.txt").write_text("ambiguous")
    custom = [{"id": "custom:local", "content": "私有内容"}]
    context = {"custom_skills": custom}
    binding, docs = prepare_skills(context)
    assert docs["sample"]["references"] == ["references/file.txt"]
    payload = {DOCUMENTS_KEY: docs, "custom_skills": custom, "skill_snapshot": binding}
    size = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    monkeypatch.setattr("services.skill_snapshot.MAX_SNAPSHOT_BYTES", size)
    assert prepare_skills(context, binding)[0] == binding
    monkeypatch.setattr("services.skill_snapshot.MAX_SNAPSHOT_BYTES", size - 1)
    with pytest.raises(ValueError, match="transport limit"):
        prepare_skills(context)


def test_budget_rejected_before_approval_claim(pending, monkeypatch):
    client, storage, run_id, _, _, observations = pending
    original = storage.get_run_checkpoint("review", run_id)
    monkeypatch.setattr("services.skill_snapshot.MAX_SNAPSHOT_BYTES", 256)
    response = client.post(f"{SESSION}/runs/{run_id}/plan-approval", json=DECISION)
    assert response.status_code == 409
    assert "transport limit" in response.text
    assert storage.get_plan_approval("review").status == "pending"
    assert storage.get_run_checkpoint("review", run_id) == original
    assert len(observations) == 1


@pytest.mark.parametrize(
    "context",
    [
        {},
        {DOCUMENTS_KEY: []},
        {DOCUMENTS_KEY: {}},
        {DOCUMENTS_KEY: {"totals": {"id": "other", "content": "changed", "_resources": {}}}},
        {DOCUMENTS_KEY: {"totals": {"id": "totals", "content": "body"}}},
    ],
)
def test_runtime_rejects_incomplete_v2_before_loading_live_catalog(pending, context):
    _, storage, run_id, _, _, _ = pending
    checkpoint = storage.get_run_checkpoint("review", run_id)
    checkpoint["task_context"].update(context)
    with TestClient(create_runtime(adapter_factory=lambda **kw: pytest.fail("unexpected adapter"))) as client:
        response = client.post(f"/sessions/review/runs/{run_id}/resume", json={**DECISION, "checkpoint": checkpoint})
        assert response.status_code == 409


def test_runtime_rejects_tampered_v2_delivery_before_adapter_creation(pending):
    _, storage, run_id, _, _, _ = pending
    checkpoint = storage.get_run_checkpoint("review", run_id)
    context = checkpoint["task_context"]
    _, documents = prepare_skills(context, checkpoint["skill_snapshot"])
    context[DOCUMENTS_KEY] = documents
    doc = documents["totals"]
    resource = doc["_resources"]["references/table.txt"]
    changes = [
        (doc, "content", "changed"),
        (doc, "content_without_metadata", "changed"),
        (doc, "description", "changed"),
        (doc["metadata"], "aliases", ["changed"]),
        (doc["metadata"], "sha256", "0" * 64),
        (resource, "prefix", "A" + resource["prefix"][1:]),
        (resource, "size", resource["size"] + 1),
        (resource, "sha256", "0" * 64),
        (context, "selected_skill_ids", []),
        (context, "invalid_selected_skills", ["changed"]),
        (context, "skill_selection_explicit", False),
        (context, "disabled_builtin_skill_ids", ["totals"]),
        (context, "custom_skills", [{"id": "custom:note", "content": "changed"}]),
    ]
    with TestClient(create_runtime(adapter_factory=lambda **kw: pytest.fail("unexpected adapter"))) as client:
        for target, key, replacement in changes:
            original = target[key]
            target[key] = replacement
            response = client.post(
                f"/sessions/review/runs/{run_id}/resume", json={**DECISION, "checkpoint": checkpoint}
            )
            assert response.status_code == 409, key
            target[key] = original


def test_93_document_budget_stops_before_reading_every_resource(tmp_path, monkeypatch):
    from services import skill_snapshot

    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    for i in range(93):
        bundle = tmp_path / f"guide-{i:02d}"
        bundle.mkdir()
        (bundle / "SKILL.md").write_text("# Summary\n\n" + "表" * 1000)
    manifest, docs = prepare_skills({})
    assert len(manifest["ids"]) == len(docs) == 93
    # 25 base64 prefixes alone require 25 * 341336 bytes, exceeding 8 MiB.
    for i in range(26):
        refs = tmp_path / f"guide-{i:02d}" / "references"
        refs.mkdir()
        (refs / "sample.txt").write_bytes(b"0" * 256001)
    read = skill_snapshot._freeze_resource
    loaded = []

    def count_reads(bundle, relative, remaining):
        loaded.append(relative)
        return read(bundle, relative, remaining)

    monkeypatch.setattr(skill_snapshot, "_freeze_resource", count_reads)
    with pytest.raises(SkillSnapshotTooLarge):
        prepare_skills({})
    assert 0 < len(loaded) <= 25


def test_resource_read_budget_includes_bytes_beyond_delivered_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    bundle = tmp_path / "review"
    (bundle / "references").mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Review")
    for name in ("one", "two"):
        with (bundle / "references" / name).open("wb") as stream:
            stream.truncate(5 * 1024 * 1024)
    with pytest.raises(SkillSnapshotTooLarge, match="read limit"):
        prepare_skills({})
