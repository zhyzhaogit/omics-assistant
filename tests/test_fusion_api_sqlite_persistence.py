import hashlib
import sqlite3

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-persist", "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="assistant_delta", session_id=session_id, content="working")
        yield AgentEvent(
            type="artifact_created",
            session_id=session_id,
            metadata={"name": "plot.png", "path": "artifacts/plot.png", "mime_type": "image/png", "size_bytes": 8},
        )
        yield AgentEvent(type="final_answer", session_id=session_id, content="persisted answer")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def _client(db_path, workspace_root):
    return TestClient(
        create_app(
            runtime_client_factory=lambda: FakeRuntimeClient(),
            storage_path=str(db_path),
            workspace_root=str(workspace_root),
        )
    )


def test_sqlite_storage_migrates_duplicate_artifact_paths_to_single_row(tmp_path):
    from services.fusion_api.app.main_models import ChatSession, StoredFile
    from services.fusion_api.app.storage import SQLiteFusionStorage

    db_path = tmp_path / "fusion.db"
    storage = SQLiteFusionStorage(db_path)
    storage.save_session(ChatSession(id="sess-dup"))
    storage.add_file(
        "sess-dup",
        StoredFile(
            id="artifact-old", name="markers.csv", path="results/markers.csv", mime_type="text/csv", size_bytes=1
        ),
        kind="artifact",
    )
    with storage._connection_context() as conn:  # seed legacy duplicate rows that predate the unique index migration
        conn.execute("PRAGMA user_version = 0")
        conn.execute("DROP INDEX IF EXISTS idx_files_session_kind_path")
        conn.execute(
            """
            INSERT INTO files(id, session_id, kind, name, path, mime_type, size_bytes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "artifact-new",
                "sess-dup",
                "artifact",
                "markers.csv",
                "results/markers.csv",
                "text/csv",
                42,
                "2999-01-01T00:00:00+00:00",
            ),
        )

    restarted = SQLiteFusionStorage(db_path)

    artifacts = restarted.get_session("sess-dup").artifacts
    assert [(artifact.id, artifact.path, artifact.size_bytes) for artifact in artifacts] == [
        ("artifact-new", "results/markers.csv", 42)
    ]


def test_sqlite_storage_persists_session_messages_traces_files_and_artifacts_across_app_restarts(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path, tmp_path)

    create_response = client.post(
        "/chat/sessions", json={"session_id": "sess-persist", "workspace_path": "workspace/sess-persist"}
    )
    assert create_response.status_code == 200
    file_response = client.post(
        "/chat/sessions/sess-persist/files",
        json={"name": "input.csv", "path": "uploads/input.csv", "mime_type": "text/csv", "size_bytes": 12},
    )
    assert file_response.status_code == 200
    plot = tmp_path / "workspace/sess-persist/artifacts/plot.png"
    plot.parent.mkdir(parents=True, exist_ok=True)
    plot.write_bytes(b"plotdata")
    source = tmp_path / "workspace/sess-persist/uploads/input.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"a,b\n3,4\n")
    stream_response = client.post("/chat/sessions/sess-persist/messages", json={"message": "hello"})
    assert stream_response.status_code == 200
    assert "event: final_answer" in stream_response.text
    assert '"ok": true' in stream_response.text

    restarted = _client(db_path, tmp_path)

    session = restarted.get("/chat/sessions/sess-persist").json()
    assert session["id"] == "sess-persist"
    assert session["workspace_path"] == "workspace/sess-persist"
    assert [message["role"] for message in session["messages"]] == ["user", "assistant"]
    assert session["messages"][0]["content"] == "hello"
    assert session["messages"][1]["content"] == "persisted answer"

    traces = restarted.get("/chat/sessions/sess-persist/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == ["assistant_delta", "artifact_created", "final_answer", "done"]

    files = restarted.get("/chat/sessions/sess-persist/files").json()["files"]
    assert len(files) == 1
    assert files[0]["name"] == "input.csv"
    assert files[0]["path"] == "uploads/input.csv"

    artifacts = restarted.get("/chat/sessions/sess-persist/artifacts").json()["artifacts"]
    assert len(artifacts) == 1
    assert artifacts[0]["name"] == "plot.png"
    run_id = restarted.get("/chat/sessions/sess-persist/runs").json()["runs"][0]["id"]
    digest = hashlib.sha256(b"plotdata").hexdigest()
    assert artifacts[0]["path"] == f".artifacts/{run_id}/{digest}/artifacts/plot.png"


def test_sqlite_storage_lists_sessions_after_restart(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path, tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-a", "workspace_path": "workspace/a"})
    client.post("/chat/sessions", json={"session_id": "sess-b", "workspace_path": "workspace/b"})
    client.post("/chat/sessions/sess-a/messages", json={"message": "hello"})

    restarted = _client(db_path, tmp_path)

    response = restarted.get("/chat/sessions")

    assert response.status_code == 200
    sessions = response.json()["sessions"]
    assert [session["id"] for session in sessions] == ["sess-a", "sess-b"]
    assert sessions[0]["message_count"] == 2
    assert sessions[0]["workspace_path"] == "workspace/a"


def test_sqlite_storage_keeps_unsafe_path_rejection(tmp_path):
    client = _client(tmp_path / "fusion.sqlite3", tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-persist"})

    response = client.post(
        "/chat/sessions/sess-persist/files",
        json={"name": "bad.csv", "path": "../bad.csv", "mime_type": "text/csv", "size_bytes": 1},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unsafe path"
    assert client.get("/chat/sessions/sess-persist/files").json()["files"] == []


def test_sqlite_archive_task_updates_only_active_projection_and_keeps_trace_history(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"
    client = _client(db_path, tmp_path)
    client.post("/chat/sessions", json={"session_id": "sess-persist", "workspace_path": "workspace/sess-persist"})

    from services.fusion_api.app.main_models import StoredPlanStep, StoredTrace
    from services.fusion_api.app.storage import SQLiteFusionStorage

    storage = SQLiteFusionStorage(str(db_path))
    storage.replace_plan_steps(
        "sess-persist",
        [
            StoredPlanStep(id="task-a", title="Task A", order_index=0),
            StoredPlanStep(id="task-b", title="Task B", order_index=1),
        ],
    )
    storage.add_trace(
        "sess-persist", StoredTrace(type="plan_step_completed", payload={"metadata": {"step_id": "task-a"}})
    )

    response = client.delete("/chat/sessions/sess-persist/tasks/task-a")

    assert response.status_code == 204
    assert [step["id"] for step in client.get("/chat/sessions/sess-persist/tasks").json()["tasks"]] == ["task-b"]
    assert client.get("/chat/sessions/sess-persist/traces").json()["traces"][0]["type"] == "plan_step_completed"
    with sqlite3.connect(db_path) as conn:
        archived_at = conn.execute(
            "SELECT archived_at FROM plan_steps WHERE session_id = ? AND id = ?",
            ("sess-persist", "task-a"),
        ).fetchone()[0]
    assert archived_at is not None


def test_fusion_api_recovers_persisted_session_when_runtime_shadow_session_was_lost(tmp_path):
    db_path = tmp_path / "fusion.sqlite3"

    class RestartedRuntimeClient:
        def __init__(self):
            self.create_calls = []
            self.stream_calls = 0

        def create_session(self, *, workspace_path=None, session_id=None):
            self.create_calls.append((session_id, workspace_path))
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None):
            self.stream_calls += 1
            if self.stream_calls == 1:
                yield AgentEvent(
                    type="error",
                    session_id=session_id,
                    content="HTTP Error 404: Not Found",
                    metadata={"error_code": "runtime_unavailable", "retryable": True},
                )
                return
            yield AgentEvent(type="final_answer", session_id=session_id, content="runtime recovered")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    runtime = RestartedRuntimeClient()
    client = TestClient(create_app(runtime_client_factory=lambda: runtime, storage_path=str(db_path)))
    client.post("/chat/sessions", json={"session_id": "sess-restart", "workspace_path": "workspace/sess-restart"})

    restarted = TestClient(create_app(runtime_client_factory=lambda: runtime, storage_path=str(db_path)))
    response = restarted.post("/chat/sessions/sess-restart/messages", json={"message": "continue"})

    assert response.status_code == 200
    assert "event: error" not in response.text
    assert "runtime recovered" in response.text
    assert runtime.create_calls == [
        ("sess-restart", "workspace/sess-restart"),
        ("sess-restart", "workspace/sess-restart"),
    ]
    traces = restarted.get("/chat/sessions/sess-restart/traces").json()["traces"]
    assert [trace["type"] for trace in traces] == ["trace", "final_answer", "done"]
    assert traces[0]["payload"]["metadata"]["phase"] == "runtime_session_recovered"
