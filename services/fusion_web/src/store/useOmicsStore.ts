import { create, type StateCreator } from 'zustand';
import type { Locale } from '../i18n';
import {
  ApiStatusError,
  fusionClient,
  type ApiAgentEvent,
  type ApiRun,
  type SessionDetail,
} from '../api/fusionClient';
import { AuthExpiredError } from '../auth/authClient';
import {
  type AgentEvent,
  type ExecutionMode,
  type StudyDesignContext,
} from '../domain/agentEvents';
import { routeAgentEvent } from '../services/agentEventRouter';
import { dedupeArtifactsByPath, handleArtifactCreated } from './reducers/artifactReducer';
import { handlePlanStepEvent } from './reducers/planReducer';
import { summarizeTaskTitle } from '../utils/taskTitler';
import {
  appendTrace,
  type Artifact,
  type ArtifactPreviewState,
  type ChatMessage,
  clearActiveProjectId,
  clearActiveSessionId,
  type ComposerPrefill,
  defaultProject,
  EMPTY_SESSION_TELEMETRY,
  extractEventSequence,
  extractRunTelemetryFromMetadata,
  findStepIdForArtifact,
  isTerminalRunStatus,
  mapFileToArtifact,
  mapMessage,
  mapPlanStep,
  mapProject,
  mapRun,
  mapTemplate,
  mergeRunSnapshots,
  mergeRunTelemetry,
  type OmicsState,
  persistActiveProjectId,
  persistActiveSessionId,
  persistHasSeenOnboarding,
  persistLocale,
  type PlanStep,
  type ProjectSummary,
  type PromptTemplate,
  readInitialActiveSessionId,
  readStoredActiveProjectId,
  readStoredActiveSessionId,
  readStoredHasSeenOnboarding,
  readStoredLocale,
  refreshCancelledSession,
  refreshSessionProjection,
  restoredRunActivity,
  type RunSummary,
  type RunUsageTelemetry,
  type SessionTelemetry,
  type StopProofReceipt,
  type TaskStatus,
  type TraceEvent,
} from './storeHelpers';
import { useUiStore } from './uiStore';
import { extractStopProofFromAgentEvent, handleTraceUpdate } from './reducers/traceReducer';
import { createArtifactSlice, type ArtifactAnchor, type ArtifactSlice } from './slices/artifactSlice';
import {
  createPlanSlice,
  normalizePlanApprovalFromApi,
  normalizePlanApprovalFromDecisionEvent,
  normalizePlanApprovalFromEvent,
  type OmicsStoreState as BaseOmicsStoreState,
} from './slices/planSlice';

export const STOP_CONFIRMATION_STATUS_TEXT = '正在停止，等待执行结束确认';

export interface OmicsStoreState extends BaseOmicsStoreState {
  isStoppingRun: boolean;
}

export function isAwaitingStopConfirmation(state: {
  isStreaming: boolean;
  statusText: string;
  isStoppingRun?: boolean;
}): boolean {
  return state.isStreaming && (state.isStoppingRun === true || state.statusText === STOP_CONFIRMATION_STATUS_TEXT);
}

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

let composerPrefillNonce = 0;

let inFlightHydration: Promise<void> | null = null;
interface InFlightUpload {
  projectId: string;
  streamGeneration: number;
  promise: Promise<boolean>;
}
const inFlightUploads = new Set<InFlightUpload>();
const uploadSessionCreations = new Map<string, Promise<SessionDetail>>();
let activeHydrationGeneration = 0;
let activeWorkspaceHydrationGeneration = 0;
let activeSessionLoadGeneration = 0;
let inFlightSwitchSession: { sessionId: string; generation: number } | null = null;
let lastLoadedSessionId: string | null = null;
let activeStreamGeneration = 0;
let activeStreamTarget: { sessionId: string; runId: string | null; generation: number } | null = null;

function isSwitchingSession(sessionId: string): boolean {
  return (
    inFlightSwitchSession !== null &&
    inFlightSwitchSession.sessionId === sessionId &&
    inFlightSwitchSession.generation === activeSessionLoadGeneration
  );
}

