"""Regression checks for release boundaries, independent of the build backend."""

import hashlib
import io
import json
import subprocess
import sys
import tarfile
import zipfile

import pytest

from scripts import verify_distribution as release

METADATA = b"Name: omics-assistant\nVersion: 3.1.1\n\nOmics Assistant\n"
WEB_NOTICES = b"## react - 19\n## KaTeX fonts\nSIL OPEN FONT LICENSE\n"
REQUIREMENTS = (
    b"Requires-Dist: fastapi<1,>=0.115\n",
    b"Provides-Extra: runtime\n",
    b'Requires-Dist: langgraph; extra == "runtime"\n',
    b"Provides-Extra: executor\n",
    b'Requires-Dist: scanpy; extra == "executor"\n',
)


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.115,<1"]\n'
        '[project.optional-dependencies]\nruntime = ["langgraph"]\nexecutor = ["scanpy"]\n'
    )
    guide = b"# Verify the exported analysis"
    catalog = {
        "documents": [
            {
                "id": "verify-analysis-outputs",
                "path": "verification/verify-analysis-outputs/SKILL.md",
                "sha256": hashlib.sha256(guide).hexdigest(),
                "source": {"origin": "original"},
            }
        ]
    }
    assets = {
        f"{release.LIBRARY}/catalog.json": json.dumps(catalog).encode(),
        f"{release.LIBRARY}/verification/verify-analysis-outputs/SKILL.md": guide,
        "LICENSE": b"Apache License",
        "NOTICE": b"Biomni",
        f"{release.WEB}/index.html": b"<html></html>",
        f"{release.WEB}/assets/app.js": b"run()",
        release.WEB_NOTICES: WEB_NOTICES,
    }
    for name, data in assets.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return b"".join(REQUIREMENTS) + METADATA


def write_archive(tmp_path, metadata, *, wheel, changes):
    files = {}
    for name in release.expected_files(wheel=wheel, require_web=True):
        source = tmp_path / name.removeprefix(f"{release.DIST_INFO}/licenses/")
        files[name] = source.read_bytes() if source.is_file() else b""
    files[f"{release.DIST_INFO}/METADATA" if wheel else "PKG-INFO"] = metadata
    files.update(changes)
    if wheel:
        path = tmp_path / "test.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
    else:
        path = tmp_path / "test.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name, data in files.items():
                member = tarfile.TarInfo(f"{release.STEM}/{name}")
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
    return path


@pytest.mark.parametrize("header", REQUIREMENTS)
def test_wheel_requires_every_dependency_and_extra(tmp_path, build, header):
    wheel = write_archive(tmp_path, build.replace(header, b""), wheel=True, changes={})
    with pytest.raises(ValueError, match="Requires-Dist|Provides-Extra"):
        release.check_archive(wheel, require_web=True)


@pytest.mark.parametrize("wheel", [True, False], ids=["wheel", "sdist"])
@pytest.mark.parametrize(
    "name",
    [
        "extra.csv",
        f"{release.LIBRARY}/catalog.json",
        f"{release.LIBRARY}/verification/verify-analysis-outputs/SKILL.md",
        f"{release.LIBRARY}/verification/verify-analysis-outputs/scripts/unreviewed.py",
        "services/executor/stale.py",
        f"{release.WEB}/extra.csv",
        f"{release.WEB}/assets/stale.js",
        f"{release.WEB}/assets/app.js",
        f"{release.WEB}/index.html",
    ],
)
def test_archive_rejects_unlisted_files_and_modified_assets(tmp_path, build, wheel, name):
    clean = write_archive(tmp_path, build, wheel=wheel, changes={})
    release.check_archive(clean, require_web=True)
    changed = write_archive(tmp_path, build, wheel=wheel, changes={name: b"modified"})
    with pytest.raises(ValueError) as error:
        release.check_archive(changed, require_web=True)
    assert name in str(error.value)


@pytest.mark.parametrize("wheel", [True, False], ids=["wheel", "sdist"])
def test_build_metadata_directories_are_not_wildcards(tmp_path, build, wheel):
    directory = release.DIST_INFO if wheel else "omics_assistant.egg-info"
    path = write_archive(tmp_path, build, wheel=wheel, changes={f"{directory}/extra.csv": b"unlisted"})
    with pytest.raises(ValueError, match="Unexpected .* files: .*extra.csv"):
        release.check_archive(path, require_web=True)


