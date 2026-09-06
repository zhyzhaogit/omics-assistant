from fastapi.testclient import TestClient

from services.executor.app.main import create_app


def test_executor_service_health():
    client = TestClient(create_app(workspace_root="/tmp"))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "biomni-executor"}


def test_executor_service_reports_language_environments(monkeypatch, tmp_path):
    from services.executor.app import main as executor_main

    def fake_which(command):
        return {"bash": "/bin/bash", "Rscript": None}.get(command)

    monkeypatch.setattr(executor_main.shutil, "which", fake_which)
    client = TestClient(create_app(workspace_root=str(tmp_path), max_output_bytes=1234))

    response = client.get("/environments")

    assert response.status_code == 200
    body = response.json()
    assert body["max_output_bytes"] == 1234
    languages = {language["id"]: language for language in body["languages"]}
    assert languages["python"]["available"] is True
    assert languages["python"]["command"]
    assert languages["bash"] == {"id": "bash", "available": True, "command": "/bin/bash"}
    assert languages["r"] == {"id": "r", "available": False, "command": None}


def test_executor_service_runs_python_in_workspace_and_captures_output(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "from pathlib import Path\nPath('result.txt').write_text('ok')\nprint('hello')",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "python"
    assert body["exit_code"] == 0
    assert body["stdout"] == "hello\n"
    assert body["stderr"] == ""
    assert body["timed_out"] is False
    assert (workspace / "result.txt").read_text() == "ok"


def test_executor_service_runs_bash_in_workspace(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "bash", "code": "pwd; echo done", "workspace_path": str(workspace), "timeout_seconds": 5},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0
    assert body["stdout"].splitlines() == [str(workspace), "done"]


def test_executor_service_rejects_workspace_outside_allowed_root(tmp_path):
    outside = tmp_path.parent / "outside-biomni-executor"
    outside.mkdir(exist_ok=True)
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "python", "code": "print('bad')", "workspace_path": str(outside), "timeout_seconds": 5},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe workspace path"


def test_executor_service_accepts_relative_workspace_under_allowed_root(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "python", "code": "print('ok')", "workspace_path": "sess-1", "timeout_seconds": 5},
    )

    assert response.status_code == 200
    assert response.json()["stdout"] == "ok\n"


def test_executor_service_rejects_relative_workspace_path_traversal(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "python", "code": "print('bad')", "workspace_path": "../bad", "timeout_seconds": 5},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe workspace path"


def test_executor_service_rejects_workspace_path_that_resolves_to_root(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    for workspace_path in (str(tmp_path), "."):
        response = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "print('bad')",
                "workspace_path": workspace_path,
                "timeout_seconds": 5,
            },
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "Unsafe workspace path"


def test_executor_service_times_out_long_running_code(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "import time\ntime.sleep(2)",
            "workspace_path": str(workspace),
            "timeout_seconds": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == -1
    assert body["timed_out"] is True
    assert "timed out" in body["stderr"].lower()


def test_executor_service_does_not_expose_ambient_secret_environment(monkeypatch, tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    monkeypatch.setenv("BIOMNI_API_KEY", "sk-secret-should-not-leak")
    monkeypatch.setenv("PASSWORD", "hunter2")
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "import os\nprint(os.environ.get('BIOMNI_API_KEY'))\nprint(os.environ.get('PASSWORD'))",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0
    assert "sk-secret-should-not-leak" not in body["stdout"]
    assert "hunter2" not in body["stdout"]
    assert body["stdout"].splitlines() == ["None", "None"]


def test_executor_service_truncates_large_stdout_and_stderr(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path), max_output_bytes=32))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "import sys\nprint('x' * 80)\nprint('y' * 80, file=sys.stderr)",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["exit_code"] == 0
    assert body["stdout_truncated"] is True
    assert body["stderr_truncated"] is True
    assert len(body["stdout"].encode("utf-8")) <= 32 + len("\n[truncated]\n".encode("utf-8"))
    assert len(body["stderr"].encode("utf-8")) <= 32 + len("\n[truncated]\n".encode("utf-8"))
    assert body["stdout"].endswith("\n[truncated]\n")
    assert body["stderr"].endswith("\n[truncated]\n")


