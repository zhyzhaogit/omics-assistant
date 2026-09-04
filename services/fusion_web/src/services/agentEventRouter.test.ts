import { describe, it, expect, vi } from 'vitest';
import { routeAgentEvent, type AgentEventRouterActions } from './agentEventRouter';
import type { AgentEvent } from '../domain/agentEvents';

function makeEvent(type: string, content?: string, metadata?: Record<string, unknown>): AgentEvent {
  return { type, content: content ?? null, metadata: metadata ?? null, session_id: 's1', run_id: 'r1' };
}

function mockActions(): AgentEventRouterActions {
  return {
    onAssistantDelta: vi.fn(),
    onFinalAnswer: vi.fn(),
    onArtifactCreated: vi.fn(),
    onPlanEvent: vi.fn(),
    onPlanApprovalPending: vi.fn(),
    onPlanApprovalExit: vi.fn(),
    onPlanApprovalDecision: vi.fn(),
    onTrace: vi.fn(),
  };
}

describe('routeAgentEvent', () => {
  it('routes assistant_delta to onAssistantDelta', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('assistant_delta', 'hello'), actions);
    expect(actions.onAssistantDelta).toHaveBeenCalledWith('hello', expect.anything());
  });

  it('routes final_answer to onFinalAnswer and onTrace', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('final_answer', 'result'), actions);
    expect(actions.onFinalAnswer).toHaveBeenCalledWith('result', expect.anything());
    expect(actions.onTrace).toHaveBeenCalled();
  });

  it('routes todo_write to onPlanEvent', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('todo_write'), actions);
    expect(actions.onPlanEvent).toHaveBeenCalled();
  });

  it('routes done to onPlanEvent', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('done'), actions);
    expect(actions.onPlanEvent).toHaveBeenCalled();
    expect(actions.onTrace).toHaveBeenCalled();
  });

  it('routes artifact_created to onArtifactCreated', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('artifact_created'), actions);
    expect(actions.onArtifactCreated).toHaveBeenCalled();
  });

  it('routes tool_call_started to onTrace only', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('tool_call_started'), actions);
    expect(actions.onTrace).toHaveBeenCalled();
    expect(actions.onAssistantDelta).not.toHaveBeenCalled();
    expect(actions.onFinalAnswer).not.toHaveBeenCalled();
  });

  it('routes error to onTrace only', () => {
    const actions = mockActions();
    routeAgentEvent(makeEvent('error', 'fail'), actions);
    expect(actions.onTrace).toHaveBeenCalled();
  });
});
