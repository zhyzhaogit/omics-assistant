import { describe, it, expect } from 'vitest';
import {
  completeInProgressSteps,
  ensureSingleInProgress,
  handlePlanStepEvent,
  handleTodoWrite,
  type PlanStepState,
} from './planReducer';

function step(id: string, status: PlanStepState['status']): PlanStepState {
  return { id, description: `Step ${id}`, status, error: null };
}

describe('ensureSingleInProgress', () => {
  it('keeps the first in_progress and resets duplicates to pending', () => {
    const steps = [step('a', 'in_progress'), step('b', 'in_progress'), step('c', 'completed')];
    const result = ensureSingleInProgress(steps);
    expect(result[0].status).toBe('in_progress');
    expect(result[1].status).toBe('pending');
    expect(result[2].status).toBe('completed');
  });
});

describe('completeInProgressSteps', () => {
  it('completes only in_progress steps', () => {
    const steps = [step('a', 'completed'), step('b', 'in_progress'), step('c', 'pending')];
    const result = completeInProgressSteps(steps);
    expect(result[0].status).toBe('completed');
    expect(result[1].status).toBe('completed');
    expect(result[2].status).toBe('pending');
  });
});

describe('handleTodoWrite', () => {
  it('creates steps from create mode payload', () => {
    const result = handleTodoWrite([], {
      mode: 'create',
      steps: [
        { title: 'Parse task', description: 'Parse the task' },
        { title: 'Run analysis' },
        { title: 'Report results' },
      ],
    });
    expect(result).toHaveLength(3);
    expect(result[0].description).toBe('Parse the task');
    // No explicit status in payload => all default to pending
    expect(result[0].status).toBe('pending');
    expect(result[1].status).toBe('pending');
  });

  it('preserves previous-run steps while replacing only the current run plan', () => {
    const firstRun = handleTodoWrite([], {
      mode: 'create',
      steps: [{ title: 'Inspect first request', status: 'completed' }],
    }, 'run-first');

    const secondRun = handleTodoWrite(firstRun, {
      mode: 'create',
      steps: [
        { title: 'Inspect follow-up', status: 'in_progress' },
        { title: 'Report follow-up', status: 'pending' },
      ],
    }, 'run-second');

    expect(secondRun.map((item) => item.description)).toEqual([
      'Inspect first request',
      'Inspect follow-up',
      'Report follow-up',
    ]);
    expect(secondRun[0].id).toContain('run-first');
    expect(secondRun[1].id).toContain('run-second');
  });

  it('updates the numbered step belonging to the current run only', () => {
    const previous = handleTodoWrite([], {
      mode: 'create',
      steps: [{ title: 'Earlier step', status: 'completed' }],
    }, 'run-first');
    const current = handleTodoWrite(previous, {
      mode: 'create',
      steps: [{ title: 'Current step', status: 'pending' }],
    }, 'run-second');

    const result = handleTodoWrite(current, {
      mode: 'update_step',
      step_num: 1,
      status: 'completed',
    }, 'run-second');

    expect(result[0].description).toBe('Earlier step');
    expect(result[0].status).toBe('completed');
    expect(result[1].description).toBe('Current step');
    expect(result[1].status).toBe('completed');
  });

  it('keeps a stopped run in history without demoting the retry active step', () => {
    const cancelled = handleTodoWrite([], {
      mode: 'create',
      steps: [
        { title: 'Interrupted work', status: 'in_progress' },
        { title: 'Not reached', status: 'pending' },
      ],
    }, 'run-cancelled');

    const retried = handleTodoWrite(cancelled, {
      mode: 'create',
      steps: [{ title: 'Retry work', status: 'in_progress' }],
    }, 'run-retry');

    expect(retried.find((item) => item.id === 'todo-run-cancelled-1')?.status).toBe('in_progress');
    expect(retried.find((item) => item.id === 'todo-run-retry-1')?.status).toBe('in_progress');
  });

  it('moves in_progress to the requested step within the same run', () => {
    const created = handleTodoWrite([], {
      mode: 'create',
      steps: [
        { title: 'First step', status: 'in_progress' },
        { title: 'Second step', status: 'pending' },
      ],
    }, 'run-current');

    const updated = handleTodoWrite(created, {
      mode: 'update_step',
      step_num: 2,
      status: 'in_progress',
    }, 'run-current');

    expect(updated.map((item) => item.status)).toEqual(['pending', 'in_progress']);
  });
});

describe('handlePlanStepEvent with done', () => {
  it('completes only work that actually started and leaves pending work truthful', () => {
    const steps = [
      step('todo-run-current-1', 'completed'),
      step('todo-run-current-2', 'in_progress'),
      step('todo-run-current-3', 'pending'),
    ];
    const doneEvent = { type: 'done' as const, run_id: 'run-current', metadata: { ok: true } };
    const result = handlePlanStepEvent(steps, doneEvent);
    expect(result.map((item) => item.status)).toEqual(['completed', 'completed', 'pending']);
  });

  it('keeps unfinished steps when the run did not succeed', () => {
    const steps = [step('a', 'in_progress'), step('b', 'pending')];
    const doneEvent = { type: 'done' as const, metadata: {} };
    const result = handlePlanStepEvent(steps, doneEvent);
    expect(result[0].status).toBe('in_progress');
    expect(result[1].status).toBe('pending');
  });

  it('does not complete an older scoped plan when a different run finishes without a plan', () => {
    const steps = [step('todo-run-previous-1', 'in_progress')];
    const doneEvent = { type: 'done' as const, run_id: 'run-without-plan', metadata: { ok: true } };

    expect(handlePlanStepEvent(steps, doneEvent)[0].status).toBe('in_progress');
  });

  it('does not infer ownership of legacy work from a new run completion', () => {
    const steps = [step('legacy-work', 'in_progress')];
    expect(handlePlanStepEvent(steps, {
      type: 'done', run_id: 'run-new', metadata: { ok: true },
    })).toEqual(steps);
  });

  it('does not complete scoped work when the done event has no run id', () => {
    const steps = [step('todo-run-previous-1', 'in_progress')];
    expect(handlePlanStepEvent(steps, { type: 'done', metadata: { ok: true } })).toEqual(steps);
  });
});
