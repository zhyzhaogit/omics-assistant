from __future__ import annotations

import asyncio
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.fusion_api.app.main import create_app


def _parse_sse_frames(raw: str) -> list[dict]:
    frames: list[dict] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        frame: dict = {}
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("id:"):
                frame["id"] = int(line.removeprefix("id:").strip())
            elif line.startswith("event:"):
                frame["event"] = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_lines.append(line.removeprefix("data:").strip())
        if data_lines:
            frame["data"] = json.loads("\n".join(data_lines))
            frames.append(frame)
    return frames


def _wait_until(predicate, *, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Condition was not met before timeout")


async def _wait_until_async(predicate, *, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Condition was not met before timeout")


class _LiveAsgiSseStream:
    """Drives a FastAPI/Starlette ASGI SSE route with true chunk-by-chunk streaming and disconnect."""

    def __init__(
        self,
        app,
        method: str,
        path: str,
        *,
        query_string: str = "",
        headers: dict[str, str] | None = None,
        json_body: dict | None = None,
    ) -> None:
        self._app = app
        self._method = method
        self._path = path
        self._query_string = query_string
        self._headers = dict(headers or {})
        self._body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
        if json_body is not None:
            self._headers.setdefault("content-type", "application/json")
        self._incoming: asyncio.Queue[dict] = asyncio.Queue()
        self._outgoing: asyncio.Queue[dict | None] = asyncio.Queue()
        self._task: asyncio.Task | None = None
        self.status_code: int | None = None
        self.headers: dict[str, str] = {}

    async def start(self) -> None:
        await self._incoming.put({"type": "http.request", "body": self._body, "more_body": False})
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": self._method,
            "scheme": "http",
            "path": self._path,
            "raw_path": self._path.encode("utf-8"),
            "query_string": self._query_string.encode("utf-8"),
            "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in self._headers.items()],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }

        async def receive() -> dict:
            return await self._incoming.get()

        async def send(message: dict) -> None:
            await self._outgoing.put(message)

        async def run_asgi() -> None:
            try:
                await self._app(scope, receive, send)
            finally:
                await self._outgoing.put(None)

        self._task = asyncio.create_task(run_asgi())
        first = await asyncio.wait_for(self._outgoing.get(), timeout=3.0)
        assert first is not None and first["type"] == "http.response.start"
        self.status_code = first["status"]
        self.headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in first.get("headers", [])}

    async def next_frame(self, *, timeout: float = 3.0) -> dict | None:
        buffer = ""
        while True:
            msg = await asyncio.wait_for(self._outgoing.get(), timeout=timeout)
            if msg is None:
                return None
            if msg["type"] == "http.response.body":
                buffer += msg.get("body", b"").decode("utf-8")
                if "\n\n" in buffer:
                    frames = _parse_sse_frames(buffer)
                    if frames:
                        return frames[0]
                if not msg.get("more_body", False):
                    return None

    async def collect_remaining_frames(self, *, timeout: float = 3.0) -> list[dict]:
        chunks: list[str] = []
        while True:
            msg = await asyncio.wait_for(self._outgoing.get(), timeout=timeout)
            if msg is None:
                break
            if msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b"").decode("utf-8"))
                if not msg.get("more_body", False):
                    break
        if self._task is not None:
            await asyncio.wait_for(self._task, timeout=timeout)
        return _parse_sse_frames("".join(chunks))

    async def disconnect(self) -> None:
        await self._incoming.put({"type": "http.disconnect"})
        if self._task is not None:
            await asyncio.wait_for(self._task, timeout=3.0)


