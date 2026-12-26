import pytest

from scripts.smoke.fusion_upload import SmokeFailure, run_upload_smoke


def test_fusion_upload_smoke_exercises_real_session_upload_and_duplicate_flow(tmp_path):
    calls: list[tuple[str, str, dict | bytes | None]] = []
    payload = b"gene,count\nA,9\n"
    upload_count = 0

    def fake_request(method: str, path: str, body: dict | bytes | None = None):
        nonlocal upload_count
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            assert isinstance(body, dict)
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and "/files/upload?" in path:
            assert isinstance(body, bytes)
            upload_count += 1
            if upload_count > 1:
                return 409, {"detail": "File already exists"}
            upload_path = tmp_path / "smoke-session/uploads/matrix.csv"
            upload_path.parent.mkdir(parents=True)
            upload_path.write_bytes(body)
            return 201, {"path": "uploads/matrix.csv", "size_bytes": len(payload)}
        if method == "GET" and path.endswith("/files"):
            return 200, {"files": [{"path": "uploads/matrix.csv", "size_bytes": len(payload)}]}
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_upload_smoke(
        base_url="http://fusion.test",
        workspace_root=tmp_path,
        session_id="smoke-session",
        request_json=fake_request,
        payload=payload,
    )

    assert result.session_id == "smoke-session"
    assert result.uploaded_path == tmp_path / "smoke-session/uploads/matrix.csv"
    assert result.duplicate_status == 409
    assert result.file_bytes_verified is True
    assert [call[:2] for call in calls] == [
        ("GET", "/health"),
        ("POST", "/api/v1/sessions"),
        ("POST", "/api/v1/sessions/smoke-session/files/upload?filename=matrix.csv"),
        ("POST", "/api/v1/sessions/smoke-session/files/upload?filename=matrix.csv"),
        ("GET", "/api/v1/sessions/smoke-session/files"),
    ]


def test_fusion_upload_smoke_fails_when_uploaded_bytes_are_not_visible_in_workspace(tmp_path):
    def fake_request(method: str, path: str, body: dict | bytes | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            assert isinstance(body, dict)
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and "/files/upload?" in path:
            return 201, {"path": "uploads/matrix.csv", "size_bytes": 15}
        return 200, {"files": []}

    with pytest.raises(SmokeFailure, match="uploaded file bytes were not found"):
        run_upload_smoke(
            base_url="http://fusion.test",
            workspace_root=tmp_path,
            session_id="smoke-session",
            request_json=fake_request,
        )


def test_fusion_upload_smoke_retries_transient_health_connection_reset(tmp_path):
    health_attempts = 0
    payload = b"gene,count\nA,9\n"

    def fake_request(method: str, path: str, body: dict | bytes | None = None):
        nonlocal health_attempts
        if method == "GET" and path == "/health":
            health_attempts += 1
            if health_attempts < 3:
                raise ConnectionResetError("service is still accepting connections")
            return 200, {"status": "ok"}
        if method == "POST" and path == "/api/v1/sessions":
            assert isinstance(body, dict)
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and "/files/upload?" in path:
            assert isinstance(body, bytes)
            upload_path = tmp_path / "smoke-session/uploads/matrix.csv"
            if upload_path.exists():
                return 409, {"detail": "File already exists"}
            upload_path.parent.mkdir(parents=True)
            upload_path.write_bytes(body)
            return 201, {"path": "uploads/matrix.csv", "size_bytes": len(payload)}
        if method == "GET" and path.endswith("/files"):
            return 200, {"files": [{"path": "uploads/matrix.csv", "size_bytes": len(payload)}]}
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_upload_smoke(
        base_url="http://fusion.test",
        workspace_root=tmp_path,
        session_id="smoke-session",
        request_json=fake_request,
        payload=payload,
        health_delay_seconds=0,
    )

    assert health_attempts == 3
    assert result.file_bytes_verified is True