def test_executor_service_reports_execution_profiles(monkeypatch, tmp_path):
    from services.executor.app import main as executor_main

    def fake_which(command):
        return {"bash": "/bin/bash", "Rscript": None}.get(command)

    monkeypatch.setattr(executor_main.shutil, "which", fake_which)
    client = TestClient(create_app(workspace_root=str(tmp_path), max_output_bytes=1234))

    response = client.get("/profiles")

    assert response.status_code == 200
    body = response.json()
    assert body["max_output_bytes"] == 1234
    profiles = {profile["id"]: profile for profile in body["profiles"]}
    assert profiles["python-general"] == {
        "id": "python-general",
        "language": "python",
        "available": True,
        "description": "General Python execution environment",
        "packages": [],
        "default": True,
    }
    assert profiles["bash-general"] == {
        "id": "bash-general",
        "language": "bash",
        "available": True,
        "description": "General Bash execution environment",
        "packages": [],
        "default": True,
    }
    assert profiles["r-base"] == {
        "id": "r-base",
        "language": "r",
        "available": False,
        "description": "Standalone base R execution environment",
        "packages": ["base", "stats", "utils", "graphics", "grDevices"],
        "default": True,
        "reason": "Rscript not found and no r-base runner configured",
    }
    assert "http://" not in response.text


def test_executor_service_rejects_unknown_profile_id(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "profile_id": "python-missing",
            "code": "print('bad')",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unknown executor profile"


def test_executor_service_rejects_profile_language_mismatch(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "python",
            "profile_id": "bash-general",
            "code": "print('bad')",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Executor profile language mismatch"


def test_executor_service_execute_response_includes_default_profile_id(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "python", "code": "print('ok')", "workspace_path": str(workspace), "timeout_seconds": 5},
    )

    assert response.status_code == 200
    assert response.json()["profile_id"] == "python-general"


def test_executor_service_routes_r_base_profile_to_configured_runner(monkeypatch, tmp_path):
    from services.executor.app import main as executor_main

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return b'{"language":"r","profile_id":"r-base","stdout":"3.14\\n","stderr":"","exit_code":0,"timed_out":false}'

    calls = []

    def fake_which(command):
        return {"bash": "/bin/bash", "Rscript": None}.get(command)

    def fake_urlopen(request, timeout):
        calls.append((request.full_url, request.data.decode("utf-8"), timeout))
        return FakeResponse()

    monkeypatch.setattr(executor_main.shutil, "which", fake_which)
    monkeypatch.setattr(executor_main.urllib_request, "urlopen", fake_urlopen)
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    workspace = tmp_path / "sess-r"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={
            "language": "r",
            "profile_id": "r-base",
            "code": "print(pi)",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 200
    assert response.json()["profile_id"] == "r-base"
    assert response.json()["stdout"] == "3.14\n"
    assert calls[0][0] == "http://executor-r-base:8011/execute"
    assert '"profile_id": "r-base"' in calls[0][1]
    assert calls[0][2] == 10


def test_session_execution_persists_state_per_session(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws"
    workspace.mkdir()

    payload = {"language": "python", "code": "x = 21 * 2", "workspace_path": str(workspace),
               "timeout_seconds": 10, "session_key": "sess-1"}
    first = client.post("/execute", json=payload)
    assert first.status_code == 200
    assert first.json()["exit_code"] == 0

    second = client.post("/execute", json={**payload, "code": "print(x)"})
    assert second.status_code == 200
    body = second.json()
    assert body["exit_code"] == 0
    assert "42" in body["stdout"]

    other = client.post("/execute", json={**payload, "session_key": "sess-2", "code": "print(x)"})
    body = other.json()
    assert body["exit_code"] == 1
    assert "NameError" in body["stderr"]


def test_session_execution_stream_reports_persisted_output(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws"
    workspace.mkdir()

    payload = {"language": "python", "code": "total = 3 + 4", "workspace_path": str(workspace),
               "timeout_seconds": 10, "session_key": "stream-1"}
    assert client.post("/execute", json=payload).status_code == 200

    stream = client.post("/execute/stream", json={**payload, "code": "print(total)"})
    assert stream.status_code == 200
    assert "7" in stream.text
    assert "execution_completed" in stream.text
