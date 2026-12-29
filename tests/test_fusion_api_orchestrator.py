import json

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class RuntimeClientThatShouldNotStream:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-orch", "workspace_path": workspace_path}

    def stream_message(
        self, session_id, message, *, files=None
    ):  # pragma: no cover - must not be called in opt-in mode
        raise AssertionError("runtime stream should not be called for opt-in orchestrator mode")


class RuntimeClientForDefaultRoute(RuntimeClientThatShouldNotStream):
    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="final_answer", session_id=session_id, content="runtime answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _sse_payloads(response):
    return [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]


def test_fusion_api_opt_in_orchestrator_streams_plan_trace_artifact_final_answer_and_replay(tmp_path):
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatShouldNotStream(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-orch", "workspace_path": "workspace/sess-orch"})

    response = client.post(
        "/api/v1/sessions/sess-orch/messages",
        json={"message": "run controlled csv", "orchestrator": True},
    )

    assert response.status_code == 200
    payloads = _sse_payloads(response)
    event_types = [payload["type"] for payload in payloads]
    assert event_types == [
        "trace",
        "trace",
        "plan_created",
        "plan_step_started",
        "tool_call_started",
        "execution_stdout",
        "execution_completed",
        "artifact_created",
        "plan_step_completed",
        "final_answer",
        "done",
    ]
    assert payloads[1]["metadata"]["phase"] == "fusion_orchestrator_started"
    assert payloads[7]["metadata"]["source_path"] == "results/orchestrator_summary.csv"
    assert payloads[7]["metadata"]["path"].startswith(".artifacts/")
    assert payloads[9]["content"].startswith("Fusion Agent Orchestrator completed")

    artifact_path = tmp_path / "workspace/sess-orch/results/orchestrator_summary.csv"
    assert artifact_path.is_file()
    assert "controller,fusion_agent_orchestrator" in artifact_path.read_text(encoding="utf-8")

    run = client.get("/api/v1/sessions/sess-orch/runs").json()["runs"][0]
    detail_events = client.get(f"/api/v1/sessions/sess-orch/runs/{run['id']}").json()["events"]
    assert [event["sequence"] for event in detail_events] == list(range(1, 12))
    assert [event["type"] for event in detail_events] == event_types

    plan = client.get("/api/v1/sessions/sess-orch/plan").json()["steps"]
    assert [(step["id"], step["status"]) for step in plan] == [("orchestrator-step-1", "completed")]
    artifacts = client.get("/api/v1/sessions/sess-orch/artifacts").json()["artifacts"]
    assert artifacts[0]["path"].startswith(".artifacts/")
    assert artifacts[0]["path"].endswith("results/orchestrator_summary.csv")

    replay_id = client.post("/api/v1/sessions/sess-orch/replay").json()["id"]
    replay = client.get(f"/api/v1/replays/{replay_id}").json()
    expected_replay_event_types = [
        payload["type"]
        for payload in payloads
        if (payload.get("metadata") or {}).get("phase") not in {"runtime_started", "runtime_provenance"}
    ]
    assert [event["type"] for event in replay["run_events"]] == expected_replay_event_types
    assert replay["plan"]["steps"][0]["status"] == "completed"
    assert replay["artifacts"][0]["name"] == "orchestrator_summary.csv"


def test_fusion_api_orchestrator_mode_alias_opts_in_without_breaking_default_route(tmp_path):
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientForDefaultRoute(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-default"})
    client.post("/api/v1/sessions", json={"session_id": "sess-mode"})

    default_response = client.post("/api/v1/sessions/sess-default/messages", json={"message": "hello"})
    mode_response = client.post(
        "/api/v1/sessions/sess-mode/messages",
        json={"message": "hello", "mode": "fusion_orchestrator"},
    )

    assert [payload["type"] for payload in _sse_payloads(default_response)] == ["trace", "final_answer", "done"]
    assert "runtime answer" in default_response.text
    assert "event: plan_created" in mode_response.text
    assert "Fusion Agent Orchestrator completed" in mode_response.text


def test_fusion_api_orchestrator_deduplicates_repeated_artifact_path_and_preserves_execution_events(tmp_path):
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatShouldNotStream(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-dedupe", "workspace_path": "workspace/sess-dedupe"})

    first = client.post("/api/v1/sessions/sess-dedupe/messages", json={"message": "first", "orchestrator": True})
    second = client.post("/api/v1/sessions/sess-dedupe/messages", json={"message": "second", "orchestrator": True})

    assert first.status_code == 200
    assert second.status_code == 200
    artifacts = client.get("/api/v1/sessions/sess-dedupe/artifacts").json()["artifacts"]
    assert len(artifacts) == 2
    assert len({artifact["path"] for artifact in artifacts}) == 2
    assert all(artifact["path"].endswith("results/orchestrator_summary.csv") for artifact in artifacts)

    run = client.get("/api/v1/sessions/sess-dedupe/runs").json()["runs"][-1]
    event_types = [
        event["type"] for event in client.get(f"/api/v1/sessions/sess-dedupe/runs/{run['id']}").json()["events"]
    ]
    assert "execution_stdout" in event_types
    assert "execution_completed" in event_types
    execution_completed = next(
        event
        for event in client.get(f"/api/v1/sessions/sess-dedupe/runs/{run['id']}").json()["events"]
        if event["type"] == "execution_completed"
    )
    assert execution_completed["metadata"]["ok"] is True


def test_fusion_api_orchestrator_rejects_workspace_traversal_session_path(tmp_path):
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatShouldNotStream(), workspace_root=str(tmp_path))
    )

    response = client.post(
        "/api/v1/sessions",
        json={"session_id": "sess-unsafe-orch", "workspace_path": "../escape"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe workspace path"


def test_fusion_api_orchestrator_failure_path_sanitizes_sse_run_detail_and_replay(tmp_path, monkeypatch):
    from omics_assistant.agent.orchestrator import FusionAgentOrchestrator

    def _raise_secret(self, message):
        raise RuntimeError("executor failed api_key=sk-secret token=abc123 password=hunter2")

    monkeypatch.setattr(FusionAgentOrchestrator, "_write_summary_artifact", _raise_secret)

    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatShouldNotStream(), workspace_root=str(tmp_path))
    )
    client.post("/api/v1/sessions", json={"session_id": "sess-orch-fail", "workspace_path": "workspace/sess-orch-fail"})

    response = client.post(
        "/api/v1/sessions/sess-orch-fail/messages",
        json={"message": "fail orchestrator", "orchestrator": True},
    )
    assert response.status_code == 200

    payloads = _sse_payloads(response)
    execution_completed = next(payload for payload in payloads if payload["type"] == "execution_completed")
    assert {"ok", "exit_code"}.issubset(execution_completed["metadata"].keys())

    stderr_payload = next(payload for payload in payloads if payload["type"] == "execution_stderr")
    assert "sk-secret" not in (stderr_payload.get("content") or "")
    assert "abc123" not in (stderr_payload.get("content") or "")
    assert "hunter2" not in (stderr_payload.get("content") or "")

    run = client.get("/api/v1/sessions/sess-orch-fail/runs").json()["runs"][0]
    detail = client.get(f"/api/v1/sessions/sess-orch-fail/runs/{run['id']}").json()
    serialized_detail = str(detail)
    assert "sk-secret" not in serialized_detail
    assert "abc123" not in serialized_detail
    assert "hunter2" not in serialized_detail

    replay_id = client.post("/api/v1/sessions/sess-orch-fail/replay").json()["id"]
    replay = client.get(f"/api/v1/replays/{replay_id}").json()
    serialized_replay = str(replay)
    assert "sk-secret" not in serialized_replay
    assert "abc123" not in serialized_replay
    assert "hunter2" not in serialized_replay


def test_fusion_api_orchestrator_emits_single_artifact_created_per_run(tmp_path):
    client = TestClient(
        create_app(runtime_client_factory=lambda: RuntimeClientThatShouldNotStream(), workspace_root=str(tmp_path))
    )
    client.post(
        "/api/v1/sessions", json={"session_id": "sess-single-art", "workspace_path": "workspace/sess-single-art"}
    )

    response = client.post(
        "/api/v1/sessions/sess-single-art/messages",
        json={"message": "create one artifact", "orchestrator": True},
    )
    assert response.status_code == 200

    payloads = _sse_payloads(response)
    assert len([payload for payload in payloads if payload["type"] == "artifact_created"]) == 1
    success_completed = next(payload for payload in payloads if payload["type"] == "execution_completed")
    assert {"ok", "exit_code", "tool_name"}.issubset(success_completed["metadata"].keys())

    run = client.get("/api/v1/sessions/sess-single-art/runs").json()["runs"][0]
    action = next(item for item in payloads if item["type"] == "tool_call_started")["metadata"]["action_id"]
    assert (
        success_completed["metadata"].items()
        >= {
            "run_id": run["id"],
            "action_id": action,
            "ok": True,
            "exit_code": 0,
            "cancelled": False,
            "timed_out": False,
        }.items()
    )
    detail_events = client.get(f"/api/v1/sessions/sess-single-art/runs/{run['id']}").json()["events"]
    assert len([event for event in detail_events if event["type"] == "artifact_created"]) == 1
