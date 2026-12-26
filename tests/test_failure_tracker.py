from omics_assistant.agent.failure_tracker import FailureTracker


def test_failure_tracker_counts_repeated_same_error_until_converged():
    tracker = FailureTracker(max_failures=3)

    first = tracker.record("runtime_error", "network unavailable")
    second = tracker.record("runtime_error", "network unavailable")
    third = tracker.record("runtime_error", "network unavailable")

    assert first.count == 1
    assert first.converged is False
    assert second.count == 2
    assert second.converged is False
    assert third.count == 3
    assert third.converged is True
    assert third.error_code == "runtime_error"
    assert third.message == "network unavailable"
    assert third.fingerprint == first.fingerprint


def test_failure_tracker_keeps_different_error_fingerprints_separate():
    tracker = FailureTracker(max_failures=2)

    first_runtime = tracker.record("runtime_error", "network unavailable")
    config_error = tracker.record("config_error", "network unavailable")
    other_runtime = tracker.record("runtime_error", "permission denied")
    second_runtime = tracker.record("runtime_error", "network unavailable")

    assert first_runtime.count == 1
    assert config_error.count == 1
    assert other_runtime.count == 1
    assert second_runtime.count == 2
    assert second_runtime.converged is True
    assert len({first_runtime.fingerprint, config_error.fingerprint, other_runtime.fingerprint}) == 3


def test_failure_tracker_reset_clears_counts_after_success():
    tracker = FailureTracker(max_failures=2)

    assert tracker.record("runtime_error", "boom").count == 1
    tracker.reset()
    record = tracker.record("runtime_error", "boom")

    assert record.count == 1
    assert record.converged is False


def test_failure_tracker_reset_scope_only_clears_matching_scope():
    tracker = FailureTracker(max_failures=2)

    tracker.record("runtime_error", "boom", context={"scope": "session-a"})
    tracker.record("runtime_error", "boom", context={"scope": "session-b"})
    tracker.reset(scope="session-a")

    session_a = tracker.record("runtime_error", "boom", context={"scope": "session-a"})
    session_b = tracker.record("runtime_error", "boom", context={"scope": "session-b"})

    assert session_a.count == 1
    assert session_a.converged is False
    assert session_b.count == 2
    assert session_b.converged is True


def test_failure_tracker_redacts_secrets_from_message_and_fingerprint():
    tracker = FailureTracker(max_failures=1)

    record = tracker.record("runtime_error", "failed with api_key=sk-secret token=abc123 password=hunter2")

    assert "sk-secret" not in record.message
    assert "abc123" not in record.message
    assert "hunter2" not in record.message
    assert "api_key" not in record.fingerprint.lower()
    assert "token" not in record.fingerprint.lower()
    assert "password" not in record.fingerprint.lower()
