import { type AgentEvent, type TaskStatus, normalizeAgentEvent } from '../../domain/agentEvents';
import type { TraceRecord } from '../../domain/agentEvents';

function eventTitle(type: string): string {
  return type
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatTime(value: string | undefined): string {
  if (!value) return 'live';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function statusForEvent(type: string): TaskStatus {
  if (type === 'error' || type === 'failure_converged' || type.endsWith('_failed')) return 'failed';
  if (type.includes('completed') || type === 'done' || type === 'final_answer') return 'completed';
  return 'in_progress';
}

function metadataString(metadata: Record<string, unknown>, key: string): string | undefined {
  const value = metadata[key];
  return typeof value === 'string' && value.trim() ? value : undefined;
}

const TOOL_LANGUAGE_LABELS: Record<string, 'Python' | 'R' | 'Bash'> = {
  execute_python: 'Python',
  legacy_execute: 'Python',
  execute_r: 'R',
  execute_bash: 'Bash',
};

const TOOL_CALL_STARTED_TITLES: Record<string, string> = {
  execute_python: '调用 Python 执行代码',
  legacy_execute: '调用 Python 执行代码',
  execute_r: '调用 R 执行代码',
  execute_bash: '调用 Bash 执行代码',
};

function toolLanguage(toolName: string | undefined): 'Python' | 'R' | 'Bash' | undefined {
  if (toolName) return TOOL_LANGUAGE_LABELS[toolName];
  return undefined;
}

function displayLanguage(metadata: Record<string, unknown>): string {
  const inferred = toolLanguage(metadataString(metadata, 'tool_name'));
  if (inferred) return inferred;
  const language = metadataString(metadata, 'language')?.toLowerCase();
  if (language === 'python' || language === 'py') return 'Python';
  if (language === 'r' || language === 'rscript') return 'R';
  if (language === 'bash' || language === 'shell' || language === 'sh') return 'Bash';
  return 'Executor';
}

const ACTIONABLE_TIMELINE_EVENT_TYPES = new Set([
  'tool_call_started',
  'tool_call_log',
  'tool_call_delta',
  'tool_result',
  'execution_started',
  'execution_stdout',
  'execution_stderr',
  'execution_completed',
  'retrieval_started',
  'retrieval_completed',
  'artifact_created',
  'failure_converged',
  'error',
  'todo_write',
  'plan_created',
  'plan_step_started',
  'plan_step_completed',
  'plan_step_failed',
  'enter_plan_mode',
  'exit_plan_mode',
  'plan_approved',
  'plan_rejected',
]);

const NOISY_TRACE_CONTENT = [
  'Runtime request started',
  'Runtime request accepted',
  'Input files attached',
  'Biomni A1 is thinking',
  'No tool call was needed before the final answer',
];

export function isTimelineTraceEvent(event: AgentEvent): boolean {
  const normalized = normalizeAgentEvent(event);
  const metadata = normalized.metadata ?? {};
  const phase = metadataString(metadata, 'phase');
  if (normalized.type === 'done') return false;
  if (normalized.type === 'final_answer') return false;
  if (normalized.type === 'assistant_delta') return false;
  if (normalized.type === 'trace') {
    if (NOISY_TRACE_CONTENT.some((content) => normalized.content?.includes(content))) return false;
    if (Array.isArray(metadata.files)) return false;
    if (
      phase === 'runtime_started' ||
      phase === 'runtime_accepted' ||
      phase === 'request_started' ||
      phase === 'request_accepted' ||
      phase === 'runtime_session_recovered' ||
      phase === 'model_thinking' ||
      phase === 'no_tool_needed'
    ) {
      return false;
    }
    if (normalized.type === 'trace') return false;
  }
  return ACTIONABLE_TIMELINE_EVENT_TYPES.has(normalized.type);
}

export function titleForEvent(event: AgentEvent): string {
  const normalized = normalizeAgentEvent(event);
  const metadata = normalized.metadata ?? {};
  const toolName = metadataString(metadata, 'tool_name');
  const language = displayLanguage(metadata);
  if (normalized.type === 'tool_call_started') {
    if (toolName && TOOL_CALL_STARTED_TITLES[toolName]) return TOOL_CALL_STARTED_TITLES[toolName];
    if (toolName) return `调用 ${toolName} 工具`;
    return '调用工具';
  }
  if (normalized.type === 'tool_call_log') return `${language} 工具日志`;
  if (normalized.type === 'tool_call_delta') return `${language} 工具更新`;
  if (normalized.type === 'tool_result') {
    const languageName = toolLanguage(toolName);
    if (languageName) return `${languageName} 执行结果`;
    if (toolName) return `${toolName} 返回结果`;
    return '工具返回结果';
  }
  if (normalized.type === 'execution_started') return `${language} 执行开始`;
  if (normalized.type === 'execution_stdout') return `${language} 输出`;
  if (normalized.type === 'execution_stderr') return `${language} 错误输出`;
  if (normalized.type === 'execution_completed') return `${language} 执行完成`;
  if (normalized.type === 'retrieval_started') return '检索相关工具和资料';
  if (normalized.type === 'retrieval_completed') return '检索完成';
  if (normalized.type === 'artifact_created') return '生成结果文件';
  if (normalized.type === 'failure_converged') return '重复失败已收敛';
  if (normalized.type === 'error') return '执行出错';
  return normalized.content ?? eventTitle(normalized.type);
}

export function handleTraceUpdate(event: AgentEvent, index: number, createdAt?: string): TraceRecord {
  const normalized = normalizeAgentEvent(event);
  const metadata = normalized.metadata ?? {};
  const timestamp = createdAt ?? normalized.timestamp;
  const stepId = typeof metadata.step_id === 'string' ? metadata.step_id : undefined;
  const toolName = metadataString(metadata, 'tool_name');
  const detailPayload = {
    type: normalized.type,
    content: normalized.content ?? undefined,
    metadata,
    exit_code: metadata.exit_code,
  };
  return {
    id: `${normalized.type}-${normalized.run_id ?? 'run'}-${index}-${timestamp ?? 'live'}`,
    title: titleForEvent(normalized),
    status: statusForEvent(normalized.type),
    duration: formatTime(timestamp),
    stepId,
    createdAt: timestamp,
    runId: normalized.run_id,
    eventType: normalized.type,
    toolName,
    rawContent: normalized.content,
    metadata,
    visibleInTimeline: isTimelineTraceEvent(normalized),
    details: JSON.stringify(detailPayload, null, 2),
  };
}

export function appendTraceFromEvent(traces: TraceRecord[], event: AgentEvent): TraceRecord[] {
  return [...traces, handleTraceUpdate(event, traces.length)];
}
