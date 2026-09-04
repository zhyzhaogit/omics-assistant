from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.fusion_api.app.smoke_sse import _parse_sse_payloads
from services.fusion_api.app.smoke_upload import DEFAULT_BASE_URL, DEFAULT_WORKSPACE_ROOT

DEFAULT_ARTIFACT_MESSAGE = "A marker table already exists at results/markers.csv. Return only that artifact path."

class FusionArtifactSmokeFailure(RuntimeError):
    """Raised when Fusion does not complete an artifact-producing smoke flow."""


@dataclass(frozen=True, slots=True)
class FusionArtifactSmokeResult:
    session_id: str
    artifact_id: str
    preview_kind: str
    content_bytes: bytes


ArtifactRequest = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any] | str | bytes]]


def run_fusion_artifact_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    session_id: str | None = None,
    workspace_path: str | None = None,
    message: str = DEFAULT_ARTIFACT_MESSAGE,
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    seed_artifact: bool = False,
    orchestrator: bool = False,
    request: ArtifactRequest | None = None,
) -> FusionArtifactSmokeResult:
    session_id = session_id or f"artifact-smoke-{int(time.time())}"
    workspace_path = workspace_path or session_id
    request = request or _urllib_request(base_url.rstrip("/"))

    _expect_status(request("GET", "/health", None), 200, "health")
    if seed_artifact:
        _seed_workspace_artifact(workspace_root, workspace_path)
    _expect_status(
        request("POST", "/chat/sessions", {"session_id": session_id, "workspace_path": workspace_path}),
        200,
        "create session",
    )
    _status, stream = _expect_status(
        request("POST", f"/chat/sessions/{session_id}/messages", _message_body(message, orchestrator=orchestrator)),
        200,
        "stream message",
    )
    if not isinstance(stream, str):
        raise FusionArtifactSmokeFailure(f"artifact stream returned non-SSE payload: {stream}")
    events = _parse_sse_payloads(stream)
    artifact_event = next((event for event in events if event.get("type") == "artifact_created"), None)
    if artifact_event is None:
        raise FusionArtifactSmokeFailure("SSE stream did not produce artifact_created")

    _artifact_status, artifacts_payload = _expect_status(
        request("GET", f"/chat/sessions/{session_id}/artifacts", None),
        200,
        "list artifacts",
    )
    artifact = _first_artifact(artifacts_payload)
    artifact_id = str(artifact.get("id") or "")
    if not artifact_id:
        raise FusionArtifactSmokeFailure(f"listed artifact did not include id: {artifact}")

    _tree_status, tree_payload = _expect_status(
        request("GET", f"/chat/sessions/{session_id}/artifacts/tree", None),
        200,
        "artifact tree",
    )
    if not _tree_contains_artifact(tree_payload, artifact_id):
        raise FusionArtifactSmokeFailure(f"artifact tree did not include {artifact_id}: {tree_payload}")

    _preview_status, preview_payload = _expect_status(
        request("GET", f"/chat/sessions/{session_id}/artifacts/{artifact_id}/preview", None),
        200,
        "artifact preview",
    )
    if not isinstance(preview_payload, dict):
        raise FusionArtifactSmokeFailure(f"artifact preview returned non-JSON payload: {preview_payload}")
    preview_kind = str(preview_payload.get("kind") or "")
    if not preview_kind:
        raise FusionArtifactSmokeFailure(f"artifact preview did not include kind: {preview_payload}")

    _content_status, content_payload = _expect_status(
        request("GET", f"/chat/sessions/{session_id}/artifacts/{artifact_id}/content", None),
        200,
        "artifact content",
    )
    if not isinstance(content_payload, bytes) or not content_payload:
        raise FusionArtifactSmokeFailure("artifact content endpoint did not return bytes")

    return FusionArtifactSmokeResult(
        session_id=session_id,
        artifact_id=artifact_id,
        preview_kind=preview_kind,
        content_bytes=content_payload,
    )


def _first_artifact(payload: dict[str, Any] | str | bytes) -> dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("artifacts"), list) or not payload["artifacts"]:
        raise FusionArtifactSmokeFailure(f"artifact list did not include artifacts: {payload}")
    artifact = payload["artifacts"][0]
    if not isinstance(artifact, dict):
        raise FusionArtifactSmokeFailure(f"artifact entry was not an object: {artifact}")
    return artifact


def _seed_workspace_artifact(workspace_root: Path, workspace_path: str) -> None:
    target = workspace_root / workspace_path / "results/markers.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("gene,score\nA,1\n", encoding="utf-8")


def _tree_contains_artifact(payload: dict[str, Any] | str | bytes, artifact_id: str) -> bool:
    if not isinstance(payload, dict):
        return False
    return _tree_nodes_contain(payload.get("tree"), artifact_id)


def _tree_nodes_contain(nodes: Any, artifact_id: str) -> bool:
    if not isinstance(nodes, list):
        return False
    for node in nodes:
        if not isinstance(node, dict):
            continue
        if node.get("id") == artifact_id:
            return True
        if _tree_nodes_contain(node.get("children"), artifact_id):
            return True
    return False


def _expect_status(
    result: tuple[int, dict[str, Any] | str | bytes], expected: int, label: str
) -> tuple[int, dict[str, Any] | str | bytes]:
    status, payload = result
    if status != expected:
        raise FusionArtifactSmokeFailure(f"{label} expected {expected}, got {status}: {payload}")
    return result


def _urllib_request(base_url: str) -> ArtifactRequest:
    def request(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any] | str | bytes]:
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


def _decode_response(payload: bytes, content_type: str) -> dict[str, Any] | str | bytes:
    if "application/json" in content_type:
        decoded = json.loads(payload.decode("utf-8")) if payload else {}
        return decoded if isinstance(decoded, dict) else {"value": decoded}
    if "text/event-stream" in content_type:
        return payload.decode("utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a live Fusion artifact-producing smoke test.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--session-id")
    parser.add_argument("--workspace-path")
    parser.add_argument("--message", default=DEFAULT_ARTIFACT_MESSAGE)
    parser.add_argument("--workspace-root", type=Path, default=DEFAULT_WORKSPACE_ROOT)
    parser.add_argument("--seed-artifact", action="store_true")
    parser.add_argument(
        "--orchestrator",
        action="store_true",
        help="Use the deterministic Fusion orchestrator path instead of the external A1 runtime.",
    )
    args = parser.parse_args()

    result = run_fusion_artifact_smoke(
        base_url=args.base_url,
        session_id=args.session_id,
        workspace_path=args.workspace_path,
        message=args.message,
        workspace_root=args.workspace_root,
        seed_artifact=args.seed_artifact,
        orchestrator=args.orchestrator,
    )
    print(
        json.dumps(
            {
                "session_id": result.session_id,
                "artifact_id": result.artifact_id,
                "preview_kind": result.preview_kind,
                "content_bytes": len(result.content_bytes),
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
