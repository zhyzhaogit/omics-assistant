from scripts.smoke.fusion_sse import FusionSseSmokeFailure, run_fusion_sse_smoke


def test_fusion_sse_smoke_creates_session_streams_and_checks_traces():
    calls: list[tuple[str, str, dict | None]] = []

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            return (
                200,
                "event: assistant_delta\n"
                'data: {"type":"assistant_delta","session_id":"sse-smoke","content":"hi","metadata":{}}\n\n'
                "event: done\n"
                'data: {"type":"done","session_id":"sse-smoke","metadata":{"ok":true}}\n\n',
            )
        if method == "GET" and path.endswith("/traces"):
            return 200, {"traces": [{"type": "assistant_delta"}, {"type": "done"}]}
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_fusion_sse_smoke(
        base_url="http://fusion.test",
        session_id="sse-smoke",
        request=fake_request,
    )

    assert result.session_id == "sse-smoke"
    assert result.event_types == ["assistant_delta", "done"]
    assert result.trace_types == ["assistant_delta", "done"]
    assert result.done_ok is True
    assert [call[:2] for call in calls] == [
        ("GET", "/health"),
        ("POST", "/api/v1/sessions"),
        ("POST", "/api/v1/sessions/sse-smoke/messages"),
        ("GET", "/api/v1/sessions/sse-smoke/traces"),
    ]
    assert calls[2][2] == {"message": "Fusion SSE smoke: respond with a short health check.", "files": []}


def test_fusion_sse_smoke_can_use_deterministic_orchestrator_mode():
    message_bodies: list[dict | None] = []

    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            message_bodies.append(body)
            return (
                200,
                "event: final_answer\n"
                'data: {"type":"final_answer","session_id":"sse-smoke","content":"ok","metadata":{}}\n\n'
                "event: done\n"
                'data: {"type":"done","session_id":"sse-smoke","metadata":{"ok":true}}\n\n',
            )
        if method == "GET" and path.endswith("/traces"):
            return 200, {"traces": [{"type": "final_answer"}, {"type": "done"}]}
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_fusion_sse_smoke(
        base_url="http://fusion.test",
        session_id="sse-smoke",
        request=fake_request,
        orchestrator=True,
    )

    assert result.done_ok is True
    assert message_bodies == [
        {"message": "Fusion SSE smoke: respond with a short health check.", "files": [], "orchestrator": True}
    ]


def test_fusion_sse_smoke_rejects_error_stream_without_allow_error():
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            return (
                200,
                "event: error\n"
                'data: {"type":"error","session_id":"sse-smoke","content":"Runtime unavailable","metadata":{"error_code":"runtime_unavailable"}}\n\n'
                "event: done\n"
                'data: {"type":"done","session_id":"sse-smoke","metadata":{"ok":false}}\n\n',
            )
        return 200, {"traces": [{"type": "error"}, {"type": "done"}]}

    try:
        run_fusion_sse_smoke(base_url="http://fusion.test", session_id="sse-smoke", request=fake_request)
    except FusionSseSmokeFailure as exc:
        assert "SSE stream ended with an error" in str(exc)
    else:
        raise AssertionError("expected FusionSseSmokeFailure")


def test_fusion_sse_smoke_accepts_error_stream_when_allow_error_is_true():
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path.endswith("/messages"):
            return (
                200,
                "event: error\n"
                'data: {"type":"error","session_id":"sse-smoke","content":"Runtime unavailable","metadata":{"error_code":"runtime_unavailable"}}\n\n'
                "event: done\n"
                'data: {"type":"done","session_id":"sse-smoke","metadata":{"ok":false}}\n\n',
            )
        return 200, {"traces": [{"type": "error"}, {"type": "done"}]}

    result = run_fusion_sse_smoke(
        base_url="http://fusion.test",
        session_id="sse-smoke",
        request=fake_request,
        allow_error=True,
    )

    assert result.event_types == ["error", "done"]
    assert result.done_ok is False
