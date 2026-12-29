import json

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app import main as fusion_main
from services.fusion_api.app.main import create_app


class DefaultRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-default", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="final_answer", session_id=session_id, content="default runtime answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


class RuntimeClientThatMustNotStream(DefaultRuntimeClient):
    def stream_message(self, session_id, message, *, files=None):  # pragma: no cover - assertion path
        raise AssertionError("default runtime must not be used for opt-in tool loop mode")


class FakeModelOwnedToolLoop:
    def __init__(self, *, workspace):
        self.workspace = workspace

    def stream_task(self, message, *, session_id=None, run_id=None, files=None):
        assert message == "使用 Python 计算 pi"
        assert files == ["uploads/input.csv"]
        yield AgentEvent(
            type="trace",
            session_id=session_id,
            run_id=run_id,
            content="Runtime request accepted.",
            metadata={"phase": "runtime_started", "source": "tool_loop"},
        )
        yield AgentEvent(
            type="todo_write",
            session_id=session_id,
            run_id=run_id,
            metadata={
                "payload": {
                    "mode": "create",
                    "steps": [{"id": "step-pi", "title": "Compute pi", "status": "in_progress"}],
                },
                "source": "tool_loop",
            },
        )
        yield AgentEvent(
            type="tool_call_started",
            session_id=session_id,
            run_id=run_id,
            content="python - <<'PY'\nimport math; print(math.pi)\nPY",
            metadata={"tool_name": "execute_python", "action_id": "action-pi", "source": "tool_loop"},
        )
        yield AgentEvent(
            type="execution_stdout",
            session_id=session_id,
            run_id=run_id,
            content="3.141592653589793\n",
            metadata={"action_id": "action-pi", "stream": "stdout", "source": "tool_loop"},
        )
        yield AgentEvent(
            type="execution_completed",
            session_id=session_id,
            run_id=run_id,
            metadata={
                "action_id": "action-pi",
                "run_id": run_id,
                "exit_code": 0,
                "ok": True,
                "cancelled": False,
                "timed_out": False,
                "source": "tool_loop",
            },
        )
        output = self.workspace / "results" / "pi.txt"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text("3.141592653589793")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            run_id=run_id,
            metadata={
                "name": "pi.txt",
                "path": "results/pi.txt",
                "mime_type": "text/plain",
                "size_bytes": 17,
                "source": "tool_loop",
            },
        )
        yield AgentEvent(type="assistant_delta", session_id=session_id, run_id=run_id, content="pi is ")
        yield AgentEvent(type="assistant_delta", session_id=session_id, run_id=run_id, content="3.141592653589793")
        yield AgentEvent(
            type="done", session_id=session_id, run_id=run_id, metadata={"ok": True, "source": "tool_loop"}
        )


class FakeStreamingExecutor:
    def __init__(self):
        self.calls = []

    def stream_execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds):
        self.calls.append(
            {
                "language": language,
                "profile_id": profile_id,
                "code": code,
                "workspace_path": workspace_path,
                "timeout_seconds": timeout_seconds,
            }
        )
        from pathlib import Path

        target = Path(workspace_path) / "results" / "synthetic_task.csv"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("feature,value\nsynthetic_count,3\n", encoding="utf-8")
        yield {
            "type": "execution_started",
            "content": code,
            "metadata": {"language": language, "profile_id": profile_id},
        }
        yield {
            "type": "execution_stdout",
            "content": "wrote results/synthetic_task.csv\n",
            "metadata": {"stream": "stdout"},
        }
        yield {"type": "execution_completed", "metadata": {"exit_code": 0, "timed_out": False, "ok": True}}


def _sse_payloads(response):
    return [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]


def _register_input(client, tmp_path, session_id):
    path = tmp_path / "workspace" / session_id / "uploads" / "input.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("feature,value\nx,1\n")
    response = client.post(
        f"/api/v1/sessions/{session_id}/files",
        json={
            "name": "input.csv",
            "path": "uploads/input.csv",
            "mime_type": "text/csv",
            "size_bytes": path.stat().st_size,
        },
    )
    assert response.status_code == 200


