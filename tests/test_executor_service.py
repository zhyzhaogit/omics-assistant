from fastapi.testclient import TestClient

from services.executor.app.main import create_app


def test_executor_service_health():
    client = TestClient(create_app(workspace_root="/tmp"))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "omics-assistant-executor"}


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
    assert body["python_package_install_available"] is False
    monkeypatch.setattr(executor_main.shutil, "which", lambda name: "/bin/uv" if name == "uv" else fake_which(name))
    assert client.get("/environments").json()["python_package_install_available"] is True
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


def test_executor_caps_worker_blas_threads_by_default(monkeypatch, tmp_path):
    from services.executor.app.main import _execution_environment

    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        monkeypatch.delenv(key, raising=False)

    env = _execution_environment(tmp_path)
    assert env["MPLBACKEND"] == "Agg"
    assert env["OPENBLAS_NUM_THREADS"] == "1"
    assert env["OMP_NUM_THREADS"] == "1"

    workspace = tmp_path / "sess-threads"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "import os\nprint(os.environ.get('OPENBLAS_NUM_THREADS'), os.environ.get('OMP_NUM_THREADS'), os.environ.get('MPLBACKEND'))",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )
    assert response.status_code == 200
    assert response.json()["stdout"].strip() == "1 1 Agg"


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
    assert len(body["stdout"].encode("utf-8")) <= 32 + len(b"\n[truncated]\n")
    assert len(body["stderr"].encode("utf-8")) <= 32 + len(b"\n[truncated]\n")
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
            return (
                b'{"language":"r","profile_id":"r-base","stdout":"3.14\\n","stderr":"","exit_code":0,"timed_out":false}'
            )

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

    payload = {
        "language": "python",
        "code": "x = 21 * 2",
        "workspace_path": str(workspace),
        "timeout_seconds": 10,
        "session_key": "sess-1",
    }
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


def test_session_workers_are_owned_by_their_executor_app(tmp_path):
    workspace = tmp_path / "isolated-apps"
    workspace.mkdir()
    app_a = create_app(workspace_root=str(tmp_path))
    app_b = create_app(workspace_root=str(tmp_path))
    client_a = TestClient(app_a)
    client_b = TestClient(app_b)
    payload = {
        "language": "python",
        "workspace_path": str(workspace),
        "timeout_seconds": 5,
        "session_key": "same-session-key",
    }

    assert client_a.post("/execute", json={**payload, "code": "app_local_value = 42"}).json()["exit_code"] == 0
    isolated = client_b.post("/execute", json={**payload, "code": "print(app_local_value)"}).json()

    assert app_a.state.executor_sessions is not app_b.state.executor_sessions
    assert isolated["exit_code"] == 1
    assert "NameError" in isolated["stderr"]
    app_a.state.executor_sessions.shutdown()
    unaffected = client_b.post("/execute", json={**payload, "code": "print('still-running')"}).json()
    assert unaffected["exit_code"] == 0
    assert unaffected["stdout"].strip() == "still-running"
    app_b.state.executor_sessions.shutdown()


