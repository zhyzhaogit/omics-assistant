from unittest.mock import patch

from biomni.agent.runtime_factory import A1RuntimeConfig, parse_bool_env


def test_parse_bool_env_accepts_common_truthy_and_falsey_values():
    assert parse_bool_env("1") is True
    assert parse_bool_env("true") is True
    assert parse_bool_env("yes") is True
    assert parse_bool_env("on") is True
    assert parse_bool_env("0") is False
    assert parse_bool_env("false") is False
    assert parse_bool_env("no") is False
    assert parse_bool_env("off") is False
    assert parse_bool_env(None, default=True) is True


def test_a1_runtime_config_normalizes_environment_for_shadow_runtime():
    env = {
        "BIOMNI_LLM_MODEL": "custom-model",
        "BIOMNI_LLM": "fallback-model",
        "BIOMNI_SOURCE": "Custom",
        "BIOMNI_CUSTOM_BASE_URL": "https://llm.example/v1",
        "BIOMNI_CUSTOM_API_KEY": "compat-key",
        "BIOMNI_PATH": "/tmp/biomni-data",
        "BIOMNI_TIMEOUT_SECONDS": "not-an-int",
        "BIOMNI_COMMERCIAL_MODE": "yes",
        "BIOMNI_USE_TOOL_RETRIEVER": "off",
    }

    with patch.dict("os.environ", env, clear=False):
        config = A1RuntimeConfig.from_env()

    assert config.llm == "custom-model"
    assert config.source == "Custom"
    assert config.base_url == "https://llm.example/v1"
    assert config.api_key == "compat-key"
    assert config.path == "/tmp/biomni-data"
    assert config.timeout_seconds == 600
    assert config.commercial_mode is True
    assert config.use_tool_retriever is False


def test_a1_runtime_config_reads_load_datalake_flag():
    with patch.dict("os.environ", {"BIOMNI_LOAD_DATALAKE": "false"}, clear=False):
        config = A1RuntimeConfig.from_env()

    assert config.load_datalake is False


def test_know_how_loader_falls_back_to_package_directory_without_env(monkeypatch):
    from biomni.know_how.loader import KnowHowLoader

    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    loader = KnowHowLoader()

    assert loader.know_how_dir.endswith("biomni/know_how")
    assert loader.documents
