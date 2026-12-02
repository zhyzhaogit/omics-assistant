from unittest.mock import MagicMock, patch

from biomni.agent.a1 import A1
from biomni.agent.runtime_factory import A1RuntimeConfig, create_a1_factory, parse_bool_env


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
    assert config.to_a1_kwargs() == {
        "llm": "custom-model",
        "source": "Custom",
        "base_url": "https://llm.example/v1",
        "api_key": "compat-key",
        "path": "/tmp/biomni-data",
        "timeout_seconds": 600,
        "commercial_mode": True,
        "use_tool_retriever": False,
    }


def test_create_a1_factory_reads_environment_and_constructs_a1():
    created = {}

    def fake_init(self, **kwargs):
        created.update(kwargs)

    env = {
        "BIOMNI_LLM_MODEL": "custom-model",
        "BIOMNI_SOURCE": "Custom",
        "BIOMNI_CUSTOM_BASE_URL": "https://llm.example/v1",
        "BIOMNI_CUSTOM_API_KEY": "compat-key",
        "BIOMNI_PATH": "/tmp/biomni-data",
        "BIOMNI_TIMEOUT_SECONDS": "123",
        "BIOMNI_COMMERCIAL_MODE": "true",
        "BIOMNI_USE_TOOL_RETRIEVER": "false",
    }

    with patch.dict("os.environ", env, clear=False), patch.object(A1, "__init__", fake_init):
        agent = create_a1_factory()()

    assert isinstance(agent, A1)
    assert created["llm"] == "custom-model"
    assert created["source"] == "Custom"
    assert created["base_url"] == "https://llm.example/v1"
    assert created["api_key"] == "compat-key"
    assert created["path"] == "/tmp/biomni-data"
    assert created["timeout_seconds"] == 123
    assert created["commercial_mode"] is True
    assert created["use_tool_retriever"] is False


def test_create_a1_factory_supports_injected_test_factory():
    fake_agent = MagicMock()
    factory = create_a1_factory(test_factory=lambda: fake_agent)

    assert factory() is fake_agent


def test_available_libraries_reach_a1_kwargs():
    import inspect as _inspect

    from biomni.agent.runtime_factory import create_a1_factory

    factory = create_a1_factory(available_libraries=frozenset({"pandas", "pydeseq2"}))
    source = _inspect.getsource(factory)
    assert "available_libraries" in source


def test_library_catalog_filters_to_reported_inventory():
    from biomni.agent.a1 import filter_library_catalog

    catalog = {"pandas": "df", "pydeseq2": "nb-de", "DESeq2": "r-de", "edgeR": "r-de2"}
    available = frozenset({"pandas", "pydeseq2"})

    filtered = filter_library_catalog(catalog, available)

    assert set(filtered) == {"pandas", "pydeseq2"}


def test_library_catalog_untouched_when_inventory_unknown():
    from biomni.agent.a1 import filter_library_catalog

    catalog = {"pandas": "df", "DESeq2": "r-de"}
    assert filter_library_catalog(catalog, None) is catalog


def test_a1_runtime_config_skips_datalake_download_when_disabled():
    with patch.dict("os.environ", {"BIOMNI_LOAD_DATALAKE": "false"}, clear=False):
        config = A1RuntimeConfig.from_env()

    assert config.load_datalake is False
    assert config.to_a1_kwargs()["expected_data_lake_files"] == []


def test_know_how_loader_falls_back_to_package_directory_without_env(monkeypatch):
    from biomni.know_how.loader import KnowHowLoader

    monkeypatch.delenv("BIOMNI_KNOW_HOW_DIR", raising=False)
    loader = KnowHowLoader()

    assert loader.know_how_dir.endswith("biomni/know_how")
    assert loader.documents
