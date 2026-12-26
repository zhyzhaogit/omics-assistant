import asyncio
import threading

import httpx

from omics_assistant.agent.runtime_client import AgentRuntimeClient, parse_sse_events


def test_parse_sse_events_parses_runtime_event_stream():
    raw = (
        "event: assistant_delta\n"
        'data: {"type":"assistant_delta","content":"hello","metadata":{}}\n\n'
        "event: done\n"
        'data: {"type":"done","content":null,"metadata":{"ok":true}}\n\n'
    )

    events = parse_sse_events(raw)

    assert [event.type for event in events] == ["assistant_delta", "done"]
    assert events[0].content == "hello"
    assert events[1].metadata["ok"] is True


def test_parse_sse_events_ignores_comments_and_blank_blocks():
    raw = ': keepalive\n\n\nevent: done\ndata: {"type":"done","metadata":{}}\n\n'

    events = parse_sse_events(raw)

    assert len(events) == 1
    assert events[0].type == "done"


def test_runtime_client_create_session_and_stream_with_fake_transport():
    calls = []

    def transport(method, url, json=None, stream=False):
        calls.append((method, url, json, stream))
        if url.endswith("/sessions"):
            return {"session_id": "sess-1", "workspace_path": "workspace/sess-1"}
        return (
            "event: final_answer\n"
            'data: {"type":"final_answer","session_id":"sess-1","content":"ok","metadata":{}}\n\n'
            "event: done\n"
            'data: {"type":"done","session_id":"sess-1","metadata":{"ok":true}}\n\n'
        )

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)

    session = client.create_session(workspace_path="workspace/sess-1")
    events = list(client.stream_message("sess-1", "hello", files=["workspace/input.csv"]))

    assert session["session_id"] == "sess-1"
    assert [event.type for event in events] == ["final_answer", "done"]
    assert calls == [
        ("POST", "http://runtime:8001/sessions", {"workspace_path": "workspace/sess-1"}, False),
        (
            "POST",
            "http://runtime:8001/sessions/sess-1/messages/stream",
            {"message": "hello", "files": ["workspace/input.csv"]},
            True,
        ),
    ]


def test_runtime_client_invalid_json_maps_to_protocol_error():
    def transport(method, url, json=None, stream=False):
        return "event: done\ndata: not-json\n\n"

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)

    events = list(client.stream_message("sess-1", "hello"))

    assert len(events) == 1
    assert events[0].type == "error"
    assert events[0].metadata["error_code"] == "protocol_error"


def test_runtime_client_includes_history_only_when_provided():
    calls = []

    def transport(method, url, json=None, stream=False):
        calls.append(json)
        return 'event: done\ndata: {"type":"done","metadata":{"ok":true}}\n\n'

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)
    history = [{"role": "user", "content": "earlier"}]

    list(client.stream_message("sess-1", "follow-up", history=history))

    assert calls == [{"message": "follow-up", "files": [], "history": history}]


def test_runtime_client_forwards_task_context_only_for_current_request():
    calls = []

    def transport(method, url, json=None, stream=False):
        calls.append(json)
        return 'event: done\ndata: {"type":"done","metadata":{"ok":true}}\n\n'

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)
    context = {"inputs": [{"name": "counts.csv", "sha256": "abc"}], "modality_hint": "bulk_rna_seq"}
    list(client.stream_message("sess-1", "analyze", task_context=context))
    list(client.stream_message("sess-1", "follow-up"))
    assert calls[0]["task_context"] == context
    assert "task_context" not in calls[1]


def test_runtime_client_network_error_maps_to_runtime_unavailable():
    def transport(method, url, json=None, stream=False):
        raise OSError("connection refused OPENAI_API_KEY=secret")

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)

    events = list(client.stream_message("sess-1", "hello"))

    assert len(events) == 1
    assert events[0].type == "error"
    assert events[0].metadata["error_code"] == "runtime_unavailable"
    assert "OPENAI_API_KEY" not in events[0].content
    assert "secret" not in events[0].content


