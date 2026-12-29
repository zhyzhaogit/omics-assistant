import type { StateCreator } from 'zustand';
import { ApiStatusError } from '../../api/http';
import { fusionClient } from '../../api/fusionClient';
import { dedupeArtifactsByPath } from '../reducers/artifactReducer';
import {
  type ChatMessage,
  clearActiveSessionId,
  defaultProject,
  EMPTY_SESSION_TELEMETRY,
  mapFileToArtifact,
  mapMessage,
  mapPlanStep,
  mapProject,
  mapRun,
  persistActiveProjectId,
  persistActiveSessionId,
  persistHasSeenOnboarding,
  readStoredActiveProjectId,
  readStoredActiveSessionId,
  refreshSessionProjection,
  type SessionTelemetry,
} from '../storeHelpers';
import { useUiStore } from '../uiStore';
import { normalizePlanApprovalFromApi } from './planSlice';
import {
  isCurrentTaskReady,
  isTaskRouteReady,
  createSessionForUpload,
  isSwitchingSession,
  readUrlRouteScope,
  reconcilePendingFiles,
  storeRuntime,
  uploadsForContext,
  type OmicsStoreState,
} from './runtimeContext';
import { attachToActiveRun } from './streamSlice';

// Only a session created for an unsent upload can be reused by the home composer.
// A restored session can have no messages while its projection is still loading.
let uploadDraftSessionId: string | null = null;

type TaskDraft = Pick<
  OmicsStoreState,
  'composerDraft' | 'artifactAnchors' | 'pendingMessageFiles' | 'cloudFiles' | 'invalidatedDraft'
>;
const taskDrafts = new Map<string, TaskDraft>();

function draftKey(projectId: string, sessionId: string) {
  return JSON.stringify([useUiStore.getState().uiPrefsUserId, projectId, sessionId]);
}

export function clearSessionDrafts() {
  taskDrafts.clear();
  uploadDraftSessionId = null;
}

export function saveSessionDraft(state: OmicsStoreState) {
  const { activeProjectId, activeSessionId, composerDraft, pendingMessageFiles, artifactAnchors, cloudFiles } = state;
  if (!activeSessionId) return;
  const key = draftKey(activeProjectId, activeSessionId);
  if (!composerDraft && !pendingMessageFiles.length && !artifactAnchors.length) {
    taskDrafts.delete(key);
    return;
  }
  taskDrafts.set(key, {
    composerDraft,
    artifactAnchors,
    pendingMessageFiles,
    invalidatedDraft: state.invalidatedDraft,
    cloudFiles: cloudFiles.filter((file) => pendingMessageFiles.includes(file.path ?? file.filename)),
  });
}

function loadSessionDraft(
  state: OmicsStoreState,
  projectId: string,
  sessionId: string,
  cloudFiles: OmicsStoreState['cloudFiles'],
) {
  const sameTask = state.activeSessionId === sessionId && state.activeProjectId === projectId;
  if (!sameTask) saveSessionDraft(state);
  const key = draftKey(projectId, sessionId);
  const saved = sameTask ? state : taskDrafts.get(key);
  taskDrafts.delete(key);
  return {
    ...(saved
      ? reconcilePendingFiles(saved.pendingMessageFiles, saved, cloudFiles, state.locale)
      : { pendingMessageFiles: [], invalidatedDraft: null }),
    ...(!sameTask && {
      composerDraft: saved?.composerDraft ?? '',
      composerPrefill: null,
      composerHistoryCursor: null,
      artifactAnchors: saved?.artifactAnchors ?? [],
    }),
  };
}

function hasHomeDraft(state: OmicsStoreState) {
  const route = readUrlRouteScope();
  return Boolean(route.projectId && !route.sessionId && state.composerDraft);
}

function isUploadDraft(state: OmicsStoreState) {
  return state.activeSessionId === uploadDraftSessionId && !state.messages.length && !state.runs.length;
}

