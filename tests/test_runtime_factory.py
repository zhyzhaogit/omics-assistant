from unittest.mock import patch

from omics_assistant.agent.runtime_factory import RuntimeConfig


def test_runtime_config_normalizes_model_and_prioritizes_executor_timeout():
    env = {
        "BIOMNI_LLM_MODEL": "custom-model",
        "BIOMNI_LLM": "fallback-model",
        "BIOMNI_SOURCE": "Custom",
        "BIOMNI_CUSTOM_BASE_URL": "https://llm.example/v1",
        "BIOMNI_CUSTOM_API_KEY": "example",
        "BIOMNI_EXECUTOR_TIMEOUT_SECONDS": "120",
        "BIOMNI_TIMEOUT_SECONDS": "300",
    }

    with patch.dict("os.environ", env, clear=True):
        config = RuntimeConfig.from_env()

    assert config == RuntimeConfig(
        llm="custom-model",
        source="Custom",
        base_url="https://llm.example/v1",
        api_key=env["BIOMNI_CUSTOM_API_KEY"],
        timeout_seconds=120,
    )


def test_runtime_config_reads_secondary_model_and_timeout():
    with patch.dict("os.environ", {"BIOMNI_LLM": "secondary", "BIOMNI_TIMEOUT_SECONDS": "300"}, clear=True):
        assert RuntimeConfig.from_env() == RuntimeConfig(llm="secondary", timeout_seconds=300)


def test_runtime_config_defaults_with_invalid_timeout():
    with patch.dict("os.environ", {"BIOMNI_TIMEOUT_SECONDS": "not-an-int"}, clear=True):
        config = RuntimeConfig.from_env()

    assert vars(config) == {
        "llm": "gpt-4o",
        "source": "OpenAI",
        "base_url": None,
        "api_key": None,
        "timeout_seconds": 600,
    }
