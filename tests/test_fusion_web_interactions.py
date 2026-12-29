from pathlib import Path

FRONTEND = Path("services/fusion_web")


def read_api_sources() -> str:
    api_dir = FRONTEND / "src/api"
    return "\n".join(
        p.read_text(encoding="utf-8")
        for p in sorted(api_dir.glob("*.ts"))
        if not p.name.endswith(".test.ts") and p.name != "schema.generated.ts"
    )


def read_i18n_sources() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted((FRONTEND / "src/i18n").glob("*.ts")))


def read_inspector_sources() -> str:
    root = FRONTEND / "src/components/workspace"
    files = [root / "TaskInspector.tsx", *sorted((root / "inspector").glob("*.tsx"))]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def read_task_detail_sources() -> str:
    root = FRONTEND / "src/pages"
    files = [root / "TaskDetailPage.tsx", *sorted((root / "taskDetail").glob("*.ts*"))]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def read_store_sources() -> str:
    store_dir = FRONTEND / "src/store"
    files = [
        store_dir / "storeHelpers.ts",
        store_dir / "useOmicsStore.ts",
        *sorted((store_dir / "slices").glob("*.ts")),
    ]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def read_ui_sources() -> str:
    paths = [
        "src/App.tsx",
        "src/components/layout/IconRail.tsx",
        "src/components/layout/ProjectSidebar.tsx",
        "src/components/layout/WorkbenchLayout.tsx",
        "src/pages/ProjectHomePage.tsx",
        "src/pages/AllTasksPage.tsx",
        "src/pages/TaskDetailPage.tsx",
        "src/components/composer/PromptComposer.tsx",
        "src/components/workspace/TraceAccordion.tsx",
        "src/components/workspace/DockedFileViewer.tsx",
        "src/components/workspace/TaskInspector.tsx",
        "src/components/artifacts/ArtifactPreviewContent.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
        "src/components/modals/ProjectModals.tsx",
        "src/components/modals/ShareSessionModal.tsx",
    ]
    return "\n".join((FRONTEND / path).read_text(encoding="utf-8") for path in paths)


def test_react_composer_enter_sends_and_modified_enter_keeps_newline():
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")

    assert "handleComposerKeyDown" in composer
    assert "event.key === 'Enter'" in composer or 'event.key === "Enter"' in composer
    assert "!event.ctrlKey" in composer
    assert "!event.metaKey" in composer
    assert "!event.shiftKey" in composer
    assert "event.preventDefault()" in composer
    assert "submitMessage(" in composer
    assert "onKeyDown={handleComposerKeyDown}" in composer


def test_react_composer_sends_only_explicit_attachments_and_selected_references():
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    submit_body = store.split("submitMessage: async (", 1)[1].split("stopStreaming:", 1)[0]

    assert "pendingMessageFiles" in store
    assert "pendingMessageFiles" in composer
    assert "pendingMessageFiles: [" in store and "...state.pendingMessageFiles" in store
    assert "const messageFiles = retry ? [] : collectMessageFiles(get())" in submit_body
    assert "new Set(state.pendingMessageFiles)" in store
    assert "of state.artifactAnchors" in store
    assert "file.id === id && file.path === path" in store
    assert "pendingMessageFiles: []" in submit_body
    assert "get().cloudFiles.map" not in submit_body


def test_react_composer_attach_button_opens_file_picker_and_uploads_pending_files():
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")

    assert "uploadCloudFiles" in composer
    assert "fileInputRef" in composer
    assert 'type="file"' in composer
    assert "hidden" in composer
    assert "multiple" in composer
    assert "fileInputRef.current?.click()" in composer
    assert "void uploadCloudFiles(files)" in composer


def test_react_browser_smoke_targets_sidebar_cloud_upload_input_unambiguously():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")
    smoke_ui = Path("scripts/smoke/fusion_ui.py").read_text(encoding="utf-8")

    assert 'id="file-upload-input"' in sidebar
    assert 'page.locator("#file-upload-input").set_input_files' in smoke_ui
    assert "page.locator('input[type=\"file\"]').set_input_files" not in smoke_ui


