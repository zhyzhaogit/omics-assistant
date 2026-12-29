import type { StateCreator } from 'zustand';
import { type ApiPlanApproval, fusionClient } from '../../api/fusionClient';
import type {
  AgentEvent,
  ExecutionMode,
  PackageEcosystem,
  PackageInstallRequestPayload,
  PackageSource,
  PlanApprovalKind,
  PlanApprovalState,
} from '../../domain/agentEvents';
import { dedupeArtifactsByPath } from '../reducers/artifactReducer';
import { handlePlanStepEvent } from '../reducers/planReducer';
import {
  type OmicsState,
  type PlanStep,
  asApprovalStep,
  mapEventRecordToTrace,
  mapFileToArtifact,
  mapPlanStep,
  mapRun,
  refreshCancelledSession,
} from '../storeHelpers';

export interface HitlPlanExtensions {
  executionMode: ExecutionMode;
  setExecutionMode: (mode: ExecutionMode) => void;
  editAndResumePlan: (feedback: string) => Promise<void>;
  ensureRunStreamAttached: (sessionId: string, runId: string) => void;
}

export type OmicsStoreState = OmicsState & HitlPlanExtensions;

export type PlanSlice = Pick<
  OmicsStoreState,
  'focusPlanStep' | 'markRunning' | 'archivePlanStep' | 'approvePlan' | 'editAndResumePlan' | 'rejectPlan' | 'cancelRun'
>;

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function formatInspectedContext(value: unknown): string | undefined {
  if (typeof value === 'string') {
    return value.trim() || undefined;
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    return undefined;
  }
  const record = value as Record<string, unknown>;
  const summary = nonEmptyString(record.summary ?? record.observation ?? record.text);
  if (summary) return summary;
  const lines: string[] = [];
  for (const [key, entry] of Object.entries(record)) {
    if (entry === null || entry === undefined || entry === '') continue;
    if (typeof entry === 'string' || typeof entry === 'number' || typeof entry === 'boolean') {
      lines.push(`${key}: ${String(entry)}`);
    } else if (Array.isArray(entry) && entry.length > 0) {
      const rendered = entry
        .slice(0, 6)
        .map((item) => (typeof item === 'string' || typeof item === 'number' ? String(item) : JSON.stringify(item)))
        .join(', ');
      lines.push(`${key}: ${rendered}${entry.length > 6 ? '…' : ''}`);
    } else if (typeof entry === 'object') {
      lines.push(`${key}: ${JSON.stringify(entry)}`);
    }
  }
  return lines.length > 0 ? lines.join('\n') : undefined;
}

function asExecutionMode(value: unknown): ExecutionMode | undefined {
  return value === 'plan' || value === 'run' ? value : undefined;
}

function asApprovalKind(value: unknown): PlanApprovalKind {
  return value === 'package_install' ? 'package_install' : 'plan';
}

function asPackageEcosystem(value: unknown): PackageEcosystem | undefined {
  return value === 'python' || value === 'r' ? value : undefined;
}

function asPackageSource(value: unknown): PackageSource | null | undefined {
  if (value === null) return null;
  return value === 'pypi' || value === 'cran' || value === 'bioconductor' ? value : undefined;
}

function normalizePackageRequest(value: unknown): PackageInstallRequestPayload | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined;
  const record = value as Record<string, unknown>;
  const ecosystem = asPackageEcosystem(record.ecosystem);
  const packages = Array.isArray(record.packages)
    ? record.packages
        .filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
        .map((item) => item.trim())
    : [];
  if (!ecosystem || packages.length === 0) return undefined;
  const source = asPackageSource(record.source);
  const reason = nonEmptyString(record.reason);
  const envId = nonEmptyString(record.env_id);
  return {
    ecosystem,
    packages,
    ...(source !== undefined ? { source } : {}),
    ...(reason ? { reason } : {}),
    ...(envId ? { env_id: envId } : {}),
  };
}

function ownsDecision(
  state: OmicsStoreState,
  sessionId: string,
  decision: Extract<PlanApprovalState, { status: 'approved' | 'rejected' }>,
) {
  // A newer approval or SSE decision can supersede this request even within the same run.
  return state.activeSessionId === sessionId && state.activeRunId === decision.runId && state.planApproval === decision;
}

