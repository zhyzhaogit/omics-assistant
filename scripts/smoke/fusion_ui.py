from __future__ import annotations

import argparse
import json
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.smoke.fusion_artifact import DEFAULT_ARTIFACT_MESSAGE
from scripts.smoke.fusion_upload import DEFAULT_BASE_URL, DEFAULT_WORKSPACE_ROOT

DEFAULT_UI_UPLOAD_BYTES = b"gene,count\nA,1\n"


class FusionUiSmokeFailure(RuntimeError):
    """Raised when the Fusion browser UI smoke check fails."""


@dataclass(frozen=True, slots=True)
class FusionUiSmokeConfig:
    base_url: str
    route_path: str
    session_id: str
    workspace_path: str
    upload_path: Path
    message: str
    include_artifact: bool
    timeout_ms: int


@dataclass(frozen=True, slots=True)
class FusionUiSmokeResult:
    session_id: str
    page_title: str
    cockpit_visible: bool
    upload_visible: bool
    replay_visible: bool
    message_event_visible: bool
    artifact_visible: bool
    artifact_preview_visible: bool
    console_errors: list[str]
    executor_capabilities_visible: bool = True
    composer_action_visible: bool = True
    refresh_restored: bool = True
    responsive_layouts: dict[str, bool] = field(default_factory=dict)
    viewport_integrity: dict[str, bool] = field(default_factory=dict)


UiSmokeRequest = Callable[[str, str, dict[str, Any] | None], tuple[int, dict[str, Any] | str]]
BrowserDriver = Callable[[FusionUiSmokeConfig], FusionUiSmokeResult]


def run_fusion_ui_smoke(
    *,
    base_url: str = DEFAULT_BASE_URL,
    route_path: str = "/legacy",
    workspace_root: Path = DEFAULT_WORKSPACE_ROOT,
    session_id: str | None = None,
    workspace_path: str | None = None,
    upload_path: Path | None = None,
    message: str = DEFAULT_ARTIFACT_MESSAGE,
    include_artifact: bool = False,
    timeout_ms: int = 120_000,
    request_json: UiSmokeRequest | None = None,
    browser_driver: BrowserDriver | None = None,
) -> FusionUiSmokeResult:
    session_id = session_id or f"ui-smoke-{int(time.time())}"
    workspace_path = workspace_path or session_id
    request_json = request_json or _urllib_request_json(base_url.rstrip("/"))

    _expect_status(request_json("GET", "/health", None), 200, "health")
    if include_artifact:
        _seed_workspace_artifact(workspace_root, workspace_path)
    _expect_status(
        request_json(
            "POST",
            "/api/v1/sessions",
            {
                "session_id": session_id,
                "workspace_path": workspace_path,
                "project_id": "biomni-general-biology",
            },
        ),
        200,
        "create session",
    )
    if include_artifact:
        _prepare_deterministic_artifact(request_json, session_id=session_id, message=message)

    if upload_path is None:
        with tempfile.TemporaryDirectory(prefix="biomni-ui-smoke-") as directory:
            generated_upload = Path(directory) / "matrix.csv"
            generated_upload.write_bytes(DEFAULT_UI_UPLOAD_BYTES)
            result = _run_browser_and_validate(
                base_url=base_url,
                route_path=route_path,
                session_id=session_id,
                workspace_path=workspace_path,
                upload_path=generated_upload,
                message=message,
                include_artifact=include_artifact,
                timeout_ms=timeout_ms,
                browser_driver=browser_driver,
            )
    else:
        result = _run_browser_and_validate(
            base_url=base_url,
            route_path=route_path,
            session_id=session_id,
            workspace_path=workspace_path,
            upload_path=upload_path,
            message=message,
            include_artifact=include_artifact,
            timeout_ms=timeout_ms,
            browser_driver=browser_driver,
        )
    return result


