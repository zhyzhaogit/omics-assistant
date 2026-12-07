import { create } from 'zustand';
import type { Locale } from '../i18n';
import {
  ApiStatusError,
  fusionClient,
  type ApiRun,
  type SessionDetail,
} from '../api/fusionClient';
import { AuthExpiredError } from '../auth/authClient';
import {
  type AgentEvent,
  type StudyDesignContext,
} from '../domain/agentEvents';
import { routeAgentEvent } from '../services/agentEventRouter';
import { dedupeArtifactsByPath, handleArtifactCreated } from './reducers/artifactReducer';
import { handlePlanStepEvent, handleTodoWrite } from './reducers/planReducer';
import { summarizeTaskTitle } from '../utils/taskTitler';
import {
  appendTrace,
  type Artifact,
  type ArtifactPreviewState,
  type ChatMessage,
  clearActiveProjectId,
  clearActiveSessionId,
  defaultProject,
  mapFileToArtifact,
  mapMessage,
  mapPlanStep,
  mapProject,
  mapRun,
  mergeRunSnapshots,
  type OmicsState,
  persistActiveProjectId,
  persistActiveSessionId,
  persistHasSeenOnboarding,
  persistLocale,
  planApprovalFromApi,
  planApprovalFromDecisionEvent,
  planApprovalFromEvent,
  type PlanStep,
  type ProjectSummary,
  readInitialActiveSessionId,
  readStoredActiveProjectId,
  readStoredActiveSessionId,
  readStoredHasSeenOnboarding,
  readStoredLocale,
  refreshCancelledSession,
  refreshSessionProjection,
  restoredRunActivity,
  type RunSummary,
  type TaskStatus,
  type TraceEvent,
} from './storeHelpers';
import { createArtifactSlice } from './slices/artifactSlice';
import { createPlanSlice } from './slices/planSlice';

export type {
  Artifact,
  ArtifactPreviewState,
  ChatMessage,
  PlanStep,
  ProjectSummary,
  RunSummary,
  TaskStatus,
  TraceEvent,
};

let inFlightHydration: Promise<void> | null = null;
interface InFlightUpload {
  projectId: string;
  streamGeneration: number;
  promise: Promise<boolean>;
}
const inFlightUploads = new Set<InFlightUpload>();
const uploadSessionCreations = new Map<string, Promise<SessionDetail>>();
let activeHydrationGeneration = 0;
let activeSessionLoadGeneration = 0;
let activeStreamGeneration = 0;

function uploadsForContext(projectId: string, streamGeneration: number): InFlightUpload[] {
  return [...inFlightUploads].filter((upload) => (
    upload.projectId === projectId && upload.streamGeneration === streamGeneration
  ));
}

function createSessionForUpload(projectId: string, streamGeneration: number): Promise<SessionDetail> {
  const key = JSON.stringify([projectId, streamGeneration]);
  const existing = uploadSessionCreations.get(key);
  if (existing) return existing;
  const creation = fusionClient.createSession(projectId).finally(() => {
    if (uploadSessionCreations.get(key) === creation) uploadSessionCreations.delete(key);
  });
  uploadSessionCreations.set(key, creation);
  return creation;
}

async function waitForUploads(projectId: string, streamGeneration: number): Promise<boolean> {
  while (true) {
    const uploads = uploadsForContext(projectId, streamGeneration);
    if (uploads.length === 0) return true;
    const results = await Promise.all(uploads.map((upload) => upload.promise));
    if (results.some((uploaded) => !uploaded)) return false;
  }
}

