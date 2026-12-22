from urllib.error import HTTPError

import pytest
from biomni.agent.a1 import A1
from biomni.agent.executor_client import ExecutionResult
from biomni.utils import run_with_timeout
from fastapi.testclient import TestClient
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


def test_runtime_service_resolves_relative_workspace_against_configured_root_for_executor_and_artifacts(
    monkeypatch, tmp_path
):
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
            return ExecutionResult(
                language=language, stdout="3.141592653589793\n", stderr="", exit_code=0, timed_out=False
            )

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


def test_default_adapter_does_not_reuse_prior_completion_after_executor_http_rejection(
    monkeypatch,
    tmp_path,
):
    class DelegatingA1:
        _delegating_runner = A1._delegating_runner

        def go_stream(self, prompt):
            first = run_with_timeout(
                self._delegating_runner("python", "python-general"),
                ["print('first')"],
                timeout=2,
            )
            yield {"output": first}
            second = run_with_timeout(
                self._delegating_runner("python", "python-general"),
                ["print('second')"],
                timeout=2,
            )
            yield {"output": second}
            yield {"output": "<solution>Execution status reported.</solution>"}

    class RejectSecondExecution:
        def __init__(self, base_url):
            assert base_url == "http://executor:8010"
            self.calls = 0

        def stream_execute(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                yield {
                    "type": "execution_started",
                    "content": kwargs["code"],
                    "metadata": {"profile_id": kwargs["profile_id"]},
                }
                yield {
                    "type": "execution_completed",
                    "metadata": {
                        "profile_id": kwargs["profile_id"],
                        "run_id": kwargs["run_id"],
                        "exit_code": 0,
                        "timed_out": False,
                        "cancelled": False,
                        "ok": True,
                    },
                }
                return
            raise HTTPError(
                url="http://executor:8010/execute/stream",
                code=503,
                msg="Service Unavailable",
                hdrs=None,
                fp=None,
            )

    agent = DelegatingA1()
    agent.timeout_seconds = 2
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: lambda: agent)
    monkeypatch.setattr(main, "ExecutorClient", RejectSecondExecution)

    client = TestClient(main.create_app())
    client.post(
        "/sessions",
        json={"session_id": "sess-rejected", "workspace_path": str(tmp_path)},
    )
    response = client.post(
        "/sessions/sess-rejected/messages/stream",
        json={"message": "run twice", "run_id": "run-rejected"},
    )

    assert response.status_code == 200
    assert response.text.count("event: execution_completed") == 1
    assert "executor_execution_rejected" in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text


