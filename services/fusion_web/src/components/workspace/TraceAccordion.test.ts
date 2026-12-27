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