function readUrlRouteScope(): { projectId: string | null; sessionId: string | null } {
  if (typeof window === 'undefined') return { projectId: null, sessionId: null };
  const taskMatch = window.location.pathname.match(/^\/app\/projects\/([^/?#]+)\/tasks\/([^/?#]+)/);
  if (taskMatch) {
    try {
      return { projectId: decodeURIComponent(taskMatch[1]), sessionId: decodeURIComponent(taskMatch[2]) };
    } catch {
      return { projectId: null, sessionId: null };
    }
  }
  const projectMatch = window.location.pathname.match(/^\/app\/projects\/([^/?#]+)/);
  if (projectMatch) {
    try {
      return { projectId: decodeURIComponent(projectMatch[1]), sessionId: null };
    } catch {
      return { projectId: null, sessionId: null };
    }
  }
  return { projectId: null, sessionId: null };
}

function buildMessageWithArtifactAnchors(message: string, anchors: ArtifactAnchor[]): string {
  if (anchors.length === 0) return message;
  const anchorLines = anchors.map((anchor) => {
    const kindTag = anchor.kind ? ` (${anchor.kind})` : '';
    return `- ${anchor.name}${kindTag}: \`${anchor.path}\``;
  });
  return `[Referenced Artifacts]\n${anchorLines.join('\n')}\n\n${message}`;
}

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

type StoreGet = () => OmicsStoreState;
type StoreSet = (
  partial: Partial<OmicsStoreState> | ((state: OmicsStoreState) => Partial<OmicsStoreState>),
) => void;

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof Error && error.name === 'AbortError') ||
    (error instanceof DOMException && error.name === 'AbortError')
  );
}

function finalizeStreamingAssistant(messages: ChatMessage[]): ChatMessage[] {
  const next = [...messages];
  const last = next[next.length - 1];
  if (last?.id === 'streaming-assistant') {
    if (last.content.trim()) {
      next[next.length - 1] = {
        ...last,
        isPending: false,
        pendingLabel: undefined,
      };
    } else {
      next.pop();
    }
  }
  return next;
}

function mergeLatestSequences(
  current: Record<string, number>,
  incoming?: Record<string, number>,
): Record<string, number> {
  if (!incoming) return current;
  let changed = false;
  const merged = { ...current };
  for (const [runId, seq] of Object.entries(incoming)) {
    if (typeof seq !== 'number' || !Number.isFinite(seq) || seq < 0) continue;
    const floored = Math.floor(seq);
    if (floored > (merged[runId] ?? 0)) {
      merged[runId] = floored;
      changed = true;
    }
  }
  return changed ? merged : current;
}

type StreamEventHandler = ((event: ApiAgentEvent) => void) & {
  flush: () => void;
  cancel: () => void;
};

function createStreamEventHandler(
  sessionId: string,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
  onAccepted?: () => void,
): StreamEventHandler {
  let assistantContent = '';
  let lastDeltaCreatedAt = '';
  let accepted = false;
  let hasPendingDelta = false;
  let rafId: number | null = null;
  let pendingActiveRunId: string | null = null;
  const localWatermark = new Map<string, number>();
  const dirtySequences = new Map<string, number>();

  const cancelFrame = () => {
    if (rafId !== null && typeof window !== 'undefined' && typeof window.cancelAnimationFrame === 'function') {
      window.cancelAnimationFrame(rafId);
    }
    rafId = null;
  };

  const applyMetaPatch = (
    state: OmicsStoreState,
    updates: Partial<OmicsStoreState>,
  ): Partial<OmicsStoreState> => {
    if (dirtySequences.size > 0) {
      let nextSeqs: Record<string, number> | null = null;
      for (const [runId, seq] of dirtySequences) {
        const currentSeq = nextSeqs ? (nextSeqs[runId] ?? 0) : (state.lastSequenceByRun[runId] ?? 0);
        if (seq > currentSeq) {
          if (!nextSeqs) nextSeqs = { ...state.lastSequenceByRun };
          nextSeqs[runId] = seq;
        }
      }
      if (nextSeqs) {
        updates.lastSequenceByRun = nextSeqs;
      }
      dirtySequences.clear();
    }
    if (pendingActiveRunId && state.activeRunId !== pendingActiveRunId) {
      updates.activeRunId = pendingActiveRunId;
    }
    pendingActiveRunId = null;
    return updates;
  };

  const applyStreamingDeltaMessages = (messages: ChatMessage[], createdAt: string): ChatMessage[] => {
    const next = [...messages];
    const last = next[next.length - 1];
    if (last?.id === 'streaming-assistant') {
      next[next.length - 1] = {
        ...last,
        content: assistantContent,
        createdAt: last.createdAt ?? createdAt,
        isPending: false,
        pendingLabel: undefined,
      };
    } else {
      next.push({
        id: 'streaming-assistant',
        role: 'assistant',
        content: assistantContent,
        createdAt,
        isPending: false,
      });
    }
    return next;
  };

  const flushPendingDelta = () => {
    if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) {
      hasPendingDelta = false;
      dirtySequences.clear();
      pendingActiveRunId = null;
      return;
    }
    if (!hasPendingDelta && dirtySequences.size === 0 && !pendingActiveRunId) return;
    const includeDelta = hasPendingDelta;
    const deltaCreatedAt = lastDeltaCreatedAt || new Date().toISOString();
    hasPendingDelta = false;
    set((state) => {
      const updates: Partial<OmicsStoreState> = includeDelta
        ? { messages: applyStreamingDeltaMessages(state.messages, deltaCreatedAt) }
        : {};
      return applyMetaPatch(state, updates);
    });
  };

  const scheduleFrameGate = () => {
    if (rafId !== null || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
      return;
    }
    rafId = window.requestAnimationFrame(() => {
      rafId = null;
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) {
        hasPendingDelta = false;
        dirtySequences.clear();
        pendingActiveRunId = null;
        return;
      }
      if (hasPendingDelta || dirtySequences.size > 0 || pendingActiveRunId) {
        flushPendingDelta();
      }
    });
  };

  const handler = ((event: ApiAgentEvent) => {
    if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
    const eventRunId = event.run_id ?? get().activeRunId ?? undefined;
    const eventSeq = extractEventSequence(event);
    if (eventRunId && eventSeq !== null) {
      const currentLast = Math.max(
        get().lastSequenceByRun[eventRunId] ?? 0,
        localWatermark.get(eventRunId) ?? 0,
      );
      if (eventSeq <= currentLast) return;
      localWatermark.set(eventRunId, eventSeq);
      dirtySequences.set(eventRunId, Math.max(dirtySequences.get(eventRunId) ?? 0, eventSeq));
    }
    if (!accepted) {
      accepted = true;
      onAccepted?.();
    }
    if (event.run_id) {
      pendingActiveRunId = event.run_id;
      if (activeStreamTarget?.generation === streamGeneration) {
        activeStreamTarget = { ...activeStreamTarget, runId: event.run_id };
      }
    }

    if (event.type === 'assistant_delta') {
      const agentEvent = event as AgentEvent;
      assistantContent += agentEvent.content ?? '';
      lastDeltaCreatedAt = agentEvent.timestamp ?? new Date().toISOString();
      hasPendingDelta = true;
      if (rafId !== null) {
        return;
      }
      flushPendingDelta();
      scheduleFrameGate();
      return;
    }

    // Synchronous flush for non-delta events, merging all handler updates and sequence metadata into one set().
    cancelFrame();
    const shouldFoldPendingDelta = hasPendingDelta;
    const pendingDeltaCreatedAt = lastDeltaCreatedAt || new Date().toISOString();
    hasPendingDelta = false;

    const patches: Array<(state: OmicsStoreState) => Partial<OmicsStoreState>> = [];
    routeAgentEvent(event as AgentEvent, {
      onAssistantDelta: () => {},
      onFinalAnswer: (content, agentEvent) => {
        if (!content) return;
        assistantContent = content;
        patches.push((state) => ({
          messages: [
            ...state.messages.filter((candidate) => candidate.id !== 'streaming-assistant'),
            {
              id: `assistant-${Date.now()}`,
              role: 'assistant',
              content,
              createdAt: agentEvent.timestamp ?? new Date().toISOString(),
            },
          ],
        }));
      },
      onArtifactCreated: (agentEvent) => {
        patches.push((state) => ({ artifacts: handleArtifactCreated(state.artifacts, agentEvent) }));
      },
      onPlanEvent: (agentEvent) => {
        patches.push((state) => ({ planSteps: handlePlanStepEvent(state.planSteps, agentEvent) }));
      },
      onPlanApprovalPending: (agentEvent) => {
        patches.push((state) => ({
          planApproval: normalizePlanApprovalFromEvent(agentEvent, state.planSteps),
          statusText: 'Awaiting approval',
          isStoppingRun: false,
        }));
      },
      onPlanApprovalExit: () => {
        patches.push(() => ({ planApproval: { status: 'idle' } }));
      },
      onPlanApprovalDecision: (agentEvent) => {
        patches.push((state) => {
          const nextApproval = normalizePlanApprovalFromDecisionEvent(agentEvent, state.planApproval);
          return {
            planApproval: nextApproval,
            ...(nextApproval.status === 'approved'
              ? { statusText: 'Streaming', isStreaming: true, isStoppingRun: false }
              : {}),
          };
        });
      },
      onTrace: (agentEvent) => {
        patches.push((state) => {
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
          let telemetryUpdate: Partial<OmicsStoreState> = {};
          if (agentEvent.type === 'done') {
            const runKey = agentEvent.run_id ?? state.activeRunId ?? `run-${Object.keys(state.telemetryByRun).length + 1}`;
            const parsedUsage = extractRunTelemetryFromMetadata(metadata, agentEvent.run_id ?? state.activeRunId ?? undefined);
            if (parsedUsage) {
              telemetryUpdate = mergeRunTelemetry(state.telemetryByRun, runKey, parsedUsage);
            }
          }
          let hitlApprovalUpdate: Partial<OmicsStoreState> = {};
          if (agentEvent.type === 'plan_approval_requested') {
            hitlApprovalUpdate = {
              planApproval: normalizePlanApprovalFromEvent(agentEvent, state.planSteps),
              statusText: 'Awaiting approval',
              isStoppingRun: false,
            };
          } else if (
            agentEvent.type === 'plan_approval_resolved'
            || agentEvent.type === 'plan_resumed'
            || agentEvent.type === 'plan_edited'
            || agentEvent.type === 'plan_approval_cancelled'
            || agentEvent.type === 'plan_approval_expired'
          ) {
            const nextApproval = normalizePlanApprovalFromDecisionEvent(agentEvent, state.planApproval);
            hitlApprovalUpdate = {
              planApproval: nextApproval,
              ...(nextApproval.status === 'approved'
                ? { statusText: 'Streaming', isStreaming: true, isStoppingRun: false }
                : {}),
            };
          }
          const stopProof = extractStopProofFromAgentEvent(agentEvent);
          const cancellationPatch: Partial<OmicsStoreState> =
            metadata.phase === 'cancellation_requested'
              ? { statusText: STOP_CONFIRMATION_STATUS_TEXT, isStoppingRun: true }
              : metadata.phase === 'cancellation_rejected'
                ? {
                    isStoppingRun: false,
                    ...(isAwaitingStopConfirmation(state) ? { statusText: 'Streaming' } : {}),
                  }
                : {};
          return {
            traces: appendTrace(state, agentEvent),
            messages: showReset ? [...messages, {
              id: resetId, role: 'assistant' as const,
              content: 'Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
            }] : messages,
            ...telemetryUpdate,
            ...hitlApprovalUpdate,
            ...(stopProof ? { latestStopProof: stopProof } : {}),
            ...cancellationPatch,
            ...(agentEvent.type === 'error' ? { errorMessage: agentEvent.content ?? '运行失败，请检查执行记录。' } : {}),
          };
        });
      },
    });

    if (patches.length === 0 && !shouldFoldPendingDelta && dirtySequences.size === 0 && !pendingActiveRunId) {
      return;
    }

    set((state) => {
      let draft: OmicsStoreState = state;
      const updates: Partial<OmicsStoreState> = {};
      if (shouldFoldPendingDelta) {
        const deltaMessages = applyStreamingDeltaMessages(draft.messages, pendingDeltaCreatedAt);
        updates.messages = deltaMessages;
        draft = { ...draft, messages: deltaMessages };
      }
      for (const patchFn of patches) {
        const partial = patchFn(draft);
        Object.assign(updates, partial);
        draft = { ...draft, ...partial };
      }
      return applyMetaPatch(state, updates);
    });
  }) as StreamEventHandler;

  handler.flush = () => {
    cancelFrame();
    flushPendingDelta();
  };

  handler.cancel = () => {
    cancelFrame();
    hasPendingDelta = false;
    dirtySequences.clear();
    pendingActiveRunId = null;
  };

  return handler;
}

async function reconcileRunState(
  sessionId: string,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
  options: { syncMessages?: boolean; streamError?: unknown } = {},
): Promise<void> {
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
  const wasStopping = isAwaitingStopConfirmation(currentRunState);
  const cancellationStillPending = refreshedActivity.isStreaming
    && refreshedActivity.activeRunId === currentRunState.activeRunId
    && wasStopping;
  const awaitingApprovalRun = runs.find((run) => run.status === 'awaiting_approval');
  const runActivity = runStateConfirmed
    ? {
        isStreaming: refreshedActivity.isStreaming,
        activeRunId: refreshedActivity.activeRunId,
        isStoppingRun: cancellationStillPending,
        statusText: cancellationStillPending
          ? STOP_CONFIRMATION_STATUS_TEXT
          : awaitingApprovalRun
            ? 'Awaiting approval'
            : refreshedActivity.statusText,
      }
    : {
        isStreaming: currentRunState.isStreaming,
        activeRunId: currentRunState.activeRunId,
        isStoppingRun: currentRunState.isStreaming && wasStopping,
        statusText: currentRunState.isStreaming
          ? (wasStopping
              ? currentRunState.statusText
              : '等待运行结束确认')
          : currentRunState.statusText,
      };
  const failedRun = runs.find((run) => run.id === (currentRunState.activeRunId ?? runActivity.activeRunId) && run.status === 'failed');
  let nextMessages: ChatMessage[] | undefined;
  if (options.syncMessages && !runActivity.isStreaming) {
    const localCleaned = finalizeStreamingAssistant(currentRunState.messages);
    const projectedMessages = (projection?.messages ?? [])
      .map(mapMessage)
      .filter((message): message is ChatMessage => message !== null);
    if (
      projectedMessages.length > 0
      && (projectedMessages.length >= localCleaned.length
        || projectedMessages[projectedMessages.length - 1]?.role === 'assistant')
    ) {
      const localResetNotices = localCleaned.filter(
        (message) => message.id.startsWith('namespace-reset-')
          && !projectedMessages.some((candidate) => candidate.content === message.content),
      );
      nextMessages = [...projectedMessages, ...localResetNotices];
    } else {
      nextMessages = localCleaned;
    }
  }
  const streamErrorMessage = options.streamError && runActivity.isStreaming
    ? (options.streamError instanceof Error ? options.streamError.message : String(options.streamError))
    : undefined;
  set({
    sessions,
    runs: runs.map(mapRun),
    artifacts: projectedArtifacts.length > 0 ? projectedArtifacts : liveArtifacts,
    planSteps: planSteps.length > 0 ? planSteps.map(mapPlanStep) : livePlanSteps,
    governance: projection?.governance ?? currentRunState.governance,
    lastSequenceByRun: mergeLatestSequences(currentRunState.lastSequenceByRun, projection?.events?.latest_sequence_by_run),
    ...(projection?.plan_approval !== undefined
      ? { planApproval: normalizePlanApprovalFromApi(projection.plan_approval) }
      : {}),
    ...runActivity,
    ...(nextMessages ? { messages: nextMessages } : {}),
    ...(failedRun?.error_summary
      ? { errorMessage: failedRun.error_summary }
      : streamErrorMessage
        ? { errorMessage: streamErrorMessage }
        : {}),
  });
}

const RECONNECT_BACKOFF_MS = [1000, 2000, 4000, 8000, 15000] as const;

function defaultReconnectDelay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}

