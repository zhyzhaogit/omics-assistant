from pathlib import Path


def test_react_fusion_client_exposes_browser_safe_capabilities_contract():
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "interface ApiCapabilities" in client
    assert "interface ExecutorLanguageCapability" in client
    assert "async getCapabilities" in client
    assert "'/api/v1/capabilities'" in client


def test_react_dashboard_fetches_and_renders_executor_capabilities():
    store = Path("services/fusion_web/src/store/useOmicsStore.ts").read_text(encoding="utf-8")
    app = Path("services/fusion_web/src/components/capabilities/ExecutorCapabilities.tsx").read_text(encoding="utf-8")

    assert "capabilities:" in store
    assert "fusionClient.getCapabilities()" in store
    assert "id=\"executor-capabilities\"" in app
    assert "Python" in app
    assert "Bash" in app
    assert "R" in app


def test_react_dashboard_renders_runtime_streaming_capability_mode():
    app = Path("services/fusion_web/src/components/capabilities/RuntimeCapabilities.tsx").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "streaming?:" in client
    assert "function RuntimeCapabilities" in app
    assert "id=\"runtime-capabilities\"" in app
    assert "streaming?.mode" in app
    assert "token_delta" in app
    assert "graph_step" in app
    assert "provider" in app
    assert "model_family" in app
