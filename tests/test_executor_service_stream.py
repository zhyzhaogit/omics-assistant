import hashlib
import json
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient

from services.executor.app.main import SessionRegistry, _LocalExecutions, create_app


def _sse_events(text: str) -> list[dict]:
    events: list[dict] = []
    event_name: str | None = None
    data_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("event: "):
            event_name = line.removeprefix("event: ").strip()
        elif line.startswith("data: "):
            data_lines.append(line.removeprefix("data: "))
        elif line == "" and event_name:
            payload = json.loads("\n".join(data_lines))
            payload.setdefault("type", event_name)
            events.append(payload)
            event_name = None
            data_lines = []
    if event_name:
        payload = json.loads("\n".join(data_lines))
        payload.setdefault("type", event_name)
        events.append(payload)
    return events


def test_executor_service_streams_ordered_stdout_stderr_before_completion(tmp_path):
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    with client.stream(
        "POST",
        "/execute/stream",
        json={
            "language": "python",
            "code": "import sys, time\nprint('out-1', flush=True)\ntime.sleep(0.05)\nprint('err-1', file=sys.stderr, flush=True)\ntime.sleep(0.05)\nprint('out-2', flush=True)",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        events = _sse_events(response.read().decode("utf-8"))

    assert [event["type"] for event in events] == [
        "execution_started",
        "execution_stdout",
        "execution_stderr",
        "execution_stdout",
        "execution_completed",
    ]
    assert events[1]["content"] == "out-1\n"
    assert events[2]["content"] == "err-1\n"
    assert events[3]["content"] == "out-2\n"
    assert events[-1]["metadata"]["exit_code"] == 0
    assert events[-1]["metadata"]["ok"] is True
    assert (
        events[0]["metadata"]["code_sha256"]
        == hashlib.sha256(
            b"import sys, time\nprint('out-1', flush=True)\ntime.sleep(0.05)\nprint('err-1', file=sys.stderr, flush=True)\ntime.sleep(0.05)\nprint('out-2', flush=True)"
        ).hexdigest()
    )
    assert events[0]["metadata"]["environment"].startswith("Python ")


@pytest.mark.parametrize("session_key", [None, "sess-1"])
def test_stream_cancelled_zero_exit_is_unsuccessful(tmp_path, monkeypatch, session_key):
    def cancelled_steps(*args, **kwargs):
        yield None
        return {
            "exit_code": 0,
            "timed_out": False,
            "cancelled": True,
            "stdout_truncated": False,
            "stderr_truncated": False,
        }

    if session_key:
        monkeypatch.setattr(SessionRegistry, "execute_steps", cancelled_steps)
    else:
        monkeypatch.setattr(_LocalExecutions, "was_cancelled", lambda self, run_id: True)
    workspace = tmp_path / "sess-1"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))
    response = client.post(
        "/execute/stream",
        json={
            "language": "python",
            "code": "pass",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
            "run_id": "run-1",
            "session_key": session_key,
        },
    )
    assert response.status_code == 200
    completion = _sse_events(response.text)[-1]
    assert completion["type"] == "execution_completed"
    metadata = completion["metadata"]
    assert metadata["exit_code"] == 0
    assert metadata["timed_out"] is False
    assert metadata["cancelled"] is True
    assert metadata["ok"] is False


def test_executor_service_stream_timeout_emits_failed_completion(tmp_path):
    workspace = tmp_path / "sess-timeout"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute/stream",
        json={
            "language": "python",
            "code": "import time\nprint('before', flush=True)\ntime.sleep(2)",
            "workspace_path": str(workspace),
            "timeout_seconds": 1,
        },
    )

    assert response.status_code == 200
    events = _sse_events(response.text)
    assert [event["type"] for event in events] == [
        "execution_started",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
    ]
    assert events[1]["content"] == "before\n"
    assert "timed out" in events[2]["content"].lower()
    assert events[-1]["metadata"]["exit_code"] == -1
    assert events[-1]["metadata"]["timed_out"] is True
    assert events[-1]["metadata"]["ok"] is False


def test_executor_service_stream_rejects_workspace_path_traversal(tmp_path):
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute/stream",
        json={"language": "python", "code": "print('bad')", "workspace_path": "../bad", "timeout_seconds": 5},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe workspace path"


def test_executor_service_stream_preserves_sync_execute_contract(tmp_path):
    workspace = tmp_path / "sess-sync"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute",
        json={"language": "python", "code": "print('sync-ok')", "workspace_path": str(workspace), "timeout_seconds": 5},
    )

    assert response.status_code == 200
    assert response.json()["stdout"] == "sync-ok\n"


def test_executor_service_stream_profile_runner_unavailable_emits_sanitized_error(monkeypatch, tmp_path):
    from services.executor.app import main as executor_main

    def fake_which(command):
        return {"bash": "/bin/bash", "Rscript": None}.get(command)

    def fake_urlopen(request, timeout):
        raise URLError("http://executor-r-base:8011 secret_token=abc unreachable")

    monkeypatch.setattr(executor_main.shutil, "which", fake_which)
    monkeypatch.setattr(executor_main.urllib_request, "urlopen", fake_urlopen)
    monkeypatch.setenv("BIOMNI_EXECUTOR_PROFILE_R_BASE_URL", "http://executor-r-base:8011")
    workspace = tmp_path / "sess-r"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=str(tmp_path)))

    response = client.post(
        "/execute/stream",
        json={
            "language": "r",
            "profile_id": "r-base",
            "code": "print(pi)",
            "workspace_path": str(workspace),
            "timeout_seconds": 5,
        },
    )

    assert response.status_code == 200
    events = _sse_events(response.text)
    assert [event["type"] for event in events] == ["error"]
    assert events[0]["metadata"]["error_code"] == "executor_profile_runner_unavailable"
    assert events[0]["metadata"]["retryable"] is False
    assert events[0]["content"] == "Executor profile runner unavailable."
    assert "executor-r-base" not in response.text
    assert "secret_token" not in response.text
    assert not any(event["type"] == "execution_completed" for event in events)


def test_executor_stream_includes_non_negative_duration_ms(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    client = TestClient(create_app(workspace_root=tmp_path))

    response = client.post(
        "/execute/stream",
        json={
            "language": "python",
            "profile_id": "python-general",
            "code": "print('timed')",
            "workspace_path": str(workspace),
            "timeout_seconds": 10,
            "session_key": "sess-dur",
            "run_id": "run-dur",
        },
    )

    assert response.status_code == 200
    events = _sse_events(response.text)
    completed = next(e for e in events if e["type"] == "execution_completed")
    assert completed["metadata"]["ok"] is True
    assert isinstance(completed["metadata"]["duration_ms"], int)
    assert completed["metadata"]["duration_ms"] >= 0
