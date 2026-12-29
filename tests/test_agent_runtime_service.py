import threading
from unittest.mock import Mock

import anyio
import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from services.agent_runtime.app.main import CreateSessionRequest, StreamMessageRequest, create_app


def test_health_does_not_initialize_adapter():
    called = []

    def factory(*, session_id, run_id=None):
        called.append((session_id, run_id))
        raise AssertionError("adapter factory should not be called by health")

    client = TestClient(create_app(adapter_factory=factory))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "omics-assistant-runtime"}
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
    worker = threading.Thread(
        target=lambda: first.setdefault(
            "response", client.post("/sessions/sess-1/messages/stream", json={"message": "first", "run_id": "run-1"})
        )
    )
    worker.start()
    assert entered.wait(timeout=1)
    assert client.post("/sessions/sess-1/runs/run-1/cancel").json() == {
        "session_id": "sess-1",
        "run_id": "run-1",
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    conflict = client.post("/sessions/sess-1/messages/stream", json={"message": "second", "run_id": "run-2"})
    assert conflict.status_code == 409
    release.set()
    worker.join(timeout=1)
    assert not worker.is_alive()
    follow_up = client.post("/sessions/sess-1/messages/stream", json={"message": "second", "run_id": "run-2"})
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
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post("/sessions/sess-1/messages/stream", json={"message": "hello", "run_id": "run-1"}),
        )
    )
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


def test_unconfirmed_executor_cancel_survives_runtime_loop_and_retries_exact_target():
    entered = threading.Event()
    release = threading.Event()

    class InterruptedExecutorAdapter:
        def __init__(self):
            self.cancel_calls = []
            self.last_ack = {"accepted": False, "terminated": False, "namespace_reset": False}

        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, run_id):
            self.cancel_calls.append(run_id)
            terminated = len(self.cancel_calls) >= 3
            self.last_ack = {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }
            return self.last_ack

        def cancellation_outcome(self, run_id):
            assert run_id == self.run_id
            return self.last_ack

        def stream_message(self, message, *, files=None):
            entered.set()
            yield AgentEvent(type="execution_started", metadata={"profile_id": "python-general"})
            release.wait(timeout=2)

    adapter = InterruptedExecutorAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-unconfirmed"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post(
                "/sessions/sess-unconfirmed/messages/stream",
                json={"message": "run", "run_id": "run-unconfirmed"},
            ),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)

    first = client.post("/sessions/sess-unconfirmed/runs/run-unconfirmed/cancel").json()
    assert first["accepted"] is True
    assert first["terminated"] is False
    release.set()
    worker.join(timeout=2)
    assert not worker.is_alive()

    retry = client.post("/sessions/sess-unconfirmed/runs/run-unconfirmed/cancel").json()
    assert retry["accepted"] is True
    assert retry["terminated"] is False
    blocked = client.post(
        "/sessions/sess-unconfirmed/messages/stream",
        json={"message": "must stay blocked", "run_id": "run-next"},
    )
    assert blocked.status_code == 409

    proved = client.post("/sessions/sess-unconfirmed/runs/run-unconfirmed/cancel").json()
    assert proved == {
        "session_id": "sess-unconfirmed",
        "run_id": "run-unconfirmed",
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }
    assert adapter.cancel_calls == ["run-unconfirmed", "run-unconfirmed", "run-unconfirmed"]
    assert client.post("/sessions/sess-unconfirmed/runs/run-unconfirmed/cancel").json() == proved