def test_default_adapter_cancels_and_reserves_unknown_executor_transport_failure(
    monkeypatch,
    tmp_path,
):
    class DelegatingA1:
        _delegating_runner = A1._delegating_runner
        timeout_seconds = 2

        def __init__(self):
            self.runner_outputs = []

        def go_stream(self, prompt):
            for code in ("print('first')", "print('must-not-retry')"):
                output = run_with_timeout(
                    self._delegating_runner("python", "python-general"),
                    [code],
                    timeout=2,
                )
                self.runner_outputs.append(output)
                yield {"output": output}
            yield {"output": "<solution>must not be accepted</solution>"}

    class InterruptedExecution:
        instance = None

        def __init__(self, base_url):
            self.stream_calls = 0
            self.cancel_calls = 0
            InterruptedExecution.instance = self

        def stream_execute(self, **kwargs):
            self.stream_calls += 1
            yield {
                "type": "execution_started",
                "content": kwargs["code"],
                "metadata": {"profile_id": kwargs["profile_id"]},
            }
            raise OSError("connection lost")

        def cancel_run(self, run_id):
            self.cancel_calls += 1
            terminated = self.cancel_calls >= 2
            return {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

    agent = DelegatingA1()
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: lambda: agent)
    monkeypatch.setattr(main, "ExecutorClient", InterruptedExecution)

    client = TestClient(main.create_app())
    client.post(
        "/sessions",
        json={"session_id": "sess-unknown", "workspace_path": str(tmp_path)},
    )
    response = client.post(
        "/sessions/sess-unknown/messages/stream",
        json={"message": "run", "run_id": "run-unknown"},
    )

    executor = InterruptedExecution.instance
    assert executor is not None
    assert executor.stream_calls == 1
    assert executor.cancel_calls == 1
    assert "executor_stream_incomplete" in response.text
    assert "run_cancelled" in response.text
    assert "must not be accepted" not in response.text
    assert '"ok": false' in response.text
    assert (
        client.post(
            "/sessions/sess-unknown/messages/stream",
            json={"message": "blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )

    proved = client.post("/sessions/sess-unknown/runs/run-unknown/cancel").json()
    assert proved["terminated"] is True
    assert proved["namespace_reset"] is True


def test_default_adapter_allows_confirmed_later_success_to_correct_failed_action(
    monkeypatch,
    tmp_path,
):
    class DelegatingA1:
        _delegating_runner = A1._delegating_runner
        timeout_seconds = 2

        def go_stream(self, prompt):
            for code in ("raise SystemExit(1)", "print('fixed')"):
                yield {
                    "output": run_with_timeout(
                        self._delegating_runner("python", "python-general"),
                        [code],
                        timeout=2,
                    )
                }
            yield {"output": "<solution>Corrected with a successful execution.</solution>"}

    class FailThenSucceed:
        def __init__(self, base_url):
            self.calls = 0

        def stream_execute(self, **kwargs):
            self.calls += 1
            ok = self.calls == 2
            yield {
                "type": "execution_started",
                "content": kwargs["code"],
                "metadata": {"profile_id": kwargs["profile_id"]},
            }
            if ok:
                yield {"type": "execution_stdout", "content": "fixed\n", "metadata": {}}
            else:
                yield {"type": "execution_stderr", "content": "failed\n", "metadata": {}}
            yield {
                "type": "execution_completed",
                "metadata": {
                    "profile_id": kwargs["profile_id"],
                    "run_id": kwargs["run_id"],
                    "exit_code": 0 if ok else 1,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": ok,
                },
            }

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: DelegatingA1)
    monkeypatch.setattr(main, "ExecutorClient", FailThenSucceed)

    client = TestClient(main.create_app())
    client.post(
        "/sessions",
        json={"session_id": "sess-corrected", "workspace_path": str(tmp_path)},
    )
    response = client.post(
        "/sessions/sess-corrected/messages/stream",
        json={"message": "correct failure", "run_id": "run-corrected"},
    )

    assert response.text.count("event: execution_completed") == 2
    assert "Corrected with a successful execution." in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": true' in response.text


def test_default_adapter_derives_failure_from_terminal_without_ok(monkeypatch, tmp_path):
    class DelegatingA1:
        _delegating_runner = A1._delegating_runner
        timeout_seconds = 2

        def go_stream(self, prompt):
            yield {
                "output": run_with_timeout(
                    self._delegating_runner("python", "python-general"),
                    ["raise SystemExit(7)"],
                    timeout=2,
                )
            }
            yield {"output": "<solution>Execution status reported.</solution>"}

    class NonzeroTerminal:
        def __init__(self, base_url):
            pass

        def stream_execute(self, **kwargs):
            yield {"type": "execution_started", "content": kwargs["code"], "metadata": {"run_id": kwargs["run_id"]}}
            yield {
                "type": "execution_completed",
                "metadata": {
                    "run_id": kwargs["run_id"],
                    "exit_code": 7,
                    "timed_out": False,
                    "cancelled": False,
                },
            }

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: DelegatingA1)
    monkeypatch.setattr(main, "ExecutorClient", NonzeroTerminal)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "sess-nonzero", "workspace_path": str(tmp_path)})

    response = client.post(
        "/sessions/sess-nonzero/messages/stream",
        json={"message": "run", "run_id": "run-nonzero"},
    )

    assert "event: execution_completed" in response.text
    assert "executor_stream_incomplete" not in response.text
    assert '"ok": false' in response.text


@pytest.mark.parametrize(
    "terminal_metadata", [{}, {"run_id": "different-run", "exit_code": 0, "timed_out": False, "cancelled": False}]
)
def test_default_adapter_rejects_invalid_executor_terminal(monkeypatch, tmp_path, terminal_metadata):
    class DelegatingA1:
        _delegating_runner = A1._delegating_runner
        timeout_seconds = 2

        def go_stream(self, prompt):
            yield {
                "output": run_with_timeout(
                    self._delegating_runner("python", "python-general"),
                    ["print('uncertain')"],
                    timeout=2,
                )
            }

    class InvalidTerminal:
        def __init__(self, base_url):
            self.cancel_calls = 0

        def stream_execute(self, **kwargs):
            yield {"type": "execution_started", "content": kwargs["code"], "metadata": {"run_id": kwargs["run_id"]}}
            yield {"type": "execution_completed", "metadata": terminal_metadata}

        def cancel_run(self, run_id):
            self.cancel_calls += 1
            return {"accepted": True, "terminated": False, "namespace_reset": False}

    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setattr(main, "_start_environment_inventory_thread", lambda: None)
    monkeypatch.setattr(main, "create_a1_factory", lambda **_kwargs: DelegatingA1)
    monkeypatch.setattr(main, "ExecutorClient", InvalidTerminal)
    client = TestClient(main.create_app())
    client.post("/sessions", json={"session_id": "sess-invalid", "workspace_path": str(tmp_path)})

    response = client.post(
        "/sessions/sess-invalid/messages/stream",
        json={"message": "run", "run_id": "run-invalid"},
    )

    assert "event: execution_completed" not in response.text
    assert "executor_stream_incomplete" in response.text
    assert '"ok": false' in response.text
    assert (
        client.post(
            "/sessions/sess-invalid/messages/stream",
            json={"message": "blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )
