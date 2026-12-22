from __future__ import annotations

import re
import socket
import subprocess
import sys
import textwrap
import time

import pytest

pytestmark = pytest.mark.e2e

playwright = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_fusion_shadow_ui_streams_success_and_failure_paths_with_playwright(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-e2e", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    if "fail" in message.lower():
                        yield AgentEvent(type="error", session_id=session_id, content="Runtime unavailable", metadata={"error_code":"runtime_error"})
                        yield AgentEvent(type="failure_converged", session_id=session_id, content="Repeated runtime_error occurred 3 times.", metadata={"error_code":"runtime_error", "fingerprint":"fp-e2e", "count":3, "recommendation":"Stop retrying this exact path; inspect configuration, credentials, network, or tool availability."})
                        yield AgentEvent(type="done", session_id=session_id, metadata={"ok": False})
                        return
                    yield AgentEvent(type="plan_created", session_id=session_id, content="Plan created.", metadata={"steps":[{"id":"step-qc", "title":"Check best practices"}, {"id":"step-plot", "title":"Create output plot"}]})
                    yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="plan_step_completed", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="retrieval_started", session_id=session_id, content="Retrieving tools.", metadata={"kind":"tools"})
                    yield AgentEvent(type="retrieval_completed", session_id=session_id, content="Retrieved 1 tools item(s).", metadata={"kind":"tools", "count":1})
                    yield AgentEvent(type="execution_completed", session_id=session_id, metadata={"language":"python", "exit_code":0, "timed_out":False, "ok":True})
                    yield AgentEvent(type="artifact_created", session_id=session_id, metadata={"name":"plot.png", "path":"results/figures/plot.png", "mime_type":"image/png", "size_bytes":8})
                    yield AgentEvent(type="final_answer", session_id=session_id, content=f"E2E complete for: {message}")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

            page.goto(f"http://127.0.0.1:{port}/legacy", wait_until="networkidle")
            expect(page.get_by_role("heading", name="Cancer spatial multi-omics dashboard")).to_be_visible()
            page.locator("#message-input").fill("Run Playwright E2E")
            page.locator("#send-button").click()
            expect(page.locator("#plan-list")).to_contain_text("Check best practices", timeout=5000)
            expect(page.locator("#plan-list")).to_contain_text("completed", timeout=5000)
            plan_task = page.get_by_role("button", name=re.compile("Focus task Check best practices", re.I))
            expect(plan_task).to_be_visible(timeout=5000)
            plan_task.click()
            expect(page.locator(".event-card.is-focused")).to_have_attribute("data-step-id", "step-qc", timeout=5000)
            expect(page.locator(".event-title", has_text="Plan created").nth(0)).to_be_visible(timeout=5000)
            expect(page.locator("#event-stream")).to_contain_text("Retrieval started", timeout=5000)
            expect(page.locator(".event-title", has_text="Execution completed").nth(0)).to_be_visible(timeout=5000)
            expect(page.locator("#event-stream")).to_contain_text("Artifact", timeout=5000)
            expect(page.get_by_text("E2E complete for: Run Playwright E2E")).to_be_visible(timeout=5000)
            expect(page.locator("#artifact-tree")).to_contain_text("figures", timeout=5000)
            expect(page.locator("#artifact-tree")).to_contain_text("plot.png", timeout=5000)
            expect(page.locator("#connection-status")).to_have_text("Ready")
            page.locator("#create-replay-button").click()
            expect(page.locator("#replay-link")).to_contain_text("/replay/share-", timeout=5000)
            expect(page.locator("#replay-link")).to_contain_text("/view", timeout=5000)

            page.goto(f"http://127.0.0.1:{port}/legacy", wait_until="networkidle")
            page.locator("#message-input").fill("fail this path")
            page.locator("#send-button").click()
            expect(page.locator(".event-title", has_text="Error").nth(0)).to_be_visible(timeout=5000)
            expect(page.locator(".event-title", has_text="Failure converged").nth(0)).to_be_visible(timeout=5000)
            expect(page.get_by_text("Stop retrying this exact path")).to_be_visible(timeout=5000)
            expect(page.locator("#connection-status")).to_have_text("Needs attention")

            assert console_errors == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_shadow_ui_delete_archive_controls_are_guarded_and_console_clean(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_delete_archive_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-delete-archive-e2e", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="plan_created", session_id=session_id, content="Plan created.", metadata={"steps":[{"id":"step-qc", "title":"Check best practices"}, {"id":"step-plot", "title":"Create output plot"}]})
                    yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="plan_step_completed", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content="Delete/archive smoke complete.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_delete_archive_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion delete/archive E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            dialogs: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept()))

            page.goto(f"http://127.0.0.1:{port}/legacy", wait_until="networkidle")
            page.locator("#message-input").fill("Run delete/archive Playwright E2E")
            page.locator("#send-button").click()
            expect(page.locator("#plan-list")).to_contain_text("Check best practices", timeout=5000)
            expect(page.get_by_text("Delete/archive smoke complete.")).to_be_visible(timeout=5000)

            page.route(re.compile(r".*/api/v1/sessions/[^/]+/tasks/[^/]+$"), lambda route: route.fulfill(status=204))
            page.route(re.compile(r".*/api/v1/sessions/[^/]+$"), lambda route: route.fulfill(status=204))
            archive_button = page.get_by_role("button", name=re.compile("archive.*Check best practices", re.I))
            expect(archive_button).to_be_visible(timeout=5000)
            archive_button.click()
            expect(page.locator("#plan-list")).not_to_contain_text("Check best practices", timeout=5000)

            delete_session_button = page.get_by_role("button", name=re.compile("delete.*session", re.I))
            expect(delete_session_button).to_be_visible(timeout=5000)
            delete_session_button.click()
            expect(page.locator("#session-list")).not_to_contain_text("sess-delete-archive-e2e", timeout=5000)

            assert dialogs, "delete/archive controls must require confirmation before destructive cleanup"
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_delete_archive_controls_are_guarded_and_console_clean(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_delete_archive_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-delete-archive", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="plan_created", session_id=session_id, content="Plan created.", metadata={"steps":[{"id":"step-qc", "title":"Check best practices"}, {"id":"step-plot", "title":"Create output plot"}]})
                    yield AgentEvent(type="plan_step_started", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="plan_step_completed", session_id=session_id, metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content="React delete/archive smoke complete.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_delete_archive_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React delete/archive E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            dialogs: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.accept()))
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("Run React delete/archive Playwright E2E")
            page.get_by_role("button", name="发送").click()
            expect(page.get_by_text("React delete/archive smoke complete.")).to_be_visible(timeout=5000)
            expect(page.get_by_text("Check best practices").first).to_be_visible(timeout=5000)

            task_row = page.get_by_role("button", name=re.compile("定位任务 Check best practices", re.I)).locator(
                "xpath=ancestor::li[1]"
            )
            task_row.hover()
            page.get_by_role("button", name=re.compile("归档 Check best practices", re.I)).click()
            expect(page.get_by_text("Check best practices")).not_to_be_visible(timeout=5000)

            task_title = "Run React delete/archive Playwright E2E"
            task_row = page.get_by_text(task_title).locator("xpath=ancestor::li[1]")
            task_row.hover()
            page.get_by_role("button", name=re.compile("删除 Run React", re.I)).click()
            expect(page.get_by_text(task_title)).not_to_be_visible(timeout=5000)

            assert any("归档任务" in message for message in dialogs)
            assert any("删除任务" in message for message in dialogs)
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_delete_archive_cancel_keeps_state(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_delete_archive_cancel_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-delete-archive-cancel", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="plan_created", session_id=session_id, content="Plan created.", metadata={"steps":[{"id":"step-qc", "title":"Check best practices"}]})
                    yield AgentEvent(type="final_answer", session_id=session_id, content="React cancel smoke complete.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_delete_archive_cancel_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React delete/archive cancel E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            requested_mutations: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.on(
                "request",
                lambda request: requested_mutations.append(request.url) if request.method == "DELETE" else None,
            )
            page.on("dialog", lambda dialog: dialog.dismiss())
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("Run React cancel Playwright E2E")
            page.get_by_role("button", name="发送").click()
            expect(page.get_by_text("React cancel smoke complete.")).to_be_visible(timeout=5000)
            expect(page.get_by_text("Check best practices").first).to_be_visible(timeout=5000)

            task_row = page.get_by_role("button", name=re.compile("定位任务 Check best practices", re.I)).locator(
                "xpath=ancestor::li[1]"
            )
            task_row.hover()
            page.get_by_role("button", name=re.compile("归档 Check best practices", re.I)).click()
            expect(page.get_by_text("Check best practices").first).to_be_visible(timeout=5000)

            task_title = "Run React cancel Playwright E2E"
            task_row = page.get_by_role("button", name=re.compile(task_title, re.I)).locator("xpath=ancestor::li[1]")
            task_row.hover()
            page.get_by_role("button", name=re.compile(f"删除 {re.escape(task_title)}", re.I)).click()
            expect(page.get_by_text(task_title).first).to_be_visible(timeout=5000)

            assert requested_mutations == []
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_project_create_rename_delete_controls_are_guarded(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_project_controls_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-project-controls", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="final_answer", session_id=session_id, content="Project controls ready.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_project_controls_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React project controls E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            dialog_actions = iter(["React Project Renamed", False, True])
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )

            def handle_dialog(dialog):
                action = next(dialog_actions)
                if action is False:
                    dialog.dismiss()
                elif action is True:
                    dialog.accept()
                else:
                    dialog.accept(str(action))

            page.on("dialog", handle_dialog)
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_role("button", name="新建项目").click()
            expect(page.get_by_text("新建组学助手项目")).to_be_visible(timeout=5000)

            project_row = page.get_by_text("新建组学助手项目").first.locator("xpath=ancestor::li[1]")
            project_row.hover()
            page.get_by_role("button", name=re.compile("重命名项目 新建组学助手项目", re.I)).click()
            expect(page.get_by_text("React Project Renamed")).to_be_visible(timeout=5000)

            renamed_row = page.get_by_text("React Project Renamed").first.locator("xpath=ancestor::li[1]")
            renamed_row.hover()
            page.get_by_role("button", name=re.compile("删除项目 React Project Renamed", re.I)).click()
            expect(page.get_by_text("React Project Renamed")).to_be_visible(timeout=5000)

            renamed_row.hover()
            page.get_by_role("button", name=re.compile("删除项目 React Project Renamed", re.I)).click()
            expect(page.get_by_text("React Project Renamed")).not_to_be_visible(timeout=5000)

            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_replay_link_is_created_from_artifact_panel(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_replay_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-replay", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="trace", session_id=session_id, content="Replay trace.", metadata={"phase":"test"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content="Replay smoke complete.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_replay_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React replay E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("Run React replay Playwright E2E")
            page.get_by_role("button", name="发送").click()
            expect(page.get_by_text("Replay smoke complete.")).to_be_visible(timeout=5000)

            page.get_by_role("button", name="分享", exact=True).click()
            replay_link = page.locator('a[href*="/replay/share-"][href$="/view"]').first
            expect(replay_link).to_be_visible(timeout=5000)
            href = replay_link.get_attribute("href")
            assert href and "/replay/share-" in href and href.endswith("/view")
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_shadow_ui_restores_active_session_history_after_reload(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_history_restore_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-history-restore", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="trace", session_id=session_id, content="History restore trace.", metadata={"phase":"test"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content=f"History answer: {message}")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_history_restore_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion history restore E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/legacy", wait_until="networkidle")
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")
            page.locator("#message-input").fill("persist this conversation")
            page.locator("#send-button").click()
            expect(page.get_by_text("History answer: persist this conversation")).to_be_visible(timeout=5000)

            page.reload(wait_until="networkidle")
            expect(page.locator("#event-stream").get_by_text("persist this conversation", exact=True)).to_be_visible(
                timeout=5000
            )
            expect(page.get_by_text("History answer: persist this conversation")).to_be_visible(timeout=5000)
            expect(page.locator("#event-stream")).to_contain_text("History restore trace", timeout=5000)
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_restores_active_session_history_after_reload(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_history_restore_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-history-restore", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="tool_call_started", session_id=session_id, content="React history restore trace.", metadata={"tool_name":"history_restore"})
                    yield AgentEvent(type="tool_result", session_id=session_id, content="React history restore trace.", metadata={"tool_name":"history_restore"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content=f"React history answer: {message}")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_history_restore_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React history restore E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("persist this react conversation")
            page.get_by_role("button", name="发送").click()
            center_pane = page.get_by_test_id("center-pane")
            expect(center_pane.get_by_text("React history answer: persist this react conversation")).to_be_visible(
                timeout=10000
            )

            page.reload(wait_until="networkidle")
            center_pane = page.get_by_test_id("center-pane")
            expect(
                center_pane.get_by_role("paragraph").filter(has_text=re.compile(r"^persist this react conversation$"))
            ).to_be_visible(timeout=5000)
            expect(center_pane.get_by_text("React history answer: persist this react conversation")).to_be_visible(
                timeout=5000
            )
            page.get_by_role("button", name=re.compile("显示轨迹", re.I)).click()
            page.get_by_role("button", name=re.compile("全部展开", re.I)).click()
            expect(center_pane.get_by_text("React history restore trace.")).to_be_visible(timeout=5000)
            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_task_focus_reveals_related_trace_context(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_task_focus_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-task-focus", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="plan_created", session_id=session_id, content="Plan created.", metadata={"steps":[{"id":"step-qc", "title":"Inspect uploaded inputs"}, {"id":"step-report", "title":"Summarize results"}]})
                    yield AgentEvent(type="plan_step_started", session_id=session_id, content="Inspect uploaded inputs started.", metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="plan_step_completed", session_id=session_id, content="Inspect uploaded inputs completed.", metadata={"step_id":"step-qc"})
                    yield AgentEvent(type="final_answer", session_id=session_id, content="Task focus smoke complete.")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_task_focus_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React task focus E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("run task focus smoke")
            page.get_by_role("button", name="发送").click()
            expect(page.get_by_text("Task focus smoke complete.")).to_be_visible(timeout=5000)
            expect(page.get_by_role("button", name=re.compile("显示轨迹", re.I))).to_be_visible(timeout=5000)
            expect(page.get_by_text("Inspect uploaded inputs completed.")).not_to_be_visible()

            page.get_by_role("button", name=re.compile("定位任务 Inspect uploaded inputs", re.I)).click()
            focused_trace = page.locator('[data-step-id="step-qc"]').first
            expect(focused_trace).to_be_visible(timeout=5000)
            expect(focused_trace).to_have_class(re.compile("ring-1"), timeout=5000)
            expect(page.get_by_text("Inspect uploaded inputs completed.")).to_be_visible(timeout=5000)

            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_composer_arrow_keys_recall_prompt_history(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_composer_history_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-composer-history", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="final_answer", session_id=session_id, content=f"History ack: {message}")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_composer_history_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React composer history E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            composer = page.get_by_label("组学助手指令输入框")
            composer.fill("first reusable prompt")
            composer.press("Enter")
            expect(page.get_by_text("History ack: first reusable prompt")).to_be_visible(timeout=5000)

            composer.fill("second reusable prompt")
            composer.press("Enter")
            expect(page.get_by_text("History ack: second reusable prompt")).to_be_visible(timeout=5000)

            composer.focus()
            composer.press("ArrowUp")
            expect(composer).to_have_value("second reusable prompt", timeout=5000)
            composer.press("ArrowUp")
            expect(composer).to_have_value("first reusable prompt", timeout=5000)
            composer.press("ArrowDown")
            expect(composer).to_have_value("second reusable prompt", timeout=5000)
            composer.press("ArrowDown")
            expect(composer).to_have_value("", timeout=5000)

            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_composer_enter_sends_and_ctrl_enter_keeps_newline(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_composer_enter_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-composer-enter", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield AgentEvent(type="final_answer", session_id=session_id, content=f"Enter ack: {message}")
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_composer_enter_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React composer enter E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            composer = page.get_by_label("组学助手指令输入框")
            composer.fill("line one")
            composer.press("Control+Enter")
            expect(composer).to_have_value("line one\n", timeout=5000)
            expect(page.get_by_text("Enter ack: line one")).not_to_be_visible()

            composer.type("line two")
            composer.press("Enter")
            expect(page.get_by_text("Enter ack: line one\nline two")).to_be_visible(timeout=5000)
            expect(composer).to_have_value("", timeout=5000)

            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_fusion_react_app_plan_approval_round_trip_is_persisted_and_console_clean(tmp_path):
    port = _free_port()
    app_file = tmp_path / "fusion_react_plan_approval_e2e_app.py"
    app_file.write_text(
        textwrap.dedent(
            """
            from biomni.agent.events import AgentEvent, enter_plan_mode, todo_write
            from services.fusion_api.app.main import create_app

            class BrowserRuntimeClient:
                def create_session(self, *, workspace_path=None, session_id=None):
                    return {"session_id": session_id or "sess-react-plan-approval", "workspace_path": workspace_path}

                def stream_message(self, session_id, message, *, files=None):
                    yield todo_write(
                        {"mode":"create", "steps":[{"title":"Inspect uploaded inputs", "status":"completed"}, {"title":"Run approved model", "status":"pending"}]},
                        session_id=session_id,
                    )
                    yield enter_plan_mode(
                        summary="Approve the reproducible analysis plan before execution.",
                        steps=[{"id":"todo-1", "title":"Inspect uploaded inputs", "status":"completed"}, {"id":"todo-2", "title":"Run approved model", "status":"pending"}],
                        approval_id="approval-react-e2e",
                        plan_id="plan-react-e2e",
                        session_id=session_id,
                    )
                    yield AgentEvent(type="done", session_id=session_id, metadata={"ok": True})

            app = create_app(runtime_client_factory=lambda: BrowserRuntimeClient())
            """
        )
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "--app-dir",
            str(tmp_path),
            "fusion_react_plan_approval_e2e_app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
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
            raise AssertionError("Fusion React plan approval E2E server did not start")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            console_problems: list[str] = []
            page.on(
                "console",
                lambda msg: (
                    console_problems.append(f"{msg.type}: {msg.text}") if msg.type in {"error", "warning"} else None
                ),
            )
            page.goto(f"http://127.0.0.1:{port}/app", wait_until="networkidle")
            expect(page.get_by_role("heading", name="组学助手", exact=True)).to_be_visible(timeout=5000)
            page.evaluate("localStorage.clear()")
            page.reload(wait_until="networkidle")

            page.get_by_label("组学助手指令输入框").fill("prepare an approval-gated workflow")
            page.get_by_role("button", name="发送").click()

            approval_card = page.get_by_label("计划审批待处理")
            expect(approval_card.get_by_text("Approve the reproducible analysis plan before execution.")).to_be_visible(
                timeout=5000
            )
            expect(page.get_by_text("Inspect uploaded inputs").first).to_be_visible(timeout=5000)
            expect(page.get_by_text("Run approved model").first).to_be_visible(timeout=5000)
            approval_card.get_by_role("button", name="批准", exact=True).click()
            expect(page.get_by_text("计划已批准")).to_be_visible(timeout=5000)

            assert console_problems == []
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=10)