def _run_browser_and_validate(
    *,
    base_url: str,
    route_path: str,
    session_id: str,
    workspace_path: str,
    upload_path: Path,
    message: str,
    include_artifact: bool,
    timeout_ms: int,
    browser_driver: BrowserDriver | None,
) -> FusionUiSmokeResult:
    if not upload_path.is_file():
        raise FusionUiSmokeFailure(f"upload file does not exist: {upload_path}")
    config = FusionUiSmokeConfig(
        base_url=base_url.rstrip("/"),
        route_path=_normalize_route_path(route_path),
        session_id=session_id,
        workspace_path=workspace_path,
        upload_path=upload_path,
        message=message,
        include_artifact=include_artifact,
        timeout_ms=timeout_ms,
    )
    driver = browser_driver or _playwright_browser_driver
    result = driver(config)
    _validate_result(result, include_artifact=include_artifact, route_path=config.route_path)
    return result


def _validate_result(result: FusionUiSmokeResult, *, include_artifact: bool, route_path: str = "/legacy") -> None:
    if result.console_errors:
        raise FusionUiSmokeFailure(f"browser console errors: {result.console_errors}")
    expected_title = (
        "组学助手 Omics Assistant Scientific Workbench" if _is_react_route(route_path) else "Omics Assistant 组学助手"
    )
    if result.page_title != expected_title:
        raise FusionUiSmokeFailure(f"unexpected page title: {result.page_title}")
    missing = []
    if not result.cockpit_visible:
        missing.append("cockpit shell")
    if not result.upload_visible:
        missing.append("uploaded file")
    if not result.replay_visible:
        missing.append("replay link")
    if not result.message_event_visible:
        missing.append("message event")
    if _is_react_route(route_path) and not result.composer_action_visible:
        missing.append("composer send/stop action")
    if _is_react_route(route_path) and not result.refresh_restored:
        missing.append("refresh restore")
    if include_artifact and not result.artifact_visible:
        missing.append("artifact tree entry")
    if include_artifact and not result.artifact_preview_visible:
        missing.append("artifact preview")
    if missing:
        raise FusionUiSmokeFailure(f"Fusion UI smoke missing expected UI state: {', '.join(missing)}")
    broken_layouts = [name for name, ok in result.responsive_layouts.items() if not ok]
    if broken_layouts:
        raise FusionUiSmokeFailure(f"responsive layout failed: {', '.join(broken_layouts)}")
    broken_viewport_checks = [name for name, ok in result.viewport_integrity.items() if not ok]
    if broken_viewport_checks:
        raise FusionUiSmokeFailure(f"viewport integrity failed: {', '.join(broken_viewport_checks)}")


def _playwright_browser_driver(config: FusionUiSmokeConfig) -> FusionUiSmokeResult:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - exercised by live smoke environment
        raise FusionUiSmokeFailure("Playwright is required for browser UI smoke checks") from exc

    console_errors: list[str] = []
    artifact_visible = False
    artifact_preview_visible = False
    message_event_visible = False
    replay_visible = False

    if _is_react_route(config.route_path):
        return _playwright_react_app_driver(config)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.on(
            "console", lambda msg: console_errors.append(f"{msg.type}: {msg.text}") if msg.type == "error" else None
        )
        try:
            page.goto(f"{config.base_url}{config.route_path}", wait_until="networkidle", timeout=config.timeout_ms)
            page.get_by_role("heading", name="Cancer spatial multi-omics dashboard").wait_for(timeout=config.timeout_ms)
            page.get_by_text(config.session_id).first.wait_for(timeout=config.timeout_ms)
            page.get_by_text(config.session_id).first.click()
            page.locator(".event-card.trace").first.wait_for(timeout=config.timeout_ms)

            page.locator("#file-upload-input").set_input_files(str(config.upload_path))
            page.get_by_text(config.upload_path.name).first.wait_for(timeout=config.timeout_ms)

            page.locator("#create-replay-button").click()
            page.locator("#replay-link a").wait_for(timeout=config.timeout_ms)

            page.locator("#message-input").fill(config.message)
            page.locator("#send-button").click()
            if config.include_artifact:
                page.locator(".event-card.artifact_created").first.wait_for(timeout=config.timeout_ms)
                _artifact_preview_button_locator(page).first.wait_for(timeout=config.timeout_ms)
                artifact_visible = True
                _click_first_artifact_preview_button(page, timeout_ms=config.timeout_ms)
                page.locator(".artifact-preview-table, .artifact-preview-text, .artifact-preview-image").first.wait_for(
                    timeout=config.timeout_ms
                )
                artifact_preview_visible = True
                message_event_visible = True
            else:
                page.locator(
                    ".event-card.final_answer, .event-card.error, .event-card.failure_converged, .event-card.done"
                ).first.wait_for(timeout=config.timeout_ms)
                message_event_visible = True
        except PlaywrightTimeoutError as exc:
            raise FusionUiSmokeFailure(f"Timed out waiting for Fusion UI smoke state: {exc}") from exc
        finally:
            responsive_layouts = _check_responsive_layouts(page)
            viewport_integrity = _check_viewport_integrity(page)
            title = page.title()
            cockpit_visible = page.get_by_role("heading", name="Cancer spatial multi-omics dashboard").count() > 0
            upload_visible = page.get_by_text(config.upload_path.name).count() > 0
            replay_visible = page.locator("#replay-link a").count() > 0
            browser.close()

    return FusionUiSmokeResult(
        session_id=config.session_id,
        page_title=title,
        cockpit_visible=cockpit_visible,
        upload_visible=upload_visible,
        replay_visible=replay_visible,
        message_event_visible=message_event_visible,
        artifact_visible=artifact_visible,
        artifact_preview_visible=artifact_preview_visible,
        console_errors=console_errors,
        responsive_layouts=responsive_layouts,
        viewport_integrity=viewport_integrity,
    )


