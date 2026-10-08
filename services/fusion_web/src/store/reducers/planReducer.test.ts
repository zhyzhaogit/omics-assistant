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
