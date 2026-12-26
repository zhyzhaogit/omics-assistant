"""Offline checks for the shared filesystem catalog, runtime and Skills Hub."""

from __future__ import annotations

import hashlib
import shutil

import pytest
from fastapi.testclient import TestClient

from scripts.install_skills import install
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.fusion_api.app.main import create_app
from services.fusion_api.app.routers.skills import _load_builtin_skills
from services.skill_catalog import DEFAULT_SKILL_DIR, audit_catalog, enabled_builtin_skill_ids, summarize_catalog


def test_embedded_catalog_matches_runtime_and_verified_evidence(monkeypatch):
    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    view, _ = SkillRegistry().build_run_view()
    assert set(view.documents) == {
        "verify-analysis-outputs",
        "verify-research-claims",
        "evidence-synthesis-meta-analysis",
    }
    assert summarize_catalog()["count"] == len(view.documents)
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("catalog")
    listing = _load_builtin_skills({})
    assert {item["id"] for item in listing} == set(view.documents)
    for item in listing:
        sid = item["id"]
        assert "content" not in item
        assert item["provenance"] == "original"
        assert item["version"] == "1.0.0"
        assert item["test_status"] == "offline-catalog-tested"
        assert item["license"]["declaration"] == "Apache-2.0"
        assert view.search(sid)[0]["id"] == sid
        body, doc = view.read(sid)
        assert "license:" not in body
        assert doc and doc["content"] in body
        tracker.record_loaded_skills([doc], view.documents, view.know_how_dir, replace=True)
        evidence = tracker.snapshot()["retrieval"]["skills"][0]
        assert evidence["document_sha256"] == item["sha256"]
        assert evidence["source_status"] == "known"
        assert evidence["source"]["author"] == "Omics Assistant"
        assert evidence["source"]["version"] == item["version"]
        assert evidence["license"] == item["license"]


def test_changed_bundle_loses_manifest_attribution(tmp_path):
    root = tmp_path / "library"
    shutil.copytree(DEFAULT_SKILL_DIR, root)
    path = next(root.rglob("SKILL.md"))
    path.write_text("# Changed\n")
    view, _ = SkillRegistry(know_how_dir=str(root)).build_run_view()
    metadata = view.documents[path.parent.name]["metadata"]
    assert metadata["provenance_status"] == "content_changed"
    assert metadata["provenance"] is None
    assert metadata["version"] is None
    assert metadata["test_status"] == "unknown"


def test_installed_document_visible_next_run_and_after_restart(tmp_path, monkeypatch):
    target = tmp_path / "installed"
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(target))
    registry = SkillRegistry()
    before, _ = registry.build_run_view()
    bundle = tmp_path / "source" / "review"
    bundle.mkdir(parents=True)
    data = b"---\r\nlicense: MIT\r\n---\r\n# Review\r\nCompare totals.\r\n"
    (bundle / "SKILL.md").write_bytes(data)
    install(bundle.parent, target)
    assert not before.documents
    for instance in (registry, SkillRegistry()):
        view, selected = instance.build_run_view({"selected_skill_ids": ["review"]})
        assert selected == [view.documents["review"]]
        body, doc = view.read("review")
        assert "Compare totals." in body
        tracker = RunProvenanceTracker(environment={})
        tracker.bind_run("installed")
        tracker.record_loaded_skills([doc], view.documents, view.know_how_dir)
        evidence = tracker.snapshot()["retrieval"]["skills"][0]
        assert evidence["document_sha256"] == hashlib.sha256(data).hexdigest()
        assert evidence["source_status"] == "known"
    assert _load_builtin_skills({})[0]["id"] == "review"
    assert enabled_builtin_skill_ids({"missing": True}) == {"review"}
    assert enabled_builtin_skill_ids({"review": False}) == set()


