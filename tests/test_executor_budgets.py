from __future__ import annotations

import shutil
import threading
import time
from collections import namedtuple
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient

from services.executor.app import main as executor_main
from services.executor.app.budgets import ExecutionBudget


def _request(workspace, **overrides):
    payload = {
        "language": "python",
        "code": "print('ok')",
        "workspace_path": str(workspace),
        "timeout_seconds": 5,
    }
    payload.update(overrides)
    return payload


def _wait_for(path, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {path}")


@pytest.mark.parametrize("session_key", [None, "python-session"])
def test_execute_rejects_concurrent_local_and_session_work_then_releases(tmp_path, session_key):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    started = workspace / "started"
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )

    first_payload = _request(
        workspace,
        code="from pathlib import Path\nimport time\nPath('started').write_text('yes')\ntime.sleep(0.4)",
        session_key=session_key,
        run_id="first-run",
    )
    result = {}
    with TestClient(app) as client:
        thread = threading.Thread(
            target=lambda: result.setdefault("response", client.post("/execute", json=first_payload))
        )
        thread.start()
        _wait_for(started)

        rejected = client.post("/execute", json=_request(workspace, language="bash", code="echo no"))

        assert rejected.status_code == 503
        assert rejected.headers["X-Executor-Admission"] == "busy"
        assert rejected.json()["detail"] == "Executor concurrency limit reached; execution was not queued"
        thread.join(timeout=2)
        assert result["response"].status_code == 200
        accepted = client.post("/execute", json=_request(workspace))
        assert accepted.status_code == 200


def test_stream_and_sync_share_one_concurrency_budget(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    started = workspace / "stream-started"
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    result = {}
    payload = _request(
        workspace,
        code="from pathlib import Path\nimport time\nPath('stream-started').write_text('yes')\ntime.sleep(0.4)",
        run_id="stream-run",
    )

    with TestClient(app) as client:
        thread = threading.Thread(
            target=lambda: result.setdefault("response", client.post("/execute/stream", json=payload))
        )
        thread.start()
        _wait_for(started)

        rejected = client.post("/execute", json=_request(workspace))

        assert rejected.status_code == 503
        thread.join(timeout=2)
        assert result["response"].status_code == 200
        assert "event: execution_completed" in result["response"].text
        assert client.post("/execute", json=_request(workspace)).status_code == 200


def test_full_budget_rejects_stream_before_headers_without_fake_completion(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    started = workspace / "sync-started"
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    result = {}
    payload = _request(
        workspace,
        code="from pathlib import Path\nimport time\nPath('sync-started').write_text('yes')\ntime.sleep(0.4)",
        run_id="sync-run",
    )

    with TestClient(app) as client:
        thread = threading.Thread(target=lambda: result.setdefault("response", client.post("/execute", json=payload)))
        thread.start()
        _wait_for(started)

        rejected = client.post("/execute/stream", json=_request(workspace))

        assert rejected.status_code == 503
        assert rejected.headers["content-type"].startswith("application/json")
        assert "execution_completed" not in rejected.text
        thread.join(timeout=2)
        assert result["response"].status_code == 200


@pytest.mark.parametrize("session_key", [None, "disconnected-session"])
def test_stream_disconnect_confirms_stop_before_releasing_capacity(tmp_path, session_key):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    budget = ExecutionBudget(1, 0, shutil.disk_usage)
    lease = budget.acquire(workspace, "disconnected-run")
    local = executor_main._LocalExecutions()
    request = executor_main.ExecuteRequest(
        **_request(
            workspace,
            code="import time\nprint('started', flush=True)\ntime.sleep(30)",
            run_id="disconnected-run",
        )
    )
    if session_key:
        request.session_key = session_key
        sessions = executor_main.SessionRegistry()
        stream = executor_main._stream_session_execute(
            sessions=sessions,
            check_admission=sessions.check_admission,
            request=request,
            profile_id="python-general",
            workspace=workspace,
            output_limit=1024,
            lease=lease,
        )
    else:
        stream = executor_main._stream_local_execute(
            local=local,
            request=request,
            profile_id="python-general",
            workspace=workspace,
            command=executor_main._command_for("python", request.code),
            output_limit=1024,
            lease=lease,
        )

    assert "event: execution_started" in next(stream)
    stream.close()

    replacement = budget.acquire(workspace, "replacement-run")
    replacement.release()


def test_remote_stream_uses_same_budget_and_releases_only_on_terminal_event(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    entered = threading.Event()
    release = threading.Event()

    class StreamResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def __iter__(self):
            entered.set()
            yield b"event: execution_started\ndata: {}\n\n"
            assert release.wait(2)
            yield (
                b'event: execution_completed\ndata: {"type":"execution_completed","metadata":'
                b'{"run_id":null,"exit_code":0,"timed_out":false,"cancelled":false}}\n\n'
            )

    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    monkeypatch.setattr(executor_main.shutil, "which", lambda command: "/bin/bash" if command == "bash" else None)
    monkeypatch.setattr(executor_main.urllib_request, "urlopen", lambda *_args, **_kwargs: StreamResponse())
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    result = {}
    with TestClient(app) as client:
        thread = threading.Thread(
            target=lambda: result.setdefault(
                "response",
                client.post("/execute/stream", json=_request(workspace, language="r", code="print(pi)")),
            )
        )
        thread.start()
        assert entered.wait(2)
        assert client.post("/execute", json=_request(workspace)).status_code == 503
        release.set()
        thread.join(timeout=2)
        assert result["response"].status_code == 200
        assert client.post("/execute", json=_request(workspace)).status_code == 200


def test_remote_stream_does_not_accept_completion_text_inside_stdout_as_terminal_proof(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    class StreamResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def __iter__(self):
            yield (
                b'event: execution_stdout\ndata: {"type":"execution_stdout",'
                b'"content":"event: execution_completed","metadata":{"run_id":"remote-stream"}}\n\n'
            )

    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    monkeypatch.setattr(executor_main.shutil, "which", lambda command: "/bin/bash" if command == "bash" else None)
    monkeypatch.setattr(executor_main.urllib_request, "urlopen", lambda *_args, **_kwargs: StreamResponse())
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    client = TestClient(app)

    response = client.post(
        "/execute/stream",
        json=_request(workspace, language="r", code="cat('event: execution_completed')", run_id="remote-stream"),
    )

    assert response.status_code == 200
    assert client.post("/execute", json=_request(workspace)).status_code == 503


def test_session_stream_normal_completion_does_not_call_cancel(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    sessions = app.state.executor_sessions
    calls = []
    real_cancel = sessions.cancel_run

    def record_cancel(run_id):
        calls.append(run_id)
        return real_cancel(run_id)

    monkeypatch.setattr(sessions, "cancel_run", record_cancel)
    lease = app.state.executor_budget.acquire(workspace, "normal-session-run")
    request = executor_main.ExecuteRequest(
        **_request(
            workspace,
            code="value = 7\nprint(value)",
            session_key="normal-session",
            run_id="normal-session-run",
        )
    )

    events = list(
        executor_main._stream_session_execute(
            sessions=sessions,
            check_admission=sessions.check_admission,
            request=request,
            profile_id="python-general",
            workspace=workspace,
            output_limit=1024,
            lease=lease,
        )
    )

    assert any("event: execution_completed" in event for event in events)
    assert calls == []


def test_session_non_http_failure_retains_capacity_without_termination_proof(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )

    def fail_without_proof(*_args, **_kwargs):
        raise RuntimeError("unknown session transport state")

    monkeypatch.setattr(app.state.executor_sessions, "execute", fail_without_proof)
    client = TestClient(app, raise_server_exceptions=False)

    failed = client.post("/execute", json=_request(workspace, session_key="uncertain-session", run_id="uncertain-run"))

    assert failed.status_code == 500
    assert client.post("/execute", json=_request(workspace)).status_code == 503


def test_rejected_duplicate_session_stream_does_not_cancel_the_run_owner(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sessions = executor_main.SessionRegistry()
    owner = sessions.execute_steps(
        "owner-session",
        "import time; time.sleep(30)",
        workspace,
        60,
        1024,
        executor_main._truncate_output,
        run_id="shared-run",
    )
    next(owner)
    calls = []
    real_cancel = sessions.cancel_run

    def record_cancel(run_id):
        calls.append(run_id)
        return real_cancel(run_id)

    monkeypatch.setattr(sessions, "cancel_run", record_cancel)
    budget = ExecutionBudget(1, 0, shutil.disk_usage)
    lease = budget.acquire(workspace, "shared-run")
    duplicate = executor_main.ExecuteRequest(
        **_request(
            workspace,
            code="print('duplicate')",
            session_key="other-session",
            run_id="shared-run",
        )
    )

    events = list(
        executor_main._stream_session_execute(
            sessions=sessions,
            check_admission=sessions.check_admission,
            request=duplicate,
            profile_id="python-general",
            workspace=workspace,
            output_limit=1024,
            lease=lease,
        )
    )

    assert any("Run is already executing" in event for event in events)
    assert calls == []
    owner.close()


def test_remote_terminal_chunk_releases_before_client_closes_stream(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    budget = ExecutionBudget(1, 0, shutil.disk_usage)
    lease = budget.acquire(workspace, "remote-terminal")
    request = executor_main.ExecuteRequest(
        **_request(
            workspace,
            language="r",
            code="print(pi)",
            run_id="remote-terminal",
        )
    )
    terminal = (
        b'event: execution_completed\ndata: {"type":"execution_completed","metadata":'
        b'{"run_id":"remote-terminal","exit_code":0,"timed_out":false,"cancelled":false}}\n\n'
    )

    class StreamResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def __iter__(self):
            yield terminal

    monkeypatch.setattr(executor_main.urllib_request, "urlopen", lambda *_args, **_kwargs: StreamResponse())
    stream = executor_main._forward_execute_stream(
        "http://runner",
        request,
        "r-base",
        lambda _run_id: None,
        lease=lease,
    )

    assert next(stream).encode() == terminal
    stream.close()

    replacement = budget.acquire(workspace, "replacement")
    replacement.release()


def test_invalid_input_and_disk_preflight_rejection_do_not_consume_capacity(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    usage = namedtuple("usage", "total used free")
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=256,
    )
    client = TestClient(app)

    invalid = client.post("/execute", json={**_request(workspace), "code": ""})
    assert invalid.status_code == 422

    monkeypatch.setattr(executor_main.shutil, "disk_usage", lambda _path: usage(1024, 900, 124))
    refused = client.post("/execute", json=_request(workspace))
    assert refused.status_code == 503
    assert refused.json()["detail"] == (
        "Insufficient free workspace disk for execution preflight; this check is not a per-task hard quota"
    )

    monkeypatch.setattr(executor_main.shutil, "disk_usage", lambda _path: usage(1024, 512, 512))
    assert client.post("/execute", json=_request(workspace)).status_code == 200


def test_remote_forwarding_uses_budget_and_releases_after_confirmed_response(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    entered = threading.Event()
    release = threading.Event()

    class Response:
        def __enter__(self):
            entered.set()
            assert release.wait(2)
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"language":"r","profile_id":"r-base","stdout":"ok\\n","stderr":"","exit_code":0}'

    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    monkeypatch.setattr(executor_main.shutil, "which", lambda command: "/bin/bash" if command == "bash" else None)
    monkeypatch.setattr(executor_main.urllib_request, "urlopen", lambda *_args, **_kwargs: Response())
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    result = {}
    with TestClient(app) as client:
        thread = threading.Thread(
            target=lambda: result.setdefault(
                "response", client.post("/execute", json=_request(workspace, language="r", code="print(pi)"))
            )
        )
        thread.start()
        assert entered.wait(2)
        rejected = client.post("/execute", json=_request(workspace))
        assert rejected.status_code == 503
        release.set()
        thread.join(timeout=2)
        assert result["response"].status_code == 200
        assert client.post("/execute", json=_request(workspace)).status_code == 200


def test_remote_failure_retains_capacity_until_confirmed_cancel(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    monkeypatch.setattr(executor_main.shutil, "which", lambda command: "/bin/bash" if command == "bash" else None)

    def fake_urlopen(request, **_kwargs):
        if request.full_url.endswith("/cancel"):
            return _BytesResponse(b'{"run_id":"remote-run","accepted":true,"terminated":true}')
        raise URLError("connection lost after possible start")

    monkeypatch.setattr(executor_main.urllib_request, "urlopen", fake_urlopen)
    app = executor_main.create_app(
        workspace_root=str(tmp_path),
        execution_concurrency=1,
        min_free_disk_bytes=0,
    )
    client = TestClient(app)

    failed = client.post("/execute", json=_request(workspace, language="r", code="print(pi)", run_id="remote-run"))
    assert failed.status_code == 502
    assert client.post("/execute", json=_request(workspace)).status_code == 503

    cancelled = client.post("/runs/remote-run/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["terminated"] is True
    assert client.post("/execute", json=_request(workspace)).status_code == 200


class _BytesResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BIOMNI_EXECUTOR_MAX_CONCURRENT", "0"),
        ("BIOMNI_EXECUTOR_MAX_CONCURRENT", "many"),
        ("BIOMNI_EXECUTOR_MIN_FREE_DISK_BYTES", "-1"),
        ("BIOMNI_EXECUTOR_MIN_FREE_DISK_BYTES", "256MiB"),
        ("BIOMNI_EXECUTOR_CPUS", "0"),
        ("BIOMNI_EXECUTOR_CPUS", "unlimited"),
        ("BIOMNI_EXECUTOR_MEMORY_LIMIT", "0"),
        ("BIOMNI_EXECUTOR_MEMORY_LIMIT", "unlimited"),
        ("BIOMNI_EXECUTOR_PIDS_LIMIT", "0"),
        ("BIOMNI_EXECUTOR_PIDS_LIMIT", "unlimited"),
    ],
)
def test_invalid_budget_configuration_fails_fast(monkeypatch, tmp_path, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        executor_main.create_app(workspace_root=str(tmp_path))
