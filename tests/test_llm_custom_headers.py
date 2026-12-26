import os
from unittest.mock import patch

from omics_assistant.llm import get_llm


def _chat_openai_kwargs(**env):
    captured = {}

    def fake_chat_openai(**kwargs):
        captured.update(kwargs)
        return object()

    with (
        patch.dict(os.environ, env, clear=False),
        patch("omics_assistant.llm._CustomChat", side_effect=fake_chat_openai),
    ):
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


def test_get_llm_drops_stop_sequences_for_reasoning_models():
    def capture(model: str) -> dict:
        captured = {}

        def fake_chat_openai(**kwargs):
            captured.update(kwargs)
            return object()

        with patch("omics_assistant.llm._CustomChat", side_effect=fake_chat_openai):
            get_llm(
                model=model,
                source="Custom",
                base_url="https://example.test/v1",
                api_key="test-key",
                stop_sequences=["</execute>", "</solution>"],
            )
        return captured

    for model in ("gpt-6-luna", "gpt-5.6-luna", "o3-mini", "deepseek-r1"):
        assert capture(model)["stop_sequences"] is None

    assert capture("custom-model")["stop_sequences"] == ["</execute>", "</solution>"]


def test_reasoning_aware_chat_openai_preserves_reasoning_content():
    from langchain_core.messages import AIMessageChunk

    llm = get_llm(
        model="gpt-6-luna",
        source="Custom",
        base_url="https://example.test/v1",
        api_key="test-key",
    )

    chunk1 = llm._convert_chunk_to_generation_chunk(
        {"choices": [{"delta": {"role": "assistant", "reasoning_content": "<execute>print("}}]},
        AIMessageChunk,
        None,
    )
    chunk2 = llm._convert_chunk_to_generation_chunk(
        {"choices": [{"delta": {"reasoning_content": "42)</execute>"}}]},
        AIMessageChunk,
        None,
    )
    assert chunk1 is not None and chunk2 is not None
    merged = chunk1.message + chunk2.message
    assert merged.additional_kwargs["reasoning_content"] == "<execute>print(42)</execute>"

    result = llm._create_chat_result(
        {
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "reasoning_content": "<solution>Done</solution>",
                    },
                    "finish_reason": "stop",
                }
            ]
        }
    )
    assert result.generations[0].message.additional_kwargs["reasoning_content"] == "<solution>Done</solution>"
