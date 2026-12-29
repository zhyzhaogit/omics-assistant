from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app
from tests.execution_events import execution_completed


class ExecutorStreamRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-stream-order", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, run_id, files=None):
        action = {"run_id": run_id, "action_id": "action-1"}
        yield AgentEvent(
            type="tool_call_started", session_id=session_id, content="print('x')", metadata={"tool_name": "executor"}
        )
        yield AgentEvent(
            type="execution_started", session_id=session_id, run_id=run_id, content="print('x')", metadata=action
        )
        yield AgentEvent(
            type="execution_stdout",
            session_id=session_id,
            run_id=run_id,
            content="out-1\n",
            metadata={**action, "stream": "stdout"},
        )
        yield AgentEvent(
            type="execution_stderr",
            session_id=session_id,
            run_id=run_id,
            content="err-1\n",
            metadata={**action, "stream": "stderr"},
        )
        yield execution_completed(session_id, run_id, action["action_id"])
        yield AgentEvent(
            type="tool_result", session_id=session_id, content="out-1\n", metadata={"action_id": "action-1", "ok": True}
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"done: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_fusion_api_persists_executor_stream_events_in_sse_order():
    client = TestClient(create_app(runtime_client_factory=lambda: ExecutorStreamRuntimeClient()))
    client.post("/api/v1/sessions", json={"session_id": "sess-stream-order"})

    response = client.post("/api/v1/sessions/sess-stream-order/messages", json={"message": "stream"})

    assert response.status_code == 200
    sse_types = [
        line.removeprefix("event: ").strip() for line in response.text.splitlines() if line.startswith("event: ")
    ]
    run = client.get("/api/v1/sessions/sess-stream-order/runs").json()["runs"][0]
    events = client.get(f"/api/v1/sessions/sess-stream-order/runs/{run['id']}").json()["events"]

    assert [event["type"] for event in events] == sse_types
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert [event["type"] for event in events] == [
        "trace",
        "tool_call_started",
        "execution_started",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "tool_result",
        "final_answer",
        "done",
    ]
