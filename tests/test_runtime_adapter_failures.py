from biomni.agent.failure_tracker import FailureTracker
from biomni.agent.runtime_adapter import BiomniRuntimeAdapter
from biomni.agent.response_parser import A1_REPEATED_PARSING_ERROR_MESSAGE


class FakeA1AlwaysRaises:
    def go_stream(self, prompt):
        raise RuntimeError("backend failed with token=abc123")
        yield  # pragma: no cover


class FakeA1FailsSucceedsThenFails:
    def __init__(self):
        self.calls = 0

    def go_stream(self, prompt):
        self.calls += 1
        if self.calls in {1, 3}:
            raise RuntimeError("backend failed")
        yield {"output": "<solution>Recovered.</solution>"}


class FakeA1RepeatedParsingError:
    def go_stream(self, prompt):
        yield {"output": A1_REPEATED_PARSING_ERROR_MESSAGE}


def test_adapter_maps_repeated_a1_parsing_errors_to_failed_done():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1RepeatedParsingError,
        session_id="sess-parse",
        run_id="run-parse",
    )

    events = list(adapter.stream_message("use python"))

    assert [event.type for event in events] == ["trace", "trace", "error", "done"]
    assert events[2].metadata["error_code"] == "a1_parsing_error"
    assert events[2].metadata["retryable"] is False
    assert "repeated parsing errors" in events[2].content
    assert events[-1].metadata["ok"] is False


def test_adapter_emits_failure_converged_after_repeated_runtime_errors():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1AlwaysRaises,
        session_id="sess-1",
        run_id="run-1",
        failure_tracker=FailureTracker(max_failures=2),
    )

    first = list(adapter.stream_message("question"))
    second = list(adapter.stream_message("question"))

    assert [event.type for event in first] == ["trace", "trace", "error", "done"]
    assert [event.type for event in second] == ["trace", "trace", "error", "failure_converged", "done"]
    converged = second[3]
    assert converged.metadata["error_code"] == "runtime_error"
    assert converged.metadata["count"] == 2
    assert converged.metadata["fingerprint"]
    assert "Stop retrying" in converged.metadata["recommendation"]
    assert converged.session_id == "sess-1"
    assert converged.run_id == "run-1"
    assert second[-1].metadata["ok"] is False


def test_adapter_failure_events_do_not_leak_secrets():
    adapter = BiomniRuntimeAdapter(
        a1_factory=FakeA1AlwaysRaises,
        session_id="sess-1",
        failure_tracker=FailureTracker(max_failures=1),
    )

    events = list(adapter.stream_message("question"))
    serialized = repr([event.to_dict() for event in events])

    assert "abc123" not in serialized
    assert "token=" not in serialized.lower()
    assert "password" not in serialized.lower()
    assert any(event.type == "failure_converged" for event in events)


def test_adapter_resets_failure_tracker_after_successful_final_answer():
    fake = FakeA1FailsSucceedsThenFails()
    adapter = BiomniRuntimeAdapter(
        a1_factory=lambda: fake,
        session_id="sess-1",
        failure_tracker=FailureTracker(max_failures=2),
    )

    failed = list(adapter.stream_message("first"))
    recovered = list(adapter.stream_message("second"))
    failed_after_recovery = list(adapter.stream_message("third"))

    assert [event.type for event in failed] == ["trace", "trace", "error", "done"]
    assert [event.type for event in recovered] == ["trace", "trace", "trace", "final_answer", "done"]
    assert recovered[-1].metadata["ok"] is True
    assert [event.type for event in failed_after_recovery] == ["trace", "trace", "error", "done"]