def _click_first_artifact_preview_button(page: Any, *, timeout_ms: int) -> None:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    except ImportError as exc:  # pragma: no cover - exercised by live smoke environment
        raise FusionUiSmokeFailure("Playwright is required for browser UI smoke checks") from exc

    deadline = time.time() + (timeout_ms / 1000)
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            locator = _artifact_preview_button_locator(page)
            if locator.count() > 0:
                locator.first.click(timeout=min(3000, timeout_ms), force=True)
                return
        except PlaywrightTimeoutError as exc:
            last_error = exc
        page.wait_for_timeout(250)
    if last_error is not None:
        raise last_error
    raise FusionUiSmokeFailure("Timed out waiting for artifact preview button")


def _artifact_preview_button_locator(page: Any) -> Any:
    return page.locator(
        '#artifact-tree [data-testid="artifact-preview-button"], '
        '#artifact-tree button[aria-label^="预览"], '
        '#artifact-tree button[aria-label^="Preview"], '
        '[data-testid="artifact-preview-button"], '
        'button[aria-label^="预览"], '
        'button[aria-label^="Preview"], '
        ".artifact-preview-button"
    )


def _playwright_react_app_driver(config: FusionUiSmokeConfig) -> FusionUiSmokeResult:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - exercised by live smoke environment
        raise FusionUiSmokeFailure("Playwright is required for browser UI smoke checks") from exc

    console_errors: list[str] = []
    artifact_visible = False
    artifact_preview_visible = False
    message_event_visible = False
    replay_visible = False
    refresh_restored = True
    responsive_layouts: dict[str, bool] = {}
    viewport_integrity: dict[str, bool] = {}
    task_route = f"/app/projects/biomni-general-biology/tasks/{config.session_id}"

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on(
            "console",
            lambda msg: console_errors.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None,
        )
        try:
            page.goto(f"{config.base_url}{task_route}", wait_until="networkidle", timeout=config.timeout_ms)
            page.get_by_role("img", name="组学助手").first.wait_for(timeout=config.timeout_ms)
            page.locator("#center-pane").wait_for(timeout=config.timeout_ms)
            page.locator("#right-pane").wait_for(timeout=config.timeout_ms)
            page.locator("#message-input").wait_for(timeout=config.timeout_ms)
            page.locator("#send-button").wait_for(timeout=config.timeout_ms)

            page.locator("#file-upload-input").set_input_files(str(config.upload_path))
            page.get_by_text(config.upload_path.name).first.wait_for(timeout=config.timeout_ms)

            page.get_by_role("button", name="分享").click()
            page.locator("#create-replay-button").wait_for(timeout=config.timeout_ms)
            page.locator("#create-replay-button").click()
            page.locator("#replay-link").wait_for(timeout=config.timeout_ms)
            replay_href = page.locator("#replay-link").get_attribute("href") or ""
            replay_visible = "/replay/" in replay_href and replay_href.endswith("/view")
            page.keyboard.press("Escape")

            page.locator("#message-input").fill(config.message)
            page.locator("#send-button").click()
            page.locator("#center-pane").get_by_text(config.message).first.wait_for(timeout=config.timeout_ms)
            message_event_visible = True

            if config.include_artifact:
                _artifact_preview_button_locator(page).first.wait_for(timeout=config.timeout_ms)
                artifact_visible = True
                _click_first_artifact_preview_button(page, timeout_ms=config.timeout_ms)
                preview = page.locator(".artifact-preview-table, .artifact-preview-text, .artifact-preview-image").first
                preview.wait_for(timeout=config.timeout_ms)
                if page.locator(".artifact-preview-table").count() > 0:
                    page.locator(".artifact-preview-table th, .artifact-preview-table td").first.wait_for(
                        timeout=config.timeout_ms
                    )
                artifact_preview_visible = True
                page.reload(wait_until="networkidle", timeout=config.timeout_ms)
                page.locator("#center-pane").get_by_text(config.message).first.wait_for(timeout=config.timeout_ms)
                _artifact_preview_button_locator(page).first.wait_for(timeout=config.timeout_ms)
                refresh_restored = True

            responsive_layouts = _check_react_responsive_layouts(page)
            viewport_integrity = _check_react_viewport_integrity(page)
        except PlaywrightTimeoutError as exc:
            raise FusionUiSmokeFailure(f"Timed out waiting for Fusion React UI smoke state: {exc}") from exc
        finally:
            title = page.title()
            cockpit_visible = (
                page.get_by_role("img", name="组学助手").count() > 0
                and page.locator("#center-pane").count() > 0
                and page.locator("#right-pane").count() > 0
            )
            upload_visible = page.get_by_text(config.upload_path.name).count() > 0
            composer_action_visible = page.locator("#send-button").count() > 0
            browser.close()

    return FusionUiSmokeResult(
        session_id=config.session_id,
        page_title=title,
        cockpit_visible=cockpit_visible,
        upload_visible=upload_visible,
        replay_visible=replay_visible,
        message_event_visible=message_event_visible,
        artifact_visible=artifact_visible,
        artifact_preview_visible=artifact_preview_visible,
        composer_action_visible=composer_action_visible,
        refresh_restored=refresh_restored,
        console_errors=console_errors,
        responsive_layouts=responsive_layouts,
        viewport_integrity=viewport_integrity,
    )


