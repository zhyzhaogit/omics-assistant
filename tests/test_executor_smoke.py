
import pytest
from scripts.smoke.executor_smoke import ExecutorSmokeFailure, run_executor_smoke, run_executor_stream_smoke


def test_executor_smoke_runs_python_bash_timeout_and_workspace_guard(tmp_path):
    workspace = tmp_path / "smoke-executor"
    calls: list[tuple[str, str, dict | None]] = []

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {
                "profiles": [
                    {"id": "python-general", "language": "python", "available": True},
                    {"id": "bash-general", "language": "bash", "available": True},
                ]
            }
        if method == "POST" and path == "/execute" and body["language"] == "python":
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace / "executor-smoke.txt").write_text("ok", encoding="utf-8")
            return 200, {"language": "python", "stdout": "py-ok\n", "stderr": "", "exit_code": 0, "timed_out": False}
        if method == "POST" and path == "/execute" and body["language"] == "bash":
            return 200, {"language": "bash", "stdout": "bash-ok\n", "stderr": "", "exit_code": 0, "timed_out": False}
        raise AssertionError(f"unexpected request: {method} {path}")

    result = run_executor_smoke(
        base_url="http://executor.test",
        workspace_root=tmp_path,
        workspace_path="smoke-executor",
        request_json=fake_request,
    )

    assert result.workspace_path == workspace
    assert result.python_stdout == "py-ok\n"
    assert result.bash_stdout == "bash-ok\n"
    assert result.workspace_file_verified is True
    assert result.profiles["python-general"]["available"] is True
    assert [call[:2] for call in calls] == [
        ("GET", "/health"),
        ("GET", "/profiles"),
        ("POST", "/execute"),
        ("POST", "/execute"),
    ]


def test_executor_stream_smoke_verifies_stdout_order_and_workspace_file(tmp_path):
    workspace = tmp_path / "stream-smoke"
    json_calls: list[tuple[str, str, dict | None]] = []
    stream_calls: list[tuple[str, str, dict | None]] = []

    def fake_request_json(method: str, path: str, body: dict | None = None):
        json_calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {"profiles": [{"id": "python-general", "language": "python", "available": True}]}
        raise AssertionError(f"unexpected json request: {method} {path} {body}")

    def fake_request_stream(method: str, path: str, body: dict | None = None):
        stream_calls.append((method, path, body))
        assert method == "POST"
        assert path == "/execute/stream"
        assert body is not None
        assert body["language"] == "python"
        assert body["profile_id"] == "python-general"
        assert body["workspace_path"] == "stream-smoke"
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "executor-stream-smoke.txt").write_text("stream-ok", encoding="utf-8")
        return 200, "\n".join(
            [
                "event: execution_started",
                'data: {"type":"execution_started","metadata":{"profile_id":"python-general"}}',
                "",
                "event: execution_stdout",
                'data: {"type":"execution_stdout","content":"stream-start\\n","metadata":{"stream":"stdout"}}',
                "",
                "event: execution_stdout",
                'data: {"type":"execution_stdout","content":"stream-end\\n","metadata":{"stream":"stdout"}}',
                "",
                "event: execution_completed",
                'data: {"type":"execution_completed","metadata":{"exit_code":0,"timed_out":false,"ok":true}}',
                "",
            ]
        )

    result = run_executor_stream_smoke(
        base_url="http://executor.test",
        workspace_root=tmp_path,
        workspace_path="stream-smoke",
        request_json=fake_request_json,
        request_stream=fake_request_stream,
    )

    assert result.workspace_path == workspace
    assert result.stdout_chunks == ["stream-start\n", "stream-end\n"]
    assert result.completed_ok is True
    assert result.workspace_file_verified is True
    assert [call[:2] for call in json_calls] == [("GET", "/health"), ("GET", "/profiles")]
    assert [call[:2] for call in stream_calls] == [("POST", "/execute/stream")]


