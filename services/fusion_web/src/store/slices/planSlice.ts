import type { StateCreator } from 'zustand';
import { fusionClient } from '../../api/fusionClient';
import { dedupeArtifactsByPath } from '../reducers/artifactReducer';
import { handlePlanStepEvent } from '../reducers/planReducer';
import {
  type OmicsState,
  mapEventRecordToTrace,
  mapFileToArtifact,
  mapPlanStep,
  mapRun,
  planApprovalFromApi,
  refreshCancelledSession,
} from '../storeHelpers';

export type PlanSlice = Pick<
  OmicsState,
  | 'focusPlanStep'
  | 'markRunning'
  | 'archivePlanStep'
  | 'approvePlan'
  | 'rejectPlan'
  | 'cancelRun'
>;

export const createPlanSlice: StateCreator<OmicsState, [], [], PlanSlice> = (set, get) => ({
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
      set({ planSteps: previousPlanSteps, statusText: 'Archive needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  approvePlan: async () => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId) return;
    set({ planApproval: { status: 'approved', approvalId: current.approvalId, runId: current.runId }, statusText: 'Approving plan', errorMessage: null });
    try {
      const response = await fusionClient.decidePlanApproval(sessionId, current.runId, current.approvalId, 'approve');
      set((state) => ({
        planApproval: planApprovalFromApi(response.approval),
        traces: response.event ? [...state.traces, mapEventRecordToTrace(response.event, state.traces.length)] : state.traces,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ planApproval: current, statusText: 'Plan approval needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  rejectPlan: async (reason) => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId) return;
    set({ planApproval: { status: 'rejected', approvalId: current.approvalId, runId: current.runId, reason }, statusText: 'Rejecting plan', errorMessage: null });
    try {
      const response = await fusionClient.decidePlanApproval(sessionId, current.runId, current.approvalId, 'reject', reason);
      set((state) => ({
        planApproval: planApprovalFromApi(response.approval),
        traces: response.event ? [...state.traces, mapEventRecordToTrace(response.event, state.traces.length)] : state.traces,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ planApproval: current, statusText: 'Plan rejection needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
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
      set({ statusText: 'Cancel needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
});
