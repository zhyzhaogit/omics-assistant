import { type AgentEvent, type TaskStatus, type TodoWritePayload, normalizeTaskStatus } from '../../domain/agentEvents';

export interface PlanStepState {
  id: string;
  description: string;
  status: TaskStatus;
  error?: string | null;
}

function terminal(status: TaskStatus): boolean {
  return status === 'completed' || status === 'failed';
}

export function ensureSingleInProgress(steps: PlanStepState[]): PlanStepState[] {
  let seenInProgress = false;
  return steps.map((step) => {
    if (step.status === 'in_progress') {
      if (!seenInProgress) {
        seenInProgress = true;
        return step;
      }
      return { ...step, status: 'pending' };
    }
    return step;
  });
}

export function completeInProgressSteps(steps: PlanStepState[]): PlanStepState[] {
  return steps.map((step) =>
    step.status === 'in_progress' ? { ...step, status: 'completed', error: null } : step,
  );
}

/** Force-complete ALL non-terminal steps (pending + in_progress) when the run finishes. */
export function completeAllNonTerminalSteps(steps: PlanStepState[]): PlanStepState[] {
  return steps.map((step) =>
    terminal(step.status) ? step : { ...step, status: 'completed', error: null },
  );
}

function applySingleInProgress(steps: PlanStepState[], activeId: string): PlanStepState[] {
  return steps.map((step) => {
    if (step.id === activeId) return step;
    if (step.status === 'in_progress' && !terminal(step.status)) return { ...step, status: 'pending' };
    return step;
  });
}

export function handleTodoWrite(steps: PlanStepState[], payload: TodoWritePayload): PlanStepState[] {
  if (payload.mode === 'create') {
    return ensureSingleInProgress(
      payload.steps.map((step, index) => ({
        id: `todo-${index + 1}`,
        description: step.description || step.title,
        status: normalizeTaskStatus(step.status),
        error: null,
      })),
    );
  }

  const targetIndex = Math.max(0, payload.step_num - 1);
  const next = [...steps];
  const existing = next[targetIndex];
  const status = normalizeTaskStatus(payload.status);
  next[targetIndex] = {
    id: existing?.id ?? `todo-${payload.step_num}`,
    description: payload.description || existing?.description || `Step ${payload.step_num}`,
    status,
    error: payload.error ?? existing?.error ?? null,
  };
  return status === 'in_progress' ? applySingleInProgress(ensureSingleInProgress(next), next[targetIndex].id) : ensureSingleInProgress(next);
}

export function handlePlanStepEvent(steps: PlanStepState[], event: AgentEvent): PlanStepState[] {
  const metadata = event.metadata ?? {};
  if (event.type === 'done' && metadata.ok === true) {
    return completeAllNonTerminalSteps(steps);
  }
  if (event.type === 'todo_write') {
    const payload = metadata.payload ?? metadata;
    if (payload && typeof payload === 'object' && 'mode' in payload) return handleTodoWrite(steps, payload as TodoWritePayload);
    return steps;
  }
  if (event.type === 'plan_created' && Array.isArray(metadata.steps)) {
    return ensureSingleInProgress(
      metadata.steps.map((step, index) => {
        const record = step && typeof step === 'object' ? (step as Record<string, unknown>) : {};
        return {
          id: typeof record.id === 'string' ? record.id : `plan-${index + 1}`,
          description: String(record.title || record.description || record.id || `Step ${index + 1}`),
          status: normalizeTaskStatus(typeof record.status === 'string' ? record.status : undefined),
          error: typeof record.error === 'string' ? record.error : null,
        };
      }),
    );
  }
  if (event.type !== 'plan_step_started' && event.type !== 'plan_step_completed' && event.type !== 'plan_step_failed') return steps;

  const stepId = typeof metadata.step_id === 'string' ? metadata.step_id : '';
  if (!stepId) return steps;
  const status: TaskStatus = event.type === 'plan_step_started' ? 'in_progress' : event.type === 'plan_step_completed' ? 'completed' : 'failed';
  const existing = steps.find((step) => step.id === stepId);
  const updated = existing
    ? steps.map((step) => (step.id === stepId ? { ...step, status, error: typeof metadata.error === 'string' ? metadata.error : step.error ?? null } : step))
    : [...steps, { id: stepId, description: stepId, status, error: typeof metadata.error === 'string' ? metadata.error : null }];
  return status === 'in_progress' ? applySingleInProgress(ensureSingleInProgress(updated), stepId) : ensureSingleInProgress(updated);
}
