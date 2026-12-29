"""Offline SSE boundaries for native approval suspension and evidence identity."""

import hashlib
import json

import anyio
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from omics_assistant.agent.events import AgentEvent
from services.agent_runtime.app.main import CreateSessionRequest, StreamMessageRequest, create_app
from services.agent_runtime.app.native_agent import NativeAgentAdapter, SkillRegistry


def _events(body):
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _call(name, call_id, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "id": call_id, "args": args}])


@pytest.mark.parametrize("disconnect", [True, False])
def test_native_approval_preserves_skill_reads(tmp_path, disconnect):
    for name in ("first", "second"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(f"# {name}")

    turns = iter(
        [
            _call("read_skill", "before", skill_id="first"),
            _call("enter_plan_mode", "plan", summary="Check totals", steps=[]),
            _call("read_skill", "after", skill_id="second"),
            AIMessage(content="Checked totals"),
        ]
    )

    class Model:
        def bind_tools(self, tools):
            return self

        def stream(self, messages):
            yield next(turns)

    adapter = NativeAgentAdapter(
        session_id="s",
        workspace_path=str(tmp_path),
        skill_registry=SkillRegistry(know_how_dir=str(tmp_path)),
        llm_factory=Model,
        mcp_tools_builder=lambda **kwargs: ([], []),
    )
    app = create_app(adapter_factory=lambda **kwargs: adapter)
    routes = {route.path: route.endpoint for route in app.routes}
    routes["/sessions"](CreateSessionRequest(session_id="s", workspace_path=str(tmp_path)))
    response = routes["/sessions/{session_id}/messages/stream"](
        "s", StreamMessageRequest(message="Review totals", run_id="r", execution_mode="plan")
    )
    events = []

    async def consume():
        with anyio.fail_after(8):
            async for chunk in response.body_iterator:
                events.extend(_events(chunk))
                if events[-1]["type"] == "enter_plan_mode":
                    approval = events[-1]["metadata"]["approval_id"]
                    if disconnect:
                        await response.body_iterator.aclose()
                        return approval
                    decision = client.post(
                        "/sessions/s/runs/r/plan-approval", json={"approval_id": approval, "action": "approve"}
                    )
                    assert decision.json()["resumed"]

    with TestClient(app) as client:
        approval = anyio.run(consume)
        if disconnect:
            release = client.post(
                "/sessions/s/runs/r/plan-approval", json={"approval_id": approval, "action": "release"}
            )
            assert release.status_code == 200
            resumed = client.post(
                "/sessions/s/runs/r/resume",
                json={"approval_id": approval, "action": "approve", "checkpoint": {"message": "Review totals"}},
            )
            assert resumed.status_code == 200
            events.extend(_events(resumed.text))
        assert client.delete("/sessions/s").status_code == 204

    assert events[-1]["type"] == "done" and events[-1]["metadata"]["ok"]
    pending = next(i for i, event in enumerate(events) if event["type"] == "enter_plan_mode")
    reports = [event for event in events if event["metadata"].get("phase") == "runtime_provenance"]
    assert len(reports) == 2 and reports[0] == events[pending - 1]
    for report, name, call in zip(reports, ("first", "second"), ("before", "after"), strict=True):
        snapshot = report["metadata"]["provenance"]
        assert snapshot["run_id"] == "r"
        read = snapshot["retrieval"]["skills"][-1]
        assert (read["id"], read["tool_call_id"]) == (name, call)
        assert read["delivered_sha256"] == hashlib.sha256(f"# {name}".encode()).hexdigest()


@pytest.mark.parametrize("field", ["session_id", "run_id"])
@pytest.mark.parametrize("level", ["event", "metadata", "provenance"])
def test_conflicting_adapter_identity_stops_sse_before_substitution(level, field):
    class Adapter:
        def stream_message(self, message, **kwargs):
            yield AgentEvent(type="execution_started", metadata={"action_id": "a"})
            metadata = {"action_id": "a", "run_id": "r", "exit_code": 0, "timed_out": False, "cancelled": False}
            event = AgentEvent(type="execution_completed", content="foreign data", metadata=metadata)
            if level == "event":
                setattr(event, field, "foreign")
            elif level == "metadata":
                metadata[field] = "foreign"
            else:
                event = AgentEvent(
                    type="trace", metadata={"phase": "runtime_provenance", "provenance": {field: "foreign"}}
                )
            yield event
            yield AgentEvent(type="final_answer", content="foreign answer")
            yield AgentEvent(type="done", metadata={"ok": True})

        def cancel_run(self, run_id):
            assert run_id == "r"
            return {"accepted": True, "terminated": False}

    with TestClient(create_app(adapter_factory=lambda **kwargs: Adapter())) as client:
        client.post("/sessions", json={"session_id": "s"})
        response = client.post("/sessions/s/messages/stream", json={"message": "check", "run_id": "r"})
        assert "foreign" not in response.text
        events = _events(response.text)
        assert all((event["session_id"], event["run_id"]) == ("s", "r") for event in events)
        assert events[0]["type"] == "execution_started"
        assert events[-2]["metadata"]["error_code"] == "runtime_evidence_identity_mismatch"
        assert events[-1]["type"] == "done" and events[-1]["metadata"]["ok"] is False
        assert client.delete("/sessions/s").status_code == 409


@pytest.mark.parametrize("approval", [True, False])
def test_empty_provenance_sent_once_with_implicit_ids(approval):
    class Adapter:
        def stream_message(self, message, **kwargs):
            if approval:
                yield AgentEvent(type="enter_plan_mode", metadata={"approval_id": "pending"})
            yield AgentEvent(type="done", metadata={"ok": True})

    with TestClient(create_app(adapter_factory=lambda **kwargs: Adapter())) as client:
        client.post("/sessions", json={"session_id": "s"})
        response = client.post("/sessions/s/messages/stream", json={"message": "check", "run_id": "r"})
    events = _events(response.text)
    assert all((event["session_id"], event["run_id"]) == ("s", "r") for event in events)
    assert [event["type"] for event in events] == (
        ["trace", "enter_plan_mode", "done"] if approval else ["trace", "done"]
    )
    assert events[0]["metadata"]["phase"] == "runtime_provenance"
    assert events[0]["metadata"]["provenance"]["retrieval"]["skills"] == []
    assert events[-1]["metadata"]["ok"]


def test_approval_during_unresolved_execution_cannot_release_reservation():
    cancellations = []

    class Adapter:
        def stream_message(self, message, **kwargs):
            yield AgentEvent(type="execution_started", metadata={"action_id": "a"})
            yield AgentEvent(type="enter_plan_mode", metadata={"approval_id": "pending"})

        def decide_plan_approval(self, *args):
            pytest.fail("Pending execution cannot be retired as an idle approval")

        def cancel_run(self, run_id):
            cancellations.append(run_id)
            return {"accepted": True, "terminated": len(cancellations) == 2}

    app = create_app(adapter_factory=lambda **kwargs: Adapter())
    routes = {route.path: route.endpoint for route in app.routes}
    routes["/sessions"](CreateSessionRequest(session_id="s"))
    response = routes["/sessions/{session_id}/messages/stream"]("s", StreamMessageRequest(message="check", run_id="r"))

    async def disconnect():
        async for chunk in response.body_iterator:
            assert "event: enter_plan_mode" not in chunk
            if "executor_stream_incomplete" in chunk:
                await response.body_iterator.aclose()
                return
        pytest.fail("Expected interruption for an approval with unfinished execution")

    anyio.run(disconnect)
    with TestClient(app) as client:
        assert client.delete("/sessions/s").status_code == 409
        assert client.post("/sessions/s/runs/r/cancel").json()["terminated"]
        assert client.delete("/sessions/s").status_code == 204
    assert cancellations == ["r", "r"]
