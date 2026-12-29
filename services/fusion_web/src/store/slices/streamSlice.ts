import type { StateCreator } from 'zustand';
import {
  ApiStatusError,
  fusionClient,
  type ApiAgentEvent,
  type ApiEventRecord,
  type ApiRun,
  type MessageStreamHandler,
} from '../../api/fusionClient';
import { translate } from '../../i18n';
import { AuthExpiredError } from '../../auth/authClient';
import type { AgentEvent } from '../../domain/agentEvents';
import { routeAgentEvent } from '../../services/agentEventRouter';
import { summarizeTaskTitle } from '../../utils/taskTitler';
import { dedupeArtifactsByPath, handleArtifactCreated, parseArtifactSnapshotPath } from '../reducers/artifactReducer';
import { handlePlanStepEvent } from '../reducers/planReducer';
import { extractStopProofFromAgentEvent, handleTraceUpdate } from '../reducers/traceReducer';
import {
  appendTrace,
  type ChatMessage,
  extractEventSequence,
  extractRunTelemetryFromMetadata,
  isTerminalRunStatus,
  listAllRunEvents,
  mapEventRecordToTrace,
  mapFileToArtifact,
  mapMessage,
  mapPlanStep,
  mapRun,
  mergeRunSnapshots,
  mergeRunTelemetry,
  persistActiveProjectId,
  persistActiveSessionId,
  persistHasSeenOnboarding,
  refreshCancelledSession,
  restoredRunActivity,
  type StopProofReceipt,
} from '../storeHelpers';
import { useUiStore } from '../uiStore';
import {
  normalizePlanApprovalFromApi,
  normalizePlanApprovalFromDecisionEvent,
  normalizePlanApprovalFromEvent,
} from './planSlice';
import {
  buildMessageWithArtifactAnchors,
  reconcilePendingFiles,
  isCurrentTaskReady,
  finalizeStreamingAssistant,
  isAbortError,
  isAwaitingStopConfirmation,
  STOP_CONFIRMATION_STATUS_TEXT,
  storeRuntime,
  type OmicsStoreState,
  type StoreGet,
  type StoreSet,
  uploadsForContext,
  waitForUploads,
  warnMissingDraftFiles,
} from './runtimeContext';

type StreamEventHandler = MessageStreamHandler & {
  flush: () => void;
  cancel: () => void;
};

const RECONNECT_BACKOFF_MS = [1000, 2000, 4000, 8000, 15000] as const;
const STOP_RECHECK_MS = 30000;
const ANSWER_INVALIDATING_EVENTS = new Set([
  'tool_call_started',
  'tool_result',
  'execution_started',
  'execution_stdout',
  'execution_stderr',
  'execution_completed',
  'error',
  'failure_converged',
  'enter_plan_mode',
]);

function collectMessageFiles(state: OmicsStoreState): string[] | null {
  const paths = new Set(state.pendingMessageFiles);
  for (const { id, path, sha256 } of state.artifactAnchors) {
    const isUpload = path.startsWith('uploads/');
    if (!isUpload && !path.startsWith('.artifacts/')) continue;
    if (!state.activeSessionId || state.loadedSessionId !== state.activeSessionId) return null;
    if (!isUpload && !parseArtifactSnapshotPath(path)) return null;
    const records = isUpload ? state.cloudFiles : state.artifacts;
    if (!records.some((file) => file.id === id && file.path === path && (!sha256 || sha256 === file.sha256)))
      return null;
    paths.add(path);
  }
  return [...paths];
}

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

