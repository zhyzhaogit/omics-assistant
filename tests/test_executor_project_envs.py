from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from urllib import error as urllib_error

import pytest
from fastapi.testclient import TestClient

from services.executor.app import env_manager as env_mod
from services.executor.app import main as executor_main
from services.executor.app import python_worker
from services.executor.app.env_manager import (
    EnvLockBusyError,
    EnvQuotaExceededError,
    EnvValidationError,
    ProjectEnvManager,
    clamp_timeout_seconds,
    validate_env_id,
    validate_packages,
)
from services.executor.app.main import create_app

if TYPE_CHECKING:
    from services.executor.app.sessions import SessionRegistry


def _write_fake_dist(
    site_packages: Path, name: str, version: str, *, module_name: str | None = None, code: str | None = None
) -> None:
    site_packages.mkdir(parents=True, exist_ok=True)
    dist_info = site_packages / f"{name.replace('-', '_')}-{version}.dist-info"
    dist_info.mkdir(parents=True, exist_ok=True)
    (dist_info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    if module_name is not None and code is not None:
        (site_packages / f"{module_name}.py").write_text(code, encoding="utf-8")


def _write_fake_r_pkg(r_lib: Path, name: str, version: str) -> None:
    pkg_dir = r_lib / name
    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "DESCRIPTION").write_text(f"Package: {name}\nVersion: {version}\n", encoding="utf-8")


def _overlay_site_packages(env_dir: Path) -> Path:
    return env_dir / "python" / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"


def test_python_worker_has_no_fastapi_or_pydantic_imports():
    script = (
        "import sys; "
        "import services.executor.app.python_worker; "
        "assert 'fastapi' not in sys.modules; "
        "assert 'pydantic' not in sys.modules; "
        "print('isolated-ok')"
    )
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert completed.stdout.strip() == "isolated-ok"


@pytest.mark.parametrize("env_id", ["proj-default", "A", "proj_1.2-beta", "a" * 128])
def test_validate_env_id_accepts_valid_ids(env_id):
    assert validate_env_id(env_id) == env_id


@pytest.mark.parametrize(
    "env_id",
    ["", "-bad", "_bad", ".bad", "a/b", "a..b", "a\\b", "a b", "a\n", "a" * 129, "../escape"],
)
def test_validate_env_id_rejects_invalid_ids(env_id):
    with pytest.raises(EnvValidationError):
        validate_env_id(env_id)


@pytest.mark.parametrize(
    "spec",
    [
        "numpy",
        "scikit-learn>=1.3,<2.0",
        "scanpy[leiden,neighbors]>=1.9.0",
        "torch==2.3.1+cpu",
        "PyYAML~=6.0.1",
        "pkg===1.0.0",
        "pkg!=1.2.0",
    ],
)
def test_validate_python_packages_accepts_valid_specs(spec):
    assert validate_packages("python", [spec], source="pypi") == [spec]


@pytest.mark.parametrize(
    "spec",
    [
        "",
        "-r requirements.txt",
        "--index-url=https://evil.example",
        "http://example.com/pkg.whl",
        "https://example.com/pkg.whl",
        "git+https://github.com/org/repo.git",
        "file:///tmp/pkg",
        "./local-pkg",
        "../escape",
        "numpy; rm -rf /",
        "numpy && id",
        "numpy pandas",
        "numpy\n",
        "pkg..name",
    ],
)
def test_validate_python_packages_rejects_unsafe_specs(spec):
    with pytest.raises(EnvValidationError):
        validate_packages("python", [spec])


@pytest.mark.parametrize("spec", ["ggplot2", "DESeq2", "data.table", "R6"])
def test_validate_r_packages_accepts_valid_names(spec):
    assert validate_packages("r", [spec], source="cran") == [spec]