def test_executor_smoke_fails_when_python_result_file_is_missing(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {
                "profiles": [
                    {"id": "python-general", "language": "python", "available": True},
                    {"id": "bash-general", "language": "bash", "available": True},
                ]
            }
        return 200, {"language": body["language"], "stdout": "ok\n", "stderr": "", "exit_code": 0, "timed_out": False}

    with pytest.raises(ExecutorSmokeFailure, match="executor output file was not found"):
        run_executor_smoke(
            base_url="http://executor.test",
            workspace_root=tmp_path,
            workspace_path="smoke-executor",
            request_json=fake_request,
        )


def test_executor_smoke_validates_profile_inventory(tmp_path):
    workspace = tmp_path / "smoke-executor"
    calls: list[tuple[str, str, dict | None]] = []

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {
                "profiles": [
                    {"id": "python-general", "language": "python", "available": True},
                    {"id": "bash-general", "language": "bash", "available": True},
                    {"id": "r-base", "language": "r", "available": False, "reason": "Rscript not found"},
                ]
            }
        if method == "POST" and path == "/execute" and body["language"] == "python":
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace / "executor-smoke.txt").write_text("ok", encoding="utf-8")
            assert body["profile_id"] == "python-general"
            return 200, {
                "language": "python",
                "profile_id": "python-general",
                "stdout": "py-ok\n",
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
            }
        if method == "POST" and path == "/execute" and body["language"] == "bash":
            assert body["profile_id"] == "bash-general"
            return 200, {
                "language": "bash",
                "profile_id": "bash-general",
                "stdout": "bash-ok\n",
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
            }
        raise AssertionError(f"unexpected request: {method} {path} {body}")

    result = run_executor_smoke(
        base_url="http://executor.test",
        workspace_root=tmp_path,
        workspace_path="smoke-executor",
        request_json=fake_request,
    )

    assert result.profiles["python-general"]["available"] is True
    assert result.profiles["r-base"]["available"] is False
    assert [call[:2] for call in calls] == [
        ("GET", "/health"),
        ("GET", "/profiles"),
        ("POST", "/execute"),
        ("POST", "/execute"),
    ]


def test_r_base_executor_smoke_runs_base_r_profile(tmp_path):
    workspace = tmp_path / "smoke-r-base"
    calls: list[tuple[str, str, dict | None]] = []

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {"profiles": [{"id": "r-base", "language": "r", "available": True}]}
        if method == "POST" and path == "/execute":
            assert body == {
                "language": "r",
                "profile_id": "r-base",
                "code": "cat(pi, '\\n')",
                "workspace_path": "smoke-r-base",
                "timeout_seconds": 30,
            }
            workspace.mkdir(parents=True, exist_ok=True)
            return 200, {
                "language": "r",
                "profile_id": "r-base",
                "stdout": "3.141593 \n",
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
            }
        raise AssertionError(f"unexpected request: {method} {path} {body}")

    from scripts.smoke.executor_smoke import run_r_base_executor_smoke

    result = run_r_base_executor_smoke(
        base_url="http://r-base.test",
        workspace_root=tmp_path,
        workspace_path="smoke-r-base",
        request_json=fake_request,
    )

    assert result.r_stdout.startswith("3.14159")
    assert result.profiles["r-base"]["available"] is True
    assert [call[:2] for call in calls] == [("GET", "/health"), ("GET", "/profiles"), ("POST", "/execute")]


def test_executor_smoke_suite_can_include_r_base_runner(tmp_path):
    workspace = tmp_path / "suite-executor"
    r_workspace = tmp_path / "suite-r-base"

    def fake_executor_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {
                "profiles": [
                    {"id": "python-general", "language": "python", "available": True},
                    {"id": "bash-general", "language": "bash", "available": True},
                ]
            }
        if method == "POST" and path == "/execute" and body["language"] == "python":
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace / "executor-smoke.txt").write_text("ok", encoding="utf-8")
            return 200, {"language": "python", "stdout": "py-ok\n", "stderr": "", "exit_code": 0, "timed_out": False}
        if method == "POST" and path == "/execute" and body["language"] == "bash":
            return 200, {"language": "bash", "stdout": "bash-ok\n", "stderr": "", "exit_code": 0, "timed_out": False}
        raise AssertionError(f"unexpected executor request: {method} {path} {body}")

    def fake_r_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "GET" and path == "/profiles":
            return 200, {"profiles": [{"id": "r-base", "language": "r", "available": True}]}
        if method == "POST" and path == "/execute":
            r_workspace.mkdir(parents=True, exist_ok=True)
            return 200, {"language": "r", "stdout": "3.141593 \n", "stderr": "", "exit_code": 0, "timed_out": False}
        raise AssertionError(f"unexpected r request: {method} {path} {body}")

    from scripts.smoke.executor_smoke import run_executor_smoke_suite

    result = run_executor_smoke_suite(
        executor_base_url="http://executor.test",
        r_base_url="http://r-base.test",
        workspace_root=tmp_path,
        workspace_path="suite-executor",
        r_base_workspace_path="suite-r-base",
        include_r_base=True,
        executor_request_json=fake_executor_request,
        r_base_request_json=fake_r_request,
    )

    assert result.executor.workspace_file_verified is True
    assert result.r_base is not None
    assert result.r_base.r_stdout.startswith("3.14159")
