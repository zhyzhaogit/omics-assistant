import json

from fastapi.testclient import TestClient
from services.biomni_runtime.app import main as runtime_main
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app as create_fusion_app


class FakeA1WritesPiArtifact:
    def go_stream(self, prompt):
        yield {
            "output": """
<execute>
from pathlib import Path
import math
Path('pi.txt').write_text(str(math.pi), encoding='utf-8')
print(math.pi)
</execute>
""".strip()
        }
        yield {"output": "<solution>圆周率 π 已计算完成。</solution>"}


class InProcessExecutorClient:
    def __init__(self, base_url, *, executor_client):
        self.base_url = base_url
        self.executor_client = executor_client

    def execute(self, *, language, code, workspace_path, timeout_seconds):
        response = self.executor_client.post(
            "/execute",
            json={
                "language": language,
                "code": code,
                "workspace_path": workspace_path,
                "timeout_seconds": timeout_seconds,
            },
        )
        response.raise_for_status()
        from biomni.agent.executor_client import ExecutionResult

        body = response.json()
        return ExecutionResult(
            language=body["language"],
            stdout=body["stdout"],
            stderr=body["stderr"],
            exit_code=body["exit_code"],
            timed_out=body["timed_out"],
        )


class InProcessRuntimeClient:
    def __init__(self, runtime_client):
        self.runtime_client = runtime_client

    def create_session(self, *, workspace_path=None, session_id=None):
        payload = {}
        if workspace_path is not None:
            payload["workspace_path"] = workspace_path
        if session_id is not None:
            payload["session_id"] = session_id
        response = self.runtime_client.post("/sessions", json=payload)
        response.raise_for_status()
        return response.json()

    def stream_message(self, session_id, message, *, files=None):
        response = self.runtime_client.post(
            f"/sessions/{session_id}/messages/stream",
            json={"message": message, "files": files or []},
        )
        response.raise_for_status()
        for block in response.text.split("\n\n"):
            if not block.strip():
                continue
            data_lines = [line.removeprefix("data: ") for line in block.splitlines() if line.startswith("data: ")]
            if not data_lines:
                continue
            payload = json.loads("\n".join(data_lines))
            from biomni.agent.events import AgentEvent

            yield AgentEvent(
                type=payload["type"],
                session_id=payload.get("session_id"),
                run_id=payload.get("run_id"),
                content=payload.get("content"),
                metadata=payload.get("metadata") or {},
                timestamp=payload["timestamp"],
            )


def test_fusion_api_runtime_executor_chain_streams_artifact_and_replay(monkeypatch, tmp_path):
    monkeypatch.setenv("BIOMNI_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "5")
    monkeypatch.setattr(runtime_main, "create_a1_factory", lambda: FakeA1WritesPiArtifact)

    executor_client = TestClient(create_executor_app(workspace_root=str(tmp_path)))
    monkeypatch.setattr(
        runtime_main,
        "ExecutorClient",
        lambda base_url: InProcessExecutorClient(base_url, executor_client=executor_client),
    )
    runtime_client = TestClient(runtime_main.create_app())
    fusion_client = TestClient(
        create_fusion_app(
            runtime_client_factory=lambda: InProcessRuntimeClient(runtime_client),
            workspace_root=str(tmp_path),
        )
    )

    create_response = fusion_client.post("/api/v1/sessions", json={"session_id": "sess-real-chain"})
    assert create_response.status_code == 200
    assert create_response.json()["workspace_path"] == "sess-real-chain"

    stream_response = fusion_client.post("/api/v1/sessions/sess-real-chain/messages", json={"message": "计算 pi"})

    assert stream_response.status_code == 200
    event_types = [
        line.removeprefix("event: ").strip() for line in stream_response.text.splitlines() if line.startswith("event: ")
    ]
    assert event_types == [
        "trace",
        "trace",
        "trace",
        "tool_call_started",
        "execution_started",
        "execution_completed",
        "tool_result",
        "artifact_created",
        "trace",
        "final_answer",
        "done",
    ]
    assert "3.141592653589793" in stream_response.text
    assert "Executor workspace path is required" not in stream_response.text

    artifacts = fusion_client.get("/api/v1/sessions/sess-real-chain/artifacts").json()["artifacts"]
    assert [(artifact["name"], artifact["path"].split("/")[-1], artifact["mime_type"]) for artifact in artifacts] == [
        ("pi.txt", "pi.txt", "text/plain")
    ]
    preview = fusion_client.get(f"/api/v1/sessions/sess-real-chain/artifacts/{artifacts[0]['id']}/preview").json()
    assert preview["content"] == "3.141592653589793"

    runs = fusion_client.get("/api/v1/sessions/sess-real-chain/runs").json()["runs"]
    assert runs[0]["status"] == "completed"
    run_detail = fusion_client.get(f"/api/v1/sessions/sess-real-chain/runs/{runs[0]['id']}").json()
    assert [event["type"] for event in run_detail["events"]] == event_types
    assert run_detail["events"][-3]["metadata"]["phase"] == "runtime_provenance"
    assert run_detail["run"]["metadata"]["provenance"]["retrieval"]["status"] == "not_reported"
    assert [event["sequence"] for event in run_detail["events"]] == list(range(1, len(event_types) + 1))

    replay_response = fusion_client.post("/api/v1/sessions/sess-real-chain/replay")
    replay = fusion_client.get(f"/api/v1/replays/{replay_response.json()['id']}").json()
    assert [artifact["path"] for artifact in replay["artifacts"]] == [artifacts[0]["path"]]
    expected_replay_types = [
        event["type"]
        for event in run_detail["events"]
        if (event.get("metadata") or {}).get("phase") not in {"runtime_started", "runtime_provenance"}
    ]
    assert [event["type"] for event in replay["run_events"]] == expected_replay_types
    assert "runtime_provenance" not in str(replay)