def test_cancelled_adapter_exception_before_first_event_keeps_exact_target_reserved():
    entered = threading.Event()
    release = threading.Event()

    class HiddenExecutionAdapter:
        def __init__(self):
            self.cancel_calls = 0
            self.last_ack = {"accepted": False, "terminated": False, "namespace_reset": False}

        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, run_id):
            assert run_id == self.run_id
            self.cancel_calls += 1
            terminated = self.cancel_calls >= 3
            self.last_ack = {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }
            return self.last_ack

        def cancellation_outcome(self, run_id):
            assert run_id == self.run_id
            return self.last_ack

        def stream_message(self, message, *, files=None):
            entered.set()
            release.wait(timeout=2)
            raise RuntimeError("stream disappeared before reporting executor activity")
            yield  # pragma: no cover

    adapter = HiddenExecutionAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-hidden"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post(
                "/sessions/sess-hidden/messages/stream",
                json={"message": "run", "run_id": "run-hidden"},
            ),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)
    assert client.post("/sessions/sess-hidden/runs/run-hidden/cancel").json()["terminated"] is False
    release.set()
    worker.join(timeout=2)
    assert not worker.is_alive()

    assert client.post("/sessions/sess-hidden/runs/run-hidden/cancel").json()["terminated"] is False
    assert (
        client.post(
            "/sessions/sess-hidden/messages/stream",
            json={"message": "blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )
    assert client.post("/sessions/sess-hidden/runs/run-hidden/cancel").json()["terminated"] is True


def test_adapter_stream_interruption_blocks_new_run_until_executor_cancel_is_proved():
    class InterruptedAdapter:
        def __init__(self):
            self.cancel_calls = 0

        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, *, files=None):
            yield AgentEvent(
                type="error",
                metadata={"error_code": "executor_stream_incomplete", "retryable": True},
            )
            yield AgentEvent(
                type="error",
                metadata={"error_code": "run_cancelled", "retryable": False},
            )
            yield AgentEvent(type="done", metadata={"ok": False})

        def cancellation_outcome(self, run_id):
            return {"accepted": True, "terminated": False, "namespace_reset": False}

        def cancel_run(self, run_id):
            self.cancel_calls += 1
            return {"accepted": True, "terminated": True, "namespace_reset": True}

    adapter = InterruptedAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-interrupted"})

    response = client.post(
        "/sessions/sess-interrupted/messages/stream",
        json={"message": "run", "run_id": "run-interrupted"},
    )
    assert response.status_code == 200
    assert "executor_stream_incomplete" in response.text
    assert (
        client.post(
            "/sessions/sess-interrupted/messages/stream",
            json={"message": "blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )

    proved = client.post("/sessions/sess-interrupted/runs/run-interrupted/cancel").json()
    assert proved["terminated"] is True
    assert proved["namespace_reset"] is True
    assert adapter.cancel_calls == 1


def test_executor_transport_exception_keeps_runtime_run_reserved_until_cancel_proof(tmp_path):
    from langchain_core.messages import AIMessage

    from services.agent_runtime.app.native_agent import NativeAgentAdapter
    from services.agent_runtime.app.native_agent.skills import SkillRegistry

    class ExecuteLLM:
        def __init__(self):
            self.calls = 0

        def bind_tools(self, _tools):
            return self

        def stream(self, _messages):
            self.calls += 1
            if self.calls == 1:
                yield AIMessage(
                    content="",
                    tool_calls=[{"name": "execute_code", "args": {"code": "print('started')"}, "id": "c1"}],
                )
            else:
                yield AIMessage(content="must not be accepted")

    class BrokenExecutor:
        def __init__(self):
            self.cancel_calls = []

        def stream_execute(self, *, language, profile_id=None, code, workspace_path, timeout_seconds, **_kwargs):
            yield {"type": "execution_started", "content": code, "metadata": {"profile_id": profile_id}}
            raise OSError("executor stream connection lost")

        def cancel_run(self, run_id, *, fence):
            assert fence is True
            self.cancel_calls.append(run_id)
            terminated = len(self.cancel_calls) >= 2
            return {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

    executor = BrokenExecutor()
    empty_skills = SkillRegistry(know_how_dir=str(tmp_path / "no_skills"))

    def adapter_factory(*, session_id, run_id=None, workspace_path=None):
        return NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            llm_factory=ExecuteLLM,
            skill_registry=empty_skills,
            executor_client=executor,
        )

    client = TestClient(create_app(adapter_factory=adapter_factory))
    client.post(
        "/sessions",
        json={"session_id": "sess-transport", "workspace_path": str(tmp_path)},
    )
    response = client.post(
        "/sessions/sess-transport/messages/stream",
        json={"message": "run", "run_id": "run-transport"},
    )

    assert "executor_stream_incomplete" in response.text
    assert "run_cancelled" in response.text
    assert "must not be accepted" not in response.text
    assert (
        client.post(
            "/sessions/sess-transport/messages/stream",
            json={"message": "blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )

    proved = client.post("/sessions/sess-transport/runs/run-transport/cancel").json()
    assert proved["terminated"] is True
    assert proved["namespace_reset"] is True
    assert executor.cancel_calls == ["run-transport", "run-transport"]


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
    assert (
        client.post(
            "/sessions",
            json={"session_id": "sess-1", "workspace_path": "workspace/sess-1"},
        ).status_code
        == 200
    )
    first = {}
    worker = threading.Thread(
        target=lambda: first.setdefault(
            "response",
            client.post("/sessions/sess-1/messages/stream", json={"message": "first", "run_id": "run-1"}),
        )
    )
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

    from langchain_core.messages import AIMessage

    from omics_assistant.agent.executor_client import ExecutorClient
    from services.agent_runtime.app.native_agent import NativeAgentAdapter
    from services.agent_runtime.app.native_agent.skills import SkillRegistry
    from services.executor.app import sessions as executor_sessions
    from services.executor.app.main import create_app as create_executor_app

    worker_entered = multiprocessing.Event()
    release_worker = multiprocessing.Event()
    original_worker = executor_sessions._worker

    def delayed_worker(connection, identity=None):
        worker_entered.set()
        release_worker.wait(timeout=3)
        original_worker(connection, identity)

    monkeypatch.setattr(executor_sessions, "_worker", delayed_worker)

    def pending_readiness_cancel(session):
        # Inject an unconfirmed initial acknowledgement. The executor now owns
        # the pre-ready handle and may otherwise terminate it immediately.
        session.cancel_event.set()
        return {"accepted": True, "terminated": False, "namespace_reset": False}

    monkeypatch.setattr(executor_sessions._Session, "request_cancel", pending_readiness_cancel)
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

    class ExecuteLLM:
        def __init__(self):
            self.calls = 0

        def bind_tools(self, _tools):
            return self

        def stream(self, _messages):
            self.calls += 1
            if self.calls == 1:
                yield AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "execute_code",
                            "args": {"code": "from pathlib import Path; Path('must-not-exist').write_text('ran')"},
                            "id": "c1",
                        }
                    ],
                )
            else:
                yield AIMessage(content="must not continue")

    adapters = []
    empty_skills = SkillRegistry(know_how_dir=str(tmp_path / "no_skills"))

    def adapter_factory(*, session_id, run_id=None, workspace_path=None):
        adapter = NativeAgentAdapter(
            session_id=session_id,
            run_id=run_id,
            workspace_path=workspace_path,
            llm_factory=ExecuteLLM,
            skill_registry=empty_skills,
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
    thread = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            runtime_http.post(
                "/sessions/sess-readiness/messages/stream",
                json={"message": "execute", "run_id": "run-readiness"},
            ),
        )
    )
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

    monkeypatch.setattr("services.agent_runtime.app.main.ExecutorClient", Executor)
    client = TestClient(create_app(adapter_factory=lambda **kwargs: (_ for _ in ()).throw(AssertionError("No replay"))))
    response = client.post("/sessions/lost-session/runs/persisted-run/cancel")
    assert response.status_code == 200
    assert response.json() == {
        "session_id": "lost-session",
        "run_id": "persisted-run",
        "accepted": True,
        "terminated": True,
        "namespace_reset": True,
    }
    assert calls == ["persisted-run"]
    assert client.post("/sessions/lost-session/messages/stream", json={"message": "not recreated"}).status_code == 404


def test_missing_runtime_session_never_invents_executor_termination(monkeypatch):
    monkeypatch.setenv("BIOMNI_EXECUTOR_URL", "http://executor-test")

    class Executor:
        def __init__(self, url):
            pass

        def cancel_run(self, run_id):
            raise OSError("Executor unavailable")

    monkeypatch.setattr("services.agent_runtime.app.main.ExecutorClient", Executor)
    response = TestClient(create_app()).post("/sessions/lost-session/runs/persisted-run/cancel")
    assert response.status_code == 200
    assert response.json()["terminated"] is False
    assert response.json()["accepted"] is False


def test_prior_completed_action_does_not_prove_current_action_cancelled():
    second_started = threading.Event()
    release = threading.Event()

    class MultiActionAdapter:
        def __init__(self):
            self.cancel_calls = 0

        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="execution_started", metadata={"action_id": "action-1"})
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "action-1",
                    "run_id": "run-actions",
                    "exit_code": 0,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": True,
                },
            )
            second_started.set()
            yield AgentEvent(type="execution_started", metadata={"action_id": "action-2"})
            release.wait(timeout=2)

        def cancel_run(self, run_id):
            assert run_id == self.run_id
            self.cancel_calls += 1
            terminated = self.cancel_calls >= 2
            return {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

        def cancellation_outcome(self, run_id):
            assert run_id == self.run_id
            return {
                "accepted": self.cancel_calls > 0,
                "terminated": False,
                "namespace_reset": False,
            }

    adapter = MultiActionAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-actions"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post(
                "/sessions/sess-actions/messages/stream",
                json={"message": "run", "run_id": "run-actions"},
            ),
        )
    )
    worker.start()
    assert second_started.wait(timeout=1)
    pending = client.post("/sessions/sess-actions/runs/run-actions/cancel").json()
    assert pending["terminated"] is False
    release.set()
    worker.join(timeout=2)
    assert not worker.is_alive()

    blocked = client.post(
        "/sessions/sess-actions/messages/stream",
        json={"message": "must remain blocked", "run_id": "run-next"},
    )
    assert blocked.status_code == 409
    proved = client.post("/sessions/sess-actions/runs/run-actions/cancel").json()
    assert proved["terminated"] is True
    assert adapter.cancel_calls == 2


