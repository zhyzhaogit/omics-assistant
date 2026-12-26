from types import SimpleNamespace

import pytest

from omics_assistant.llm_config import LLMConfig, build_custom_headers, resolve_llm_config


@pytest.fixture(autouse=True)
def clean_llm_env(monkeypatch):
    for name in [
        "LLM_SOURCE",
        "BIOMNI_LLM",
        "BIOMNI_LLM_MODEL",
        "BIOMNI_SOURCE",
        "BIOMNI_CUSTOM_BASE_URL",
        "BIOMNI_CUSTOM_API_KEY",
        "BIOMNI_CUSTOM_USER_AGENT",
        "OPENAI_USER_AGENT",
        "BIOMNI_CUSTOM_HEADERS_JSON",
        "BIOMNI_TEMPERATURE",
    ]:
        monkeypatch.delenv(name, raising=False)


def test_resolve_llm_config_preserves_explicit_arguments_over_config_defaults():
    runtime_config = SimpleNamespace(
        llm="config-model",
        temperature=0.2,
        source="Custom",
        base_url="https://config.example/v1",
        api_key="config-key",
    )

    resolved = resolve_llm_config(
        model="explicit-model",
        temperature=0.1,
        source="OpenAI",
        base_url="https://explicit.example/v1",
        api_key="explicit-key",
        config=runtime_config,
    )

    assert resolved == LLMConfig(
        model="explicit-model",
        temperature=0.1,
        source="OpenAI",
        base_url="https://explicit.example/v1",
        api_key="explicit-key",
    )


def test_resolve_llm_config_reads_runtime_config_for_missing_values():
    runtime_config = SimpleNamespace(
        llm="config-model",
        temperature=0.2,
        source="Custom",
        base_url="https://config.example/v1",
        api_key="config-key",
    )

    resolved = resolve_llm_config(config=runtime_config)

    assert resolved.model == "config-model"
    assert resolved.temperature == 0.2
    assert resolved.source == "Custom"
    assert resolved.base_url == "https://config.example/v1"
    assert resolved.api_key == "config-key"


def test_resolve_llm_config_auto_detects_custom_from_base_url_without_api_key():
    resolved = resolve_llm_config(model="compat-model", base_url="https://compat.example/v1")

    assert resolved.source == "Custom"
    assert resolved.api_key == "EMPTY"


@pytest.mark.parametrize(
    ("model", "expected_source"),
    [
        ("claude-3-5-sonnet-20241022", "Anthropic"),
        ("gpt-4o", "OpenAI"),
        ("azure-gpt-4o", "AzureOpenAI"),
        ("gemini-1.5-pro", "Gemini"),
        ("llama3.1", "Ollama"),
        ("anthropic.claude-3-sonnet-20240229-v1:0", "Bedrock"),
    ],
)
def test_resolve_llm_config_detects_supported_provider_families(model, expected_source):
    assert resolve_llm_config(model=model).source == expected_source


def test_resolve_llm_config_allows_llm_source_env_override(monkeypatch):
    monkeypatch.setenv("LLM_SOURCE", "Groq")

    resolved = resolve_llm_config(model="model-that-would-not-autodetect")

    assert resolved.source == "Groq"


def test_build_custom_headers_merges_user_agent_and_json_headers(monkeypatch):
    monkeypatch.setenv("BIOMNI_CUSTOM_USER_AGENT", "curl/8.5.0")
    monkeypatch.setenv("BIOMNI_CUSTOM_HEADERS_JSON", '{"X-Test": "yes", "Accept": "application/problem+json"}')

    headers = build_custom_headers()

    assert headers == {
        "User-Agent": "curl/8.5.0",
        "Accept": "application/problem+json",
        "X-Test": "yes",
    }


def test_build_custom_headers_rejects_non_string_values(monkeypatch):
    monkeypatch.setenv("BIOMNI_CUSTOM_HEADERS_JSON", '{"X-Retry": 3}')

    with pytest.raises(ValueError, match="string keys and values"):
        build_custom_headers()
