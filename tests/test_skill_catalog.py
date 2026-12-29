"""Offline checks for the shared filesystem catalog, runtime and Skills Hub."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scripts.build_skill_catalog import COVERAGE, build_catalog, reviewed_guides
from scripts.install_skills import install
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.fusion_api.app.main import create_app
from services.fusion_api.app.routers.skills import _load_builtin_skills
from services.skill_catalog import DEFAULT_SKILL_DIR, audit_catalog, enabled_builtin_skill_ids, summarize_catalog


def test_approved_guides_are_retrievable_in_both_languages(monkeypatch):
    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    view, _ = SkillRegistry().build_run_view()
    queries = {}
    for path in sorted(Path("tests/fixtures").glob("skill-queries-*.json")):
        batch = json.loads(path.read_text(encoding="utf-8"))
        assert not queries.keys() & batch.keys(), path
        queries.update(batch)
    assert queries.keys() == view.documents.keys()
    for language, offset in (("zh", 0), ("en", 2)):
        misses = []
        for sid, questions in queries.items():
            assert len(questions) == len(set(questions)) == 4, sid
            hits = 0
            for question in questions[offset : offset + 2]:
                assert question.strip() and sid not in question.casefold(), question
                assert bool(re.search("[一-鿿]", question)) == (language == "zh"), question
                results = [item["id"] for item in view.search(question, limit=3)]
                if sid in results:
                    hits += 1
                else:
                    misses.append((sid, question, results))
            assert hits, (sid, language, misses[-2:])
        assert len(misses) <= len(queries) * 2 * 0.05, (language, misses)


@pytest.mark.parametrize("change", ["renamed", "in-review", "archive"])
def test_publication_cannot_silently_drop_a_historical_skill(tmp_path, change):
    header, first, *rest = COVERAGE.read_text().splitlines()
    fields = first.split("\t")
    if change == "renamed":
        fields[0] = "different-historical-id"
    else:
        fields[3] = ""
        fields[7] = change
    path = tmp_path / "coverage.tsv"
    path.write_text("\n".join([header, "\t".join(fields), *rest]))
    with pytest.raises(ValueError, match="historical IDs|Unapproved"):
        reviewed_guides(path)


@pytest.mark.parametrize("broken", ["duplicate", "missing", "malformed"])
def test_broken_catalog_surfaces_api_error_and_preserves_private_guides(tmp_path, monkeypatch, broken):
    root = tmp_path / "library"
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(root))
    if broken == "malformed":
        root.mkdir()
        (root / "catalog.json").write_text("{")
    elif broken == "duplicate":
        for category in ("first", "second"):
            bundle = root / category / "review"
            bundle.mkdir(parents=True)
            (bundle / "SKILL.md").write_text("# Review")
        with pytest.raises(ValueError, match="first/review/SKILL.md and second/review/SKILL.md"):
            audit_catalog(root)
    with TestClient(create_app(storage_path=str(tmp_path / "db"), workspace_root=str(tmp_path / "ws"))) as client:
        custom = client.post("/api/v1/skills", json={"name": "Private", "content": "Check rows."}).json()["skill"]
        listing = client.get("/api/v1/skills").json()
        assert listing["builtin_skills"] == []
        assert listing["catalog_error"] and str(root) not in listing["catalog_error"]
        assert [item["id"] for item in listing["user_skills"]] == [custom["id"]]
        assert client.get("/api/v1/skills/builtin/review").status_code == 503
        assert client.patch("/api/v1/skills/builtin/review", json={"enabled": False}).status_code == 503


def test_guide_provenance_belongs_to_bytes_in_the_run_view(tmp_path):
    root = tmp_path / "library"
    shutil.copytree(DEFAULT_SKILL_DIR, root)
    registry = SkillRegistry(know_how_dir=str(root))
    before, _ = registry.build_run_view()
    sid = "verify-research-claims"
    path = Path(before.documents[sid]["filepath"])
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_text("# Replacement")
    after, _ = registry.build_run_view()
    for view, status in ((before, "known"), (after, "not_reported")):
        _, doc = view.read(sid)
        tracker = RunProvenanceTracker(environment={})
        tracker.bind_run(status)
        tracker.record_loaded_skills([doc], view.documents, view.know_how_dir)
        skill = tracker.snapshot()["retrieval"]["skills"][0]
        assert skill["source_status"] == status
        assert (skill["document_sha256"] == original) is (view is before)


@pytest.mark.parametrize("change", ["unlisted", "script", "missing", "attribution", "empty"])
def test_catalog_builder_rejects_unreviewed_or_missing_guides(tmp_path, change):
    root = tmp_path / "library"
    shutil.copytree(DEFAULT_SKILL_DIR, root)
    bundle = root / "verification" / "verify-analysis-outputs"
    path = bundle / "SKILL.md"
    if change == "unlisted":
        shutil.copytree(bundle, root / "extra")
    elif change == "script":
        (bundle / "scripts").mkdir()
        (bundle / "scripts" / "extra.py").write_text("pass")
    elif change == "missing":
        path.unlink()
    elif change == "attribution":
        path.write_text(path.read_text().replace("Omics Assistant original", "unknown"))
    else:
        path.write_text("")
    with pytest.raises(ValueError):
        build_catalog(root)


def test_embedded_catalog_matches_runtime_and_verified_evidence(monkeypatch):
    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    view, _ = SkillRegistry().build_run_view()
    approved = build_catalog()
    assert approved == json.loads((DEFAULT_SKILL_DIR / "catalog.json").read_text())
    docs = {row["id"]: row for row in approved["documents"]}
    assert set(view.documents) == set(docs)
    assert {"verify-analysis-outputs", "verify-research-claims", "evidence-synthesis-meta-analysis"} <= docs.keys()
    assert summarize_catalog()["count"] == len(view.documents)
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("catalog")
    listing = _load_builtin_skills({})
    assert {item["id"] for item in listing} == set(view.documents)
    for item in listing:
        sid = item["id"]
        assert "content" not in item
        assert item["provenance"] == "original"
        assert item["author"] == docs[sid]["source"]["author"]
        assert item["version"] == docs[sid]["source"]["version"]
        assert item["test_status"] == docs[sid]["source"]["test_status"]
        assert item["scope"] and item["aliases"] and item["requirements"]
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


def test_resource_attribution_requires_manifest_path_and_digest(tmp_path):
    from services.fusion_api.app.run_evidence import _chat_skill_record
    from services.fusion_api.app.runtime_provenance import _normalize_skill

    sid = "survival-analysis-clinical"
    bundle = tmp_path / "clinical" / sid
    shutil.copytree(DEFAULT_SKILL_DIR / "clinical" / sid, bundle)
    shutil.copyfile(DEFAULT_SKILL_DIR / "catalog.json", tmp_path / "catalog.json")
    relative = "references/risk-table.md"
    resource = bundle / relative
    alias = "references/copy.md"
    shutil.copyfile(resource, bundle / alias)
    view, _ = SkillRegistry(know_how_dir=str(tmp_path)).build_run_view()
    tracker = RunProvenanceTracker(environment={})
    tracker.bind_run("resource-attribution")

    def check(path, expected):
        _, doc = view.read(sid, resource_path=path)
        assert doc
        tracker.record_loaded_skills([doc], view.documents, view.know_how_dir, replace=True)
        skill = tracker.snapshot()["retrieval"]["skills"][0]
        for record in (skill, _chat_skill_record(_normalize_skill(skill))):
            assert record["source_status"] == expected
            if path:
                assert record["resource_path"] == path
                assert record["resource_sha256"] == hashlib.sha256((bundle / path).read_bytes()).hexdigest()
            if expected == "known":
                assert record["source"]["origin"] == "original"
                assert record["license"]["declaration"] == "Apache-2.0"
            else:
                assert "source" not in record and "license" not in record

    check(relative, "known")
    check(alias, "not_reported")
    resource.write_bytes(resource.read_bytes() + b"changed")
    check(relative, "not_reported")
    check(None, "known")


def test_changed_bundle_loses_manifest_attribution(tmp_path, monkeypatch):
    root = tmp_path / "library"
    shutil.copytree(DEFAULT_SKILL_DIR, root)
    monkeypatch.setenv("BIOMNI_KNOW_HOW_DIR", str(root))
    path = next(root.rglob("SKILL.md"))
    before = {item["id"]: item for item in _load_builtin_skills({})}
    assert before[path.parent.name]["author"] == "Omics Assistant"
    path.write_text(path.read_text() + "\nChanged.\n")
    after = {item["id"]: item for item in _load_builtin_skills({}, include_content=True)}
    changed = after[path.parent.name]
    assert "Omics Assistant original" in changed["content"]
    assert "author" not in changed and changed["provenance"] is None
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


@pytest.mark.parametrize(
    "manifest",
    [
        "null",
        "{",
        '{"schema_version":1,"documents":[{}]}',
        '{"schema_version":1,"documents":[{"id":"review","source":{"origin":[]}}]}',
    ],
)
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
