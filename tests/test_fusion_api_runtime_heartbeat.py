import json
import time

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class SlowRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-heartbeat", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        time.sleep(0.05)
        yield AgentEvent(type="final_answer", session_id=session_id, content="slow answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _sse_payloads(raw: str) -> list[dict]:
    payloads = []
    for block in raw.strip().split("\n\n"):
        data_lines = [line.removeprefix("data: ").strip() for line in block.splitlines() if line.startswith("data: ")]
        if data_lines:
            payloads.append(json.loads("\n".join(data_lines)))
    return payloads


def test_fusion_api_emits_runtime_heartbeat_during_slow_runtime_gap():
    client = TestClient(
        create_app(
            runtime_client_factory=lambda: SlowRuntimeClient(),
            runtime_heartbeat_seconds=0.01,
        )
    )
    client.post("/chat/sessions", json={"session_id": "sess-heartbeat"})

    response = client.post("/chat/sessions/sess-heartbeat/messages", json={"message": "long task"})

    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    event_types = [payload["type"] for payload in payloads]
    heartbeat_index = next(
        index
        for index, payload in enumerate(payloads)
        if payload["type"] == "trace" and payload["metadata"].get("phase") == "runtime_heartbeat"
    )
    assert event_types.index("final_answer") > heartbeat_index
    heartbeat = payloads[heartbeat_index]
    assert heartbeat["content"].startswith("Runtime is still working")
    assert "elapsed" in heartbeat["content"]
    assert heartbeat["metadata"]["source"] == "fusion_api"
    assert "long task" not in response.text

    run = client.get("/chat/sessions/sess-heartbeat/runs").json()["runs"][0]
    detail = client.get(f"/chat/sessions/sess-heartbeat/runs/{run['id']}").json()
    persisted = [event["payload"] for event in detail["events"]]
    assert any(
        event["type"] == "trace" and event["metadata"].get("phase") == "runtime_heartbeat"
        for event in persisted
    )


class HangingRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-timeout", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        time.sleep(0.05)
        yield AgentEvent(type="final_answer", session_id=session_id, content="late answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_fusion_api_terminates_runtime_stream_after_configured_wall_clock_budget():
    client = TestClient(
        create_app(
            runtime_client_factory=lambda: HangingRuntimeClient(),
            runtime_heartbeat_seconds=0.01,
            runtime_max_seconds=0.02,
        )
    )
    client.post("/chat/sessions", json={"session_id": "sess-timeout"})

    response = client.post("/chat/sessions/sess-timeout/messages", json={"message": "realistic long analysis"})

    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    assert [payload["type"] for payload in payloads][-2:] == ["error", "done"]
    timeout = payloads[-2]
    assert timeout["metadata"]["error_code"] == "runtime_stream_timeout"
    assert timeout["metadata"]["retryable"] is False
    assert "realistic long analysis" not in response.text
    assert payloads[-1]["metadata"]["ok"] is False
    assert "late answer" not in response.text

    run = client.get("/chat/sessions/sess-timeout/runs").json()["runs"][0]
    assert run["status"] == "failed"
    detail = client.get(f"/chat/sessions/sess-timeout/runs/{run['id']}").json()
    assert [event["type"] for event in detail["events"]][-2:] == ["error", "done"]
