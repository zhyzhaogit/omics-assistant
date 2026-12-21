"""Pure-stdlib persistent Python worker process for the executor service."""

from __future__ import annotations

import contextlib
import io
import os
import site
import sys
from pathlib import Path
from typing import Any

WORKER_THREAD_DEFAULTS = {
    "MPLBACKEND": "Agg",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1",
    "VECLIB_MAXIMUM_THREADS": "1",
}

_WORKER_ENV_ALLOWLIST = {
    "PATH",
    "PYTHONPATH",
    "LANG",
    "LC_ALL",
    "BIOMNI_TOOLUNIVERSE_COMMAND",
    "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS",
    "BIOMNI_MCP_SERVERS",
    "BIOMNI_MCP_CONFIG_PATH",
    *WORKER_THREAD_DEFAULTS,
}


def find_overlay_site_packages(overlay_venv: str | Path) -> Path | None:
    """Locate the site-packages directory inside an overlay virtual environment."""
    venv_path = Path(overlay_venv)
    versioned = venv_path / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
    if versioned.is_dir():
        return versioned
    lib_dir = venv_path / "lib"
    if lib_dir.is_dir():
        candidates = sorted(path for path in lib_dir.glob("python*/site-packages") if path.is_dir())
        if candidates:
            return candidates[0]
    windows_path = venv_path / "Lib" / "site-packages"
    if windows_path.is_dir():
        return windows_path
    return None


def activate_overlay_venv(
    overlay_venv: str | Path | None = None,
    overlay_site_packages: str | Path | None = None,
) -> Path | None:
    """Prepend overlay site-packages (with .pth processing) and expose VIRTUAL_ENV/PATH."""
    venv_path = Path(overlay_venv) if overlay_venv else None
    site_pkg = (
        Path(overlay_site_packages)
        if overlay_site_packages
        else (find_overlay_site_packages(venv_path) if venv_path else None)
    )
    if site_pkg is not None and site_pkg.is_dir():
        resolved_site = str(site_pkg)
        before = set(sys.path)
        site.addsitedir(resolved_site)
        added = [entry for entry in sys.path if entry not in before]
        prioritized: list[str] = []
        for entry in (resolved_site, *added):
            if entry not in prioritized:
                prioritized.append(entry)
        remaining = [entry for entry in sys.path if entry not in prioritized]
        sys.path[:] = [*prioritized, *remaining]
    if venv_path is not None:
        os.environ["VIRTUAL_ENV"] = str(venv_path)
        bin_dir = str(venv_path / "bin")
        current_path = os.environ.get("PATH", "")
        path_parts = [part for part in current_path.split(os.pathsep) if part and part != bin_dir]
        os.environ["PATH"] = os.pathsep.join([bin_dir, *path_parts])
    return site_pkg


def _worker(
    connection: Any,
    identity: tuple[int, int] | None = None,
    overlay_venv: str | None = None,
    overlay_site_packages: str | None = None,
) -> None:
    os.setsid()
    if identity:
        # Spawned, with no control-plane descriptors or journal objects. Drop
        # all privileges before readiness and before receiving submitted code.
        os.setgroups([])
        os.setgid(identity[1])
        os.setuid(identity[0])
        os.umask(0o077)
        environment = {
            key: value for key, value in os.environ.items() if key in _WORKER_ENV_ALLOWLIST
        }
        os.environ.clear()
        os.environ.update(environment)
    os.environ.setdefault("PYTHONPATH", str(Path(__file__).resolve().parents[3]))
    for key, default in WORKER_THREAD_DEFAULTS.items():
        os.environ.setdefault(key, default)
    if overlay_venv or overlay_site_packages:
        activate_overlay_venv(overlay_venv, overlay_site_packages)
    connection.send({"type": "ready", "pid": os.getpid(), "pgid": os.getpgrp()})
    namespace: dict[str, Any] = {"__name__": "__biomni_session__"}
    while True:
        try:
            command = connection.recv()
        except EOFError:
            break
        if command.get("type") == "close":
            break
        previous_run_id = os.environ.get("BIOMNI_RUN_ID")
        if command.get("run_id"):
            os.environ["BIOMNI_RUN_ID"] = str(command["run_id"])
        stdout = io.StringIO()
        stderr = io.StringIO()
        exit_code = 0
        previous_cwd = os.getcwd()
        try:
            os.chdir(command["workspace"])
            if identity:
                os.environ.update(HOME=command["workspace"], TMPDIR=command["workspace"])
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    exec(command["code"], namespace)
                except Exception as exc:
                    exit_code = 1
                    print(f"{type(exc).__name__}: {exc}", file=stderr)
        finally:
            if previous_run_id is None:
                os.environ.pop("BIOMNI_RUN_ID", None)
            else:
                os.environ["BIOMNI_RUN_ID"] = previous_run_id
            os.chdir(previous_cwd)
        try:
            connection.send({"stdout": stdout.getvalue(), "stderr": stderr.getvalue(), "exit_code": exit_code})
        except (BrokenPipeError, EOFError, OSError):
            break