function upsertMappedRun(
  runs: OmicsState['runs'],
  apiRun: Parameters<typeof mapRun>[0] | undefined,
): OmicsState['runs'] {
  if (!apiRun) return runs;
  const mapped = mapRun(apiRun);
  const exists = runs.some((run) => run.id === mapped.id);
  return exists ? runs.map((run) => (run.id === mapped.id ? mapped : run)) : [mapped, ...runs];
}

function appendDecisionEventOnce(
  state: OmicsStoreState,
  eventRecord: Parameters<typeof mapEventRecordToTrace>[0] | undefined,
  runId: string,
): { traces: OmicsState['traces']; lastSequenceByRun: Record<string, number> } {
  if (!eventRecord) {
    return { traces: state.traces, lastSequenceByRun: state.lastSequenceByRun };
  }
  const seq =
    typeof eventRecord.sequence === 'number' && Number.isInteger(eventRecord.sequence) ? eventRecord.sequence : null;
  const currentLast = state.lastSequenceByRun[runId] ?? 0;
  if (seq !== null && seq <= currentLast) {
    return { traces: state.traces, lastSequenceByRun: state.lastSequenceByRun };
  }
  return {
    traces: [...state.traces, mapEventRecordToTrace(eventRecord, state.traces.length)],
    lastSequenceByRun:
      seq !== null ? { ...state.lastSequenceByRun, [runId]: Math.max(currentLast, seq) } : state.lastSequenceByRun,
  };
}

export function normalizePlanApprovalFromApi(approval: ApiPlanApproval | null | undefined): PlanApprovalState {
  if (!approval || approval.status === 'idle') return { status: 'idle' };
  const runId = String(approval.run_id ?? '');
  const approvalId = nonEmptyString(approval.approval_id);
  const feedback = nonEmptyString(approval.feedback ?? approval.note ?? approval.reason);
  const inspectionSummary = formatInspectedContext(approval.inspection_summary ?? approval.inspected_context);

  if (approval.status === 'pending' || approval.status === 'awaiting_approval') {
    if (!approvalId || !runId) return { status: 'idle' };
    const approvalKind = asApprovalKind(approval.approval_kind);
    const packageRequest = normalizePackageRequest(approval.package_request);
    return {
      status: 'pending',
      approvalId,
      runId,
      planId: nonEmptyString(approval.plan_id),
      summary: nonEmptyString(approval.summary) ?? 'Review the proposed plan before continuing.',
      inspectionSummary,
      steps: Array.isArray(approval.steps) ? approval.steps.map(asApprovalStep) : [],
      executionMode: asExecutionMode(approval.execution_mode),
      approvalKind,
      ...(packageRequest ? { packageRequest } : {}),
      createdAt: approval.created_at,
      expiresAt: nonEmptyString(approval.expires_at),
    };
  }
  if (
    approval.status === 'approved' ||
    approval.status === 'edited' ||
    approval.status === 'edit_and_resume' ||
    approval.status === 'resumed'
  ) {
    const action =
      approval.action === 'edit_and_resume' || approval.status === 'edited' || approval.status === 'edit_and_resume'
        ? 'edit_and_resume'
        : 'approve';
    return {
      status: 'approved',
      approvalId,
      runId,
      action,
      ...(feedback ? { feedback } : {}),
    };
  }
  if (approval.status === 'rejected') {
    return {
      status: 'rejected',
      approvalId,
      runId,
      reason: feedback,
      feedback,
    };
  }
  if (approval.status === 'expired') {
    return { status: 'expired', approvalId, runId, reason: feedback };
  }
  if (approval.status === 'cancelled') {
    return { status: 'cancelled', approvalId, runId, reason: feedback };
  }
  return { status: 'idle' };
}

export function normalizePlanApprovalFromEvent(agentEvent: AgentEvent, fallbackSteps: PlanStep[]): PlanApprovalState {
  const metadata = agentEvent.metadata ?? {};
  const approvalId = String(metadata.approval_id ?? agentEvent.run_id ?? Date.now());
  const runId = String(agentEvent.run_id ?? metadata.run_id ?? '');
  const metadataSteps = Array.isArray(metadata.steps) ? metadata.steps.map(asApprovalStep) : fallbackSteps;
  const inspectionSummary = formatInspectedContext(
    metadata.inspection_summary ?? metadata.inspected_context ?? metadata.data_summary,
  );
  const summary =
    nonEmptyString(metadata.summary) ??
    nonEmptyString(agentEvent.content) ??
    'Review the proposed plan before continuing.';
  const approvalKind = asApprovalKind(metadata.approval_kind);
  const packageRequest = normalizePackageRequest(metadata.package_request);
  return {
    status: 'pending',
    approvalId,
    runId,
    planId: nonEmptyString(metadata.plan_id),
    summary,
    inspectionSummary,
    steps: metadataSteps,
    executionMode: asExecutionMode(metadata.execution_mode),
    approvalKind,
    ...(packageRequest ? { packageRequest } : {}),
    createdAt: agentEvent.timestamp,
    expiresAt: nonEmptyString(metadata.expires_at),
  };
}

