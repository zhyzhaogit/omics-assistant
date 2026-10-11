import threading

from biomni.agent.events import AgentEvent
from fastapi.testclient import TestClient
from services.biomni_runtime.app.main import create_app


def test_health_does_not_initialize_adapter():
    called = []

    def factory(*, session_id, run_id=None):
        called.append((session_id, run_id))
        raise AssertionError("adapter factory should not be called by health")

    client = TestClient(create_app(adapter_factory=factory))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "biomni-runtime"}
    assert called == []


def test_create_session_returns_session_id():
    client = TestClient(create_app())

    response = client.post("/sessions", json={"workspace_path": "workspace/sess-1"})

    assert response.status_code == 200
    body = response.json()
    assert body["session_id"]
    assert body["workspace_path"] == "workspace/sess-1"


def test_stream_message_emits_sse_events_from_adapter():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            assert message == "hello"
            assert files == ["workspace/input.csv"]
            yield AgentEvent(type="assistant_delta", session_id="sess-1", content="working")
            yield AgentEvent(type="final_answer", session_id="sess-1", content="done")
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": True})

    def factory(*, session_id, run_id=None):
        assert session_id == "sess-1"
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "hello", "files": ["workspace/input.csv"]},
    )

    assert response.status_code == 200
    text = response.text
    assert "event: assistant_delta" in text
    assert '"content": "working"' in text
    assert "event: final_answer" in text
    assert "event: done" in text


def test_stream_message_unknown_session_returns_404():
    client = TestClient(create_app())

    response = client.post("/sessions/missing/messages/stream", json={"message": "hello"})

    assert response.status_code == 404
    assert response.json()["detail"] == "Session not found"


def test_stream_message_passes_history_to_current_adapter():
    class HistoryAdapter:
        def __init__(self):
            self.histories = []

        def stream_message(self, message, *, files=None, history=None):
            self.histories.append(history)
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": True})

    adapter = HistoryAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "follow-up", "history": [{"role": "user", "content": "earlier"}]},
    )

    assert response.status_code == 200
    assert adapter.histories == [[{"role": "user", "content": "earlier"}]]


def test_stream_message_passes_task_context_to_current_adapter():
    class ContextAdapter:
        def __init__(self):
            self.contexts = []

        def stream_message(self, message, *, files=None, history=None, task_context=None):
            self.contexts.append(task_context)
            yield AgentEvent(type="done", metadata={"ok": True})

    adapter = ContextAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-1"})
    context = {"comparison_hint": "treated_vs_control", "validation_status": "needs_confirmation"}
    response = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "analyze", "task_context": context},
    )
    assert response.status_code == 200
    assert adapter.contexts == [context]


def test_stream_message_adapter_exception_becomes_sanitized_error_sse_event():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            raise RuntimeError("boom OPENAI_API_KEY=secret-value")
            yield  # pragma: no cover

    def factory(*, session_id, run_id=None):
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "runtime_error" in response.text
    assert "OPENAI_API_KEY" not in response.text
    assert "secret-value" not in response.text
    assert "event: done" in response.text


def test_stream_message_does_not_duplicate_failed_done_from_adapter():
    class FakeAdapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(
                type="error",
                session_id="sess-1",
                content="failed",
                metadata={"error_code": "runtime_error", "retryable": False},
            )
            yield AgentEvent(type="done", session_id="sess-1", metadata={"ok": False})

    def factory(*, session_id, run_id=None):
        return FakeAdapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})

    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})

    assert response.status_code == 200
    assert response.text.count("event: error") == 1
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text


def test_stream_message_preserves_caller_run_id_and_binds_reused_adapter():
    class FakeAdapter:
        def __init__(self):
            self.bound = []

        def bind_run(self, run_id):
            self.bound.append(run_id)

        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="done", metadata={"ok": True})

    adapter = FakeAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-1"})
    response = client.post("/sessions/sess-1/messages/stream", json={"message": "hello", "run_id": "fusion-run-1"})
    assert response.status_code == 200
    assert adapter.bound == ["fusion-run-1"]
    assert '"run_id": "fusion-run-1"' in response.text


def test_cancel_run_rejects_unknown_or_inactive_run():
    class FakeAdapter:
        def cancel_run(self, run_id):
            return {"accepted": True, "terminated": False, "namespace_reset": False}

        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="done", metadata={"ok": True})

    adapter = FakeAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-1"})
    client.post("/sessions/sess-1/messages/stream", json={"message": "hello"})
    assert client.post("/sessions/sess-1/runs/missing/cancel").json() == {
        "session_id": "sess-1",
        "run_id": "missing",
        "accepted": False,
        "terminated": False,
        "namespace_reset": False,
    }