function createStreamEventHandler(
  sessionId: string,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
  onAccepted?: () => void,
): StreamEventHandler {
  let assistantContent = '';
  let candidateAnswer: ChatMessage | undefined;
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

  const applyMetaPatch = (state: OmicsStoreState, updates: Partial<OmicsStoreState>): Partial<OmicsStoreState> => {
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
    const runId = pendingActiveRunId ?? get().activeRunId ?? undefined;
    if (last?.id === 'streaming-assistant' && (!last.runId || last.runId === runId)) {
      next[next.length - 1] = {
        ...last,
        runId,
        content: assistantContent,
        createdAt: last.createdAt ?? createdAt,
        isPending: false,
        pendingLabel: undefined,
      };
    } else {
      next.push({
        id: 'streaming-assistant',
        role: 'assistant',
        runId,
        content: assistantContent,
        createdAt,
        isPending: false,
      });
    }
    return next;
  };

  const flushPendingDelta = () => {
    if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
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
      if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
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

  const acceptRun = (runId?: string) => {
    if (runId) {
      pendingActiveRunId = runId;
      const target = storeRuntime.activeStreamTarget;
      if (target?.generation === streamGeneration && target.runId !== runId) {
        storeRuntime.activeStreamTarget = { ...target, runId };
      }
    }
    if (!accepted) {
      accepted = true;
      onAccepted?.();
    }
  };

  const handler = ((event: ApiAgentEvent) => {
    if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
      return;
    }
    const boundRunId = pendingActiveRunId ?? get().activeRunId;
    if (event.session_id && event.session_id !== sessionId) return;
    if (event.run_id && boundRunId && event.run_id !== boundRunId) return;
    const eventRunId = event.run_id ?? boundRunId ?? undefined;
    const eventSeq = extractEventSequence(event);
    if (eventRunId && eventSeq !== null) {
      const currentLast = Math.max(get().lastSequenceByRun[eventRunId] ?? 0, localWatermark.get(eventRunId) ?? 0);
      if (eventSeq <= currentLast) return;
      localWatermark.set(eventRunId, eventSeq);
      dirtySequences.set(eventRunId, Math.max(dirtySequences.get(eventRunId) ?? 0, eventSeq));
    }
    acceptRun(event.run_id);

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

    cancelFrame();
    const shouldFoldPendingDelta = hasPendingDelta;
    const pendingDeltaCreatedAt = lastDeltaCreatedAt || new Date().toISOString();
    hasPendingDelta = false;

    const patches: Array<(state: OmicsStoreState) => Partial<OmicsStoreState>> = [];
    // A failed done can follow a committed explanation. Only later work or an
    // error invalidates the candidate emitted by this reader.
    const invalidatesAnswer = ANSWER_INVALIDATING_EVENTS.has(event.type);
    const failedTerminal = event.type === 'run_cancelled' || (event.type === 'done' && event.metadata?.ok === false);
    if (failedTerminal || (invalidatesAnswer && (assistantContent || candidateAnswer))) {
      assistantContent = '';
      const revoked = invalidatesAnswer ? candidateAnswer : undefined;
      if (invalidatesAnswer) candidateAnswer = undefined;
      patches.push((state) => ({
        messages: finalizeStreamingAssistant(state.messages, eventRunId ?? null, true).filter(
          (message) => message !== revoked,
        ),
      }));
    }
    routeAgentEvent(event as AgentEvent, {
      onAssistantDelta: () => {},
      onFinalAnswer: (content, agentEvent) => {
        if (!content) return;
        assistantContent = '';
        const answer: ChatMessage = {
          id: `assistant-${Date.now()}`,
          role: 'assistant',
          runId: eventRunId,
          content,
          createdAt: agentEvent.timestamp ?? new Date().toISOString(),
        };
        candidateAnswer = answer;
        patches.push((state) => ({
          messages: [...finalizeStreamingAssistant(state.messages, eventRunId ?? null, true), answer],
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
        const meta = agentEvent.metadata;
        if (meta?.phase === 'skill_selection_warning' && Array.isArray(meta.invalid_selected_skills)) {
          const locale = get().locale;
          const names = meta.invalid_selected_skills.map(({ id, reason }) => {
            const label = translate(locale, reason === 'disabled' ? 'skillsDisabledLabel' : 'skillsUnavailable');
            return `${id} (${label})`;
          });
          const allSkipped = Array.isArray(meta.selected_skill_ids) && meta.selected_skill_ids.length === 0;
          const message = translate(locale, allSkipped ? 'skillsAllSkipped' : 'skillsSkipped', {
            names: names.join(', '),
          });
          useUiStore.getState().pushToast(message);
        }
        patches.push((state) => {
          const metadata = agentEvent.metadata ?? {};
          const isHeartbeat = metadata.phase === 'runtime_heartbeat';
          const elapsedSeconds = Number(metadata.elapsed_seconds);
          const messages =
            isHeartbeat && Number.isFinite(elapsedSeconds)
              ? state.messages.map((candidate) =>
                  candidate.id === 'streaming-assistant' && candidate.isPending
                    ? { ...candidate, pendingLabel: `分析仍在进行 · ${Math.round(elapsedSeconds)} 秒` }
                    : candidate,
                )
              : state.messages;
          const resetId = `namespace-reset-${agentEvent.run_id}`;
          const showReset = metadata.namespace_reset === true && !messages.some((message) => message.id === resetId);
          let telemetryUpdate: Partial<OmicsStoreState> = {};
          if (agentEvent.type === 'done') {
            const runKey =
              agentEvent.run_id ?? state.activeRunId ?? `run-${Object.keys(state.telemetryByRun).length + 1}`;
            const parsedUsage = extractRunTelemetryFromMetadata(
              metadata,
              agentEvent.run_id ?? state.activeRunId ?? undefined,
            );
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
            agentEvent.type === 'plan_approval_resolved' ||
            agentEvent.type === 'plan_resumed' ||
            agentEvent.type === 'plan_edited' ||
            agentEvent.type === 'plan_approval_cancelled' ||
            agentEvent.type === 'plan_approval_expired'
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
          // A rejected execution can recover. Show its trace and rely on the run's
          // terminal summary if recovery fails. Preserve independent archive errors.
          const showError =
            agentEvent.type === 'error' &&
            metadata.error_code !== 'executor_execution_rejected' &&
            metadata.error_code !== 'run_cancelled';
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
            messages: showReset
              ? [
                  ...messages,
                  {
                    id: resetId,
                    role: 'assistant' as const,
                    runId: eventRunId,
                    content: 'Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
                  },
                ]
              : messages,
            ...telemetryUpdate,
            ...hitlApprovalUpdate,
            ...(stopProof ? { latestStopProof: stopProof } : {}),
            ...cancellationPatch,
            ...(showError ? { errorMessage: agentEvent.content ?? '运行失败，请检查执行记录。' } : {}),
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

  handler.onRunId = (runId) => {
    if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) return;
    acceptRun(runId);
    flushPendingDelta();
  };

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

function withLocalResetNotices(projected: ChatMessage[], local: ChatMessage[]): ChatMessage[] {
  const notices = local.filter(
    (message) =>
      message.id.startsWith('namespace-reset-') &&
      !projected.some((candidate) => candidate.content === message.content),
  );
  return [...projected, ...notices];
}

// HTTP termination and worker EOF can both precede delivery of the cancellation tail.
function cancellationTail(state: OmicsStoreState, runId: string, records: ApiEventRecord[]): Partial<OmicsStoreState> {
  let failure = state.traces.find(
    (trace) =>
      trace.runId === runId && trace.eventType === 'error' && trace.metadata?.error_code === 'finalization_failed',
  );
  const traces = [...state.traces];
  let proof = state.latestStopProof?.runId === runId ? state.latestStopProof : null;
  const previousSequence = state.lastSequenceByRun[runId] ?? 0;
  let sequence = previousSequence;
  for (const record of records) {
    const { payload } = record;
    const metadata = payload?.metadata ?? record.metadata;
    if (
      record.run_id !== runId ||
      record.session_id !== state.activeSessionId ||
      (payload?.run_id && payload.run_id !== runId) ||
      (payload?.session_id && payload.session_id !== state.activeSessionId) ||
      (metadata?.run_id !== undefined && metadata.run_id !== runId) ||
      (metadata?.session_id !== undefined && metadata.session_id !== state.activeSessionId) ||
      (payload?.type && payload.type !== record.type)
    )
      continue;
    if (!failure && record.type === 'error' && metadata?.error_code === 'finalization_failed') {
      failure = mapEventRecordToTrace(record, traces.length);
      traces.push(failure);
      if (record.sequence > sequence) sequence = record.sequence;
    }
    if (!proof && record.type === 'run_cancelled') {
      const trace = mapEventRecordToTrace(record, traces.length);
      if (trace.stopProof) {
        proof = trace.stopProof;
        traces.push(trace);
        if (record.sequence > sequence) sequence = record.sequence;
      }
    }
  }
  return {
    traces,
    ...(sequence > previousSequence ? { lastSequenceByRun: { ...state.lastSequenceByRun, [runId]: sequence } } : {}),
    ...(proof ? { latestStopProof: proof } : {}),
    ...(failure ? { errorMessage: failure.rawContent || 'Failed to archive partial results.' } : {}),
  };
}

async function reconcileRunState(
  sessionId: string,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
  options: { streamError?: unknown; replayRunId?: string },
): Promise<boolean> {
  if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
    return false;
  }
  const [sessions, runRefresh, artifacts, planSteps, snapshot] = await Promise.all([
    fusionClient.listProjectTasks(get().activeProjectId).catch(() => get().sessions),
    fusionClient
      .listRuns(sessionId)
      .then((runs) => ({ confirmed: true, runs }))
      .catch(() => ({ confirmed: false, runs: [] as ApiRun[] })),
    fusionClient.listArtifacts(sessionId).catch(() => []),
    fusionClient.listPlan(sessionId).catch(() => []),
    fusionClient.getProjection(sessionId).catch(() => null),
  ]);
  if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
    return false;
  }
  const projection =
    (snapshot?.session?.id && snapshot.session.id !== sessionId) ||
    (snapshot?.session?.project_id && snapshot.session.project_id !== get().activeProjectId)
      ? null
      : snapshot;
  const projectedRuns = projection
    ? projection.active_run && !(projection.runs ?? []).some((run) => run.id === projection.active_run?.id)
      ? [projection.active_run, ...(projection.runs ?? [])]
      : (projection.runs ?? [])
    : [];
  const projectionHasRunState =
    projection !== null && (projection.runs !== undefined || projection.active_run !== undefined);
  const runs = mergeRunSnapshots(runRefresh.runs, projectedRuns).filter(
    (run) => !run.session_id || run.session_id === sessionId,
  );
  const activeRunId = get().activeRunId;
  const endingRun = runs.find((run) => run.id === activeRunId);
  const stopConfirmed = endingRun?.status === 'cancelled' && isAwaitingStopConfirmation(get());
  const missedCancellation = stopConfirmed && get().latestStopProof?.runId !== endingRun.id;
  const records = missedCancellation ? await listAllRunEvents(sessionId, [endingRun]).catch(() => []) : null;
  if (
    streamGeneration !== storeRuntime.activeStreamGeneration ||
    get().activeSessionId !== sessionId ||
    get().activeRunId !== activeRunId
  )
    return false;
  const liveArtifacts = get().artifacts;
  const livePlanSteps = get().planSteps;
  const projectedArtifacts = dedupeArtifactsByPath(artifacts.map(mapFileToArtifact));
  const refreshedActivity = restoredRunActivity(runs);
  const currentRunState = get();
  const { replayRunId } = options;
  const sameRun = replayRunId !== undefined && currentRunState.activeRunId === replayRunId;
  const needsReplay =
    !stopConfirmed &&
    sameRun &&
    (projection?.events?.latest_sequence_by_run?.[replayRunId] ?? 0) >
      (currentRunState.lastSequenceByRun[replayRunId] ?? 0);
  // Keep the draft until the original run's tail is consumed, before
  // installing terminal messages or switching to a newer active run.
  if (needsReplay && refreshedActivity.activeRunId !== replayRunId) return true;
  const wasStopping = isAwaitingStopConfirmation(currentRunState);
  const runStateConfirmed =
    (runRefresh.confirmed || projectionHasRunState) &&
    (!wasStopping ||
      endingRun ||
      refreshedActivity.isStreaming ||
      currentRunState.latestStopProof?.runId === currentRunState.activeRunId);
  const cancellationStillPending =
    refreshedActivity.isStreaming && refreshedActivity.activeRunId === currentRunState.activeRunId && wasStopping;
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
          ? wasStopping
            ? currentRunState.statusText
            : '等待运行结束确认'
          : currentRunState.statusText,
      };
  const takeover = runActivity.activeRunId !== null && runActivity.activeRunId !== currentRunState.activeRunId;
  let nextMessages: ChatMessage[] | undefined;
  if (!runActivity.isStreaming || takeover) {
    const localCleaned = finalizeStreamingAssistant(
      currentRunState.messages,
      currentRunState.activeRunId,
      takeover || endingRun?.status === 'failed' || endingRun?.status === 'cancelled',
    );
    const projectedMessages = (projection?.messages ?? projection?.session?.messages ?? [])
      .map(mapMessage)
      .filter((message): message is ChatMessage => message !== null);
    // A failed run can persist only the user message even after streaming partial output.
    const projectedTurnId = runActivity.activeRunId ?? currentRunState.activeRunId;
    const includesRun = projectedMessages.some((message) => message.runId === projectedTurnId);
    if (projectedMessages.length > 0 && (includesRun || projectedMessages.length >= localCleaned.length)) {
      nextMessages = withLocalResetNotices(projectedMessages, localCleaned);
    } else {
      nextMessages = localCleaned;
    }
  }
  const streamErrorMessage =
    options.streamError && runActivity.isStreaming
      ? options.streamError instanceof Error
        ? options.streamError.message
        : String(options.streamError)
      : undefined;
  set({
    sessions,
    runs: runs.map(mapRun),
    artifacts: projectedArtifacts.length > 0 ? projectedArtifacts : liveArtifacts,
    planSteps: planSteps.length > 0 ? planSteps.map(mapPlanStep) : livePlanSteps,
    governance: projection?.governance ?? currentRunState.governance,
    ...(projection?.plan_approval !== undefined
      ? { planApproval: normalizePlanApprovalFromApi(projection.plan_approval) }
      : {}),
    ...runActivity,
    ...(records && endingRun ? cancellationTail(currentRunState, endingRun.id, records) : {}),
    ...(nextMessages ? { messages: nextMessages } : {}),
    ...(takeover
      ? { errorMessage: null, latestStopProof: null }
      : endingRun?.status === 'failed' && endingRun.error_summary
        ? { errorMessage: endingRun.error_summary }
        : streamErrorMessage
          ? { errorMessage: streamErrorMessage }
          : {}),
  });
  if (takeover && runActivity.activeRunId) {
    get().ensureRunStreamAttached(sessionId, runActivity.activeRunId);
    return false;
  }
  // EOF can arrive between events. Matching cursors only mean we have caught up so far.
  const needsLiveTail = sameRun && runActivity.activeRunId === replayRunId && (!awaitingApprovalRun || wasStopping);
  return needsReplay || needsLiveTail;
}

export async function attachToActiveRun(
  sessionId: string,
  runId: string,
  initialAfterSequence: number,
  streamGeneration: number,
  get: StoreGet,
  set: StoreSet,
  onEvent = createStreamEventHandler(sessionId, streamGeneration, get, set),
): Promise<void> {
  let afterSequence = initialAfterSequence;
  for (let attempt = 0; ; attempt += 1) {
    if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
      return;
    }
    storeRuntime.activeStreamTarget = { sessionId, runId, generation: streamGeneration };
    let streamError: unknown;
    try {
      await fusionClient.streamRunEvents(sessionId, runId, afterSequence, {
        onOpen: () => {
          if (streamGeneration !== storeRuntime.activeStreamGeneration || get().activeSessionId !== sessionId) {
            return;
          }
          if (!isAwaitingStopConfirmation(get()) && get().planApproval.status !== 'pending') {
            set({ statusText: 'Streaming', isStoppingRun: false });
          }
        },
        onEvent,
      });
    } catch (error) {
      if (isAbortError(error)) return;
      streamError = error;
    } finally {
      onEvent.flush();
      if (storeRuntime.activeStreamTarget?.generation === streamGeneration) {
        storeRuntime.activeStreamTarget = null;
      }
    }
    // Pending cancellation can outlive the worker. Keep checking at low frequency
    // after the normal retry budget, while this reader still owns the run.
    const canRetry =
      (attempt < RECONNECT_BACKOFF_MS.length || isAwaitingStopConfirmation(get())) &&
      !isNonRetryableStreamError(streamError);
    const shouldReconnect = await reconcileRunState(sessionId, streamGeneration, get, set, {
      streamError,
      replayRunId: canRetry ? runId : undefined,
    });
    if (
      streamGeneration !== storeRuntime.activeStreamGeneration ||
      get().activeSessionId !== sessionId ||
      get().activeRunId !== runId ||
      !canRetry ||
      (!shouldReconnect && (!streamError || !get().isStreaming))
    ) {
      return;
    }
    if (!isAwaitingStopConfirmation(get())) {
      set({ statusText: get().locale === 'en' ? 'Reconnecting' : '正在重连' });
    }
    if (attempt < RECONNECT_BACKOFF_MS.length) {
      const waitFn = reconnectDelayOverride ?? defaultReconnectDelay;
      await waitFn(RECONNECT_BACKOFF_MS[attempt]);
    } else {
      await defaultReconnectDelay(STOP_RECHECK_MS);
    }
    if (get().activeRunId !== runId) return;
    afterSequence = Math.max(afterSequence, get().lastSequenceByRun[runId] ?? 0);
  }
}

export type StreamSlice = Pick<
  OmicsStoreState,
  'disconnectActiveStream' | 'ensureRunStreamAttached' | 'retryMessage' | 'submitMessage' | 'stopStreaming'
>;

export const createStreamSlice: StateCreator<OmicsStoreState, [], [], StreamSlice> = (set, get) => ({
  disconnectActiveStream: () => {
    storeRuntime.activeStreamGeneration += 1;
    storeRuntime.activeStreamTarget = null;
    fusionClient.disconnectActiveStream();
    if (get().isLoadingExample) set({ isLoadingExample: false });
  },

  ensureRunStreamAttached: (sessionId, runId) => {
    if (!sessionId || !runId || get().activeSessionId !== sessionId) return;
    if (
      storeRuntime.activeStreamTarget &&
      storeRuntime.activeStreamTarget.sessionId === sessionId &&
      (storeRuntime.activeStreamTarget.runId === runId || storeRuntime.activeStreamTarget.runId === null)
    ) {
      return;
    }
    const streamGeneration = ++storeRuntime.activeStreamGeneration;
    const afterSequence = get().lastSequenceByRun[runId] ?? 0;
    void attachToActiveRun(sessionId, runId, afterSequence, streamGeneration, get, set);
  },

  retryMessage: (retryRunId) => get().submitMessage({ retryRunId }),

  submitMessage: async (message, designContext, onAccepted) => {
    if (get().isLoadingExample || !isCurrentTaskReady(get())) return;
    const retry = typeof message === 'string' ? null : message;
    const original = retry
      ? get().messages.find((item) => item.role === 'user' && item.canRetry && item.runId === retry.retryRunId)
      : undefined;
    if (retry && (!retry.retryRunId || !original || !get().activeSessionId)) return;
    const trimmed = typeof message === 'string' ? message.trim() : original?.content.trim();
    if (!trimmed || get().isStreaming) return;
    const requestGeneration = storeRuntime.activeStreamGeneration;
    const { selectedSkills, selectedCustomIds, uiPrefsUserId, selectedModelProfileId } = useUiStore.getState();
    const requestProjectId = get().activeProjectId;
    if (uploadsForContext(requestProjectId, requestGeneration).length > 0) {
      const { composerDraft, pendingMessageFiles, artifactAnchors, executionMode } = get();
      const uploadsSucceeded = await waitForUploads(requestProjectId, requestGeneration);
      if (requestGeneration !== storeRuntime.activeStreamGeneration) return;
      const current = get();
      if (
        !retry &&
        (!uploadsSucceeded ||
          current.composerDraft !== composerDraft ||
          pendingMessageFiles.some((path) => !current.pendingMessageFiles.includes(path)) ||
          current.artifactAnchors !== artifactAnchors ||
          current.executionMode !== executionMode ||
          useUiStore.getState().selectedModelProfileId !== selectedModelProfileId)
      )
        return;
    }
    const currentUi = useUiStore.getState();
    if (
      !isCurrentTaskReady(get()) ||
      get().isStreaming ||
      currentUi.uiPrefsUserId !== uiPrefsUserId ||
      (!retry && (currentUi.selectedSkills !== selectedSkills || currentUi.selectedCustomIds !== selectedCustomIds))
    )
      return;
    const previousMessages = get().messages;
    const previousSessions = get().sessions;
    const messageFiles = retry ? [] : collectMessageFiles(get());
    if (!messageFiles) {
      currentUi.pushToast(translate(get().locale, 'artifactReferenceUnresolved'), 'error');
      return;
    }
    const { invalidatedDraft, locale } = get();
    if (!retry && invalidatedDraft?.text === trimmed) {
      const missing = invalidatedDraft.paths.filter((path) => !messageFiles.includes(path));
      if (missing.length) {
        warnMissingDraftFiles(locale, missing);
        return;
      }
    }
    const previousCloudFiles = get().cloudFiles;
    const previousInput = {
      composerDraft: get().composerDraft || trimmed,
      pendingMessageFiles: get().pendingMessageFiles,
      artifactAnchors: get().artifactAnchors,
    };
    const historyText = previousInput.composerDraft.trim() === trimmed ? previousInput.composerDraft : trimmed;
    const previousComposerHistory = get().composerHistory;
    const previousComposerHistoryCursor = get().composerHistoryCursor;
    storeRuntime.activeHydrationGeneration += 1;
    storeRuntime.activeSessionLoadGeneration += 1;
    const streamGeneration = ++storeRuntime.activeStreamGeneration;
    const executionMode = get().executionMode;
    const outgoingMessage =
      original?.content ?? buildMessageWithArtifactAnchors(trimmed, previousInput.artifactAnchors);
    let sessionId = get().activeSessionId;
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
      ...(!retry && {
        composerDraft: '',
        invalidatedDraft: null,
        composerHistory:
          state.composerHistory[state.composerHistory.length - 1] === historyText
            ? state.composerHistory
            : [...state.composerHistory, historyText].slice(-50),
        composerHistoryCursor: null,
        pendingMessageFiles: [],
        artifactAnchors: [],
      }),
      messages: [...state.messages, userMessage, streamingPlaceholder],
      sessions:
        sessionId && !retry
          ? state.sessions.map((session) =>
              session.id === sessionId && (!session.title || session.title === session.id)
                ? { ...session, title: optimisticTitle }
                : session,
            )
          : state.sessions,
      traces: state.traces,
      isStreaming: true,
      isStoppingRun: false,
      activeRunId: null,
      statusText: 'Streaming',
      errorMessage: null,
      latestStopProof: null,
    }));
    let onEvent: StreamEventHandler | undefined;
    try {
      if (!sessionId) {
        const session = await fusionClient.createSession(get().activeProjectId);
        if (streamGeneration !== storeRuntime.activeStreamGeneration) return;
        if (uiPrefsUserId !== useUiStore.getState().uiPrefsUserId) {
          set({ isStreaming: false, statusText: 'Ready' });
          return;
        }
        sessionId = session.id;
        persistActiveSessionId(session.id);
        if (session.project_id) persistActiveProjectId(session.project_id);
        set({
          activeSessionId: session.id,
          loadedSessionId: session.id,
          activeProjectId: session.project_id ?? get().activeProjectId,
          sessions: [
            { ...session, title: optimisticTitle },
            ...get().sessions.filter((item) => item.id !== session.id),
          ],
          planSteps: [],
          artifacts: [],
          cloudFiles: [],
          runs: [],
          planApproval: { status: 'idle' },
        });
      }
      onEvent = createStreamEventHandler(sessionId, streamGeneration, get, set, onAccepted);
      storeRuntime.activeStreamTarget = { sessionId, runId: null, generation: streamGeneration };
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
      if (!retry && useUiStore.getState().selectedSkills === selectedSkills)
        useUiStore.getState().clearSelectedSkills();
      try {
        if (retry) {
          await fusionClient.streamMessage(sessionId, outgoingMessage, retry, onEvent);
        } else if (selectedModelProfileId || selectedSkills.length) {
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
            selectedCustomIds,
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
        if (storeRuntime.activeStreamTarget?.generation === streamGeneration) {
          storeRuntime.activeStreamTarget = null;
        }
      }
      const runId = get().activeRunId;
      const shouldReconnect = await reconcileRunState(sessionId, streamGeneration, get, set, {
        replayRunId: runId ?? undefined,
      });
      if (runId && shouldReconnect) {
        const afterSequence = get().lastSequenceByRun[runId] ?? 0;
        void attachToActiveRun(sessionId, runId, afterSequence, streamGeneration, get, set, onEvent);
      }
    } catch (error) {
      if (
        streamGeneration !== storeRuntime.activeStreamGeneration ||
        (sessionId && get().activeSessionId !== sessionId)
      ) {
        return;
      }
      if (retry && !get().activeRunId) {
        set({
          messages: previousMessages,
          isStreaming: false,
          isStoppingRun: false,
          statusText: 'Ready',
          errorMessage: isAbortError(error) ? null : error instanceof Error ? error.message : String(error),
        });
        return;
      }
      const ui = useUiStore.getState();
      const input = get();
      const canRestoreInput =
        ui.uiPrefsUserId === uiPrefsUserId &&
        !input.composerDraft &&
        !input.pendingMessageFiles.length &&
        !input.artifactAnchors.length;
      const restoreSkills = () => {
        if (selectedSkills.length && ui.uiPrefsUserId === uiPrefsUserId && !ui.selectedSkills.length) {
          useUiStore.setState({ selectedSkills, selectedCustomIds });
        }
      };
      const rollback = {
        messages: previousMessages,
        ...(canRestoreInput && {
          composerHistory: previousComposerHistory,
          ...previousInput,
          ...reconcilePendingFiles(
            previousInput.pendingMessageFiles,
            { cloudFiles: previousCloudFiles, composerDraft: previousInput.composerDraft, invalidatedDraft },
            input.cloudFiles,
            input.locale,
          ),
          composerHistoryCursor: previousComposerHistoryCursor,
        }),
        isStreaming: false,
        isStoppingRun: false,
        activeRunId: null,
        statusText: 'Ready',
        errorMessage: null,
      };
      const rejectedDesign =
        !retry && Boolean(designContext) && error instanceof ApiStatusError && error.status === 422;
      if (rejectedDesign) {
        restoreSkills();
        set({ ...rollback, sessions: previousSessions });
        throw error;
      }
      const isAbort = isAbortError(error);
      const unconfirmedRunId = get().activeRunId;
      if (unconfirmedRunId) {
        const wasStopping = isAwaitingStopConfirmation(get());
        const unconfirmedStatus = wasStopping ? STOP_CONFIRMATION_STATUS_TEXT : '等待运行结束确认';
        if (isAbort) {
          set({
            isStreaming: true,
            isStoppingRun: wasStopping,
            activeRunId: unconfirmedRunId,
            statusText: unconfirmedStatus,
            errorMessage: null,
          });
          return;
        }
        const authExpired =
          error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError');
        set((state) => ({
          traces: [
            ...state.traces,
            {
              id: `error-${Date.now()}`,
              title: 'Connection needs attention',
              status: 'failed',
              duration: 'live',
              details: error instanceof Error ? error.message : String(error),
            },
          ],
          isStreaming: true,
          isStoppingRun: wasStopping,
          activeRunId: unconfirmedRunId,
          statusText: unconfirmedStatus,
          errorMessage: error instanceof Error ? error.message : String(error),
        }));
        if (!authExpired && sessionId && !isNonRetryableStreamError(error)) {
          const afterSequence = get().lastSequenceByRun[unconfirmedRunId] ?? 0;
          void attachToActiveRun(sessionId, unconfirmedRunId, afterSequence, streamGeneration, get, set, onEvent);
        }
        return;
      }
      restoreSkills();
      if (isAbort) {
        set(rollback);
        return;
      }
      const rateLimited = error instanceof ApiStatusError && error.status === 429;
      set((state) => ({
        ...rollback,
        traces: [
          ...state.traces,
          {
            id: `error-${Date.now()}`,
            title: 'Connection needs attention',
            status: 'failed',
            duration: 'live',
            details: error instanceof Error ? error.message : String(error),
          },
        ],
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
    const streamGeneration = storeRuntime.activeStreamGeneration;
    let namespaceReset = false;
    const ownsStop = () =>
      streamGeneration === storeRuntime.activeStreamGeneration &&
      get().activeSessionId === sessionId &&
      get().isStreaming &&
      (!get().activeRunId || get().activeRunId === runId);
    try {
      if (sessionId && !runId) {
        runId = (await fusionClient.listRuns(sessionId)).find((run) => !isTerminalRunStatus(run.status))?.id ?? null;
        if (!ownsStop()) return;
      }
      if (!sessionId || !runId) {
        set({
          statusText: '等待运行标识',
          errorMessage: '尚未获取运行标识，请稍后重试停止。',
        });
        return;
      }
      set({ statusText: STOP_CONFIRMATION_STATUS_TEXT, isStoppingRun: true, errorMessage: null });
      const cancellation = await fusionClient.cancelRun(sessionId, runId);
      if (!ownsStop()) return;
      if (!cancellation.terminated) {
        set({ statusText: STOP_CONFIRMATION_STATUS_TEXT, isStoppingRun: true, errorMessage: null });
        return;
      }
      namespaceReset = cancellation.namespace_reset;
    } catch (error) {
      if (!ownsStop()) return;
      set({
        statusText: '停止未确认',
        isStoppingRun: false,
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      return;
    }
    get().disconnectActiveStream();
    const refreshGeneration = storeRuntime.activeStreamGeneration;

    set((curr) => {
      const messages = finalizeStreamingAssistant(curr.messages, runId, true);
      const resetId = `namespace-reset-${runId}`;
      const showReset = namespaceReset && !messages.some((message) => message.id === resetId);
      const stopTimestamp = new Date().toISOString();
      const stopProof: StopProofReceipt = {
        runId: runId ?? '',
        cancelledBy: 'user',
        accepted: true,
        terminated: true,
        namespaceReset,
        summary: namespaceReset ? '执行已安全终止，Python 会话变量已重置；磁盘文件保留。' : '执行已安全终止。',
        timestamp: stopTimestamp,
      };
      const hasStopTrace = curr.traces.some((trace) => trace.eventType === 'run_cancelled' && trace.runId === runId);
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
        messages: showReset
          ? [
              ...messages,
              {
                id: resetId,
                role: 'assistant' as const,
                runId: runId ?? undefined,
                content: '执行已停止，Python会话变量已重置；磁盘文件仍保留，后续分析需要重新加载输入。',
              },
            ]
          : messages,
        traces: nextTraces,
        latestStopProof: stopProof,
        isStreaming: false,
        isStoppingRun: false,
        activeRunId: null,
        statusText: 'Ready',
        errorMessage: null,
      };
    });
    const [refreshed, projection, records] = await Promise.all([
      refreshCancelledSession(sessionId, projectId).catch(() => null),
      fusionClient.getProjection(sessionId).catch(() => null),
      listAllRunEvents(sessionId, [{ id: runId, session_id: sessionId, status: 'cancelled' }]).catch(() => []),
    ]);
    const current = get();
    if (
      refreshGeneration !== storeRuntime.activeStreamGeneration ||
      current.activeSessionId !== sessionId ||
      current.activeProjectId !== projectId
    )
      return;

    const projected = (projection?.messages ?? projection?.session?.messages ?? [])
      .map(mapMessage)
      .filter((message): message is ChatMessage => message !== null);
    const ownsSession =
      projection?.session?.id === sessionId &&
      (!projection.session.project_id || projection.session.project_id === projectId);
    const next = ownsSession ? projection.active_run : null;
    const takeover = next && next.id !== runId && next.session_id === sessionId && !isTerminalRunStatus(next.status);
    const ownsTurn =
      ownsSession &&
      projected.some((message) => message.role === 'user' && message.runId === (takeover ? next.id : runId));
    set({
      ...cancellationTail(current, runId, records),
      ...(ownsTurn ? { messages: withLocalResetNotices(projected, current.messages) } : {}),
      ...(refreshed
        ? {
            sessions: refreshed.sessions,
            runs: refreshed.runs.map(mapRun),
            artifacts: dedupeArtifactsByPath(refreshed.artifacts.map(mapFileToArtifact)),
            planSteps: refreshed.planSteps.map(mapPlanStep),
          }
        : {}),
      ...(takeover
        ? {
            activeRunId: next.id,
            isStreaming: true,
            statusText: restoredRunActivity([next]).statusText,
            runs: mergeRunSnapshots(projection?.runs ?? refreshed?.runs ?? [], [next]).map(mapRun),
            latestStopProof: null,
            errorMessage: null,
          }
        : {}),
    });
    if (takeover) get().ensureRunStreamAttached(sessionId, next.id);
  },
});
