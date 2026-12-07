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
    client.post("/api/v1/sessions", json={"session_id": "sess-heartbeat"})

    response = client.post("/api/v1/sessions/sess-heartbeat/messages", json={"message": "long task"})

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

    run = client.get("/api/v1/sessions/sess-heartbeat/runs").json()["runs"][0]
    detail = client.get(f"/api/v1/sessions/sess-heartbeat/runs/{run['id']}").json()
    persisted = [event["payload"] for event in detail["events"]]
    assert any(
        event["type"] == "trace" and event["metadata"].get("phase") == "runtime_heartbeat"
        for event in persisted
    )


class HangingRuntimeClient:
    terminated = False

    def cancel_run(self, session_id, run_id):
        return {"accepted": True, "terminated": self.terminated, "namespace_reset": self.terminated}

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-timeout", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        time.sleep(0.05)
        yield AgentEvent(type="final_answer", session_id=session_id, content="late answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_fusion_api_terminates_runtime_stream_after_configured_wall_clock_budget():
    runtime = HangingRuntimeClient()
    client = TestClient(
        create_app(
            runtime_client_factory=lambda: runtime,
            runtime_heartbeat_seconds=0.01,
            runtime_max_seconds=0.02,
        )
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-timeout"})

    response = client.post("/api/v1/sessions/sess-timeout/messages", json={"message": "realistic long analysis"})

    assert response.status_code == 200
    payloads = _sse_payloads(response.text)
    assert not any(payload["type"] == "done" for payload in payloads)
    timeout = next(payload for payload in payloads if payload["type"] == "error")
    assert timeout["metadata"]["error_code"] == "runtime_stream_timeout"
    assert timeout["metadata"]["retryable"] is False
    assert "realistic long analysis" not in response.text
    assert "late answer" not in response.text

    run = client.get("/api/v1/sessions/sess-timeout/runs").json()["runs"][0]
    assert run["status"] == "running"
    assert run["ended_at"] is None
    detail = client.get(f"/api/v1/sessions/sess-timeout/runs/{run['id']}").json()
    assert any(event["metadata"].get("phase") == "cancellation_requested" for event in detail["events"])
    assert client.post("/api/v1/sessions/sess-timeout/messages", json={"message": "try again"}).status_code == 409
    runtime.terminated = True
    settled = client.get(f"/api/v1/sessions/sess-timeout/runs/{run['id']}").json()
    assert settled["run"]["status"] == "cancelled"
    assert settled["events"][-1]["type"] == "run_cancelled"
