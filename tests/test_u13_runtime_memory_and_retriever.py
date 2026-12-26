from __future__ import annotations

import io
import threading
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.runtime_client import AgentRuntimeClient
from services.agent_runtime.app import main as runtime_main


def test_runtime_delete_session_status_codes_and_active_run_protection():
    started = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def stream_message(self, message, *, files=None):
            started.set()
            release.wait(timeout=5)
            yield AgentEvent(type="done", metadata={"ok": True})

    app = runtime_main.create_app(adapter_factory=lambda **_kwargs: BlockingAdapter())
    client = TestClient(app)

    assert client.delete("/sessions/missing").status_code == 404

    assert client.post("/sessions", json={"session_id": "sess-1"}).status_code == 200
    resp = client.delete("/sessions/sess-1")
    assert resp.status_code == 204
    assert resp.content == b""
    assert client.delete("/sessions/sess-1").status_code == 404

    client.post("/sessions", json={"session_id": "sess-active"})
    result_holder: dict[str, int] = {}

    def _run_stream() -> None:
        with client.stream(
            "POST",
            "/sessions/sess-active/messages/stream",
            json={"message": "work", "run_id": "run-1"},
        ) as stream_resp:
            result_holder["status"] = stream_resp.status_code
            stream_resp.read()

    worker = threading.Thread(target=_run_stream)
    worker.start()
    assert started.wait(timeout=5)
    try:
        assert client.delete("/sessions/sess-active").status_code == 409
    finally:
        release.set()
        worker.join(timeout=5)

    assert result_holder["status"] == 200
    assert client.delete("/sessions/sess-active").status_code == 204


def test_runtime_lru_and_ttl_eviction_skip_active_runs(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(runtime_main.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("BIOMNI_RUNTIME_MAX_SESSIONS", "2")
    monkeypatch.setenv("BIOMNI_RUNTIME_SESSION_TTL_SECONDS", "50")

    class DoneAdapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(runtime_main.create_app(adapter_factory=lambda **_kwargs: DoneAdapter()))

    client.post("/sessions", json={"session_id": "s1"})
    clock[0] = 105.0
    client.post("/sessions", json={"session_id": "s2"})
    # Touch s1 so s2 becomes least recently used.
    clock[0] = 110.0
    client.post("/sessions", json={"session_id": "s1"})
    clock[0] = 115.0
    client.post("/sessions", json={"session_id": "s3"})

    assert client.delete("/sessions/s2").status_code == 404
    assert client.delete("/sessions/s1").status_code == 204
    assert client.delete("/sessions/s3").status_code == 204

    # TTL eviction on create_session and stream_message.
    clock[0] = 200.0
    client.post("/sessions", json={"session_id": "old-idle"})
    clock[0] = 230.0
    client.post("/sessions", json={"session_id": "fresh"})
    clock[0] = 260.0  # old-idle age=60 >= 50, fresh age=30 < 50
    stream_resp = client.post("/sessions/fresh/messages/stream", json={"message": "hi"})
    assert stream_resp.status_code == 200
    assert client.delete("/sessions/old-idle").status_code == 404
    assert client.delete("/sessions/fresh").status_code == 204

    # Active run is never evicted even when both MAX_SESSIONS=1 and TTL elapsed.
    started = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def stream_message(self, message, *, files=None):
            started.set()
            release.wait(timeout=5)
            yield AgentEvent(type="done", metadata={"ok": True})

    monkeypatch.setenv("BIOMNI_RUNTIME_MAX_SESSIONS", "1")
    monkeypatch.setenv("BIOMNI_RUNTIME_SESSION_TTL_SECONDS", "10")
    active_client = TestClient(runtime_main.create_app(adapter_factory=lambda **_kwargs: BlockingAdapter()))
    clock[0] = 500.0
    active_client.post("/sessions", json={"session_id": "active"})
    worker = threading.Thread(
        target=lambda: active_client.post("/sessions/active/messages/stream", json={"message": "go", "run_id": "r1"})
    )
    worker.start()
    assert started.wait(timeout=5)
    try:
        clock[0] = 600.0
        active_client.post("/sessions", json={"session_id": "newcomer"})
        assert active_client.delete("/sessions/active").status_code == 409
    finally:
        release.set()
        worker.join(timeout=5)
    assert active_client.delete("/sessions/active").status_code == 204


def test_runtime_client_delete_session_handles_204_404_and_errors():
    calls: list[tuple[str, str]] = []

    def ok_transport(method, url, *, json=None, stream=False):
        calls.append((method, url))
        return None

    client = AgentRuntimeClient("http://runtime:8001/", transport=ok_transport)
    assert client.delete_session("sess-1") is True
    assert calls == [("DELETE", "http://runtime:8001/sessions/sess-1")]

    def not_found_transport(method, url, *, json=None, stream=False):
        raise HTTPError(url, 404, "Not Found", hdrs=None, fp=None)

    assert AgentRuntimeClient("http://runtime:8001", transport=not_found_transport).delete_session("sess-1") is True

    def conflict_transport(method, url, *, json=None, stream=False):
        raise HTTPError(url, 409, "Conflict", hdrs=None, fp=None)

    assert AgentRuntimeClient("http://runtime:8001", transport=conflict_transport).delete_session("sess-1") is False

    def boom_transport(method, url, *, json=None, stream=False):
        raise RuntimeError("network down")

    assert AgentRuntimeClient("http://runtime:8001", transport=boom_transport).delete_session("sess-1") is False

    # Verify _default_transport accepts an empty 204 response body without JSONDecodeError.
    class _Empty204Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    with patch("omics_assistant.agent.runtime_client.urllib_request.urlopen", return_value=_Empty204Response(b"")):
        assert AgentRuntimeClient("http://runtime:8001").delete_session("sess-204") is True