@pytest.mark.parametrize(
    "spec",
    [
        "",
        "-e",
        "--vanilla",
        "owner/repo",
        "https://example.com/pkg.tar.gz",
        "pkg;system('id')",
        "pkg\n",
        "1abc",
        "a..b",
    ],
)
def test_validate_r_packages_rejects_unsafe_names(spec):
    with pytest.raises(EnvValidationError):
        validate_packages("r", [spec], source="bioconductor")


def test_validate_packages_limits_and_sources():
    with pytest.raises(EnvValidationError):
        validate_packages("python", [])
    with pytest.raises(EnvValidationError):
        validate_packages("python", [f"pkg{i}" for i in range(21)])
    with pytest.raises(EnvValidationError):
        validate_packages("python", ["numpy"], source="cran")
    with pytest.raises(EnvValidationError):
        validate_packages("r", ["ggplot2"], source="pypi")
    assert validate_packages("python", ["numpy", "numpy", "scipy"]) == ["numpy", "scipy"]
    assert clamp_timeout_seconds(1) == 30
    assert clamp_timeout_seconds(300) == 300
    assert clamp_timeout_seconds(9999) == 600


def test_execute_request_rejects_invalid_env_id(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path), envs_root=str(tmp_path / "envs")))
    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "print(1)",
            "workspace_path": str(workspace),
            "env_id": "bad..id",
        },
    )
    assert response.status_code == 422


def test_python_overlay_install_manifest_atomicity_and_inspection(tmp_path, monkeypatch):
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root)
    commands: list[tuple[list[str], dict[str, str]]] = []
    replace_calls: list[tuple[str, str]] = []
    original_replace = os.replace

    def spy_replace(src, dst):
        replace_calls.append((str(src), str(dst)))
        return original_replace(src, dst)

    def fake_which(name):
        return "/usr/local/bin/uv" if name == "uv" else None

    def fake_run(command, *, env, cwd, timeout_seconds):
        commands.append((command, env))
        if command[1] == "venv":
            venv_dir = Path(command[-1])
            (venv_dir / "pyvenv.cfg").write_text("include-system-site-packages = true\n", encoding="utf-8")
            (venv_dir / "bin").mkdir(parents=True, exist_ok=True)
            (venv_dir / "bin" / "python").write_text("", encoding="utf-8")
        else:
            site_pkg = _overlay_site_packages(envs_root / "proj-alpha")
            _write_fake_dist(site_pkg, "scikit-learn", "1.5.2")
            _write_fake_dist(site_pkg, "joblib", "1.4.2")
        return "installed ok\n", "", 0, False

    monkeypatch.setattr(env_mod.shutil, "which", fake_which)
    monkeypatch.setattr(manager, "_run_subprocess", fake_run)
    monkeypatch.setattr(env_mod.os, "replace", spy_replace)

    recycled: list[str] = []
    result = manager.install_packages(
        "proj-alpha",
        ecosystem="python",
        packages=["scikit_learn>=1.5"],
        source="pypi",
        timeout_seconds=15,
        recycle_fn=lambda env_id: recycled.append(env_id) or 2,
    )

    assert result["ok"] is True
    assert result["exit_code"] == 0
    assert result["timed_out"] is False
    assert result["workers_recycled"] == 2
    assert recycled == ["proj-alpha"]
    assert result["requested"] == ["scikit_learn>=1.5"]
    assert result["installed"] == [
        {"name": "joblib", "version": "1.4.2", "requested": False},
        {"name": "scikit-learn", "version": "1.5.2", "requested": True},
    ]
    assert result["disk_bytes"] > 0

    venv_cmd, venv_env = commands[0]
    assert venv_cmd[:4] == ["/usr/local/bin/uv", "venv", "--system-site-packages", "--python"]
    assert venv_env["UV_CACHE_DIR"] == str(envs_root / ".cache" / "uv")

    install_cmd, _ = commands[1]
    assert install_cmd[:7] == [
        "/usr/local/bin/uv",
        "pip",
        "install",
        "--python",
        str(envs_root / "proj-alpha" / "python" / "bin" / "python"),
        "--cache-dir",
        str(envs_root / ".cache" / "uv"),
    ]
    assert install_cmd[-2:] == ["--", "scikit_learn>=1.5"]
    assert any(dst.endswith("python_manifest.json") and ".tmp" in src for src, dst in replace_calls)

    listing = manager.get_packages("proj-alpha")
    assert listing["python"]["generation"] == 1
    assert listing["python"]["ready"] is True
    assert listing["r"]["generation"] == 0
    assert listing["disk_limit_bytes"] == manager.max_env_bytes
    assert listing["updated_at"] is not None

    # Failed install must not pollute requested or increment generation.
    monkeypatch.setattr(manager, "_run_subprocess", lambda *_a, **_k: ("", "boom\n", 1, False))
    failed = manager.install_packages(
        "proj-alpha",
        ecosystem="python",
        packages=["nonexistent-pkg"],
        recycle_fn=lambda _env_id: 99,
    )
    assert failed["ok"] is False
    assert failed["exit_code"] == 1
    assert failed["workers_recycled"] == 0
    after_fail = manager.get_packages("proj-alpha")
    assert after_fail["python"]["generation"] == 1
    assert after_fail["python"]["requested"] == ["scikit_learn>=1.5"]