@pytest.mark.parametrize(
    "name",
    [
        "biomni/__init__.py",
        "biomni_env/setup.sh",
        "tutorials/biomni_101.ipynb",
        "figs/biomni_logo.png",
        "data_lake/synthetic.csv",
        "services/fusion_web/dist/tutorials/example.ipynb",
        "services/fusion_web/dist/figs/biomni_logo.png",
        "services/biomni_runtime/app/main.py",
        "services/fusion_web/dist/.env.local",
        "credentials.json",
        "services/private.pem",
        ".runtime/workspace/result.csv",
        "fusion.sqlite3-wal",
        "../escape",
        "/absolute",
        "services\\..\\escape",
    ],
)
def test_wheel_rejects_unexpected_files(tmp_path, name):
    wheel = tmp_path / "bad.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(name, b"")
    with pytest.raises(ValueError, match="Forbidden archive member|Unsafe archive path"):
        release.check_archive(wheel)


def test_sdist_rejects_link_without_extracting(tmp_path):
    path = tmp_path / "bad.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        link = tarfile.TarInfo(f"{release.STEM}/services/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "../../outside"
        archive.addfile(link)
    with pytest.raises(ValueError, match="Invalid sdist member"):
        release.check_archive(path)


@pytest.mark.parametrize("header", [b"Version: 2.0.0", b"Requires-Dist: biomni>=1.0"])
def test_rejects_wrong_release_metadata(header):
    metadata = METADATA.replace(b"Version: 3.1.1", header)
    if header.startswith(b"Requires"):
        metadata = b"Version: 3.1.1\n" + metadata
    with pytest.raises(ValueError, match="version|Upstream dependency"):
        release.check_contents(set(), metadata, wheel=True, require_web=False)


def test_missing_assets_and_spa_are_detected():
    with pytest.raises(ValueError) as error:
        release.check_contents(set(), METADATA, wheel=True, require_web=False)
    for asset in ("count_inputs.py", "dual_engine_deg_stage2.R", "SKILL.md", "NOTICE"):
        assert asset in str(error.value)
    with pytest.raises(ValueError, match="SPA JavaScript"):
        release.check_contents({f"{release.WEB}/index.html"}, METADATA, wheel=True, require_web=True)


def test_web_license_must_match_the_checked_build(tmp_path, build):
    source = tmp_path / release.WEB_NOTICES
    release.check_web_asset(release.WEB_NOTICES, source.read_bytes())
    with pytest.raises(ValueError, match="differ"):
        release.check_web_asset(release.WEB_NOTICES, source.read_bytes() + b"modified")
    source.write_bytes(b"## react - 19\n")
    with pytest.raises(ValueError, match="Missing web license"):
        release.check_web_asset(release.WEB_NOTICES, source.read_bytes())


def test_wheel_probe_cannot_borrow_pytest_from_development_environment(tmp_path, capfd, monkeypatch):
    target = tmp_path / "clean"
    subprocess.run(
        ["uv", "venv", "--offline", "--no-config", "--no-project", "--python", sys.executable, str(target)],
        check=True,
    )
    site = target / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    (site / "omics_assistant.py").write_text("import pytest")
    monkeypatch.setenv("PYTHONPATH", str(release.ROOT))
    with pytest.raises(subprocess.CalledProcessError):
        release.verify_imports(target, "api")
    assert "No module named 'pytest'" in capfd.readouterr().err


def test_probe_blocks_upstream_even_when_available(tmp_path, capfd):
    (tmp_path / "biomni.py").write_text("raise AssertionError('upstream executed')")
    (tmp_path / "omics_assistant.py").write_text("import biomni")
    with pytest.raises(subprocess.CalledProcessError):
        release.verify_imports(tmp_path)
    assert "Attempted upstream import: biomni" in capfd.readouterr().err


def test_checkout_imports_without_upstream():
    release.verify_imports(release.ROOT)
