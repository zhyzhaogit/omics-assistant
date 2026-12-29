import type { StateCreator } from 'zustand';
import { fusionClient } from '../../api/fusionClient';
import {
  clearActiveSessionId,
  defaultProject,
  EMPTY_SESSION_TELEMETRY,
  mapProject,
  persistActiveProjectId,
} from '../storeHelpers';
import { storeRuntime, type OmicsStoreState } from './runtimeContext';
import { saveSessionDraft } from './sessionSlice';

export type ProjectSlice = Pick<
  OmicsStoreState,
  'toggleProjectTasksExpanded' | 'switchProject' | 'createProject' | 'renameProject' | 'deleteProject'
>;

export const createProjectSlice: StateCreator<OmicsStoreState, [], [], ProjectSlice> = (set, get) => ({
  toggleProjectTasksExpanded: () => set((state) => ({ projectTasksExpanded: !state.projectTasksExpanded })),

  switchProject: async (projectId) => {
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeWorkspaceHydrationGeneration += 1;
    const sessionLoadGeneration = ++storeRuntime.activeSessionLoadGeneration;
    get().disconnectActiveStream();
    set({ isLoading: true, statusText: 'Loading project tasks', errorMessage: null });
    try {
      const sessions = await fusionClient.listProjectTasks(projectId);
      if (sessionLoadGeneration !== storeRuntime.activeSessionLoadGeneration) return;
      saveSessionDraft(get());
      clearActiveSessionId();
      persistActiveProjectId(projectId);
      set({
        activeProjectId: projectId,
        sessions,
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
        isStreaming: false,
        isStoppingRun: false,
        activeRunId: null,
        lastSequenceByRun: {},
        isLoading: false,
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
    } catch (error) {
      if (sessionLoadGeneration !== storeRuntime.activeSessionLoadGeneration) return;
      set({
        isLoading: false,
        statusText: 'Project needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },

  createProject: async () => {
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeWorkspaceHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    get().disconnectActiveStream();
    set({ isLoading: true, statusText: 'Creating project', errorMessage: null });
    try {
      const project = mapProject(
        await fusionClient.createProject(get().locale === 'zh' ? '新建组学助手项目' : 'New Omics Assistant Project'),
      );
      const sessions = await fusionClient.listProjectTasks(project.id);
      saveSessionDraft(get());
      clearActiveSessionId();
      persistActiveProjectId(project.id);
      set((state) => ({
        projects: [...state.projects, project],
        activeProjectId: project.id,
        sessions,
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
        isStreaming: false,
        isStoppingRun: false,
        activeRunId: null,
        lastSequenceByRun: {},
        isLoading: false,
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
      }));
    } catch (error) {
      set({
        isLoading: false,
        statusText: 'Project create needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },

  renameProject: async (projectId, title) => {
    const nextTitle = title.trim();
    if (!nextTitle) return;
    const previousProjects = get().projects;
    set((state) => ({
      projects: state.projects.map((project) =>
        project.id === projectId ? { ...project, title: nextTitle } : project,
      ),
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
      set({
        projects: previousProjects,
        statusText: 'Project rename needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },

  deleteProject: async (projectId) => {
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeWorkspaceHydrationGeneration += 1;
    const previousProjects = get().projects;
    const previousSessions = get().sessions;
    const previousActiveProjectId = get().activeProjectId;
    const remainingProjects = previousProjects.filter((project) => project.id !== projectId);
    const nextProjectId = remainingProjects[0]?.id ?? defaultProject.id;
    persistActiveProjectId(nextProjectId);
    set({
      projects: remainingProjects,
      activeProjectId: nextProjectId,
      sessions: [],
      statusText: 'Archiving project',
      errorMessage: null,
    });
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
});
