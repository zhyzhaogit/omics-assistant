import type { StateCreator } from 'zustand';
import { fusionClient } from '../../api/fusionClient';
import { dedupeArtifactsByPath } from '../reducers/artifactReducer';
import {
  type Artifact,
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
  createSessionForUpload,
  isSwitchingSession,
  readUrlRouteScope,
  storeRuntime,
  type OmicsStoreState,
} from './runtimeContext';
import { attachToActiveRun } from './streamSlice';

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

export const createSessionSlice: StateCreator<OmicsStoreState, [], [], SessionSlice> = (
  set,
  get,
) => ({
  loadExampleIntoSession: async (exampleId = 'rna_seq_mini', options = { autoRun: true }) => {
    if (get().isStreaming || get().isLoadingExample) return;
    const projectId = get().activeProjectId;
    set({ isLoadingExample: true, errorMessage: null, statusText: 'Loading example dataset' });
    try {
      let sessionId = get().activeSessionId;
      if (!sessionId) {
        const created = await fusionClient.createSession(projectId);
        sessionId = created.id;
        persistActiveSessionId(created.id);
        if (created.project_id) persistActiveProjectId(created.project_id);
        set((state) => ({
          activeSessionId: created.id,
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
      const [listedFiles, sessions] = await Promise.all([
        fusionClient.listFiles(sessionId).catch(() => response.files),
        fusionClient.listProjectTasks(get().activeProjectId).catch(() => get().sessions),
      ]);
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
        sessions,
        hasSeenOnboarding: true,
        isLoadingExample: false,
        statusText: 'Ready',
      });
      useUiStore.getState().pushToast(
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
      const message = error instanceof Error ? error.message : String(error);
      set({
        isLoadingExample: false,
        statusText: 'Example load needs attention',
        errorMessage: message,
      });
      useUiStore.getState().pushToast(
        get().locale === 'en'
          ? `Failed to load example: ${message}`
          : `载入示例数据失败：${message}`,
        'error',
      );
    }
  },

  loadExampleAndRun: async (exampleId = 'rna_seq_mini') => {
    await get().loadExampleIntoSession(exampleId, { autoRun: true });
  },

  compactCurrentSession: async (keepRecentMessages) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || get().isStreaming || get().isCompactingContext) return false;
    set({ isCompactingContext: true, errorMessage: null, statusText: 'Compacting context' });
    try {
      const result = await fusionClient.compactSession(sessionId, keepRecentMessages);
      if (get().activeSessionId !== sessionId) {
        set({ isCompactingContext: false });
        return false;
      }
      if (!result.compacted) {
        set({ isCompactingContext: false, statusText: 'Ready' });
        useUiStore.getState().pushToast(
          get().locale === 'en'
            ? 'Conversation is already compact; nothing to summarize.'
            : '当前对话轮次较少，无需压缩。',
          'info',
        );
        return false;
      }
      const refreshed = await refreshSessionProjection(sessionId).catch(() => null);
      if (get().activeSessionId !== sessionId) {
        set({ isCompactingContext: false });
        return false;
      }
      const currentState = get();
      const nextMessages = refreshed?.session.messages
        ? refreshed.session.messages
            .map(mapMessage)
            .filter((msg): msg is ChatMessage => msg !== null)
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
      set({
        messages: nextMessages,
        cloudFiles:
          refreshed && (refreshed.files.length > 0 || currentState.cloudFiles.length === 0)
            ? refreshed.files.map(mapFileToArtifact)
            : currentState.cloudFiles,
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
      useUiStore.getState().pushToast(
        get().locale === 'en'
          ? `Compacted ${result.compacted_message_count} earlier messages; workspace files & SHA-256 artifacts preserved.`
          : `已压缩 ${result.compacted_message_count} 条早期对话，工作区文件与 SHA-256 产物链已完整保留。`,
        'success',
      );
      return true;
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      set({
        isCompactingContext: false,
        statusText: 'Compaction needs attention',
        errorMessage: message,
      });
      useUiStore.getState().pushToast(
        get().locale === 'en'
          ? `Context compaction failed: ${message}`
          : `上下文压缩失败：${message}`,
        'error',
      );
      return false;
    }
  },

  hydrateFromApi: async () => {
    if (storeRuntime.inFlightHydration) return storeRuntime.inFlightHydration;
    const hydrationGeneration = ++storeRuntime.activeHydrationGeneration;
    const workspaceGeneration = ++storeRuntime.activeWorkspaceHydrationGeneration;
    storeRuntime.inFlightHydration = (async () => {
      set({ isLoading: true, statusText: 'Loading sessions', errorMessage: null });
      try {
        const storedActiveId = readStoredActiveSessionId();
        const storedActiveProjectId = readStoredActiveProjectId();
        const { projectId: urlProjectId, sessionId: urlSessionId } = readUrlRouteScope();
        const prefetchId = urlSessionId
          ? urlSessionId === storedActiveId
            ? storedActiveId
            : null
          : storedActiveId;

        const prefetchSessionPromise = prefetchId
          ? refreshSessionProjection(prefetchId).catch(() => null)
          : null;

        const [projectsPayload, capabilities] = await Promise.all([
          fusionClient.listProjects(),
          fusionClient.getCapabilities().catch(() => null),
        ]);
        if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;
        const projects = projectsPayload.map(mapProject);
        const preferredProjectId = urlProjectId ?? storedActiveProjectId ?? get().activeProjectId;
        const activeProjectId =
          projects.find((project) => project.id === preferredProjectId)?.id ??
          projects[0]?.id ??
          defaultProject.id;
        const sessions =
          projects.length > 0
            ? await fusionClient
                .listProjectTasks(activeProjectId)
                .catch(() => fusionClient.listSessions())
            : await fusionClient.listSessions();
        if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;

        const mergeWorkspaceMetadata = (options?: { clearLoading?: boolean }) => {
          const currentState = get();
          const stateHasValidProject = projects.some((p) => p.id === currentState.activeProjectId);
          const nextActiveProjectId = stateHasValidProject
            ? currentState.activeProjectId
            : activeProjectId;
          if (!stateHasValidProject) {
            persistActiveProjectId(nextActiveProjectId);
          }
          const shouldMergeSessions =
            !stateHasValidProject || currentState.activeProjectId === activeProjectId;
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
        if (
          urlSessionId &&
          (isSwitchingSession(urlSessionId) ||
            (storeRuntime.lastLoadedSessionId === urlSessionId &&
              get().activeSessionId === urlSessionId))
        ) {
          mergeWorkspaceMetadata({ clearLoading: !isSwitchingSession(urlSessionId) });
          return;
        }

        persistActiveProjectId(activeProjectId);

        if (sessions.length > 0) {
          persistHasSeenOnboarding(true);
        }

        const activeId = urlSessionId ?? storedActiveId ?? get().activeSessionId;
        const target =
          urlSessionId ??
          sessions.find((session) => session.id === activeId)?.id ??
          sessions[0]?.id;
        if (target) {
          if (target === prefetchId && prefetchSessionPromise) {
            const prefetched = await prefetchSessionPromise;
            if (workspaceGeneration !== storeRuntime.activeWorkspaceHydrationGeneration) return;
            if (hydrationGeneration !== storeRuntime.activeHydrationGeneration) {
              mergeWorkspaceMetadata();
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
              storeRuntime.lastLoadedSessionId = session.id;
              set({
                projects,
                activeProjectId,
                sessions,
                capabilities,
                hasSeenOnboarding: true,
                activeSessionId: session.id,
                messages: (session.messages ?? [])
                  .map(mapMessage)
                  .filter((message): message is ChatMessage => message !== null),
                traces,
                cloudFiles: files.map(mapFileToArtifact),
                pendingMessageFiles: [],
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
                artifactAnchors: [],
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
          storeRuntime.lastLoadedSessionId = null;
          set({
            projects,
            activeProjectId,
            sessions,
            capabilities,
            activeSessionId: '',
            messages: [],
            traces: [],
            cloudFiles: [],
            pendingMessageFiles: [],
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
      storeRuntime.inFlightHydration = null;
    });
    return storeRuntime.inFlightHydration;
  },

  startNewSession: () => {
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    get().disconnectActiveStream();
    clearActiveSessionId();
    storeRuntime.lastLoadedSessionId = null;
    set({
      activeSessionId: '',
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      pendingMessageFiles: [],
      runs: [],
      composerDraft: '',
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
    const preservedPendingFiles =
      current.activeSessionId === sessionId ? current.pendingMessageFiles : [];
    get().disconnectActiveStream();
    const streamGeneration = storeRuntime.activeStreamGeneration;
    set({ isLoading: true, statusText: 'Loading session', errorMessage: null });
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
      const activeProjectId = session.project_id ?? get().activeProjectId;
      persistActiveProjectId(activeProjectId);
      storeRuntime.lastLoadedSessionId = session.id;
      set({
        activeSessionId: session.id,
        activeProjectId,
        messages: (session.messages ?? [])
          .map(mapMessage)
          .filter((message): message is ChatMessage => message !== null),
        traces,
        cloudFiles: files.map(mapFileToArtifact),
        pendingMessageFiles: preservedPendingFiles,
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
        artifactAnchors: current.activeSessionId === sessionId ? current.artifactAnchors : [],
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
        sessions: state.sessions.map((session) =>
          session.id === sessionId ? { ...session, ...updated } : session,
        ),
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
    set({
      sessions: previous.sessions.filter((session) => session.id !== sessionId),
      statusText: 'Deleting session',
    });
    try {
      await fusionClient.deleteSession(sessionId);
      if (previous.activeSessionId === sessionId) get().startNewSession();
      set({ statusText: 'Ready' });
    } catch (error) {
      set({
        sessions: previous.sessions,
        statusText: 'Delete needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },

  uploadCloudFiles: async (files) => {
    if (files.length === 0) return false;
    const projectId = get().activeProjectId;
    const originalSessionId = get().activeSessionId;
    const streamGeneration = storeRuntime.activeStreamGeneration;
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    set({ isLoading: true, statusText: 'Uploading files', errorMessage: null });
    let sessionId = originalSessionId;
    const uploadTask = (async () => {
      try {
        if (!sessionId) {
          const session = await createSessionForUpload(projectId, streamGeneration);
          sessionId = session.id;
          if (
            storeRuntime.activeStreamGeneration === streamGeneration &&
            get().activeProjectId === projectId &&
            get().activeSessionId === ''
          ) {
            persistActiveSessionId(session.id);
            if (session.project_id) persistActiveProjectId(session.project_id);
            set({
              activeSessionId: session.id,
              activeProjectId: session.project_id ?? projectId,
              messages: [],
              traces: [],
              planSteps: [],
              artifacts: [],
              cloudFiles: [],
              pendingMessageFiles: [],
            });
          }
        }
        const uploaded: Artifact[] = [];
        for (const file of files) {
          uploaded.push(mapFileToArtifact(await fusionClient.uploadFile(sessionId, file)));
        }
        const uploadedPaths = uploaded.map((file) => file.path ?? file.filename);
        const sessions = await fusionClient
          .listProjectTasks(projectId)
          .catch(() => get().sessions);
        if (
          storeRuntime.activeStreamGeneration === streamGeneration &&
          get().activeProjectId === projectId &&
          get().activeSessionId === sessionId
        ) {
          const uploadedIds = new Set(uploaded.map((file) => file.id));
          const uploadedPathSet = new Set(uploadedPaths);
          set((state) => ({
            cloudFiles: [
              ...state.cloudFiles.filter(
                (file) =>
                  !uploadedIds.has(file.id) &&
                  !uploadedPathSet.has(file.path ?? file.filename),
              ),
              ...uploaded,
            ],
            pendingMessageFiles: [
              ...state.pendingMessageFiles,
              ...uploadedPaths.filter((p) => !state.pendingMessageFiles.includes(p)),
            ],
            sessions,
            isLoading: false,
            statusText: 'Ready',
          }));
        }
        return true;
      } catch (error) {
        if (
          get().activeProjectId === projectId &&
          storeRuntime.activeStreamGeneration === streamGeneration &&
          (get().activeSessionId === sessionId ||
            (!originalSessionId && get().activeSessionId === ''))
        ) {
          set({
            isLoading: false,
            statusText: 'Upload needs attention',
            errorMessage: error instanceof Error ? error.message : String(error),
          });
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
    }
  },

  deleteCloudFile: async (fileId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return false;
    const previousFiles = get().cloudFiles;
    const previousPendingMessageFiles = get().pendingMessageFiles;
    const target = previousFiles.find((file) => file.id === fileId);
    const targetPath = target?.path ?? target?.filename;
    set((state) => ({
      cloudFiles: state.cloudFiles.filter((file) => file.id !== fileId),
      pendingMessageFiles: targetPath
        ? state.pendingMessageFiles.filter((path) => path !== targetPath)
        : state.pendingMessageFiles,
      artifactPreview:
        state.artifactPreview.artifactId === fileId ? { kind: 'empty' } : state.artifactPreview,
      errorMessage: null,
    }));
    try {
      await fusionClient.deleteFile(sessionId, fileId);
      set({ statusText: 'Ready' });
      return true;
    } catch (error) {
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
