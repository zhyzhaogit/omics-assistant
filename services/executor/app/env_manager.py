"""Per-project mutable Python and R overlay environment manager."""

from __future__ import annotations

import fcntl
import importlib.metadata
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from services.executor.app.python_worker import find_overlay_site_packages

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

DEFAULT_ENVS_ROOT = "/app/envs"
DEFAULT_MAX_ENV_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_PACKAGES_PER_REQUEST = 20
DEFAULT_INSTALL_TIMEOUT_SECONDS = 300
MIN_INSTALL_TIMEOUT_SECONDS = 30
MAX_INSTALL_TIMEOUT_SECONDS = 600
MAX_INSTALL_OUTPUT_BYTES = 200_000

P3M_CRAN_URL = "https://packagemanager.posit.co/cran/__linux__/trixie/latest"
P3M_BIOC_URL = "https://packagemanager.posit.co/bioconductor/__linux__/trixie/latest/packages/3.21/bioc"

ENV_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
PYTHON_PACKAGE_RE = re.compile(
    r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,100}"
    r"(\[[A-Za-z0-9._,-]{1,64}\])?"
    r"(([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40}(,([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40})*)?\Z"
)
R_PACKAGE_RE = re.compile(r"\A[A-Za-z][A-Za-z0-9.]{0,99}\Z")
_PYTHON_NAME_RE = re.compile(r"\A([A-Za-z0-9][A-Za-z0-9._-]*)")
_PEP503_SEPARATOR_RE = re.compile(r"[-_.]+")
_R_PKG_MARKER = "__BIOMNI_PKG__\t"

_R_INSTALL_SCRIPT = f"""
options(
  HTTPUserAgent = sprintf(
    "R/%s R (%s)",
    getRversion(),
    paste(getRversion(), R.version["platform"], R.version["arch"], R.version["os"])
  ),
  repos = c(
    CRAN = "{P3M_CRAN_URL}",
    BioCsoft = "{P3M_BIOC_URL}"
  ),
  BiocManager.check_repositories = FALSE
)
lib <- Sys.getenv("BIOMNI_R_LIB")
if (!nzchar(lib)) stop("BIOMNI_R_LIB is empty")
dir.create(lib, recursive = TRUE, showWarnings = FALSE)
.libPaths(c(lib, .libPaths()))
raw_json <- Sys.getenv("BIOMNI_R_PACKAGES_JSON")
src <- Sys.getenv("BIOMNI_R_SOURCE", "cran")
if (!nzchar(raw_json)) stop("BIOMNI_R_PACKAGES_JSON is empty")
tokens <- regmatches(raw_json, gregexpr('"[A-Za-z][A-Za-z0-9.]*"', raw_json))[[1]]
pkgs <- gsub('^"|"$', '', tokens)
if (length(pkgs) == 0) stop("No valid R packages provided")
if (identical(src, "bioconductor")) {{
  if (!requireNamespace("BiocManager", quietly = TRUE)) {{
    install.packages("BiocManager", lib = lib, repos = "{P3M_CRAN_URL}")
  }}
  BiocManager::install(pkgs, lib = lib, ask = FALSE, update = FALSE)
}} else {{
  install.packages(pkgs, lib = lib, dependencies = TRUE)
}}
missing_pkgs <- pkgs[!vapply(pkgs, function(p) requireNamespace(p, lib.loc = lib, quietly = TRUE), logical(1))]
if (length(missing_pkgs) > 0) {{
  message(paste("Failed to verify installed R packages:", paste(missing_pkgs, collapse = ", ")))
  quit(status = 1, save = "no")
}}
inst <- installed.packages(lib.loc = lib)[, c("Package", "Version"), drop = FALSE]
if (nrow(inst) > 0) {{
  for (i in seq_len(nrow(inst))) {{
    cat(sprintf("{_R_PKG_MARKER}%s\\t%s\\n", inst[i, "Package"], inst[i, "Version"]))
  }}
}}
"""


class EnvValidationError(ValueError):
    """Raised for invalid env_id, ecosystem, source, or package specifications."""


class EnvLockBusyError(RuntimeError):
    """Raised when an install/reset lock for an environment ecosystem is already held."""


class EnvQuotaExceededError(RuntimeError):
    """Raised when an environment already exceeds or reaches its disk quota."""


def validate_env_id(env_id: str) -> str:
    """Validate env_id strictly against Contract A."""
    if not isinstance(env_id, str) or "/" in env_id or "\\" in env_id or ".." in env_id:
        raise EnvValidationError("Invalid env_id")
    if not ENV_ID_RE.fullmatch(env_id):
        raise EnvValidationError("Invalid env_id")
    return env_id