@pytest.mark.anyio
async def test_disconnect_keeps_background_run_alive_and_resumable_stream_catches_up_without_duplicates(tmp_path):
    first_emitted = threading.Event()
    second_gate = threading.Event()
    third_gate = threading.Event()
    cancel_calls: list[tuple[str, str]] = []

    class StagedRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def cancel_run(self, session_id, run_id):
            cancel_calls.append((session_id, run_id))
            return {"accepted": True, "terminated": True, "namespace_reset": True}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="part-1 ")
            first_emitted.set()
            second_gate.wait(timeout=3)
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="part-2 ")
            third_gate.wait(timeout=3)
            yield AgentEvent(type="final_answer", session_id=session_id, content="part-1 part-2 final")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=StagedRuntime,
        storage_path=str(tmp_path / "resume.sqlite3"),
        workspace_root=str(tmp_path),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        await client.post("/api/v1/sessions", json={"session_id": "sess-resume"})

    # 1. Start run via live ASGI POST /messages and send real http.disconnect after 2 SSE frames.
    initial_stream = _LiveAsgiSseStream(
        app,
        "POST",
        "/api/v1/sessions/sess-resume/messages",
        json_body={"message": "run analysis"},
    )
    await initial_stream.start()
    assert initial_stream.status_code == 200
    run_id = initial_stream.headers["x-run-id"]
    frame1 = await initial_stream.next_frame()
    frame2 = await initial_stream.next_frame()
    seen_initial = [frame1, frame2]
    await initial_stream.disconnect()

    assert first_emitted.wait(timeout=2)
    assert [f["id"] for f in seen_initial] == [1, 2]
    assert [f["event"] for f in seen_initial] == ["trace", "assistant_delta"]
    assert cancel_calls == []
    assert app.state.storage.get_run("sess-resume", run_id).status == "running"

    # 2. Allow part-2 to be persisted while NO client is connected (simulating session switch / reload gap).
    second_gate.set()
    await _wait_until_async(lambda: len(app.state.storage.list_events("sess-resume", run_id)) >= 3)
    assert app.state.storage.get_run("sess-resume", run_id).status == "running"

    # 3. Reconnect via live ASGI GET /runs/{run_id}/stream?after_sequence=2:
    #    must replay seq 3 ("part-2 ") AND seamlessly tail live events seq 4 ("final_answer") + seq 5 ("done").
    resume_stream = _LiveAsgiSseStream(
        app,
        "GET",
        f"/api/v1/sessions/sess-resume/runs/{run_id}/stream",
        query_string="after_sequence=2",
    )
    await resume_stream.start()
    assert resume_stream.status_code == 200
    assert resume_stream.headers["x-run-id"] == run_id

    frame3 = await resume_stream.next_frame()
    assert frame3["id"] == 3
    assert frame3["data"]["content"] == "part-2 "

    # Now release the final live events while the resumed stream is actively tailing.
    third_gate.set()
    tail_frames = await resume_stream.collect_remaining_frames()

    combined = seen_initial + [frame3, *tail_frames]
    assert [f["id"] for f in combined] == [1, 2, 3, 4, 5]
    assert [f["event"] for f in combined] == [
        "trace",
        "assistant_delta",
        "assistant_delta",
        "final_answer",
        "done",
    ]
    assert combined[3]["data"]["content"] == "part-1 part-2 final"
    assert combined[4]["data"]["metadata"]["ok"] is True
    assert cancel_calls == []
    assert app.state.storage.get_run("sess-resume", run_id).status == "completed"


def test_stream_endpoint_supports_last_event_id_header_and_completed_run_replay(tmp_path):
    class SimpleRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="hello ")
            yield AgentEvent(type="final_answer", session_id=session_id, content="hello world")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=SimpleRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-header"})
    post_resp = client.post("/api/v1/sessions/sess-header/messages", json={"message": "greet"})
    assert post_resp.status_code == 200
    run_id = post_resp.headers["x-run-id"]
    post_frames = _parse_sse_frames(post_resp.text)
    assert [f["id"] for f in post_frames] == [1, 2, 3, 4]

    # Resume using Last-Event-ID only
    header_resp = client.get(
        f"/api/v1/sessions/sess-header/runs/{run_id}/stream",
        headers={"Last-Event-ID": "2"},
    )
    assert header_resp.status_code == 200
    header_frames = _parse_sse_frames(header_resp.text)
    assert [f["id"] for f in header_frames] == [3, 4]
    assert header_frames == post_frames[2:]

    # When both query param and Last-Event-ID are provided, max() is used
    both_resp = client.get(
        f"/api/v1/sessions/sess-header/runs/{run_id}/stream?after_sequence=1",
        headers={"Last-Event-ID": "3"},
    )
    assert both_resp.status_code == 200
    assert [f["id"] for f in _parse_sse_frames(both_resp.text)] == [4]

    # Cursor at or past latest returns empty stream cleanly
    caught_up = client.get(f"/api/v1/sessions/sess-header/runs/{run_id}/stream?after_sequence=4")
    assert caught_up.status_code == 200
    assert _parse_sse_frames(caught_up.text) == []

    # Invalid cursor validation & 404 checks
    assert client.get(f"/api/v1/sessions/sess-header/runs/{run_id}/stream?after_sequence=-1").status_code == 400
    assert (
        client.get(
            f"/api/v1/sessions/sess-header/runs/{run_id}/stream",
            headers={"Last-Event-ID": "not-a-number"},
        ).status_code
        == 400
    )
    assert client.get("/api/v1/sessions/sess-header/runs/missing-run/stream").status_code == 404
    assert client.get(f"/api/v1/sessions/missing-session/runs/{run_id}/stream").status_code == 404


