from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services.fusion_api.app.smoke_upload import DEFAULT_BASE_URL

DEFAULT_MESSAGE = "Fusion SSE smoke: respond with a short health check."


class FusionSseSmokeFailure(RuntimeError):
    """Raised when a live Fusion SSE smoke check fails."""


@dataclass(frozen=True, slots=True)
class FusionSseSmokeResult:
    session_id: str
    event_types: list[str]
    trace_types: list[str]
    done_ok: bool | None


SmokeRequest = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any] | str]]


def run_fusion_sse_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    session_id: str | None = None,
    workspace_path: str | None = None,
    message: str = DEFAULT_MESSAGE,
    allow_error: bool = False,
    orchestrator: bool = False,
    request: SmokeRequest | None = None,
) -> FusionSseSmokeResult:
    session_id = session_id or f"sse-smoke-{int(time.time())}"
    workspace_path = workspace_path or session_id
    request = request or _urllib_request(base_url.rstrip("/"))

    _expect_status(request("GET", "/health", None), 200, "health")
    _expect_status(
        request("POST", "/chat/sessions", {"session_id": session_id, "workspace_path": workspace_path}),
        200,
        "create session",
    )
    _status, raw_stream = _expect_status(
        request("POST", f"/chat/sessions/{session_id}/messages", _message_body(message, orchestrator=orchestrator)),
        200,
        "stream message",
    )
    if not isinstance(raw_stream, str):
        raise FusionSseSmokeFailure(f"stream message returned non-SSE payload: {raw_stream}")
    events = _parse_sse_payloads(raw_stream)
    event_types = [str(event.get("type")) for event in events]
    done = next((event for event in reversed(events) if event.get("type") == "done"), None)
    done_ok = _done_ok(done)
    if not events or "done" not in event_types:
        raise FusionSseSmokeFailure(f"SSE stream did not include done event: {event_types}")
    if not allow_error and ("error" in event_types or done_ok is False):
        raise FusionSseSmokeFailure(f"SSE stream ended with an error: {event_types}")

    _trace_status, traces_payload = _expect_status(
        request("GET", f"/chat/sessions/{session_id}/traces", None),
        200,
        "get traces",
    )
    if not isinstance(traces_payload, dict):
        raise FusionSseSmokeFailure(f"trace endpoint returned non-JSON payload: {traces_payload}")
    traces = traces_payload.get("traces")
    if not isinstance(traces, list):
        raise FusionSseSmokeFailure(f"trace endpoint did not return traces: {traces_payload}")
    trace_types = [str(trace.get("type")) for trace in traces if isinstance(trace, dict)]
    if "done" not in trace_types:
        raise FusionSseSmokeFailure(f"persisted traces did not include done: {trace_types}")

    return FusionSseSmokeResult(
        session_id=session_id,
        event_types=event_types,
        trace_types=trace_types,
        done_ok=done_ok,
    )


def _done_ok(done_event: dict[str, Any] | None) -> bool | None:
    if done_event is None:
        return None
    metadata = done_event.get("metadata")
    if not isinstance(metadata, dict):
        return None
    ok = metadata.get("ok")
    return ok if isinstance(ok, bool) else None


def _parse_sse_payloads(raw: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw.split("\n\n"):
        data_lines = [line[5:].strip() for line in block.splitlines() if line.startswith("data:")]
        if not data_lines:
            continue
        payload = json.loads("\n".join(data_lines))
        if isinstance(payload, dict):
            events.append(payload)
    return events


def _expect_status(
    result: tuple[int, dict[str, Any] | str], expected: int, label: str
) -> tuple[int, dict[str, Any] | str]:
    status, payload = result
    if status != expected:
        raise FusionSseSmokeFailure(f"{label} expected {expected}, got {status}: {payload}")
    return result


def _urllib_request(base_url: str) -> SmokeRequest:
    def request(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any] | str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                return response.status, _decode_response(response.read(), response.headers.get("content-type", ""))
        except urllib.error.HTTPError as exc:
            return exc.code, _decode_response(exc.read(), exc.headers.get("content-type", ""))

    return request


def _decode_response(payload: bytes, content_type: str) -> dict[str, Any] | str:
    text = payload.decode("utf-8")
    if "application/json" not in content_type:
        return text
    decoded = json.loads(text) if text else {}
    return decoded if isinstance(decoded, dict) else {"value": decoded}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a live Fusion SSE smoke test.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--session-id")
    parser.add_argument("--workspace-path")
    parser.add_argument("--message", default=DEFAULT_MESSAGE)
    parser.add_argument("--allow-error", action="store_true")
    parser.add_argument(
        "--orchestrator",
        action="store_true",
        help="Use the deterministic Fusion orchestrator path instead of the external A1 runtime.",
    )
    args = parser.parse_args()

    result = run_fusion_sse_smoke(
        base_url=args.base_url,
        session_id=args.session_id,
        workspace_path=args.workspace_path,
        message=args.message,
        allow_error=args.allow_error,
        orchestrator=args.orchestrator,
    )
    print(
        json.dumps(
            {
                "session_id": result.session_id,
                "event_types": result.event_types,
                "trace_types": result.trace_types,
                "done_ok": result.done_ok,
            },
            indent=2,
        )
    )
    return 0


def _message_body(message: str, *, orchestrator: bool) -> dict[str, Any]:
    body: dict[str, Any] = {"message": message, "files": []}
    if orchestrator:
        body["orchestrator"] = True
    return body


if __name__ == "__main__":
    raise SystemExit(main())
