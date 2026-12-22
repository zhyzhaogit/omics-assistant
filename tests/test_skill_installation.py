from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from scripts.install_skills import install


def skill(root: Path, name: str, content: str = "# Test\n") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(content)
    return directory


def test_install_preserves_unrelated_docs_and_records_actual_bytes(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()
    target.mkdir()
    (target / "custom.md").write_text("# Private guide\n")
    skill(source, "qc__1234abcd", "---\nlicense: Apache-2.0\n---\n# QC\n")

    assert install(source, target) == 1

    assert (target / "custom.md").read_text() == "# Private guide\n"
    manifest = json.loads((target / "catalog.json").read_text())
    qc = next(item for item in manifest["documents"] if item["id"] == "qc")
    assert qc["sha256"] == hashlib.sha256((target / "qc.md").read_bytes()).hexdigest()
    assert qc["license"] == {"status": "declared", "declaration": "Apache-2.0"}
    assert qc["status"] == "readable_only"
    assert qc["source"]["path"] == str(source / "qc__1234abcd" / "SKILL.md")


def test_duplicate_normalized_ids_fail_before_writing(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc__1234abcd", "# First\n")
    skill(source, "qc__87654321", "# Other\n")
    with pytest.raises(ValueError, match="Duplicate"):
        install(source, target)
    assert not target.exists()


def test_existing_different_document_requires_explicit_separate_destination(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc", "# New\n")
    target.mkdir()
    (target / "qc.md").write_text("# Existing\n")
    with pytest.raises(ValueError, match="conflict"):
        install(source, target)
    assert (target / "qc.md").read_text() == "# Existing\n"
    assert not (target / "catalog.json").exists()


def test_missing_reference_is_reported_and_no_script_becomes_executable(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    directory = skill(source, "qc", "# QC\nSee [guide](references/missing.md) and `scripts/qc.py`.\n")
    (directory / "scripts").mkdir()
    (directory / "scripts/qc.py").write_text("print(1)\n")
    install(source, target)
    qc = json.loads((target / "catalog.json").read_text())["documents"][0]
    refs = {item["path"]: item for item in qc["references"]}
    assert refs["references/missing.md"]["source_present"] is False
    assert refs["scripts/qc.py"]["source_present"] is True
    assert not any(item["installed_present"] for item in qc["references"])
    assert qc["license"]["status"] == "unknown"
    assert not (target / "scripts").exists()


def test_strict_reference_precheck_does_not_partially_install(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "a-good")
    skill(source, "b-missing", "# Guide\n`scripts/missing.R`\n")
    with pytest.raises(ValueError, match="Missing"):
        install(source, target, strict_references=True)
    assert not target.exists()


def test_symlink_document_is_rejected_before_any_install(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "a-good")
    directory = skill(source, "b-link")
    (directory / "SKILL.md").unlink()
    outside = tmp_path / "outside.md"
    outside.write_text("private")
    (directory / "SKILL.md").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        install(source, target)
    assert not target.exists()


def test_reference_escape_is_rejected(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc", "# QC\n[bad](scripts/../../outside.py)\n")
    with pytest.raises(ValueError, match="Unsafe"):
        install(source, target)
    assert not target.exists()


def test_install_is_idempotent_and_does_not_erase_other_source_records(tmp_path):
    source, second, target = tmp_path / "source", tmp_path / "second", tmp_path / "target"
    skill(source, "qc")
    skill(second, "other")
    install(source, target)
    install(second, target)
    install(source, target)
    docs = json.loads((target / "catalog.json").read_text())["documents"]
    assert {doc["id"] for doc in docs} == {"qc", "other"}
    assert all(doc["source"] is not None for doc in docs)


def test_audit_existing_library_is_read_only_and_distrusts_stale_manifest(tmp_path):
    from services.skill_catalog import audit_catalog

    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc")
    install(source, target)
    manifest_before = (target / "catalog.json").read_bytes()
    (target / "qc.md").write_text("# Changed\n")
    audit = audit_catalog(target)
    assert audit["documents"][0]["source"] is None
    assert audit["documents"][0]["provenance_status"] == "content_changed"
    assert (target / "catalog.json").read_bytes() == manifest_before


def test_catalog_does_not_follow_asset_symlinks_or_claim_license_from_prose(tmp_path):
    from services.skill_catalog import audit_catalog

    (tmp_path / "guide.md").write_text("# Guide\nTool X is MIT licensed. See `scripts/run.py`.\n")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "run.py").write_text("secret")
    (tmp_path / "scripts").symlink_to(outside, target_is_directory=True)
    result = audit_catalog(tmp_path)
    doc = result["documents"][0]
    assert doc["license"]["status"] == "unknown"
    assert doc["source"] is None
    assert doc["references"][0]["installed_present"] is False


def test_failed_publication_rolls_back_new_documents_and_keeps_old_catalog(tmp_path, monkeypatch):
    import scripts.install_skills as module

    source, other, target = tmp_path / "source", tmp_path / "other", tmp_path / "target"
    skill(source, "existing")
    install(source, target)
    before = (target / "catalog.json").read_bytes()
    skill(other, "new-guide")
    replace = module.os.replace

    def fail_catalog(src, dst):
        if Path(dst).name == "catalog.json":
            raise OSError("simulated disk failure")
        return replace(src, dst)

    monkeypatch.setattr(module.os, "replace", fail_catalog)
    with pytest.raises(OSError, match="disk failure"):
        install(other, target)
    assert not (target / "new-guide.md").exists()
    assert (target / "existing.md").exists()
    assert (target / "catalog.json").read_bytes() == before
    assert not (target / "new-guide.md").exists()


def test_concurrent_install_lock_is_not_stolen(tmp_path):
    import fcntl

    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc")
    target.mkdir()
    with (target / ".install.lock").open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            install(source, target)
    assert not (target / "qc.md").exists()


def test_stale_lock_file_does_not_block_recovery(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc")
    target.mkdir()
    (target / ".install.lock").write_text("interrupted process")
    assert install(source, target) == 1
    assert (target / "qc.md").read_text() == "# Test\n"


@pytest.mark.parametrize("reference", ["./scripts/../../outside.py", "scripts/../../outside.py"])
def test_dot_relative_reference_escape_is_not_hidden(tmp_path, reference):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc", f"# Guide\n[bad]({reference})\n")
    with pytest.raises(ValueError, match="Unsafe"):
        install(source, target, strict_references=True)
    assert not target.exists()


def test_dot_relative_missing_reference_is_checked(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    skill(source, "qc", "# Guide\n[read](./references/missing.md)\n")
    with pytest.raises(ValueError, match="Missing"):
        install(source, target, strict_references=True)
    assert not target.exists()


def test_directory_bundle_skills_expose_scripts_and_references(tmp_path):
    from biomni.agent.prompt_resources import build_configure_know_how_docs, format_know_how_documents
    from biomni.know_how.loader import KnowHowLoader
    from services.skill_catalog import audit_catalog

    (tmp_path / "root_guide.md").write_text("# Root Guide\nStandalone doc.\n", encoding="utf-8")
    bundle = tmp_path / "library" / "genomics" / "cell-chat"
    (bundle / "scripts").mkdir(parents=True)
    (bundle / "references").mkdir(parents=True)
    (bundle / "assets").mkdir(parents=True)
    (bundle / "SKILL.md").write_text(
        "# Cell Chat\nRun `scripts/run.R` and read [ref](references/guide.md).\n",
        encoding="utf-8",
    )
    (bundle / "scripts" / "run.R").write_text("cat('ok\\n')\n", encoding="utf-8")
    (bundle / "references" / "guide.md").write_text("# Ref\n", encoding="utf-8")
    (bundle / "assets" / "panel.csv").write_text("gene\nTP53\n", encoding="utf-8")

    audit = audit_catalog(tmp_path)
    assert audit["installation_mode"] == "bundles_and_documents"
    by_id = {doc["id"]: doc for doc in audit["documents"]}
    assert set(by_id) == {"root_guide", "cell-chat"}
    cc = by_id["cell-chat"]
    assert cc["category"] == "Genomics"
    assert cc["scripts"] == ["scripts/run.R"]
    assert cc["references_files"] == ["references/guide.md"]
    assert cc["assets"] == ["assets/panel.csv"]
    ref_map = {item["path"]: item["installed_present"] for item in cc["references"]}
    assert ref_map["scripts/run.R"] is True
    assert ref_map["references/guide.md"] is True

    loader = KnowHowLoader(str(tmp_path))
    assert set(loader.documents) == {"root_guide", "cell-chat"}
    doc = loader.documents["cell-chat"]
    assert doc["skill_dir"] == str(bundle.resolve())
    assert str(bundle.resolve()) in doc["content_without_metadata"]
    configured = build_configure_know_how_docs(loader.documents)
    formatted = format_know_how_documents(configured)
    assert any(str(bundle.resolve()) in block for block in formatted)


def test_repo_bundled_skill_library_loads_all_92_skills():
    from biomni.know_how.loader import KnowHowLoader
    from services.skill_catalog import audit_catalog

    root = Path(__file__).resolve().parents[1] / "biomni" / "know_how"
    audit = audit_catalog(root)
    assert len(audit["documents"]) == 92
    by_id = {doc["id"]: doc for doc in audit["documents"]}
    assert "bulk-rnaseq-counts-to-de-deseq2" in by_id
    assert by_id["bulk-rnaseq-counts-to-de-deseq2"]["category"] == "Genomics"
    assert len(by_id["cell-cell-communication"]["scripts"]) >= 1
    loader = KnowHowLoader(str(root))
    assert len(loader.documents) == 92
