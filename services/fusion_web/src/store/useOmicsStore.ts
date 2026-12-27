import { create, type StateCreator } from 'zustand';
import type { ExecutionMode } from '../domain/agentEvents';
import {
  type Artifact,
  type ArtifactPreviewState,
  type ChatMessage,
  type ComposerPrefill,
  defaultProject,
  EMPTY_SESSION_TELEMETRY,
  type PlanStep,
  type ProjectSummary,
  type PromptTemplate,
  readInitialActiveSessionId,
  readStoredActiveProjectId,
  readStoredHasSeenOnboarding,
  readStoredLocale,
  type RunSummary,
  type RunUsageTelemetry,
  type SessionTelemetry,
  type StopProofReceipt,
  type TaskStatus,
  type TraceEvent,
} from './storeHelpers';
import { createArtifactSlice, type ArtifactAnchor, type ArtifactSlice } from './slices/artifactSlice';
import { createPlanSlice } from './slices/planSlice';
import { createProjectSlice } from './slices/projectSlice';
import {
  isAwaitingStopConfirmation,
  STOP_CONFIRMATION_STATUS_TEXT,
  storeRuntime,
  type OmicsStoreState,
} from './slices/runtimeContext';
import { createSessionSlice } from './slices/sessionSlice';
import { __setReconnectDelayForTests, createStreamSlice } from './slices/streamSlice';
import { createWorkbenchSlice } from './slices/workbenchSlice';

export { __setReconnectDelayForTests, isAwaitingStopConfirmation, STOP_CONFIRMATION_STATUS_TEXT, type OmicsStoreState };

export type {
  Artifact,
  ArtifactAnchor,
  ArtifactPreviewState,
  ChatMessage,
  ComposerPrefill,
  ExecutionMode,
  PlanStep,
  ProjectSummary,
  PromptTemplate,
  RunSummary,
  RunUsageTelemetry,
  SessionTelemetry,
  StopProofReceipt,
  TaskStatus,
  TraceEvent,
};

export const useOmicsStore = create<OmicsStoreState>((set, get, api) => {
  const artifactSlice = (createArtifactSlice as unknown as StateCreator<OmicsStoreState, [], [], ArtifactSlice>)(
    set,
    get,
    api,
  );
  const planSlice = (
    createPlanSlice as unknown as StateCreator<OmicsStoreState, [], [], ReturnType<typeof createPlanSlice>>
  )(set, get, api);

  return {
    activeSessionId: readInitialActiveSessionId(),
    loadedSessionId: null,
    activeProjectId: readStoredActiveProjectId() ?? defaultProject.id,
    hasSeenOnboarding: readStoredHasSeenOnboarding(),
    locale: readStoredLocale(),
    executionMode: 'run',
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
    composerPrefill: null,
    composerHistory: [],
    composerHistoryCursor: null,
    templates: [],
    isLoadingTemplates: false,
    isLoadingExample: false,
    isCompactingContext: false,
    statusText: 'Ready',
    isLoading: false,
    isStreaming: false,
    isStoppingRun: false,
    activeRunId: null,
    lastSequenceByRun: {},
    errorMessage: null,
    replayUrl: null,
    isExportingDossier: false,
    artifactPreview: { kind: 'empty' },
    planApproval: { status: 'idle' },
    focusedStepId: null,
    governance: null,
    scientificReport: null,
    isLoadingScientificReport: false,
    telemetry: EMPTY_SESSION_TELEMETRY,
    telemetryByRun: {},
    latestStopProof: null,
    ...createWorkbenchSlice(set, get, api),
    ...createProjectSlice(set, get, api),
    ...createSessionSlice(set, get, api),
    ...createStreamSlice(set, get, api),
    ...artifactSlice,
    submitScientistSignoff: async (payload) => {
      const res = await artifactSlice.submitScientistSignoff(payload);
      const current = get().scientificReport;
      if (res?.report && get().activeSessionId === res.report.session_id && current?.run_id === res.report.run_id) {
        set({ scientificReport: res.report });
      }
      return res;
    },
    ...planSlice,
  };
});

if (typeof window !== 'undefined') {
  const resumeActiveRunStream = () => {
    const { isStreaming, activeSessionId, activeRunId, ensureRunStreamAttached } = useOmicsStore.getState();
    if (isStreaming && activeSessionId && activeRunId && storeRuntime.activeStreamTarget === null) {
      ensureRunStreamAttached(activeSessionId, activeRunId);
    }
  };
  window.addEventListener('biomni:auth-restored', () => {
    const { activeSessionId, hydrateFromApi } = useOmicsStore.getState();
    if (activeSessionId) void hydrateFromApi();
  });
  window.addEventListener('online', resumeActiveRunStream);
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      resumeActiveRunStream();
    }
  });
}
