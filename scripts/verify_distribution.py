"""Check a workbench ZIP or the local wheel and sdist from uv build."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import runpy
import shutil
import stat
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "omics_assistant/version.py"))["__version__"]
WORKBENCH = f"omics-assistant-v{VERSION}"
COMPOSE_FILES = ("docker-compose.yml", "deploy/compose.dev.yml")
STEM = f"omics_assistant-{VERSION}"
DIST_INFO = f"{STEM}.dist-info"
LIBRARY = "omics_assistant/skills/library"
WEB = "services/fusion_web/dist"
WEB_NOTICES = f"{WEB}/assets/THIRD_PARTY_NOTICES.txt"
WORKBENCH_FILES = {
    *COMPOSE_FILES,
    ".env.example",
    ".dockerignore",
    "README.md",
    "LICENSE",
    "NOTICE",
    "pyproject.toml",
    "uv.lock",
    "deploy/egress-allowlist.conf",
    "docker/Dockerfile.python-stdlib",
    "docker/standalone/Dockerfile.egress-proxy",
    "docker/standalone/Dockerfile.executor",
    "docker/standalone/Dockerfile.executor-r-base",
    "docker/standalone/Dockerfile.executor-r-omics",
    "docker/standalone/Dockerfile.fusion-api",
    "docker/standalone/Dockerfile.runtime",
    "omics_assistant/version.py",
    f"{LIBRARY}/catalog.json",
    "services/agent_runtime/app/main.py",
    "services/egress_proxy/app.py",
    "services/executor/app/main.py",
    "services/fusion_api/app/main.py",
    "services/fusion_web/package.json",
    "services/fusion_web/package-lock.json",
    "services/fusion_web/index.html",
    "services/fusion_web/src/main.tsx",
}
FORBIDDEN = {
    "biomni",
    "biomni.py",
    "biomni_env",
    "biomni_env.py",
    "biomni_runtime",
    "tutorials",
    "biomni_logo.png",
    "data_lake",
    "datalake",
    ".runtime",
    ".git",
    ".venv",
    ".ssh",
    ".aws",
    ".netrc",
    ".pypirc",
    "id_rsa",
    "id_ed25519",
    "workspace",
    "workspaces",
    ".omx",
    "__pycache__",
    "node_modules",
}


def check_member(name: str, *, workbench: bool = False) -> None:
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
        raise ValueError(f"Unsafe archive path: {name}")
    for index, part in enumerate(path.parts):
        token = part.lower()
        if workbench:
            if path.parts[: index + 1] == ("services", "fusion_web", "src", "components", "workspace"):
                continue
            if token in {"data", "logs", "scratch", "tmp"} or token.endswith(".jsonl"):
                raise ValueError(f"Forbidden archive member: {name}")
        if (
            token in FORBIDDEN
            or token.startswith((".env", "credentials", "secrets", "secret.", "private_key"))
            or token.endswith((".key", ".pem", ".p12", ".pfx", ".pyc"))
            or re.search(r"\.(db|sqlite3?)(?:$|[-.])", token)
        ):
            raise ValueError(f"Forbidden archive member: {name}")


def verify_workbench(path: Path) -> None:
    if path.name != f"{WORKBENCH}.zip":
        raise ValueError(f"Expected {WORKBENCH}.zip")
    seen = set()
    required = WORKBENCH_FILES.copy()
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(path) as archive:
        for item in archive.infolist():
            name = item.filename.removesuffix("/")
            parts = name.split("/")
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (
                item.orig_filename != item.filename
                or name in seen
                or not item.filename.startswith(f"{WORKBENCH}/")
                or any(part in {"", ".", ".."} for part in parts)
                or mode not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG)
            ):
                raise ValueError(f"Invalid workbench member: {item.filename}")
            seen.add(name)
            if item.filename == f"{WORKBENCH}/":
                continue
            relative = name.removeprefix(f"{WORKBENCH}/")
            if relative != ".env.example" or item.is_dir():
                check_member(relative, workbench=True)
            if not item.is_dir() and item.file_size:
                required.discard(relative)
        if required:
            raise ValueError(f"Missing or empty workbench files: {sorted(required)}")
        archive.extractall(folder)
        root = Path(folder) / WORKBENCH
        if (root / "omics_assistant/version.py").read_bytes() != (ROOT / "omics_assistant/version.py").read_bytes():
            raise ValueError("Unexpected workbench version")
        shutil.copyfile(root / ".env.example", root / ".env")
        for compose in COMPOSE_FILES:
            subprocess.run(["docker", "compose", "-f", compose, "config", "--quiet"], cwd=root, check=True)
    print(f"Verified {path.name} and both Compose configurations")


def check_dependencies(headers) -> None:
    # The verifier runs in the project's test environment. Keep its tooling out of the probes.
    from packaging.requirements import Requirement

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    if set(headers.get_all("Provides-Extra", [])) != set(extras) or set(extras) != {"runtime", "executor"}:
        raise ValueError("Provides-Extra does not match the runtime and executor services")
    expected = {Requirement(dep) for dep in project["dependencies"]}
    for extra, dependencies in extras.items():
        expected.update(Requirement(f'{dep}; extra == "{extra}"') for dep in dependencies)
    actual = {Requirement(dep) for dep in headers.get_all("Requires-Dist", [])}
    if actual != expected:
        raise ValueError(f"Requires-Dist mismatch: missing {expected - actual}, unexpected {actual - expected}")


def skill_files() -> dict[str, str]:
    """Pin archives and installed guides to the release manifest in the reviewed checkout."""
    name = f"{LIBRARY}/catalog.json"
    raw = (ROOT / name).read_bytes()
    files = {name: hashlib.sha256(raw).hexdigest()}
    ids = set()
    for doc in json.loads(raw)["documents"]:
        sid = doc["id"]
        path = PurePosixPath(doc["path"])
        if (
            sid in ids
            or len(path.parts) != 3
            or path.parts[-2:] != (sid, "SKILL.md")
            or doc.get("source", {}).get("origin") != "original"
        ):
            raise ValueError(f"Invalid release guide: {sid}")
        ids.add(sid)
        check_member(str(path))
        files[f"{LIBRARY}/{path}"] = doc["sha256"]
        for ref in doc.get("references", []):
            relative = ref["path"]
            check_member(relative)
            if not re.fullmatch(r"references/[a-z0-9-]+\.md", relative):
                raise ValueError(f"Invalid reference: {relative}")
            files[f"{LIBRARY}/{path.parent}/{relative}"] = ref["sha256"]
    if not ids:
        raise ValueError("Empty release catalog")
    return files


def expected_files(*, wheel: bool, require_web: bool) -> set[str]:
    required = {
        "omics_assistant/__init__.py",
        "omics_assistant/skills/library/catalog.json",
        "services/__init__.py",
        "services/agent_runtime/app/main.py",
        "services/fusion_api/app/main.py",
        "services/executor/app/main.py",
        "services/egress_proxy/app.py",
        "services/skill_catalog.py",
        "services/fusion_api/app/protocol_catalog/scripts/count_inputs.py",
        "services/fusion_api/app/protocol_catalog/scripts/dual_engine_deg_stage2.R",
    }
    required.update(skill_files())
    required.update(path.relative_to(ROOT).as_posix() for path in (ROOT / "services").glob("*.py"))
    for package in (
        "omics_assistant",
        "services/agent_runtime",
        "services/fusion_api",
        "services/executor",
        "services/egress_proxy",
    ):
        required.update(path.relative_to(ROOT).as_posix() for path in (ROOT / package).rglob("*.py"))
    if wheel:
        required.update(f"{DIST_INFO}/{name}" for name in ("METADATA", "WHEEL", "RECORD", "top_level.txt"))
    else:
        required.update({"README.md", "MANIFEST.in", "pyproject.toml", "uv.lock", "PKG-INFO", "setup.cfg"})
        required.update(path.relative_to(ROOT).as_posix() for path in (ROOT / "tests").glob("test*.py"))
        required.add("tests/execution_events.py")
        for name in ("PKG-INFO", "SOURCES.txt", "dependency_links.txt", "requires.txt", "top_level.txt"):
            required.add(f"omics_assistant.egg-info/{name}")
    if require_web or (ROOT / WEB).is_dir():
        required.update({f"{WEB}/index.html", WEB_NOTICES})
        required.update(path.relative_to(ROOT).as_posix() for path in (ROOT / WEB).rglob("*") if path.is_file())
    licenses = f"{DIST_INFO}/licenses/" if wheel else ""
    required.update(licenses + name for name in ("LICENSE", "NOTICE"))
    return required


def check_contents(files: set[str], metadata: bytes, *, wheel: bool, require_web: bool) -> None:
    headers = BytesParser().parsebytes(metadata, headersonly=True)
    if headers["Name"] != "omics-assistant" or headers["Version"] != VERSION:
        raise ValueError("Unexpected distribution name or version")
    if not headers.get_payload().strip():
        raise ValueError("Missing README in release metadata")
    for dependency in headers.get_all("Requires-Dist", []):
        if re.match(r"biomni(?:[-_.]env)?(?:\W|$)", dependency, re.I):
            raise ValueError("Upstream dependency in release metadata")
    if require_web or any(name.startswith(f"{WEB}/") for name in files):
        if not any(name.startswith(f"{WEB}/assets/") and name.endswith(".js") for name in files):
            raise ValueError("Missing SPA JavaScript")
    required = expected_files(wheel=wheel, require_web=require_web)
    if missing := required - files:
        raise ValueError(f"Missing release files: {sorted(missing)}")
    if unexpected := files - required:
        kind = "wheel" if wheel else "sdist"
        raise ValueError(f"Unexpected {kind} files: {sorted(unexpected)}")
    check_dependencies(headers)


def check_web_asset(name: str, content: bytes) -> None:
    source = ROOT / name
    if not source.is_file() or source.is_symlink() or source.read_bytes() != content:
        raise ValueError(f"Web assets differ from the validated build: {name}")
    if name == WEB_NOTICES and not all(
        marker in content for marker in (b"## react - ", b"## KaTeX fonts", b"SIL OPEN FONT LICENSE")
    ):
        raise ValueError("Missing web license text")


def check_archive(path: Path, *, require_web: bool = False) -> None:
    files = set()
    skills = skill_files()
    wheel = path.suffix == ".whl"
    if wheel:
        with zipfile.ZipFile(path) as archive:
            for item in archive.infolist():
                check_member(item.filename)
                if stat.S_ISLNK(item.external_attr >> 16) or item.filename in files:
                    raise ValueError(f"Invalid wheel member: {item.filename}")
                if not item.is_dir():
                    files.add(item.filename)
                    if item.filename.startswith(f"{WEB}/"):
                        check_web_asset(item.filename, archive.read(item))
                    if (
                        item.filename in skills
                        and hashlib.sha256(archive.read(item)).hexdigest() != skills[item.filename]
                    ):
                        raise ValueError(f"Changed skill asset: {item.filename}")
            metadata = archive.read(f"{DIST_INFO}/METADATA")
            notice = archive.read(f"{DIST_INFO}/licenses/NOTICE")
            license_text = archive.read(f"{DIST_INFO}/licenses/LICENSE")
    else:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                check_member(member.name)
                if not member.name.startswith(f"{STEM}/") and member.name != STEM:
                    raise ValueError(f"Unexpected sdist root: {member.name}")
                if member.isdir():
                    continue
                relative = member.name.removeprefix(f"{STEM}/")
                if not member.isfile() or relative in files:
                    raise ValueError(f"Invalid sdist member: {relative}")
                files.add(relative)
                if relative.startswith(f"{WEB}/"):
                    check_web_asset(relative, archive.extractfile(member).read())
                if (
                    relative in skills
                    and hashlib.sha256(archive.extractfile(member).read()).hexdigest() != skills[relative]
                ):
                    raise ValueError(f"Changed skill asset: {relative}")
            metadata = archive.extractfile(f"{STEM}/PKG-INFO").read()
            notice = archive.extractfile(f"{STEM}/NOTICE").read()
            license_text = archive.extractfile(f"{STEM}/LICENSE").read()
    check_contents(files, metadata, wheel=wheel, require_web=require_web)
    if b"Apache License" not in license_text or license_text != (ROOT / "LICENSE").read_bytes():
        raise ValueError("Missing or changed project license")
    if b"Biomni" not in notice or notice != (ROOT / "NOTICE").read_bytes():
        raise ValueError("Missing or changed upstream attribution")


def probe(service: str, root: Path) -> None:
    """Only the source probe receives explicit development dependency paths."""
    if service == "source":
        sys.path[:0] = [str(root), *sys.argv[4:]]
    else:
        if Path(sys.prefix) != root or sys.prefix == sys.base_prefix:
            raise RuntimeError(f"Unexpected wheel environment: {sys.prefix}")
        root = Path(sysconfig.get_path("purelib")).resolve()

    class BlockUpstream:
        def find_spec(self, fullname, path=None, target=None):
            if fullname in {"biomni", "biomni_env"}:
                raise RuntimeError(f"Attempted upstream import: {fullname}")

    sys.meta_path.insert(0, BlockUpstream())
    import omics_assistant
    import services

    for package in (omics_assistant, services):
        if Path(package.__file__).resolve().parent != root / package.__name__:
            raise RuntimeError(f"Unexpected import origin: {package.__file__}")
    if omics_assistant.__version__ != VERSION:
        raise RuntimeError("Incorrect package version")

    def check_routes(app, required):
        if missing := required - app.openapi()["paths"].keys():
            raise RuntimeError(f"Missing {app.title} paths: {missing}")

    if service in {"source", "api"}:
        import services.egress_proxy.app
        from services.fusion_api.app.main import app as api
        from services.fusion_api.app.protocol_catalog import PROTOCOL_CATALOG, stage_scripts

        check_routes(api, {"/health", "/api/v1/sessions", "/api/v1/skills"})
        for protocol in PROTOCOL_CATALOG:
            if not all(code.strip() for _, code in stage_scripts(protocol["id"])):
                raise RuntimeError(f"Empty protocol: {protocol['id']}")
    if service in {"source", "runtime"}:
        from services.agent_runtime.app.main import app as runtime

        check_routes(runtime, {"/health", "/sessions"})
        check_skills()
    if service in {"source", "executor"}:
        from services.executor.app.main import app as executor

        check_routes(executor, {"/health", "/execute"})


def check_skills() -> None:
    from services.agent_runtime.app.native_agent.skills import SkillRegistry
    from services.skill_catalog import DEFAULT_SKILL_DIR

    view, _ = SkillRegistry().build_run_view()
    expected = skill_files()
    for name, digest in expected.items():
        installed = DEFAULT_SKILL_DIR / PurePosixPath(name).relative_to(LIBRARY)
        if installed.is_symlink() or hashlib.sha256(installed.read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"Skill asset mismatch: {name}")
    if set(view.documents) != {PurePosixPath(p).parent.name for p in expected if p.endswith("/SKILL.md")}:
        raise RuntimeError("Unexpected embedded skills")
    for skill, document in view.documents.items():
        _, provenance = view.read(skill)
        if document["metadata"]["provenance_status"] != "recorded" or not provenance:
            raise RuntimeError(f"Invalid skill: {skill}")


def verify_imports(root: Path, service: str = "source") -> None:
    if service == "source":
        # Disable editable .pth files while testing the checkout.
        command = [sys.executable, "-I", "-S", "-B"]
        dependencies = sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib")})
    else:
        command = [str(root / "bin/python"), "-I", "-B"]
        dependencies = []
    with tempfile.TemporaryDirectory() as work:
        env = {
            "PATH": os.defpath,
            "HOME": work,
            "BIOMNI_AUTH_MODE": "disabled",
            "BIOMNI_ALLOW_MEMORY_STORAGE": "1",
            "BIOMNI_FUSION_DB_PATH": "",
            "BIOMNI_WORKSPACE_ROOT": f"{work}/workspace",
            "BIOMNI_ENVS_ROOT": f"{work}/envs",
            "OPENBLAS_NUM_THREADS": "1",
        }
        subprocess.run(
            [*command, str(Path(__file__).resolve()), "--probe", service, str(root.resolve()), *dependencies],
            cwd=work,
            env=env,
            check=True,
        )


def verify_wheel(wheel: Path) -> None:
    with tempfile.TemporaryDirectory() as work:
        constraints = Path(work) / "constraints.txt"
        subprocess.run(
            [
                "uv",
                "export",
                "--frozen",
                "--offline",
                "--no-config",
                "--no-dev",
                "--all-extras",
                "--no-emit-project",
                "--no-hashes",
                "--quiet",
                "--output-file",
                str(constraints),
            ],
            cwd=ROOT,
            check=True,
        )
        for service in ("api", "runtime", "executor"):
            with tempfile.TemporaryDirectory(dir=work) as folder:
                target = Path(folder) / service
                # Frozen sync can use cached wheels even when the registry metadata isn't cached.
                extras = [] if service == "api" else ["--extra", service]
                subprocess.run(
                    [
                        "uv",
                        "sync",
                        "--offline",
                        "--no-config",
                        "--frozen",
                        "--no-install-project",
                        "--no-dev",
                        "--python",
                        sys.executable,
                        *extras,
                    ],
                    cwd=ROOT,
                    env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(target)},
                    check=True,
                )
                # Re-resolve from the wheel alone and prune anything outside its declared closure.
                extra = "" if service == "api" else f"[{service}]"
                subprocess.run(
                    [
                        "uv",
                        "pip",
                        "install",
                        "--exact",
                        "--offline",
                        "--no-config",
                        "--python",
                        str(target / "bin/python"),
                        "--constraints",
                        str(constraints),
                        f"omics-assistant{extra} @ {wheel.as_uri()}",
                    ],
                    cwd=work,
                    check=True,
                )
                verify_imports(target, service)
                print(f"Verified wheel {service} entry point")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--workbench", action="store_true", help="Check the full workbench ZIP")
    parser.add_argument("--require-web", action="store_true", help="Require the built SPA in both archives")
    args = parser.parse_args()
    if args.workbench:
        verify_workbench(args.path)
        return
    directory = args.path.resolve()
    wheels = list(directory.glob("*.whl"))
    sources = list(directory.glob("*.tar.gz"))
    if len(wheels) != 1 or sources != [directory / f"{STEM}.tar.gz"] or not wheels[0].name.startswith(f"{STEM}-"):
        raise ValueError(f"Expected one {STEM} wheel and sdist in {directory}")
    for artifact in sources + wheels:
        check_archive(artifact, require_web=args.require_web)
    verify_imports(ROOT)
    verify_wheel(wheels[0])
    print(f"Verified {STEM} source, wheel and sdist")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        probe(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
