import hashlib

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-replay", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="assistant_delta", session_id=session_id, content="working")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={"name": "result.csv", "path": "artifacts/result.csv", "mime_type": "text/csv", "size_bytes": 13},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(workspace_root, db_path=None):
    kwargs = {"runtime_client_factory": lambda: FakeRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    kwargs["workspace_root"] = str(workspace_root)
    return TestClient(create_app(**kwargs))


def _populate_session(client: TestClient, workspace_root) -> None:
    client.post("/api/v1/sessions", json={"session_id": "sess-replay", "workspace_path": "workspace/sess-replay"})
    client.post(
        "/api/v1/sessions/sess-replay/files",
        json={"name": "input.csv", "path": "uploads/input.csv", "mime_type": "text/csv", "size_bytes": 12},
    )
    result = workspace_root / "workspace/sess-replay/artifacts/result.csv"
    result.parent.mkdir(parents=True, exist_ok=True)
    result.write_bytes(b"a,b\n1,2\n")
    source = workspace_root / "workspace/sess-replay/uploads/input.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"a,b\n3,4\n")
    response = client.post("/api/v1/sessions/sess-replay/messages", json={"message": "summarize"})
    assert response.status_code == 200
    assert '"ok": true' in response.text


def _result_snapshot_path(run_id):
    digest = hashlib.sha256(b"a,b\n1,2\n").hexdigest()
    return f".artifacts/{run_id}/{digest}/artifacts/result.csv"


def test_fusion_api_creates_replay_snapshot_with_session_activity(tmp_path):
    client = _client(tmp_path)
    _populate_session(client, tmp_path)

    create_response = client.post("/api/v1/sessions/sess-replay/replay")

    assert create_response.status_code == 201
    created = create_response.json()
    assert created["id"].startswith("share-")
    assert created["replay_id"].startswith("replay-")
    assert created["session_id"] == "sess-replay"
    assert created["view_url"] == f"/replay/{created['id']}/view"

    replay = client.get(f"/api/v1/replays/{created['id']}").json()
    assert replay["id"] == created["id"]
    assert replay["session_id"] == "sess-replay"
    assert replay["session"]["id"] == "sess-replay"
    assert "workspace_path" not in replay["session"]
    assert [message["role"] for message in replay["messages"]] == ["user", "assistant"]
    assert replay["messages"][1]["content"] == "answer: summarize"
    assert [trace["type"] for trace in replay["traces"]] == [
        "assistant_delta",
        "artifact_created",
        "final_answer",
        "done",
    ]
    assert replay["files"][0]["path"] == "uploads/input.csv"
    assert replay["artifacts"][0]["path"] == _result_snapshot_path(replay["runs"][0]["id"])


def test_fusion_api_replay_persists_across_sqlite_app_restarts(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(tmp_path, db_path)
    _populate_session(client, tmp_path)
    created = client.post("/api/v1/sessions/sess-replay/replay").json()

    restarted = _client(tmp_path, db_path)
    replay_response = restarted.get(f"/api/v1/replays/{created['id']}")

    assert replay_response.status_code == 200
    replay = replay_response.json()
    assert replay["id"] == created["id"]
    assert replay["messages"][0]["content"] == "summarize"
    assert replay["traces"][2]["type"] == "final_answer"
    assert replay["artifacts"][0]["name"] == "result.csv"


def test_fusion_api_replay_returns_404_for_missing_session_or_share(tmp_path):
    client = _client(tmp_path)

    missing_session = client.post("/api/v1/sessions/missing/replay")
    missing_share = client.get("/api/v1/replays/share-missing")

    assert missing_session.status_code == 404
    assert missing_session.json()["detail"] == "Session not found"
    assert missing_share.status_code == 404
    assert missing_share.json()["detail"] == "Replay not found"


def test_fusion_api_serves_replay_html_view_for_browser_sharing(tmp_path):
    client = _client(tmp_path)
    _populate_session(client, tmp_path)
    created = client.post("/api/v1/sessions/sess-replay/replay").json()

    response = client.get(f"/replay/{created['id']}/view")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Omics Assistant 组学助手 Replay" in response.text
    assert "answer: summarize" in response.text
    assert "artifact_created" in response.text
    run_id = client.get("/api/v1/sessions/sess-replay/runs").json()["runs"][0]["id"]
    assert _result_snapshot_path(run_id) in response.text
