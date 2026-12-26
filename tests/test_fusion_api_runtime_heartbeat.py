import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.fusion_api.app.main import (
    _stream_runtime_events_with_recovery,
    _stream_with_runtime_heartbeats,
    create_app,
)
from services.fusion_api.app.main_models import ChatSession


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
        event["type"] == "trace" and event["metadata"].get("phase") == "runtime_heartbeat" for event in persisted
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


@pytest.mark.parametrize("resume", [False, True], ids=["timeout-reading-body", "cancel-awaiting-headers"])
def test_runtime_http_pump_exits_while_server_is_still_waiting(monkeypatch, resume):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    cancel = threading.Event()
    received = threading.Event()
    disconnected = threading.Event()
    run_id = "run-stalled-http"

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            if resume:
                cancel.set()
            else:
                self.send_response_only(200)
                self.end_headers()
                self.wfile.write(b'data: {"type":"trace"}\n\ndata: {"type":')
            received.set()
            self.connection.settimeout(3)
            try:
                if not self.rfile.read(1):
                    disconnected.set()
            except ConnectionResetError:
                disconnected.set()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 3
        peer = threading.Thread(target=server.handle_request)
        peer.start()
        client = AgentRuntimeClient(f"http://127.0.0.1:{server.server_port}", stream_timeout_seconds=5)
        if resume:
            source = client.resume_run("s", run_id, approval_id="a", action="approve")
        else:
            source = _stream_runtime_events_with_recovery(
                client, session=ChatSession(id="s"), message="wait", files=[], run_id=run_id
            )
        events = _stream_with_runtime_heartbeats(
            source,
            session_id="s",
            run_id=run_id,
            heartbeat_seconds=0,
            max_seconds=0.1,
            cancel_event=cancel,
            is_paused=lambda: not received.is_set(),
        )
        try:
            if resume:
                assert list(events) == []
            else:
                assert next(events).type == "trace"
                assert next(events).metadata["error_code"] == "runtime_stream_timeout"
            assert received.is_set()
            assert not any(t.name == f"fusion-runtime-events-{run_id}" for t in threading.enumerate())
            assert not client.cancel_stream("s", run_id)
            assert disconnected.wait(1)
        finally:
            events.close()
            peer.join(4)
        assert not peer.is_alive()
