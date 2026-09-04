import { describe, it, expect } from 'vitest';
import {
  completeAllNonTerminalSteps,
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

describe('completeAllNonTerminalSteps', () => {
  it('completes both pending and in_progress steps', () => {
    const steps = [step('a', 'completed'), step('b', 'in_progress'), step('c', 'pending')];
    const result = completeAllNonTerminalSteps(steps);
    expect(result[0].status).toBe('completed');
    expect(result[1].status).toBe('completed');
    expect(result[2].status).toBe('completed');
  });

  it('preserves failed steps', () => {
    const steps = [step('a', 'failed'), step('b', 'pending')];
    const result = completeAllNonTerminalSteps(steps);
    expect(result[0].status).toBe('failed');
    expect(result[1].status).toBe('completed');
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
});

describe('handlePlanStepEvent with done', () => {
  it('completes all non-terminal steps on done event', () => {
    const steps = [step('a', 'completed'), step('b', 'in_progress'), step('c', 'pending')];
    const doneEvent = { type: 'done' as const, metadata: { ok: true } };
    const result = handlePlanStepEvent(steps, doneEvent);
    expect(result.every((s) => s.status === 'completed')).toBe(true);
  });

  it('keeps unfinished steps when the run did not succeed', () => {
    const steps = [step('a', 'in_progress'), step('b', 'pending')];
    const doneEvent = { type: 'done' as const, metadata: {} };
    const result = handlePlanStepEvent(steps, doneEvent);
    expect(result[0].status).toBe('in_progress');
    expect(result[1].status).toBe('pending');
  });
});