@pytest.mark.anyio
async def test_explicit_cancel_stops_detached_background_run_and_records_durable_stop_proof(tmp_path):
    started = threading.Event()
    stop_signal = threading.Event()
    cancel_calls: list[tuple[str, str]] = []

    class CancellableBackgroundRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def cancel_run(self, session_id, run_id):
            cancel_calls.append((session_id, run_id))
            stop_signal.set()
            return {"accepted": True, "terminated": True, "namespace_reset": True}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="running...")
            started.set()
            stop_signal.wait(timeout=5)
            yield AgentEvent(type="final_answer", session_id=session_id, content="should not complete")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(
        runtime_client_factory=CancellableBackgroundRuntime,
        storage_path=str(tmp_path / "cancel_bg.sqlite3"),
        workspace_root=str(tmp_path),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        await client.post("/api/v1/sessions", json={"session_id": "sess-bg-cancel"})

        # Disconnect initial stream right after start via real ASGI http.disconnect
        initial_stream = _LiveAsgiSseStream(
            app,
            "POST",
            "/api/v1/sessions/sess-bg-cancel/messages",
            json_body={"message": "long job"},
        )
        await initial_stream.start()
        assert initial_stream.status_code == 200
        run_id = initial_stream.headers["x-run-id"]
        assert await initial_stream.next_frame() is not None
        await initial_stream.disconnect()

        assert started.wait(timeout=2)
        assert app.state.storage.get_run("sess-bg-cancel", run_id).status == "running"

        # Explicit cancel kills background run and records Durable Stop Proof
        cancel_resp = await client.post(f"/api/v1/sessions/sess-bg-cancel/runs/{run_id}/cancel")
        assert cancel_resp.status_code == 202
        body = cancel_resp.json()
        assert body["accepted"] is True
        assert body["terminated"] is True
        assert body["namespace_reset"] is True
        assert body["run"]["status"] == "cancelled"
        assert cancel_calls and all(call == ("sess-bg-cancel", run_id) for call in cancel_calls)

        await _wait_until_async(lambda: not app.state.run_manager.is_active(run_id))

        # Resuming after explicit cancel replays Durable Stop Proof and terminal done(ok=false)
        stream_resp = await client.get(f"/api/v1/sessions/sess-bg-cancel/runs/{run_id}/stream?after_sequence=0")
        frames = _parse_sse_frames(stream_resp.text)
        cancelled_frames = [f for f in frames if f["event"] == "run_cancelled"]
        assert len(cancelled_frames) == 1
        assert cancelled_frames[0]["data"]["metadata"]["terminated"] is True
        assert cancelled_frames[0]["data"]["metadata"]["namespace_reset"] is True
        assert not any(f["event"] == "final_answer" for f in frames)
        assert frames[-1]["event"] == "done"
        assert frames[-1]["data"]["metadata"]["ok"] is False


@pytest.mark.parametrize("storage_kind", ["memory", "sqlite"])
def test_cross_session_concurrent_runs_succeed_while_same_session_concurrent_run_rejected(tmp_path, storage_kind):
    both_running = threading.Barrier(2, timeout=3)
    release_runs = threading.Event()
    active_sessions: list[str] = []
    lock = threading.Lock()

    class BarrierRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            with lock:
                active_sessions.append(session_id)
            both_running.wait()
            yield AgentEvent(type="assistant_delta", session_id=session_id, content=f"working:{session_id}")
            release_runs.wait(timeout=3)
            yield AgentEvent(type="final_answer", session_id=session_id, content=f"done:{session_id}")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    kwargs = {"runtime_client_factory": BarrierRuntime, "workspace_root": str(tmp_path)}
    if storage_kind == "sqlite":
        kwargs["storage_path"] = str(tmp_path / "concurrent.sqlite3")
    app = create_app(**kwargs)
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-a"})
    client.post("/api/v1/sessions", json={"session_id": "sess-b"})

    results: dict[str, int] = {}
    same_session_status: dict[str, int] = {}

    def run_session(session_id: str) -> None:
        resp = client.post(f"/api/v1/sessions/{session_id}/messages", json={"message": f"task for {session_id}"})
        results[session_id] = resp.status_code

    t_a = threading.Thread(target=run_session, args=("sess-a",))
    t_b = threading.Thread(target=run_session, args=("sess-b",))
    t_a.start()
    t_b.start()

    # Both sess-a and sess-b must enter stream_message concurrently
    _wait_until(lambda: len(active_sessions) == 2)
    assert set(active_sessions) == {"sess-a", "sess-b"}

    # Submitting a second concurrent run to sess-a MUST be rejected with 409 Conflict
    duplicate_resp = client.post("/api/v1/sessions/sess-a/messages", json={"message": "second task"})
    same_session_status["sess-a"] = duplicate_resp.status_code

    release_runs.set()
    t_a.join(timeout=3)
    t_b.join(timeout=3)

    assert same_session_status["sess-a"] == 409
    assert results == {"sess-a": 200, "sess-b": 200}
    assert app.state.storage.list_runs("sess-a")[0].status == "completed"
    assert app.state.storage.list_runs("sess-b")[0].status == "completed"


def test_replay_create_returns_authoritative_view_url_that_serves_200_html(tmp_path):
    class ReplayRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content="Replay verified")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=ReplayRuntime, workspace_root=str(tmp_path))
    client = TestClient(app)
    client.post("/api/v1/sessions", json={"session_id": "sess-replay-url"})
    client.post("/api/v1/sessions/sess-replay-url/messages", json={"message": "summarize"})

    create_resp = client.post("/api/v1/sessions/sess-replay-url/replay")
    assert create_resp.status_code == 201
    payload = create_resp.json()
    assert payload["view_url"] == f"/replay/{payload['id']}/view"

    view_resp = client.get(payload["view_url"])
    assert view_resp.status_code == 200
    assert "text/html" in view_resp.headers["content-type"]
    assert "Replay verified" in view_resp.text


