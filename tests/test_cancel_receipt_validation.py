import threading

import pytest
from biomni.agent.events import AgentEvent
from biomni.agent.executor_client import ExecutorClient
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from biomni.agent.runtime_client import BiomniRuntimeClient
from fastapi.testclient import TestClient
from services.biomni_runtime.app.main import _cancel_ack, _merge_cancel_ack, create_app


@pytest.mark.parametrize(
    "receipt",
    [
        None,
        ["not", "a", "receipt"],
        {"accepted": True, "terminated": True},
        {"run_id": "other", "accepted": True, "terminated": True},
        {"run_id": "run-1", "accepted": "true", "terminated": True},
        {"run_id": "run-1", "accepted": True, "terminated": "false"},
        {"run_id": "run-1", "accepted": True, "terminated": 1},
        {"run_id": "run-1", "accepted": True, "terminated": None},
        {"run_id": "run-1", "accepted": False, "terminated": True},
        {"run_id": "run-1", "accepted": True, "terminated": True, "namespace_reset": 1},
        {"run_id": "run-1", "accepted": True, "terminated": True, "cancelled": False},
    ],
)
def test_executor_client_rejects_malformed_or_mismatched_cancel_receipt(receipt):
    client = ExecutorClient("http://executor:8010", transport=lambda *_args, **_kwargs: receipt)

    with pytest.raises(ValueError):
        client.cancel_run("run-1")


def test_executor_client_accepts_exact_receipt_with_optional_namespace_omitted():
    client = ExecutorClient(
        "http://executor:8010",
        transport=lambda *_args, **_kwargs: {
            "run_id": "run-1",
            "accepted": True,
            "terminated": True,
            "cancelled": True,
        },
    )

    assert client.cancel_run("run-1") == {
        "accepted": True,
        "terminated": True,
        "namespace_reset": False,
    }


@pytest.mark.parametrize(
    "receipt",
    [
        None,
        ["not", "a", "receipt"],
        {"session_id": "sess-1", "accepted": True, "terminated": True},
        {"session_id": "other", "run_id": "run-1", "accepted": True, "terminated": True},
        {"session_id": "sess-1", "run_id": "other", "accepted": True, "terminated": True},
        {"session_id": "sess-1", "run_id": "run-1", "accepted": True, "terminated": "false"},
        {"session_id": "sess-1", "run_id": "run-1", "accepted": True, "terminated": 1},
        {"session_id": "sess-1", "run_id": "run-1", "accepted": False, "terminated": True},
    ],
)
def test_runtime_client_rejects_malformed_or_mismatched_cancel_receipt(receipt):
    client = BiomniRuntimeClient("http://runtime:8001", transport=lambda *_args, **_kwargs: receipt)

    with pytest.raises(ValueError):
        client.cancel_run("sess-1", "run-1")


def test_runtime_client_accepts_exact_partial_cancel_receipt():
    client = BiomniRuntimeClient(
        "http://runtime:8001",
        transport=lambda *_args, **_kwargs: {
            "session_id": "sess-1",
            "run_id": "run-1",
            "accepted": True,
            "terminated": False,
            "namespace_reset": True,
        },
    )

    assert client.cancel_run("sess-1", "run-1") == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": True,
    }


def test_runtime_client_does_not_close_stream_for_rejected_cancel_receipt():
    class Stream:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    stream = Stream()
    client = BiomniRuntimeClient(
        "http://runtime:8001",
        transport=lambda *_args, **_kwargs: {
            "session_id": "sess-1",
            "run_id": "run-1",
            "accepted": True,
            "terminated": "false",
        },
    )
    client._active_streams["run-1"] = stream

    with pytest.raises(ValueError):
        client.cancel_run("sess-1", "run-1")

    assert stream.closed is False


@pytest.mark.parametrize(
    "receipt",
    [
        {"accepted": True, "terminated": "false", "namespace_reset": False},
        {"accepted": True, "terminated": 1, "namespace_reset": False},
        {"accepted": True, "terminated": None, "namespace_reset": False},
        {"accepted": False, "terminated": True, "namespace_reset": False},
    ],
)
def test_runtime_adapter_never_manufactures_termination_from_malformed_receipt(receipt):
    class Executor:
        def cancel_run(self, run_id):
            assert run_id == "run-1"
            return receipt

    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: None,
        session_id="sess-1",
        executor_client=Executor(),
    )
    adapter.bind_run("run-1")

    assert adapter.cancel_run("run-1") == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }
    assert adapter.cancellation_outcome("run-1")["terminated"] is False


def test_runtime_adapter_retains_legitimate_partial_namespace_reset():
    class Executor:
        def cancel_run(self, _run_id):
            return {"accepted": True, "terminated": False, "namespace_reset": True}

    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: None,
        session_id="sess-1",
        executor_client=Executor(),
    )
    adapter.bind_run("run-1")

    assert adapter.cancel_run("run-1") == {
        "accepted": True,
        "terminated": False,
        "namespace_reset": True,
    }


def test_runtime_adapter_merge_rejects_contradictory_unvalidated_input():
    adapter = BiomniRuntimeAdapter(a1_factory=lambda: None, session_id="sess-1")
    adapter.bind_run("run-1")

    adapter._merge_cancel_outcome({"accepted": False, "terminated": True, "namespace_reset": False})

    assert adapter.cancellation_outcome("run-1")["terminated"] is False


@pytest.mark.parametrize(
    "receipt",
    [
        {"accepted": True, "terminated": "false", "namespace_reset": False},
        {"accepted": True, "terminated": 1, "namespace_reset": False},
        {"accepted": False, "terminated": True, "namespace_reset": False},
        {"accepted": True, "terminated": False, "namespace_reset": "true"},
    ],
)
def test_runtime_service_internal_cancel_ack_fails_closed(receipt):
    assert _cancel_ack(receipt) == {
        "accepted": False,
        "terminated": False,
        "namespace_reset": False,
    }


def test_runtime_service_merge_rejects_contradictory_unvalidated_input():
    assert _merge_cancel_ack(
        {"accepted": False, "terminated": True, "namespace_reset": False},
        {"accepted": True, "terminated": False, "namespace_reset": True},
    ) == {"accepted": True, "terminated": False, "namespace_reset": True}


def test_runtime_service_does_not_expose_truthy_malformed_adapter_receipt():
    entered = threading.Event()
    release = threading.Event()

    class Adapter:
        def bind_run(self, run_id):
            self.run_id = run_id

        def cancel_run(self, _run_id):
            return {"accepted": True, "terminated": "false", "namespace_reset": "true"}

        def stream_message(self, _message, *, files=None):
            entered.set()
            release.wait(timeout=2)
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_app(adapter_factory=lambda **_kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "sess-1"})
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault(
            "response",
            client.post(
                "/sessions/sess-1/messages/stream",
                json={"message": "run", "run_id": "run-1"},
            ),
        )
    )
    worker.start()
    assert entered.wait(timeout=1)

    ack = client.post("/sessions/sess-1/runs/run-1/cancel").json()
    assert ack == {
        "session_id": "sess-1",
        "run_id": "run-1",
        "accepted": True,
        "terminated": False,
        "namespace_reset": False,
    }

    release.set()
    worker.join(timeout=2)
    assert not worker.is_alive()
