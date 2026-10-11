from pathlib import Path

FRONTEND = Path("services/fusion_web")


def read_ui_sources() -> str:
    paths = [
        "src/App.tsx",
        "src/components/sidebar/LeftNavigation.tsx",
        "src/components/workspace/ChatStream.tsx",
        "src/components/workspace/InputConsole.tsx",
        "src/components/workspace/WorkspaceHeader.tsx",
        "src/components/traces/TracePanel.tsx",
        "src/components/approval/PlanApprovalCard.tsx",
        "src/components/artifacts/ArtifactTree.tsx",
        "src/components/plan/PlanList.tsx",
    ]
    return "\n".join((FRONTEND / path).read_text(encoding="utf-8") for path in paths)


def test_react_composer_enter_sends_and_modified_enter_keeps_newline():
    app = read_ui_sources()

    assert "handleComposerKeyDown" in app
    assert "event.key === 'Enter'" in app or 'event.key === "Enter"' in app
    assert "!event.ctrlKey" in app
    assert "!event.metaKey" in app
    assert "!event.shiftKey" in app
    assert "event.preventDefault()" in app
    assert "void submitMessage(draft)" in app
    assert "onKeyDown={handleComposerKeyDown}" in app


def test_react_composer_sends_only_explicit_pending_attachments_not_all_cloud_files():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    submit_body = store.split("submitMessage: async (", 1)[1].split("createReplayLink:", 1)[0]

    assert "pendingMessageFiles" in store
    assert "pendingAttachments" in app
    assert "pendingAttachments" in app
    assert "pendingMessageFiles: [...state.pendingMessageFiles" in store
    assert "const messageFiles = get().pendingMessageFiles" in submit_body
    assert "pendingMessageFiles: []" in submit_body
    assert "get().cloudFiles.map" not in submit_body


def test_react_composer_attach_button_opens_file_picker_and_uploads_pending_files():
    input_console = Path("services/fusion_web/src/components/workspace/InputConsole.tsx").read_text(encoding="utf-8")

    assert "uploadCloudFiles" in input_console
    assert "fileInputRef" in input_console
    assert 'type="file"' in input_console
    assert "hidden" in input_console
    assert "multiple" in input_console
    assert "fileInputRef.current?.click()" in input_console
    assert "void uploadCloudFiles(files)" in input_console


def test_react_browser_smoke_targets_sidebar_cloud_upload_input_unambiguously():
    left_nav = Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    smoke_ui = Path("services/fusion_api/app/smoke_ui.py").read_text(encoding="utf-8")

    assert 'id="file-upload-input"' in left_nav
    assert 'page.locator("#file-upload-input").set_input_files' in smoke_ui
    assert 'page.locator(\'input[type="file"]\').set_input_files' not in smoke_ui


def test_react_store_persists_active_session_across_refreshes():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "BIOMNI_ACTIVE_SESSION_KEY" in store
    assert "localStorage.getItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY" in store
    assert "localStorage.setItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY" in store
    assert "localStorage.removeItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY" in store
    assert "storedActiveId" in store


def test_react_store_persists_active_project_across_refreshes():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "BIOMNI_ACTIVE_PROJECT_KEY" in store
    assert "localStorage.getItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY" in store
    assert "localStorage.setItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY" in store
    assert "localStorage.removeItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY" in store
    assert "storedActiveProjectId" in store
    assert "activeProjectId: projects[0]?.id" not in store


def test_react_plan_task_focus_scrolls_to_matching_trace_event():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    trace_reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "focusedStepId" in store
    assert "focusPlanStep" in store
    assert "metadata.step_id" in trace_reducer
    assert "stepId" in trace_reducer
    assert "focusTaskAria" in app
    assert "data-step-id" in app
    assert "scrollIntoView" in app
    assert "focusedStepId === trace.stepId" in app


def test_react_artifact_table_preview_renders_columns_and_rows_as_text():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "record.columns" in store
    assert "columns.join(',')" in store or 'columns.join(",")' in store
    assert "cell" in store


