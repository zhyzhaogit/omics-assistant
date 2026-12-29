import json
import threading

import pytest
from fastapi.testclient import TestClient

from omics_assistant.agent.events import AgentEvent
from omics_assistant.agent.execution_receipts import ExecutionLedger
from omics_assistant.agent.executor_client import ExecutorClient
from omics_assistant.agent.plan_approval import PlanApprovalGate
from services.agent_runtime.app.main import create_app
from services.agent_runtime.app.native_agent import SkillRegistry
from services.agent_runtime.app.native_agent.tools import RunToolContext, build_core_tools


def receipt(**fields):
    return {"run_id": "run", "exit_code": 0, "timed_out": False, "cancelled": False, **fields}


FAILURES = [
    {"failed": True},
    {"rejected": True},
    {"error_code": "code_error"},
    {"error": "oops"},
    {"error_summary": "oops"},
    {"status": "failed"},
]
UNCERTAIN = [
    {"execution_uncertain": True, "error_code": "executor_execution_failed"},
    {"execution_uncertain": True},
    {"error_code": "executor_execution_failed"},
    {"reason": "missing_terminal"},
    {"error_code": "executor_stream_incomplete"},
    {"error_code": "executor_run_unresolved"},
    {"terminated": False, "cancelled": True},
]


def execute(tmp_path, *receipts, client=None):
    def stream(*args, **kwargs):
        yield {"type": "execution_started", "metadata": {"run_id": "run"}}
        for metadata in receipts:
            yield {"type": "execution_completed", "metadata": metadata}

    events = []
    view, _ = SkillRegistry(know_how_dir=str(tmp_path)).build_run_view(None)
    ctx = RunToolContext(
        session_id="session",
        run_id="run",
        workspace_path=str(tmp_path),
        executor_client=client or ExecutorClient("http://executor.invalid", stream_transport=stream),
        executor_timeout_seconds=10,
        env_id=None,
        tenant_uid=None,
        execution_mode="run",
        plan_approval_gate=PlanApprovalGate(),
        cancel_event=threading.Event(),
        skill_view=view,
        provenance_tracker=None,
        emit_event=events.append,
    )
    tool = next(tool for tool in build_core_tools(ctx) if tool.name == "execute_code")
    tool.invoke({"code": "print(1)", "language": "python"})
    return ctx, events


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({}, True),
        ({"failed": False, "execution_uncertain": False, "error_code": None, "error": ""}, True),
        *(({"ok": True, **fields}, False) for fields in FAILURES),
        ({"ok": False}, False),
        ({"ok": 1}, False),
        ({"ok": None}, False),
        ({"ok": True, "exit_code": 2}, False),
        ({"ok": True, "timed_out": True}, False),
        ({"ok": True, "cancelled": True, "namespace_reset": True}, False),
    ],
)
def test_stream_receipt_and_tool_outcome_agree(tmp_path, fields, expected):
    ctx, events = execute(tmp_path, receipt(**fields))
    assert ctx.last_execution_ok is expected
    assert (ctx.last_execution_outcome.exit_code == 0) is expected
    assert not ctx.execution_blocked
    for kind in ("execution_completed", "tool_result"):
        meta = next(event["metadata"] for event in events if event["type"] == kind)
        assert meta["ok"] is expected
        assert meta["exit_code"] == fields.get("exit_code", 0)
        assert meta.get("namespace_reset") == fields.get("namespace_reset")


def test_stream_duplicate_cannot_repair_failed_action(tmp_path):
    ctx, events = execute(tmp_path, receipt(exit_code=1), receipt())
    assert ctx.last_execution_ok is False
    assert events[-1]["metadata"]["ok"] is False