def test_session_execution_stream_reports_persisted_output(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws"
    workspace.mkdir()

    payload = {
        "language": "python",
        "code": "total = 3 + 4",
        "workspace_path": str(workspace),
        "timeout_seconds": 10,
        "session_key": "stream-1",
    }
    assert client.post("/execute", json=payload).status_code == 200

    stream = client.post("/execute/stream", json={**payload, "code": "print(total)"})
    assert stream.status_code == 200
    assert "7" in stream.text
    assert "execution_completed" in stream.text


def test_session_timeout_kills_process_tree_and_resets_namespace(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws-timeout"
    workspace.mkdir()
    payload = {
        "language": "python",
        "workspace_path": str(workspace),
        "timeout_seconds": 1,
        "session_key": "timeout-session",
        "run_id": "run-timeout",
    }
    response = client.post(
        "/execute",
        json={
            **payload,
            "code": "x = 42\nimport subprocess\nsubprocess.Popen(['bash', '-lc', 'sleep 1.5; touch late-marker'])\nimport time\ntime.sleep(5)",
        },
    )
    assert response.status_code == 200
    assert response.json()["timed_out"] is True
    assert response.json()["namespace_reset"] is True
    import time

    time.sleep(1)
    assert not (workspace / "late-marker").exists()

    follow_up = client.post("/execute", json={**payload, "run_id": "run-follow-up", "code": "print(x)"})
    assert follow_up.json()["exit_code"] == 1
    assert "NameError" in follow_up.json()["stderr"]


def test_session_python_runs_outside_executor_api_process(tmp_path):
    import os

    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws-child"
    workspace.mkdir()
    response = client.post(
        "/execute",
        json={
            "language": "python",
            "code": "import os; print(os.getpid())",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
            "session_key": "child-session",
        },
    )
    assert int(response.json()["stdout"].strip()) != os.getpid()


def test_cancelled_session_run_kills_descendants_and_reports_namespace_reset(tmp_path):
    import threading
    import time

    client = TestClient(create_app(workspace_root=str(tmp_path)))
    workspace = tmp_path / "ws-cancel"
    workspace.mkdir()
    result = {}

    def execute():
        result["response"] = client.post(
            "/execute",
            json={
                "language": "python",
                "code": "import subprocess, time\nfrom pathlib import Path\nsubprocess.Popen(['bash', '-lc', 'sleep 1; touch cancelled-marker'])\nPath('execution-started').touch()\ntime.sleep(10)",
                "workspace_path": str(workspace),
                "timeout_seconds": 20,
                "session_key": "cancel-session",
                "run_id": "run-cancel",
            },
        )

    worker = threading.Thread(target=execute)
    worker.start()
    started_marker = workspace / "execution-started"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not started_marker.exists():
        time.sleep(0.02)
    assert started_marker.exists()

    cancel = client.post("/runs/run-cancel/cancel")
    assert cancel.json() == {
        "run_id": "run-cancel",
        "accepted": True,
        "terminated": True,
        "cancelled": True,
        "namespace_reset": True,
    }
    worker.join(timeout=2)
    assert not worker.is_alive()
    body = result["response"].json()
    assert body["cancelled"] is True
    assert body["namespace_reset"] is True
    time.sleep(1.1)
    assert not (workspace / "cancelled-marker").exists()


def test_session_cancel_is_latched_before_setsid_readiness(tmp_path, monkeypatch):
    import multiprocessing
    import threading
    import time

    from services.executor.app import sessions

    entered = multiprocessing.Event()
    release = multiprocessing.Event()
    original_worker = sessions._worker
    original_terminate = sessions._Session.terminate
    terminate_attempts = 0

    def delayed_worker(connection, identity=None):
        entered.set()
        release.wait(timeout=2)
        original_worker(connection, identity)

    monkeypatch.setattr(sessions, "_worker", delayed_worker)
    registry = sessions.SessionRegistry()

    def initially_unconfirmed_terminate(self, reason):
        nonlocal terminate_attempts
        terminate_attempts += 1
        if terminate_attempts == 1:
            return False
        return original_terminate(self, reason)

    monkeypatch.setattr(sessions._Session, "terminate", initially_unconfirmed_terminate)
    workspace = tmp_path / "ready-barrier"
    workspace.mkdir()
    result = {}

    def truncate(text, _limit):
        return text, False

    thread = threading.Thread(
        target=lambda: result.setdefault(
            "execution",
            registry.execute(
                "ready-barrier-session",
                "import subprocess, time\nsubprocess.Popen(['bash', '-lc', 'sleep 0.5; touch escaped-marker'])\ntime.sleep(5)",
                workspace,
                10,
                100_000,
                truncate,
                run_id="ready-barrier-run",
            ),
        )
    )
    thread.start()
    assert entered.wait(timeout=1)
    assert registry.cancel_run("ready-barrier-run") == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    release.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result["execution"]["cancelled"] is True
    assert registry.cancel_run("ready-barrier-run") == {
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }
    time.sleep(0.7)
    assert not (workspace / "escaped-marker").exists()


def test_lru_eviction_reports_namespace_reset_on_next_session_use(tmp_path, monkeypatch):
    from services.executor.app import sessions

    monkeypatch.setattr(sessions, "MAX_SESSIONS", 2)
    workspace = tmp_path / "ws-eviction"
    workspace.mkdir()
    app = create_app(workspace_root=str(tmp_path))
    client = TestClient(app)

    base = {
        "language": "python",
        "workspace_path": str(workspace),
        "timeout_seconds": 5,
    }
    assert client.post("/execute", json={**base, "session_key": "lru-s0", "code": "x = 42"}).json()["exit_code"] == 0
    assert client.post("/execute", json={**base, "session_key": "lru-s1", "code": "pass"}).json()["exit_code"] == 0
    assert client.post("/execute", json={**base, "session_key": "lru-s2", "code": "pass"}).json()["exit_code"] == 0

    revisited = client.post(
        "/execute",
        json={**base, "session_key": "lru-s0", "code": "print(x)"},
    ).json()
    assert revisited["exit_code"] == 1
    assert "NameError" in revisited["stderr"]
    assert revisited["namespace_reset"] is True
    assert revisited["reset_reason"] == "evicted"


def test_idle_worker_death_reports_namespace_reset_on_next_use(tmp_path):
    import os
    import signal

    workspace = tmp_path / "ws-worker-death"
    workspace.mkdir()
    app = create_app(workspace_root=str(tmp_path))
    client = TestClient(app)
    session_key = "unexpected-worker-death"
    base = {
        "language": "python",
        "workspace_path": str(workspace),
        "timeout_seconds": 5,
        "session_key": session_key,
    }
    assert client.post("/execute", json={**base, "code": "x = 42"}).json()["exit_code"] == 0
    session = app.state.executor_sessions.sessions[session_key]
    process = session.process
    assert process is not None
    os.kill(process.pid, signal.SIGKILL)
    process.join(timeout=1)

    revisited = client.post("/execute", json={**base, "code": "print(x)"}).json()
    assert revisited["exit_code"] == 1
    assert "NameError" in revisited["stderr"]
    assert revisited["namespace_reset"] is True
    assert revisited["reset_reason"] == "worker_terminated"


def test_session_registry_shutdown_terminates_active_worker(tmp_path):
    import threading
    import time

    from services.executor.app import sessions

    registry = sessions.SessionRegistry()
    workspace = tmp_path / "registry-shutdown"
    workspace.mkdir()
    result = {}

    def truncate(text, _limit):
        return text, False

    thread = threading.Thread(
        target=lambda: result.setdefault(
            "execution",
            registry.execute(
                "registry-shutdown-session",
                "from pathlib import Path\nimport time\nPath('started').touch()\ntime.sleep(5)",
                workspace,
                10,
                100_000,
                truncate,
                run_id="registry-shutdown-run",
            ),
        )
    )
    thread.start()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not (workspace / "started").exists():
        time.sleep(0.01)
    assert (workspace / "started").exists()
    registry.shutdown()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert not registry.sessions
    assert result["execution"]["cancelled"] is True
    assert result["execution"]["namespace_reset"] is True


def test_session_registry_shutdown_rejects_queued_admission_without_starting_worker(tmp_path):
    import threading

    from fastapi import HTTPException

    from services.executor.app import sessions

    registry = sessions.SessionRegistry()
    workspace = tmp_path / "registry-queued"
    workspace.mkdir()
    session = registry._acquire("queued-session", workspace=workspace)
    session.execution_lock.acquire()
    outcome = {}

    def truncate(text, _limit):
        return text, False

    def execute():
        try:
            registry.execute(
                "queued-session",
                "from pathlib import Path; Path('must-not-run').touch()",
                workspace,
                10,
                100_000,
                truncate,
                run_id="queued-run",
            )
        except Exception as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=execute)
    thread.start()
    registry.shutdown()
    session.execution_lock.release()
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert isinstance(outcome.get("error"), HTTPException)
    assert outcome["error"].status_code == 503
    assert not (workspace / "must-not-run").exists()


def test_session_registry_shutdown_reports_unconfirmed_worker_cleanup(monkeypatch):
    import pytest

    from services.executor.app import sessions

    class FakeProcess:
        def is_alive(self):
            return True

    registry = sessions.SessionRegistry()
    session = registry._acquire("unconfirmed-shutdown")
    session.process = FakeProcess()
    monkeypatch.setattr(session, "terminate", lambda _reason: False)

    with pytest.raises(RuntimeError, match="unconfirmed-shutdown"):
        registry.shutdown()
    assert registry.sessions["unconfirmed-shutdown"] is session


def test_session_terminate_preserves_exact_handles_until_proof_succeeds(monkeypatch):
    import pytest

    from services.executor.app import sessions

    class FakeProcess:
        def __init__(self):
            self.pid = 12345

        def is_alive(self):
            return False

        def join(self, timeout=None):
            return None

    class FakeConnection:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    session = sessions._Session()
    process = FakeProcess()
    connection = FakeConnection()
    session.process = process
    session.connection = connection
    session.process_group_id = process.pid
    proofs = iter([False, False, True])
    monkeypatch.setattr(sessions, "_kill_process_group", lambda _pgid: None)
    monkeypatch.setattr(sessions, "_wait_process_group_gone", lambda _pgid: next(proofs))

    assert session.terminate("cancelled") is False
    assert session.process is process
    assert session.connection is connection
    assert session.process_group_id == process.pid
    assert connection.closed is False

    with pytest.raises(RuntimeError, match="termination is unconfirmed"):
        session.prepare_worker()
    assert session.process is process
    assert session.connection is connection
    assert session.process_group_id == process.pid

    assert session.terminate("cancelled") is True
    assert session.process is None
    assert session.connection is None
    assert session.process_group_id is None
    assert connection.closed is True
