from pathlib import Path
import pytest
from services.fusion_api.app.smoke_ui import (
    FusionUiSmokeFailure,
    FusionUiSmokeResult,
    run_fusion_ui_smoke,
)


def test_fusion_ui_smoke_prepares_session_upload_and_validates_browser_result(tmp_path):
    calls: list[tuple[str, str, dict | None]] = []
    upload = tmp_path / "matrix.csv"
    upload.write_text("gene,count\nA,1\n", encoding="utf-8")

    def fake_request(method: str, path: str, body: dict | None = None):
        calls.append((method, path, body))
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        if method == "POST" and path == "/chat/sessions":
            return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}
        if method == "POST" and path == "/chat/sessions/ui-smoke/messages":
            return (
                200,
                "event: artifact_created\n"
                'data: {"type":"artifact_created","metadata":{"path":"results/orchestrator_summary.csv"}}\n\n'
                "event: done\n"
                'data: {"type":"done","metadata":{"ok":true}}\n\n',
            )
        raise AssertionError(f"unexpected request: {method} {path}")

    def fake_browser_driver(config):
        assert config.base_url == "http://fusion.test"
        assert config.route_path == "/legacy"
        assert config.session_id == "ui-smoke"
        assert config.workspace_path == "ui-smoke"
        assert config.upload_path == upload
        assert config.message.startswith("A marker table already exists")
        assert config.include_artifact is True
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="Omics Assistant 组学助手",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=True,
            artifact_preview_visible=True,
            responsive_layouts={"desktop": True, "tablet": True, "mobile": True},
            viewport_integrity={"composer_visible": True, "document_scroll_locked": True, "quick_tasks_safe": True},
            console_errors=[],
        )

    result = run_fusion_ui_smoke(
        base_url="http://fusion.test",
        workspace_root=tmp_path,
        session_id="ui-smoke",
        upload_path=upload,
        include_artifact=True,
        request_json=fake_request,
        browser_driver=fake_browser_driver,
    )

    assert result.artifact_visible is True
    assert calls == [
        ("GET", "/health", None),
        (
            "POST",
            "/chat/sessions",
            {
                "session_id": "ui-smoke",
                "workspace_path": "ui-smoke",
                "project_id": "biomni-general-biology",
            },
        ),
        (
            "POST",
            "/chat/sessions/ui-smoke/messages",
            {
                "message": "A marker table already exists at results/markers.csv. Return only that artifact path.",
                "files": [],
                "orchestrator": True,
            },
        ),
    ]
    assert (tmp_path / "ui-smoke/results/markers.csv").read_text(encoding="utf-8") == "gene,score\nA,1\n"
    assert result.responsive_layouts == {"desktop": True, "tablet": True, "mobile": True}
    assert result.viewport_integrity == {
        "composer_visible": True,
        "document_scroll_locked": True,
        "quick_tasks_safe": True,
    }


def test_fusion_ui_smoke_fails_on_browser_console_errors(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}

    def fake_browser_driver(config):
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="Omics Assistant 组学助手",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=False,
            artifact_preview_visible=False,
            console_errors=["ReferenceError: state is not defined"],
        )

    with pytest.raises(FusionUiSmokeFailure, match="browser console errors"):
        run_fusion_ui_smoke(
            base_url="http://fusion.test",
            workspace_root=tmp_path,
            session_id="ui-smoke",
            request_json=fake_request,
            browser_driver=fake_browser_driver,
        )


def test_fusion_ui_smoke_fails_when_responsive_layout_contract_breaks(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}

    def fake_browser_driver(config):
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="Omics Assistant 组学助手",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=False,
            artifact_preview_visible=False,
            responsive_layouts={"desktop": True, "tablet": False, "mobile": True},
            console_errors=[],
        )

    with pytest.raises(FusionUiSmokeFailure, match="responsive layout"):
        run_fusion_ui_smoke(
            base_url="http://fusion.test",
            workspace_root=tmp_path,
            session_id="ui-smoke",
            request_json=fake_request,
            browser_driver=fake_browser_driver,
        )


def test_fusion_ui_smoke_fails_when_composer_or_document_scroll_integrity_breaks(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}

    def fake_browser_driver(config):
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="Omics Assistant 组学助手",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=False,
            artifact_preview_visible=False,
            responsive_layouts={"desktop": True, "tablet": True, "mobile": True},
            viewport_integrity={"composer_visible": False, "document_scroll_locked": False, "quick_tasks_safe": False},
            console_errors=[],
        )

    with pytest.raises(FusionUiSmokeFailure, match="viewport integrity"):
        run_fusion_ui_smoke(
            base_url="http://fusion.test",
            workspace_root=tmp_path,
            session_id="ui-smoke",
            request_json=fake_request,
            browser_driver=fake_browser_driver,
        )


