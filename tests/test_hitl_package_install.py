"""Offline tests for ExecutorClient package endpoints and provenance project_env refresh."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import Mock

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.executor_client import ExecutorClient
from services.agent_runtime.app.main import create_app as create_runtime_app
from services.agent_runtime.app.provenance import RunProvenanceTracker


def test_executor_client_env_id_omission_and_package_endpoints(monkeypatch):
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_transport(method: str, url: str, *, json: dict[str, Any] | None = None):
        calls.append((method, url, json))
        if method == "GET":
            return {"env_id": "proj/a", "python": {"packages": []}, "r": {"packages": []}}
        if method == "POST" and url.endswith("/execute"):
            return {"language": "python", "stdout": "ok", "stderr": "", "exit_code": 0}
        if method == "POST" and url.endswith("/packages"):
            return {"ok": True, "installed": [{"name": "humanize", "version": "4.10.0"}]}
        return {"cleared": True, "workers_recycled": 1}

    stream_payloads: list[dict[str, Any] | None] = []

    def fake_stream(method: str, url: str, *, json: dict[str, Any] | None = None):
        stream_payloads.append(json)
        yield {"type": "execution_completed", "content": None, "metadata": {"exit_code": 0}}

    client = ExecutorClient("http://executor:8010", transport=fake_transport, stream_transport=fake_stream)

    # env_id omitted when None
    client.execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10)
    list(client.stream_execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10))
    assert "env_id" not in calls[0][2]
    assert "env_id" not in stream_payloads[0]

    # env_id included when truthy
    client.execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10, env_id="proj-1")
    list(
        client.stream_execute(language="python", code="1+1", workspace_path="/ws", timeout_seconds=10, env_id="proj-1")
    )
    assert calls[1][2]["env_id"] == "proj-1"
    assert stream_payloads[1]["env_id"] == "proj-1"

    # package endpoints URL-encode env_id and ecosystem
    client.list_project_packages("proj/a")
    assert calls[2] == ("GET", "http://executor:8010/envs/proj%2Fa/packages", None)

    client.install_project_packages("proj/a", ecosystem="r", packages=["pheatmap"], source="cran", timeout_seconds=120)
    assert calls[3] == (
        "POST",
        "http://executor:8010/envs/proj%2Fa/packages",
        {"ecosystem": "r", "packages": ["pheatmap"], "timeout_seconds": 120, "source": "cran"},
    )

    client.reset_project_packages("proj/a", ecosystem="python")
    assert calls[4] == ("DELETE", "http://executor:8010/envs/proj%2Fa/packages?ecosystem=python", None)

    # Verify real default HTTP transport uses timeout_seconds + 30 for install
    urlopen_mock = Mock()
    fake_resp = Mock()
    fake_resp.read.return_value = json.dumps({"ok": True}).encode("utf-8")
    fake_resp.__enter__ = Mock(return_value=fake_resp)
    fake_resp.__exit__ = Mock(return_value=False)
    urlopen_mock.return_value = fake_resp
    monkeypatch.setattr("omics_assistant.agent.executor_client.urllib_request.urlopen", urlopen_mock)

    default_client = ExecutorClient("http://executor:8010")
    default_client.install_project_packages("proj-1", ecosystem="python", packages=["tabulate"], timeout_seconds=90)
    assert urlopen_mock.call_args.kwargs["timeout"] == 120


def test_runtime_provenance_records_and_refreshes_project_env_on_install():
    snapshots = [
        {"env_id": "proj-1", "python": {"packages": [], "generation": 0}, "r": {"packages": [], "generation": 0}},
        {
            "env_id": "proj-1",
            "python": {
                "packages": [{"name": "humanize", "version": "4.10.0", "requested": True}],
                "generation": 1,
            },
            "r": {"packages": [], "generation": 0},
        },
    ]
    fetch_count = {"n": 0}

    class FakeExecutor:
        def list_project_packages(self, env_id: str) -> dict[str, Any]:
            assert env_id == "proj-1"
            idx = min(fetch_count["n"], len(snapshots) - 1)
            fetch_count["n"] += 1
            return snapshots[idx]

    tracker = RunProvenanceTracker(environment={"python": "3.11"})

    class FakeAdapter:
        def __init__(self) -> None:
            self.executor_client = FakeExecutor()
            self._runtime_provenance_tracker = tracker

        def stream_message(self, message, *, files=None, history=None, task_context=None, execution_mode="run"):
            self._on_project_env_changed("proj-1")
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_runtime_app(adapter_factory=lambda **_kwargs: FakeAdapter()))
    client.post("/sessions", json={"session_id": "sess-prov"})
    resp = client.post(
        "/sessions/sess-prov/messages/stream",
        json={"message": "hello", "task_context": {"env_id": "proj-1"}},
    )
    assert resp.status_code == 200
    assert fetch_count["n"] >= 2
    assert '"project_env"' in resp.text
    assert '"humanize"' in resp.text
    assert '"generation": 1' in resp.text