def test_lock_contention_returns_409(tmp_path):
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root)
    lock_file = manager.lock_path("proj-busy", "python")
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(EnvLockBusyError):
            manager.install_packages("proj-busy", ecosystem="python", packages=["humanize"])
        client = TestClient(create_app(workspace_root=str(tmp_path), envs_root=str(envs_root)))
        resp = client.post("/envs/proj-busy/packages", json={"ecosystem": "python", "packages": ["humanize"]})
        assert resp.status_code == 409
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def test_disk_quota_exceeded_returns_507_and_ignores_symlinks(tmp_path):
    envs_root = tmp_path / "envs"
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x" * 1000)
    env_dir = envs_root / "proj-full"
    env_dir.mkdir(parents=True)
    (env_dir / "data.bin").write_bytes(b"x" * 100)
    (env_dir / "link.bin").symlink_to(outside)

    manager = ProjectEnvManager(envs_root=envs_root, max_env_bytes=100)
    assert manager.disk_bytes("proj-full") == 100
    with pytest.raises(EnvQuotaExceededError):
        manager.install_packages("proj-full", ecosystem="python", packages=["humanize"])

    client = TestClient(create_app(workspace_root=str(tmp_path), envs_root=str(envs_root), max_env_bytes=100))
    resp = client.post("/envs/proj-full/packages", json={"ecosystem": "python", "packages": ["humanize"]})
    assert resp.status_code == 507