@pytest.mark.parametrize("kind", ["execution_stdout", "execution_stderr", "execution_started", "execution_completed"])
def test_no_late_data_or_second_terminal_can_follow_a_completion(tmp_path, kind):
    def stream(*args, **kwargs):
        yield {"type": "execution_started", "metadata": {"run_id": "run"}}
        yield {"type": "execution_completed", "metadata": receipt()}
        yield {"type": kind, "content": "late", "metadata": receipt()}

    client = ExecutorClient("http://executor.invalid", stream_transport=stream)
    ctx, events = execute(tmp_path, client=client)
    assert ctx.execution_blocked and ctx.terminate_run
    assert ctx.last_execution_ok is False
    assert all(e.get("content") != "late" for e in events)
    assert events[-1]["metadata"]["execution_uncertain"] is True


def test_ledger_rejects_output_after_an_action_ended():
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="a", ok=True)))
    ledger.observe(AgentEvent(type="execution_stdout", content="late", metadata={"action_id": "a"}))
    assert not ledger.permits_success()


@pytest.mark.parametrize("conflict", [{"failed": True}, {"exit_code": 1}, {"ok": 1}, {"ok": None}])
def test_runtime_never_forwards_an_answer_claiming_unverified_success(conflict):
    class Adapter:
        def stream_message(self, message, **kwargs):
            yield AgentEvent(type="final_answer", content="unconfirmed answer")
            yield AgentEvent(type="done", metadata={"ok": True, **conflict})

    with TestClient(create_app(adapter_factory=lambda **kwargs: Adapter())) as client:
        client.post("/sessions", json={"session_id": "session"}).raise_for_status()
        response = client.post("/sessions/session/messages/stream", json={"message": "test", "run_id": "run"})
        response.raise_for_status()
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert not any(item["type"] == "final_answer" for item in events)
        assert events[-1]["type"] == "done" and events[-1]["metadata"]["ok"] is False


def test_uncertain_done_without_start_cannot_prove_stop():
    class Adapter:
        def stream_message(self, message, **kwargs):
            yield AgentEvent(type="done", metadata={"ok": False, "execution_uncertain": True})

    with TestClient(create_app(adapter_factory=lambda **kwargs: Adapter())) as client:
        client.post("/sessions", json={"session_id": "session"}).raise_for_status()
        response = client.post("/sessions/session/messages/stream", json={"message": "test", "run_id": "run"})
        response.raise_for_status()
        assert "executor_stream_incomplete" in response.text
        assert client.post("/sessions/session/runs/run/cancel").json()["terminated"] is False


@pytest.mark.parametrize(
    "fields", [{"run_id": "other"}, {"session_id": "other"}, {"unverified_run_id": True}, *UNCERTAIN]
)
def test_unverified_completion_cannot_prove_stop(tmp_path, fields):
    ctx, events = execute(tmp_path, receipt(ok=True, **fields))
    assert ctx.execution_blocked
    assert events[-1]["metadata"]["execution_uncertain"] is True
    assert all(event["type"] != "execution_completed" for event in events)


def runtime_done(*receipts):
    class Adapter:
        def stream_message(self, message, *, files=None):
            for meta in receipts:
                yield AgentEvent(type="execution_completed", metadata=meta)
            yield AgentEvent(type="done", metadata={"ok": True})

    client = TestClient(create_app(adapter_factory=lambda **kwargs: Adapter()))
    client.post("/sessions", json={"session_id": "session"}).raise_for_status()
    response = client.post("/sessions/session/messages/stream", json={"message": "test", "run_id": "run"})
    response.raise_for_status()
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    return [event["metadata"] for event in events if event["type"] == "execution_completed"], events[-1]["metadata"]


@pytest.mark.parametrize(
    "fields",
    [{"ok": False}, {"cancelled": True}, {"timed_out": True}, *FAILURES, *UNCERTAIN],
)
def test_runtime_sse_failure_and_telemetry_agree(fields):
    completed, done = runtime_done(receipt(action_id="a", ok=True) | fields)
    assert done["ok"] is False
    assert done["execution_failures"] == 1
    assert completed[0]["ok"] is False


@pytest.mark.parametrize("fields", UNCERTAIN)
def test_uncertain_action_cannot_be_closed_by_a_retry(fields):
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="a", ok=True, **fields)))
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="b", ok=True)))
    assert ledger.has_unresolved
    assert not ledger.permits_success()