def test_fusion_ui_smoke_requires_composer_action_on_react_app_route(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}

    def fake_browser_driver(config):
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="组学助手 Omics Assistant Scientific Workbench",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=False,
            artifact_preview_visible=False,
            composer_action_visible=False,
            console_errors=[],
        )

    with pytest.raises(FusionUiSmokeFailure, match="composer send/stop action"):
        run_fusion_ui_smoke(
            base_url="http://fusion.test",
            route_path="/app",
            workspace_root=tmp_path,
            session_id="ui-smoke-react",
            request_json=fake_request,
            browser_driver=fake_browser_driver,
        )


def test_react_ui_smoke_validates_structured_artifact_preview_selector():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("def _check_responsive_layouts", 1)[0]

    assert ".artifact-preview-table" in react_driver
    assert "gene,score" not in react_driver


def test_react_ui_smoke_waits_for_structured_artifact_preview_components():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")

    assert 'artifact-preview-table' in source
    assert 'artifact-preview-image' in source
    assert 'page.get_by_text("gene,score")' not in source
    assert 'get_by_text("gene", exact=True)' not in source
    assert 'get_by_text("score", exact=True)' not in source


def test_react_ui_smoke_does_not_depend_on_fixed_marker_filename():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("def _check_responsive_layouts", 1)[0]

    assert 'page.get_by_text("markers.csv")' not in react_driver
    assert "_artifact_preview_button_locator(page)" in react_driver


def test_react_ui_smoke_requires_refresh_restore_for_session_state(tmp_path):
    def fake_request(method: str, path: str, body: dict | None = None):
        if method == "GET" and path == "/health":
            return 200, {"status": "ok"}
        return 200, {"id": body["session_id"], "workspace_path": body["workspace_path"]}

    def fake_browser_driver(config):
        return FusionUiSmokeResult(
            session_id=config.session_id,
            page_title="组学助手 Omics Assistant Scientific Workbench",
            cockpit_visible=True,
            upload_visible=True,
            replay_visible=True,
            message_event_visible=True,
            artifact_visible=True,
            artifact_preview_visible=True,
            executor_capabilities_visible=True,
            refresh_restored=False,
            console_errors=[],
        )

    with pytest.raises(FusionUiSmokeFailure, match="refresh restore"):
        run_fusion_ui_smoke(
            base_url="http://fusion.test",
            route_path="/app",
            workspace_root=tmp_path,
            session_id="ui-smoke-refresh",
            include_artifact=True,
            request_json=fake_request,
            browser_driver=fake_browser_driver,
        )


def test_react_ui_smoke_targets_omics_assistant_logo_not_cancer_heading():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("def _check_responsive_layouts", 1)[0]

    assert 'aria-label={`${productName} logo`}' in Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    assert 'name="组学助手"' in react_driver
    assert 'page.get_by_role("heading", name="组学助手", exact=True)' in react_driver
    assert "Cancer Multi-omics Agent" not in react_driver


def test_react_ui_smoke_initializes_refresh_restore_without_artifact_branch():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("with sync_playwright()", 1)[0]

    assert "refresh_restored = True" in react_driver


def test_react_ui_smoke_does_not_block_on_live_assistant_completion():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("def _check_responsive_layouts", 1)[0]

    assert "wait_for_function" not in react_driver
    assert "text.includes('assistant')" not in react_driver


def test_react_ui_smoke_retries_artifact_preview_button_after_async_artifact_render():
    source = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")
    react_driver = source.split("def _playwright_react_app_driver", 1)[1].split("def _check_responsive_layouts", 1)[0]
    artifact_tree = Path("services/fusion_web/src/components/artifacts/ArtifactTree.tsx").read_text(encoding="utf-8")

    assert "def _click_first_artifact_preview_button" in source
    assert "_click_first_artifact_preview_button(page, timeout_ms=config.timeout_ms)" in react_driver
    assert "#artifact-tree" in source
    assert "data-testid=\"artifact-row\"" in artifact_tree
    assert "data-testid=\"artifact-preview-button\"" in artifact_tree
    assert "row.hover" not in source
    assert "force=True" in source
    assert "button[aria-label^=\"预览\"]" in source
    assert 'button[aria-label^="Preview"]' in source
    assert '[data-testid="artifact-preview-button"]' in source
    assert "page.wait_for_timeout(250)" in source
    assert "last_error" in source