export const useOmicsStore = create<OmicsState>((set, get, api) => ({
  activeSessionId: readInitialActiveSessionId(),
  activeProjectId: readStoredActiveProjectId() ?? defaultProject.id,
  hasSeenOnboarding: readStoredHasSeenOnboarding(),
  locale: readStoredLocale(),
  projectTasksExpanded: false,
  projects: [],
  cloudFiles: [],
  pendingMessageFiles: [],
  messages: [],
  traces: [],
  planSteps: [],
  artifacts: [],
  sessions: [],
  runs: [],
  capabilities: null,
  composerDraft: '',
  composerHistory: [],
  composerHistoryCursor: null,
  statusText: 'Ready',
  isLoading: false,
  isStreaming: false,
  activeRunId: null,
  errorMessage: null,
  replayUrl: null,
  isExportingDossier: false,
  artifactPreview: { kind: 'empty' },
  planApproval: { status: 'idle' },
  focusedStepId: null,
  governance: null,
  dismissOnboarding: () => {
    persistHasSeenOnboarding(true);
    set({ hasSeenOnboarding: true });
  },
  setLocale: (locale) => {
    persistLocale(locale);
    set({ locale });
  },
  toggleLocale: () => set((state) => {
    const locale: Locale = state.locale === 'zh' ? 'en' : 'zh';
    persistLocale(locale);
    return { locale };
  }),
  toggleProjectTasksExpanded: () => set((state) => ({ projectTasksExpanded: !state.projectTasksExpanded })),
  switchProject: async (projectId) => {
    activeHydrationGeneration += 1;
    const sessionLoadGeneration = ++activeSessionLoadGeneration;
    activeStreamGeneration += 1;
    const current = get();
    if (current.isStreaming) {
      fusionClient.abortActiveStream();
    }
    set({ isLoading: true, statusText: 'Loading project tasks', errorMessage: null });
    try {
      const sessions = await fusionClient.listProjectTasks(projectId);
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      clearActiveSessionId();
      persistActiveProjectId(projectId);
      set({
        activeProjectId: projectId,
        sessions,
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
        isStreaming: false,
        activeRunId: null,
        isLoading: false,
        statusText: 'Ready',
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: { status: 'idle' },
        governance: null,
      });
    } catch (error) {
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      set({ isLoading: false, statusText: 'Project needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  createProject: async () => {
    activeHydrationGeneration += 1;
    activeSessionLoadGeneration += 1;
    activeStreamGeneration += 1;
    const current = get();
    if (current.isStreaming) {
      fusionClient.abortActiveStream();
    }
    set({ isLoading: true, statusText: 'Creating project', errorMessage: null });
    try {
      const project = mapProject(await fusionClient.createProject(get().locale === 'zh' ? '新建组学助手项目' : 'New Omics Assistant Project'));
      const sessions = await fusionClient.listProjectTasks(project.id);
      clearActiveSessionId();
      persistActiveProjectId(project.id);
      set((state) => ({
        projects: [...state.projects, project],
        activeProjectId: project.id,
        sessions,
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
        isStreaming: false,
        activeRunId: null,
        isLoading: false,
        statusText: 'Ready',
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: { status: 'idle' },
        governance: null,
      }));
    } catch (error) {
      set({ isLoading: false, statusText: 'Project create needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  renameProject: async (projectId, title) => {
    const nextTitle = title.trim();
    if (!nextTitle) return;
    const previousProjects = get().projects;
    set((state) => ({
      projects: state.projects.map((project) => (project.id === projectId ? { ...project, title: nextTitle } : project)),
      statusText: 'Renaming project',
      errorMessage: null,
    }));
    try {
      const project = mapProject(await fusionClient.updateProject(projectId, nextTitle));
      set((state) => ({
        projects: state.projects.map((candidate) => (candidate.id === projectId ? project : candidate)),
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ projects: previousProjects, statusText: 'Project rename needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  deleteProject: async (projectId) => {
    const previousProjects = get().projects;
    const previousSessions = get().sessions;
    const previousActiveProjectId = get().activeProjectId;
    const remainingProjects = previousProjects.filter((project) => project.id !== projectId);
    const nextProjectId = remainingProjects[0]?.id ?? defaultProject.id;
    persistActiveProjectId(nextProjectId);
    set({ projects: remainingProjects, activeProjectId: nextProjectId, sessions: [], statusText: 'Archiving project', errorMessage: null });
    try {
      await fusionClient.deleteProject(projectId);
      const sessions = await fusionClient.listProjectTasks(nextProjectId).catch(() => []);
      set({ sessions, statusText: 'Ready' });
    } catch (error) {
      set({
        projects: previousProjects,
        sessions: previousSessions,
        activeProjectId: previousActiveProjectId,
        statusText: 'Project archive needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      persistActiveProjectId(previousActiveProjectId);
    }
  },
  setComposerDraft: (composerDraft) => set({ composerDraft, composerHistoryCursor: null }),
  recallPreviousComposerHistory: () =>
    set((state) => {
      if (state.composerHistory.length === 0) return {};
      const nextCursor =
        state.composerHistoryCursor === null ? state.composerHistory.length - 1 : Math.max(0, state.composerHistoryCursor - 1);
      return { composerDraft: state.composerHistory[nextCursor], composerHistoryCursor: nextCursor };
    }),
  recallNextComposerHistory: () =>
    set((state) => {
      if (state.composerHistoryCursor === null) return {};
      if (state.composerHistoryCursor >= state.composerHistory.length - 1) {
        return { composerDraft: '', composerHistoryCursor: null };
      }
      const nextCursor = state.composerHistoryCursor + 1;
      return { composerDraft: state.composerHistory[nextCursor], composerHistoryCursor: nextCursor };
    }),
  hydrateFromApi: async () => {
    if (inFlightHydration) return inFlightHydration;
    const hydrationGeneration = ++activeHydrationGeneration;
    inFlightHydration = (async () => {
      set({ isLoading: true, statusText: 'Loading sessions', errorMessage: null });
      try {
        const storedActiveId = readStoredActiveSessionId();
        const storedActiveProjectId = readStoredActiveProjectId();

        const prefetchSessionPromise = storedActiveId
          ? refreshSessionProjection(storedActiveId).catch(() => null)
          : null;

        const [projectsPayload, capabilities] = await Promise.all([
          fusionClient.listProjects(),
          fusionClient.getCapabilities().catch(() => null),
        ]);
        if (hydrationGeneration !== activeHydrationGeneration) return;
        const projects = projectsPayload.map(mapProject);
        const preferredProjectId = storedActiveProjectId ?? get().activeProjectId;
        const activeProjectId = projects.find((project) => project.id === preferredProjectId)?.id ?? projects[0]?.id ?? defaultProject.id;
        const sessions = projects.length > 0
          ? await fusionClient.listProjectTasks(activeProjectId).catch(() => fusionClient.listSessions())
          : await fusionClient.listSessions();
        if (hydrationGeneration !== activeHydrationGeneration) return;
        persistActiveProjectId(activeProjectId);

        if (sessions.length > 0) {
          persistHasSeenOnboarding(true);
        }

        const activeId = storedActiveId ?? get().activeSessionId;
        const target = sessions.find((session) => session.id === activeId)?.id ?? sessions[0]?.id;
        if (target) {
          if (target === storedActiveId && prefetchSessionPromise) {
            const prefetched = await prefetchSessionPromise;
            if (hydrationGeneration !== activeHydrationGeneration) return;
            if (prefetched) {
              const { session, traces, files, artifacts, planSteps, runs, planApproval, governance, runActivity } = prefetched;
              const targetProjectId = session.project_id ?? activeProjectId;
              persistActiveProjectId(targetProjectId);
              persistActiveSessionId(session.id);
              set({
                projects,
                activeProjectId: activeProjectId,
                sessions,
                capabilities,
                hasSeenOnboarding: true,
                activeSessionId: session.id,
                messages: (session.messages ?? []).map(mapMessage).filter((message): message is ChatMessage => message !== null),
                traces,
                cloudFiles: files.map(mapFileToArtifact),
                pendingMessageFiles: [],
                artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
                planSteps: planSteps.map(mapPlanStep),
                runs: runs.map(mapRun),
                isLoading: false,
                ...runActivity,
                replayUrl: null,
                artifactPreview: { kind: 'empty' },
                focusedStepId: null,
                planApproval: planApprovalFromApi(planApproval),
                governance: governance ?? null,
              });
              return;
            }
          }
          set({ projects, activeProjectId: activeProjectId, sessions, capabilities });
          await get().switchSession(target);
        } else {
          clearActiveSessionId();
          set({
            projects,
            activeProjectId: activeProjectId,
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
            activeRunId: null,
            statusText: 'Ready',
            replayUrl: null,
            artifactPreview: { kind: 'empty' },
            focusedStepId: null,
            planApproval: { status: 'idle' },
            governance: null,
          });
        }
      } catch (error) {
        set({ isLoading: false, statusText: 'Connection needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
      }
    })().finally(() => {
      inFlightHydration = null;
    });
    return inFlightHydration;
  },
  startNewSession: () => {
    activeHydrationGeneration += 1;
    activeSessionLoadGeneration += 1;
    activeStreamGeneration += 1;
    const current = get();
    if (current.isStreaming) {
      fusionClient.abortActiveStream();
    }
    clearActiveSessionId();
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
      activeRunId: null,
      statusText: 'Ready',
      errorMessage: null,
      replayUrl: null,
      artifactPreview: { kind: 'empty' },
      focusedStepId: null,
      planApproval: { status: 'idle' },
    });
  },
  switchSession: async (sessionId) => {
    activeHydrationGeneration += 1;
    const sessionLoadGeneration = ++activeSessionLoadGeneration;
    activeStreamGeneration += 1;
    const current = get();
    const preservedPendingFiles = current.activeSessionId === sessionId ? current.pendingMessageFiles : [];
    if (current.isStreaming) {
      fusionClient.abortActiveStream();
    }
    set({ isLoading: true, statusText: 'Loading session', errorMessage: null });
    try {
      const { session, traces, files, artifacts, planSteps, runs, planApproval, governance, runActivity } = await refreshSessionProjection(sessionId);
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      const activeProjectId = session.project_id ?? get().activeProjectId;
      persistActiveProjectId(activeProjectId);
      set({
        activeSessionId: session.id,
        activeProjectId,
        messages: (session.messages ?? []).map(mapMessage).filter((message): message is ChatMessage => message !== null),
        traces,
        cloudFiles: files.map(mapFileToArtifact),
        pendingMessageFiles: preservedPendingFiles,
        artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
        planSteps: planSteps.map(mapPlanStep),
        runs: runs.map(mapRun),
        isLoading: false,
        ...runActivity,
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: planApprovalFromApi(planApproval),
        governance: governance ?? null,
      });
      persistActiveSessionId(session.id);
    } catch (error) {
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      set({
        isLoading: false,
        isStreaming: current.isStreaming,
        activeRunId: current.activeRunId,
        statusText: 'Session needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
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
    set({ sessions: previous.sessions.filter((session) => session.id !== sessionId), statusText: 'Deleting session' });
    try {
      await fusionClient.deleteSession(sessionId);
      if (previous.activeSessionId === sessionId) get().startNewSession();
      set({ statusText: 'Ready' });
    } catch (error) {
      set({ sessions: previous.sessions, statusText: 'Delete needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  uploadCloudFiles: async (files) => {
    if (files.length === 0) return;
    const projectId = get().activeProjectId;
    const originalSessionId = get().activeSessionId;
    const streamGeneration = activeStreamGeneration;
    activeHydrationGeneration += 1;
    activeSessionLoadGeneration += 1;
    set({ isLoading: true, statusText: 'Uploading files', errorMessage: null });
    let sessionId = originalSessionId;
    const uploadTask = (async () => {
      try {
        if (!sessionId) {
          const session = await createSessionForUpload(projectId, streamGeneration);
          sessionId = session.id;
          if (
            activeStreamGeneration === streamGeneration
            && get().activeProjectId === projectId
            && get().activeSessionId === ''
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
        const sessions = await fusionClient.listProjectTasks(projectId).catch(() => get().sessions);
        if (
          activeStreamGeneration === streamGeneration
          && get().activeProjectId === projectId
          && get().activeSessionId === sessionId
        ) {
          const uploadedIds = new Set(uploaded.map((file) => file.id));
          const uploadedPathSet = new Set(uploadedPaths);
          set((state) => ({
            cloudFiles: [
              ...state.cloudFiles.filter(
                (file) => !uploadedIds.has(file.id) && !uploadedPathSet.has(file.path ?? file.filename),
              ),
              ...uploaded,
            ],
            pendingMessageFiles: [...state.pendingMessageFiles, ...uploadedPaths.filter((p) => !state.pendingMessageFiles.includes(p))],
            sessions,
            isLoading: false,
            statusText: 'Ready',
          }));
        }
        return true;
      } catch (error) {
        if (
          get().activeProjectId === projectId
          && activeStreamGeneration === streamGeneration
          && (get().activeSessionId === sessionId || (!originalSessionId && get().activeSessionId === ''))
        ) {
          set({ isLoading: false, statusText: 'Upload needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
        }
        return false;
      }
    })();
    const upload = { projectId, streamGeneration, promise: uploadTask };
    inFlightUploads.add(upload);
    try {
      await uploadTask;
    } finally {
      inFlightUploads.delete(upload);
    }
  },
  deleteCloudFile: async (fileId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return;
    const previousFiles = get().cloudFiles;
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
    } catch (error) {
      set({
        cloudFiles: previousFiles,
        statusText: 'File delete needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  removePendingMessageFile: (path) => {
    set((state) => ({
      pendingMessageFiles: state.pendingMessageFiles.filter((item) => item !== path),
    }));
  },
  clearErrorMessage: () => set({ errorMessage: null }),
  submitMessage: async (message, designContext, onAccepted) => {
    const trimmed = message.trim();
    if (!trimmed) return;
    const requestGeneration = activeStreamGeneration;
    const requestProjectId = get().activeProjectId;
    if (uploadsForContext(requestProjectId, requestGeneration).length > 0) {
      const uploadsSucceeded = await waitForUploads(requestProjectId, requestGeneration);
      if (!uploadsSucceeded || requestGeneration !== activeStreamGeneration) return;
    }
    if (get().isStreaming) return;
    const previousMessages = get().messages;
    const previousSessions = get().sessions;
    const previousComposerDraft = get().composerDraft;
    const previousComposerHistory = get().composerHistory;
    const previousComposerHistoryCursor = get().composerHistoryCursor;
    activeHydrationGeneration += 1;
    activeSessionLoadGeneration += 1;
    const streamGeneration = ++activeStreamGeneration;
    const messageFiles = get().pendingMessageFiles;
    let sessionId = get().activeSessionId;
    const optimisticTitle = summarizeTaskTitle(trimmed);
    const now = Date.now();
    const userMessage: ChatMessage = { id: `local-user-${now}`, role: 'user', content: trimmed, createdAt: new Date(now).toISOString() };
    const streamingPlaceholder: ChatMessage = {
      id: 'streaming-assistant',
      role: 'assistant',
      content: '',
      createdAt: new Date(now + 1).toISOString(),
      isPending: true,
      pendingLabel: '正在生成回答…',
    };
    persistHasSeenOnboarding(true);
    set((state) => ({
      hasSeenOnboarding: true,
      composerDraft: '',
      composerHistory: state.composerHistory[state.composerHistory.length - 1] === trimmed ? state.composerHistory : [...state.composerHistory, trimmed].slice(-50),
      composerHistoryCursor: null,
      pendingMessageFiles: [],
      messages: [...state.messages, userMessage, streamingPlaceholder],
      sessions: sessionId
        ? state.sessions.map((session) => (
            session.id === sessionId && (!session.title || session.title === session.id)
              ? { ...session, title: optimisticTitle }
              : session
          ))
        : state.sessions,
      traces: state.traces,
      isStreaming: true,
      activeRunId: null,
      statusText: 'Streaming',
      errorMessage: null,
    }));
    try {
      if (!sessionId) {
        const session = await fusionClient.createSession(get().activeProjectId);
        if (streamGeneration !== activeStreamGeneration) return;
        sessionId = session.id;
        persistActiveSessionId(session.id);
        if (session.project_id) persistActiveProjectId(session.project_id);
        set({
          activeSessionId: session.id,
          activeProjectId: session.project_id ?? get().activeProjectId,
          sessions: [{ ...session, title: optimisticTitle }, ...get().sessions.filter((item) => item.id !== session.id)],
          planSteps: [],
          artifacts: [],
          cloudFiles: [],
          runs: [],
          planApproval: { status: 'idle' },
        });
      }
      let assistantContent = '';
      let accepted = false;
      await fusionClient.streamMessage(
        sessionId,
        trimmed,
        messageFiles,
        (event) => {
          if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
          if (!accepted) {
            accepted = true;
            onAccepted?.();
          }
          if (event.run_id && get().activeRunId !== event.run_id) {
            set({ activeRunId: event.run_id });
          }
          routeAgentEvent(event as AgentEvent, {
            onAssistantDelta: (content, event) => {
              const streamingAssistantCreatedAt = event.timestamp ?? new Date().toISOString();
              assistantContent += content;
              set((state) => {
                const messages = [...state.messages];
                const last = messages[messages.length - 1];
                if (last?.id === 'streaming-assistant') {
                  messages[messages.length - 1] = { ...last, content: assistantContent, createdAt: last.createdAt ?? streamingAssistantCreatedAt, isPending: false, pendingLabel: undefined };
                } else {
                  messages.push({ id: 'streaming-assistant', role: 'assistant', content: assistantContent, createdAt: streamingAssistantCreatedAt, isPending: false });
                }
                return { messages };
              });
            },
            onFinalAnswer: (content, event) => {
              if (!content) return;
              assistantContent = content;
              set((state) => ({
                messages: [
                  ...state.messages.filter((candidate) => candidate.id !== 'streaming-assistant'),
                  { id: `assistant-${Date.now()}`, role: 'assistant', content, createdAt: event.timestamp ?? new Date().toISOString() },
                ],
              }));
            },
            onArtifactCreated: (agentEvent) => set((state) => ({ artifacts: handleArtifactCreated(state.artifacts, agentEvent) })),
            onPlanEvent: (agentEvent) => set((state) => ({ planSteps: handlePlanStepEvent(state.planSteps, agentEvent) })),
            onPlanApprovalPending: (agentEvent) => set((state) => ({ planApproval: planApprovalFromEvent(agentEvent, state.planSteps) })),
            onPlanApprovalExit: () => set({ planApproval: { status: 'idle' } }),
            onPlanApprovalDecision: (agentEvent) => set((state) => ({ planApproval: planApprovalFromDecisionEvent(agentEvent, state.planApproval) })),
            onTrace: (agentEvent) => set((state) => {
              const metadata = agentEvent.metadata ?? {};
              const isHeartbeat = metadata.phase === 'runtime_heartbeat';
              const elapsedSeconds = Number(metadata.elapsed_seconds);
              const messages = isHeartbeat && Number.isFinite(elapsedSeconds)
                ? state.messages.map((candidate) => (
                    candidate.id === 'streaming-assistant' && candidate.isPending
                      ? { ...candidate, pendingLabel: `分析仍在进行 · ${Math.round(elapsedSeconds)} 秒` }
                      : candidate
                  ))
                : state.messages;
              const resetId = `namespace-reset-${agentEvent.run_id}`;
              const showReset = metadata.namespace_reset === true && !messages.some((message) => message.id === resetId);
              return {
                traces: appendTrace(state, agentEvent),
                messages: showReset ? [...messages, {
                  id: resetId, role: 'assistant' as const,
                  content: 'Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
                }] : messages,
                ...(agentEvent.type === 'error' ? { errorMessage: agentEvent.content ?? '运行失败，请检查执行记录。' } : {}),
              };
            }),
          });
        },
        undefined,
        designContext,
      );
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      const [sessions, runRefresh, artifacts, planSteps, projection] = await Promise.all([
        fusionClient.listProjectTasks(get().activeProjectId).catch(() => get().sessions),
        fusionClient.listRuns(sessionId)
          .then((runs) => ({ confirmed: true, runs }))
          .catch(() => ({ confirmed: false, runs: [] as ApiRun[] })),
        fusionClient.listArtifacts(sessionId).catch(() => []),
        fusionClient.listPlan(sessionId).catch(() => []),
        fusionClient.getProjection(sessionId).catch(() => null),
      ]);
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      const projectedRuns = projection
        ? (projection.active_run && !(projection.runs ?? []).some((run) => run.id === projection.active_run?.id)
            ? [projection.active_run, ...(projection.runs ?? [])]
            : (projection.runs ?? []))
        : [];
      const projectionHasRunState = projection !== null
        && (projection.runs !== undefined || projection.active_run !== undefined);
      const runStateConfirmed = runRefresh.confirmed || projectionHasRunState;
      const runs = runRefresh.confirmed ? mergeRunSnapshots(runRefresh.runs, projectedRuns) : projectedRuns;
      const liveArtifacts = get().artifacts;
      const livePlanSteps = get().planSteps;
      const projectedArtifacts = dedupeArtifactsByPath(artifacts.map(mapFileToArtifact));
      const refreshedActivity = restoredRunActivity(runs);
      const currentRunState = get();
      const cancellationStillPending = refreshedActivity.isStreaming
        && refreshedActivity.activeRunId === currentRunState.activeRunId
        && currentRunState.statusText === '正在停止，等待执行结束确认';
      const runActivity = runStateConfirmed
        ? {
            ...refreshedActivity,
            ...(cancellationStillPending ? { statusText: '正在停止，等待执行结束确认' } : {}),
          }
        : {
            isStreaming: currentRunState.isStreaming,
            activeRunId: currentRunState.activeRunId,
            statusText: currentRunState.isStreaming
              ? (currentRunState.statusText === '正在停止，等待执行结束确认'
                  ? currentRunState.statusText
                  : '等待运行结束确认')
              : currentRunState.statusText,
          };
      const failedRun = runs.find((run) => run.id === get().activeRunId && run.status === 'failed');
      set({
        sessions,
        runs: runs.map(mapRun),
        artifacts: projectedArtifacts.length > 0 ? projectedArtifacts : liveArtifacts,
        planSteps: planSteps.length > 0 ? planSteps.map(mapPlanStep) : livePlanSteps,
        governance: projection?.governance ?? get().governance,
        ...runActivity,
        ...(failedRun?.error_summary ? { errorMessage: failedRun.error_summary } : {}),
      });
    } catch (error) {
      if (streamGeneration !== activeStreamGeneration || (sessionId && get().activeSessionId !== sessionId)) return;
      const rejectedDesign = Boolean(designContext) && error instanceof ApiStatusError && error.status === 422;
      if (rejectedDesign) {
        set({
          messages: previousMessages,
          sessions: previousSessions,
          pendingMessageFiles: messageFiles,
          composerDraft: previousComposerDraft || trimmed,
          composerHistory: previousComposerHistory,
          composerHistoryCursor: previousComposerHistoryCursor,
          isStreaming: false,
          activeRunId: null,
          statusText: 'Ready',
          errorMessage: null,
        });
        throw error;
      }
      const isAbort =
        (error instanceof Error && error.name === 'AbortError') ||
        (error instanceof DOMException && error.name === 'AbortError');
      const unconfirmedRunId = get().activeRunId;
      if (unconfirmedRunId) {
        const unconfirmedStatus = get().statusText === '正在停止，等待执行结束确认'
          ? '正在停止，等待执行结束确认'
          : '等待运行结束确认';
        if (isAbort) {
          set((state) => {
            const messages = [...state.messages];
            const last = messages[messages.length - 1];
            if (last?.id === 'streaming-assistant') {
              if (last.content.trim()) {
                messages[messages.length - 1] = {
                  ...last,
                  isPending: false,
                  pendingLabel: undefined,
                };
              } else {
                messages.pop();
              }
            }
            return {
              messages,
              isStreaming: true,
              activeRunId: unconfirmedRunId,
              statusText: unconfirmedStatus,
              errorMessage: null,
            };
          });
        } else {
          set((state) => ({
            traces: [...state.traces, { id: `error-${Date.now()}`, title: 'Connection needs attention', status: 'failed', duration: 'live', details: error instanceof Error ? error.message : String(error) }],
            isStreaming: true,
            activeRunId: unconfirmedRunId,
            statusText: unconfirmedStatus,
            errorMessage: error instanceof Error ? error.message : String(error),
          }));
        }
        return;
      }
      if (isAbort) {
        set((state) => {
          const messages = [...state.messages];
          const last = messages[messages.length - 1];
          if (last?.id === 'streaming-assistant') {
            if (last.content.trim()) {
              messages[messages.length - 1] = {
                ...last,
                isPending: false,
                pendingLabel: undefined,
              };
            } else {
              messages.pop();
            }
          }
          return {
            messages,
            isStreaming: false,
            activeRunId: null,
            statusText: 'Ready',
            errorMessage: null,
          };
        });
        return;
      }
      const authExpired = error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError');
      const rateLimited = error instanceof ApiStatusError && error.status === 429;
      set((state) => ({
        traces: [...state.traces, { id: `error-${Date.now()}`, title: 'Connection needs attention', status: 'failed', duration: 'live', details: error instanceof Error ? error.message : String(error) }],
        isStreaming: false,
        activeRunId: null,
        composerDraft: authExpired ? trimmed : state.composerDraft,
        statusText: rateLimited ? 'Retry later' : 'Connection needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      }));
    }
  },
  stopStreaming: async () => {
    const state = get();
    if (!state.isStreaming) return;
    const sessionId = state.activeSessionId;
    let runId = state.activeRunId;
    const projectId = state.activeProjectId;
    const streamGeneration = activeStreamGeneration;
    let namespaceReset = false;
    try {
      if (sessionId && !runId) {
        runId = (await fusionClient.listRuns(sessionId)).find((run) => run.status === 'running')?.id ?? null;
      }
      if (!sessionId || !runId) {
        set({ statusText: '等待运行标识', errorMessage: '尚未获取运行标识，请稍后重试停止。' });
        return;
      }
      set({ statusText: '正在停止，等待执行结束确认', errorMessage: null });
      const cancellation = await fusionClient.cancelRun(sessionId, runId);
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      if (!cancellation.terminated) {
        set({ statusText: '正在停止，等待执行结束确认', errorMessage: null });
        return;
      }
      namespaceReset = cancellation.namespace_reset;
    } catch (error) {
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      set({ statusText: '停止未确认', errorMessage: error instanceof Error ? error.message : String(error) });
      return;
    }
    activeStreamGeneration += 1;
    fusionClient.abortActiveStream();

    set((curr) => {
      const messages = [...curr.messages];
      const last = messages[messages.length - 1];
      if (last?.id === 'streaming-assistant') {
        if (last.content.trim()) {
          messages[messages.length - 1] = {
            ...last,
            isPending: false,
            pendingLabel: undefined,
          };
        } else {
          messages.pop();
        }
      }
      return {
        messages: namespaceReset ? [...messages, {
          id: `namespace-reset-${runId}`, role: 'assistant' as const,
          content: '执行已停止，Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
        }] : messages,
        isStreaming: false,
        activeRunId: null,
        statusText: 'Ready',
        errorMessage: null,
      };
    });
    if (!sessionId) return;
    try {
      const refreshed = await refreshCancelledSession(sessionId, projectId);
      if (get().activeSessionId !== sessionId) return;
      set({
        sessions: refreshed.sessions,
        runs: refreshed.runs.map(mapRun),
        artifacts: dedupeArtifactsByPath(refreshed.artifacts.map(mapFileToArtifact)),
        planSteps: refreshed.planSteps.map(mapPlanStep),
      });
    } catch {
      // The stopped stream is already cleared locally; refresh is best-effort.
    }
  },
  ...createArtifactSlice(set, get, api),
  ...createPlanSlice(set, get, api),
}));

if (typeof window !== 'undefined') {
  window.addEventListener('biomni:auth-restored', () => {
    const { activeSessionId, hydrateFromApi } = useOmicsStore.getState();
    if (activeSessionId) void hydrateFromApi();
  });
}