let reconnectDelayOverride: ((ms: number) => Promise<void>) | null = null;

export function __setReconnectDelayForTests(fn: ((ms: number) => Promise<void>) | null): void {
  reconnectDelayOverride = fn;
}

function isNonRetryableStreamError(error: unknown): boolean {
  if (isAbortError(error)) return true;
  if (error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError')) {
    return true;
  }
  if (error instanceof ApiStatusError && (error.status === 401 || error.status === 403 || error.status === 404)) {
    return true;
  }
  return false;
}

async function attachToActiveRun(
  sessionId: string,
  runId: string,
  initialAfterSequence: number,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
): Promise<void> {
  const onEvent = createStreamEventHandler(sessionId, streamGeneration, get, set);
  let afterSequence = initialAfterSequence;
  for (let attempt = 0; attempt <= RECONNECT_BACKOFF_MS.length; attempt += 1) {
    if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
    activeStreamTarget = { sessionId, runId, generation: streamGeneration };
    try {
      await fusionClient.streamRunEvents(sessionId, runId, afterSequence, {
        onOpen: () => {
          if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
          if (!isAwaitingStopConfirmation(get()) && get().planApproval.status !== 'pending') {
            set({ statusText: 'Streaming', isStoppingRun: false });
          }
        },
        onEvent,
      });
      onEvent.flush();
      if (activeStreamTarget?.generation === streamGeneration) activeStreamTarget = null;
      await reconcileRunState(sessionId, streamGeneration, get, set, { syncMessages: true });
      return;
    } catch (error) {
      onEvent.flush();
      if (activeStreamTarget?.generation === streamGeneration) activeStreamTarget = null;
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      if (isAbortError(error)) return;
      await reconcileRunState(sessionId, streamGeneration, get, set, {
        syncMessages: true,
        streamError: error,
      });
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      if (!get().isStreaming || isNonRetryableStreamError(error) || attempt >= RECONNECT_BACKOFF_MS.length) {
        return;
      }
      set({ statusText: get().locale === 'en' ? 'Reconnecting' : '正在重连' });
      const waitFn = reconnectDelayOverride ?? defaultReconnectDelay;
      await waitFn(RECONNECT_BACKOFF_MS[attempt]);
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      afterSequence = Math.max(afterSequence, get().lastSequenceByRun[runId] ?? 0);
    } finally {
      if (activeStreamTarget?.generation === streamGeneration) activeStreamTarget = null;
    }
  }
}

