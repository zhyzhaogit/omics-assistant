"""Pure-stdlib persistent Python worker process for the executor service."""

from __future__ import annotations

import contextlib
import os
import site
import sys
import traceback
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
    "BIOMNI_TOOLUNIVERSE_ENABLED",
    "BIOMNI_TOOLUNIVERSE_COMMAND",
    "BIOMNI_TOOLUNIVERSE_TIMEOUT_SECONDS",
    "BIOMNI_MCP_SERVERS",
    "BIOMNI_MCP_CONFIG_PATH",
    *WORKER_THREAD_DEFAULTS,
}

_DEFAULT_NO_PROXY = "localhost,127.0.0.1,executor,executor-r-base,biomni-runtime,fusion-api"


def _allow_science_egress() -> bool:
    return os.environ.get("BIOMNI_EXECUTOR_ALLOW_SCIENCE_EGRESS", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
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


_STREAM_FLUSH_BYTES = 4096
_DEFAULT_MAX_OUTPUT_BYTES = 1_000_000


class _BoundedPipeWriter:
    """Bounded pure-stdlib text writer that streams chunks over a Pipe connection."""

    encoding = "utf-8"

    def __init__(self, connection: Any, stream_name: str, max_bytes: int) -> None:
        self._connection = connection
        self._stream_name = stream_name
        self._max_bytes = max(1, int(max_bytes))
        self._bytes_sent = 0
        self._buffer: list[str] = []
        self._buffer_bytes = 0
        self._closed_pipe = False
        self.truncated = False

    def writable(self) -> bool:
        return True

    def isatty(self) -> bool:
        return False

    def write(self, text: str) -> int:
        if not text:
            return 0
        length = len(text)
        if self.truncated or self._closed_pipe:
            return length
        remaining = self._max_bytes - self._bytes_sent - self._buffer_bytes
        if remaining <= 0:
            self.truncated = True
            self.flush()
            return length
        encoded = text.encode("utf-8")
        if len(encoded) > remaining:
            partial = encoded[:remaining].decode("utf-8", errors="ignore")
            if partial:
                self._buffer.append(partial)
                self._buffer_bytes += len(partial.encode("utf-8"))
            self.truncated = True
            self.flush()
            return length
        self._buffer.append(text)
        self._buffer_bytes += len(encoded)
        if "\n" in text or self._buffer_bytes >= _STREAM_FLUSH_BYTES:
            self.flush()
        return length

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        if not self._buffer or self._closed_pipe:
            return
        chunk = "".join(self._buffer)
        self._buffer.clear()
        self._buffer_bytes = 0
        self._bytes_sent += len(chunk.encode("utf-8"))
        try:
            self._connection.send({"type": "stream", "stream": self._stream_name, "content": chunk})
        except (BrokenPipeError, EOFError, OSError):
            self._closed_pipe = True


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
        # umask 0o007 combined with SGID 0o2770 (tenant_uid:1000) keeps files
        # readable by fusion-api (gid=1000) while blocking all other tenants.
        allow_science_egress = _allow_science_egress()
        egress_proxy_url = os.environ.get("BIOMNI_EGRESS_PROXY_URL", "").strip()
        raw_http_proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or egress_proxy_url
        raw_https_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or egress_proxy_url
        raw_no_proxy = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or _DEFAULT_NO_PROXY
        os.setgroups([])
        os.setgid(identity[1])
        os.setuid(identity[0])
        os.umask(0o007)
        environment = {key: value for key, value in os.environ.items() if key in _WORKER_ENV_ALLOWLIST}
        if allow_science_egress and (raw_http_proxy or raw_https_proxy):
            if raw_http_proxy:
                environment["HTTP_PROXY"] = raw_http_proxy
                environment["http_proxy"] = raw_http_proxy
            if raw_https_proxy:
                environment["HTTPS_PROXY"] = raw_https_proxy
                environment["https_proxy"] = raw_https_proxy
            environment["NO_PROXY"] = raw_no_proxy
            environment["no_proxy"] = raw_no_proxy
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
        raw_limit = command.get("max_output_bytes")
        max_output_bytes = _DEFAULT_MAX_OUTPUT_BYTES if raw_limit is None else max(1, int(raw_limit))
        stdout = _BoundedPipeWriter(connection, "stdout", max_output_bytes)
        stderr = _BoundedPipeWriter(connection, "stderr", max_output_bytes)
        exit_code = 0
        previous_cwd = os.getcwd()
        try:
            os.chdir(command["workspace"])
            if identity:
                os.environ.update(HOME=command["workspace"], TMPDIR=command["workspace"])
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    exec(command["code"], namespace)
                except SystemExit as exc:
                    if exc.code is None:
                        exit_code = 0
                    elif isinstance(exc.code, bool):
                        exit_code = int(exc.code)
                    elif isinstance(exc.code, int):
                        exit_code = exc.code
                    else:
                        exit_code = 1
                        print(str(exc.code), file=stderr)
                except Exception:
                    exit_code = 1
                    stderr.write(traceback.format_exc(limit=8))
        finally:
            stdout.flush()
            stderr.flush()
            if previous_run_id is None:
                os.environ.pop("BIOMNI_RUN_ID", None)
            else:
                os.environ["BIOMNI_RUN_ID"] = previous_run_id
            os.chdir(previous_cwd)
        try:
            connection.send(
                {
                    "type": "result",
                    "exit_code": exit_code,
                    "stdout_truncated": stdout.truncated,
                    "stderr_truncated": stderr.truncated,
                }
            )
        except (BrokenPipeError, EOFError, OSError):
            break
