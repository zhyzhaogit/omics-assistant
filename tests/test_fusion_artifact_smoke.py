from scripts.smoke.fusion_artifact import FusionArtifactSmokeFailure, run_fusion_artifact_smoke

ARTIFACT_SSE = (
    "event: artifact_created\n"
    'data: {"type":"artifact_created","session_id":"artifact-smoke","metadata":{"name":"markers.csv","path":"results/markers.csv","mime_type":"text/csv","size_bytes":17}}\n\n'
    "event: final_answer\n"
    'data: {"type":"final_answer","session_id":"artifact-smoke","content":"artifact ready","metadata":{}}\n\n'
    "event: done\n"
    'data: {"type":"done","session_id":"artifact-smoke","metadata":{"ok":true}}\n\n'
)


def test_fusion_artifact_smoke_verifies_artifact_listing_tree_preview_and_content():
    calls: list[tuple[str, str, dict | None]] = []
    artifact = {
        "id": "artifact-1",
        "name": "markers.csv",
        "path": "results/markers.csv",
        "mime_type": "text/csv",
        "size_bytes": 17,
    }

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            return 200, ARTIFACT_SSE
        if method == "GET" and path.endswith("/artifacts"):
            return 200, {"artifacts": [artifact]}
        if method == "GET" and path.endswith("/artifacts/tree"):
            return 200, {"tree": [{"type": "directory", "name": "results", "children": [{"type": "file", **artifact}]}]}
        if method == "GET" and path.endswith("/preview"):
            return 200, {
                "kind": "table",
                "name": "markers.csv",
                "columns": ["gene", "score"],
                "rows": [["A", "1"]],
                "truncated": False,
            }
        if method == "GET" and path.endswith("/content"):
            return 200, b"gene,score\nA,1\n"
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_fusion_artifact_smoke(
        base_url="http://fusion.test",
        session_id="artifact-smoke",
        request=fake_request,
    )

    assert result.session_id == "artifact-smoke"
    assert result.artifact_id == "artifact-1"
    assert result.preview_kind == "table"
    assert result.content_bytes == b"gene,score\nA,1\n"
    assert [call[:2] for call in calls] == [
        ("GET", "/health"),
        ("POST", "/api/v1/sessions"),
        ("POST", "/api/v1/sessions/artifact-smoke/messages"),
        ("GET", "/api/v1/sessions/artifact-smoke/artifacts"),
        ("GET", "/api/v1/sessions/artifact-smoke/artifacts/tree"),
        ("GET", "/api/v1/sessions/artifact-smoke/artifacts/artifact-1/preview"),
        ("GET", "/api/v1/sessions/artifact-smoke/artifacts/artifact-1/content"),
    ]
    assert calls[2][2] == {
        "message": "A marker table already exists at results/markers.csv. Return only that artifact path.",
        "files": [],
    }


def test_fusion_artifact_smoke_can_use_deterministic_orchestrator_mode():
    message_bodies: list[dict | None] = []
    artifact = {
        "id": "artifact-1",
        "name": "orchestrator_summary.csv",
        "path": "results/orchestrator_summary.csv",
        "mime_type": "text/csv",
        "size_bytes": 17,
    }

    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            message_bodies.append(body)
            return 200, ARTIFACT_SSE
        if method == "GET" and path.endswith("/artifacts"):
            return 200, {"artifacts": [artifact]}
        if method == "GET" and path.endswith("/artifacts/tree"):
            return 200, {"tree": [{"type": "file", **artifact}]}
        if method == "GET" and path.endswith("/preview"):
            return 200, {"kind": "table", "name": artifact["name"], "columns": [], "rows": []}
        if method == "GET" and path.endswith("/content"):
            return 200, b"metric,value\n"
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_fusion_artifact_smoke(
        base_url="http://fusion.test",
        session_id="artifact-smoke",
        request=fake_request,
        orchestrator=True,
    )

    assert result.artifact_id == "artifact-1"
    assert message_bodies == [
        {
            "message": "A marker table already exists at results/markers.csv. Return only that artifact path.",
            "files": [],
            "orchestrator": True,
        }
    ]


def test_fusion_artifact_smoke_can_seed_workspace_file_before_stream(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            assert (tmp_path / "artifact-smoke/results/markers.csv").read_text() == "gene,score\nA,1\n"
            return 200, ARTIFACT_SSE
        if method == "GET" and path.endswith("/artifacts"):
            return 200, {"artifacts": [{"id": "artifact-1", "name": "markers.csv", "path": "results/markers.csv"}]}
        if method == "GET" and path.endswith("/artifacts/tree"):
            return 200, {"tree": [{"type": "file", "id": "artifact-1", "name": "markers.csv"}]}
        if method == "GET" and path.endswith("/preview"):
            return 200, {"kind": "table", "name": "markers.csv", "columns": [], "rows": []}
        if method == "GET" and path.endswith("/content"):
            return 200, b"gene,score\nA,1\n"
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_fusion_artifact_smoke(
        base_url="http://fusion.test",
        session_id="artifact-smoke",
        workspace_root=tmp_path,
        seed_artifact=True,
        request=fake_request,
    )

    assert result.artifact_id == "artifact-1"


def test_fusion_artifact_smoke_fails_when_stream_has_no_artifact_event():
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        return 200, "event: done\n" 'data: {"type":"done","metadata":{"ok":true}}\n\n'

    try:
        run_fusion_artifact_smoke(base_url="http://fusion.test", session_id="artifact-smoke", request=fake_request)
    except FusionArtifactSmokeFailure as exc:
        assert "did not produce artifact_created" in str(exc)
    else:
        raise AssertionError("expected FusionArtifactSmokeFailure")