def test_runtime_client_stream_message_yields_incremental_transport_chunks_before_stream_end():
    progress: list[str] = []

    def chunks():
        progress.append("first-chunk")
        yield 'event: assistant_delta\ndata: {"type":"assistant_delta","content":"hi","metadata":{}}\n\n'
        progress.append("second-chunk")
        yield 'event: done\ndata: {"type":"done","metadata":{"ok":true}}\n\n'

    def transport(method, url, json=None, stream=False):
        assert stream is True
        return chunks()

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)
    event_iter = client.stream_message("sess-1", "hello")

    first = next(event_iter)

    assert first.type == "assistant_delta"
    assert progress == ["first-chunk"]
    second = next(event_iter)
    assert second.type == "done"
    assert progress == ["first-chunk", "second-chunk"]


def _mock_stream_http(monkeypatch, respond):
    async_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: async_client(transport=httpx.MockTransport(respond), **kw))


def test_runtime_client_default_transport_uses_configured_stream_timeout(monkeypatch):
    captured = []

    def respond(request):
        captured.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, text='data: {"type":"done"}\n\n')

    _mock_stream_http(monkeypatch, respond)
    client = AgentRuntimeClient("http://runtime:8001", stream_timeout_seconds=7)

    events = list(client.stream_message("sess-1", "hello"))

    assert captured == [7]
    assert [event.type for event in events] == ["done"]


def test_local_cancellation_discards_partial_sse_block(monkeypatch):
    client = AgentRuntimeClient("http://runtime:8001")

    class InterruptedBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"type":"trace"}\n\ndata: {"type":\n'
            assert client.cancel_stream("s", "r")
            await asyncio.sleep(0)

    _mock_stream_http(monkeypatch, lambda request: httpx.Response(200, stream=InterruptedBody()))
    events = list(client.stream_message("s", "wait", run_id="r"))

    assert [event.type for event in events] == ["trace"]


def test_runtime_client_cancel_stream_closes_active_transport():
    class BlockingStream:
        def __init__(self):
            self.entered = threading.Event()
            self.cancelled = threading.Event()

        def __iter__(self):
            return self

        def __next__(self):
            self.entered.set()
            self.cancelled.wait(timeout=2)
            raise StopIteration

        def cancel(self):
            self.cancelled.set()

        def close(self):
            self.cancelled.set()

    stream = BlockingStream()
    client = AgentRuntimeClient("http://runtime:8001", transport=lambda *args, **kwargs: stream)
    worker = threading.Thread(target=lambda: list(client.stream_message("sess-cancel", "wait")))
    worker.start()
    assert stream.entered.wait(timeout=1)

    assert client.cancel_stream("sess-cancel") is True
    worker.join(timeout=1)

    assert not worker.is_alive()
    assert stream.cancelled.is_set()
    assert client.cancel_stream("sess-cancel") is False


def test_runtime_client_propagates_structured_cancel_ack_without_closing_accepted_only_stream():
    calls = []

    def transport(method, url, json=None, stream=False):
        calls.append((method, url, json, stream))
        if url.endswith("/cancel"):
            return {
                "session_id": "sess-1",
                "run_id": "run-1",
                "accepted": True,
                "terminated": False,
                "namespace_reset": False,
            }
        return 'event: done\ndata: {"type":"done","metadata":{"ok":true}}\n\n'

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)
    list(client.stream_message("sess-1", "hello", run_id="run-1"))
    assert client.cancel_run("sess-1", "run-1") == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    assert calls[0][2]["run_id"] == "run-1"
    assert calls[1][1].endswith("/sessions/sess-1/runs/run-1/cancel")


def test_runtime_cancel_targets_only_the_matching_session_and_run_after_termination():
    class Stream:
        cancelled = False

        def __iter__(self):
            yield 'data: {"type":"trace"}\n\n'

        def cancel(self):
            self.cancelled = True

    streams = []
    receipt = {"session_id": "s", "run_id": "r", "accepted": True, "terminated": False}

    def transport(method, url, *, json, stream):
        if not stream:
            return receipt
        streams.append(Stream())
        return streams[-1]

    client = AgentRuntimeClient("http://runtime:8001", transport=transport)
    readers = [
        client.stream_message("s", "first", run_id="r"),
        client.stream_message("s", "second", run_id="other"),
        client.stream_message("other", "third", run_id="r"),
        client.stream_message("r", "session without a run"),
    ]
    for reader in readers:
        assert next(reader).type == "trace"
    client.cancel_run("s", "r")
    assert not any(stream.cancelled for stream in streams)
    receipt["terminated"] = True
    client.cancel_run("s", "r")
    assert [stream.cancelled for stream in streams] == [True, False, False, False]
    for reader in readers:
        reader.close()
    assert not client.cancel_stream("s", "r")