def test_react_store_persists_active_session_across_refreshes():
    store = read_store_sources()

    assert "ACTIVE_SESSION_KEY" in store
    assert "localStorage.getItem(localStorageKeyForUser(ACTIVE_SESSION_KEY" in store
    assert "localStorage.setItem(localStorageKeyForUser(ACTIVE_SESSION_KEY" in store
    assert "localStorage.removeItem(localStorageKeyForUser(ACTIVE_SESSION_KEY" in store
    assert "storedActiveId" in store


def test_react_store_persists_active_project_across_refreshes():
    store = read_store_sources()

    assert "ACTIVE_PROJECT_KEY" in store
    assert "localStorage.getItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY" in store
    assert "localStorage.setItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY" in store
    assert "localStorage.removeItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY" in store
    assert "storedActiveProjectId" in store
    assert "activeProjectId: projects[0]?.id" not in store


def test_react_plan_task_focus_scrolls_to_matching_trace_event():
    ui = read_ui_sources()
    store = read_store_sources()
    trace_reducer = (FRONTEND / "src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "focusedStepId" in store
    assert "focusPlanStep" in store
    assert "metadata.step_id" in trace_reducer
    assert "stepId" in trace_reducer
    assert "onLocateTrace" in ui
    assert "matchesTraceFocus" in ui
    assert "scrollIntoView" in ui


def test_react_artifact_table_preview_renders_columns_and_rows_as_text():
    store = read_store_sources()

    assert "record.columns" in store
    assert "columns.join(',')" in store or 'columns.join(",")' in store
    assert "cell" in store


def test_react_sidebar_models_projects_with_tasks_instead_of_flat_quick_tasks():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")
    store = read_store_sources()

    assert "interface ProjectSummary" in store
    assert "projects:" in store
    assert "activeProjectId" in store
    assert "workspace-switcher-trigger" in sidebar
    assert "session-list" in sidebar
    assert "quickTasks" not in store
    assert "visibleQuickTasks" not in sidebar
    assert "toggle-quick-tasks" not in sidebar


def test_react_artifact_preview_uses_structured_table_image_text_components():
    preview = (FRONTEND / "src/components/artifacts/ArtifactPreviewContent.tsx").read_text(encoding="utf-8")
    inspector = read_inspector_sources()
    store = read_store_sources()
    client = read_api_sources()

    assert "interface ArtifactPreviewState" in store
    assert "previewToState" in store
    assert "content_url" in client
    assert "export function ArtifactPreviewPanel" in preview
    assert 'id="artifact-tree"' in inspector
    assert "artifact-preview-table" in preview
    assert "artifact-preview-image" in preview
    assert "artifact-preview-text" in preview
    assert "<table" in preview
    assert "<img" in preview


def test_react_store_hydrates_session_from_projection_and_durable_events():
    store = read_store_sources()
    client = read_api_sources()

    assert "interface ApiSessionProjection" in client
    assert "interface ApiEventsPage" in client
    assert "async getProjection" in client
    assert "async listEvents" in client
    assert "fusionClient.getProjection(sessionId)" in store
    assert "fusionClient.listEvents(sessionId" in store
    refresh_body = store.split("async function refreshSessionProjection", 1)[1].split("export const useOmicsStore", 1)[
        0
    ]
    assert "listTraces" not in refresh_body


def test_react_store_pages_durable_events_per_run_when_hydrating_session():
    store = read_store_sources()

    assert "async function listAllRunEvents" in store
    assert "while (page.pagination?.has_more)" in store
    assert "page.pagination.next_after_sequence" in store
    assert "fusionClient.listEvents(sessionId, run.id, afterSequence, 1000)" in store
    assert "projection.active_run" in store
    assert "listAllRunEvents(sessionId, runs)" in store


def test_react_client_and_store_hydrate_projects_then_project_tasks():
    client = read_api_sources()
    store = read_store_sources()

    assert "export interface ApiProject" in client
    assert "async listProjects" in client
    assert "async listProjectTasks" in client
    assert "async createSession(projectId?: string)" in client
    assert "fusionClient.listProjects()" in store
    assert "listProjectTasks(activeProjectId" in store
    assert "fusionClient.createSession(get().activeProjectId" in store
    assert "activeProjectId" in store


def test_react_sidebar_and_modals_switch_and_create_projects_through_fusion_api():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")
    modals = (FRONTEND / "src/components/modals/ProjectModals.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    client = read_api_sources()

    assert "async createProject" in client
    assert "switchProject" in store
    assert "createProject" in store
    assert "fusionClient.createProject" in modals
    assert "fusionClient.listProjectTasks(projectId)" in store
    assert "switchProject(" in sidebar
    assert "setCreateProjectOpen(true)" in sidebar


def test_react_project_modals_rename_and_delete_projects_without_browser_dialogs():
    modals = (FRONTEND / "src/components/modals/ProjectModals.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    client = read_api_sources()

    assert "async updateProject" in client
    assert "async deleteProject" in client
    assert "fusionClient.updateProject" in modals
    assert "fusionClient.deleteProject" in modals
    assert "previousProjects" in store
    assert "Project archive needs attention" in store
    assert "openDialog" in modals
    assert "window.prompt" not in modals
    assert "window.confirm" not in modals


def test_react_sidebar_exposes_project_settings_and_previewable_drive_files():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")
    viewer = (FRONTEND / "src/components/workspace/DockedFileViewer.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    client = read_api_sources()

    assert "sidebarProjectSettings" in sidebar
    assert "setProjectSettingsId" in sidebar
    assert "openDockedTab" in sidebar
    assert "previewCloudFile" in viewer or "previewCloudFile" in store
    assert "async previewFile" in client
    assert "/api/v1/sessions/{session_id}/files/{file_id}/preview" in client


def test_react_client_streams_file_body_without_base64_copy():
    client = read_api_sources()
    upload_body = client.split("async uploadFile(sessionId: string, file: File)", 1)[1].split("async previewFile", 1)[0]

    assert "body: file" in upload_body
    assert "filename: file.name" in upload_body
    assert "content_base64" not in upload_body
    assert "file.arrayBuffer()" not in upload_body


def test_react_store_resets_new_task_but_preserves_activity_until_session_projection():
    store = read_store_sources()
    new_session_body = store.split("startNewSession: () => {", 1)[1].split("switchSession:", 1)[0]
    switch_body = store.split("switchSession: async (sessionId) => {", 1)[1].split("deleteSession:", 1)[0]

    assert "get().disconnectActiveStream()" in new_session_body
    assert "isStreaming: false" in new_session_body
    assert "activeRunId: null" in new_session_body
    assert "get().disconnectActiveStream()" in switch_body
    assert "isStreaming: runActivity.isStreaming" in switch_body
    assert "activeRunId: runActivity.activeRunId" in switch_body
    assert "attachToActiveRun(" in switch_body
    assert "isStreaming: current.isStreaming" in switch_body
    assert "activeRunId: current.activeRunId" in switch_body
    assert "isStreaming: false" not in switch_body
    assert "activeRunId: null" not in switch_body
    assert "loadSessionDraft(" in switch_body
    assert "pendingMessageFiles" in store.split("function loadSessionDraft(", 1)[1].split("\n}", 1)[0]


def test_react_store_optimistically_titles_first_task_and_refreshes_after_cancel():
    store = read_store_sources()
    submit_body = store.split("submitMessage: async (", 1)[1].split("stopStreaming:", 1)[0]
    stop_body = store.split("stopStreaming: async () => {", 1)[1]

    assert "summarizeTaskTitle(trimmed)" in submit_body
    assert "optimisticTitle" in submit_body
    assert "refreshCancelledSession" in stop_body
    assert (
        "listProjectTasks"
        in store.split("async function refreshCancelledSession", 1)[1].split("function previewErrorMessage", 1)[0]
    )


def test_react_stream_surfaces_runtime_heartbeat_elapsed_time_in_pending_message():
    store = read_store_sources()
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")

    assert "runtime_heartbeat" in store
    assert "elapsed_seconds" in store
    assert "pendingLabel" in store
    assert "msg.pendingLabel" in detail


def test_react_plan_approval_controls_call_persisted_fusion_api_contract():
    card = (FRONTEND / "src/components/approval/PlanApprovalCard.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    client = read_api_sources()

    assert "async decidePlanApproval" in client
    assert "approvePlan" in store
    assert "editAndResumePlan" in store
    assert "rejectPlan" in store
    assert "fusionClient.decidePlanApproval" in store
    assert "handleApprove" in card
    assert "handleSubmitEdit" in card
    assert "handleReject" in card
    assert "plan_approved" in store and "plan_rejected" in store


def test_react_task_detail_places_compacted_traces_inside_conversation_turns():
    detail = read_task_detail_sources()

    assert "buildTurns" in detail
    assert "compactTraceInvocations" in detail
    assert "turn.traces" in detail
    assert "tr.visibleInTimeline !== false" in detail
    assert "TraceAccordion" in detail
    assert "TimelineItem" not in detail


def test_react_streaming_assistant_placeholder_renders_before_first_token_delta():
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
    store = read_store_sources()
    submit_body = store.split("submitMessage: async (", 1)[1].split("stopStreaming:", 1)[0]

    assert "isPending?: boolean" in store
    assert "pendingLabel?: string" in store
    assert "streamingPlaceholder" in submit_body
    assert "messages: [...state.messages, userMessage, streamingPlaceholder]" in submit_body
    assert "isPending: true" in submit_body
    assert "pendingLabel: '正在生成回答…'" in submit_body
    assert "isPending: false" in store
    assert "createStreamEventHandler(" in submit_body
    assert "t('taskDetailStreamingLabel')" in detail
    assert "animate-spin" in detail


def test_react_trace_reducer_hides_lifecycle_noise_from_message_timeline():
    reducer = (FRONTEND / "src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "isTimelineTraceEvent" in reducer
    for phase in ["runtime_started", "model_thinking", "no_tool_needed"]:
        assert phase in reducer
    assert "direct_python_calculation" not in reducer
    assert "visibleInTimeline: isTimelineTraceEvent(normalized)" in reducer
    assert "normalized.type === 'done'" in reducer
    assert "normalized.type === 'final_answer'" in reducer


def test_react_trace_reducer_generates_tool_invocation_titles_from_metadata():
    reducer = (FRONTEND / "src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "titleForEvent" in reducer
    assert "direct_python_calculation" not in reducer
    assert "调用 Python 计算中" not in reducer
    assert "legacy_execute" in reducer
    assert "调用 Python 执行代码" in reducer
    assert "language" in reducer


def test_react_trace_accordion_supports_collapse_and_separate_stdout_stderr():
    accordion = (FRONTEND / "src/components/workspace/TraceAccordion.tsx").read_text(encoding="utf-8")

    assert 'data-testid="trace-accordion"' in accordion
    assert 'data-testid="trace-accordion-toggle"' in accordion
    assert 'data-testid="trace-accordion-stdout"' in accordion
    assert 'data-testid="trace-accordion-stderr"' in accordion
    assert "stdout || stderr" not in accordion
    assert "stderr || stdout" not in accordion


def test_react_plan_approval_card_keeps_decision_status_visible_after_action():
    card = (FRONTEND / "src/components/approval/PlanApprovalCard.tsx").read_text(encoding="utf-8")

    assert "t('planApproved')" in card
    assert "t('planEditedAndResumed')" in card
    assert "t('planRejected')" in card
    assert "aria-label={isEdited ? t('planEditedAndResumed') : t('planApproved')}" in card
    assert "aria-label={t('planRejected')}" in card


def test_react_plan_approval_card_supports_real_three_state_hitl_resume_without_audit_only_disclaimer():
    card = (FRONTEND / "src/components/approval/PlanApprovalCard.tsx").read_text(encoding="utf-8")

    assert "planApprovalAuditNote" not in card
    assert "editAndResumePlan" in card
    assert "planApprovalApproveResume" in card
    assert "planApprovalEditResume" in card
    assert "planApprovalInspectedContext" in card


def test_react_task_focus_highlights_matching_trace_and_opens_trace_tab():
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
    accordion = (FRONTEND / "src/components/workspace/TraceAccordion.tsx").read_text(encoding="utf-8")

    assert "focusedStepId" in detail
    assert "matchesTraceFocus" in detail
    assert "handleOpenTraceTab" in detail
    assert "focusedStepId" in accordion
    assert "scrollIntoView" in accordion


def test_react_trace_timeline_keeps_only_actionable_agent_events():
    reducer = (FRONTEND / "src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")

    assert "ACTIONABLE_TIMELINE_EVENT_TYPES" in reducer
    for event_type in [
        "tool_call_started",
        "tool_result",
        "execution_stdout",
        "execution_stderr",
        "execution_completed",
        "retrieval_started",
        "retrieval_completed",
        "artifact_created",
        "failure_converged",
        "error",
    ]:
        assert event_type in reducer
    for noisy_text in [
        "Runtime request started",
        "Runtime request accepted",
        "Input files attached",
        "Biomni A1 is thinking",
        "No tool call was needed before the final answer",
    ]:
        assert noisy_text in reducer
    assert "if (normalized.type === 'trace') return false" in reducer
    assert "tr.visibleInTimeline !== false" in detail


def test_react_sidebar_hides_raw_session_ids_from_task_list():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")

    assert "{task.message_count ?? 0} messages · {task.id}" not in sidebar
    assert "session/{activeSessionId" not in sidebar
    assert "border-t border-slate-200 px-3 py-2 font-mono" not in sidebar


def test_react_right_inspector_keeps_todo_results_and_compute_sections():
    app = (FRONTEND / "src/App.tsx").read_text(encoding="utf-8")
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
    inspector = read_inspector_sources()

    assert "CurrentStatus" not in app
    assert "ResearchContractCard" not in app
    assert "<TaskInspector" in detail
    assert 'id="plan-list"' in inspector
    assert 'id="artifact-tree"' in inspector
    assert "capabilities?.executor?.profiles" in inspector


def test_react_composer_expresses_stop_and_send_actions():
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")

    assert "isStreaming ?" in composer
    assert "t('stop')" in composer or "stopStreaming" in composer
    assert "t('send')" in composer
    assert "isAwaitingStopConfirmation" in composer


def test_react_plan_and_artifact_panels_show_empty_states_for_lower_cognitive_load():
    inspector = read_inspector_sources()

    assert "t('inspectorTodoEmpty')" in inspector
    assert "artifacts.length === 0" in inspector


def test_react_global_typography_uses_readable_fourteen_pixel_baseline():
    layout = (FRONTEND / "src/components/layout/WorkbenchLayout.tsx").read_text(encoding="utf-8")
    css = (FRONTEND / "src/index.css").read_text(encoding="utf-8")

    assert "font-size: 14px" in css
    assert "line-height: 1.5" in css
    assert "text-[14px]" in layout


def test_react_send_button_uses_semantic_primary_tokens_and_is_visible_without_hover():
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")

    send_block = composer.split('id="send-button"', 1)[1].split("</button>", 1)[0]
    assert "bg-primary" in send_block
    assert "text-primary-foreground" in send_block
    assert "opacity-0" not in send_block
    assert "group-hover" not in send_block


def test_react_locale_toggle_defaults_to_chinese_and_persists_choice():
    i18n = read_i18n_sources()
    store = read_store_sources()

    assert "export type Locale = 'zh' | 'en'" in i18n
    assert "const DEFAULT_LOCALE: Locale = 'zh'" in store
    assert "LOCALE_KEY" in store
    assert "locale:" in store
    assert "toggleLocale:" in store
    assert "persistLocale" in store


def test_react_chrome_uses_locale_dictionary_instead_of_mixed_english_labels():
    sidebar = (FRONTEND / "src/components/layout/ProjectSidebar.tsx").read_text(encoding="utf-8")
    composer = (FRONTEND / "src/components/composer/PromptComposer.tsx").read_text(encoding="utf-8")
    detail = (FRONTEND / "src/pages/TaskDetailPage.tsx").read_text(encoding="utf-8")
    inspector = (FRONTEND / "src/components/workspace/TaskInspector.tsx").read_text(encoding="utf-8")
    viewer = (FRONTEND / "src/components/workspace/DockedFileViewer.tsx").read_text(encoding="utf-8")

    for source in [sidebar, composer, detail, inspector, viewer]:
        assert "useI18n" in source

    mixed_literals = [
        '"Projects"',
        '"Tasks"',
        '"New project"',
        '"Upload"',
        '"Send"',
        '"Show traces"',
        '"Hide traces"',
        '"Replay"',
        '"Ready"',
    ]
    combined = "\n".join([sidebar, composer, detail, inspector, viewer])
    for literal in mixed_literals:
        assert literal not in combined
