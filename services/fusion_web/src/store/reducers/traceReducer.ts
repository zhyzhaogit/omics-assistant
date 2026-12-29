import {
  type AgentEvent,
  type StopProofReceipt,
  type TaskStatus,
  type TraceRecord,
  normalizeAgentEvent,
} from '../../domain/agentEvents';

function eventTitle(type: string): string {
  return type
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function metadataString(metadata: Record<string, unknown>, key: string): string | undefined {
  const value = metadata[key];
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function metadataNumber(metadata: Record<string, unknown>, key: string): number | undefined {
  const value = metadata[key];
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  return undefined;
}

export function formatDurationMs(durationMs: number | null | undefined, options: { running?: boolean } = {}): string {
  if (typeof durationMs === 'number' && Number.isFinite(durationMs) && durationMs >= 0) {
    if (durationMs < 10_000) {
      return `${(durationMs / 1000).toFixed(1)}s`;
    }
    const totalSeconds = Math.round(durationMs / 1000);
    if (totalSeconds < 60) {
      return `${totalSeconds}s`;
    }
    const minutes = Math.floor(totalSeconds / 60);
    const seconds = totalSeconds % 60;
    return seconds > 0 ? `${minutes}m ${seconds}s` : `${minutes}m`;
  }
  return options.running ? '…' : '—';
}

export function computeDurationMs(
  startedAt?: string,
  completedAt?: string,
  metadata?: Record<string, unknown>,
): number | null {
  if (metadata) {
    const explicitMs = metadataNumber(metadata, 'duration_ms');
    if (explicitMs !== undefined && explicitMs >= 0) return Math.round(explicitMs);
    const explicitSeconds = metadataNumber(metadata, 'duration_seconds');
    if (explicitSeconds !== undefined && explicitSeconds >= 0) return Math.round(explicitSeconds * 1000);
    const elapsedSeconds = metadataNumber(metadata, 'elapsed_seconds');
    if (elapsedSeconds !== undefined && elapsedSeconds >= 0) return Math.round(elapsedSeconds * 1000);
  }
  if (startedAt && completedAt) {
    const startMs = Date.parse(startedAt);
    const endMs = Date.parse(completedAt);
    if (!Number.isNaN(startMs) && !Number.isNaN(endMs) && endMs >= startMs) {
      return endMs - startMs;
    }
  }
  return null;
}

function statusForEvent(type: string, metadata: Record<string, unknown> = {}): TaskStatus {
  if (type === 'error' || type === 'failure_converged' || type.endsWith('_failed') || type === 'run_cancelled') {
    return 'failed';
  }
  if (type === 'execution_completed' || type === 'tool_result' || type === 'tool_call_completed') {
    if (
      metadata.ok === false ||
      (typeof metadata.exit_code === 'number' && metadata.exit_code !== 0) ||
      metadata.timed_out === true ||
      metadata.cancelled === true
    ) {
      return 'failed';
    }
    return 'completed';
  }
  if (type.includes('completed') || type === 'done' || type === 'final_answer' || type === 'artifact_created') {
    return 'completed';
  }
  return 'in_progress';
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

const START_EVENT_TYPES = new Set(['tool_call_started', 'execution_started', 'retrieval_started', 'plan_step_started']);

const COMPLETION_EVENT_TYPES = new Set([
  'tool_result',
  'tool_call_completed',
  'execution_completed',
  'retrieval_completed',
  'plan_step_completed',
  'plan_step_failed',
  'error',
  'failure_converged',
]);

const ACTIONABLE_TIMELINE_EVENT_TYPES = new Set([
  'tool_call_started',
  'tool_call_log',
  'tool_call_delta',
  'tool_call_completed',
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
  'run_cancelled',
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
  if (normalized.type === 'run_cancelled') {
    return extractStopProofFromAgentEvent(normalized) ? '运行已安全终止' : '运行取消，终止未确认';
  }
  if (normalized.type === 'error') return '执行出错';
  return normalized.content ?? eventTitle(normalized.type);
}

export function extractStopProofFromAgentEvent(event: AgentEvent, timestamp?: string): StopProofReceipt | undefined {
  const normalized = normalizeAgentEvent(event);
  const metadata = normalized.metadata ?? {};
  if (
    normalized.type !== 'run_cancelled' ||
    !normalized.run_id?.trim() ||
    (metadata.session_id !== undefined && metadata.session_id !== normalized.session_id) ||
    (metadata.run_id !== undefined && metadata.run_id !== normalized.run_id) ||
    metadata.accepted !== true ||
    metadata.terminated !== true ||
    typeof metadata.namespace_reset !== 'boolean'
  )
    return undefined;
  return {
    runId: normalized.run_id,
    cancelledBy: metadataString(metadata, 'cancelled_by') ?? 'user',
    accepted: true,
    terminated: true,
    namespaceReset: metadata.namespace_reset,
    summary: normalized.content ?? undefined,
    timestamp: timestamp ?? normalized.timestamp,
  };
}

export function handleTraceUpdate(event: AgentEvent, index: number, createdAt?: string): TraceRecord {
  const normalized = normalizeAgentEvent(event);
  const metadata = normalized.metadata ?? {};
  const timestamp = createdAt ?? normalized.timestamp;
  const stepId = typeof metadata.step_id === 'string' && metadata.step_id.trim() ? metadata.step_id.trim() : undefined;
  const toolCallId = metadataString(metadata, 'tool_call_id') ?? metadataString(metadata, 'call_id');
  const actionId = metadataString(metadata, 'action_id') ?? metadataString(metadata, 'execution_id');
  const toolName = metadataString(metadata, 'tool_name');
  const status = statusForEvent(normalized.type, metadata);
  const startedAt = START_EVENT_TYPES.has(normalized.type) ? timestamp : metadataString(metadata, 'started_at');
  const completedAt = COMPLETION_EVENT_TYPES.has(normalized.type)
    ? (metadataString(metadata, 'completed_at') ?? timestamp)
    : undefined;
  const durationMs = computeDurationMs(startedAt, completedAt, metadata);
  const duration = formatDurationMs(durationMs, { running: status === 'in_progress' });
  const stopProof = extractStopProofFromAgentEvent(normalized, timestamp);
  const rawStdout =
    normalized.type === 'execution_stdout'
      ? (normalized.content ?? undefined)
      : typeof metadata.stdout === 'string' && metadata.stdout.length > 0
        ? metadata.stdout
        : undefined;
  const rawStderr =
    normalized.type === 'execution_stderr'
      ? (normalized.content ?? undefined)
      : typeof metadata.stderr === 'string' && metadata.stderr.length > 0
        ? metadata.stderr
        : undefined;
  const detailPayload = {
    type: normalized.type,
    content: normalized.type === 'run_cancelled' ? stopProof?.summary : (normalized.content ?? undefined),
    metadata,
    exit_code: metadata.exit_code,
  };
  return {
    id: `${normalized.type}-${normalized.run_id ?? 'run'}-${index}-${timestamp ?? 'live'}`,
    title: titleForEvent(normalized),
    status,
    duration,
    durationMs,
    startedAt,
    completedAt,
    stepId,
    toolCallId,
    actionId,
    createdAt: timestamp,
    runId: normalized.run_id,
    eventType: normalized.type,
    toolName,
    rawContent: normalized.content,
    metadata,
    visibleInTimeline: isTimelineTraceEvent(normalized),
    details: JSON.stringify(detailPayload, null, 2),
    ...(rawStdout ? { stdout: rawStdout } : {}),
    ...(rawStderr ? { stderr: rawStderr } : {}),
    ...(stopProof ? { stopProof } : {}),
  };
}

function findMatchingStartTrace(traces: TraceRecord[], candidate: TraceRecord): TraceRecord | undefined {
  const sameRun = (entry: TraceRecord) => entry.runId === candidate.runId;

  if (candidate.toolCallId) {
    for (let i = traces.length - 1; i >= 0; i -= 1) {
      const entry = traces[i];
      if (START_EVENT_TYPES.has(entry.eventType ?? '') && sameRun(entry) && entry.toolCallId === candidate.toolCallId) {
        return entry;
      }
    }
  }

  if (candidate.actionId) {
    for (let i = traces.length - 1; i >= 0; i -= 1) {
      const entry = traces[i];
      if (START_EVENT_TYPES.has(entry.eventType ?? '') && sameRun(entry) && entry.actionId === candidate.actionId) {
        return entry;
      }
    }
  }

  if (candidate.stepId) {
    for (let i = traces.length - 1; i >= 0; i -= 1) {
      const entry = traces[i];
      if (
        START_EVENT_TYPES.has(entry.eventType ?? '') &&
        sameRun(entry) &&
        entry.stepId === candidate.stepId &&
        (!candidate.toolCallId || !entry.toolCallId || entry.toolCallId === candidate.toolCallId) &&
        (!candidate.actionId || !entry.actionId || entry.actionId === candidate.actionId)
      ) {
        return entry;
      }
    }
  }

  if (!candidate.toolCallId && !candidate.actionId && !candidate.stepId) {
    for (let i = traces.length - 1; i >= 0; i -= 1) {
      const entry = traces[i];
      if (START_EVENT_TYPES.has(entry.eventType ?? '') && sameRun(entry)) {
        return entry;
      }
    }
  }

  return undefined;
}

export function appendTraceFromEvent(traces: TraceRecord[], event: AgentEvent, createdAt?: string): TraceRecord[] {
  const next = handleTraceUpdate(event, traces.length, createdAt);
  if (COMPLETION_EVENT_TYPES.has(next.eventType ?? '')) {
    const startTrace = findMatchingStartTrace(traces, next);
    if (startTrace) {
      const startedAt = next.startedAt ?? startTrace.startedAt ?? startTrace.createdAt;
      const completedAt = next.completedAt ?? next.createdAt;
      const durationMs = next.durationMs ?? computeDurationMs(startedAt, completedAt, next.metadata);
      return [
        ...traces,
        {
          ...next,
          startedAt,
          completedAt,
          durationMs,
          duration: formatDurationMs(durationMs, { running: next.status === 'in_progress' }),
          stepId: next.stepId ?? startTrace.stepId,
          toolCallId: next.toolCallId ?? startTrace.toolCallId,
          actionId: next.actionId ?? startTrace.actionId,
          toolName: next.toolName ?? startTrace.toolName,
        },
      ];
    }
  }
  return [...traces, next];
}

export function reduceTraceEvents(events: Array<{ event: AgentEvent; createdAt?: string }>): TraceRecord[] {
  let traces: TraceRecord[] = [];
  for (const item of events) {
    traces = appendTraceFromEvent(traces, item.event, item.createdAt);
  }
  return traces;
}