def test_react_sidebar_models_projects_with_nested_tasks_instead_of_flat_quick_tasks():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "interface ProjectSummary" in store
    assert "projects:" in store
    assert "activeProjectId" in store
    assert "projectTasksExpanded" in store
    assert "toggleProjectTasksExpanded" in store
    assert "visibleProjectTasks" in app
    assert "toggle-project-tasks" in app
    assert "projectTasksExpanded ? projectTasks : projectTasks.slice(0, 8)" in app or "projectTasksExpanded\n    ? projectTasks\n    : projectTasks.slice(0, 8)" in app
    assert "quickTasks" not in store
    assert "visibleQuickTasks" not in app
    assert "toggle-quick-tasks" not in app


def test_react_artifact_preview_uses_structured_table_image_text_components():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "interface ArtifactPreviewState" in store
    assert "previewToState" in store
    assert "content_url" in client
    assert "function ArtifactPreviewPanel" in app
    assert 'id="artifact-tree"' in app
    assert "artifact-preview-table" in app
    assert "artifact-preview-image" in app
    assert "artifact-preview-text" in app
    assert "<table" in app
    assert "<img" in app


def test_react_store_hydrates_session_from_projection_and_durable_events():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "interface ApiSessionProjection" in client
    assert "interface ApiEventsPage" in client
    assert "async getProjection" in client
    assert "async listEvents" in client
    assert "fusionClient.getProjection(sessionId)" in store
    assert "fusionClient.listEvents(sessionId" in store
    refresh_body = store.split("async function refreshSessionProjection", 1)[1].split("export const useBiomniStore", 1)[0]
    assert "listTraces" not in refresh_body


def test_react_store_pages_durable_events_per_run_when_hydrating_session():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "async function listAllRunEvents" in store
    assert "while (page.pagination?.has_more)" in store
    assert "page.pagination.next_after_sequence" in store
    assert "fusionClient.listEvents(sessionId, run.id, afterSequence, 1000)" in store
    assert "projection.active_run" in store
    assert "listAllRunEvents(sessionId, runs)" in store


def test_react_client_and_store_hydrate_projects_then_project_tasks():
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "export interface ApiProject" in client
    assert "async listProjects" in client
    assert "async listProjectTasks" in client
    assert "async createSession(projectId?: string)" in client
    assert "fusionClient.listProjects()" in store
    assert "listProjectTasks(activeProjectId" in store
    assert "fusionClient.createSession(get().activeProjectId" in store
    assert "activeProjectId: activeProjectId" in store


def test_react_sidebar_can_switch_and_create_projects_through_fusion_api():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "async createProject" in client
    assert "switchProject" in store
    assert "createProject" in store
    assert "fusionClient.createProject" in store
    assert "fusionClient.listProjectTasks(projectId)" in store
    assert "onClick={() => void switchProject(project.id)}" in app
    assert "onClick={() => void createProject()}" in app
    assert 't("newProject")' in app


def test_react_sidebar_can_rename_and_archive_projects_with_optimistic_rollback():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "async updateProject" in client
    assert "async deleteProject" in client
    assert "renameProject" in store
    assert "deleteProject" in store
    assert "fusionClient.updateProject" in store
    assert "fusionClient.deleteProject" in store
    assert "previousProjects" in store
    assert "Project archive needs attention" in store
    assert 't("renameProjectPrompt")' in app
    assert 't("deleteProjectConfirm"' in app
    assert "window.prompt" in app
    assert "window.confirm" in app


def test_react_sidebar_keeps_project_rename_visible_and_uploaded_files_previewable():
    sidebar = Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    rename_button = sidebar.split('aria-label={t("renameProjectAria"', 1)[1].split("</Button>", 1)[0]
    assert "opacity-0" not in rename_button
    assert 'title={t("renameProjectAria"' in rename_button
    assert "previewCloudFile" in sidebar
    assert "previewCloudFile" in store
    assert "async previewFile" in client
    assert "/files/${encodePathPart(fileId)}/preview" in client


