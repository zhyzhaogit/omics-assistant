import type { AgentEvent } from '../domain/agentEvents';

export interface AgentEventRouterActions {
  onAssistantDelta: (content: string, event: AgentEvent) => void;
  onFinalAnswer: (content: string, event: AgentEvent) => void;
  onArtifactCreated: (event: AgentEvent) => void;
  onPlanEvent: (event: AgentEvent) => void;
  onPlanApprovalPending: (event: AgentEvent) => void;
  onPlanApprovalExit: (event: AgentEvent) => void;
  onPlanApprovalDecision: (event: AgentEvent) => void;
  onTrace: (event: AgentEvent) => void;
}

export function routeAgentEvent(
  event: AgentEvent,
  actions: AgentEventRouterActions,
): void {
  switch (event.type) {
    case 'assistant_delta':
      actions.onAssistantDelta(event.content ?? '', event);
      return;
    case 'final_answer':
      actions.onFinalAnswer(event.content ?? '', event);
      actions.onTrace(event);
      return;
    case 'todo_write':
    case 'plan_created':
    case 'plan_step_started':
    case 'plan_step_completed':
    case 'plan_step_failed':
      actions.onPlanEvent(event);
      actions.onTrace(event);
      return;
    case 'enter_plan_mode':
      actions.onPlanApprovalPending(event);
      actions.onTrace(event);
      return;
    case 'exit_plan_mode':
      actions.onPlanApprovalExit(event);
      actions.onTrace(event);
      return;
    case 'plan_approved':
    case 'plan_rejected':
      actions.onPlanApprovalDecision(event);
      actions.onTrace(event);
      return;
    case 'artifact_created':
      actions.onArtifactCreated(event);
      actions.onTrace(event);
      return;
    case 'tool_call_started':
    case 'tool_call_log':
    case 'tool_call_delta':
    case 'tool_call_completed':
    case 'tool_result':
    case 'execution_started':
    case 'execution_stdout':
    case 'execution_stderr':
    case 'execution_completed':
    case 'retrieval_started':
    case 'retrieval_completed':
    case 'failure_converged':
    case 'done':
      if (event.type === 'done') actions.onPlanEvent(event);
      actions.onTrace(event);
      return;
    case 'error':
    case 'malformed_sse_json':
    default:
      actions.onTrace(event);
  }
}