export function prepareHomeSession(state: OmicsStoreState) {
  if (state.isLoadingExample || state.isStreaming) return false;
  // Project switches keep the old id until the new task list arrives.
  if (state.isLoading && (state.statusText === 'Loading project tasks' || state.statusText === 'Creating project')) {
    return false;
  }
  if (state.activeSessionId && !isUploadDraft(state)) {
    // Home transfers its text to the new session. Keep only the old task’s attachments there.
    state.setComposerDraft('');
    state.startNewSession();
    state.setComposerDraft(state.composerDraft);
  }
  return true;
}

export type SessionSlice = Pick<
  OmicsStoreState,
  | 'loadExampleIntoSession'
  | 'loadExampleAndRun'
  | 'compactCurrentSession'
  | 'hydrateFromApi'
  | 'startNewSession'
  | 'switchSession'
  | 'renameSession'
  | 'deleteSession'
  | 'uploadCloudFiles'
  | 'deleteCloudFile'
  | 'removePendingMessageFile'
>;

export const createSessionSlice: StateCreator<OmicsStoreState, [], [], SessionSlice> = (set, get) => ({
  loadExampleIntoSession: async (exampleId = 'rna_seq_mini', options = { autoRun: true }) => {
    if (get().isStreaming || get().isLoadingExample) return;
    const projectId = get().activeProjectId;
    const generation = storeRuntime.activeStreamGeneration;
    const stillActive = () => generation === storeRuntime.activeStreamGeneration && get().activeProjectId === projectId;
    set({ isLoadingExample: true, errorMessage: null, statusText: 'Loading example dataset' });
    try {
      let sessionId = get().activeSessionId;
      if (!sessionId) {
        const created = await fusionClient.createSession(projectId);
        if (!stillActive()) return set({ isLoadingExample: false });
        sessionId = created.id;
        persistActiveSessionId(created.id);
        if (created.project_id) persistActiveProjectId(created.project_id);
        set((state) => ({
          activeSessionId: created.id,
          loadedSessionId: created.id,
          activeProjectId: created.project_id ?? projectId,
          sessions: [created, ...state.sessions.filter((item) => item.id !== created.id)],
          messages: [],
          traces: [],
          planSteps: [],
          artifacts: [],
          cloudFiles: [],
          pendingMessageFiles: [],
          runs: [],
          planApproval: { status: 'idle' },
          governance: null,
          scientificReport: null,
        }));
      }
      const response = await fusionClient.loadExampleDataset(sessionId, exampleId);
      if (!stillActive()) return set({ isLoadingExample: false });
      const [listedFiles, sessions] = await Promise.all([
        fusionClient.listFiles(sessionId).catch(() => response.files),
        fusionClient.listProjectTasks(projectId).catch(() => get().sessions),
      ]);
      if (!stillActive()) return set({ isLoadingExample: false });
      const effectiveFiles = listedFiles.length > 0 ? listedFiles : response.files;
      const mappedFiles = effectiveFiles.map(mapFileToArtifact);
      const loadedPaths = (response.files.length > 0 ? response.files : effectiveFiles)
        .map((file) => file.path || file.name)
        .filter(Boolean);
      const loadedNames = (response.files.length > 0 ? response.files : effectiveFiles)
        .map((file) => file.name)
        .filter(Boolean)
        .join(', ');
      persistHasSeenOnboarding(true);
      set({
        cloudFiles: mappedFiles,
        pendingMessageFiles: loadedPaths,
        invalidatedDraft: null,
        sessions,
        hasSeenOnboarding: true,
        isLoadingExample: false,
        statusText: 'Ready',
      });
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en'
            ? `Loaded ${exampleId} example (${loadedNames || 'counts.csv, metadata.csv'})`
            : `已载入 ${exampleId} 示例数据（${loadedNames || 'counts.csv, metadata.csv'}）`,
          'success',
        );
      const fallbackPrompt =
        get().locale === 'en'
          ? 'Using the loaded example dataset (counts.csv and metadata.csv), run Bulk RNA-seq differential expression analysis (PyDESeq2/DESeq2): 1. Verify sample alignment, group labels, and count matrix integrity; 2. Normalize and fit the negative binomial model to identify DEGs; 3. Export de_results.csv and plot volcano_plot.png; 4. Summarize top significant DEGs and cite output files.'
          : '请使用当前工作区已载入的 rna_seq_mini 示例数据（counts.csv 与 metadata.csv），运行 Bulk RNA-seq 差异表达分析（PyDESeq2/DESeq2）：1. 核对样本编号、分组与计数矩阵完整性；2. 执行标准化与负二项模型差异检验；3. 导出 de_results.csv 并绘制火山图 volcano_plot.png；4. 在总结中给出核心显著差异基因并引用生成文件。';
      const prompt = response.suggested_prompt?.trim() || fallbackPrompt;
      if (options.autoRun !== false) {
        await get().submitMessage(prompt);
      } else {
        get().prefillComposer(prompt);
      }
    } catch (error) {
      if (!stillActive()) return set({ isLoadingExample: false });
      const message = error instanceof Error ? error.message : String(error);
      set({
        isLoadingExample: false,
        statusText: 'Example load needs attention',
        errorMessage: message,
      });
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en' ? `Failed to load example: ${message}` : `载入示例数据失败：${message}`,
          'error',
        );
    }
  },

  loadExampleAndRun: async (exampleId = 'rna_seq_mini') => {
    if (get().isStreaming || get().isLoadingExample) return;
    get().startNewSession();
    await get().loadExampleIntoSession(exampleId, { autoRun: true });
  },

  compactCurrentSession: async (keepRecentMessages) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || get().isStreaming || get().isCompactingContext) return false;
    const generation = storeRuntime.activeStreamGeneration;
    const stillActive = () => get().activeSessionId === sessionId && generation === storeRuntime.activeStreamGeneration;
    const filesBeforeRefresh = get().cloudFiles;
    set({ isCompactingContext: true, errorMessage: null, statusText: 'Compacting context' });
    try {
      const result = await fusionClient.compactSession(sessionId, keepRecentMessages);
      if (!stillActive()) {
        set({ isCompactingContext: false });
        return false;
      }
      if (!result.compacted) {
        set({ isCompactingContext: false, statusText: 'Ready' });
        useUiStore
          .getState()
          .pushToast(
            get().locale === 'en'
              ? 'Conversation is already compact; nothing to summarize.'
              : '当前对话轮次较少，无需压缩。',
            'info',
          );
        return false;
      }
      const refreshed = await refreshSessionProjection(sessionId).catch(() => null);
      if (!stillActive()) {
        set({ isCompactingContext: false });
        return false;
      }
      const currentState = get();
      const nextMessages = refreshed?.session.messages
        ? refreshed.session.messages.map(mapMessage).filter((msg): msg is ChatMessage => msg !== null)
        : currentState.messages;
      const nextTokenEstimate =
        typeof result.estimated_tokens_after === 'number' &&
        Number.isFinite(result.estimated_tokens_after) &&
        result.estimated_tokens_after >= 0
          ? Math.floor(result.estimated_tokens_after)
          : 0;
      const resetTelemetry: SessionTelemetry = {
        ...EMPTY_SESSION_TELEMETRY,
        inputTokens: nextTokenEstimate,
        totalTokens: nextTokenEstimate,
      };
      let cloudFiles = refreshed ? refreshed.files.map(mapFileToArtifact) : currentState.cloudFiles;
      if (refreshed && filesBeforeRefresh !== currentState.cloudFiles) {
        // Projection events may finish after an upload or delete. Local changes win for those paths only.
        const added = currentState.cloudFiles.filter((file) => !filesBeforeRefresh.includes(file));
        const removed = filesBeforeRefresh.filter((file) => !currentState.cloudFiles.includes(file));
        const changed = new Set([...added, ...removed].map((file) => file.path ?? file.filename));
        cloudFiles = [...cloudFiles.filter((file) => !changed.has(file.path ?? file.filename)), ...added];
      }
      set({
        messages: nextMessages,
        cloudFiles,
        ...reconcilePendingFiles(currentState.pendingMessageFiles, currentState, cloudFiles, currentState.locale),
        artifacts:
          refreshed && refreshed.artifacts.length > 0
            ? dedupeArtifactsByPath(refreshed.artifacts.map(mapFileToArtifact))
            : currentState.artifacts,
        governance: refreshed?.governance ?? currentState.governance,
        telemetry: resetTelemetry,
        telemetryByRun: {},
        isCompactingContext: false,
        statusText: 'Ready',
      });
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en'
            ? `Compacted ${result.compacted_message_count} earlier messages; workspace files & SHA-256 artifacts preserved.`
            : `已压缩 ${result.compacted_message_count} 条早期对话，工作区文件与 SHA-256 产物链已完整保留。`,
          'success',
        );
      return true;
    } catch (error) {
      if (!stillActive()) {
        set({ isCompactingContext: false });
        return false;
      }
      const message = error instanceof Error ? error.message : String(error);
      set({
        isCompactingContext: false,
        statusText: 'Compaction needs attention',
        errorMessage: message,
      });
      useUiStore
        .getState()
        .pushToast(
          get().locale === 'en' ? `Context compaction failed: ${message}` : `上下文压缩失败：${message}`,
          'error',
        );
      return false;
    }
  },

  hydrateFromApi: async () => {
    if (storeRuntime.inFlightHydration) return storeRuntime.inFlightHydration;
    const hydrationGeneration = ++storeRuntime.activeHydrationGeneration;
    const workspaceGeneration = ++storeRuntime.activeWorkspaceHydrationGeneration;
    const hydration = (async () => {
      set({ isLoading: true, statusText: 'Loading sessions', errorMessage: null });
      try {
        const storedActiveId = readStoredActiveSessionId();
        const storedActiveProjectId = readStoredActiveProjectId();
        const { projectId: urlProjectId, sessionId: urlSessionId } = readUrlRouteScope();
        const prefetchId = urlSessionId ? (urlSessionId === storedActiveId ? storedActiveId : null) : storedActiveId;

        const prefetchSessionPromise =
          prefetchId && !isSwitchingSession(prefetchId) ? refreshSessionProjection(prefetchId).catch(() => null) : null;

        const [projectsPayload, capabilities] = await Promise.all([
          fusionClient.listProjects(),
          fusionClient.getCapabilities().catch(() => null),
        ]);
        if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;
        const projects = projectsPayload.map(mapProject);
        const preferredProjectId = urlProjectId ?? storedActiveProjectId ?? get().activeProjectId;
        const activeProjectId =
          projects.find((project) => project.id === preferredProjectId)?.id ?? projects[0]?.id ?? defaultProject.id;
        const sessions =
          projects.length > 0
            ? await fusionClient.listProjectTasks(activeProjectId).catch(() => fusionClient.listSessions())
            : await fusionClient.listSessions();
        if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;

        const mergeWorkspaceMetadata = (options?: { clearLoading?: boolean }) => {
          const currentState = get();
          const stateHasValidProject = projects.some((p) => p.id === currentState.activeProjectId);
          const nextActiveProjectId = stateHasValidProject ? currentState.activeProjectId : activeProjectId;
          if (!stateHasValidProject) {
            persistActiveProjectId(nextActiveProjectId);
          }
          const shouldMergeSessions = !stateHasValidProject || currentState.activeProjectId === activeProjectId;
          if (sessions.length > 0 && shouldMergeSessions) {
            persistHasSeenOnboarding(true);
          }
          set((state) => {
            const fetchedIds = new Set(sessions.map((item) => item.id));
            const nextSessions = shouldMergeSessions
              ? [...state.sessions.filter((item) => !fetchedIds.has(item.id)), ...sessions]
              : state.sessions;
            return {
              projects,
              activeProjectId: nextActiveProjectId,
              capabilities,
              sessions: nextSessions,
              ...(sessions.length > 0 && shouldMergeSessions ? { hasSeenOnboarding: true } : {}),
              ...(options?.clearLoading ? { isLoading: false } : {}),
            };
          });
        };

        if (hydrationGeneration !== storeRuntime.activeHydrationGeneration) {
          mergeWorkspaceMetadata();
          return;
        }
        const uploading = uploadsForContext(activeProjectId, storeRuntime.activeStreamGeneration).length > 0;
        if (!urlSessionId && activeProjectId === get().activeProjectId && (uploading || isUploadDraft(get()))) {
          mergeWorkspaceMetadata({ clearLoading: !uploading });
          return;
        }
        if (
          urlSessionId &&
          (isSwitchingSession(urlSessionId) ||
            (get().loadedSessionId === urlSessionId && get().activeSessionId === urlSessionId))
        ) {
          mergeWorkspaceMetadata({ clearLoading: !isSwitchingSession(urlSessionId) });
          return;
        }

        persistActiveProjectId(activeProjectId);

        if (sessions.length > 0) {
          persistHasSeenOnboarding(true);
        }

        const activeId = urlSessionId ?? storedActiveId ?? get().activeSessionId;
        const target = urlSessionId ?? sessions.find((session) => session.id === activeId)?.id ?? sessions[0]?.id;
        if (target) {
          if (target === prefetchId && prefetchSessionPromise) {
            const prefetched = await prefetchSessionPromise;
            if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;
            if (hydrationGeneration !== storeRuntime.activeHydrationGeneration) {
              mergeWorkspaceMetadata();
              return;
            }
            if (!get().loadedSessionId && hasHomeDraft(get())) {
              mergeWorkspaceMetadata({ clearLoading: true });
              set({ statusText: 'Ready' });
              return;
            }
            if (prefetched) {
              const {
                session,
                traces,
                files,
                artifacts,
                planSteps,
                runs,
                planApproval,
                governance,
                runActivity,
                latestSequenceByRun,
                telemetry,
                telemetryByRun,
                latestStopProof,
              } = prefetched;
              const targetProjectId = session.project_id ?? activeProjectId;
              const streamGeneration = ++storeRuntime.activeStreamGeneration;
              fusionClient.disconnectActiveStream();
              persistActiveProjectId(targetProjectId);
              persistActiveSessionId(session.id);
              const cloudFiles = files.map(mapFileToArtifact);
              set({
                projects,
                activeProjectId: targetProjectId,
                sessions,
                capabilities,
                hasSeenOnboarding: true,
                activeSessionId: session.id,
                loadedSessionId: session.id,
                messages: (session.messages ?? [])
                  .map(mapMessage)
                  .filter((message): message is ChatMessage => message !== null),
                traces,
                cloudFiles,
                ...loadSessionDraft(get(), targetProjectId, session.id, cloudFiles),
                artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
                planSteps: planSteps.map(mapPlanStep),
                runs: runs.map(mapRun),
                isLoading: false,
                isStreaming: runActivity.isStreaming,
                isStoppingRun: Boolean(runActivity.cancellationPending),
                activeRunId: runActivity.activeRunId,
                statusText: runActivity.statusText,
                lastSequenceByRun: latestSequenceByRun,
                replayUrl: null,
                artifactPreview: { kind: 'empty' },
                focusedStepId: null,
                planApproval: normalizePlanApprovalFromApi(planApproval),
                governance: governance ?? null,
                scientificReport: null,
                isLoadingScientificReport: false,
                telemetry,
                telemetryByRun,
                latestStopProof,
              });
              if (runActivity.isStreaming && runActivity.activeRunId) {
                void attachToActiveRun(
                  session.id,
                  runActivity.activeRunId,
                  latestSequenceByRun[runActivity.activeRunId] ?? 0,
                  streamGeneration,
                  get,
                  set,
                );
              }
              return;
            }
          }
          set({ projects, activeProjectId, sessions, capabilities });
          await get().switchSession(target);
        } else {
          clearActiveSessionId();
          set({
            projects,
            activeProjectId,
            sessions,
            capabilities,
            activeSessionId: '',
            loadedSessionId: null,
            messages: [],
            traces: [],
            cloudFiles: [],
            pendingMessageFiles: [],
            invalidatedDraft: null,
            artifacts: [],
            planSteps: [],
            runs: [],
            isLoading: false,
            isStreaming: false,
            isStoppingRun: false,
            activeRunId: null,
            lastSequenceByRun: {},
            statusText: 'Ready',
            replayUrl: null,
            artifactPreview: { kind: 'empty' },
            artifactAnchors: [],
            focusedStepId: null,
            planApproval: { status: 'idle' },
            governance: null,
            scientificReport: null,
            isLoadingScientificReport: false,
            telemetry: EMPTY_SESSION_TELEMETRY,
            telemetryByRun: {},
            latestStopProof: null,
          });
        }
      } catch (error) {
        set({
          isLoading: false,
          statusText: 'Connection needs attention',
          errorMessage: error instanceof Error ? error.message : String(error),
        });
      }
    })().finally(() => {
      if (storeRuntime.inFlightHydration === hydration) storeRuntime.inFlightHydration = null;
    });
    storeRuntime.inFlightHydration = hydration;
    return hydration;
  },

  startNewSession: () => {
    saveSessionDraft(get());
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    get().disconnectActiveStream();
    clearActiveSessionId();
    uploadDraftSessionId = null;
    set({
      activeSessionId: '',
      loadedSessionId: null,
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      pendingMessageFiles: [],
      invalidatedDraft: null,
      runs: [],
      composerDraft: '',
      composerPrefill: null,
      composerHistoryCursor: null,
      isLoading: false,
      isStreaming: false,
      isStoppingRun: false,
      activeRunId: null,
      lastSequenceByRun: {},
      statusText: 'Ready',
      errorMessage: null,
      replayUrl: null,
      artifactPreview: { kind: 'empty' },
      artifactAnchors: [],
      focusedStepId: null,
      planApproval: { status: 'idle' },
      governance: null,
      scientificReport: null,
      isLoadingScientificReport: false,
      telemetry: EMPTY_SESSION_TELEMETRY,
      telemetryByRun: {},
      latestStopProof: null,
    });
  },

  switchSession: async (sessionId) => {
    storeRuntime.activeHydrationGeneration += 1;
    const sessionLoadGeneration = ++storeRuntime.activeSessionLoadGeneration;
    storeRuntime.inFlightSwitchSession = { sessionId, generation: sessionLoadGeneration };
    const current = get();
    get().disconnectActiveStream();
    const streamGeneration = storeRuntime.activeStreamGeneration;
    set({ loadedSessionId: null, isLoading: true, statusText: 'Loading session', errorMessage: null });
    try {
      const {
        session,
        traces,
        files,
        artifacts,
        planSteps,
        runs,
        planApproval,
        governance,
        runActivity,
        latestSequenceByRun,
        telemetry,
        telemetryByRun,
        latestStopProof,
      } = await refreshSessionProjection(sessionId);
      if (sessionLoadGeneration !== storeRuntime.activeSessionLoadGeneration) return;
      // A home composer can already be editable while hydration is opening its default task.
      if (storeRuntime.inFlightHydration && !current.loadedSessionId && hasHomeDraft(get())) {
        set({ isLoading: false, statusText: 'Ready' });
        return;
      }
      const activeProjectId = session.project_id ?? get().activeProjectId;
      persistActiveProjectId(activeProjectId);
      uploadDraftSessionId = null;
      const cloudFiles = files.map(mapFileToArtifact);
      set({
        activeSessionId: session.id,
        loadedSessionId: session.id,
        activeProjectId,
        messages: (session.messages ?? [])
          .map(mapMessage)
          .filter((message): message is ChatMessage => message !== null),
        traces,
        cloudFiles,
        ...loadSessionDraft(get(), activeProjectId, session.id, cloudFiles),
        artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
        planSteps: planSteps.map(mapPlanStep),
        runs: runs.map(mapRun),
        isLoading: false,
        isStreaming: runActivity.isStreaming,
        isStoppingRun: Boolean(runActivity.cancellationPending),
        activeRunId: runActivity.activeRunId,
        statusText: runActivity.statusText,
        lastSequenceByRun: latestSequenceByRun,
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: normalizePlanApprovalFromApi(planApproval),
        governance: governance ?? null,
        scientificReport: null,
        isLoadingScientificReport: false,
        telemetry,
        telemetryByRun,
        latestStopProof,
      });
      persistActiveSessionId(session.id);
      if (runActivity.isStreaming && runActivity.activeRunId) {
        void attachToActiveRun(
          session.id,
          runActivity.activeRunId,
          latestSequenceByRun[runActivity.activeRunId] ?? 0,
          streamGeneration,
          get,
          set,
        );
      }
    } catch (error) {
      if (sessionLoadGeneration !== storeRuntime.activeSessionLoadGeneration) return;
      set({
        isLoading: false,
        isStreaming: current.isStreaming,
        activeRunId: current.activeRunId,
        statusText: 'Session needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    } finally {
      if (storeRuntime.inFlightSwitchSession?.generation === sessionLoadGeneration) {
        storeRuntime.inFlightSwitchSession = null;
      }
    }
  },

  renameSession: async (sessionId, title) => {
    const cleanTitle = title.trim();
    if (!cleanTitle) return;
    const previousSessions = get().sessions;
    set({
      sessions: previousSessions.map((session) =>
        session.id === sessionId ? { ...session, title: cleanTitle } : session,
      ),
      errorMessage: null,
    });
    try {
      const updated = await fusionClient.updateSession(sessionId, cleanTitle);
      set((state) => ({
        sessions: state.sessions.map((session) => (session.id === sessionId ? { ...session, ...updated } : session)),
        statusText: 'Ready',
      }));
    } catch (error) {
      set({
        sessions: previousSessions,
        statusText: 'Session rename needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },

  deleteSession: async (sessionId) => {
    const previous = get();
    const key = draftKey(previous.activeProjectId, sessionId);
    set({
      sessions: previous.sessions.filter((session) => session.id !== sessionId),
      statusText: 'Deleting session',
    });
    try {
      await fusionClient.deleteSession(sessionId);
      taskDrafts.delete(key);
      if (get().activeProjectId !== previous.activeProjectId) return;
      const switching = storeRuntime.inFlightSwitchSession;
      if (switching && switching.sessionId !== sessionId && isSwitchingSession(switching.sessionId)) return;
      if (get().activeSessionId === sessionId) {
        get().startNewSession();
        taskDrafts.delete(key);
      } else if (get().statusText === 'Deleting session') set({ statusText: 'Ready' });
    } catch (error) {
      if (get().activeProjectId !== previous.activeProjectId) return;
      const sessions = [...get().sessions];
      const index = previous.sessions.findIndex((session) => session.id === sessionId);
      if (index >= 0 && !sessions.some((session) => session.id === sessionId)) {
        sessions.splice(index, 0, previous.sessions[index]);
      }
      set({
        sessions,
        ...(get().activeSessionId === previous.activeSessionId && {
          statusText: 'Delete needs attention',
          errorMessage: error instanceof Error ? error.message : String(error),
        }),
      });
    }
  },

  uploadCloudFiles: async (files) => {
    if (files.length === 0 || !isCurrentTaskReady(get())) return false;
    // The sidebar also uploads directly from the project home route.
    if (typeof window !== 'undefined' && /^\/app\/projects\/[^/]+\/?$/.test(window.location.pathname)) {
      if (readUrlRouteScope().projectId !== get().activeProjectId || !prepareHomeSession(get())) return false;
    }
    const projectId = get().activeProjectId;
    let sessionId = get().activeSessionId;
    const owner = useUiStore.getState().uiPrefsUserId;
    const route = readUrlRouteScope();
    const streamGeneration = storeRuntime.activeStreamGeneration;
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    const pending = () => uploadsForContext(projectId, streamGeneration).length;
    if (!pending()) set({ isLoading: true, statusText: 'Uploading files', errorMessage: null });
    const ownsSession = () =>
      storeRuntime.activeStreamGeneration === streamGeneration &&
      useUiStore.getState().uiPrefsUserId === owner &&
      get().activeProjectId === projectId &&
      get().activeSessionId === sessionId;
    const isCurrentUpload = () => {
      const current = readUrlRouteScope();
      return (
        ownsSession() &&
        current.projectId === route.projectId &&
        current.sessionId === route.sessionId &&
        isTaskRouteReady(get(), current.projectId, current.sessionId)
      );
    };
    const uploadTask = (async () => {
      let filename = '';
      try {
        if (!sessionId) {
          const session = await createSessionForUpload(projectId, streamGeneration);
          if (session.project_id && session.project_id !== projectId) throw new Error('Upload project mismatch');
          if (!get().activeSessionId) {
            if (!isCurrentUpload()) return false;
            uploadDraftSessionId = session.id;
            persistActiveSessionId(session.id);
            set((state) => ({
              activeSessionId: session.id,
              loadedSessionId: session.id,
              sessions: [session, ...state.sessions.filter((item) => item.id !== session.id)],
              cloudFiles: [],
              pendingMessageFiles: [],
            }));
          }
          // A concurrent batch may already have installed this shared session.
          sessionId = session.id;
        }
        for (const file of files) {
          if (!isCurrentUpload()) return false;
          filename = file.name;
          const uploaded = mapFileToArtifact(await fusionClient.uploadFile(sessionId, file));
          if (!isCurrentUpload()) return false;
          const path = uploaded.path ?? uploaded.filename;
          set((state) => ({
            cloudFiles: [
              ...state.cloudFiles.filter((item) => item.id !== uploaded.id && (item.path ?? item.filename) !== path),
              uploaded,
            ],
            pendingMessageFiles: [...new Set([...state.pendingMessageFiles, path])],
          }));
        }
        if (!isCurrentUpload()) return false;
        const sessions = await fusionClient.listProjectTasks(projectId).catch(() => get().sessions);
        if (!isCurrentUpload()) return false;
        if (sessions.some((item) => item.id === sessionId)) set({ sessions });
        return !get().errorMessage;
      } catch (error) {
        if (isCurrentUpload()) {
          const conflict = error instanceof ApiStatusError && error.status === 409;
          const errorMessage = conflict
            ? get().locale === 'en'
              ? `${filename} already exists. Rename the file and upload again.`
              : `${filename} 已存在，请重命名后重新上传。`
            : error instanceof Error
              ? error.message
              : String(error);
          set({ errorMessage });
          if (conflict) useUiStore.getState().pushToast(errorMessage, 'error');
        }
        return false;
      }
    })();
    const upload = { projectId, streamGeneration, promise: uploadTask };
    storeRuntime.inFlightUploads.add(upload);
    try {
      return await uploadTask;
    } finally {
      storeRuntime.inFlightUploads.delete(upload);
      if (ownsSession() && !pending()) {
        set({ isLoading: false, statusText: get().errorMessage ? 'Upload needs attention' : 'Ready' });
      }
    }
  },

  deleteCloudFile: async (fileId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || !isCurrentTaskReady(get())) return false;
    const generation = storeRuntime.activeSessionLoadGeneration;
    const ownsSession = () =>
      generation === storeRuntime.activeSessionLoadGeneration && get().activeSessionId === sessionId;
    const previousFiles = get().cloudFiles;
    const previousPendingMessageFiles = get().pendingMessageFiles;
    const target = previousFiles.find((file) => file.id === fileId);
    const targetPath = target?.path ?? target?.filename;
    set((state) => ({
      cloudFiles: state.cloudFiles.filter((file) => file.id !== fileId),
      pendingMessageFiles: targetPath
        ? state.pendingMessageFiles.filter((path) => path !== targetPath)
        : state.pendingMessageFiles,
      artifactPreview: state.artifactPreview.artifactId === fileId ? { kind: 'empty' } : state.artifactPreview,
      errorMessage: null,
    }));
    try {
      await fusionClient.deleteFile(sessionId, fileId);
      if (ownsSession()) set({ statusText: 'Ready' });
      return true;
    } catch (error) {
      if (!ownsSession()) return false;
      set({
        cloudFiles: previousFiles,
        pendingMessageFiles: previousPendingMessageFiles,
        statusText: 'File delete needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      return false;
    }
  },

  removePendingMessageFile: (path) => {
    set((state) => ({
      pendingMessageFiles: state.pendingMessageFiles.filter((item) => item !== path),
    }));
  },
});
