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


def test_fusion_api_serves_legacy_shadow_chat_ui_shell():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/legacy")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Omics Assistant 组学助手" in response.text
    assert 'data-testid="fusion-chat-form"' in response.text
    assert "/ui/fusion.js" in response.text
    assert "/ui/fusion.css" in response.text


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
    assert '/app/assets/main.js' in index_response.text
    assert asset_response.status_code == 200
    assert 'console.log("fusion app")' in asset_response.text
    assert fallback_response.status_code == 200
    assert '/app/assets/main.js' in fallback_response.text


def test_fusion_ui_javascript_handles_agent_event_cards_and_sse():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/ui/fusion.js")

    assert response.status_code == 200
    assert "text/javascript" in response.headers["content-type"]
    script = response.text
    assert "/chat/sessions" in script
    assert "text/event-stream" in script
    for event_type in [
        "assistant_delta",
        "retrieval_started",
        "retrieval_completed",
        "tool_call_started",
        "tool_result",
        "execution_started",
        "execution_completed",
        "artifact_created",
        "final_answer",
        "error",
        "failure_converged",
    ]:
        assert event_type in script


def test_fusion_ui_javascript_accumulates_assistant_delta_into_single_live_card():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "liveAssistantCard" in script
    assert "function upsertAssistantDeltaCard" in script
    assert "state.liveAssistantCard" in script
    assert "state.liveAssistantContent" in script
    assert 'card.className = "event-card assistant_delta is-streaming"' in script
    assert "state.liveAssistantContent += content ?? \"\"" in script
    assert "upsertAssistantDeltaCard(event.content, event.metadata)" in script
    assert "state.liveAssistantCard = null" in script


def test_fusion_ui_css_exposes_biomni_lite_style_product_shell():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/ui/fusion.css")

    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert "--bg" in response.text
    assert ".event-card" in response.text
    assert ".artifact-list" in response.text


def test_fusion_api_serves_favicon_without_browser_console_404():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    response = client.get("/favicon.ico")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "Omics Assistant 组学助手" in response.text


def test_fusion_ui_shell_uses_biomni_lite_inspired_layout_sections():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert 'class="chat-shell"' in html
    assert 'class="session-sidebar"' in html
    assert 'class="chat-header"' in html
    assert 'class="chat-main"' in html
    assert 'class="right-drawer"' in html
    assert "Trace stream" in html
    assert "Executor boundary" in html


def test_fusion_ui_shell_exposes_quick_tasks_session_history():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert "Quick Tasks" in html
    assert 'id="session-list"' in html


def test_fusion_ui_javascript_loads_and_switches_session_history():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "loadSessions" in script
    assert "renderSessions" in script
    assert "/chat/sessions" in script
    assert "switchSession" in script


def test_fusion_ui_javascript_loads_session_detail_panels_when_switching_history():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "loadSessionDetails" in script
    assert "/files`" in script
    assert "/artifacts`" in script
    assert "/plan`" in script
    assert "state.files = Array.isArray" in script
    assert "state.artifacts = Array.isArray" in script
    assert "state.planSteps = Array.isArray" in script


def test_fusion_react_smoke_scopes_replay_button_to_right_pane():
    smoke = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")

    assert 'page.get_by_test_id("right-pane").get_by_role("button", name="复现").click()' in smoke
    assert 'page.get_by_role("button", name="复现").click()' not in smoke


def test_design_contract_documents_cancer_spatial_multiomics_cockpit_direction():
    design = Path("DESIGN.md").read_text()

    assert "Cancer" in design or "cancer" in design
    assert "spatial multi-omics" in design
    assert "professional scientific dashboard" in design
    assert "#F8FAFC" in design
    assert "#FFFFFF" in design
    assert "#F1F5F9" in design
    assert "#E2E8F0" in design
    assert "Build Omics Assistant around the upstream Biomni A1/Python runtime" in design