def test_stream_disconnect_cancels_exact_run_and_retains_unconfirmed_identity():
    class DisconnectAdapter:
        def __init__(self):
            self.cancel_calls = 0

        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="execution_started", metadata={"action_id": "action-1"})
            yield AgentEvent(type="execution_stdout", content="still running")

        def cancel_run(self, run_id):
            assert run_id == self.run_id
            self.cancel_calls += 1
            terminated = self.cancel_calls >= 2
            return {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

        def cancellation_outcome(self, run_id):
            assert run_id == self.run_id
            return {
                "accepted": self.cancel_calls > 0,
                "terminated": False,
                "namespace_reset": False,
            }

    adapter = DisconnectAdapter()
    app = create_app(adapter_factory=lambda **_kwargs: adapter)
    create_session = next(route for route in app.routes if getattr(route, "path", None) == "/sessions")
    stream = next(
        route for route in app.routes if getattr(route, "path", None) == "/sessions/{session_id}/messages/stream"
    )
    create_session.endpoint(CreateSessionRequest(session_id="sess-disconnect"))
    response = stream.endpoint(
        "sess-disconnect",
        StreamMessageRequest(message="run", run_id="run-disconnect"),
    )

    async def consume_one_then_disconnect():
        chunk = await anext(response.body_iterator)
        assert "event: execution_started" in chunk
        await response.body_iterator.aclose()

    anyio.run(consume_one_then_disconnect)

    assert adapter.cancel_calls == 1
    client = TestClient(app)
    blocked = client.post(
        "/sessions/sess-disconnect/messages/stream",
        json={"message": "must remain blocked", "run_id": "run-next"},
    )
    assert blocked.status_code == 409
    proved = client.post("/sessions/sess-disconnect/runs/run-disconnect/cancel").json()
    assert proved["terminated"] is True
    assert proved["namespace_reset"] is True


@pytest.mark.parametrize("end_mode", ["done", "eof", "error"])
def test_unresolved_execution_at_adapter_end_is_cancelled_and_retained(end_mode):
    class UnterminatedAdapter:
        def __init__(self):
            self.cancel_calls = 0

        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, *, files=None):
            yield AgentEvent(
                type="execution_started",
                metadata={"action_id": "action-unresolved", "run_id": self.run_id},
            )
            if end_mode == "done":
                yield AgentEvent(type="done", metadata={"ok": True})
            if end_mode == "error":
                raise RuntimeError("adapter failed after execution started")

        def cancel_run(self, run_id):
            assert run_id == self.run_id
            self.cancel_calls += 1
            terminated = self.cancel_calls >= 2
            return {
                "accepted": True,
                "terminated": terminated,
                "namespace_reset": terminated,
            }

        def cancellation_outcome(self, run_id):
            assert run_id == self.run_id
            return {
                "accepted": self.cancel_calls > 0,
                "terminated": False,
                "namespace_reset": False,
            }

    adapter = UnterminatedAdapter()
    client = TestClient(create_app(adapter_factory=lambda **_kwargs: adapter))
    client.post("/sessions", json={"session_id": "sess-unresolved-end"})

    response = client.post(
        "/sessions/sess-unresolved-end/messages/stream",
        json={"message": "run", "run_id": "run-unresolved-end"},
    )

    assert adapter.cancel_calls == 1
    assert "executor_stream_incomplete" in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text
    assert (
        client.post(
            "/sessions/sess-unresolved-end/messages/stream",
            json={"message": "must remain blocked", "run_id": "run-next"},
        ).status_code
        == 409
    )

    proved = client.post("/sessions/sess-unresolved-end/runs/run-unresolved-end/cancel").json()
    assert proved["terminated"] is True
    assert proved["namespace_reset"] is True


