import os
from unittest.mock import patch

from biomni.llm import get_llm


def _chat_openai_kwargs(**env):
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return object()

    with patch.dict(os.environ, env, clear=False), patch("langchain_openai.ChatOpenAI", side_effect=fake_chat_openai):
        get_llm(model="custom-model", source="Custom", base_url="https://example.test/v1", api_key="test-key")

    return captured


def test_custom_llm_enables_provider_token_streaming_from_runtime_env():
    kwargs = _chat_openai_kwargs(
        BIOMNI_ENABLE_A1_TOKEN_STREAMING="true",
        BIOMNI_CUSTOM_USER_AGENT="",
        BIOMNI_CUSTOM_HEADERS_JSON="",
    )

    assert kwargs["streaming"] is True


def test_custom_llm_does_not_set_default_headers_without_env():
    kwargs = _chat_openai_kwargs(BIOMNI_CUSTOM_USER_AGENT="", BIOMNI_CUSTOM_HEADERS_JSON="")

    assert "default_headers" not in kwargs or kwargs["default_headers"] is None


def test_custom_llm_sets_user_agent_header_from_env():
    kwargs = _chat_openai_kwargs(BIOMNI_CUSTOM_USER_AGENT="curl/8.5.0", BIOMNI_CUSTOM_HEADERS_JSON="")

    assert kwargs["default_headers"] == {
        "User-Agent": "curl/8.5.0",
        "Accept": "application/json",
    }


def test_custom_llm_merges_headers_json_with_user_agent():
    kwargs = _chat_openai_kwargs(
        BIOMNI_CUSTOM_USER_AGENT="curl/8.5.0",
        BIOMNI_CUSTOM_HEADERS_JSON='{"X-Test": "yes", "Accept": "application/problem+json"}',
    )

    assert kwargs["default_headers"] == {
        "User-Agent": "curl/8.5.0",
        "Accept": "application/problem+json",
        "X-Test": "yes",
    }