def test_fusion_ui_css_uses_light_scientific_dashboard_tokens():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    css = client.get("/ui/fusion.css").text

    assert "color-scheme: light" in css
    assert "--bg: #F8FAFC" in css
    assert "--surface-panel: #FFFFFF" in css
    assert "--surface-trace: #F1F5F9" in css
    assert "--border-subtle: #E2E8F0" in css
    assert "--text-primary: #0F172A" in css
    assert "--text-secondary: #475569" in css
    assert "--text-tertiary: #94A3B8" in css
    assert "--accent-brand: #334155" in css
    assert "--status-success: #166534" in css
    assert "--status-error: #991B1B" in css
    assert "box-shadow" not in css
    assert "radial-gradient" not in css
    assert "--nav-w: 240px" in css
    assert "--drawer-w: clamp(280px, 22vw, 320px)" in css
    assert "display: flex" in css
    assert ".session-sidebar {" in css and "flex: 0 0 var(--nav-w)" in css
    assert ".right-drawer {" in css and "flex: 0 0 var(--drawer-w)" in css
    assert ".chat-main {" in css and "flex: 1 1 auto" in css
    assert "--fs-sm: 13px" in css
    assert "--fs-base: 14px" in css
    assert "--fs-xs: 11px" in css
    assert "transform: scale" not in css


def test_fusion_ui_css_styles_execution_traces_plan_and_file_tree_for_dense_cockpit():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    css = client.get("/ui/fusion.css").text

    assert ".event-card::before" in css
    assert "width: 2px" in css
    assert ".event-meta" in css
    assert "JetBrains Mono" in css
    assert ".plan-step-title.completed" in css
    assert "text-decoration: line-through" in css
    assert ".plan-step-check" in css
    assert "border-radius: 4px" in css
    assert ".artifact-tree ul" in css
    assert "margin: 4px 0 0 12px" in css
    assert ".artifact-list li:hover" in css
    assert "background: var(--border-subtle)" in css


def test_fusion_ui_shell_copy_matches_professional_scientific_dashboard():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert "Multi-omics analysis workspace" in html
    assert "professional workspace for reproducible multi-omics analysis" in html
    assert "scientific agent / Python" in html
    assert "workspace scoped" in html


def test_fusion_ui_shell_exposes_replay_link_control():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert 'id="create-replay-button"' in html
    assert 'id="replay-link"' in html
    assert "Replay snapshot" in html


def test_fusion_ui_shell_exposes_cloud_file_upload_panel():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert "Cloud Files" in html
    assert 'id="file-upload-input"' in html
    assert 'id="file-list"' in html


def test_fusion_ui_javascript_uploads_cloud_files_and_tracks_message_file_context():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "uploadCloudFile" in script
    assert "/files/upload" in script
    assert "content_base64" not in script
    assert "body: file" in script
    assert "state.files" in script
    assert "files: state.files.map" in script


def test_fusion_ui_javascript_uses_optimistic_delete_archive_with_rollback():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "previousSessions" in script
    assert "previousActiveSessionId" in script
    assert "previousPlanSteps" in script
    assert "state.sessions = previousSessions" in script
    assert "state.sessionId = previousActiveSessionId" in script
    assert "state.planSteps = previousPlanSteps" in script
    assert "state.sessions = state.sessions.filter" in script
    assert "state.planSteps = state.planSteps.filter" in script


def test_fusion_ui_javascript_posts_replay_snapshot_and_renders_link():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "create-replay-button" in script
    assert "replay-link" in script
    assert "/chat/sessions/${sessionId}/replay" in script
    assert "/replay/" in script
    assert "new URL(replayViewPath" in script
    assert "/view" in script


def test_fusion_ui_shell_exposes_plan_checklist_panel():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert "Plan / To-Do" in html
    assert 'id="plan-list"' in html


def test_fusion_ui_javascript_handles_plan_events_and_checklist_state():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "plan_created" in script
    assert "plan_step_started" in script
    assert "plan_step_completed" in script
    assert "plan_step_failed" in script
    assert "renderPlan" in script
    assert "plan-list" in script