def test_react_client_streams_file_body_without_base64_copy():
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")
    upload_body = client.split("async uploadFile(sessionId: string, file: File)", 1)[1].split("async previewFile", 1)[0]

    assert "body: file" in upload_body
    assert "filename: file.name" in upload_body
    assert "content_base64" not in upload_body
    assert "file.arrayBuffer()" not in upload_body


def test_react_store_resets_new_task_but_preserves_activity_until_session_projection():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    new_session_body = store.split("startNewSession: () => {", 1)[1].split("switchSession:", 1)[0]
    switch_body = store.split("switchSession: async (sessionId) => {", 1)[1].split("deleteSession:", 1)[0]

    assert "fusionClient.abortActiveStream()" in new_session_body
    assert "isStreaming: false" in new_session_body
    assert "activeRunId: null" in new_session_body
    assert "fusionClient.abortActiveStream()" in switch_body
    assert "...runActivity" in switch_body
    assert "isStreaming: current.isStreaming" in switch_body
    assert "activeRunId: current.activeRunId" in switch_body
    assert "isStreaming: false" not in switch_body
    assert "activeRunId: null" not in switch_body
    assert "preservedPendingFiles" in switch_body


def test_react_store_optimistically_titles_first_task_and_refreshes_after_cancel():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    submit_body = store.split("submitMessage: async (", 1)[1].split("createReplayLink:", 1)[0]
    stop_body = store.split("stopStreaming: async () => {", 1)[1].split("createReplayLink:", 1)[0]

    assert "summarizeTaskTitle(trimmed)" in submit_body
    assert "optimisticTitle" in submit_body
    assert "refreshCancelledSession" in stop_body
    assert "listProjectTasks" in store.split("async function refreshCancelledSession", 1)[1].split("function previewErrorMessage", 1)[0]


def test_react_stream_surfaces_runtime_heartbeat_elapsed_time_in_pending_message():
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")

    assert "runtime_heartbeat" in store
    assert "elapsed_seconds" in store
    assert "pendingLabel" in store
    assert "item.message.pendingLabel" in chat


def test_react_plan_approval_controls_call_persisted_fusion_api_contract():
    app = read_ui_sources()
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    client = Path("services/fusion_web/src/api/fusionClient.ts").read_text(encoding="utf-8")

    assert "async decidePlanApproval" in client
    assert "approvePlan" in store
    assert "rejectPlan" in store
    assert "fusionClient.decidePlanApproval" in store
    assert "onClick={() => void approvePlan()" in app
    assert "onClick={() => void rejectPlan()" in app
    assert "plan_approved" in store and "plan_rejected" in store


def test_react_chat_stream_places_meaningful_traces_inside_each_conversation_turn():
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")

    assert "useState(false)" in chat
    assert "showTraces" in chat
    assert 't("showTraces")' in chat
    assert 't("hideTraces")' in chat
    assert "buildConversationTurns" in chat
    assert "turn.traces" in chat
    assert "compactToolInvocationTraces" in chat
    assert "visibleInTimeline !== false" in chat
    user_render = chat.index("turn.user")
    trace_render = chat.index("turn.traces")
    assistant_render = chat.index("turn.assistants")
    assert user_render < trace_render < assistant_render
    assert "TimelineItem" not in chat
    assert "visibleTimelineItems" not in chat


def test_react_streaming_assistant_placeholder_renders_before_first_token_delta():
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")
    submit_body = store.split("submitMessage: async (", 1)[1].split("createReplayLink:", 1)[0]

    assert "isPending?: boolean" in store
    assert "pendingLabel?: string" in store
    assert "streamingPlaceholder" in submit_body
    assert "messages: [...state.messages, userMessage, streamingPlaceholder]" in submit_body
    assert "isPending: true" in submit_body
    assert "pendingLabel: '正在生成回答…'" in submit_body
    assert "isPending: false" in submit_body
    assert 't("generatingResponse")' in chat
    assert "animate-pulse" in chat


def test_react_trace_reducer_hides_lifecycle_noise_from_message_timeline():
    reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "isTimelineTraceEvent" in reducer
    for phase in ["runtime_started", "model_thinking", "no_tool_needed"]:
        assert phase in reducer
    assert "direct_python_calculation" not in reducer
    assert "visibleInTimeline: isTimelineTraceEvent(normalized)" in reducer
    assert "normalized.type === 'done'" in reducer
    assert "normalized.type === 'final_answer'" in reducer


