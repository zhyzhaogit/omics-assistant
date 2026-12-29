import { describe, expect, it } from 'vitest';
import { reduceTraceEvents } from '../../store/reducers/traceReducer';
import { compactTraceInvocations, summarizeTraceGroup } from './TraceAccordion';

describe('trace deliverables', () => {
  it('counts registered outputs per run and leaves input filenames in stdout only', () => {
    const events = ['original', 'retry'].flatMap((run_id) => {
      const event = (type: string, action_id: string, metadata: Record<string, unknown> = {}) => ({
        event: { type, session_id: 'session', run_id, metadata: { action_id, ...metadata } },
      });
      return [
        event('execution_started', 'read'),
        event('execution_completed', 'read', { stdout: 'reading uploads/original.csv' }),
        event('execution_started', 'write'),
        event('execution_completed', 'write', { stdout: 'wrote inventory.csv' }),
        event('artifact_created', 'write', { name: 'inventory.csv' }),
        event('artifact_created', 'write', { name: 'build_inventory.py' }),
      ];
    });
    const traces = compactTraceInvocations(reduceTraceEvents(events), undefined, {
      inputSection: 'input',
      stdoutSection: 'stdout',
      stderrSection: 'stderr',
      outputSection: 'output',
      executorSection: 'executor',
    });
    for (const runId of ['original', 'retry']) {
      const steps = traces.filter((trace) => trace.runId === runId);
      expect(steps).toHaveLength(2);
      expect(steps[0].stdout).toContain('uploads/original.csv');
      expect(steps[0].artifactNames).toEqual([]);
      expect(steps[1].artifactNames).toEqual(['inventory.csv', 'build_inventory.py']);
      expect(summarizeTraceGroup(steps).artifactCount).toBe(2);
    }
  });
});

it('requires a later successful invocation from the same run, excluding cancelled steps and metadata alone', () => {
  const [failure, success, other, cancelled] = reduceTraceEvents([
    { event: { type: 'execution_completed', run_id: 'a', metadata: { ok: false, self_heal_recovered: true } } },
    { event: { type: 'execution_completed', run_id: 'a', metadata: { ok: true } } },
    { event: { type: 'execution_completed', run_id: 'b', metadata: { ok: true } } },
    {
      event: {
        type: 'run_cancelled',
        run_id: 'a',
        metadata: { accepted: true, terminated: true, namespace_reset: false },
      },
    },
  ]);
  for (const traces of [[failure], [success, failure], [failure, other], [failure, cancelled]]) {
    expect(summarizeTraceGroup(traces)).toMatchObject({ selfHealCount: 0, hasUnrecoveredFailed: true, failedSteps: 1 });
  }
  expect(summarizeTraceGroup([failure, success])).toMatchObject({ selfHealCount: 1, isRecovered: true });
  expect(summarizeTraceGroup([cancelled])).toMatchObject({ cancelledSteps: 1, failedSteps: 0, selfHealCount: 0 });
});

it('keeps delayed results with their invocation across interleaved runs using the same action id', () => {
  const traces = reduceTraceEvents(
    ['a', 'b', 'a', 'b'].map((run_id, index) => ({
      event: {
        type: index < 2 ? 'execution_started' : 'execution_completed',
        run_id,
        metadata: { action_id: 'shared', ok: run_id === 'b' },
      },
    })),
  );
  const steps = compactTraceInvocations(traces, undefined, {
    inputSection: 'input',
    stdoutSection: 'stdout',
    stderrSection: 'stderr',
    outputSection: 'output',
    executorSection: 'executor',
  });
  expect(steps.map(({ runId, status }) => [runId, status])).toEqual([
    ['a', 'failed'],
    ['b', 'completed'],
  ]);
  expect(summarizeTraceGroup(steps).selfHealCount).toBe(0);
});
