from fastapi.testclient import TestClient

from biomni.agent.executor_client import ExecutionResult
from services.biomni_runtime.app import main


class FakeA1ExecuteOnly:
    def go_stream(self, prompt):
        yield {"output": "<execute>print(2 + 2)</execute>"}
        yield {"output": "<solution>calculated</solution>"}


def test_runtime_service_wires_executor_client_from_environment(monkeypatch, tmp_path):
    seen = []

    class FakeExecutorClient:
        def __init__(self, base_url):
            seen.append({"base_url": base_url})

        def execute(self, *, language, code, workspace_path, timeout_seconds):
            seen.append(
                {
                    "language": language,
                    "code": code,
                    "workspace_path": workspace_path,
                    "timeout_seconds": timeout_seconds,
                }
            )
            return ExecutionResult(language=language, stdout="4\n", stderr="", exit_code=0, timed_out=False)

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "9")
    monkeypatch.setattr(main, "create_a1_factory", lambda: FakeA1ExecuteOnly)
    monkeypatch.setattr(main, "ExecutorClient", FakeExecutorClient)

    client = TestClient(main.create_app())
    workspace = str(tmp_path)
    client.post("/sessions", json={"session_id": "sess-1", "workspace_path": workspace})

    response = client.post("/sessions/sess-1/messages/stream", json={"message": "calculate"})

    assert response.status_code == 200
    assert "event: execution_started" in response.text
    assert "event: execution_completed" in response.text
    assert "event: tool_result" in response.text
    assert seen == [
        {"base_url": "http://executor:8010"},
        {"language": "python", "code": "print(2 + 2)", "workspace_path": workspace, "timeout_seconds": 9},
    ]


def test_runtime_service_passes_workspace_path_to_adapter_factory(tmp_path):
    seen = []

    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            yield main.AgentEvent(type="done", session_id="sess-1", metadata={"ok": True})

    def factory(*, session_id, run_id=None, workspace_path=None):
        seen.append({"session_id": session_id, "workspace_path": workspace_path})
        return FakeAdapter()

    client = TestClient(main.create_app(adapter_factory=factory))
    workspace = str(tmp_path)
    client.post("/sessions", json={"session_id": "sess-1", "workspace_path": workspace})
    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert seen == [{"session_id": "sess-1", "workspace_path": workspace}]


def test_runtime_service_resolves_relative_workspace_against_configured_root_for_executor_and_artifacts(monkeypatch, tmp_path):
    workspace = tmp_path / "sess-real"
    workspace.mkdir()
    seen = []

    class FakeExecutorClient:
        def __init__(self, base_url):
            seen.append({"base_url": base_url})

        def execute(self, *, language, code, workspace_path, timeout_seconds):
            seen.append(
                {
                    "language": language,
                    "code": code,
                    "workspace_path": workspace_path,
                    "timeout_seconds": timeout_seconds,
                }
            )
            from pathlib import Path

            Path(workspace_path, "pi.txt").write_text("3.141592653589793", encoding="utf-8")
            return ExecutionResult(language=language, stdout="3.141592653589793\n", stderr="", exit_code=0, timed_out=False)

    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "5")
    monkeypatch.setattr(main, "create_a1_factory", lambda: FakeA1ExecuteOnly)
    monkeypatch.setattr(main, "ExecutorClient", FakeExecutorClient)

    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "sess-real", "workspace_path": "sess-real"})

    response = client.post("/sessions/sess-real/messages/stream", json={"message": "calculate pi"})

    assert response.status_code == 200
    assert seen[1]["workspace_path"] == str(workspace)
    assert (workspace / "pi.txt").read_text(encoding="utf-8") == "3.141592653589793"
    assert "event: artifact_created" in response.text
    assert '"path": "pi.txt"' in response.text