def normalize_python_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return _PEP503_SEPARATOR_RE.sub("-", name).lower()


def python_spec_base_name(spec: str) -> str:
    """Extract and normalize the base distribution name from a validated PEP 508 spec."""
    match = _PYTHON_NAME_RE.match(spec)
    if not match:
        raise EnvValidationError(f"Invalid Python package spec: {spec!r}")
    return normalize_python_name(match.group(1))


def validate_packages(ecosystem: str, packages: list[str], source: str | None = None) -> list[str]:
    """Validate ecosystem, source, and package specifications strictly per Contract A."""
    if ecosystem not in {"python", "r"}:
        raise EnvValidationError(f"Unsupported ecosystem: {ecosystem!r}")
    if ecosystem == "python" and source not in {None, "pypi"}:
        raise EnvValidationError(f"Invalid source {source!r} for python ecosystem")
    if ecosystem == "r" and source not in {None, "cran", "bioconductor"}:
        raise EnvValidationError(f"Invalid source {source!r} for r ecosystem")
    if not isinstance(packages, list) or not packages:
        raise EnvValidationError("packages must be a non-empty list")
    if len(packages) > MAX_PACKAGES_PER_REQUEST:
        raise EnvValidationError(f"At most {MAX_PACKAGES_PER_REQUEST} packages allowed per request")
    pattern = PYTHON_PACKAGE_RE if ecosystem == "python" else R_PACKAGE_RE
    validated: list[str] = []
    seen: set[str] = set()
    for raw in packages:
        if not isinstance(raw, str) or not raw:
            raise EnvValidationError("Each package specification must be a non-empty string")
        if raw.startswith("-") or "/" in raw or "\\" in raw or ".." in raw or any(ch.isspace() for ch in raw):
            raise EnvValidationError(f"Invalid package specification: {raw!r}")
        if not pattern.fullmatch(raw):
            raise EnvValidationError(f"Invalid package specification: {raw!r}")
        if raw not in seen:
            seen.add(raw)
            validated.append(raw)
    return validated


def clamp_timeout_seconds(timeout_seconds: int) -> int:
    """Clamp install timeout into the allowed 30..600 second window."""
    return max(MIN_INSTALL_TIMEOUT_SECONDS, min(MAX_INSTALL_TIMEOUT_SECONDS, int(timeout_seconds)))


def _configured_max_env_bytes(configured: int | None) -> int:
    if configured is not None:
        return max(1, int(configured))
    raw = os.environ.get("BIOMNI_ENV_MAX_BYTES", "").strip()
    if not raw:
        return DEFAULT_MAX_ENV_BYTES
    value = int(raw)
    if value <= 0:
        raise ValueError("BIOMNI_ENV_MAX_BYTES must be positive")
    return value


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _truncate_text(text: str, max_bytes: int = MAX_INSTALL_OUTPUT_BYTES) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore") + "\n[truncated]\n"


def _empty_manifest() -> dict[str, Any]:
    return {
        "packages": [],
        "requested": [],
        "ready": True,
        "generation": 0,
        "updated_at": None,
    }


