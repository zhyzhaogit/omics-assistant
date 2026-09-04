import { describe, it, expect } from 'vitest';
import { handleTraceUpdate, isTimelineTraceEvent, appendTraceFromEvent } from './traceReducer';
import type { AgentEvent } from '../../domain/agentEvents';

function makeEvent(type: string, content?: string, metadata?: Record<string, unknown>): AgentEvent {
  return { type, content: content ?? null, metadata: metadata ?? null, session_id: 's1', run_id: 'r1' };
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
});

describe('handleTraceUpdate', () => {
  it('creates a trace record from an event', () => {
    const event = makeEvent('tool_call_started', 'Running Python code', { tool_name: 'execute_python' });
    const trace = handleTraceUpdate(event, 0);
    expect(trace.title).toContain('Python');
    expect(trace.status).toBe('in_progress');
    expect(trace.eventType).toBe('tool_call_started');
  });

  it('marks error events as failed', () => {
    const event = makeEvent('error', 'Something went wrong');
    const trace = handleTraceUpdate(event, 0);
    expect(trace.status).toBe('failed');
  });

  it('marks completed events as completed', () => {
    const event = makeEvent('execution_completed', 'done');
    const trace = handleTraceUpdate(event, 0);
    expect(trace.status).toBe('completed');
  });
});

describe('appendTraceFromEvent', () => {
  it('appends a new trace to existing traces', () => {
    const existing = [handleTraceUpdate(makeEvent('tool_call_started', 'step 1'), 0)];
    const result = appendTraceFromEvent(existing, makeEvent('execution_completed', 'step 1 done'));
    expect(result).toHaveLength(2);
    expect(result[1].status).toBe('completed');
  });
});
