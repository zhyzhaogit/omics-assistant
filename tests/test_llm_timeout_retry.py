import os
import sys
import threading
import types
from unittest.mock import patch

import pytest
from biomni.agent.a1 import _invoke_llm_with_retry, _is_transient_llm_error
from biomni.llm import DEFAULT_LLM_SDK_MAX_RETRIES, DEFAULT_LLM_TIMEOUT_SECONDS, get_llm


class _FakeAPIError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class APIConnectionError(Exception):
    pass


class OpenAIConnectionError(APIConnectionError):
    pass


class _FakeLLM:
    def __init__(self, outcomes: list[object], *, request_timeout: float = 180.0):
        self._outcomes = list(outcomes)
        self.request_timeout = request_timeout
        self.calls = 0

    def invoke(self, messages):
        outcome = self._outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def test_get_llm_applies_default_and_overridden_timeouts():
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.clear()
        captured.update(kwargs)
        return object()

    with (
        patch.dict(os.environ, {"BIOMNI_LLM_TIMEOUT_SECONDS": ""}, clear=False),
        patch("langchain_openai.ChatOpenAI", side_effect=fake_chat_openai),
    ):
        get_llm(model="gpt-6-luna", source="Custom", base_url="https://example.test/v1", api_key="test-key")
        assert captured["timeout"] == DEFAULT_LLM_TIMEOUT_SECONDS
        assert captured["max_retries"] == DEFAULT_LLM_SDK_MAX_RETRIES

        get_llm(
            model="gpt-6-luna",
            source="Custom",
            base_url="https://example.test/v1",
            api_key="test-key",
            timeout=30.0,
        )
        assert captured["timeout"] == 30.0

    with (
        patch.dict(os.environ, {"BIOMNI_LLM_TIMEOUT_SECONDS": "95"}, clear=False),
        patch("langchain_openai.ChatOpenAI", side_effect=fake_chat_openai),
    ):
        get_llm(model="gpt-4o", source="OpenAI", api_key="test-key")
        assert captured["timeout"] == 95.0

    with (
        patch.dict(os.environ, {"BIOMNI_LLM_TIMEOUT_SECONDS": "not-a-number"}, clear=False),
        patch("langchain_openai.ChatOpenAI", side_effect=fake_chat_openai),
    ):
        get_llm(model="gpt-4o", source="OpenAI", api_key="test-key")
        assert captured["timeout"] == DEFAULT_LLM_TIMEOUT_SECONDS


def test_get_llm_applies_timeout_to_anthropic():
    captured = {}

    def fake_chat_anthropic(**kwargs):
        captured.update(kwargs)
        return object()

    with (
        patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key", "BIOMNI_LLM_TIMEOUT_SECONDS": "120"}, clear=False),
        patch.dict(sys.modules, {"langchain_anthropic": types.SimpleNamespace(ChatAnthropic=fake_chat_anthropic)}),
    ):
        get_llm(model="claude-3-5-sonnet-20241022", source="Anthropic")

    assert captured["default_request_timeout"] == 120.0
    assert captured["max_retries"] == DEFAULT_LLM_SDK_MAX_RETRIES


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TimeoutError("read timed out"), True),
        (ConnectionResetError("connection reset by peer"), True),
        (RuntimeError("Upstream response exceeded the maximum stream duration"), True),
        (RuntimeError("Error code: 503 - No available channel for model gpt-6-luna"), True),
        (OpenAIConnectionError("Connection error."), True),
        (_FakeAPIError("rate limited", status_code=429), True),
        (_FakeAPIError("bad gateway", status_code=502), True),
        (_FakeAPIError("cloudflare ssl handshake failed", status_code=525), True),
        (_FakeAPIError("unauthorized", status_code=401), False),
        (_FakeAPIError("bad request", status_code=400), False),
        (RuntimeError("context_length_exceeded: maximum context length"), False),
        (ValueError("invalid argument"), False),
    ],
)
def test_is_transient_llm_error_classification(exc, expected):
    assert _is_transient_llm_error(exc) is expected


def test_invoke_llm_with_retry_recovers_from_transient_stream_failure():
    llm = _FakeLLM(
        [
            RuntimeError("Upstream response exceeded the maximum stream duration"),
            TimeoutError("read timed out"),
            "recovered-response",
        ]
    )

    result = _invoke_llm_with_retry(llm, ["msg"], max_retries=2, base_delay_seconds=0.001)

    assert result == "recovered-response"
    assert llm.calls == 3


def test_invoke_llm_with_retry_fails_fast_on_non_retryable_error():
    llm = _FakeLLM([_FakeAPIError("invalid api key", status_code=401), "should-not-run"])

    with pytest.raises(_FakeAPIError, match="invalid api key"):
        _invoke_llm_with_retry(llm, ["msg"], max_retries=2, base_delay_seconds=0.001)

    assert llm.calls == 1


def test_invoke_llm_with_retry_stops_when_cancelled():
    cancel_event = threading.Event()
    cancel_event.set()
    llm = _FakeLLM([TimeoutError("timed out"), "should-not-run"])

    with pytest.raises(TimeoutError, match="timed out"):
        _invoke_llm_with_retry(
            llm,
            ["msg"],
            max_retries=2,
            cancel_event=cancel_event,
            base_delay_seconds=0.001,
        )

    assert llm.calls == 1


def test_invoke_llm_with_retry_respects_wall_time_budget():
    llm = _FakeLLM([TimeoutError("timed out"), "should-not-run"])

    with pytest.raises(TimeoutError, match="timed out"):
        _invoke_llm_with_retry(
            llm,
            ["msg"],
            max_retries=2,
            base_delay_seconds=0.001,
            max_wall_seconds=0.0,
        )

    assert llm.calls == 1