def _merge_unique(existing: list[str], added: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in (*existing, *added):
        if item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def _reject_symlink(path: Path) -> None:
    if path.is_symlink():
        raise EnvValidationError("Environment path must not be a symlink")


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _parse_r_description(path: Path) -> dict[str, str] | None:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    name: str | None = None
    version = ""
    for line in content.splitlines():
        if line.startswith("Package:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("Version:"):
            version = line.split(":", 1)[1].strip()
        if name is not None and version:
            break
    if not name:
        return None
    return {"name": name, "version": version}


def _strip_r_pkg_markers(stdout: str) -> tuple[str, list[dict[str, str]]]:
    cleaned_lines: list[str] = []
    packages: list[dict[str, str]] = []
    for line in stdout.splitlines(keepends=True):
        if line.startswith(_R_PKG_MARKER):
            parts = line.removeprefix(_R_PKG_MARKER).rstrip("\r\n").split("\t", 1)
            if len(parts) == 2 and parts[0]:
                packages.append({"name": parts[0], "version": parts[1]})
            continue
        cleaned_lines.append(line)
    return "".join(cleaned_lines), packages


class ProjectEnvManager:
    """Manage per-project Python (`uv venv`) and R (`R_LIBS_USER`) overlay environments."""

    def __init__(
        self,
        envs_root: str | Path | None = None,
        *,
        max_env_bytes: int | None = None,
        identity: tuple[int, int] | None = None,
    ) -> None:
        raw_root = envs_root or os.environ.get("BIOMNI_ENVS_ROOT", DEFAULT_ENVS_ROOT)
        self.envs_root = Path(raw_root).expanduser().resolve()
        self.max_env_bytes = _configured_max_env_bytes(max_env_bytes)
        self.identity = identity if identity is not None else ((1000, 1000) if os.geteuid() == 0 else None)
        self._locks_guard = threading.Lock()
        self._in_process_locks: dict[tuple[str, str], threading.Lock] = {}

    def env_dir(self, env_id: str) -> Path:
        validated = validate_env_id(env_id)
        candidate = (self.envs_root / validated).resolve()
        if candidate.parent != self.envs_root:
            raise EnvValidationError("Invalid env_id")
        return candidate

    def python_venv_dir(self, env_id: str) -> Path:
        return self.env_dir(env_id) / "python"

    def python_site_packages(self, env_id: str) -> Path | None:
        venv = self.python_venv_dir(env_id)
        if not venv.is_dir():
            return None
        return find_overlay_site_packages(venv)

    def r_lib_dir(self, env_id: str) -> Path:
        return self.env_dir(env_id) / "r"

    def manifest_path(self, env_id: str, ecosystem: str) -> Path:
        if ecosystem not in {"python", "r"}:
            raise EnvValidationError(f"Unsupported ecosystem: {ecosystem!r}")
        return self.env_dir(env_id) / f"{ecosystem}_manifest.json"

    def lock_path(self, env_id: str, ecosystem: str) -> Path:
        validated = validate_env_id(env_id)
        if ecosystem not in {"python", "r"}:
            raise EnvValidationError(f"Unsupported ecosystem: {ecosystem!r}")
        return self.envs_root / ".locks" / f"{validated}.{ecosystem}.lock"

    def uv_cache_dir(self, tenant_uid: int | None = None) -> Path:
        if tenant_uid is not None:
            return self.envs_root / ".cache" / f"uv-{int(tenant_uid)}"
        if self.identity is not None:
            return self.envs_root / ".cache" / f"uv-{self.identity[0]}"
        return self.envs_root / ".cache" / "uv"

    def _effective_identity(self, tenant_uid: int | None = None) -> tuple[int, int] | None:
        if self.identity is None:
            return None
        if tenant_uid is not None:
            uid = int(tenant_uid)
            return (uid, uid)
        return self.identity

    def _ensure_dir(
        self,
        path: Path,
        *,
        chown_to_identity: bool = False,
        identity: tuple[int, int] | None = None,
        mode: int | None = None,
    ) -> None:
        _reject_symlink(path)
        path.mkdir(parents=True, exist_ok=True)
        _reject_symlink(path)
        target_identity = identity if identity is not None else self.identity
        if chown_to_identity and target_identity and os.geteuid() == 0:
            os.chown(path, *target_identity, follow_symlinks=False)
        if mode is not None:
            os.chmod(path, mode)

    def _ensure_env_layout(
        self,
        env_id: str,
        ecosystem: str | None = None,
        *,
        tenant_uid: int | None = None,
    ) -> None:
        target_identity = self._effective_identity(tenant_uid)
        envs_root_mode = 0o755 if (target_identity and os.geteuid() == 0) else None
        self._ensure_dir(self.envs_root, chown_to_identity=True, mode=envs_root_mode)
        self._ensure_dir(self.envs_root / ".locks", mode=0o700)
        if ecosystem in {None, "python"}:
            cache_parent_mode = 0o711 if (target_identity and os.geteuid() == 0) else None
            self._ensure_dir(self.envs_root / ".cache", mode=cache_parent_mode)
            self._ensure_dir(
                self.uv_cache_dir(tenant_uid),
                chown_to_identity=True,
                identity=target_identity,
                mode=0o700,
            )
        env_path = self.env_dir(env_id)
        # Keep env_dir root-owned when running as root so submitted code cannot tamper with manifests.
        self._ensure_dir(env_path, mode=0o755)
        if ecosystem in {None, "python"}:
            self._ensure_dir(
                self.python_venv_dir(env_id),
                chown_to_identity=True,
                identity=target_identity,
                mode=0o750,
            )
        if ecosystem in {None, "r"}:
            self._ensure_dir(
                self.r_lib_dir(env_id),
                chown_to_identity=True,
                identity=target_identity,
                mode=0o750,
            )

    @contextmanager
    def _ecosystem_lock(self, env_id: str, ecosystem: str) -> Iterator[None]:
        validated = validate_env_id(env_id)
        self._ensure_dir(self.envs_root, chown_to_identity=True)
        locks_dir = self.envs_root / ".locks"
        self._ensure_dir(locks_dir, mode=0o700)
        lock_file = self.lock_path(validated, ecosystem)
        _reject_symlink(lock_file)
        with self._locks_guard:
            thread_lock = self._in_process_locks.setdefault((validated, ecosystem), threading.Lock())
        if not thread_lock.acquire(blocking=False):
            raise EnvLockBusyError(f"Environment {validated!r} ({ecosystem}) is busy")
        fd: int | None = None
        try:
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(lock_file, flags, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise EnvLockBusyError(f"Environment {validated!r} ({ecosystem}) is busy") from exc
            yield
        finally:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
            thread_lock.release()

    def _read_manifest(self, env_id: str, ecosystem: str) -> dict[str, Any]:
        path = self.manifest_path(env_id, ecosystem)
        _reject_symlink(path)
        if not path.is_file():
            return _empty_manifest()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            empty = _empty_manifest()
            empty["ready"] = False
            return empty
        if not isinstance(payload, dict):
            empty = _empty_manifest()
            empty["ready"] = False
            return empty
        return {
            "packages": payload.get("packages") if isinstance(payload.get("packages"), list) else [],
            "requested": payload.get("requested") if isinstance(payload.get("requested"), list) else [],
            "ready": bool(payload.get("ready", True)),
            "generation": int(payload.get("generation", 0) or 0),
            "updated_at": payload.get("updated_at") if isinstance(payload.get("updated_at"), str) else None,
        }

    def _write_manifest(self, env_id: str, ecosystem: str, manifest: dict[str, Any]) -> None:
        env_path = self.env_dir(env_id)
        self._ensure_dir(env_path, mode=0o755)
        target = self.manifest_path(env_id, ecosystem)
        _reject_symlink(target)
        fd, tmp_name = tempfile.mkstemp(
            dir=env_path,
            prefix=f".{ecosystem}_manifest.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, 0o644)
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def disk_bytes(self, env_id: str) -> int:
        env_path = self.env_dir(env_id)
        if not env_path.exists():
            return 0
        total = 0
        for root_dir, _dirnames, filenames in os.walk(env_path, followlinks=False):
            for filename in filenames:
                file_path = os.path.join(root_dir, filename)
                try:
                    info = os.lstat(file_path)
                except OSError:
                    continue
                if os.path.stat.S_ISREG(info.st_mode):
                    total += info.st_size
        return total

    def runtime_env_overlay(self, env_id: str | None) -> dict[str, Any] | None:
        if env_id is None:
            return None
        validated = validate_env_id(env_id)
        py_manifest = self._read_manifest(validated, "python")
        r_manifest = self._read_manifest(validated, "r")
        py_venv = self.python_venv_dir(validated)
        site_packages = self.python_site_packages(validated)
        return {
            "env_id": validated,
            "python_venv": str(py_venv) if py_venv.is_dir() else None,
            "python_site_packages": str(site_packages) if site_packages is not None else None,
            "python_generation": py_manifest["generation"],
            "r_lib": str(self.r_lib_dir(validated)),
            "r_generation": r_manifest["generation"],
        }

    def get_packages(self, env_id: str) -> dict[str, Any]:
        validated = validate_env_id(env_id)
        py_manifest = self._read_manifest(validated, "python")
        r_manifest = self._read_manifest(validated, "r")
        timestamps = [ts for ts in (py_manifest["updated_at"], r_manifest["updated_at"]) if ts]
        updated_at = max(timestamps) if timestamps else None
        return {
            "env_id": validated,
            "python": {
                "packages": py_manifest["packages"],
                "requested": py_manifest["requested"],
                "ready": py_manifest["ready"],
                "generation": py_manifest["generation"],
            },
            "r": {
                "packages": r_manifest["packages"],
                "requested": r_manifest["requested"],
                "ready": r_manifest["ready"],
                "generation": r_manifest["generation"],
            },
            "disk_bytes": self.disk_bytes(validated),
            "disk_limit_bytes": self.max_env_bytes,
            "updated_at": updated_at,
        }

    def inspect_python_packages(self, env_id: str, requested: list[str]) -> list[dict[str, Any]]:
        site_packages = self.python_site_packages(env_id)
        if site_packages is None or not site_packages.is_dir():
            return []
        requested_names = {python_spec_base_name(spec) for spec in requested}
        by_norm: dict[str, dict[str, Any]] = {}
        for dist in importlib.metadata.distributions(path=[str(site_packages)]):
            name = dist.metadata.get("Name")
            if not name:
                continue
            norm = normalize_python_name(name)
            by_norm[norm] = {
                "name": name,
                "version": dist.version or "",
                "requested": norm in requested_names,
            }
        return [by_norm[key] for key in sorted(by_norm)]

    def inspect_r_packages(
        self,
        env_id: str,
        requested: list[str],
        *,
        reported: list[dict[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        requested_set = set(requested)
        entries: dict[str, dict[str, Any]] = {}
        if reported:
            for item in reported:
                name = item.get("name", "")
                if name:
                    entries[name] = {
                        "name": name,
                        "version": item.get("version", ""),
                        "requested": name in requested_set,
                    }
        else:
            r_lib = self.r_lib_dir(env_id)
            if r_lib.is_dir():
                for child in sorted(r_lib.iterdir()):
                    if child.is_symlink() or not child.is_dir():
                        continue
                    parsed = _parse_r_description(child / "DESCRIPTION")
                    if parsed:
                        entries[parsed["name"]] = {
                            "name": parsed["name"],
                            "version": parsed["version"],
                            "requested": parsed["name"] in requested_set,
                        }
        return [entries[name] for name in sorted(entries, key=str.lower)]

    def _subprocess_env(self, *, home_dir: str, extra: dict[str, str]) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": home_dir,
            "TMPDIR": home_dir,
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "LC_ALL": os.environ.get("LC_ALL", "C.UTF-8"),
        }
        egress_proxy_url = os.environ.get("BIOMNI_EGRESS_PROXY_URL", "").strip()
        http_proxy = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or egress_proxy_url
        https_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or egress_proxy_url
        no_proxy = (
            os.environ.get("NO_PROXY")
            or os.environ.get("no_proxy")
            or "localhost,127.0.0.1,executor,executor-r-base,biomni-runtime,fusion-api"
        )
        if http_proxy:
            env["HTTP_PROXY"] = http_proxy
            env["http_proxy"] = http_proxy
        if https_proxy:
            env["HTTPS_PROXY"] = https_proxy
            env["https_proxy"] = https_proxy
        if http_proxy or https_proxy:
            env["NO_PROXY"] = no_proxy
            env["no_proxy"] = no_proxy
        env.update(extra)
        return env

    def _run_subprocess(
        self,
        command: list[str],
        *,
        env: dict[str, str],
        cwd: Path,
        timeout_seconds: int,
        on_chunk: Callable[[str, str], None] | None = None,
        tenant_uid: int | None = None,
    ) -> tuple[str, str, int, bool]:
        credentials: dict[str, Any] = {}
        target_identity = self._effective_identity(tenant_uid)
        if target_identity and os.geteuid() == 0:
            credentials = {
                "user": target_identity[0],
                "group": target_identity[1],
                "extra_groups": [],
                "umask": 0o027,
            }
        process = subprocess.Popen(  # nosec: validated package install subprocess without shell
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1 if on_chunk is not None else -1,
            env=env,
            start_new_session=True,
            **credentials,
        )
        if on_chunk is None:
            try:
                stdout_text, stderr_text = process.communicate(timeout=timeout_seconds)
                return stdout_text or "", stderr_text or "", int(process.returncode or 0), False
            except subprocess.TimeoutExpired:
                _kill_process_group(process.pid)
                try:
                    stdout_text, stderr_text = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout_text, stderr_text = process.communicate()
                return stdout_text or "", stderr_text or "", -1, True

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        stdout_bytes = 0
        stderr_bytes = 0
        chunk_lock = threading.Lock()

        def _pump(stream_name: str, pipe: Any) -> None:
            nonlocal stdout_bytes, stderr_bytes
            try:
                for line in iter(pipe.readline, ""):
                    encoded_len = len(line.encode("utf-8"))
                    with chunk_lock:
                        if stream_name == "stdout":
                            if stdout_bytes < MAX_INSTALL_OUTPUT_BYTES:
                                stdout_chunks.append(line)
                                stdout_bytes += encoded_len
                        else:
                            if stderr_bytes < MAX_INSTALL_OUTPUT_BYTES:
                                stderr_chunks.append(line)
                                stderr_bytes += encoded_len
                    on_chunk(stream_name, line)
            finally:
                try:
                    pipe.close()
                except OSError:
                    pass

        stdout_thread = threading.Thread(target=_pump, args=("stdout", process.stdout), daemon=True)
        stderr_thread = threading.Thread(target=_pump, args=("stderr", process.stderr), daemon=True)
        stdout_thread.start()
        stderr_thread.start()
        timed_out = False
        try:
            process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_process_group(process.pid)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        stdout_thread.join(timeout=2)
        stderr_thread.join(timeout=2)
        return (
            "".join(stdout_chunks),
            "".join(stderr_chunks),
            -1 if timed_out else int(process.returncode or 0),
            timed_out,
        )

    def _make_temp_home(self, tenant_uid: int | None = None) -> Path:
        tmp_dir = Path(tempfile.mkdtemp(prefix="biomni-env-install-"))
        target_identity = self._effective_identity(tenant_uid)
        if target_identity and os.geteuid() == 0:
            os.chown(tmp_dir, *target_identity, follow_symlinks=False)
        return tmp_dir

    def _install_python(
        self,
        env_id: str,
        packages: list[str],
        *,
        timeout_seconds: int,
        on_chunk: Callable[[str, str], None] | None = None,
        tenant_uid: int | None = None,
    ) -> tuple[bool, int, bool, str | None, str, str]:
        uv_bin = shutil.which("uv")
        if uv_bin is None:
            return False, 127, False, "uv executable not found", "", "uv executable not found\n"
        py_venv = self.python_venv_dir(env_id)
        cache_dir = self.uv_cache_dir(tenant_uid)
        tmp_home = self._make_temp_home(tenant_uid)
        started = time.monotonic()
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        try:
            sub_env = self._subprocess_env(
                home_dir=str(tmp_home),
                extra={"UV_CACHE_DIR": str(cache_dir)},
            )
            run_extra = {"tenant_uid": tenant_uid} if tenant_uid is not None else {}
            if not (py_venv / "pyvenv.cfg").is_file():
                venv_cmd = [
                    uv_bin,
                    "venv",
                    "--system-site-packages",
                    "--python",
                    sys.executable,
                    str(py_venv),
                ]
                out, err, rc, timed_out = (
                    self._run_subprocess(
                        venv_cmd,
                        env=sub_env,
                        cwd=py_venv,
                        timeout_seconds=timeout_seconds,
                        on_chunk=on_chunk,
                        **run_extra,
                    )
                    if on_chunk is not None
                    else self._run_subprocess(
                        venv_cmd,
                        env=sub_env,
                        cwd=py_venv,
                        timeout_seconds=timeout_seconds,
                        **run_extra,
                    )
                )
                if out:
                    stdout_parts.append(out)
                if err:
                    stderr_parts.append(err)
                if timed_out:
                    return (
                        False,
                        -1,
                        True,
                        f"Install timed out after {timeout_seconds} second(s)",
                        "".join(stdout_parts),
                        "".join(stderr_parts),
                    )
                if rc != 0:
                    return (
                        False,
                        rc,
                        False,
                        f"uv venv failed with exit code {rc}",
                        "".join(stdout_parts),
                        "".join(stderr_parts),
                    )
            remaining = max(1, int(timeout_seconds - (time.monotonic() - started)))
            venv_python = py_venv / "bin" / "python"
            install_cmd = [
                uv_bin,
                "pip",
                "install",
                "--python",
                str(venv_python),
                "--cache-dir",
                str(cache_dir),
                "--",
                *packages,
            ]
            out, err, rc, timed_out = (
                self._run_subprocess(
                    install_cmd,
                    env=sub_env,
                    cwd=py_venv,
                    timeout_seconds=remaining,
                    on_chunk=on_chunk,
                    **run_extra,
                )
                if on_chunk is not None
                else self._run_subprocess(
                    install_cmd,
                    env=sub_env,
                    cwd=py_venv,
                    timeout_seconds=remaining,
                    **run_extra,
                )
            )
            if out:
                stdout_parts.append(out)
            if err:
                stderr_parts.append(err)
            if timed_out:
                return (
                    False,
                    -1,
                    True,
                    f"Install timed out after {timeout_seconds} second(s)",
                    "".join(stdout_parts),
                    "".join(stderr_parts),
                )
            if rc != 0:
                return (
                    False,
                    rc,
                    False,
                    f"uv pip install failed with exit code {rc}",
                    "".join(stdout_parts),
                    "".join(stderr_parts),
                )
            return True, 0, False, None, "".join(stdout_parts), "".join(stderr_parts)
        finally:
            shutil.rmtree(tmp_home, ignore_errors=True)

    def _install_r(
        self,
        env_id: str,
        packages: list[str],
        *,
        source: str | None,
        timeout_seconds: int,
        on_chunk: Callable[[str, str], None] | None = None,
        tenant_uid: int | None = None,
    ) -> tuple[bool, int, bool, str | None, str, str, list[dict[str, str]]]:
        rscript_bin = shutil.which("Rscript")
        if rscript_bin is None:
            return False, 127, False, "Rscript executable not found", "", "Rscript executable not found\n", []
        r_lib = self.r_lib_dir(env_id)
        tmp_home = self._make_temp_home(tenant_uid)
        r_chunk_filter = (
            (
                lambda stream_name, chunk: (
                    None
                    if (stream_name == "stdout" and chunk.startswith(_R_PKG_MARKER))
                    else on_chunk(stream_name, chunk)
                )
            )
            if on_chunk is not None
            else None
        )
        try:
            sub_env = self._subprocess_env(
                home_dir=str(tmp_home),
                extra={
                    "BIOMNI_R_PACKAGES_JSON": json.dumps(packages),
                    "BIOMNI_R_LIB": str(r_lib),
                    "BIOMNI_R_SOURCE": source or "cran",
                    "R_LIBS_USER": str(r_lib),
                },
            )
            run_extra = {"tenant_uid": tenant_uid} if tenant_uid is not None else {}
            out, err, rc, timed_out = (
                self._run_subprocess(
                    [rscript_bin, "--vanilla", "-e", _R_INSTALL_SCRIPT],
                    env=sub_env,
                    cwd=r_lib,
                    timeout_seconds=timeout_seconds,
                    on_chunk=r_chunk_filter,
                    **run_extra,
                )
                if r_chunk_filter is not None
                else self._run_subprocess(
                    [rscript_bin, "--vanilla", "-e", _R_INSTALL_SCRIPT],
                    env=sub_env,
                    cwd=r_lib,
                    timeout_seconds=timeout_seconds,
                    **run_extra,
                )
            )
            cleaned_out, reported = _strip_r_pkg_markers(out)
            if timed_out:
                return (
                    False,
                    -1,
                    True,
                    f"Install timed out after {timeout_seconds} second(s)",
                    cleaned_out,
                    err,
                    reported,
                )
            if rc != 0:
                return (
                    False,
                    rc,
                    False,
                    f"R package install failed with exit code {rc}",
                    cleaned_out,
                    err,
                    reported,
                )
            return True, 0, False, None, cleaned_out, err, reported
        finally:
            shutil.rmtree(tmp_home, ignore_errors=True)

    def install_packages(
        self,
        env_id: str,
        *,
        ecosystem: str,
        packages: list[str],
        source: str | None = None,
        timeout_seconds: int = DEFAULT_INSTALL_TIMEOUT_SECONDS,
        recycle_fn: Callable[[str], int] | None = None,
        on_chunk: Callable[[str, str], None] | None = None,
        tenant_uid: int | None = None,
    ) -> dict[str, Any]:
        validated_env_id = validate_env_id(env_id)
        validated_packages = validate_packages(ecosystem, packages, source=source)
        clamped_timeout = clamp_timeout_seconds(timeout_seconds)
        started = time.monotonic()
        with self._ecosystem_lock(validated_env_id, ecosystem):
            if self.disk_bytes(validated_env_id) >= self.max_env_bytes:
                raise EnvQuotaExceededError(
                    f"Environment {validated_env_id!r} reached disk quota of {self.max_env_bytes} bytes"
                )
            self._ensure_env_layout(validated_env_id, ecosystem, tenant_uid=tenant_uid)
            previous = self._read_manifest(validated_env_id, ecosystem)
            reported_r: list[dict[str, str]] | None = None
            if ecosystem == "python":
                ok, exit_code, timed_out, error, stdout, stderr = self._install_python(
                    validated_env_id,
                    validated_packages,
                    timeout_seconds=clamped_timeout,
                    on_chunk=on_chunk,
                    tenant_uid=tenant_uid,
                )
            else:
                ok, exit_code, timed_out, error, stdout, stderr, reported_r = self._install_r(
                    validated_env_id,
                    validated_packages,
                    source=source,
                    timeout_seconds=clamped_timeout,
                    on_chunk=on_chunk,
                    tenant_uid=tenant_uid,
                )
            workers_recycled = 0
            if ok:
                new_requested = _merge_unique(previous["requested"], validated_packages)
                if ecosystem == "python":
                    installed = self.inspect_python_packages(validated_env_id, new_requested)
                else:
                    installed = self.inspect_r_packages(
                        validated_env_id,
                        new_requested,
                        reported=reported_r or None,
                    )
                manifest = {
                    "packages": installed,
                    "requested": new_requested,
                    "ready": True,
                    "generation": previous["generation"] + 1,
                    "updated_at": _utc_now_iso(),
                }
                self._write_manifest(validated_env_id, ecosystem, manifest)
                if ecosystem == "python" and recycle_fn is not None:
                    workers_recycled = int(recycle_fn(validated_env_id))
            else:
                if ecosystem == "python":
                    installed = self.inspect_python_packages(validated_env_id, previous["requested"])
                else:
                    installed = self.inspect_r_packages(validated_env_id, previous["requested"])
            return {
                "env_id": validated_env_id,
                "ecosystem": ecosystem,
                "ok": ok,
                "exit_code": exit_code,
                "timed_out": timed_out,
                "error": error,
                "requested": validated_packages,
                "installed": installed,
                "stdout": _truncate_text(stdout),
                "stderr": _truncate_text(stderr),
                "duration_seconds": round(time.monotonic() - started, 3),
                "workers_recycled": workers_recycled,
                "disk_bytes": self.disk_bytes(validated_env_id),
            }

    def install_packages_stream(
        self,
        env_id: str,
        *,
        ecosystem: str,
        packages: list[str],
        source: str | None = None,
        timeout_seconds: int = DEFAULT_INSTALL_TIMEOUT_SECONDS,
        recycle_fn: Callable[[str], int] | None = None,
        tenant_uid: int | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Preflight validation/quota synchronously, then return an SSE event iterator."""
        validated_env_id = validate_env_id(env_id)
        validated_packages = validate_packages(ecosystem, packages, source=source)
        clamped_timeout = clamp_timeout_seconds(timeout_seconds)
        if self.disk_bytes(validated_env_id) >= self.max_env_bytes:
            raise EnvQuotaExceededError(
                f"Environment {validated_env_id!r} reached disk quota of {self.max_env_bytes} bytes"
            )

        def _generate() -> Iterator[dict[str, Any]]:
            yield {
                "type": "install_started",
                "metadata": {
                    "env_id": validated_env_id,
                    "ecosystem": ecosystem,
                    "packages": list(validated_packages),
                    "source": source,
                },
            }
            event_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()

            def _on_chunk(stream_name: str, chunk: str) -> None:
                if not chunk:
                    return
                event_queue.put(
                    {
                        "type": f"install_{stream_name}",
                        "content": chunk,
                    }
                )

            def _worker() -> None:
                try:
                    result = self.install_packages(
                        validated_env_id,
                        ecosystem=ecosystem,
                        packages=validated_packages,
                        source=source,
                        timeout_seconds=clamped_timeout,
                        recycle_fn=recycle_fn,
                        on_chunk=_on_chunk,
                        tenant_uid=tenant_uid,
                    )
                    event_queue.put({"type": "install_completed", "metadata": result})
                except EnvLockBusyError as exc:
                    event_queue.put(
                        {
                            "type": "error",
                            "content": str(exc),
                            "metadata": {"error_code": "env_lock_busy", "http_status": 409},
                        }
                    )
                except EnvQuotaExceededError as exc:
                    event_queue.put(
                        {
                            "type": "error",
                            "content": str(exc),
                            "metadata": {"error_code": "env_quota_exceeded", "http_status": 507},
                        }
                    )
                except EnvValidationError as exc:
                    event_queue.put(
                        {
                            "type": "error",
                            "content": str(exc),
                            "metadata": {"error_code": "env_validation_error", "http_status": 422},
                        }
                    )
                except Exception as exc:
                    event_queue.put(
                        {
                            "type": "error",
                            "content": str(exc) or "Package installation failed.",
                            "metadata": {"error_code": "install_failed", "http_status": 500},
                        }
                    )
                finally:
                    event_queue.put(None)

            thread = threading.Thread(target=_worker, daemon=True)
            thread.start()
            while True:
                item = event_queue.get()
                if item is None:
                    break
                yield item
            thread.join(timeout=2)

        return _generate()

    def reset_packages(
        self,
        env_id: str,
        *,
        ecosystem: str = "all",
        recycle_fn: Callable[[str], int] | None = None,
    ) -> dict[str, Any]:
        validated_env_id = validate_env_id(env_id)
        if ecosystem not in {"all", "python", "r"}:
            raise EnvValidationError(f"Unsupported ecosystem: {ecosystem!r}")
        targets = ("python", "r") if ecosystem == "all" else (ecosystem,)
        workers_recycled = 0
        with ExitStack() as stack:
            for target in targets:
                stack.enter_context(self._ecosystem_lock(validated_env_id, target))
            if "python" in targets and recycle_fn is not None:
                workers_recycled = int(recycle_fn(validated_env_id))
            now = _utc_now_iso()
            for target in targets:
                target_dir = (
                    self.python_venv_dir(validated_env_id) if target == "python" else self.r_lib_dir(validated_env_id)
                )
                _reject_symlink(target_dir)
                if target_dir.exists():
                    shutil.rmtree(target_dir)
                previous = self._read_manifest(validated_env_id, target)
                self._write_manifest(
                    validated_env_id,
                    target,
                    {
                        "packages": [],
                        "requested": [],
                        "ready": True,
                        "generation": previous["generation"] + 1,
                        "updated_at": now,
                    },
                )
        return {
            "env_id": validated_env_id,
            "ecosystem": ecosystem,
            "cleared": True,
            "workers_recycled": workers_recycled,
        }