def test_stream_commits_only_last_final_after_execution_terminal():
    class Adapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="assistant_delta", content="provisional tokens")
            yield AgentEvent(type="final_answer", content="premature report")
            yield AgentEvent(type="final_answer", content="premature report")
            yield AgentEvent(type="execution_started", metadata={"action_id": "action"})
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "action",
                    "run_id": "run",
                    "exit_code": 0,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": True,
                },
            )
            yield AgentEvent(type="final_answer", content="verified final report")
            yield AgentEvent(type="final_answer", content="verified final report")
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "terminal-final"})
    response = client.post("/sessions/terminal-final/messages/stream", json={"message": "analyze", "run_id": "run"})

    assert response.text.count("event: final_answer") == 1
    assert "premature report" not in response.text
    assert "verified final report" in response.text
    assert response.text.index("event: execution_completed") < response.text.index("event: final_answer")
    assert response.text.index("event: final_answer") < response.text.index("event: done")
    assert "event: assistant_delta" in response.text


@pytest.mark.parametrize("failure", ["tool_failed", "error", "stream_exception"])
def test_stream_discards_final_invalidated_by_later_failure(failure):
    class Adapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="final_answer", content="must not be committed")
            if failure == "stream_exception":
                raise RuntimeError("stream interrupted")
            if failure == "error":
                yield AgentEvent(type="error", content="explicit failure", metadata={"error_code": "test_failure"})
            else:
                yield AgentEvent(type="execution_started", metadata={"action_id": "action"})
                yield AgentEvent(
                    type="execution_completed",
                    metadata={
                        "action_id": "action",
                        "run_id": "run",
                        "exit_code": 1,
                        "timed_out": False,
                        "cancelled": False,
                        "ok": False,
                    },
                )
            yield AgentEvent(type="done", metadata={"ok": False})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "invalid-final"})
    response = client.post("/sessions/invalid-final/messages/stream", json={"message": "analyze", "run_id": "run"})

    assert "event: final_answer" not in response.text
    assert "must not be committed" not in response.text
    assert response.text.count("event: done") == 1
    assert '"ok": false' in response.text.split("event: done", 1)[1]