export function normalizePlanApprovalFromDecisionEvent(
  agentEvent: AgentEvent,
  previous: PlanApprovalState,
): PlanApprovalState {
  const metadata = agentEvent.metadata ?? {};
  const approvalId =
    nonEmptyString(metadata.approval_id) ?? (previous.status !== 'idle' ? previous.approvalId : undefined);
  const runId = String(agentEvent.run_id ?? metadata.run_id ?? (previous.status !== 'idle' ? previous.runId : ''));
  const feedback = nonEmptyString(metadata.feedback ?? metadata.note ?? metadata.reason ?? agentEvent.content);
  const rawDecision = String(metadata.action ?? metadata.decision ?? metadata.status ?? '').toLowerCase();

  if (
    agentEvent.type === 'plan_rejected' ||
    (agentEvent.type === 'plan_approval_resolved' && (rawDecision === 'reject' || rawDecision === 'rejected'))
  ) {
    return {
      status: 'rejected',
      approvalId,
      runId,
      reason: feedback,
      feedback,
    };
  }
  if (
    agentEvent.type === 'plan_approval_cancelled' ||
    (agentEvent.type === 'plan_approval_resolved' && rawDecision === 'cancelled')
  ) {
    return { status: 'cancelled', approvalId, runId, reason: feedback };
  }
  if (
    agentEvent.type === 'plan_approval_expired' ||
    (agentEvent.type === 'plan_approval_resolved' && rawDecision === 'expired')
  ) {
    return { status: 'expired', approvalId, runId, reason: feedback };
  }
  if (
    agentEvent.type === 'plan_approved' ||
    agentEvent.type === 'plan_resumed' ||
    agentEvent.type === 'plan_edited' ||
    agentEvent.type === 'plan_approval_resolved'
  ) {
    const action =
      agentEvent.type === 'plan_edited' || rawDecision === 'edit_and_resume' || rawDecision === 'edited'
        ? 'edit_and_resume'
        : 'approve';
    return {
      status: 'approved',
      approvalId,
      runId,
      action,
      ...(feedback && action === 'edit_and_resume' ? { feedback } : {}),
    };
  }
  return previous;
}