def test_r_install_uses_env_vars_handles_bioc_and_require_namespace_failure(tmp_path, monkeypatch):
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root)
    captured: list[tuple[list[str], dict[str, str]]] = []

    def fake_which(name):
        return "/usr/bin/Rscript" if name == "Rscript" else None

    def fake_ok_run(command, *, env, cwd, timeout_seconds):
        captured.append((command, env))
        assert "DESeq2" not in " ".join(command)
        assert "BiocManager::install" in command[-1]
        assert "packagemanager.posit.co/cran/__linux__/trixie/latest" in command[-1]
        assert "packagemanager.posit.co/bioconductor/__linux__/trixie/latest/packages/3.21/bioc" in command[-1]
        assert "requireNamespace" in command[-1]
        assert "HTTPUserAgent" in command[-1]
        assert json.loads(env["BIOMNI_R_PACKAGES_JSON"]) == ["DESeq2"]
        assert env["BIOMNI_R_SOURCE"] == "bioconductor"
        assert env["BIOMNI_R_LIB"] == str(envs_root / "proj-r" / "r")
        assert env["R_LIBS_USER"] == str(envs_root / "proj-r" / "r")
        return "installing...\n__BIOMNI_PKG__\tDESeq2\t1.46.0\n__BIOMNI_PKG__\tS4Vectors\t0.44.0\n", "", 0, False

    monkeypatch.setattr(env_mod.shutil, "which", fake_which)
    monkeypatch.setattr(manager, "_run_subprocess", fake_ok_run)

    res = manager.install_packages("proj-r", ecosystem="r", packages=["DESeq2"], source="bioconductor")
    assert res["ok"] is True
    assert "__BIOMNI_PKG__" not in res["stdout"]
    assert res["stdout"] == "installing...\n"
    assert res["installed"] == [
        {"name": "DESeq2", "version": "1.46.0", "requested": True},
        {"name": "S4Vectors", "version": "0.44.0", "requested": False},
    ]
    assert captured[0][0][:3] == ["/usr/bin/Rscript", "--vanilla", "-e"]

    # Simulate requireNamespace verification failure (non-zero exit from R script).
    monkeypatch.setattr(
        manager,
        "_run_subprocess",
        lambda *_a, **_k: ("", "Failed to verify installed R packages: badpkg\n", 1, False),
    )
    failed = manager.install_packages("proj-r", ecosystem="r", packages=["badpkg"], source="cran")
    assert failed["ok"] is False
    assert failed["exit_code"] == 1
    assert manager.get_packages("proj-r")["r"]["generation"] == 1
    assert manager.get_packages("proj-r")["r"]["requested"] == ["DESeq2"]

    # Verify DESCRIPTION-based fallback inspection when reported is omitted.
    _write_fake_r_pkg(envs_root / "proj-r" / "r", "pheatmap", "1.0.12")
    inspected = manager.inspect_r_packages("proj-r", ["pheatmap"])
    assert inspected == [{"name": "pheatmap", "version": "1.0.12", "requested": True}]