@pytest.mark.anyio
async def test_multiple_concurrent_subscribers_receive_identical_ordered_stream(tmp_path):
    gate = threading.Event()

    class FanoutRuntime:
        def create_session(self, *, workspace_path=None, session_id=None):
            return {"session_id": session_id, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, **kwargs):
            yield AgentEvent(type="assistant_delta", session_id=session_id, content="alpha")
            gate.wait(timeout=2)
            yield AgentEvent(type="final_answer", session_id=session_id, content="omega")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=FanoutRuntime, workspace_root=str(tmp_path))
    storage = app.state.fusion_storage
    from services.fusion_api.app.main import ChatMessageRequest
    from services.fusion_api.app.main_models import ChatSession

    storage.save_session(ChatSession(id="sess-fanout"))
    storage.save_research_contract("sess-fanout", {"primary_question": "Test"})

    route = next(
        sub
        for r in app.routes
        for sub in (getattr(getattr(r, "original_router", None), "routes", None) or [r])
        if getattr(sub, "path", None) == "/api/v1/sessions/{session_id}/messages"
    )
    response = await route.endpoint("sess-fanout", ChatMessageRequest(message="fanout"))
    run_id = response.headers["X-Run-Id"]

    sub1_frames: list[str] = []
    sub2_frames: list[str] = []

    async def collect_primary() -> None:
        async for chunk in response.body_iterator:
            sub1_frames.append(chunk)

    async def collect_secondary() -> None:
        async for record in app.state.run_manager.subscribe(storage, "sess-fanout", run_id, after_sequence=0):
            sub2_frames.append(f"{record.sequence}:{record.type}")

    task1 = asyncio.create_task(collect_primary())
    task2 = asyncio.create_task(collect_secondary())
    await asyncio.sleep(0.05)
    gate.set()
    await asyncio.gather(task1, task2)

    parsed1 = _parse_sse_frames("".join(sub1_frames))
    assert [f"{f['id']}:{f['event']}" for f in parsed1] == sub2_frames
    assert sub2_frames == ["1:trace", "2:assistant_delta", "3:final_answer", "4:done"]
