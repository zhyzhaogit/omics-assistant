from pathlib import Path


def test_react_fusion_client_exposes_browser_safe_capabilities_contract():
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "interface ApiCapabilities" in client
    assert "interface ExecutorLanguageCapability" in client
    assert "async getCapabilities" in client
    assert "'/api/v1/capabilities'" in client


def test_react_dashboard_fetches_and_renders_executor_capabilities():
    store = Path("services/fusion_web/src/store/useOmicsStore.ts").read_text(encoding="utf-8")
    settings = Path("services/fusion_web/src/pages/SettingsPage.tsx").read_text(encoding="utf-8")
    home = Path("services/fusion_web/src/pages/ProjectHomePage.tsx").read_text(encoding="utf-8")

    assert "capabilities:" in store
    assert "fusionClient.getCapabilities()" in store
    assert "capabilities?.executor?.languages" in settings
    assert "capabilities?.executor?.languages" in home
    assert "capabilities?.executor?.profiles" in settings


def test_react_dashboard_renders_runtime_streaming_capability_mode():
    settings = Path("services/fusion_web/src/pages/SettingsPage.tsx").read_text(encoding="utf-8")
    home = Path("services/fusion_web/src/pages/ProjectHomePage.tsx").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "streaming?:" in client
    assert "capabilities?.runtime?.streaming" in settings
    assert "capabilities?.runtime?.streaming" in home
    assert "Object.entries(capabilities?.runtime?.streaming" in settings
    assert "model_family" in Path("services/fusion_web/src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