def test_install_subprocess_drops_privileges_when_root_and_kills_pgid_on_timeout(tmp_path, monkeypatch):
    envs_root = tmp_path / "envs"
    manager = ProjectEnvManager(envs_root=envs_root, identity=(1000, 1000))
    popen_kwargs: dict[str, object] = {}
    killed: list[tuple[int, int]] = []

    class FakeProcess:
        def __init__(self, cmd, **kwargs):
            popen_kwargs.update(kwargs)
            self.pid = 43210
            self.returncode = -9
            self.calls = 0

        def communicate(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired(cmd="uv", timeout=timeout)
            return "", "killed\n"

        def kill(self):
            return None

    monkeypatch.setattr(env_mod.os, "geteuid", lambda: 0)
    monkeypatch.setattr(env_mod.os, "chown", lambda *_a, **_k: None)
    monkeypatch.setattr(env_mod.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(env_mod.subprocess, "Popen", FakeProcess)

    out, err, rc, timed_out = manager._run_subprocess(["uv"], env={}, cwd=tmp_path, timeout_seconds=1)
    assert (out, err, rc, timed_out) == ("", "killed\n", -1, True)
    assert popen_kwargs["user"] == 1000
    assert popen_kwargs["group"] == 1000
    assert popen_kwargs["extra_groups"] == []
    assert popen_kwargs["start_new_session"] is True
    assert killed and killed[0][0] == 43210


def test_python_worker_overlay_precedence_pth_and_virtual_env(tmp_path):
    base_dir = tmp_path / "base_site"
    base_dir.mkdir()
    (base_dir / "overlay_demo_pkg.py").write_text("VALUE = 'base'\n", encoding="utf-8")

    overlay_venv = tmp_path / "envs" / "proj-a" / "python"
    overlay_site = overlay_venv / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    overlay_site.mkdir(parents=True)
    (overlay_site / "overlay_demo_pkg.py").write_text("VALUE = 'overlay'\n", encoding="utf-8")
    extra_dir = tmp_path / "pth_target"
    extra_dir.mkdir()
    (extra_dir / "pth_demo_pkg.py").write_text("PTH_VALUE = 'from-pth'\n", encoding="utf-8")
    (overlay_site / "extra.pth").write_text(f"{extra_dir}\n", encoding="utf-8")
    (overlay_venv / "bin").mkdir(parents=True)

    script = (
        "import os, sys; "
        f"sys.path.insert(0, {str(base_dir)!r}); "
        "from services.executor.app.python_worker import activate_overlay_venv; "
        f"activate_overlay_venv({str(overlay_venv)!r}, {str(overlay_site)!r}); "
        "import overlay_demo_pkg, pth_demo_pkg; "
        "assert overlay_demo_pkg.VALUE == 'overlay'; "
        "assert pth_demo_pkg.PTH_VALUE == 'from-pth'; "
        f"assert os.environ['VIRTUAL_ENV'] == {str(overlay_venv)!r}; "
        f"assert os.environ['PATH'].split(os.pathsep)[0] == {str(overlay_venv / 'bin')!r}; "
        "print('overlay-ok')"
    )
    completed = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert completed.stdout.strip() == "overlay-ok"
    assert python_worker.find_overlay_site_packages(overlay_venv) == overlay_site


def test_session_pool_isolates_by_env_workspace_and_generation_and_recycles(tmp_path):
    envs_root = tmp_path / "envs"
    ws1 = tmp_path / "ws1"
    ws2 = tmp_path / "ws2"
    ws1.mkdir()
    ws2.mkdir()
    site_a = _overlay_site_packages(envs_root / "proj-a")
    _write_fake_dist(site_a, "alpha-mod", "1.0.0", module_name="alpha_mod", code="TAG = 'proj-a'\n")

    app = create_app(workspace_root=str(tmp_path), envs_root=str(envs_root))
    with TestClient(app) as client:
        # Execute in proj-a with session_key="shared".
        r1 = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "import alpha_mod; x = alpha_mod.TAG; print(x)",
                "workspace_path": str(ws1),
                "session_key": "shared",
                "env_id": "proj-a",
            },
        )
        assert r1.status_code == 200
        assert r1.json()["stdout"].strip() == "proj-a"

        # Same session_key in proj-b must not see x or alpha_mod.
        r2 = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "import sys; print('x' in globals())",
                "workspace_path": str(ws1),
                "session_key": "shared",
                "env_id": "proj-b",
            },
        )
        assert r2.status_code == 200
        assert r2.json()["stdout"].strip() == "False"

        r2_import = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "import alpha_mod",
                "workspace_path": str(ws1),
                "session_key": "shared",
                "env_id": "proj-b",
            },
        )
        assert r2_import.json()["exit_code"] == 1
        assert "ModuleNotFoundError" in r2_import.json()["stderr"]

        # Same session_key + env_id in different workspace must not share namespace.
        r3 = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "print('x' in globals())",
                "workspace_path": str(ws2),
                "session_key": "shared",
                "env_id": "proj-a",
            },
        )
        assert r3.json()["stdout"].strip() == "False"

        # Streaming execute also respects env_id overlay.
        stream = client.post(
            "/execute/stream",
            json={
                "language": "python",
                "code": "import alpha_mod; print(alpha_mod.TAG)",
                "workspace_path": str(ws1),
                "session_key": "shared-stream",
                "env_id": "proj-a",
            },
        )
        assert stream.status_code == 200
        assert "proj-a" in stream.text
        assert "execution_completed" in stream.text

        # DELETE resets proj-a overlay, bumps generation, and recycles ONLY proj-a workers.
        deleted = client.delete("/envs/proj-a/packages?ecosystem=python")
        assert deleted.status_code == 200
        assert deleted.json() == {
            "env_id": "proj-a",
            "ecosystem": "python",
            "cleared": True,
            "workers_recycled": 3,
        }
        assert not (envs_root / "proj-a" / "python").exists()
        assert client.get("/envs/proj-a/packages").json()["python"]["generation"] == 1

        # proj-b worker is still alive.
        registry: SessionRegistry = app.state.executor_sessions
        assert len([key for key in registry._pool if key[2] == "proj-b"]) == 1
        assert len([key for key in registry._pool if key[2] == "proj-a"]) == 0


