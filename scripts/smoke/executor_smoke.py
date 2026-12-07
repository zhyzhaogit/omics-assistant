from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:8010"
DEFAULT_WORKSPACE_ROOT = Path(os.environ.get("BIOMNI_WORKSPACE_ROOT", ".runtime/workspace"))
DEFAULT_WORKSPACE_PATH = "executor-smoke"


class ExecutorSmokeFailure(RuntimeError):
    """Raised when a live executor smoke check fails."""


@dataclass(frozen=True, slots=True)
class ExecutorSmokeResult:
    workspace_path: Path
    python_stdout: str
    bash_stdout: str
    workspace_file_verified: bool
    profiles: dict[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class RBaseExecutorSmokeResult:
    workspace_path: Path
    r_stdout: str
    profiles: dict[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class ExecutorStreamSmokeResult:
    workspace_path: Path
    stdout_chunks: list[str]
    completed_ok: bool
    workspace_file_verified: bool
    profiles: dict[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class ExecutorSmokeSuiteResult:
    executor: ExecutorSmokeResult
    r_base: RBaseExecutorSmokeResult | None = None


RequestJSON = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any]]]
RequestStream = Callable[[str, str, dict[str, Any] | None], tuple[int, str]]


def run_executor_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    workspace_path: str = DEFAULT_WORKSPACE_PATH,
    request_json: RequestJSON | None = None,
) -> ExecutorSmokeResult:
    request = request_json or _urllib_request_json(base_url.rstrip("/"))
    workspace = workspace_root / workspace_path
    workspace.mkdir(parents=True, exist_ok=True)

    _expect_status(request("GET", "/health", None), 200, "health")
    _, profiles_payload = _expect_status(request("GET", "/profiles", None), 200, "profiles")
    profiles = _profiles_by_id(profiles_payload)
    _assert_required_profile(profiles, "python-general", "python")
    _assert_required_profile(profiles, "bash-general", "bash")
    python_status, python_payload = _expect_status(
        request(
            "POST",
            "/execute",
            {
                "language": "python",
                "profile_id": "python-general",
                "code": "from pathlib import Path\nPath('executor-smoke.txt').write_text('ok', encoding='utf-8')\nprint('py-ok')",
                "workspace_path": workspace_path,
                "timeout_seconds": 5,
            },
        ),
        200,
        "python execute",
    )
    _assert_execute_ok(python_status, python_payload, "python")

    output_file = workspace / "executor-smoke.txt"
    if not output_file.is_file() or output_file.read_text(encoding="utf-8") != "ok":
        raise ExecutorSmokeFailure(f"executor output file was not found at {output_file}")

    bash_status, bash_payload = _expect_status(
        request(
            "POST",
            "/execute",
            {
                "language": "bash",
                "profile_id": "bash-general",
                "code": "echo bash-ok",
                "workspace_path": workspace_path,
                "timeout_seconds": 5,
            },
        ),
        200,
        "bash execute",
    )
    _assert_execute_ok(bash_status, bash_payload, "bash")

    return ExecutorSmokeResult(
        workspace_path=workspace,
        python_stdout=str(python_payload.get("stdout", "")),
        bash_stdout=str(bash_payload.get("stdout", "")),
        workspace_file_verified=True,
        profiles=profiles,
    )


def run_r_base_executor_smoke(
    *,
    base_url: str = "http://127.0.0.1:8011",
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    workspace_path: str = "executor-r-base-smoke",
    request_json: RequestJSON | None = None,
) -> RBaseExecutorSmokeResult:
    request = request_json or _urllib_request_json(base_url.rstrip("/"))
    workspace = workspace_root / workspace_path
    workspace.mkdir(parents=True, exist_ok=True)

    _expect_status(request("GET", "/health", None), 200, "health")
    _, profiles_payload = _expect_status(request("GET", "/profiles", None), 200, "profiles")
    profiles = _profiles_by_id(profiles_payload)
    _assert_required_profile(profiles, "r-base", "r")
    r_status, r_payload = _expect_status(
        request(
            "POST",
            "/execute",
            {
                "language": "r",
                "profile_id": "r-base",
                "code": "cat(pi, '\\n')",
                "workspace_path": workspace_path,
                "timeout_seconds": 30,
            },
        ),
        200,
        "r execute",
    )
    _assert_execute_ok(r_status, r_payload, "r")
    return RBaseExecutorSmokeResult(
        workspace_path=workspace,
        r_stdout=str(r_payload.get("stdout", "")),
        profiles=profiles,
    )


