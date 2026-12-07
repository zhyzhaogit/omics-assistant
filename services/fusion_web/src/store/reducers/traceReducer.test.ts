import { describe, it, expect } from 'vitest';
import {
  handleTraceUpdate,
  isTimelineTraceEvent,
  appendTraceFromEvent,
  formatDurationMs,
  computeDurationMs,
  reduceTraceEvents,
} from './traceReducer';
import type { AgentEvent } from '../../domain/agentEvents';

function makeEvent(
  type: string,
  content?: string,
  metadata?: Record<string, unknown>,
  timestamp?: string,
  runId = 'r1',
): AgentEvent {
  return {
    type,
    content: content ?? null,
    metadata: metadata ?? null,
    session_id: 's1',
    run_id: runId,
    timestamp,
  };
}

describe('isTimelineTraceEvent', () => {
  it('filters out done events', () => {
    expect(isTimelineTraceEvent(makeEvent('done'))).toBe(false);
  });

  it('filters out final_answer events', () => {
    expect(isTimelineTraceEvent(makeEvent('final_answer', 'hello'))).toBe(false);
  });

  it('filters out assistant_delta events', () => {
    expect(isTimelineTraceEvent(makeEvent('assistant_delta', 'chunk'))).toBe(false);
  });

  it('filters out noisy lifecycle traces', () => {
    expect(isTimelineTraceEvent(makeEvent('trace', 'Runtime request started.'))).toBe(false);
    expect(isTimelineTraceEvent(makeEvent('trace', 'Biomni A1 is thinking.'))).toBe(false);
    expect(isTimelineTraceEvent(makeEvent('trace', 'No tool call was needed before the final answer.'))).toBe(false);
  });

  it('filters out model_thinking phase', () => {
    expect(isTimelineTraceEvent(makeEvent('trace', 'thinking...', { phase: 'model_thinking' }))).toBe(false);
  });

  it('keeps tool_call_started events', () => {
    expect(isTimelineTraceEvent(makeEvent('tool_call_started', 'running python'))).toBe(true);
  });

  it('keeps execution_completed events', () => {
    expect(isTimelineTraceEvent(makeEvent('execution_completed', 'done'))).toBe(true);
  });

  it('keeps error events', () => {
    expect(isTimelineTraceEvent(makeEvent('error', 'something broke'))).toBe(true);
  });

  it('keeps run_cancelled events for Durable Stop Proof rendering', () => {
    expect(
      isTimelineTraceEvent(
        makeEvent('run_cancelled', 'Cancelled by user.', { terminated: true, namespace_reset: true }),
      ),
    ).toBe(true);
  });
});

describe('formatDurationMs & computeDurationMs', () => {
  it('formats durations as real elapsed durations (never wall-clock HH:MM:SS)', () => {
    expect(formatDurationMs(1400)).toBe('1.4s');
    expect(formatDurationMs(42_000)).toBe('42s');
    expect(formatDurationMs(125_000)).toBe('2m 5s');
    expect(formatDurationMs(120_000)).toBe('2m');
    expect(formatDurationMs(null, { running: true })).toBe('…');
    expect(formatDurationMs(null)).toBe('—');
  });

  it('computes durationMs from startedAt/completedAt timestamps and explicit metadata', () => {
    expect(computeDurationMs('2026-09-08T10:00:00.000Z', '2026-09-08T10:00:01.400Z')).toBe(1400);
    expect(computeDurationMs(undefined, undefined, { duration_seconds: 42 })).toBe(42_000);
    expect(computeDurationMs(undefined, undefined, { duration_ms: 850 })).toBe(850);
  });
});

