from __future__ import annotations

import json
from pathlib import Path

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class ContractRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-contract", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="plan_created", session_id=session_id, metadata={"steps": [{"id": "step-1", "title": "Inspect data"}]})
        yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id": "step-1"})
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(**kwargs):
    return TestClient(create_app(runtime_client_factory=lambda: ContractRuntimeClient(), **kwargs))


def test_fusion_openapi_snapshot_fixture_exists_and_documents_phase_1_routes():
    fixture = Path("tests/fixtures/fusion_openapi_snapshot.json")

    assert fixture.is_file()
    snapshot = json.loads(fixture.read_text())
    assert snapshot["info"]["title"] == _client().app.title
    paths = snapshot["paths"]
    assert "/chat/sessions/{session_id}/projection" in paths
    assert "/chat/sessions/{session_id}/events" in paths
    assert "/chat/capabilities" in paths
    assert "/chat/projects" in paths
    assert "/chat/projects/{project_id}/tasks" in paths
    assert "/chat/sessions/{session_id}/messages" in paths
    message_responses = paths["/chat/sessions/{session_id}/messages"]["post"]["responses"]
    assert "text/event-stream" in message_responses["200"]["content"]


def test_projection_route_returns_compact_ui_hydration_shape_with_active_run_and_archived_tasks_hidden():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-contract"})
    client.post("/chat/sessions/sess-contract/messages", json={"message": "hello"})
    client.delete("/chat/sessions/sess-contract/tasks/step-1")

    response = client.get("/chat/sessions/sess-contract/projection")

    assert response.status_code == 200
    body = response.json()
    assert body["session"]["id"] == "sess-contract"
    assert [message["role"] for message in body["messages"]] == ["user", "assistant"]
    assert body["runs"][0]["status"] == "completed"
    assert body["active_run"] is None
    assert body["events"]["count"] == 5
    assert body["events"]["latest_sequence_by_run"] == {body["runs"][0]["id"]: 5}
    assert body["plan"]["steps"] == []
    assert body["files"] == []
    assert body["artifacts"] == []
    assert body["replays"] == []


def test_events_route_paginates_after_sequence_and_rejects_missing_run():
    client = _client()
    client.post("/chat/sessions", json={"session_id": "sess-events"})
    client.post("/chat/sessions/sess-events/messages", json={"message": "hello"})
    run_id = client.get("/chat/sessions/sess-events/runs").json()["runs"][0]["id"]

    response = client.get(f"/chat/sessions/sess-events/events?run_id={run_id}&after_sequence=2&limit=2")

    assert response.status_code == 200
    body = response.json()
    assert [event["sequence"] for event in body["events"]] == [3, 4]
    assert body["pagination"] == {"after_sequence": 2, "limit": 2, "next_after_sequence": 4, "has_more": True}

    missing = client.get("/chat/sessions/sess-events/events?run_id=run-missing")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Run not found"


def test_capabilities_route_is_browser_safe_and_hides_internal_executor_url(monkeypatch):
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor:8010")
    client = _client()

    response = client.get("/chat/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["fusion_api"]["version"] == "0.1.0"
    assert body["executor"]["browser_direct_access"] is False
    assert {language["id"] for language in body["executor"]["languages"]} >= {"python", "bash", "r"}
    assert "executor:8010" not in json.dumps(body)
    assert body["limits"]["event_page_max"] == 1000


def test_legacy_and_react_shadow_routes_coexist(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><div id="root"></div><script type="module" src="/assets/app.js"></script>')
    (assets / "app.js").write_text("console.log('react fusion')")

    client = _client(fusion_web_dist_path=str(dist))

    legacy = client.get("/legacy")
    app = client.get("/app")
    asset = client.get("/assets/app.js")

    assert legacy.status_code == 200
    assert "Omics Assistant 组学助手" in legacy.text
    assert app.status_code == 200
    assert '<div id="root"></div>' in app.text
    assert asset.status_code == 200
    assert "react fusion" in asset.text
