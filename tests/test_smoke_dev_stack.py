import sys

import pytest

from scripts import smoke_dev_stack as smoke


@pytest.mark.parametrize(
    ("events", "status"),
    [
        ([{"type": "final_answer", "content": "ok"}, {"type": "done", "metadata": {"ok": True}}], "PASS"),
        ([{"type": "assistant_delta", "content": "partial"}], "FAIL"),
        ([{"type": "assistant_delta", "content": "partial"}, {"type": "error"}], "FAIL"),
        ([{"type": "assistant_message", "content": "ok"}, {"type": "done", "metadata": {"ok": False}}], "FAIL"),
        ([{"type": "http_error", "content": "HTTP 401"}], "FAIL"),
        ([{"type": "error", "content": "model unavailable"}], "SKIP"),
        (
            [
                {
                    "type": "error",
                    "metadata": {"error_code": "runtime_error"},
                    "content": "Missing credentials. Please pass an `api_key`, or set the `OPENAI_API_KEY` environment variable.",
                },
                {"type": "done", "metadata": {"ok": False}},
            ],
            "SKIP",
        ),
        ([{"type": "error", "metadata": {"error_code": "runtime_error"}, "content": "invalid model output"}], "FAIL"),
        ([{"type": "error", "metadata": {"error_code": "runtime_exception"}}], "FAIL"),
        ([{"type": "error", "metadata": {"error_code": "empty_model_response"}}], "FAIL"),
        ([{"type": "done", "metadata": {"ok": True}}], "FAIL"),
    ],
)
def test_smoke_requires_a_successful_terminal_event(events, status):
    assert smoke.chat_step(1, events).status == status


@pytest.fixture
def recovered_stream():
    owner = {"session_id": "session", "run_id": "run"}
    return [
        {
            **owner,
            "type": "error",
            "metadata": {"error_code": "executor_execution_rejected", "action_id": "first", "run_id": "run"},
        },
        {
            **owner,
            "type": "execution_completed",
            "metadata": {
                "action_id": "retry",
                "run_id": "run",
                "ok": True,
                "exit_code": 0,
                "cancelled": False,
                "timed_out": False,
            },
        },
        {**owner, "type": "final_answer", "content": "done"},
        {**owner, "type": "done", "metadata": {"ok": True}},
    ]


def test_executor_recovery_requires_a_later_success_and_fusion_commit(recovered_stream):
    rejection, receipt, answer, done = recovered_stream
    assert smoke.chat_step(1, recovered_stream).status == "PASS"
    for events in (
        [rejection, answer, done],
        [receipt, rejection, answer, done],
        [receipt, rejection, receipt, answer, done],
        [rejection, receipt, rejection, answer, done],
        [rejection, receipt, {"type": "error"}, answer, done],
        [rejection, receipt, answer, {**done, "metadata": {"ok": False}}],
        [rejection, receipt, answer],
    ):
        assert smoke.chat_step(1, events).status == "FAIL"


def test_last_execution_failure_needs_its_own_recovery(recovered_stream):
    rejection, receipt, answer, done = recovered_stream
    failure = {**receipt, "metadata": {**receipt["metadata"], "action_id": "another", "ok": False, "exit_code": 1}}
    assert smoke.stream_failure([rejection, receipt, failure, answer, done])
    assert smoke.stream_failure([failure, answer, done])
    assert smoke.stream_failure([failure, receipt, answer, done]) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("action_id", "first"),
        ("action_id", ""),
        ("run_id", "foreign"),
        ("session_id", "foreign"),
        ("unverified_run_id", True),
        ("ok", False),
        ("exit_code", 1),
        ("exit_code", False),
        ("timed_out", True),
        ("cancelled", True),
    ],
)
def test_invalid_receipt_cannot_recover_a_rejection(recovered_stream, field, value):
    recovered_stream[1]["metadata"][field] = value
    assert smoke.stream_failure(recovered_stream)


@pytest.mark.parametrize("index", [0, 1, 3])
@pytest.mark.parametrize("field", ["run_id", "session_id"])
def test_recovery_must_belong_to_the_committed_run(recovered_stream, index, field):
    recovered_stream[index][field] = "foreign"
    assert smoke.stream_failure(recovered_stream)


