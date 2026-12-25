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
        ([{"type": "done", "metadata": {"ok": True}}], "FAIL"),
    ],
)
def test_smoke_requires_a_successful_terminal_event(events, status):
    assert smoke.chat_step(1, events).status == status


def test_smoke_does_not_count_skips_as_passes(monkeypatch, capsys):
    steps = [smoke.Step("login", "PASS"), smoke.Step("chat", "SKIP")]
    monkeypatch.setattr(smoke, "run_smoke", lambda *_: steps)
    monkeypatch.setattr(sys, "argv", ["smoke_dev_stack.py"])
    assert smoke.main() == 0
    assert "1/2 steps passed; 1 skipped" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["smoke_dev_stack.py", "--require-chat"])
    assert smoke.main() == 1