def test_fusion_ui_shell_exposes_results_artifact_tree_panel():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text

    assert "Results" in html
    assert 'id="artifact-tree"' in html




def test_fusion_ui_javascript_uses_monochrome_svg_icons_for_artifact_tree():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "function artifactIcon" in script
    assert "artifact-node-icon" in script
    assert "currentColor" in script
    assert "📁" not in script
    assert "🖼" not in script
    assert "📊" not in script

def test_fusion_ui_javascript_renders_artifact_tree_nodes():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "artifactTree" in script
    assert "renderArtifactTree" in script
    assert "preview_kind" in script
    assert "artifact-tree" in script


def test_fusion_ui_javascript_adds_artifact_content_links_to_result_tree():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "/artifacts/" in script
    assert "/content" in script
    assert "artifact-node-link" in script


def test_fusion_ui_javascript_renders_inline_artifact_previews():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text

    assert 'id="artifact-preview"' in html
    assert "/preview" in script
    assert "previewArtifact" in script
    assert "artifact-preview-table" in script
    assert "artifact-preview-image" in script


def test_fusion_ui_css_flattens_stream_and_embeds_send_button_in_full_width_composer():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    css = client.get("/ui/fusion.css").text

    assert ".event-card.user_message" in css
    assert ".event-card.final_answer" in css
    assert "align-self: stretch" in css
    assert "background: transparent" in css
    assert "border: 0" in css
    assert ".trace-details" in css
    assert "border-left: 2px solid var(--accent-brand)" in css
    assert ".composer" in css
    assert "position: sticky" in css
    assert "textarea" in css
    assert "width: 100%" in css
    assert "padding-right: 112px" in css
    assert '.composer button[type="submit"]' in css
    assert "position: absolute" in css


def test_fusion_ui_javascript_sends_on_enter_and_allows_ctrl_enter_newline():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert 'input.addEventListener("keydown"' in script
    assert 'event.key === "Enter"' in script
    assert 'event.ctrlKey' in script
    assert 'form.requestSubmit()' in script
    assert 'event.isComposing' in script


def test_fusion_ui_javascript_uses_sticky_autoscroll_without_forcing_reader_position():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text

    assert 'id="jump-to-latest"' in html
    assert 'function isStreamAtBottom()' in script
    assert 'function scrollToLatest' in script
    assert 'toggleJumpToLatest' in script
    assert 'requestAnimationFrame' in script
    assert 'forceScroll' in script


def test_fusion_ui_javascript_collapses_detailed_trace_events_by_default():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert 'function isDetailedTraceEvent(type)' in script
    assert '<details class="trace-details"' in script
    assert '<summary class="trace-summary"' in script
    assert '.trace-details' in css
    assert '.trace-summary' in css


def test_fusion_ui_javascript_keeps_tool_events_visible_by_default():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    detailed_function_start = script.index("function isDetailedTraceEvent(type)")
    detailed_function_end = script.index("function isStreamAtBottom()", detailed_function_start)
    detailed_function = script[detailed_function_start:detailed_function_end]

    assert '"trace"' in detailed_function
    assert '"done"' in detailed_function
    assert '"tool_call_started"' not in detailed_function
    assert '"tool_result"' not in detailed_function
    assert '"execution_started"' not in detailed_function
    assert '"execution_completed"' not in detailed_function
    assert 'case "tool_call_started":' in script
    assert 'case "tool_result":' in script


def test_fusion_ui_quick_tasks_collapses_long_session_history_by_default():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert 'id="toggle-session-list"' in html
    assert "MAX_COLLAPSED_SESSIONS" in script
    assert "state.sessionsExpanded" in script
    assert "visibleSessions" in script
    assert "toggleSessionListButton.hidden" in script
    assert "Show more" in script
    assert "Show fewer" in script
    assert ".quick-tasks-card.is-collapsed" in css
    assert ".session-list" in css