def run_executor_stream_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    workspace_path: str = "executor-stream-smoke",
    request_json: RequestJSON | None = None,
    request_stream: RequestStream | None = None,
) -> ExecutorStreamSmokeResult:
    request_json = request_json or _urllib_request_json(base_url.rstrip("/"))
    request_stream = request_stream or _urllib_request_sse(base_url.rstrip("/"))
    workspace = workspace_root / workspace_path
    workspace.mkdir(parents=True, exist_ok=True)

    _expect_status(request_json("GET", "/health", None), 200, "health")
    _, profiles_payload = _expect_status(request_json("GET", "/profiles", None), 200, "profiles")
    profiles = _profiles_by_id(profiles_payload)
    _assert_required_profile(profiles, "python-general", "python")

    status, stream_payload = request_stream(
        "POST",
        "/execute/stream",
        {
            "language": "python",
            "profile_id": "python-general",
            "code": "\n".join(
                [
                    "from pathlib import Path",
                    "import time",
                    "print('stream-start', flush=True)",
                    "time.sleep(0.05)",
                    "Path('executor-stream-smoke.txt').write_text('stream-ok', encoding='utf-8')",
                    "print('stream-end', flush=True)",
                ]
            ),
            "workspace_path": workspace_path,
            "timeout_seconds": 5,
        },
    )
    if status != 200:
        raise ExecutorSmokeFailure(f"stream execute expected 200, got {status}: {stream_payload}")

    events = _parse_sse_payloads(stream_payload)
    event_types = [str(event.get("type", "")) for event in events]
    if "execution_stdout" not in event_types or event_types[-1:] != ["execution_completed"]:
        raise ExecutorSmokeFailure(f"stream execute missing stdout/completion events: {event_types}")
    completed = events[-1]
    if completed.get("metadata", {}).get("ok") is not True:
        raise ExecutorSmokeFailure(f"stream execute did not complete ok: {completed}")

    output_file = workspace / "executor-stream-smoke.txt"
    if not output_file.is_file() or output_file.read_text(encoding="utf-8") != "stream-ok":
        raise ExecutorSmokeFailure(f"executor stream output file was not found at {output_file}")

    return ExecutorStreamSmokeResult(
        workspace_path=workspace,
        stdout_chunks=[str(event.get("content", "")) for event in events if event.get("type") == "execution_stdout"],
        completed_ok=True,
        workspace_file_verified=True,
        profiles=profiles,
    )


def run_executor_smoke_suite(
    *,
    executor_base_url: str = DEFAULT_BASE_URL,
    r_base_url: str = "http://127.0.0.1:8011",
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    workspace_path: str = DEFAULT_WORKSPACE_PATH,
    r_base_workspace_path: str = "executor-r-base-smoke",
    include_r_base: bool = False,
    executor_request_json: RequestJSON | None = None,
    r_base_request_json: RequestJSON | None = None,
) -> ExecutorSmokeSuiteResult:
    """Run the standard executor smoke, optionally including the standalone R runner."""
    executor = run_executor_smoke(
        base_url=executor_base_url,
        workspace_root=workspace_root,
        workspace_path=workspace_path,
        request_json=executor_request_json,
    )
    r_base = (
        run_r_base_executor_smoke(
            base_url=r_base_url,
            workspace_root=workspace_root,
            workspace_path=r_base_workspace_path,
            request_json=r_base_request_json,
        )
        if include_r_base
        else None
    )
    return ExecutorSmokeSuiteResult(executor=executor, r_base=r_base)


