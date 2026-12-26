import json

import pytest

from omics_assistant.llm_config import resolve_llm_config
from omics_assistant.model_profiles import load_model_profiles, public_model_profiles, resolve_model_profile


@pytest.fixture(autouse=True)
def profile_settings(monkeypatch):
    monkeypatch.delenv("LLM_SOURCE", raising=False)
    monkeypatch.setenv("BIOMNI_SOURCE", "Custom")
    monkeypatch.setenv("BIOMNI_LLM_MODEL", "primary")
    monkeypatch.setenv("BIOMNI_CUSTOM_BASE_URL", "https://private.example.test")
    monkeypatch.setenv("BIOMNI_CUSTOM_API_KEY", "private-token")


def test_server_selection_and_public_projection(monkeypatch):
    monkeypatch.setenv("FAST_URL", "https://fast.example.test")
    monkeypatch.setenv("FAST_KEY", "fast-token")
    entries = [
        None,
        {"id": "../bad", "model": "invalid"},
        {"id": "fast", "model": "small", "base_url_env": "FAST_URL", "api_key_env": "FAST_KEY", "temperature": 0},
        {"id": "fast", "model": "duplicate"},
        {"id": "deep", "model": "large", "provider": "OpenAI", "default": True},
    ]
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps(entries))
    fast = resolve_model_profile(" fast ")
    assert fast.model == "small" and fast.temperature == 0
    assert fast.api_key == "fast-token" and fast.base_url == "https://fast.example.test"
    deep = resolve_model_profile(None)
    assert deep.id == "deep" and deep.api_key is None and deep.base_url is None
    public = public_model_profiles()
    assert [entry["id"] for entry in public] == ["fast", "deep"]
    assert set(public[0]) == {"id", "model", "provider", "label", "default", "description"}
    assert "fast-token" not in repr(fast)
    with pytest.raises(ValueError, match="Unknown model_profile_id"):
        resolve_model_profile("unlisted")


def test_malformed_registry_only_allows_runtime_default(monkeypatch):
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", "{broken")
    assert public_model_profiles() == [resolve_model_profile(None).public_dict()]
    assert resolve_model_profile("default").model == "primary"
    with pytest.raises(ValueError, match="valid JSON array"):
        resolve_model_profile("fast")


@pytest.mark.parametrize("flag", [False, True])
def test_exactly_one_default(monkeypatch, flag):
    entries = [{"id": pid, "model": pid, "default": flag} for pid in ("one", "two")]
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps(entries))
    assert [p.default for p in load_model_profiles()] == [True, False]
    assert resolve_model_profile("").id == "one"


def test_profiles_with_same_model_keep_distinct_routes(monkeypatch):
    entries = [
        {"id": "local", "model": "gpt-4o", "source": "Custom"},
        {"id": "cloud", "model": "gpt-4o", "source": "OpenAI", "base_url_env": "CLOUD_URL", "api_key_env": "CLOUD_KEY"},
    ]
    monkeypatch.setenv("CLOUD_URL", "https://cloud.example.test/v1")
    monkeypatch.setenv("CLOUD_KEY", "cloud-token")
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps(entries))
    local = resolve_llm_config(config=resolve_model_profile("local"))
    cloud = resolve_llm_config(config=resolve_model_profile("cloud"))
    assert (local.source, local.base_url, local.api_key) == ("Custom", "https://private.example.test", "private-token")
    assert (cloud.source, cloud.base_url, cloud.api_key) == ("OpenAI", "https://cloud.example.test/v1", "cloud-token")
    assert "cloud-token" not in repr(cloud)
    assert "cloud.example.test" not in repr(public_model_profiles())


@pytest.mark.parametrize("setting", ["base_url_env", "api_key_env"])
def test_missing_profile_setting_cannot_redirect_credentials(monkeypatch, setting):
    entries = [
        {"id": "primary", "model": "primary"},
        {"id": "other", "model": "other", setting: "UNSET_ROUTE_SETTING"},
    ]
    monkeypatch.setenv("BIOMNI_MODEL_PROFILES_JSON", json.dumps(entries))
    assert resolve_model_profile("primary").api_key == "private-token"
    with pytest.raises(ValueError, match=setting):
        resolve_model_profile("other")


def test_explicit_overrides_do_not_reuse_configured_credentials():
    profile = resolve_model_profile(None)
    cloud = resolve_llm_config(config=profile, source="OpenAI")
    assert cloud.base_url is None and cloud.api_key == "EMPTY"
    alternate = resolve_llm_config(config=profile, base_url="https://other.example.test")
    assert alternate.api_key == "EMPTY"