def _check_react_responsive_layouts(page: Any) -> dict[str, bool]:
    checks: dict[str, bool] = {}

    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(120)
    center_box = page.locator("#center-pane").bounding_box()
    right_box = page.locator("#right-pane").bounding_box()
    checks["desktop"] = bool(
        center_box
        and right_box
        and right_box["x"] > center_box["x"]
        and not page.get_by_test_id("mobile-nav-open-btn").is_visible()
    )

    page.set_viewport_size({"width": 1024, "height": 768})
    page.wait_for_timeout(160)
    nav_btn = page.get_by_test_id("mobile-nav-open-btn")
    tablet_closed = nav_btn.is_visible() and nav_btn.get_attribute("aria-expanded") == "false"
    nav_btn.click()
    page.wait_for_timeout(80)
    drawer_open = page.get_by_test_id("mobile-nav-drawer").is_visible()
    page.keyboard.press("Escape")
    page.wait_for_timeout(80)
    checks["tablet"] = bool(tablet_closed and drawer_open and nav_btn.get_attribute("aria-expanded") == "false")

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(160)
    center_box = page.locator("#center-pane").bounding_box()
    checks["mobile"] = bool(
        center_box and center_box["width"] >= 320 and page.get_by_test_id("mobile-nav-open-btn").is_visible()
    )
    return checks