def test_fusion_api_tool_loop_mode_is_explicit_opt_in_and_persists_replayable_events(tmp_path, monkeypatch):
    monkeypatch.setattr(fusion_main, "FusionAgentOrchestrator", FakeModelOwnedToolLoop)
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatMustNotStream(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-tool", "workspace_path": "workspace/sess-tool"})
    _register_input(client, tmp_path, "sess-tool")

    response = client.post(
        "/api/v1/sessions/sess-tool/messages",
        json={"message": "使用 Python 计算 pi", "files": ["uploads/input.csv"], "tool_loop": True},
    )

    assert response.status_code == 200
    payloads = _sse_payloads(response)
    assert [payload["type"] for payload in payloads] == [
        "todo_write",
        "tool_call_started",
        "execution_stdout",
        "execution_completed",
        "artifact_created",
        "assistant_delta",
        "assistant_delta",
        "done",
    ]
    assert "Runtime request started" not in response.text
    assert "Runtime request accepted" not in response.text

    session = client.get("/api/v1/sessions/sess-tool").json()
    assert [message["role"] for message in session["messages"]] == ["user", "assistant"]
    assert session["messages"][1]["content"] == "pi is 3.141592653589793"

    run = client.get("/api/v1/sessions/sess-tool/runs").json()["runs"][0]
    detail_events = client.get(f"/api/v1/sessions/sess-tool/runs/{run['id']}").json()["events"]
    assert [event["type"] for event in detail_events] == [payload["type"] for payload in payloads]
    assert [event["sequence"] for event in detail_events] == list(range(1, len(detail_events) + 1))

    replay_id = client.post("/api/v1/sessions/sess-tool/replay").json()["id"]
    replay = client.get(f"/api/v1/replays/{replay_id}").json()
    assert [trace["type"] for trace in replay["traces"]] == [payload["type"] for payload in payloads]
    assert [event["type"] for event in replay["run_events"]] == [payload["type"] for payload in payloads]
    assert replay["messages"][1]["content"] == "pi is 3.141592653589793"
    assert replay["artifacts"][0]["path"].startswith(".artifacts/")
    assert replay["artifacts"][0]["path"].endswith("results/pi.txt")


def test_fusion_api_tool_loop_mode_alias_does_not_change_default_a1_route(tmp_path, monkeypatch):
    calls = {"tool_loop": 0}

    class CountingToolLoop(FakeModelOwnedToolLoop):
        def stream_task(self, *args, **kwargs):
            calls["tool_loop"] += 1
            yield from super().stream_task(*args, **kwargs)

    monkeypatch.setattr(fusion_main, "FusionAgentOrchestrator", CountingToolLoop)
    client = TestClient(create_app(runtime_client_factory=lambda: DefaultRuntimeClient(), workspace_root=str(tmp_path)))
    client.post("/api/v1/sessions", json={"session_id": "sess-default"})
    client.post("/api/v1/sessions", json={"session_id": "sess-mode", "workspace_path": "workspace/sess-mode"})
    _register_input(client, tmp_path, "sess-mode")

    default_response = client.post("/api/v1/sessions/sess-default/messages", json={"message": "hello"})
    mode_response = client.post(
        "/api/v1/sessions/sess-mode/messages",
        json={"message": "使用 Python 计算 pi", "mode": "tool_loop", "files": ["uploads/input.csv"]},
    )

    assert [payload["type"] for payload in _sse_payloads(default_response)] == ["trace", "final_answer", "done"]
    assert "default runtime answer" in default_response.text
    assert [payload["type"] for payload in _sse_payloads(mode_response)][0] == "todo_write"
    assert calls["tool_loop"] == 1


def test_fusion_api_tool_loop_uses_executor_tool_factory_for_opt_in_mode(tmp_path):
    executor = FakeStreamingExecutor()
    client = TestClient(
        create_app(
            runtime_client_factory=lambda: RuntimeClientThatMustNotStream(),
            workspace_root=str(tmp_path),
            orchestrator_tools_factory=lambda: {"execute_python": executor},
        )
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-exec-tool-loop"})

    response = client.post(
        "/api/v1/sessions/sess-exec-tool-loop/messages",
        json={"message": "run a reproducible synthetic analysis", "tool_loop": True},
    )

    assert response.status_code == 200
    payloads = _sse_payloads(response)
    assert executor.calls
    assert executor.calls[0]["language"] == "python"
    assert executor.calls[0]["workspace_path"] == str(tmp_path / "sess-exec-tool-loop")
    assert "results/synthetic_task.csv" in executor.calls[0]["code"]
    assert "wrote results/synthetic_task.csv" in response.text
    completed = next(payload for payload in payloads if payload["type"] == "execution_completed")
    action = next(payload for payload in payloads if payload["type"] == "tool_call_started")["metadata"]["action_id"]
    assert (
        completed["metadata"].items()
        >= {
            "run_id": completed["run_id"],
            "action_id": action,
            "ok": True,
            "exit_code": 0,
            "cancelled": False,
            "timed_out": False,
        }.items()
    )
    assert [payload["type"] for payload in payloads][-3:] == ["plan_step_completed", "final_answer", "done"]

    artifacts = client.get("/api/v1/sessions/sess-exec-tool-loop/artifacts").json()["artifacts"]
    assert len(artifacts) == 1
    assert artifacts[0]["path"].startswith(".artifacts/")
    assert artifacts[0]["path"].endswith("results/synthetic_task.csv")


def test_tool_loop_failed_executor_cannot_publish_success(tmp_path):
    from pathlib import Path

    from omics_assistant.agent.executor_client import ExecutorClient

    def transport(method, url, *, json):
        yield {"type": "execution_started", "content": json["code"]}
        output = Path(json["workspace_path"]) / "results/synthetic_task.csv"
        output.parent.mkdir(exist_ok=True)
        output.write_text("feature,value\nsynthetic_count,3\n")
        yield {
            "type": "execution_completed",
            "metadata": {"run_id": json["run_id"], "exit_code": 1, "ok": True, "cancelled": False, "timed_out": False},
        }

    executor = ExecutorClient("http://synthetic.invalid", stream_transport=transport)
    client = TestClient(
        create_app(
            runtime_client_factory=RuntimeClientThatMustNotStream,
            workspace_root=str(tmp_path),
            orchestrator_tools_factory=lambda: {"execute_python": executor},
        )
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-failed-tool"})
    response = client.post("/api/v1/sessions/sess-failed-tool/messages", json={"message": "csv", "tool_loop": True})
    payloads = _sse_payloads(response)
    assert not any(item["type"] in {"plan_step_completed", "final_answer"} for item in payloads)
    completed = next(item for item in payloads if item["type"] == "execution_completed")
    assert completed["metadata"]["ok"] is False
    assert payloads[-1]["metadata"]["ok"] is False
    assert client.get("/api/v1/sessions/sess-failed-tool/runs").json()["runs"][0]["status"] == "failed"