def test_design_contract_documents_algorithmic_responsive_reflow():
    design = Path("DESIGN.md").read_text()

    assert "algorithmic responsive reflow" in design
    assert "Do not use `transform: scale`" in design
    assert "three-pane flex shell" in design
    assert "fixed dense type scale" in design
    assert ">1024px" in design
    assert "768px–1024px" in design
    assert "<768px" in design
    assert "icon-only rail" in design
    assert "collapsible operational drawer" in design
    assert "fixed-height cockpit app shell" in design
    assert "composer remains reachable" in design


def test_fusion_ui_shell_exposes_responsive_operational_drawer_control():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text

    assert 'id="toggle-right-drawer"' in html
    assert 'aria-controls="right-drawer"' in html
    assert 'aria-expanded="true"' in html
    assert 'id="right-drawer"' in html
    assert 'id="close-right-drawer"' in html
    assert "state.rightDrawerOpen" in script
    assert "toggleRightDrawer" in script
    assert "closeRightDrawerButton" in script
    assert "applyResponsiveDrawerMode" in script
    assert "matchMedia" in script


def test_fusion_ui_css_reflows_by_viewport_without_geometric_scaling():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    css = client.get("/ui/fusion.css").text

    assert ".chat-shell {" in css
    assert "display: flex" in css
    assert "flex: 0 0 var(--nav-w)" in css
    assert "flex: 1 1 auto" in css
    assert "flex: 0 0 var(--drawer-w)" in css
    assert '@media (max-width: 1024px)' in css
    assert "--nav-w: 64px" in css
    assert ".chat-shell.drawer-open .right-drawer" in css
    assert '@media (max-width: 767px)' in css
    assert "flex-direction: column" in css
    assert ".drawer-backdrop" in css
    assert "transform: scale" not in css


def test_fusion_ui_css_locks_cockpit_viewport_and_keeps_composer_reachable():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    css = client.get("/ui/fusion.css").text

    assert "html, body {" in css
    assert "height: 100%" in css
    assert "overflow: hidden" in css
    assert ".chat-shell {" in css
    assert "height: 100dvh" in css
    assert "max-height: 100dvh" in css
    assert ".chat-board {" in css
    assert "grid-template-rows: minmax(0, 1fr) auto" in css
    assert ".composer {" in css
    assert "position: sticky" in css
    assert "bottom: 0" in css
    assert "min-height: 0" in css
    assert ".session-sidebar {" in css
    assert ".right-drawer {" in css
    assert "overscroll-behavior: contain" in css


def test_fusion_ui_javascript_exposes_session_delete_control_with_confirmation_and_rollback():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert "deleteSession" in script
    assert "session-delete-button" in script
    assert "window.confirm" in script
    assert 'fetch(`/chat/sessions/${encodeURIComponent(sessionId)}`' in script
    assert 'method: "DELETE"' in script
    assert "previousSessions" in script
    assert "state.sessions = previousSessions" in script
    assert ".session-delete-button" in css



def test_fusion_ui_javascript_links_plan_tasks_to_related_trace_cards():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert "function focusPlanStep" in script
    assert "card.dataset.stepId" in script
    assert 'item.addEventListener("click", () => focusPlanStep(taskId))' in script
    assert "event.stopPropagation()" in script
    assert ".event-card.is-focused" in css
    assert "scrollIntoView" in script

def test_fusion_ui_javascript_exposes_task_archive_control_with_confirmation_and_rollback():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert "archiveTask" in script
    assert "plan-step-archive-button" in script
    assert "Archive task" in script
    assert 'fetch(`/chat/sessions/${encodeURIComponent(state.sessionId)}/tasks/${encodeURIComponent(taskId)}`' in script
    assert 'method: "DELETE"' in script
    assert "previousPlanSteps" in script
    assert "state.planSteps = previousPlanSteps" in script
    assert ".plan-step-archive-button" in css




def test_fusion_ui_exposes_new_task_control_that_resets_active_workspace_projection():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert 'id="new-session-button"' in html
    assert "function startNewSession" in script
    assert "state.sessionId = null" in script
    assert "rememberActiveSession(null)" in script
    assert "state.files = []" in script
    assert "state.artifacts = []" in script
    assert "state.planSteps = []" in script
    assert "state.runs = []" in script
    assert "input.focus()" in script
    assert ".secondary-action-button" in css

