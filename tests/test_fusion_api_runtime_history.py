from __future__ import annotations

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.fusion_api.app.main import create_app


class HistoryRuntimeClient:
    def __init__(self) -> None:
        self.histories: list[list[dict[str, str]] | None] = []

    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None, history=None):
        self.histories.append(history)
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


class LegacyRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id, "workspace_path": workspace_path}

    def stream_message(self, session_id, message, *, files=None):
        yield AgentEvent(type="final_answer", session_id=session_id, content=f"answer: {message}")
        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})


def test_sqlite_runtime_receives_persisted_conversation_and_current_prompt(tmp_path):
    runtime = HistoryRuntimeClient()
    client = TestClient(create_app(runtime_client_factory=lambda: runtime, storage_path=str(tmp_path / "fusion.sqlite3")))
    assert client.post("/chat/sessions", json={"session_id": "sess-history"}).status_code == 200

    assert client.post("/chat/sessions/sess-history/messages", json={"message": "first"}).status_code == 200
    assert client.post("/chat/sessions/sess-history/messages", json={"message": "second"}).status_code == 200

    assert runtime.histories == [
        [{"role": "user", "content": "first"}],
        [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "answer: first"},
            {"role": "user", "content": "second"},
        ],
    ]


def test_legacy_runtime_without_history_keyword_still_streams():
    client = TestClient(create_app(runtime_client_factory=LegacyRuntimeClient))
    assert client.post("/chat/sessions", json={"session_id": "sess-legacy"}).status_code == 200

    response = client.post("/chat/sessions/sess-legacy/messages", json={"message": "hello"})

    assert response.status_code == 200
    assert '"type": "final_answer"' in response.text