@pytest.mark.parametrize("fields", [*FAILURES, *UNCERTAIN])
def test_sync_client_conflicts_fail(tmp_path, fields):
    from types import SimpleNamespace

    client = ExecutorClient("http://executor.invalid", transport=lambda *args, **kwargs: receipt(ok=True, **fields))
    ctx, _ = execute(tmp_path, client=SimpleNamespace(execute=client.execute))
    assert ctx.last_execution_ok is False
    assert ctx.execution_blocked is (fields in UNCERTAIN)


@pytest.mark.parametrize("first_exit", [0, 1])
def test_runtime_replay_blocks_success_even_after_new_action(first_exit):
    completed, done = runtime_done(
        receipt(action_id="a", exit_code=first_exit, ok=first_exit == 0),
        receipt(action_id="a", ok=True),
        receipt(action_id="b", ok=True),
    )
    assert done["ok"] is False
    assert done["self_heal_recovered"] is False
    assert completed[-1]["ok"] is True


@pytest.mark.parametrize("fields", [{"ok": False}, *FAILURES])
def test_distinct_retry_after_explicit_failure_is_valid(fields):
    _, done = runtime_done(receipt(action_id="a", ok=True) | fields, receipt(action_id="b", ok=True))
    assert done["ok"] is True
    assert done["self_heal_recovered"] is True


def test_last_failure_invalidates_earlier_recovery():
    _, done = runtime_done(
        receipt(action_id="a", ok=False), receipt(action_id="b", ok=True), receipt(action_id="c", ok=False)
    )
    assert done["ok"] is False
    assert done["self_heal_recovered"] is False


def test_rejection_replay_is_terminal_but_cannot_confirm_retry():
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="error", metadata={"action_id": "a", "error_code": "executor_execution_rejected"}))
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="a", ok=True)))
    assert not ledger.has_unresolved
    assert not ledger.permits_success()


@pytest.mark.parametrize("fields", [{"action_id": "a"}, {"action_id": " ", "ok": True}, {"action_id": 1, "ok": True}])
def test_normalized_receipt_requires_explicit_success_and_action_identity(fields):
    _, done = runtime_done(receipt(**fields))
    assert done["ok"] is False


def test_restarted_action_needs_fresh_stop_proof():
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="a", ok=True)))
    ledger.observe(AgentEvent(type="execution_started", metadata={"action_id": "a"}))
    assert ledger.has_unresolved
    assert not ledger.permits_success()


def test_missing_action_cannot_close_an_identified_action():
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="execution_started", metadata={"action_id": "a"}))
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(ok=True)))
    assert ledger.has_unresolved
    assert not ledger.permits_success()


def test_sync_executor_explicit_failure_is_preserved(tmp_path):
    from types import SimpleNamespace

    class SyncClient:
        def execute(self, **kwargs):
            return SimpleNamespace(**receipt(ok=False))

    ctx, events = execute(tmp_path, client=SyncClient())
    assert ctx.last_execution_ok is False
    assert ctx.last_execution_outcome.exit_code != 0
    assert events[-1]["metadata"]["ok"] is False
    assert events[-1]["metadata"]["exit_code"] == 0


def test_unlabelled_output_does_not_create_a_phantom_action():
    ledger = ExecutionLedger("run")
    ledger.observe(AgentEvent(type="execution_started", metadata={"action_id": "a"}))
    ledger.observe(AgentEvent(type="execution_stdout", content="1"))
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="a", ok=True)))
    assert ledger.permits_success()


def test_unverified_rejection_cannot_confirm_recovery():
    ledger = ExecutionLedger("run")
    ledger.observe(
        AgentEvent(
            type="error",
            metadata={"action_id": "a", "error_code": "executor_execution_rejected", "unverified_run_id": True},
        )
    )
    ledger.observe(AgentEvent(type="execution_completed", metadata=receipt(action_id="b", ok=True)))
    assert not ledger.permits_success()
