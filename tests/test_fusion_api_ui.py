from pathlib import Path

from fastapi.testclient import TestClient

from services.fusion_api.app.main import create_app


class FakeRuntimeClient:
    def create_session(self, *, workspace_path=None, session_id=None):
        return {"session_id": session_id or "sess-ui", "workspace_path": workspace_path}


def test_fusion_api_redirects_root_to_static_app_cutover():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/", follow_redirects=False)

    assert response.status_code == 307
    assert response.headers["location"] == "/app"


def test_fusion_api_serves_built_static_app_under_app_with_spa_fallback(tmp_path):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><div id="root"></div><script type="module" src="/app/assets/main.js"></script>'
    )
    (assets / "main.js").write_text('console.log("fusion app")')
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient(), static_app_dir=dist))

    index_response = client.get("/app")
    asset_response = client.get("/app/assets/main.js")
    fallback_response = client.get("/app/workflows/demo")

    assert index_response.status_code == 200
    assert "text/html" in index_response.headers["content-type"]
    assert "/app/assets/main.js" in index_response.text
    assert asset_response.status_code == 200
    assert 'console.log("fusion app")' in asset_response.text
    assert fallback_response.status_code == 200
    assert "/app/assets/main.js" in fallback_response.text


def test_fusion_api_serves_favicon_without_browser_console_404():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "Omics Assistant 组学助手" in response.text


def test_fusion_react_smoke_creates_replay_via_share_modal():
    smoke = Path("scripts/smoke/fusion_ui.py").read_text(encoding="utf-8")

    assert "#create-replay-button" in smoke
    assert "#replay-link" in smoke
    assert '"/replay/" in replay_href and replay_href.endswith("/view")' in smoke


def test_design_contract_documents_cancer_spatial_multiomics_cockpit_direction():
    design = Path("DESIGN.md").read_text(encoding="utf-8")

    assert "Cancer" in design or "cancer" in design
    assert "spatial multi-omics" in design
    assert "professional scientific dashboard" in design
    assert ".theme-paper.light" in design
    assert ".theme-paper.dark" in design
    assert ".theme-slate.light" in design
    assert ".theme-slate.dark" in design
    assert "@fontsource" in design
    assert "Omics Assistant is an independent workbench built on `omics_assistant`" in design


def _read_api_sources() -> str:
    api_dir = Path("services/fusion_web/src/api")
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(api_dir.glob("*.ts"))
        if not p.name.endswith(".test.ts") and p.name != "schema.generated.ts"
    )


def _read_inspector_sources() -> str:
    root = Path("services/fusion_web/src/components/workspace")
    files = [root / "TaskInspector.tsx", *sorted((root / "inspector").glob("*.tsx"))]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _read_task_detail_sources() -> str:
    root = Path("services/fusion_web/src/pages")
    files = [root / "TaskDetailPage.tsx", *sorted((root / "taskDetail").glob("*.ts*"))]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_react_app_displays_executor_profiles_from_capabilities():
    settings = Path("services/fusion_web/src/pages/SettingsPage.tsx").read_text(encoding="utf-8")
    inspector = _read_inspector_sources()
    types = _read_api_sources()

    assert "profiles?: ExecutorProfileCapability[]" in types
    assert "capabilities?.executor?.profiles" in settings
    assert "capabilities?.executor?.profiles" in inspector
    assert "profile.packages" in settings


def _read_store_sources() -> str:
    store_dir = Path("services/fusion_web/src/store")
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_react_chat_stream_interleaves_messages_and_traces_chronologically():
    source = _read_task_detail_sources()
    store = _read_store_sources()
    trace_reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "function buildTurns" in source
    assert "compactTraceInvocations" in source
    assert "turn.traces" in source
    assert "visibleInTimeline !== false" in source
    assert "TimelineItem" not in source
    assert "createdAt?: string" in store
    assert "createdAt: timestamp" in trace_reducer


def test_react_live_assistant_messages_include_timestamps_for_chronological_sorting():
    store = _read_store_sources()

    assert "createdAt: agentEvent.timestamp ?? new Date().toISOString()" in store
    assert "createdAt: last.createdAt ?? createdAt" in store
    assert "lastDeltaCreatedAt = agentEvent.timestamp ?? new Date().toISOString()" in store


def test_react_composer_supports_arrow_key_prompt_history():
    source = Path("services/fusion_web/src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")
    store = _read_store_sources()

    assert "composerHistory" in store
    assert "recallPreviousComposerHistory" in store
    assert "recallNextComposerHistory" in store
    assert "ArrowUp" in source
    assert "ArrowDown" in source
    assert "event.currentTarget.selectionStart === 0" in source
    assert "event.currentTarget.selectionStart === event.currentTarget.value.length" in source