describe('handleTraceUpdate', () => {
  it('creates a trace record without wall-clock HH:MM:SS duration', () => {
    const event = makeEvent(
      'tool_call_started',
      'Running Python code',
      { tool_name: 'execute_python', tool_call_id: 'call-1', step_id: 'step-1' },
      '2026-09-08T14:23:45.000Z',
    );
    const trace = handleTraceUpdate(event, 0);
    expect(trace.title).toContain('Python');
    expect(trace.status).toBe('in_progress');
    expect(trace.eventType).toBe('tool_call_started');
    expect(trace.startedAt).toBe('2026-09-08T14:23:45.000Z');
    expect(trace.toolCallId).toBe('call-1');
    expect(trace.stepId).toBe('step-1');
    expect(trace.duration).not.toMatch(/^\d{2}:\d{2}:\d{2}$/);
    expect(trace.duration).toBe('…');
  });

  it('marks error events as failed', () => {
    const event = makeEvent('error', 'Something went wrong');
    const trace = handleTraceUpdate(event, 0);
    expect(trace.status).toBe('failed');
  });

  it('marks completed events as completed and non-zero exit_code as failed', () => {
    const ok = handleTraceUpdate(makeEvent('execution_completed', 'done', { ok: true, exit_code: 0 }), 0);
    expect(ok.status).toBe('completed');

    const fail = handleTraceUpdate(makeEvent('execution_completed', 'boom', { ok: false, exit_code: 1 }), 1);
    expect(fail.status).toBe('failed');
  });

  it('extracts Durable Stop Proof receipt from run_cancelled events', () => {
    const trace = handleTraceUpdate(
      makeEvent(
        'run_cancelled',
        'Run cancelled by user.',
        { cancelled_by: 'user', accepted: true, terminated: true, namespace_reset: true },
        '2026-09-08T14:25:00.000Z',
        'run-stop-1',
      ),
      0,
    );
    expect(trace.stopProof).toEqual({
      runId: 'run-stop-1',
      cancelledBy: 'user',
      accepted: true,
      terminated: true,
      namespaceReset: true,
      summary: 'Run cancelled by user.',
      timestamp: '2026-09-08T14:25:00.000Z',
    });
  });
});

describe('appendTraceFromEvent & concurrency isolation', () => {
  it('computes real durationMs by pairing start and completion timestamps', () => {
    const t0 = '2026-09-08T10:00:00.000Z';
    const t1 = '2026-09-08T10:00:01.400Z';
    let traces = appendTraceFromEvent([], makeEvent('tool_call_started', 'step 1', { tool_call_id: 'call-1' }, t0));
    traces = appendTraceFromEvent(traces, makeEvent('execution_completed', 'step 1 done', { tool_call_id: 'call-1', ok: true }, t1));

    expect(traces).toHaveLength(2);
    expect(traces[1].status).toBe('completed');
    expect(traces[1].startedAt).toBe(t0);
    expect(traces[1].completedAt).toBe(t1);
    expect(traces[1].durationMs).toBe(1400);
    expect(traces[1].duration).toBe('1.4s');
  });

  it('isolates concurrent tool_call_id and step_id executions within the same runId', () => {
    const traces = reduceTraceEvents([
      {
        event: makeEvent('tool_call_started', 'python script', { tool_name: 'execute_python', tool_call_id: 'call-a', step_id: 'step-a' }, '2026-09-08T10:00:00.000Z', 'run-parallel'),
        createdAt: '2026-09-08T10:00:00.000Z',
      },
      {
        event: makeEvent('tool_call_started', 'r script', { tool_name: 'execute_r', tool_call_id: 'call-b', step_id: 'step-b' }, '2026-09-08T10:00:05.000Z', 'run-parallel'),
        createdAt: '2026-09-08T10:00:05.000Z',
      },
      {
        // call-b finishes FIRST after 10s
        event: makeEvent('tool_result', 'r done', { tool_call_id: 'call-b', step_id: 'step-b', ok: true }, '2026-09-08T10:00:15.000Z', 'run-parallel'),
        createdAt: '2026-09-08T10:00:15.000Z',
      },
      {
        // call-a finishes SECOND after 42s
        event: makeEvent('tool_result', 'py done', { tool_call_id: 'call-a', step_id: 'step-a', ok: true }, '2026-09-08T10:00:42.000Z', 'run-parallel'),
        createdAt: '2026-09-08T10:00:42.000Z',
      },
    ]);

    const resultB = traces.find((t) => t.eventType === 'tool_result' && t.toolCallId === 'call-b');
    const resultA = traces.find((t) => t.eventType === 'tool_result' && t.toolCallId === 'call-a');

    expect(resultB?.durationMs).toBe(10_000);
    expect(resultB?.duration).toBe('10s');
    expect(resultB?.stepId).toBe('step-b');

    expect(resultA?.durationMs).toBe(42_000);
    expect(resultA?.duration).toBe('42s');
    expect(resultA?.stepId).toBe('step-a');
  });
});