export const useOmicsStore = create<OmicsStoreState>((set, get, api) => {
  const artifactSlice = (createArtifactSlice as unknown as StateCreator<OmicsStoreState, [], [], ArtifactSlice>)(set, get, api);
  return {
  activeSessionId: readInitialActiveSessionId(),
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
  setFocusedStepId: (focusedStepId) => set({ focusedStepId }),
  focusStepForArtifact: (artifact) => {
    const matched = findStepIdForArtifact(get().traces, artifact);
    if (matched) {
      set({ focusedStepId: matched });
    }
    return matched;
  },
  dismissOnboarding: () => {
    persistHasSeenOnboarding(true);
    set({ hasSeenOnboarding: true });
  },
  setLocale: (locale) => {
    persistLocale(locale);
    set({ locale });
  },
  setExecutionMode: (executionMode) => set({ executionMode }),
  toggleLocale: () => set((state) => {
    const locale: Locale = state.locale === 'zh' ? 'en' : 'zh';
    persistLocale(locale);
    return { locale };
  }),
  toggleProjectTasksExpanded: () => set((state) => ({ projectTasksExpanded: !state.projectTasksExpanded })),
  disconnectActiveStream: () => {
    activeStreamGeneration += 1;
    activeStreamTarget = null;
    fusionClient.disconnectActiveStream();
  },
  ensureRunStreamAttached: (sessionId, runId) => {
    if (!sessionId || !runId || get().activeSessionId !== sessionId) return;
    if (
      activeStreamTarget
      && activeStreamTarget.sessionId === sessionId
      && (activeStreamTarget.runId === runId || activeStreamTarget.runId === null)
    ) {
      return;
    }
    const streamGeneration = ++activeStreamGeneration;
    const afterSequence = get().lastSequenceByRun[runId] ?? 0;
    void attachToActiveRun(sessionId, runId, afterSequence, streamGeneration, get, set);
  },
  switchProject: async (projectId) => {
    activeHydrationGeneration += 1;
    activeWorkspaceHydrationGeneration += 1;
    const sessionLoadGeneration = ++activeSessionLoadGeneration;
    get().disconnectActiveStream();
    set({ isLoading: true, statusText: 'Loading project tasks', errorMessage: null });
    try {
      const sessions = await fusionClient.listProjectTasks(projectId);
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      clearActiveSessionId();
      persistActiveProjectId(projectId);
      lastLoadedSessionId = null;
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
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      set({ isLoading: false, statusText: 'Project needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  createProject: async () => {
    activeHydrationGeneration += 1;
    activeWorkspaceHydrationGeneration += 1;
    activeSessionLoadGeneration += 1;
    get().disconnectActiveStream();
    set({ isLoading: true, statusText: 'Creating project', errorMessage: null });
    try {
      const project = mapProject(await fusionClient.createProject(get().locale === 'zh' ? '新建组学助手项目' : 'New Omics Assistant Project'));
      const sessions = await fusionClient.listProjectTasks(project.id);
      clearActiveSessionId();
      persistActiveProjectId(project.id);
      lastLoadedSessionId = null;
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
    activeHydrationGeneration += 1;
    activeWorkspaceHydrationGeneration += 1;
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
  prefillComposer: (text) => {
    composerPrefillNonce += 1;
    set({
      composerDraft: text,
      composerPrefill: { text, nonce: composerPrefillNonce },
      composerHistoryCursor: null,
    });
  },
  clearComposerPrefill: () => set({ composerPrefill: null }),
  retryMessage: async (content) => {
    const trimmed = content.trim();
    if (!trimmed || get().isStreaming) return;
    await get().submitMessage(trimmed);
  },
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
  loadTemplates: async () => {
    if (get().isLoadingTemplates) return;
    set({ isLoadingTemplates: true });
    try {
      const apiTemplates = await fusionClient.listTemplates();
      set({
        templates: apiTemplates.map(mapTemplate),
        isLoadingTemplates: false,
      });
    } catch {
      set({ isLoadingTemplates: false });
    }
  },
  createCustomTemplate: async (payload) => {
    const title = payload.title.trim();
    const prompt = payload.prompt.trim();
    const description = payload.description?.trim() ?? '';
    const category = payload.category?.trim() || 'custom';
    if (!title || !prompt) return null;
    try {
      const created = await fusionClient.createTemplate(title, prompt, description, category);
      const createdItem: PromptTemplate = {
        id: created.id,
        title: created.title ?? title,
        description,
        prompt,
        category,
        isBuiltin: false,
      };
      try {
        const refreshed = await fusionClient.listTemplates();
        set({ templates: refreshed.map(mapTemplate) });
      } catch {
        set((state) => ({
          templates: [createdItem, ...state.templates.filter((item) => item.id !== createdItem.id)],
        }));
      }
      useUiStore.getState().pushToast(
        get().locale === 'en' ? `Saved template "${createdItem.title}"` : `已保存模板「${createdItem.title}」`,
        'success',
      );
      return createdItem;
    } catch (error) {
      set({ errorMessage: error instanceof Error ? error.message : String(error) });
      useUiStore.getState().pushToast(
        get().locale === 'en' ? 'Failed to save template' : '保存模板失败',
        'error',
      );
      return null;
    }
  },
  deleteCustomTemplate: async (templateId) => {
    const previous = get().templates;
    const target = previous.find((item) => item.id === templateId);
    set((state) => ({
      templates: state.templates.filter((item) => item.id !== templateId),
    }));
    try {
      await fusionClient.deleteTemplate(templateId);
      useUiStore.getState().pushToast(
        get().locale === 'en'
          ? `Deleted template "${target?.title ?? templateId}"`
          : `已删除模板「${target?.title ?? templateId}」`,
        'info',
      );
      return true;
    } catch (error) {
      set({
        templates: previous,
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      useUiStore.getState().pushToast(
        get().locale === 'en' ? 'Failed to delete template' : '删除模板失败',
        'error',
      );
      return false;
    }
  },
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
        get().locale === 'en' ? `Failed to load example: ${message}` : `载入示例数据失败：${message}`,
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
        ? refreshed.session.messages.map(mapMessage).filter((msg): msg is ChatMessage => msg !== null)
        : currentState.messages;
      const nextTokenEstimate =
        typeof result.estimated_tokens_after === 'number'
        && Number.isFinite(result.estimated_tokens_after)
        && result.estimated_tokens_after >= 0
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
        get().locale === 'en' ? `Context compaction failed: ${message}` : `上下文压缩失败：${message}`,
        'error',
      );
      return false;
    }
  },
  loadScientificReport: async (runId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) return null;
    set({ isLoadingScientificReport: true });
    try {
      const report = await fusionClient.getScientificReport(sessionId, runId);
      if (get().activeSessionId === sessionId) {
        set({ scientificReport: report, isLoadingScientificReport: false });
      }
      return report;
    } catch (error) {
      if (get().activeSessionId === sessionId) {
        set({
          isLoadingScientificReport: false,
          errorMessage: error instanceof Error ? error.message : String(error),
        });
      }
      return null;
    }
  },
  hydrateFromApi: async () => {
    if (inFlightHydration) return inFlightHydration;
    const hydrationGeneration = ++activeHydrationGeneration;
    const workspaceGeneration = ++activeWorkspaceHydrationGeneration;
    inFlightHydration = (async () => {
      set({ isLoading: true, statusText: 'Loading sessions', errorMessage: null });
      try {
        const storedActiveId = readStoredActiveSessionId();
        const storedActiveProjectId = readStoredActiveProjectId();
        const { projectId: urlProjectId, sessionId: urlSessionId } = readUrlRouteScope();
        const prefetchId = urlSessionId ? (urlSessionId === storedActiveId ? storedActiveId : null) : storedActiveId;

        const prefetchSessionPromise = prefetchId
          ? refreshSessionProjection(prefetchId).catch(() => null)
          : null;

        const [projectsPayload, capabilities] = await Promise.all([
          fusionClient.listProjects(),
          fusionClient.getCapabilities().catch(() => null),
        ]);
        if (workspaceGeneration !== activeWorkspaceHydrationGeneration) return;
        const projects = projectsPayload.map(mapProject);
        const preferredProjectId = urlProjectId ?? storedActiveProjectId ?? get().activeProjectId;
        const activeProjectId = projects.find((project) => project.id === preferredProjectId)?.id ?? projects[0]?.id ?? defaultProject.id;
        const sessions = projects.length > 0
          ? await fusionClient.listProjectTasks(activeProjectId).catch(() => fusionClient.listSessions())
          : await fusionClient.listSessions();
        if (workspaceGeneration !== activeWorkspaceHydrationGeneration) return;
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
              ? [
                  ...state.sessions.filter((item) => !fetchedIds.has(item.id)),
                  ...sessions,
                ]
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

        if (hydrationGeneration !== activeHydrationGeneration) {
          mergeWorkspaceMetadata();
          return;
        }
        if (
          urlSessionId &&
          (isSwitchingSession(urlSessionId) ||
            (lastLoadedSessionId === urlSessionId && get().activeSessionId === urlSessionId))
        ) {
          mergeWorkspaceMetadata({ clearLoading: !isSwitchingSession(urlSessionId) });
          return;
        }

        persistActiveProjectId(activeProjectId);

        if (sessions.length > 0) {
          persistHasSeenOnboarding(true);
        }

        const activeId = urlSessionId ?? storedActiveId ?? get().activeSessionId;
        const target = urlSessionId
          ?? sessions.find((session) => session.id === activeId)?.id
          ?? sessions[0]?.id;
        if (target) {
          if (target === prefetchId && prefetchSessionPromise) {
            const prefetched = await prefetchSessionPromise;
            if (workspaceGeneration !== activeWorkspaceHydrationGeneration) return;
            if (hydrationGeneration !== activeHydrationGeneration) {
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
              const streamGeneration = ++activeStreamGeneration;
              fusionClient.disconnectActiveStream();
              persistActiveProjectId(targetProjectId);
              persistActiveSessionId(session.id);
              lastLoadedSessionId = session.id;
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
          set({ projects, activeProjectId: activeProjectId, sessions, capabilities });
          await get().switchSession(target);
        } else {
          clearActiveSessionId();
          lastLoadedSessionId = null;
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
    get().disconnectActiveStream();
    clearActiveSessionId();
    lastLoadedSessionId = null;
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
    activeHydrationGeneration += 1;
    const sessionLoadGeneration = ++activeSessionLoadGeneration;
    inFlightSwitchSession = { sessionId, generation: sessionLoadGeneration };
    const current = get();
    const preservedPendingFiles = current.activeSessionId === sessionId ? current.pendingMessageFiles : [];
    get().disconnectActiveStream();
    const streamGeneration = activeStreamGeneration;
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
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      const activeProjectId = session.project_id ?? get().activeProjectId;
      persistActiveProjectId(activeProjectId);
      lastLoadedSessionId = session.id;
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
      if (sessionLoadGeneration !== activeSessionLoadGeneration) return;
      set({
        isLoading: false,
        isStreaming: current.isStreaming,
        activeRunId: current.activeRunId,
        statusText: 'Session needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    } finally {
      if (inFlightSwitchSession?.generation === sessionLoadGeneration) {
        inFlightSwitchSession = null;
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
    if (files.length === 0) return false;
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
      return await uploadTask;
    } finally {
      inFlightUploads.delete(upload);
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
    const activeAnchors = get().artifactAnchors;
    const executionMode = get().executionMode;
    const outgoingMessage = buildMessageWithArtifactAnchors(trimmed, activeAnchors);
    let sessionId = get().activeSessionId;
    const selectedSkills = useUiStore.getState().selectedSkills;
    const selectedModelProfileId = useUiStore.getState().selectedModelProfileId;
    const optimisticTitle = summarizeTaskTitle(trimmed);
    const now = Date.now();
    const userMessage: ChatMessage = {
      id: `local-user-${now}`,
      role: 'user',
      content: outgoingMessage,
      createdAt: new Date(now).toISOString(),
    };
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
      artifactAnchors: [],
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
      isStoppingRun: false,
      activeRunId: null,
      statusText: 'Streaming',
      errorMessage: null,
      latestStopProof: null,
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
      const onEvent = createStreamEventHandler(sessionId, streamGeneration, get, set, onAccepted);
      activeStreamTarget = { sessionId, runId: null, generation: streamGeneration };
      const titleRefreshTimer =
        previousMessages.length === 0 && typeof window !== 'undefined'
          ? window.setTimeout(() => {
              const currentProjectId = get().activeProjectId;
              const targetSessionId = sessionId;
              void fusionClient
                .listProjectTasks(currentProjectId)
                .then((refreshed) => {
                  if (get().activeProjectId !== currentProjectId) return;
                  const updated = refreshed.find((item) => item.id === targetSessionId);
                  if (!updated?.title) return;
                  set((state) => ({
                    sessions: state.sessions.map((item) =>
                      item.id === targetSessionId ? { ...item, title: updated.title } : item,
                    ),
                  }));
                })
                .catch(() => {});
            }, 7500)
          : null;
      useUiStore.getState().clearSelectedSkills();
      try {
        if (selectedModelProfileId) {
          await fusionClient.streamMessage(
            sessionId,
            outgoingMessage,
            messageFiles,
            onEvent,
            undefined,
            designContext,
            executionMode,
            selectedSkills.length > 0 ? selectedSkills : undefined,
            selectedModelProfileId,
          );
        } else if (selectedSkills.length > 0) {
          await fusionClient.streamMessage(
            sessionId,
            outgoingMessage,
            messageFiles,
            onEvent,
            undefined,
            designContext,
            executionMode,
            selectedSkills,
          );
        } else {
          await fusionClient.streamMessage(
            sessionId,
            outgoingMessage,
            messageFiles,
            onEvent,
            undefined,
            designContext,
            executionMode,
          );
        }
      } finally {
        onEvent.flush();
        if (titleRefreshTimer !== null && typeof window !== 'undefined') {
          window.clearTimeout(titleRefreshTimer);
        }
        if (activeStreamTarget?.generation === streamGeneration) activeStreamTarget = null;
      }
      await reconcileRunState(sessionId, streamGeneration, get, set);
    } catch (error) {
      if (streamGeneration !== activeStreamGeneration || (sessionId && get().activeSessionId !== sessionId)) return;
      const rejectedDesign = Boolean(designContext) && error instanceof ApiStatusError && error.status === 422;
      if (rejectedDesign) {
        if (selectedSkills.length > 0) {
          useUiStore.setState({ selectedSkills });
        }
        set({
          messages: previousMessages,
          sessions: previousSessions,
          pendingMessageFiles: messageFiles,
          artifactAnchors: activeAnchors,
          composerDraft: previousComposerDraft || trimmed,
          composerHistory: previousComposerHistory,
          composerHistoryCursor: previousComposerHistoryCursor,
          isStreaming: false,
          isStoppingRun: false,
          activeRunId: null,
          statusText: 'Ready',
          errorMessage: null,
        });
        throw error;
      }
      const isAbort = isAbortError(error);
      const unconfirmedRunId = get().activeRunId;
      if (unconfirmedRunId) {
        const wasStopping = isAwaitingStopConfirmation(get());
        const unconfirmedStatus = wasStopping
          ? STOP_CONFIRMATION_STATUS_TEXT
          : '等待运行结束确认';
        if (isAbort) {
          set((state) => ({
            messages: finalizeStreamingAssistant(state.messages),
            isStreaming: true,
            isStoppingRun: wasStopping,
            activeRunId: unconfirmedRunId,
            statusText: unconfirmedStatus,
            errorMessage: null,
          }));
          return;
        }
        const authExpired = error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError');
        set((state) => ({
          traces: [...state.traces, { id: `error-${Date.now()}`, title: 'Connection needs attention', status: 'failed', duration: 'live', details: error instanceof Error ? error.message : String(error) }],
          isStreaming: true,
          isStoppingRun: wasStopping,
          activeRunId: unconfirmedRunId,
          statusText: unconfirmedStatus,
          errorMessage: error instanceof Error ? error.message : String(error),
        }));
        if (!authExpired && sessionId && !isNonRetryableStreamError(error)) {
          const afterSequence = get().lastSequenceByRun[unconfirmedRunId] ?? 0;
          void attachToActiveRun(sessionId, unconfirmedRunId, afterSequence, streamGeneration, get, set);
        }
        return;
      }
      if (isAbort) {
        set((state) => ({
          messages: finalizeStreamingAssistant(state.messages),
          isStreaming: false,
          isStoppingRun: false,
          activeRunId: null,
          statusText: 'Ready',
          errorMessage: null,
        }));
        return;
      }
      const authExpired = error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError');
      const rateLimited = error instanceof ApiStatusError && error.status === 429;
      if (selectedSkills.length > 0) {
        useUiStore.setState({ selectedSkills });
      }
      set((state) => ({
        traces: [...state.traces, { id: `error-${Date.now()}`, title: 'Connection needs attention', status: 'failed', duration: 'live', details: error instanceof Error ? error.message : String(error) }],
        isStreaming: false,
        isStoppingRun: false,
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
        runId = (await fusionClient.listRuns(sessionId)).find((run) => !isTerminalRunStatus(run.status))?.id ?? null;
      }
      if (!sessionId || !runId) {
        set({ statusText: '等待运行标识', errorMessage: '尚未获取运行标识，请稍后重试停止。' });
        return;
      }
      set({ statusText: STOP_CONFIRMATION_STATUS_TEXT, isStoppingRun: true, errorMessage: null });
      const cancellation = await fusionClient.cancelRun(sessionId, runId);
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      if (!cancellation.terminated) {
        set({ statusText: STOP_CONFIRMATION_STATUS_TEXT, isStoppingRun: true, errorMessage: null });
        return;
      }
      namespaceReset = cancellation.namespace_reset;
    } catch (error) {
      if (streamGeneration !== activeStreamGeneration || get().activeSessionId !== sessionId) return;
      set({ statusText: '停止未确认', isStoppingRun: false, errorMessage: error instanceof Error ? error.message : String(error) });
      return;
    }
    get().disconnectActiveStream();

    set((curr) => {
      const messages = finalizeStreamingAssistant(curr.messages);
      const resetId = `namespace-reset-${runId}`;
      const showReset = namespaceReset && !messages.some((message) => message.id === resetId);
      const stopTimestamp = new Date().toISOString();
      const stopProof: StopProofReceipt = {
        runId: runId ?? '',
        cancelledBy: 'user',
        accepted: true,
        terminated: true,
        namespaceReset,
        summary: namespaceReset
          ? '执行已安全终止，Python 会话变量已重置；磁盘文件保留。'
          : '执行已安全终止。',
        timestamp: stopTimestamp,
      };
      const hasStopTrace = curr.traces.some(
        (trace) => trace.eventType === 'run_cancelled' && trace.runId === runId,
      );
      const nextTraces = hasStopTrace
        ? curr.traces
        : [
            ...curr.traces,
            handleTraceUpdate(
              {
                type: 'run_cancelled',
                session_id: sessionId,
                run_id: runId ?? undefined,
                content: stopProof.summary,
                timestamp: stopTimestamp,
                metadata: {
                  cancelled_by: 'user',
                  accepted: true,
                  terminated: true,
                  namespace_reset: namespaceReset,
                },
              },
              curr.traces.length,
              stopTimestamp,
            ),
          ];
      return {
        messages: showReset ? [...messages, {
          id: resetId, role: 'assistant' as const,
          content: '执行已停止，Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
        }] : messages,
        traces: nextTraces,
        latestStopProof: stopProof,
        isStreaming: false,
        isStoppingRun: false,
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
  ...artifactSlice,
  submitScientistSignoff: async (payload) => {
    const res = await artifactSlice.submitScientistSignoff(payload);
    if (res?.report) {
      set({ scientificReport: res.report });
    }
    return res;
  },
  ...(createPlanSlice as unknown as StateCreator<OmicsStoreState, [], [], ReturnType<typeof createPlanSlice>>)(set, get, api),
  };
});

if (typeof window !== 'undefined') {
  const resumeActiveRunStream = () => {
    const { isStreaming, activeSessionId, activeRunId, ensureRunStreamAttached } = useOmicsStore.getState();
    if (isStreaming && activeSessionId && activeRunId && activeStreamTarget === null) {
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