def test_recovery_needs_identifiable_actions_and_complete_evidence(recovered_stream):
    rejection, receipt, answer, done = recovered_stream
    for field in receipt["metadata"]:
        incomplete = dict(receipt["metadata"])
        del incomplete[field]
        assert smoke.stream_failure([rejection, {**receipt, "metadata": incomplete}, answer, done])
    del rejection["metadata"]["action_id"]
    assert smoke.stream_failure(recovered_stream)


@pytest.mark.parametrize("kind", ["run_cancelled", "failure_converged", "run_failed", "plan_rejected"])
def test_terminal_failure_survives_executor_recovery_and_positive_done(recovered_stream, kind):
    assert smoke.chat_step(1, [{"type": kind}, *recovered_stream]).status == "FAIL"


@pytest.mark.parametrize(
    "failure",
    [
        {"cancelled": True},
        {"rejected": True},
        {"timed_out": True},
        {"status": "failed"},
        {"run_status": "cancelled"},
        {"terminal_status": "failed"},
        {"error_summary": "Execution failed"},
        {"cancelled": 1},
        {"exit_code": 2},
        {"exit_code": False},
        {"execution_uncertain": True},
        {"error_code": "runtime_error"},
        {"run_id": "foreign"},
    ],
)
def test_done_cannot_claim_success_and_failure(recovered_stream, failure):
    recovered_stream[-1]["metadata"].update(failure)
    assert smoke.stream_failure(recovered_stream)


def test_done_must_be_unique_and_last(recovered_stream):
    _, _, answer, done = recovered_stream
    assert smoke.stream_failure([answer, done, done])
    assert smoke.stream_failure([answer, {**done, "metadata": {"ok": False}}, done])
    assert smoke.stream_failure([answer, done, {"type": "trace"}])


@pytest.mark.parametrize("kind", ["run_cancelled", "failure_converged", "done"])
def test_model_unavailability_cannot_hide_a_terminal_conflict(kind):
    events = [
        {"type": "error", "content": "model unavailable"},
        {"type": kind},
        {"type": "done", "metadata": {"ok": True}},
    ]
    assert smoke.chat_step(1, events).status == "FAIL"


def test_public_evaluation_rejects_failed_stream_despite_a_correct_answer(monkeypatch):
    from scripts import eval_domain

    owner = {"session_id": "session", "run_id": "run"}
    events = [
        {
            **owner,
            "type": "trace",
            "metadata": {"phase": "runtime_started", "run_id": "run", "task_context": {"inputs": []}},
        },
        {**owner, "type": "final_answer", "content": "I cannot find batch_metadata.csv; it is missing."},
        {**owner, "type": "done", "metadata": {"ok": True}},
    ]

    class Client:
        def csrf_token(self):
            return "csrf"

        def request(self, *args, **kwargs):
            return smoke.Response(200, b'{"id":"session","artifacts":[]}')

        def stream_sse(self, *args, **kwargs):
            return events

    monkeypatch.setattr(eval_domain, "FusionClient", lambda *_: Client())
    task = next(t for t in eval_domain.TASKS if t["name"] == "missing_file_honesty")
    assert eval_domain.run_task_live(task, "http://localhost", 5).passed
    for kind in ("run_cancelled", "failure_converged", "done"):
        events.insert(-1, {**owner, "type": kind, "metadata": {"ok": False}})
        result = eval_domain.run_task_live(task, "http://localhost", 5)
        assert not result.passed and result.checks[0].name == "run completed"
        events.pop(-2)


def test_smoke_does_not_count_skips_as_passes(monkeypatch, capsys):
    steps = [smoke.Step("login", "PASS"), smoke.Step("chat", "SKIP")]
    monkeypatch.setattr(smoke, "run_smoke", lambda *_: steps)
    monkeypatch.setattr(sys, "argv", ["smoke_dev_stack.py"])
    assert smoke.main() == 0
    assert "1/2 steps passed; 1 skipped" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["smoke_dev_stack.py", "--require-chat"])
    assert smoke.main() == 1