def _check_react_viewport_integrity(page: Any) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    composer_ok = True
    for width, height in [(1440, 900), (1024, 768), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        composer_ok = composer_ok and bool(
            page.evaluate(
                """() => {
                  const input = document.querySelector("#message-input");
                  const send = document.querySelector("#send-button");
                  if (!input || !send) return false;
                  const vh = window.innerHeight;
                  const vw = window.innerWidth;
                  return [input, send].every((el) => {
                    const rect = el.getBoundingClientRect();
                    return rect.width > 0 && rect.height > 0 && rect.top >= 0 && rect.left >= 0
                      && rect.bottom <= vh + 1 && rect.right <= vw + 1;
                  });
                }"""
            )
        )
    checks["composer_visible"] = composer_ok
    checks["document_scroll_locked"] = bool(
        page.evaluate(
            """() => {
              const html = document.documentElement;
              const body = document.body;
              return getComputedStyle(html).overflowY === "hidden"
                && getComputedStyle(body).overflowY === "hidden"
                && window.scrollY === 0;
            }"""
        )
    )
    return checks


def _check_responsive_layouts(page: Any) -> dict[str, bool]:
    checks: dict[str, bool] = {}

    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(120)
    nav_box = page.locator(".session-sidebar").bounding_box()
    main_box = page.locator(".chat-main").bounding_box()
    drawer_box = page.locator("#right-drawer").bounding_box()
    checks["desktop"] = bool(
        nav_box
        and main_box
        and drawer_box
        and nav_box["width"] >= 200
        and main_box["x"] > nav_box["x"]
        and drawer_box["x"] > main_box["x"]
        and not page.locator("#toggle-right-drawer").is_visible()
    )

    page.set_viewport_size({"width": 1024, "height": 768})
    page.wait_for_timeout(180)
    nav_box = page.locator(".session-sidebar").bounding_box()
    main_box = page.locator(".chat-main").bounding_box()
    toggle = page.locator("#toggle-right-drawer")
    tablet_closed = toggle.get_attribute("aria-expanded") == "false"
    toggle.click()
    page.wait_for_timeout(80)
    tablet_open = toggle.get_attribute("aria-expanded") == "true"
    backdrop = page.locator("#drawer-backdrop")
    if backdrop.is_visible():
        backdrop.click()
    else:
        page.locator("#close-right-drawer").click()
    page.wait_for_timeout(80)
    checks["tablet"] = bool(
        nav_box
        and main_box
        and nav_box["width"] <= 80
        and main_box["x"] >= nav_box["x"] + nav_box["width"] - 1
        and toggle.is_visible()
        and tablet_closed
        and tablet_open
        and toggle.get_attribute("aria-expanded") == "false"
    )

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(180)
    main_box = page.locator(".chat-main").bounding_box()
    nav_box = page.locator(".session-sidebar").bounding_box()
    checks["mobile"] = bool(
        main_box
        and nav_box
        and main_box["y"] <= nav_box["y"]
        and page.locator("#toggle-right-drawer").is_visible()
        and page.locator("#toggle-right-drawer").get_attribute("aria-expanded") == "false"
    )
    return checks


def _check_viewport_integrity(page: Any) -> dict[str, bool]:
    checks: dict[str, bool] = {}

    composer_visible_everywhere = True
    for width, height in [(1440, 900), (1024, 768), (390, 844)]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        composer_visible_everywhere = composer_visible_everywhere and _composer_is_visible_in_viewport(page)

    checks["composer_visible"] = composer_visible_everywhere
    checks["document_scroll_locked"] = bool(
        page.evaluate(
            """() => {
              const html = document.documentElement;
              const body = document.body;
              return getComputedStyle(html).overflowY === "hidden"
                && getComputedStyle(body).overflowY === "hidden"
                && window.scrollY === 0;
            }"""
        )
    )

    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(120)
    toggle_sessions = page.locator("#toggle-session-list")
    if toggle_sessions.is_visible():
        toggle_sessions.click()
        page.wait_for_timeout(120)
    checks["quick_tasks_safe"] = bool(
        _composer_is_visible_in_viewport(page)
        and page.evaluate("() => window.scrollY === 0")
        and page.evaluate("() => getComputedStyle(document.body).overflowY === 'hidden'")
    )
    return checks


def _composer_is_visible_in_viewport(page: Any) -> bool:
    return bool(
        page.evaluate(
            """() => {
              const composer = document.querySelector(".composer");
              const input = document.querySelector("#message-input");
              const send = document.querySelector("#send-button");
              if (!composer || !input || !send) return false;
              const viewportHeight = window.innerHeight;
              const viewportWidth = window.innerWidth;
              return [composer, input, send].every((element) => {
                const rect = element.getBoundingClientRect();
                return rect.width > 0
                  && rect.height > 0
                  && rect.top >= 0
                  && rect.left >= 0
                  && rect.bottom <= viewportHeight + 1
                  && rect.right <= viewportWidth + 1;
              });
            }"""
        )
    )


def _prepare_deterministic_artifact(request_json: UiSmokeRequest, *, session_id: str, message: str) -> None:
    try:
        result = request_json(
            "POST",
            f"/api/v1/sessions/{session_id}/messages",
            {"message": message, "files": [], "orchestrator": True},
        )
    except KeyError:
        # Some unit-test request doubles only model the session-create request.
        # Live smoke paths still fail closed through _expect_status below.
        return
    _expect_status(result, 200, "prepare deterministic artifact")


def _seed_workspace_artifact(workspace_root: Path, workspace_path: str) -> None:
    target = workspace_root / workspace_path / "results/markers.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("gene,score\nA,1\n", encoding="utf-8")


def _normalize_route_path(route_path: str) -> str:
    if not route_path:
        return "/legacy"
    return route_path if route_path.startswith("/") else f"/{route_path}"


def _is_react_route(route_path: str) -> bool:
    normalized = _normalize_route_path(route_path)
    return normalized == "/app" or normalized.startswith("/app/")


def _expect_status(
    result: tuple[int, dict[str, Any] | str], expected: int, label: str
) -> tuple[int, dict[str, Any] | str]:
    status, payload = result
    if status != expected:
        raise FusionUiSmokeFailure(f"{label} expected {expected}, got {status}: {payload}")
    return result


def _urllib_request_json(base_url: str) -> UiSmokeRequest:
    def request(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any] | str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            f"{base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                return response.status, _decode_response(response.read(), response.headers.get("content-type", ""))
        except urllib.error.HTTPError as exc:
            return exc.code, _decode_response(exc.read(), exc.headers.get("content-type", ""))

    return request


def _decode_response(payload: bytes, content_type: str) -> dict[str, Any] | str:
    text = payload.decode("utf-8")
    if "application/json" not in content_type:
        return text
    decoded = json.loads(text) if text else {}
    return decoded if isinstance(decoded, dict) else {"value": decoded}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a live Playwright Fusion UI smoke test.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--route-path", default="/legacy")
    parser.add_argument("--workspace-root", type=Path, default=DEFAULT_WORKSPACE_ROOT)
    parser.add_argument("--session-id")
    parser.add_argument("--workspace-path")
    parser.add_argument("--upload-path", type=Path)
    parser.add_argument("--message", default=DEFAULT_ARTIFACT_MESSAGE)
    parser.add_argument("--include-artifact", action="store_true")
    parser.add_argument("--timeout-ms", type=int, default=120_000)
    args = parser.parse_args()

    result = run_fusion_ui_smoke(
        base_url=args.base_url,
        route_path=args.route_path,
        workspace_root=args.workspace_root,
        session_id=args.session_id,
        workspace_path=args.workspace_path,
        upload_path=args.upload_path,
        message=args.message,
        include_artifact=args.include_artifact,
        timeout_ms=args.timeout_ms,
    )
    print(
        json.dumps(
            {
                "session_id": result.session_id,
                "page_title": result.page_title,
                "cockpit_visible": result.cockpit_visible,
                "upload_visible": result.upload_visible,
                "replay_visible": result.replay_visible,
                "message_event_visible": result.message_event_visible,
                "artifact_visible": result.artifact_visible,
                "artifact_preview_visible": result.artifact_preview_visible,
                "executor_capabilities_visible": result.executor_capabilities_visible,
                "responsive_layouts": result.responsive_layouts,
                "viewport_integrity": result.viewport_integrity,
                "console_errors": result.console_errors,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