@pytest.mark.parametrize("exit_code", [0, 1])
@pytest.mark.parametrize("with_start", [False, True])
def test_final_before_terminal_receipt_is_not_committed(exit_code, with_start):
    class Adapter:
        def stream_message(self, message, *, files=None):
            if with_start:
                yield AgentEvent(type="execution_started", metadata={"action_id": "action"})
            yield AgentEvent(type="final_answer", content="unconfirmed result")
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "action",
                    "run_id": "run",
                    "exit_code": exit_code,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": exit_code == 0,
                },
            )
            yield AgentEvent(type="done", metadata={"ok": exit_code == 0})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "receipt-first"})
    response = client.post("/sessions/receipt-first/messages/stream", json={"message": "analyze", "run_id": "run"})
    assert "event: final_answer" not in response.text
    assert "unconfirmed result" not in response.text


def test_final_failure_explanation_after_receipt_is_preserved():
    class Adapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="execution_started", metadata={"action_id": "action"})
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "action",
                    "run_id": "run",
                    "exit_code": 1,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": False,
                },
            )
            yield AgentEvent(type="final_answer", content="Analysis could not run; no results were produced.")
            yield AgentEvent(type="done", metadata={"ok": False})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "explanation"})
    response = client.post("/sessions/explanation/messages/stream", json={"message": "analyze", "run_id": "run"})
    assert response.text.count("event: final_answer") == 1
    assert "no results were produced" in response.text
    assert response.text.index("event: execution_completed") < response.text.index("event: final_answer")
    assert '"ok": false' in response.text.split("event: done", 1)[1]