def _assert_execute_ok(status: int, payload: dict[str, Any], label: str) -> None:
    if status != 200 or payload.get("exit_code") != 0 or payload.get("timed_out") is True:
        raise ExecutorSmokeFailure(f"{label} execution failed: status={status}, payload={payload}")


def _profiles_by_id(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    profiles = payload.get("profiles")
    if not isinstance(profiles, list):
        raise ExecutorSmokeFailure(f"profiles response missing profiles list: {payload}")
    normalized: dict[str, dict[str, Any]] = {}
    for profile in profiles:
        if isinstance(profile, dict) and isinstance(profile.get("id"), str):
            normalized[str(profile["id"])] = profile
    return normalized


def _assert_required_profile(profiles: dict[str, dict[str, Any]], profile_id: str, language: str) -> None:
    profile = profiles.get(profile_id)
    if profile is None:
        raise ExecutorSmokeFailure(f"missing executor profile: {profile_id}")
    if profile.get("language") != language:
        raise ExecutorSmokeFailure(f"executor profile {profile_id} language mismatch: {profile}")
    if profile.get("available") is not True:
        raise ExecutorSmokeFailure(f"executor profile {profile_id} is unavailable: {profile}")


def _expect_status(result: tuple[int, dict[str, Any]], expected: int, label: str) -> tuple[int, dict[str, Any]]:
    status, payload = result
    if status != expected:
        raise ExecutorSmokeFailure(f"{label} expected {expected}, got {status}: {payload}")
    return result


def _urllib_request_json(base_url: str) -> RequestJSON:
    def request_json(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"{base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, _decode_json(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _decode_json(exc.read())

    return request_json


def _urllib_request_sse(base_url: str) -> RequestStream:
    def request_sse(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"{base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    return request_sse


def _parse_sse_payloads(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    event_name: str | None = None
    data_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("event: "):
            event_name = line.removeprefix("event: ").strip()
        elif line.startswith("data: "):
            data_lines.append(line.removeprefix("data: "))
        elif line == "" and event_name is not None:
            payload = json.loads("\n".join(data_lines))
            if isinstance(payload, dict):
                payload.setdefault("type", event_name)
                events.append(payload)
            event_name = None
            data_lines = []
    if event_name is not None:
        payload = json.loads("\n".join(data_lines))
        if isinstance(payload, dict):
            payload.setdefault("type", event_name)
            events.append(payload)
    return events


def _decode_json(payload: bytes) -> dict[str, Any]:
    if not payload:
        return {}
    decoded = json.loads(payload.decode("utf-8"))
    return decoded if isinstance(decoded, dict) else {"value": decoded}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a live Omics Assistant executor smoke test.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--include-r-base", action="store_true")
    parser.add_argument("--r-base-url", default="http://127.0.0.1:8011")
    parser.add_argument("--workspace-root", type=Path, default=DEFAULT_WORKSPACE_ROOT)
    parser.add_argument("--workspace-path", default=DEFAULT_WORKSPACE_PATH)
    parser.add_argument("--r-base-workspace-path", default="executor-r-base-smoke")
    args = parser.parse_args()

    result = run_executor_smoke_suite(
        executor_base_url=args.base_url,
        r_base_url=args.r_base_url,
        workspace_root=args.workspace_root,
        workspace_path=args.workspace_path,
        r_base_workspace_path=args.r_base_workspace_path,
        include_r_base=args.include_r_base,
    )
    payload = {
        "executor": {
            "workspace_path": str(result.executor.workspace_path),
            "python_stdout": result.executor.python_stdout,
            "bash_stdout": result.executor.bash_stdout,
            "workspace_file_verified": result.executor.workspace_file_verified,
            "profiles": result.executor.profiles,
        }
    }
    if result.r_base is not None:
        payload["r_base"] = {
            "workspace_path": str(result.r_base.workspace_path),
            "r_stdout": result.r_base.r_stdout,
            "profiles": result.r_base.profiles,
        }
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