def test_runtime_session_remains_occupied_until_stream_generator_finishes():
    entered = threading.Event()
    release = threading.Event()

    class BlockingAdapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, run_id):
            return {"accepted": True, "terminated": False, "namespace_reset": False}

        def stream_message(self, message, *, files=None):
            entered.set()
            release.wait(timeout=2)
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: BlockingAdapter()))
    client.post("/sessions", json={"session_id": "sess-1"})
    first = {}
    worker = threading.Thread(target=lambda: first.setdefault("response", client.post(
        "/sessions/sess-1/messages/stream", json={"message": "first", "run_id": "run-1"}
    )))
    worker.start()
    assert entered.wait(timeout=1)
    assert client.post("/sessions/sess-1/runs/run-1/cancel").json() == {
        "session_id": "sess-1",
        "run_id": "run-1",
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    conflict = client.post(
        "/sessions/sess-1/messages/stream", json={"message": "second", "run_id": "run-2"}
    )
    assert conflict.status_code == 409
    release.set()
    worker.join(timeout=1)
    assert not worker.is_alive()
    follow_up = client.post(
        "/sessions/sess-1/messages/stream", json={"message": "second", "run_id": "run-2"}
    )
    assert follow_up.status_code == 200


def test_cancel_during_adapter_factory_is_latched_and_prevents_stream_execution():
    factory_entered = threading.Event()
    release_factory = threading.Event()
    stream_called = threading.Event()

    class Adapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, run_id):
            return {"accepted": True, "terminated": False, "namespace_reset": False}

        def stream_message(self, message, *, files=None):
            stream_called.set()
            yield AgentEvent(type="final_answer", content="must-not-run")
            yield AgentEvent(type="done", metadata={"ok": True})

    def factory(**_kwargs):
        factory_entered.set()
        release_factory.wait(timeout=2)
        return Adapter()

    client = TestClient(create_app(adapter_factory=factory))
    client.post("/sessions", json={"session_id": "sess-1"})
    result = {}
    worker = threading.Thread(target=lambda: result.setdefault(
        "response",
        client.post("/sessions/sess-1/messages/stream", json={"message": "hello", "run_id": "run-1"}),
    ))
    worker.start()
    assert factory_entered.wait(timeout=1)
    first_ack = client.post("/sessions/sess-1/runs/run-1/cancel").json()
    assert first_ack == {
        "session_id": "sess-1",
        "run_id": "run-1",
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    release_factory.set()
    worker.join(timeout=2)
    assert not worker.is_alive()
    assert not stream_called.is_set()
    assert "must-not-run" not in result["response"].text
    final_ack = client.post("/sessions/sess-1/runs/run-1/cancel").json()
    assert final_ack == {
        "session_id": "sess-1",
        "run_id": "run-1",
        "accepted": True,
        "terminated": True,
        "namespace_reset": False,
    }


def test_recreating_session_does_not_replace_active_run_reservation():
    entered = threading.Event()
    release = threading.Event()
    cancelled = []

    class BlockingAdapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, run_id):
            cancelled.append(run_id)
            return {"accepted": True, "terminated": False, "namespace_reset": False}

        def stream_message(self, message, *, files=None):
            entered.set()
            release.wait(timeout=2)
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: BlockingAdapter()))
    assert client.post(
        "/sessions",
        json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"},
    ).status_code == 200
    first = {}
    worker = threading.Thread(target=lambda: first.setdefault(
        "response",
        client.post("/sessions/sess-1/messages/stream", json={"message": "first", "run_id": "run-1"}),
    ))
    worker.start()
    assert entered.wait(timeout=1)

    recreated = client.post("/sessions", json={"session_id": "sess-1"})
    assert recreated.status_code == 200
    assert recreated.json()["workspace_path"] == "workspace/sess-1"
    conflict = client.post(
        "/sessions/sess-1/messages/stream",
        json={"message": "second", "run_id": "run-2"},
    )
    assert conflict.status_code == 409
    cancel_ack = client.post("/sessions/sess-1/runs/run-1/cancel").json()
    assert cancel_ack["accepted"] is True
    assert cancel_ack["terminated"] is False
    assert cancelled == ["run-1"]
    release.set()
    worker.join(timeout=2)
    assert not worker.is_alive()

    workspace_conflict = client.post(
        "/sessions",
        json={"session_id": "sess-1", "workspace_path": "workspace/other"},
    )
    assert workspace_conflict.status_code == 409