def test_react_trace_reducer_generates_tool_invocation_titles_from_metadata():
    reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")

    assert "titleForEvent" in reducer
    assert "direct_python_calculation" not in reducer
    assert "调用 Python 计算中" not in reducer
    assert "legacy_execute" in reducer
    assert "调用 Python 执行代码" in reducer
    assert "language" in reducer


def test_react_trace_toolbar_can_copy_expand_and_collapse_traces():
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")

    assert "formatTraceClipboard" in chat
    assert "navigator.clipboard.writeText" in chat
    assert "expandedTraceIds" in chat
    assert "onValueChange={setExpandedTraceIds}" in chat
    assert "value={expandedTraceIds}" in chat
    assert 't("copyTraces")' in chat
    assert 't("expandAll")' in chat
    assert 't("collapseAll")' in chat


def test_react_plan_approval_card_keeps_decision_status_visible_after_action():
    card = Path("services/fusion_web/src/components/approval/PlanApprovalCard.tsx").read_text(encoding="utf-8")

    assert 't("planApproved")' in card
    assert 't("planRejected")' in card
    assert 'aria-label={t("planApproved")}' in card
    assert 'aria-label={t("planRejected")}' in card


def test_react_plan_approval_card_discloses_record_only_resume_semantics():
    card = Path("services/fusion_web/src/components/approval/PlanApprovalCard.tsx").read_text(encoding="utf-8")

    assert 't("planApprovalAuditNote")' in card
    assert 'planApprovalAuditNote' in card


def test_react_task_focus_auto_expands_hidden_traces_before_scroll():
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")

    assert "if (!showTraces)" in chat
    assert "setShowTraces(true)" in chat
    assert "showTraces" in chat.split("scrollIntoView", 1)[0]
    assert "[focusedStepId, showTraces, turns]" in chat or "[focusedStepId, turns, showTraces]" in chat


def test_react_trace_timeline_keeps_only_actionable_agent_events():
    reducer = Path("services/fusion_web/src/store/reducers/traceReducer.ts").read_text(encoding="utf-8")
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")

    assert "ACTIONABLE_TIMELINE_EVENT_TYPES" in reducer
    for event_type in ["tool_call_started", "tool_result", "execution_stdout", "execution_stderr", "execution_completed", "retrieval_started", "retrieval_completed", "artifact_created", "failure_converged", "error"]:
        assert event_type in reducer
    for noisy_text in ["Runtime request started", "Runtime request accepted", "Input files attached", "Biomni A1 is thinking", "No tool call was needed before the final answer"]:
        assert noisy_text in reducer
    assert "if (normalized.type === 'trace') return false" in reducer
    assert "visibleInTimeline !== false" in chat


def test_react_sidebar_hides_raw_session_ids_from_task_list_and_footer():
    left_nav = Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")

    assert "formatTaskMeta" in left_nav
    assert "message_count" in left_nav
    assert "updated_at" in left_nav
    assert "{task.message_count ?? 0} messages · {task.id}" not in left_nav
    assert "session/{activeSessionId" not in left_nav
    assert "border-t border-slate-200 px-3 py-2 font-mono" not in left_nav


def test_react_right_panel_keeps_only_agent_plan_and_artifacts():
    app = Path("services/fusion_web/src/App.tsx").read_text(encoding="utf-8")

    assert "CurrentStatus" not in app
    assert "ResearchContractCard" not in app
    assert "RuntimeCapabilities" not in app
    assert "ExecutorCapabilities" not in app
    assert "RunList" not in app
    assert "<PlanList />" in app
    assert "<ArtifactTree />" in app


