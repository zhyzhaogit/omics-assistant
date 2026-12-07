from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:8002"
DEFAULT_WORKSPACE_ROOT = Path(os.environ.get("BIOMNI_WORKSPACE_ROOT", ".runtime/workspace"))
DEFAULT_PAYLOAD = b"gene,count\nA,9\n"


class SmokeFailure(RuntimeError):
    """Raised when a live Fusion smoke check fails."""


@dataclass(frozen=True, slots=True)
class UploadSmokeResult:
    session_id: str
    uploaded_path: Path
    duplicate_status: int
    file_bytes_verified: bool


RequestBody = dict[str, Any] | bytes | None
RequestJSON = Callable[[str, str, RequestBody], tuple[int, dict[str, Any]]]


def run_upload_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    session_id: str | None = None,
    request_json: RequestJSON | None = None,
    payload: bytes = DEFAULT_PAYLOAD,
    health_attempts: int = 10,
    health_delay_seconds: float = 0.5,
) -> UploadSmokeResult:
    """Run a live upload smoke against Fusion API and verify workspace side effects."""

    session_id = session_id or f"smoke-upload-{int(time.time())}"
    request = request_json or _urllib_request_json(base_url.rstrip("/"))

    _wait_for_health(
        request,
        attempts=health_attempts,
        delay_seconds=health_delay_seconds,
    )
    _expect_status(
        request("POST", "/api/v1/sessions", {"session_id": session_id, "workspace_path": session_id}),
        200,
        "create session",
    )

    upload_path = f"/api/v1/sessions/{session_id}/files/upload?filename=matrix.csv"
    _expect_status(request("POST", upload_path, payload), 201, "upload file")

    uploaded_path = workspace_root / session_id / "uploads/matrix.csv"
    if not uploaded_path.is_file() or uploaded_path.read_bytes() != payload:
        raise SmokeFailure(f"uploaded file bytes were not found at {uploaded_path}")

    duplicate_status, duplicate_payload = request("POST", upload_path, payload)
    if duplicate_status != 409:
        raise SmokeFailure(f"duplicate upload expected 409, got {duplicate_status}: {duplicate_payload}")

    _status, files_payload = _expect_status(
        request("GET", f"/api/v1/sessions/{session_id}/files", None),
        200,
        "list files",
    )
    files = files_payload.get("files")
    if not isinstance(files, list) or len(files) != 1 or files[0].get("path") != "uploads/matrix.csv":
        raise SmokeFailure(f"uploaded file metadata was not listed correctly: {files_payload}")

    return UploadSmokeResult(
        session_id=session_id,
        uploaded_path=uploaded_path,
        duplicate_status=duplicate_status,
        file_bytes_verified=True,
    )


def _expect_status(result: tuple[int, dict[str, Any]], expected: int, label: str) -> tuple[int, dict[str, Any]]:
    status, payload = result
    if status != expected:
        raise SmokeFailure(f"{label} expected {expected}, got {status}: {payload}")
    return result


def _wait_for_health(request: RequestJSON, *, attempts: int, delay_seconds: float) -> None:
    last_error: Exception | None = None
    last_result: tuple[int, dict[str, Any]] | None = None
    for attempt in range(max(1, attempts)):
        try:
            last_result = request("GET", "/health", None)
            if last_result[0] == 200:
                return
        except (ConnectionError, ConnectionResetError, OSError, TimeoutError, urllib.error.URLError) as exc:
            last_error = exc

        if attempt + 1 < max(1, attempts):
            time.sleep(delay_seconds)

    if last_result is not None:
        _expect_status(last_result, 200, "health")
    raise SmokeFailure(f"health check did not become ready after {max(1, attempts)} attempts: {last_error}")


def _urllib_request_json(base_url: str) -> RequestJSON:
    def request_json(method: str, path: str, body: RequestBody = None) -> tuple[int, dict[str, Any]]:
        data = body if isinstance(body, bytes) else (json.dumps(body).encode("utf-8") if body is not None else None)
        content_type = "application/octet-stream" if isinstance(body, bytes) else "application/json"
        request = urllib.request.Request(
            f"{base_url}{path}",
            data=data,
            headers={"Content-Type": content_type},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, _decode_json(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, _decode_json(exc.read())

    return request_json


def _decode_json(payload: bytes) -> dict[str, Any]:
    if not payload:
        return {}
    decoded = json.loads(payload.decode("utf-8"))
    return decoded if isinstance(decoded, dict) else {"value": decoded}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a live Fusion API upload smoke test.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--workspace-root", type=Path, default=DEFAULT_WORKSPACE_ROOT)
    parser.add_argument("--session-id")
    args = parser.parse_args()

    result = run_upload_smoke(
        base_url=args.base_url,
        workspace_root=args.workspace_root,
        session_id=args.session_id,
    )
    print(
        json.dumps(
            {
                "session_id": result.session_id,
                "uploaded_path": str(result.uploaded_path),
                "duplicate_status": result.duplicate_status,
                "file_bytes_verified": result.file_bytes_verified,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