def test_done_event_carries_execution_self_heal_and_usage_telemetry():
    import json

    class Adapter:
        def stream_message(self, message, *, files=None):
            yield AgentEvent(type="execution_started", metadata={"action_id": "a1"})
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "a1",
                    "run_id": "run",
                    "exit_code": 1,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": False,
                },
            )
            yield AgentEvent(type="execution_started", metadata={"action_id": "a2"})
            yield AgentEvent(
                type="execution_completed",
                metadata={
                    "action_id": "a2",
                    "run_id": "run",
                    "exit_code": 0,
                    "timed_out": False,
                    "cancelled": False,
                    "ok": True,
                },
            )
            yield AgentEvent(type="final_answer", content="Recovered and completed.")
            yield AgentEvent(
                type="done",
                metadata={
                    "ok": True,
                    "usage": {"generate_calls": 2, "input_tokens": 120, "output_tokens": 45, "total_tokens": 165},
                },
            )

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "telemetry"})
    response = client.post("/sessions/telemetry/messages/stream", json={"message": "analyze", "run_id": "run"})
    done_line = [line for line in response.text.splitlines() if line.startswith("data: ") and '"type": "done"' in line][
        -1
    ]
    done_payload = json.loads(done_line[len("data: ") :])
    assert done_payload["metadata"]["ok"] is True
    assert done_payload["metadata"]["execution_count"] == 2
    assert done_payload["metadata"]["execution_failures"] == 1
    assert done_payload["metadata"]["self_heal_recovered"] is True
    assert done_payload["metadata"]["usage"]["total_tokens"] == 165