def test_react_runtime_state_is_expressed_by_composer_action_only():
    input_console = Path("services/fusion_web/src/components/workspace/InputConsole.tsx").read_text(encoding="utf-8")
    workspace = Path("services/fusion_web/src/components/workspace/WorkspaceHeader.tsx").read_text(encoding="utf-8")
    user_footer = Path("services/fusion_web/src/components/sidebar/UserFooter.tsx").read_text(encoding="utf-8")

    assert "isStreaming ?" in input_console
    assert 't("stop")' in input_console
    assert 't("send")' in input_console
    assert "statusText" not in workspace
    assert "displayStatusText" not in workspace
    assert "statusText" not in user_footer
    assert "displayStatusText" not in user_footer


def test_react_plan_and_artifact_panels_show_empty_states_for_lower_cognitive_load():
    plan = Path("services/fusion_web/src/components/plan/PlanList.tsx").read_text(encoding="utf-8")
    artifacts = Path("services/fusion_web/src/components/artifacts/ArtifactTree.tsx").read_text(encoding="utf-8")

    assert 't("noPlanTasks")' in plan
    assert 't("resultsEmpty")' in artifacts
    assert "artifacts.length === 0" in artifacts


def test_react_global_typography_uses_readable_fourteen_pixel_baseline():
    app = Path("services/fusion_web/src/components/layout/AppShell.tsx").read_text(encoding="utf-8")
    left_nav = Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    css = Path("services/fusion_web/src/index.css").read_text(encoding="utf-8")

    assert "font-size: 14px" in css
    assert "line-height: 1.5" in css
    assert "text-[14px]" in app
    assert "text-[14px]" in left_nav
    assert "text-[13px] text-slate-600" not in left_nav


def test_react_send_button_label_is_visible_without_hover():
    input_console = Path("services/fusion_web/src/components/workspace/InputConsole.tsx").read_text(encoding="utf-8")
    button_source = Path("services/fusion_web/src/components/ui/button.tsx").read_text(encoding="utf-8")

    send_block = input_console.split('type="submit"', 1)[1].split('</Button>', 1)[0]
    assert 't("send")' in send_block
    assert "!text-white" in send_block
    assert "!bg-slate-900" in send_block
    assert "hover:" in send_block
    assert "opacity-0" not in send_block
    assert "group-hover" not in send_block
    assert "bg-white" in button_source, "this regression test guards the base button background conflict"


def test_react_locale_toggle_defaults_to_chinese_and_persists_choice():
    i18n = Path("services/fusion_web/src/i18n.ts").read_text(encoding="utf-8")
    store = Path("services/fusion_web/src/store/useBiomniStore.ts").read_text(encoding="utf-8")

    assert "export type Locale = 'zh' | 'en'" in i18n
    assert "const DEFAULT_LOCALE: Locale = 'zh'" in store
    assert "BIOMNI_LOCALE_KEY" in store
    assert "locale:" in store
    assert "toggleLocale:" in store
    assert "persistLocale" in store


def test_react_chrome_uses_locale_dictionary_instead_of_mixed_english_labels():
    left_nav = Path("services/fusion_web/src/components/sidebar/LeftNavigation.tsx").read_text(encoding="utf-8")
    input_console = Path("services/fusion_web/src/components/workspace/InputConsole.tsx").read_text(encoding="utf-8")
    chat = Path("services/fusion_web/src/components/workspace/ChatStream.tsx").read_text(encoding="utf-8")
    artifacts = Path("services/fusion_web/src/components/artifacts/ArtifactTree.tsx").read_text(encoding="utf-8")
    workspace = Path("services/fusion_web/src/components/workspace/WorkspaceHeader.tsx").read_text(encoding="utf-8")

    for source in [left_nav, input_console, chat, artifacts, workspace]:
        assert "useI18n" in source

    assert 't("languageToggleAria")' in left_nav
    assert 't("projects")' in left_nav
    assert 't("tasks")' in left_nav
    assert 't("cloud")' in left_nav
    assert 't("send")' in input_console
    assert 't("inputPlaceholder")' in input_console
    assert 't("showTraces")' in chat
    assert 't("hideTraces")' in chat
    assert 't("results")' in artifacts
    assert 't("untitledTask")' in workspace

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
    combined = "\n".join([left_nav, input_console, chat, artifacts, workspace])
    for literal in mixed_literals:
        assert literal not in combined