def test_r_forwarding_for_execute_install_and_delete(tmp_path, monkeypatch):
    envs_root = tmp_path / "envs"
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(executor_main.shutil, "which", lambda cmd: {"bash": "/bin/bash", "Rscript": None}.get(cmd))
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")

    recorded: list[tuple[str, str, dict | None, int]] = []

    class FakeResp:
        def __init__(self, body: dict):
            self._body = json.dumps(body).encode("utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return self._body

    def fake_urlopen(req, timeout):
        payload = json.loads(req.data.decode("utf-8")) if req.data else None
        recorded.append((req.get_method(), req.full_url, payload, timeout))
        if req.full_url.endswith("/execute"):
            return FakeResp({"language": "r", "profile_id": "r-base", "stdout": "ok\n", "stderr": "", "exit_code": 0})
        if req.get_method() == "POST" and req.full_url.endswith("/envs/proj-r/packages"):
            return FakeResp({"env_id": "proj-r", "ecosystem": "r", "ok": True, "exit_code": 0, "timed_out": False})
        if req.get_method() == "DELETE":
            return FakeResp({"env_id": "proj-r", "ecosystem": "r", "cleared": True, "workers_recycled": 0})
        raise AssertionError(f"Unexpected request: {req.get_method()} {req.full_url}")

    monkeypatch.setattr(executor_main.urllib_request, "urlopen", fake_urlopen)
    app = create_app(workspace_root=str(tmp_path), envs_root=str(envs_root))
    with TestClient(app) as client:
        # Execute R propagates env_id.
        exec_resp = client.post(
            "/execute",
            json={"language": "r", "code": "print(1)", "workspace_path": str(ws), "env_id": "proj-r"},
        )
        assert exec_resp.status_code == 200
        assert recorded[0][2]["env_id"] == "proj-r"

        # POST R install forwards with timeout_seconds + 30.
        inst_resp = client.post(
            "/envs/proj-r/packages",
            json={"ecosystem": "r", "packages": ["ggplot2"], "source": "cran", "timeout_seconds": 120},
        )
        assert inst_resp.status_code == 200
        assert recorded[1] == (
            "POST",
            "http://executor-r-base:8011/envs/proj-r/packages",
            {"ecosystem": "r", "packages": ["ggplot2"], "source": "cran", "timeout_seconds": 120},
            150,
        )

        # DELETE all clears python locally and forwards r cleanup.
        del_resp = client.delete("/envs/proj-r/packages?ecosystem=all")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"env_id": "proj-r", "ecosystem": "all", "cleared": True, "workers_recycled": 0}
        assert recorded[2][0:2] == ("DELETE", "http://executor-r-base:8011/envs/proj-r/packages?ecosystem=r")

        # Forwarded 409/507/422 errors preserve status codes instead of becoming 502.
        class _ErrorWithBody(urllib_error.HTTPError):
            def read(self):
                return b'{"detail":"busy"}'

        monkeypatch.setattr(
            executor_main.urllib_request,
            "urlopen",
            lambda req, timeout: (_ for _ in ()).throw(
                _ErrorWithBody(req.full_url, 409, "Conflict", hdrs=None, fp=None)
            ),
        )
        busy = client.post("/envs/proj-r/packages", json={"ecosystem": "r", "packages": ["ggplot2"]})
        assert busy.status_code == 409
        assert busy.json()["detail"] == "busy"


def test_r_execution_sets_r_libs_user_env(tmp_path):
    r_lib = tmp_path / "envs" / "proj-r" / "r"
    env = executor_main._execution_environment(tmp_path, "run-1", r_lib_dir=r_lib)
    assert env["R_LIBS_USER"] == str(r_lib)
    assert env["BIOMNI_RUN_ID"] == "run-1"