def test_default_runtime_uses_native_catalog_and_configured_model(monkeypatch, tmp_path):
    from services.agent_runtime.app.main import _default_adapter_factory

    monkeypatch.setenv("BIOMNI_CHECKPOINT_DB_PATH", ":memory:")
    monkeypatch.delenv("BIOMNI_EXECUTOR_URL", raising=False)
    monkeypatch.setenv("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", "123")
    monkeypatch.setenv("BIOMNI_LLM_MODEL", "test-model")
    monkeypatch.setenv("BIOMNI_SOURCE", "Custom")
    monkeypatch.setenv("BIOMNI_CUSTOM_BASE_URL", "https://llm.example/v1")
    test_key = tmp_path.name
    monkeypatch.setenv("BIOMNI_CUSTOM_API_KEY", test_key)
    monkeypatch.setenv("BIOMNI_TEMPERATURE", "0.4")
    monkeypatch.setattr("services.agent_runtime.app.native_agent.skills.skill_catalog_root", lambda: tmp_path)
    get_llm = Mock()
    get_llm.return_value.invoke.return_value.content = "Test title"
    monkeypatch.setattr("omics_assistant.llm.get_llm", get_llm)
    model = {
        "model": "test-model",
        "source": "Custom",
        "base_url": "https://llm.example/v1",
        "api_key": test_key,
    }

    adapter = _default_adapter_factory(session_id="session", run_id="run")
    try:
        assert adapter.executor_timeout_seconds == 123
        (tmp_path / "example.md").write_text("# Example", encoding="utf-8")
        view, _ = adapter.skill_registry.build_run_view()
        assert list(view.documents) == ["example"]
        adapter._resolve_llm_for_run(None)
        get_llm.assert_called_once_with(**model, temperature=0.4)
    finally:
        adapter.close()

    response = TestClient(create_app()).post("/title", json={"message": "hello"})
    assert response.json() == {"title": "Test title"}
    get_llm.assert_called_with(**model, temperature=0.2, timeout=30.0)


def test_runtime_title_endpoint_sanitizes_llm_output():
    client = TestClient(
        create_app(title_generator=lambda msg: "标题：「TCGA-LUAD 驱动基因与 TP53 生存分析」。\nextra line")
    )
    response = client.post("/title", json={"message": "获取 TCGA-LUAD 突变和生存数据"})
    assert response.status_code == 200
    assert response.json() == {"title": "TCGA-LUAD 驱动基因与 TP53 生存分析"}


@pytest.mark.anyio
@pytest.mark.parametrize("disconnect", ["send", "receive"])
async def test_disconnect_closes_pending_approval_even_when_response_is_retained(disconnect):
    from starlette.requests import ClientDisconnect

    retired = threading.Event()

    class WaitingAdapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def stream_message(self, message, **kwargs):
            yield AgentEvent(type="enter_plan_mode", metadata={"approval_id": "pending"})
            assert retired.wait(4)

        def decide_plan_approval(self, run_id, approval_id, action, **kwargs):
            assert (run_id, approval_id, action) == ("r", "pending", "release")
            retired.set()
            return {"accepted": True, "resumed": False}

    app = create_app(adapter_factory=lambda **kwargs: WaitingAdapter())
    create = next(route for route in app.routes if getattr(route, "path", None) == "/sessions")
    stream = next(
        route for route in app.routes if getattr(route, "path", None) == "/sessions/{session_id}/messages/stream"
    )
    create.endpoint(CreateSessionRequest(session_id="s"))
    response = stream.endpoint("s", StreamMessageRequest(message="plan", run_id="r"))
    sent = anyio.Event()

    async def send(message):
        if message["type"] == "http.response.body":
            sent.set()
            if disconnect == "send":
                raise OSError("connection closed")
            await anyio.sleep_forever()

    async def receive():
        await sent.wait()
        return {"type": "http.disconnect"}

    if disconnect == "send":
        with pytest.raises(ClientDisconnect):
            await response({"asgi": {"spec_version": "2.4"}}, receive, send)
    else:
        await response({"asgi": {"spec_version": "2.3"}}, receive, send)
    assert retired.is_set()
    with TestClient(app) as client:
        assert client.delete("/sessions/s").status_code == 204


@pytest.mark.parametrize("action", ["reject", "release"])
def test_runtime_cannot_resume_an_unapproved_plan(action):
    with TestClient(create_app(adapter_factory=lambda **kwargs: pytest.fail("unapproved resume"))) as client:
        response = client.post(
            "/sessions/s/runs/r/resume",
            json={"approval_id": "pending", "action": action, "checkpoint": {"message": "Compute means"}},
        )
    assert response.status_code == 422