def test_switches_survive_sqlite_reopen_and_custom_skills_are_scoped(tmp_path, monkeypatch):
    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)

    def client():
        return TestClient(
            create_app(storage_path=str(tmp_path / "skills.sqlite3"), workspace_root=str(tmp_path / "ws"))
        )

    sid = "verify-analysis-outputs"
    route = f"/api/v1/skills/builtin/{sid}"
    with client() as api:
        skill = api.post("/api/v1/skills", json={"name": "Local review", "content": "Count rows."}).json()["skill"]
        custom_route = f"/api/v1/skills/{skill['id']}"
        assert api.patch(custom_route, json={"enabled": False}).status_code == 200
        assert api.patch(route, json={"enabled": False}).status_code == 200
    with client() as api:
        assert api.get(route).json()["skill"]["enabled"] is False
        saved = api.get("/api/v1/skills").json()["user_skills"][0]
        assert saved["enabled"] is False
        assert saved["content"] == "Count rows."
        assert api.patch(custom_route, json={"enabled": True}).status_code == 200
        assert api.patch(route, json={"enabled": True}).status_code == 200
    with client() as api:
        assert api.get(route).json()["skill"]["enabled"] is True
        enabled = api.get("/api/v1/skills").json()["user_skills"][0]
        assert enabled["enabled"] is True

    registry = SkillRegistry()
    cid = f"custom:{saved['slug']}"
    view, selected = registry.build_run_view(
        {
            "disabled_builtin_skill_ids": [sid],
            "custom_skills": [dict(saved, id=cid), {"id": sid, "content": "spoof"}],
            "selected_skill_ids": [sid, cid],
        }
    )
    assert not selected
    assert all(view.read(key)[1] is None for key in (sid, cid))
    view, selected = registry.build_run_view({"custom_skills": [dict(enabled, id=cid)]})
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("custom")
    tracker.record_loaded_skills(selected, view.documents, view.know_how_dir)
    evidence = tracker.snapshot()["retrieval"]["skills"][0]
    assert evidence["source_status"] == "custom"
    assert evidence["content_sha256"] == hashlib.sha256(b"Count rows.").hexdigest()
    assert cid not in registry.build_run_view()[0].documents


def test_unlisted_or_replaced_resource_is_rejected(tmp_path):
    bundle = tmp_path / "review"
    refs = bundle / "references"
    refs.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Review")
    (bundle / "private.txt").write_text("unlisted")
    guide = refs / "guide.md"
    guide.write_text("notes")
    view, _ = SkillRegistry(know_how_dir=str(tmp_path)).build_run_view()
    assert "notes" in view.read("review", resource_path="references/guide.md")[0]
    guide.unlink()
    guide.symlink_to(bundle / "private.txt")
    for rel in ("private.txt", "../private.txt", "references/guide.md"):
        message, evidence = view.read("review", resource_path=rel)
        assert message.startswith("ERROR:")
        assert evidence is None


@pytest.mark.parametrize("manifest", ["null", "{", '{"schema_version":1,"documents":[{}]}'])
def test_invalid_catalog_does_not_disable_custom_skills(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(tmp_path))
    (tmp_path / "catalog.json").write_text(manifest)
    with pytest.raises(ValueError):
        audit_catalog(tmp_path)
    assert _load_builtin_skills({}) == []
    assert enabled_builtin_skill_ids({"review": True}) == set()
    view, _ = SkillRegistry().build_run_view({"custom_skills": [{"id": "custom:guide", "content": "Local."}]})
    assert set(view.documents) == {"custom:guide"}


def test_duplicate_or_reserved_filesystem_ids_cannot_shadow_skills(tmp_path):
    bundle = tmp_path / "verification" / "review"
    bundle.mkdir(parents=True)
    (bundle / "SKILL.md").write_text("# Bundle")
    standalone = tmp_path / "review.md"
    standalone.write_text("# Standalone")
    with pytest.raises(ValueError, match="Duplicate"):
        audit_catalog(tmp_path)
    standalone.rename(tmp_path / "custom:review.md")
    with pytest.raises(ValueError, match="reserved"):
        audit_catalog(tmp_path)