export const createPlanSlice: StateCreator<OmicsStoreState, [], [], PlanSlice> = (set, get) => ({
  focusPlanStep: (focusedStepId) => set({ focusedStepId }),
  markRunning: (id) =>
    set((state) => ({
      planSteps: handlePlanStepEvent(state.planSteps, { type: 'plan_step_started', metadata: { step_id: id } }),
    })),
  archivePlanStep: async (stepId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId) {
      set((state) => ({ planSteps: state.planSteps.filter((step) => step.id !== stepId) }));
      return;
    }
    const previousPlanSteps = get().planSteps;
    set((state) => ({ planSteps: state.planSteps.filter((step) => step.id !== stepId), statusText: 'Archiving task' }));
    try {
      await fusionClient.archiveTask(sessionId, stepId);
      set({ statusText: 'Ready' });
    } catch (error) {
      set({
        planSteps: previousPlanSteps,
        statusText: 'Archive needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  approvePlan: async () => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId) return;
    const decision = {
      status: 'approved',
      approvalId: current.approvalId,
      runId: current.runId,
      action: 'approve',
    } as const;
    set({
      planApproval: decision,
      statusText: 'Streaming',
      isStreaming: true,
      activeRunId: current.runId,
      errorMessage: null,
    });
    try {
      const response = await fusionClient.decidePlanApproval(sessionId, current.runId, current.approvalId, 'approve');
      if (!ownsDecision(get(), sessionId, decision)) return;
      const nextApproval = response.approval ? normalizePlanApprovalFromApi(response.approval) : decision;
      set((state) => {
        const eventUpdate = appendDecisionEventOnce(state, response.event, current.runId);
        return {
          planApproval: nextApproval,
          runs: upsertMappedRun(state.runs, response.run),
          ...eventUpdate,
          isStreaming: true,
          activeRunId: current.runId,
          statusText: 'Streaming',
        };
      });
      get().ensureRunStreamAttached(sessionId, current.runId);
    } catch (error) {
      if (!ownsDecision(get(), sessionId, decision)) return;
      set({
        planApproval: current,
        statusText: 'Plan approval needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  editAndResumePlan: async (feedback) => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    const trimmed = feedback.trim();
    if (current.status !== 'pending' || !sessionId || !trimmed) return;
    const decision = {
      status: 'approved',
      approvalId: current.approvalId,
      runId: current.runId,
      action: 'edit_and_resume',
      feedback: trimmed,
    } as const;
    set({
      planApproval: decision,
      statusText: 'Streaming',
      isStreaming: true,
      activeRunId: current.runId,
      errorMessage: null,
    });
    try {
      const response = await fusionClient.decidePlanApproval(
        sessionId,
        current.runId,
        current.approvalId,
        'edit_and_resume',
        trimmed,
      );
      if (!ownsDecision(get(), sessionId, decision)) return;
      const normalized = response.approval ? normalizePlanApprovalFromApi(response.approval) : null;
      const nextApproval: PlanApprovalState =
        normalized && normalized.status === 'approved'
          ? { ...normalized, action: 'edit_and_resume', feedback: normalized.feedback ?? trimmed }
          : (normalized ?? decision);
      set((state) => {
        const eventUpdate = appendDecisionEventOnce(state, response.event, current.runId);
        return {
          planApproval: nextApproval,
          runs: upsertMappedRun(state.runs, response.run),
          ...eventUpdate,
          isStreaming: true,
          activeRunId: current.runId,
          statusText: 'Streaming',
        };
      });
      get().ensureRunStreamAttached(sessionId, current.runId);
    } catch (error) {
      if (!ownsDecision(get(), sessionId, decision)) return;
      set({
        planApproval: current,
        statusText: 'Plan approval needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  rejectPlan: async (reason) => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId) return;
    const trimmedReason = reason?.trim() || undefined;
    const decision = {
      status: 'rejected',
      approvalId: current.approvalId,
      runId: current.runId,
      reason: trimmedReason,
      feedback: trimmedReason,
    } as const;
    set({
      planApproval: decision,
      statusText: 'Rejecting plan',
      errorMessage: null,
    });
    try {
      const response = await fusionClient.decidePlanApproval(
        sessionId,
        current.runId,
        current.approvalId,
        'reject',
        trimmedReason,
      );
      if (!ownsDecision(get(), sessionId, decision)) return;
      const nextApproval = response.approval ? normalizePlanApprovalFromApi(response.approval) : decision;
      set((state) => {
        const eventUpdate = appendDecisionEventOnce(state, response.event, current.runId);
        const runCancelled = response.run?.status === 'cancelled';
        return {
          planApproval: nextApproval,
          runs: upsertMappedRun(state.runs, response.run),
          ...eventUpdate,
          ...(runCancelled ? { isStreaming: false, activeRunId: null } : {}),
          statusText: 'Ready',
        };
      });
    } catch (error) {
      if (!ownsDecision(get(), sessionId, decision)) return;
      set({
        planApproval: current,
        statusText: 'Plan rejection needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  cancelRun: async (runId) => {
    const current = get();
    if (current.isStreaming && (!current.activeRunId || current.activeRunId === runId)) {
      await current.stopStreaming();
      return;
    }
    const sessionId = get().activeSessionId;
    if (!sessionId) return;
    set({ statusText: 'Cancelling run', errorMessage: null });
    try {
      const cancellation = await fusionClient.cancelRun(sessionId, runId);
      const refreshed = await refreshCancelledSession(sessionId, get().activeProjectId);
      set({
        sessions: refreshed.sessions,
        runs: refreshed.runs.map(mapRun),
        artifacts: dedupeArtifactsByPath(refreshed.artifacts.map(mapFileToArtifact)),
        planSteps: refreshed.planSteps.map(mapPlanStep),
        statusText: cancellation.terminated ? 'Ready' : '正在停止，等待执行结束确认',
        isStreaming: !cancellation.terminated,
        activeRunId: cancellation.terminated ? null : runId,
      });
    } catch (error) {
      set({
        statusText: 'Cancel needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
});