def test_readiness_window_cancel_preserves_namespace_reset_in_final_runtime_ack(tmp_path, monkeypatch):
    import json as json_module
    import multiprocessing
    from urllib.parse import urlsplit

    from biomni.agent.executor_client import ExecutorClient
    from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
    from services.executor.app import sessions as executor_sessions
    from services.executor.app.main import create_app as create_executor_app

    worker_entered = multiprocessing.Event()
    release_worker = multiprocessing.Event()
    original_worker = executor_sessions._worker

    def delayed_worker(connection):
        worker_entered.set()
        release_worker.wait(timeout=3)
        original_worker(connection)

    monkeypatch.setattr(executor_sessions, "_worker", delayed_worker)
    workspace = tmp_path / "full-chain-cancel"
    workspace.mkdir()
    executor_http = TestClient(create_executor_app(workspace_root=str(tmp_path)))
    streamed_executor_events = []

    def executor_transport(method, url, *, json=None):
        response = executor_http.request(method, urlsplit(url).path, json=json)
        response.raise_for_status()
        return response.json()

    def executor_stream_transport(method, url, *, json=None):
        response = executor_http.request(method, urlsplit(url).path, json=json)
        response.raise_for_status()
        events = []
        for block in response.text.replace("\r\n", "\n").split("\n\n"):
            data = [line.partition(":")[2].lstrip() for line in block.splitlines() if line.startswith("data:")]
            if data:
                events.append(json_module.loads("\n".join(data)))
        streamed_executor_events.extend(events)
        return iter(events)

    executor = ExecutorClient(
        "http://executor",
        transport=executor_transport,
        stream_transport=executor_stream_transport,
    )

    class ExecuteA1:
        def go_stream(self, prompt):
            yield {"output": "<execute>from pathlib import Path; Path('must-not-exist').write_text('ran')</execute>"}
            yield {"output": "<solution>must not continue</solution>"}

    adapters = []

    def adapter_factory(*, session_id, run_id=None, workspace_path=None):
        adapter = BiomniRuntimeAdapter(
            a1_factory=ExecuteA1,
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            executor_client=executor,
        )
        adapters.append(adapter)
        return adapter

    runtime_http = TestClient(create_app(adapter_factory=adapter_factory))
    runtime_http.post(
        "/sessions",
        json={"session_id": "sess-readiness", "workspace_path": str(workspace)},
    )
    result = {}
    thread = threading.Thread(target=lambda: result.setdefault(
        "response",
        runtime_http.post(
            "/sessions/sess-readiness/messages/stream",
            json={"message": "execute", "run_id": "run-readiness"},
        ),
    ))
    thread.start()
    assert worker_entered.wait(timeout=2)

    pending = runtime_http.post("/sessions/sess-readiness/runs/run-readiness/cancel").json()
    assert pending == {
        "session_id": "sess-readiness",
        "run_id": "run-readiness",
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    release_worker.set()
    thread.join(timeout=4)
    assert not thread.is_alive()
    assert not (workspace / "must-not-exist").exists()
    assert "must not continue" not in result["response"].text
    assert '"ok": false' in result["response"].text
    assert streamed_executor_events
    completion = next(event for event in streamed_executor_events if event["type"] == "execution_completed")
    assert completion["metadata"]["namespace_reset"] is True
    assert adapters[0].cancellation_outcome("run-readiness")["namespace_reset"] is True

    final = runtime_http.post("/sessions/sess-readiness/runs/run-readiness/cancel").json()
    assert final == {
        "session_id": "sess-readiness",
        "run_id": "run-readiness",
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }


def test_missing_runtime_session_cancellation_still_reaches_exact_executor_run(monkeypatch):
    calls = []
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor-test")

    class Executor:
        def __init__(self, url):
            assert url == "http://executor-test"

        def cancel_run(self, run_id):
            calls.append(run_id)
            return {"accepted": True, "terminated": True, "namespace_reset": True}

    monkeypatch.setattr("services.biomni_runtime.app.main.ExecutorClient", Executor)
    client = TestClient(create_app(adapter_factory=lambda **kwargs: (_ for _ in ()).throw(AssertionError("No replay"))))
    response = client.post("/sessions/lost-session/runs/persisted-run/cancel")
    assert response.status_code == 200
    assert response.json() == {"session_id": "lost-session", "run_id": "persisted-run", "accepted": True, "terminated": True, "namespace_reset": True}
    assert calls == ["persisted-run"]
    assert client.post("/sessions/lost-session/messages/stream", json={"message": "not recreated"}).status_code == 404


def test_missing_runtime_session_never_invents_executor_termination(monkeypatch):
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor-test")

    class Executor:
        def __init__(self, url):
            pass

        def cancel_run(self, run_id):
            raise OSError("Executor unavailable")

    monkeypatch.setattr("services.biomni_runtime.app.main.ExecutorClient", Executor)
    response = TestClient(create_app()).post("/sessions/lost-session/runs/persisted-run/cancel")
    assert response.status_code == 200
    assert response.json()["terminated"] is False
    assert response.json()["accepted"] is False
