from biomni.agent.a1 import _redact_secret_for_display


def test_a1_config_secret_redaction_keeps_logs_credential_safe():
    assert _redact_secret_for_display("sk-1234567890abcdef") == "********cdef"
    assert _redact_secret_for_display("short") == "***"
    assert _redact_secret_for_display("EMPTY") == "EMPTY"
    assert _redact_secret_for_display(None) is None
