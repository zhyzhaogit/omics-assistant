from pathlib import Path


def _read_api_sources() -> str:
    api_dir = Path("services/fusion_web/src/api")
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(api_dir.glob("*.ts"))
        if not p.name.endswith(".test.ts") and p.name != "schema.generated.ts"
    )


def _read_store_sources() -> str:
    store_dir = Path("services/fusion_web/src/store")
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_react_fusion_client_exposes_browser_safe_capabilities_contract():
    client = _read_api_sources()

    assert "interface ApiCapabilities" in client
    assert "interface ExecutorLanguageCapability" in client
    assert "async getCapabilities" in client
    assert "'/api/v1/capabilities'" in client


def test_react_dashboard_fetches_and_renders_executor_capabilities():
    store = _read_store_sources()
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
    client = _read_api_sources()

    assert "streaming?:" in client
    assert "capabilities?.runtime?.streaming" in settings
    assert "capabilities?.runtime?.streaming" in home
    assert "Object.entries(capabilities?.runtime?.streaming" in settings
    assert "model_family" in Path("services/fusion_web/src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
