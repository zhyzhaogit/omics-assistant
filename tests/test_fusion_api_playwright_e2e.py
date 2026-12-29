from __future__ import annotations

import re
import socket
import subprocess
import sys
import textwrap
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytestmark = pytest.mark.e2e

playwright = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _launch_browser(p):
    launch_args = ["--no-proxy-server"]
    try:
        return p.chromium.launch(headless=True, args=launch_args)
    except Exception:
        for candidate in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
            if Path(candidate).is_file():
                return p.chromium.launch(headless=True, executable_path=candidate, args=launch_args)
        pytest.skip("Playwright Chromium/Chrome binary is not installed")


@contextmanager
def _running_fusion_app(tmp_path: Path, module_name: str, app_source: str):
    dist_index = Path("services/fusion_web/dist/index.html")
    if not dist_index.is_file():
        pytest.skip("services/fusion_web/dist is not built")

    port = _free_port()
    app_file = tmp_path / f"{module_name}.py"
    app_file.write_text(textwrap.dedent(app_source), encoding="utf-8")
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)
    env = dict(__import__("os").environ)
    env["BIOMNI_FUSION_DB_PATH"] = ""
    env["BIOMNI_WORKSPACE_ROOT"] = str(workspace_dir)
    env["BIOMNI_ALLOW_MEMORY_STORAGE"] = "1"
    env["BIOMNI_AUTH_MODE"] = "disabled"
    env["BIOMNI_ALLOW_REGISTER"] = ""
    env["BIOMNI_COOKIE_SECURE"] = ""
    env["PYTHONPATH"] = str(Path.cwd())
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            f"{module_name}:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            raise AssertionError(f"Fusion E2E server {module_name} did not start on port {port}")
        yield port
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def _attach_error_listeners(page) -> tuple[list[str], list[str]]:
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on(
        "console",
        lambda msg: console_errors.append(f"{msg.type}: {msg.text}") if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    return console_errors, page_errors


def _assert_no_horizontal_overflow(page, label: str) -> None:
    metrics = page.evaluate(
        """() => ({
            scrollWidth: document.documentElement.scrollWidth,
            innerWidth: window.innerWidth,
            bodyScrollWidth: document.body ? document.body.scrollWidth : 0,
        })"""
    )
    assert metrics["scrollWidth"] <= metrics["innerWidth"], (
        f"Horizontal overflow at {label}: scrollWidth={metrics['scrollWidth']} > innerWidth={metrics['innerWidth']}"
    )
    assert metrics["bodyScrollWidth"] <= metrics["innerWidth"], (
        f"Body horizontal overflow at {label}: bodyScrollWidth={metrics['bodyScrollWidth']} > innerWidth={metrics['innerWidth']}"
    )


def _open_clean_react_app(page, port: int) -> None:
    page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
    page.evaluate("localStorage.clear()")
    page.reload(wait_until="networkidle")
    expect(page.locator("#message-input")).to_be_visible(timeout=10000)


def test_fusion_react_app_study_hub_protocols_and_four_themes_are_console_clean(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-study-hub", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content=f"Hub answer: {message}")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_study_hub_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            expect(page.get_by_test_id("study-hub-asset-bar")).to_be_visible(timeout=5000)
            expect(page.get_by_test_id("study-hub-tab-explore")).to_be_visible(timeout=5000)
            page.get_by_test_id("study-hub-tab-guided").click()
            expect(page.get_by_test_id("guided-study-launchpad")).to_be_visible(timeout=5000)
            page.get_by_test_id("study-hub-tab-explore").click()

            for theme, mode in (("paper", "light"), ("paper", "dark"), ("slate", "light"), ("slate", "dark")):
                bg = page.evaluate(
                    """([themeName, colorMode]) => {
                        const root = document.documentElement;
                        root.classList.remove("theme-paper", "theme-slate", "light", "dark");
                        root.classList.add(`theme-${themeName}`, colorMode);
                        return getComputedStyle(document.body).backgroundColor;
                    }""",
                    [theme, mode],
                )
                assert bg and bg != "rgba(0, 0, 0, 0)"

            page.get_by_test_id("rail-protocols-button").click()
            expect(page.get_by_test_id("protocols-hub-page")).to_be_visible(timeout=5000)
            expect(page.get_by_test_id("protocol-card-dual_engine_consensus_deg")).to_be_visible(timeout=5000)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_delete_session_is_guarded_by_action_dialog_and_cancel_keeps_state(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-delete-guard", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content="Delete guard smoke complete.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_delete_guard_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            delete_requests: list[str] = []
            page.on(
                "request",
                lambda req: delete_requests.append(req.url) if req.method == "DELETE" else None,
            )
            _open_clean_react_app(page, port)

            task_prompt = "Guarded session delete test"
            page.locator("#message-input").fill(task_prompt)
            page.locator("#send-button").click()
            expect(page.locator("#center-pane").get_by_text("Delete guard smoke complete.")).to_be_visible(
                timeout=10000
            )

            session_item = page.locator("#session-list li").first
            expect(session_item).to_be_visible(timeout=5000)
            session_item.hover()
            menu_btn = session_item.get_by_role("button", name=re.compile("任务操作菜单|Task actions", re.I))
            expect(menu_btn).to_be_visible(timeout=5000)
            menu_btn.click()
            delete_btn = session_item.get_by_role(
                "button", name=re.compile(f"^(删除|Delete)\\s+{re.escape(task_prompt)}", re.I)
            )
            expect(delete_btn).to_be_visible(timeout=5000)
            delete_btn.click()

            dialog = page.get_by_test_id("action-dialog-backdrop")
            expect(dialog).to_be_visible(timeout=5000)
            dialog.get_by_role("button", name=re.compile("取消|Cancel", re.I)).click()
            expect(dialog).not_to_be_visible(timeout=5000)
            assert delete_requests == []
            expect(page.locator("#session-list li").first).to_be_visible(timeout=5000)

            session_item.hover()
            menu_btn.click()
            expect(delete_btn).to_be_visible(timeout=5000)
            delete_btn.click()
            expect(dialog).to_be_visible(timeout=5000)
            page.get_by_test_id("action-dialog-confirm").click()
            expect(dialog).not_to_be_visible(timeout=5000)
            assert any("/api/v1/sessions/" in url for url in delete_requests)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_project_create_rename_delete_controls_are_guarded(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-project-controls", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content="Project controls ready.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_project_controls_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            page.get_by_test_id("workspace-switcher-trigger").click()
            menu = page.get_by_test_id("workspace-switcher-menu")
            expect(menu).to_be_visible(timeout=5000)
            menu.locator("button").last.click()

            name_input = page.locator("#create-project-name")
            expect(name_input).to_be_visible(timeout=5000)
            name_input.fill("Cohort Study Alpha")
            name_input.locator("xpath=ancestor::form[1]").locator('button[type="submit"]').click()
            expect(page.get_by_test_id("workspace-switcher-trigger")).to_contain_text(
                "Cohort Study Alpha", timeout=5000
            )

            settings_btn = page.get_by_role("button", name=re.compile("项目设置|Project settings", re.I))
            settings_btn.click()
            edit_input = page.locator("#edit-project-name")
            expect(edit_input).to_be_visible(timeout=5000)
            edit_input.fill("Cohort Study Renamed")
            edit_input.locator("xpath=ancestor::form[1]").locator('button[type="submit"]').click()
            expect(page.get_by_test_id("workspace-switcher-trigger")).to_contain_text(
                "Cohort Study Renamed", timeout=5000
            )

            settings_btn.click()
            expect(page.locator("#edit-project-name")).to_be_visible(timeout=5000)
            page.locator("#edit-project-name").locator("xpath=ancestor::form[1]").get_by_role(
                "button", name=re.compile("删除项目|Delete project", re.I)
            ).click()

            dialog = page.get_by_test_id("action-dialog-backdrop")
            expect(dialog).to_be_visible(timeout=5000)
            dialog.get_by_role("button", name=re.compile("取消|Cancel", re.I)).click()
            expect(dialog).not_to_be_visible(timeout=5000)
            expect(page.get_by_test_id("workspace-switcher-trigger")).to_contain_text(
                "Cohort Study Renamed", timeout=5000
            )

            page.locator("#edit-project-name").locator("xpath=ancestor::form[1]").get_by_role(
                "button", name=re.compile("删除项目|Delete project", re.I)
            ).click()
            expect(dialog).to_be_visible(timeout=5000)
            page.get_by_test_id("action-dialog-confirm").click()
            expect(page.get_by_test_id("workspace-switcher-trigger")).not_to_contain_text(
                "Cohort Study Renamed", timeout=5000
            )

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_replay_link_is_created_from_share_modal(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-replay", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="trace", session_id=session_id, content="Replay trace.", metadata={"phase":"test"})
            yield AgentEvent(type="final_answer", session_id=session_id, content="Replay smoke complete.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_replay_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            page.locator("#message-input").fill("Run React replay Playwright E2E")
            page.locator("#send-button").click()
            expect(page.locator("#center-pane").get_by_text("Replay smoke complete.")).to_be_visible(timeout=10000)

            page.get_by_role("button", name=re.compile("^分享$|^Share$", re.I)).click()
            create_btn = page.locator("#create-replay-button")
            expect(create_btn).to_be_visible(timeout=5000)
            create_btn.click()

            replay_link = page.locator("#replay-link")
            expect(replay_link).to_be_visible(timeout=5000)
            href = replay_link.get_attribute("href")
            assert href and "/replay/share-" in href and href.endswith("/view")

            page.goto(href, wait_until="networkidle")
            expect(page.get_by_text("Replay smoke complete.", exact=True)).to_be_visible(timeout=5000)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_restores_active_session_history_and_plan_trace_focus_after_reload(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-history-restore", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(
                type="plan_created",
                session_id=session_id,
                content="Plan created.",
                metadata={"steps": [{"id": "step-qc", "title": "Inspect uploaded inputs"}]},
            )
            yield AgentEvent(
                type="plan_step_started",
                session_id=session_id,
                content="Inspect uploaded inputs started.",
                metadata={"step_id": "step-qc"},
            )
            yield AgentEvent(
                type="tool_call_started",
                session_id=session_id,
                content="print('Inspect uploaded inputs')",
                metadata={"tool_name": "run_python_repl", "step_id": "step-qc", "tool_call_id": "call-qc-1"},
            )
            yield AgentEvent(
                type="tool_result",
                session_id=session_id,
                content="QC check passed on 12 samples.",
                metadata={"tool_name": "run_python_repl", "step_id": "step-qc", "tool_call_id": "call-qc-1"},
            )
            yield AgentEvent(
                type="plan_step_completed",
                session_id=session_id,
                content="Inspect uploaded inputs completed.",
                metadata={"step_id": "step-qc"},
            )
            yield AgentEvent(type="final_answer", session_id=session_id, content=f"React history answer: {message}")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_history_restore_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            page.locator("#message-input").fill("persist this react conversation")
            page.locator("#send-button").click()
            center_pane = page.locator("#center-pane")
            expect(center_pane.get_by_text("React history answer: persist this react conversation")).to_be_visible(
                timeout=10000
            )
            expect(page.locator("#plan-list").get_by_text("Inspect uploaded inputs")).to_be_visible(timeout=5000)

            page.reload(wait_until="networkidle")
            center_pane = page.locator("#center-pane")
            expect(center_pane.get_by_text("persist this react conversation", exact=True)).to_be_visible(timeout=5000)
            expect(center_pane.get_by_text("React history answer: persist this react conversation")).to_be_visible(
                timeout=5000
            )
            plan_step_btn = page.locator("#plan-list").get_by_role(
                "button", name=re.compile("Inspect uploaded inputs", re.I)
            )
            expect(plan_step_btn).to_be_visible(timeout=5000)
            plan_step_btn.click()
            expect(page.get_by_role("tab", name=re.compile("Inspect uploaded inputs", re.I))).to_be_visible(
                timeout=5000
            )
            page.get_by_role("button", name=re.compile("展开全部步骤|Expand all", re.I)).click()
            expect(center_pane.get_by_text("QC check passed on 12 samples.")).to_be_visible(timeout=5000)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_composer_arrow_keys_and_ctrl_enter_work(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-composer", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content=f"Ack: {message}")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_composer_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            composer = page.locator("#message-input")
            composer.fill("first reusable prompt")
            composer.press("Enter")
            expect(page.locator("#center-pane").get_by_text("Ack: first reusable prompt")).to_be_visible(timeout=10000)

            composer = page.locator("#message-input")
            composer.fill("line one")
            composer.press("Control+Enter")
            expect(composer).to_have_value("line one\n", timeout=5000)
            composer.type("line two")
            composer.press("Enter")
            expect(page.locator("#center-pane").get_by_text(re.compile(r"Ack:\s*line one\s+line two"))).to_be_visible(
                timeout=10000
            )
            expect(composer).to_have_value("", timeout=5000)

            composer.focus()
            composer.press("ArrowUp")
            expect(composer).to_have_value("line one\nline two", timeout=5000)
            composer.press("ArrowUp")
            expect(composer).to_have_value("first reusable prompt", timeout=5000)
            composer.press("ArrowDown")
            expect(composer).to_have_value("line one\nline two", timeout=5000)
            composer.press("ArrowDown")
            expect(composer).to_have_value("", timeout=5000)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_plan_approval_round_trip_is_persisted_and_console_clean(tmp_path):
    source = """
    import threading
    from omics_assistant.agent.events import AgentEvent, enter_plan_mode, todo_write
    from services.fusion_api.app.main import create_app

    _gate = threading.Event()

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-react-plan-approval", "workspace_path": workspace_path}

        def decide_plan_approval(self, session_id, run_id, approval_id, action, *, feedback=None):
            _gate.set()
            return {"accepted": True, "resumed": True}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield todo_write(
                {
                    "mode": "create",
                    "steps": [
                        {"title": "Inspect uploaded inputs", "status": "completed"},
                        {"title": "Run approved model", "status": "pending"},
                    ],
                },
                session_id=session_id,
            )
            yield enter_plan_mode(
                summary="Approve the reproducible analysis plan before execution.",
                steps=[
                    {"id": "todo-1", "title": "Inspect uploaded inputs", "status": "completed"},
                    {"id": "todo-2", "title": "Run approved model", "status": "pending"},
                ],
                approval_id="approval-react-e2e",
                plan_id="plan-react-e2e",
                session_id=session_id,
            )
            _gate.wait(timeout=15)
            yield AgentEvent(
                type="final_answer",
                session_id=session_id,
                content="Approved workflow resumed and completed.",
            )
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_react_plan_approval_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            page.locator("#message-input").fill("prepare an approval-gated workflow")
            page.locator("#send-button").click()

            approval_card = page.get_by_test_id("plan-approval-card")
            expect(approval_card.get_by_text("Approve the reproducible analysis plan before execution.")).to_be_visible(
                timeout=10000
            )
            expect(approval_card.get_by_text("Inspect uploaded inputs")).to_be_visible(timeout=5000)
            expect(approval_card.get_by_text("Run approved model")).to_be_visible(timeout=5000)

            page.get_by_test_id("plan-approval-approve-btn").click()
            expect(page.locator("#center-pane").get_by_text("Approved workflow resumed and completed.")).to_be_visible(
                timeout=10000
            )

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_all_lazy_routes_zero_pageerror_and_zero_overflow_at_1440_and_1024(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-lazy-routes", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content=f"Lazy route answer: {message}")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_lazy_routes_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            # Create a real task so /tasks and /tasks/:taskId render live records.
            page.locator("#message-input").fill("Lazy route smoke analysis")
            page.locator("#send-button").click()
            expect(
                page.locator("#center-pane").get_by_text("Lazy route answer: Lazy route smoke analysis")
            ).to_be_visible(timeout=10000)
            task_url = page.url
            match = re.search(r"/app/projects/([^/]+)/tasks/([^/?#]+)", task_url)
            assert match, f"Expected task detail URL, got {task_url}"
            project_id, task_id = match.group(1), match.group(2)

            routes = [
                (
                    f"/app/projects/{project_id}",
                    lambda: expect(page.get_by_test_id("study-hub-asset-bar")).to_be_visible(timeout=10000),
                ),
                (
                    f"/app/projects/{project_id}/tasks",
                    lambda: expect(page.get_by_role("heading", level=1)).to_be_visible(timeout=10000),
                ),
                (
                    f"/app/projects/{project_id}/tasks/{task_id}",
                    lambda: expect(page.locator("#center-pane")).to_be_visible(timeout=10000),
                ),
                (
                    "/app/protocols",
                    lambda: expect(page.get_by_test_id("protocols-hub-page")).to_be_visible(timeout=10000),
                ),
                (
                    "/app/skills",
                    lambda: expect(page.get_by_role("heading", level=1)).to_be_visible(timeout=10000),
                ),
                (
                    "/app/settings",
                    lambda: expect(page.get_by_role("heading", level=1)).to_be_visible(timeout=10000),
                ),
            ]

            for width, height in ((1440, 900), (1024, 768)):
                page.set_viewport_size({"width": width, "height": height})
                for route_path, verify_ready in routes:
                    page.goto(f"http://127.0.0.1:{port}{route_path}", wait_until="networkidle")
                    verify_ready()
                    _assert_no_horizontal_overflow(page, f"{route_path}@{width}x{height}")

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_cmd_k_opens_lazy_search_modal_and_searches(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-cmd-k", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content="Searchable transcriptomics summary.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    with _running_fusion_app(tmp_path, "fusion_cmd_k_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            # Seed one task, then reload cleanly so SearchCommandModal starts unmounted/lazy.
            page.locator("#message-input").fill("CmdK Biomarker Cohort")
            page.locator("#send-button").click()
            expect(page.locator("#center-pane").get_by_text("Searchable transcriptomics summary.")).to_be_visible(
                timeout=10000
            )

            page.reload(wait_until="networkidle")
            expect(page.locator("#center-pane")).to_be_visible(timeout=10000)

            page.keyboard.press("Control+k")
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible(timeout=10000)

            search_input = dialog.locator("input")
            search_input.fill("CmdK")
            expect(dialog.get_by_text(re.compile("CmdK", re.I)).first).to_be_visible(timeout=5000)

            page.keyboard.press("Escape")
            expect(dialog).not_to_be_visible(timeout=5000)

            assert console_errors == []
            assert page_errors == []
            browser.close()


def test_fusion_react_app_file_upload_and_docked_table_preview(tmp_path):
    source = """
    from omics_assistant.agent.events import AgentEvent
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-upload-preview", "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files=None, **kwargs):
            yield AgentEvent(type="final_answer", session_id=session_id, content="Uploaded cohort acknowledged.")
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
    """
    sample_csv = tmp_path / "cohort_preview.csv"
    sample_csv.write_text("gene,log2FoldChange,padj\nBRCA1,2.45,0.0012\nTP53,-1.85,0.0041\n", encoding="utf-8")

    with _running_fusion_app(tmp_path, "fusion_upload_preview_e2e_app", source) as port:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = _attach_error_listeners(page)
            _open_clean_react_app(page, port)

            # Upload real CSV via composer hidden file input and submit prompt.
            file_input = page.locator("main form input[type='file']").first
            file_input.set_input_files(str(sample_csv))
            expect(page.get_by_text("cohort_preview.csv").first).to_be_visible(timeout=10000)

            page.locator("#message-input").fill("Inspect uploaded cohort_preview.csv")
            page.locator("#send-button").click()
            expect(page.locator("#center-pane").get_by_text("Uploaded cohort acknowledged.")).to_be_visible(
                timeout=10000
            )

            # Expand Uploaded Inputs in right inspector and open the uploaded CSV in DockedFileViewer.
            right_pane = page.locator("#right-pane")
            expect(right_pane).to_be_visible(timeout=5000)
            inputs_toggle = right_pane.get_by_role("button", name=re.compile("上传|输入|Uploaded|Input", re.I)).first
            expect(inputs_toggle).to_be_visible(timeout=5000)
            inputs_toggle.click()

            uploaded_btn = right_pane.get_by_role("button", name=re.compile("cohort_preview\\.csv")).first
            expect(uploaded_btn).to_be_visible(timeout=5000)
            uploaded_btn.click()

            viewer = page.get_by_test_id("docked-file-viewer")
            expect(viewer).to_be_visible(timeout=10000)
            expect(viewer.get_by_text("BRCA1")).to_be_visible(timeout=10000)
            expect(viewer.get_by_text("TP53")).to_be_visible(timeout=5000)

            _assert_no_horizontal_overflow(page, "upload-preview@1440x900")
            page.set_viewport_size({"width": 1024, "height": 768})
            _assert_no_horizontal_overflow(page, "upload-preview@1024x768")

            assert console_errors == []
            assert page_errors == []
            browser.close()


@pytest.fixture
def conversation_page(tmp_path):
    source = """
    import os
    from pathlib import Path
    from uuid import uuid4

    from omics_assistant.agent.events import AgentEvent, artifact_created
    from services.fusion_api.app.main import create_app

    class BrowserRuntimeClient:
        def create_session(self, *, workspace_path=None, session_id=None, **kwargs):
            return {"session_id": session_id or "sess-" + uuid4().hex, "workspace_path": workspace_path}

        def stream_message(self, session_id, message, *, files, run_id, **kwargs):
            if message.startswith(("Calculate", "Inventory")):
                meta = {"run_id": run_id, "action_id": "act-1", "language": "python", "profile_id": "python"}
                yield AgentEvent(type="execution_started", session_id=session_id, content="print(1+2)", metadata=meta)
                yield AgentEvent(
                    type="execution_completed", session_id=session_id, content="3",
                    metadata={**meta, "ok": True, "exit_code": 0, "stdout": "3", "stderr": "",
                              "timed_out": False, "cancelled": False, "environment": "Python 3.11.18"},
                )
            reply = f"Reply {run_id} for {message} with {', '.join(files) or 'no files'}"
            if message.startswith("Inventory"):
                path = Path(os.environ["BIOMNI_WORKSPACE_ROOT"]) / session_id / "inventory.csv"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"sample,value\\n{message.split()[-1]},3\\n", encoding="utf-8")
                yield artifact_created(
                    name=path.name, path=path.name, mime_type="text/csv", size_bytes=path.stat().st_size,
                    session_id=session_id, run_id=run_id,
                )
                reply += "\\n\\n`inventory.csv`"
            yield AgentEvent(type="final_answer", session_id=session_id, content=reply)
            yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

    app = create_app(runtime_client_factory=BrowserRuntimeClient)
    """
    with _running_fusion_app(tmp_path, "fusion_conversation_e2e_app", source) as port, sync_playwright() as p:
        browser = _launch_browser(p)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            _open_clean_react_app(page, port)
            yield page
        finally:
            browser.close()


def _attach_csv(page, name, value):
    with page.expect_response(
        lambda r: r.request.method == "POST" and urlsplit(r.url).path.endswith("/files/upload")
    ) as upload:
        page.locator("main form input[type=file]").first.set_input_files(
            {"name": name, "mimeType": "text/csv", "buffer": f"k,value\nsample,{value}\n".encode()}
        )
    assert upload.value.status == 201
    path = upload.value.json()["path"]
    expect(page.locator("main form").get_by_text(path, exact=True)).to_be_visible()
    return path


def _message_post(response):
    return response.request.method == "POST" and response.url.endswith("/messages")


def _expect_reply(page, response, message, attachment=None):
    assert response.ok
    run_id = response.headers["x-run-id"]
    reply = f"Reply {run_id} for {message} with {attachment or 'no files'}"
    expect(page.locator("#center-pane").get_by_text(reply, exact=True)).to_be_visible(timeout=10000)
    expect(page.locator("#send-button")).to_have_attribute("type", "submit")
    return run_id


def _send_turn(page, message, attachment=None):
    page.locator("#message-input").fill(message)
    with page.expect_response(_message_post) as sent:
        page.locator("#send-button").click()
    assert sent.value.request.post_data_json["files"] == ([attachment] if attachment else [])
    run_id = _expect_reply(page, sent.value, message, attachment)
    return sent.value.url.removesuffix("/messages"), run_id


def test_first_analysis_reviews_example_without_submitting_or_mixing_uploads(conversation_page):
    page = conversation_page
    page.set_viewport_size({"width": 390, "height": 844})
    editor = page.locator("#message-input")
    edit = page.get_by_test_id("example-edit")
    expect(edit).to_be_in_viewport(ratio=1)
    expect(page.get_by_test_id("onboarding-rna-seq-mini-card")).to_be_in_viewport(ratio=1)
    _assert_no_horizontal_overflow(page, "first-analysis")
    sent = []
    page.on("request", lambda req: sent.append(req) if req.method == "POST" and req.url.endswith("/messages") else None)
    with page.expect_file_chooser() as chooser:
        page.locator("main form").get_by_role("button", name=re.compile("上传文件|Attach file")).click()
    chooser.value.set_files({"name": "mine.csv", "mimeType": "text/csv", "buffer": b"x,y\n1,2\n"})
    expect(page.locator("main form").get_by_text("uploads/mine.csv")).to_be_visible()
    editor.fill("My draft")
    edit.click()
    dialog = page.get_by_test_id("action-dialog-backdrop")
    dialog.get_by_role("button", name=re.compile("取消|Cancel")).last.click()
    expect(editor).to_have_value("My draft")
    expect(page.locator("main form").get_by_text("uploads/mine.csv")).to_be_visible()
    edit.click()
    page.get_by_test_id("action-dialog-confirm").click()
    expect(page).to_have_url(re.compile(r"/tasks/[^/]+$"))
    expect(editor).to_have_value(re.compile(r"counts\.csv.*metadata\.csv"))
    assert not sent
    editor.fill("Compare the two example files")
    with page.expect_response(_message_post) as submitted:
        page.locator("#send-button").click()
    assert len(sent) == 1
    payload = submitted.value.request.post_data_json
    assert payload["message"] == "Compare the two example files"
    assert sorted(payload["files"]) == ["uploads/counts.csv", "uploads/metadata.csv"]
    _expect_reply(page, submitted.value, payload["message"], ", ".join(payload["files"]))


def test_fusion_react_app_home_uploads_isolate_same_filename_before_and_after_send(conversation_page):
    page = conversation_page
    home = page.url

    def check_csv(session_url, value):
        files = page.request.get(f"{session_url}/files").json()["files"]
        assert [item["name"] for item in files] == ["demo.csv"]
        content = page.request.get(f"{session_url}/files/{files[0]['id']}/content")
        assert content.ok
        assert content.body() == f"k,value\nsample,{value}\n".encode()

    first = _attach_csv(page, "demo.csv", 101)
    old_session, _ = _send_turn(page, "Inspect first", first)
    check_csv(old_session, 101)

    page.goto(home)
    second = _attach_csv(page, "demo.csv", 202)
    check_csv(old_session, 101)
    new_session, _ = _send_turn(page, "Inspect second", second)
    assert new_session != old_session
    check_csv(old_session, 101)
    check_csv(new_session, 202)


def test_fusion_react_app_history_opens_the_report_for_each_run(conversation_page):
    page = conversation_page
    session, first = _send_turn(page, "Calculate first")
    second_session, second = _send_turn(page, "Calculate second")
    assert second_session == session
    assert first != second

    page.reload()
    buttons = page.get_by_test_id("assistant-review-button")
    expect(buttons).to_have_count(2)
    for index, (run_id, question) in enumerate(((first, "Calculate first"), (second, "Calculate second"))):
        with page.expect_response(lambda r: urlsplit(r.url).path.endswith("/scientific-report")) as report:
            buttons.nth(index).click()
        url = urlsplit(report.value.url)
        assert url.path == f"{urlsplit(session).path}/scientific-report"
        assert parse_qs(url.query)["run_id"] == [run_id]
        assert report.value.ok
        stored = report.value.json()["report"]
        assert stored["run_id"] == run_id
        assert question in stored["title"]
        assert question in stored["markdown_content"]
        panel = page.get_by_test_id("scientific-report-panel")
        expect(panel.get_by_text(question, exact=True).first).to_be_visible()
        other = "Calculate second" if run_id == first else "Calculate first"
        expect(panel.get_by_text(other, exact=True)).to_have_count(0)

    page.locator("#message-input").fill("Next question")
    expect(page.get_by_test_id("composer-model-profile-select")).to_be_visible()
    _assert_send_button_reachable(page)
    _send_turn(page, "Next question")


def _assert_send_button_reachable(page):
    button = page.locator("#send-button")
    expect(button).to_be_enabled()
    assert button.evaluate(
        """button => {
            const form = button.form.getBoundingClientRect();
            const box = button.getBoundingClientRect();
            const center = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
            return box.width >= 36 && box.height >= 36 && box.left >= form.left && box.right <= form.right
              && box.top >= form.top && box.bottom <= form.bottom && button.contains(center);
        }"""
    )


def test_fusion_react_app_history_resolves_same_filename_by_run(conversation_page):
    page = conversation_page
    session, first = _send_turn(page, "Inventory alpha")
    second_session, second = _send_turn(page, "Inventory beta")
    assert session == second_session and first != second
    artifacts = page.request.get(f"{session}/artifacts").json()["artifacts"]
    snapshots = {item["path"].split("/")[1]: item["id"] for item in artifacts if item["name"] == "inventory.csv"}
    assert set(snapshots) == {first, second}
    page.reload()
    links = page.locator("#center-pane").get_by_test_id("artifact-file-pill")
    expect(links).to_have_count(2)
    viewer = page.get_by_test_id("docked-file-viewer")
    for index, (run_id, value) in enumerate(((first, "alpha"), (second, "beta"))):
        with page.expect_response(lambda r: urlsplit(r.url).path.endswith("/preview")) as preview:
            links.nth(index).click()
        assert preview.value.ok
        assert preview.value.url == f"{session}/artifacts/{snapshots[run_id]}/preview"
        expect(viewer.get_by_role("cell", name=value, exact=True)).to_be_visible()

    first_step = page.get_by_test_id("trace-accordion").first
    toggle = first_step.get_by_test_id("trace-accordion-toggle")
    expect(toggle).to_contain_text("产出 1 文件")
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
    first_step.locator("[data-step-id] > button").first.click()
    viewer.get_by_role("button", name="inventory.csv", exact=True).click()
    expect(viewer.get_by_role("cell", name="alpha", exact=True)).to_be_visible()
    for run_id in (first, second):
        expect(viewer.get_by_role("tab", name=f"inventory.csv #{run_id[-8:]}", exact=True)).to_be_visible()
    original = next(item for item in artifacts if item["id"] == snapshots[first])
    viewer.get_by_test_id("viewer-ask-about-button").click()
    anchor = page.get_by_test_id("artifact-anchor-chip")
    expect(anchor).to_have_attribute("title", original["path"])
    expect(anchor).to_contain_text(f"#{first[-8:]}")
    page.locator("#message-input").fill("Check the earlier table")
    with page.expect_response(_message_post) as follow_up:
        page.locator("#send-button").click()
    assert follow_up.value.ok
    assert follow_up.value.request.post_data_json["files"] == [original["path"]]
    run_id = follow_up.value.headers["x-run-id"]
    expect(page.locator("#center-pane")).to_contain_text(f"Reply {run_id}", timeout=10000)
    run = page.request.get(f"{session}/runs/{run_id}").json()["run"]
    (bound,) = run["metadata"]["input_context"]["inputs"]
    assert (bound["id"], bound["sha256"]) == (original["id"], original["sha256"])


def test_fusion_react_app_plain_chat_has_no_review_button(conversation_page):
    page = conversation_page
    _, run_id = _send_turn(page, "Hello")
    review = page.get_by_test_id("assistant-review-button")
    expect(review).to_have_count(0)
    page.reload()
    expect(page.locator("#center-pane").get_by_text(f"Reply {run_id}")).to_be_visible()
    expect(review).to_have_count(0)


def test_fusion_react_app_retry_uses_original_attachment_and_preserves_unsent_draft(conversation_page):
    page = conversation_page
    original = "Inspect original"
    first_file = _attach_csv(page, "original.csv", 101)
    session, first_run = _send_turn(page, original, first_file)
    later_file = _attach_csv(page, "later.csv", 202)
    later_session, _ = _send_turn(page, "Inspect later", later_file)
    assert later_session == session

    page.reload()
    retries = page.locator('button[aria-label="重新运行"]')
    expect(retries).to_have_count(2)
    draft = page.locator("#message-input")
    draft.fill("Unsent draft")
    draft_file = _attach_csv(page, "draft.csv", 303)
    with page.expect_response(_message_post) as retry:
        retries.first.click()
    assert retry.value.url == f"{session}/messages"
    assert retry.value.request.post_data_json == {"message": original, "files": [], "retry_run_id": first_run}
    assert _expect_reply(page, retry.value, original, first_file) != first_run
    expect(draft).to_have_value("Unsent draft")
    expect(page.get_by_test_id("remove-pending-attachment")).to_have_count(1)
    expect(page.locator("main form").get_by_text(draft_file, exact=True)).to_be_visible()
