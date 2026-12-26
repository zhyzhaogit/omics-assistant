import json

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from services.agent_runtime.app import main as runtime_main
from services.agent_runtime.app.native_agent import NativeAgentAdapter
from services.agent_runtime.app.native_agent.skills import SkillRegistry
from services.agent_runtime.app.provenance import RunProvenanceTracker
from services.executor.app.main import create_app as create_executor_app
from services.fusion_api.app.main import create_app as create_fusion_app


class FakeLLMWritesPiArtifact:
    def __init__(self):
        self.calls = 0

    def bind_tools(self, _tools):
        return self

    def stream(self, _messages):
        self.calls += 1
        if self.calls == 1:
            yield AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "execute_code",
                        "args": {
                            "code": (
                                "from pathlib import Path\n"
                                "import math\n"
                                "Path('pi.txt').write_text(str(math.pi), encoding='utf-8')\n"
                                "print(math.pi)\n"
                            ),
                            "language": "python",
                        },
                        "id": "call-pi",
                    }
                ],
            )
        else:
            yield AIMessage(content="圆周率 π 已计算完成。")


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
        from omics_assistant.agent.executor_client import ExecutionResult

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

    def stream_message(self, session_id, message, *, files=None, run_id):
        response = self.runtime_client.post(
            f"/sessions/{session_id}/messages/stream",
            json={"message": message, "files": files or [], "run_id": run_id},
        )
        response.raise_for_status()
        for block in response.text.split("\n\n"):
            if not block.strip():
                continue
            data_lines = [line.removeprefix("data: ") for line in block.splitlines() if line.startswith("data: ")]
            if not data_lines:
                continue
            payload = json.loads("\n".join(data_lines))
            from omics_assistant.agent.events import AgentEvent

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
    executor_client = TestClient(create_executor_app(workspace_root=str(tmp_path)))
    empty_skills = SkillRegistry(know_how_dir=str(tmp_path / "no_skills"))

    def adapter_factory(*, session_id, run_id=None, workspace_path=None):
        tracker = RunProvenanceTracker()
        adapter = NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            llm_factory=FakeLLMWritesPiArtifact,
            skill_registry=empty_skills,
            executor_client=InProcessExecutorClient("http://executor:8010", executor_client=executor_client),
            executor_timeout_seconds=5,
        )
        adapter._runtime_provenance_tracker = tracker
        return adapter

    runtime_client = TestClient(runtime_main.create_app(adapter_factory=adapter_factory))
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
        "execution_stdout",
        "execution_completed",
        "tool_result",
        "assistant_delta",
        "trace",
        "final_answer",
        "artifact_created",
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
    assert run_detail["events"][-4]["metadata"]["phase"] == "runtime_provenance"
    assert run_detail["run"]["metadata"]["provenance"]["run_id"] == runs[0]["id"]
    completion = next(item for item in run_detail["events"] if item["type"] == "execution_completed")
    assert completion["metadata"]["run_id"] == runs[0]["id"]
    assert run_detail["run"]["metadata"]["provenance"]["retrieval"] == {"status": "known", "skills": []}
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
