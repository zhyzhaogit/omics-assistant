import sqlite3

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class DeleteRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-delete", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="assistant_delta", session_id=session_id, content="working")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={
                "name": "result.txt",
                "path": "artifacts/result.txt",
                "mime_type": "text/plain",
                "size_bytes": 6,
            },
        )
        yield AgentEvent(
            type="plan_created",
            session_id=session_id,
            metadata={"steps": [{"id": "step-delete", "title": "Delete me"}]},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="done")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(*, db_path=None, workspace_root=None):
    kwargs = {"runtime_client_factory": lambda: DeleteRuntimeClient()}
    if db_path is not None:
        kwargs["storage_path"] = str(db_path)
    if workspace_root is not None:
        kwargs["workspace_root"] = str(workspace_root)
    return TestClient(create_app(**kwargs))


def _populate_session(client: TestClient, *, session_id: str = "sess-delete") -> dict[str, str]:
    create_response = client.post(
        "/chat/sessions",
        json={"session_id": session_id, "workspace_path": f"workspace/{session_id}"},
    )
    assert create_response.status_code == 200
    upload_response = client.post(
        f"/chat/sessions/{session_id}/files/upload",
        params={"filename": "input.txt"},
        content=b"input",
        headers={"Content-Type": "text/plain"},
    )
    assert upload_response.status_code == 201
    message_response = client.post(f"/chat/sessions/{session_id}/messages", json={"message": "hello"})
    assert message_response.status_code == 200
    replay_response = client.post(f"/chat/sessions/{session_id}/replay")
    assert replay_response.status_code == 201
    return {"share_id": replay_response.json()["id"]}


def test_delete_session_removes_owned_metadata_and_workspace_files_for_memory_storage(tmp_path):
    workspace_root = tmp_path / "workspace-root"
    client = _client(workspace_root=workspace_root)
    ids = _populate_session(client)
    uploaded_file = workspace_root / "workspace" / "sess-delete" / "uploads" / "input.txt"
    manual_workspace_file = workspace_root / "workspace" / "sess-delete" / "manual-note.txt"
    manual_workspace_file.write_text("preserve manual workspace data", encoding="utf-8")
    assert uploaded_file.read_bytes() == b"input"

    response = client.delete("/chat/sessions/sess-delete")

    assert response.status_code == 204
    assert response.content == b""
    assert not uploaded_file.exists()
    assert not manual_workspace_file.exists()
    assert client.get("/chat/sessions/sess-delete").status_code == 404
    assert client.get("/chat/sessions/sess-delete/traces").status_code == 404
    assert client.get("/chat/sessions/sess-delete/files").status_code == 404
    assert client.get("/chat/sessions/sess-delete/artifacts").status_code == 404
    assert client.get("/chat/sessions/sess-delete/plan").status_code == 404
    assert client.get("/chat/sessions/sess-delete/tasks").status_code == 404
    assert client.get(f"/replay/{ids['share_id']}").status_code == 404
    assert client.delete("/chat/sessions/sess-delete").status_code == 404


def test_delete_session_removes_all_session_owned_sqlite_rows_and_replays(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    workspace_root = tmp_path / "workspace-root"
    client = _client(db_path=db_path, workspace_root=workspace_root)
    ids = _populate_session(client)
    uploaded_file = workspace_root / "workspace" / "sess-delete" / "uploads" / "input.txt"
    assert uploaded_file.exists()

    response = client.delete("/chat/sessions/sess-delete")

    assert response.status_code == 204
    assert not uploaded_file.exists()
    assert client.get(f"/replay/{ids['share_id']}").status_code == 404
    with sqlite3.connect(db_path) as conn:
        session_count = conn.execute("SELECT COUNT(*) FROM sessions WHERE id = ?", ("sess-delete",)).fetchone()[0]
        assert session_count == 0
        for table in ("messages", "traces", "files", "plan_steps", "replay_snapshots"):
            count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE session_id = ?", ("sess-delete",)).fetchone()[0]
            assert count == 0, table
    assert client.delete("/chat/sessions/sess-delete").status_code == 404


def test_delete_session_keeps_workspace_when_another_session_references_it(tmp_path):
    workspace_root = tmp_path / "workspace-root"
    client = _client(workspace_root=workspace_root)
    shared_path = "workspace/shared"
    for session_id in ("sess-delete-a", "sess-delete-b"):
        response = client.post(
            "/chat/sessions",
            json={"session_id": session_id, "workspace_path": shared_path},
        )
        assert response.status_code == 200
    shared_file = workspace_root / shared_path / "keep.txt"
    shared_file.write_text("shared", encoding="utf-8")

    response = client.delete("/chat/sessions/sess-delete-a")

    assert response.status_code == 204
    assert shared_file.read_text(encoding="utf-8") == "shared"
