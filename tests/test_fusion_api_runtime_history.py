from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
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


def test_sqlite_runtime_receives_completed_conversation_separate_from_current_prompt(tmp_path):
    runtime = HistoryRuntimeClient()
    client = TestClient(
        create_app(runtime_client_factory=lambda: runtime, storage_path=str(tmp_path / "fusion.sqlite3"))
    )
    assert client.post("/api/v1/sessions", json={"session_id": "sess-history"}).status_code == 200

    assert client.post("/api/v1/sessions/sess-history/messages", json={"message": "first"}).status_code == 200
    assert client.post("/api/v1/sessions/sess-history/messages", json={"message": "second"}).status_code == 200

    assert runtime.histories == [
        [],
        [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "answer: first"},
        ],
    ]


def test_legacy_runtime_without_history_keyword_still_streams():
    client = TestClient(create_app(runtime_client_factory=LegacyRuntimeClient))
    assert client.post("/api/v1/sessions", json={"session_id": "sess-legacy"}).status_code == 200

    response = client.post("/api/v1/sessions/sess-legacy/messages", json={"message": "hello"})

    assert response.status_code == 200
    assert '"type": "final_answer"' in response.text


@pytest.mark.parametrize("failure", ["protocol_error", "failed_done", "exception"])
def test_failed_stream_drafts_are_kept_as_events_not_conversation_history(tmp_path, failure):
    workspace = tmp_path / "failed-draft"
    partial_result = workspace / "results" / "partial.csv"

    class FailingRuntime(HistoryRuntimeClient):
        def cancel_run(self, session_id, run_id):
            return {"accepted": True, "terminated": True, "namespace_reset": False}

        def stream_message(self, session_id, message, *, files=None, history=None):
            self.histories.append(history)
            if message == "first":
                partial_result.parent.mkdir(parents=True, exist_ok=True)
                partial_result.write_text("id,value\none,2\n")
                yield AgentEvent(type="assistant_delta", session_id=session_id, content="uncommitted report draft")
                if failure == "exception":
                    raise RuntimeError("Stream interrupted")
                if failure == "protocol_error":
                    yield AgentEvent(
                        type="error",
                        session_id=session_id,
                        content="Invalid action protocol",
                        metadata={"error_code": "agent_response_protocol_error"},
                    )
                yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})
                return
            yield AgentEvent(type="final_answer", session_id=session_id, content="continued")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    runtime = FailingRuntime()
    app = create_app(
        runtime_client_factory=lambda: runtime,
        storage_path=str(tmp_path / "fusion.sqlite3"),
        workspace_root=str(tmp_path),
    )
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "failed-draft", "workspace_path": "failed-draft"})

    failed = client.post("/api/v1/sessions/failed-draft/messages", json={"message": "first"})
    projection = client.get("/api/v1/sessions/failed-draft/projection").json()

    assert failed.status_code == 200
    # A broken transport is cancelled only after its matching termination receipt.
    assert projection["runs"][0]["status"] == ("cancelled" if failure == "exception" else "failed")
    assert [(m["role"], m["content"]) for m in projection["messages"]] == [("user", "first")]
    run_id = projection["runs"][0]["id"]
    events = client.get("/api/v1/sessions/failed-draft/events", params={"run_id": run_id}).json()["events"]
    assert any(e["type"] == "assistant_delta" for e in events)
    artifacts = projection["artifacts"]
    assert len(artifacts) == 1
    assert artifacts[0]["path"].startswith(f".artifacts/{run_id}/")
    assert artifacts[0]["path"].endswith("/results/partial.csv")
    assert (workspace / artifacts[0]["path"]).read_bytes() == partial_result.read_bytes()

    continued = client.post("/api/v1/sessions/failed-draft/messages", json={"message": "second"})

    assert continued.status_code == 200
    assert runtime.histories[-1] == [{"role": "user", "content": "first"}]


def test_failed_execution_can_persist_a_genuine_committed_explanation(tmp_path):
    class ExplainingRuntime(HistoryRuntimeClient):
        def cancel_run(self, session_id, run_id):
            return {"accepted": True, "terminated": True, "namespace_reset": False}

        def stream_message(self, session_id, message, *, files=None, history=None):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="discarded draft")
            yield AgentEvent(type="error", session_id=session_id, content="execution failed")
            yield AgentEvent(type="final_answer", session_id=session_id, content="The execution failed; no results.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})

    client = TestClient(
        create_app(runtime_client_factory=ExplainingRuntime, storage_path=str(tmp_path / "fusion.sqlite3"))
    )
    client.post("/api/v1/sessions", json={"session_id": "explained-failure"})

    client.post("/api/v1/sessions/explained-failure/messages", json={"message": "analyze"})
    messages = client.get("/api/v1/sessions/explained-failure/projection").json()["messages"]

    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "analyze"),
        ("assistant", "The execution failed; no results."),
    ]