def test_fusion_ui_javascript_restores_active_session_and_renders_history_on_refresh():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "ACTIVE_SESSION_STORAGE_KEY" in script
    assert "localStorage.getItem(ACTIVE_SESSION_STORAGE_KEY)" in script
    assert "localStorage.setItem(ACTIVE_SESSION_STORAGE_KEY" in script
    assert "restoreInitialSession" in script
    assert "renderSessionHistory" in script
    assert "Session selected." not in script


def test_fusion_ui_javascript_loads_dialogue_and_trace_history_when_switching_quick_tasks():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "loadSessionHistory" in script
    assert "/traces`)" in script
    assert "const messages = history.messages ?? []" in script
    assert "for (const message of messages" in script
    assert 'message.role === "user" ? "user_message" : "final_answer"' in script
    assert "const traces = history.traces ?? []" in script
    assert "for (const trace of traces" in script
    assert "renderSessionHistory(history)" in script


def test_fusion_ui_shell_exposes_runs_panel_with_cancel_control_surface():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    html = client.get("/legacy").text
    script = client.get("/ui/fusion.js").text
    css = client.get("/ui/fusion.css").text

    assert "Runs" in html
    assert 'id="run-list"' in html
    assert "renderRuns" in script
    assert "loadRuns" in script
    assert "/runs`)" in script
    assert "cancelRun" in script
    assert "/cancel`" in script
    assert "run-cancel-button" in script
    assert ".run-list" in css


def test_fusion_ui_javascript_renders_session_title_before_technical_id():
    client = TestClient(create_app(runtime_client_factory=lambda: FakeRuntimeClient()))

    script = client.get("/ui/fusion.js").text

    assert "session.title ?? session.id" in script
    assert "session-node-id" in script


def test_react_app_displays_executor_profiles_from_capabilities():
    source = Path("services/fusion_web/src/components/capabilities/ExecutorCapabilities.tsx").read_text()
    types = Path("services/fusion_web/src/api/fusionClient.ts").read_text()

    assert "profiles?: ExecutorProfileCapability[]" in types
    assert "Execution environments" in source
    assert "capabilities?.executor?.profiles" in source
    assert "profile.packages" in source
    assert "r-base" in source


def _read_store_sources() -> str:
    return "\n".join(
        Path(p).read_text(encoding="utf-8")
        for p in (
            "services/fusion_web/src/store/storeHelpers.ts",
            "services/fusion_web/src/store/useOmicsStore.ts",
            "services/fusion_web/src/store/slices/artifactSlice.ts",
            "services/fusion_web/src/store/slices/planSlice.ts",
        )
    )


def test_react_chat_stream_interleaves_messages_and_traces_chronologically():
    source = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text()
    store = _read_store_sources()
    trace_reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text()

    assert "function buildConversationTurns" in source
    assert "compactToolInvocationTraces" in source
    assert "turn.traces" in source
    assert "visibleInTimeline !== false" in source
    assert "TimelineItem" not in source
    assert "createdAt?: string" in store
    assert "createdAt: timestamp" in trace_reducer


def test_react_live_assistant_messages_include_timestamps_for_chronological_sorting():
    store = _read_store_sources()

    assert "createdAt: event.timestamp ?? new Date().toISOString()" in store
    assert "createdAt: streamingAssistantCreatedAt" in store


def test_react_composer_supports_arrow_key_prompt_history():
    source = Path("services/fusion_web/src/components/workspace/InputConsole.tsx").read_text()
    store = _read_store_sources()

    assert "composerHistory" in store
    assert "recallPreviousComposerHistory" in store
    assert "recallNextComposerHistory" in store
    assert "ArrowUp" in source
    assert "ArrowDown" in source
    assert "event.currentTarget.selectionStart === 0" in source
    assert "event.currentTarget.selectionStart === event.currentTarget.value.length" in source
