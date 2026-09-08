export type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'failed';

export interface AgentEvent {
  type: string;
  session_id?: string;
  run_id?: string;
  content?: string | null;
  metadata?: Record<string, unknown> | null;
  timestamp?: string;
}

export type TodoWritePayload =
  | {
      mode: 'create';
      steps: Array<{ title: string; description?: string; status?: TaskStatus | string }>;
    }
  | {
      mode: 'update_step';
      step_num: number;
      status: TaskStatus | string;
      description?: string;
      error?: string;
    };

export interface PlanApprovalStep {
  id: string;
  description: string;
  status: TaskStatus;
  error?: string | null;
}

export type PlanApprovalState =
  | { status: 'idle' }
  | { status: 'pending'; approvalId: string; runId: string; planId?: string; summary: string; steps: PlanApprovalStep[]; createdAt?: string; expiresAt?: string }
  | { status: 'approved'; approvalId?: string; runId: string }
  | { status: 'rejected'; approvalId?: string; runId: string; reason?: string }
  | { status: 'expired'; approvalId?: string; runId: string; reason?: string }
  | { status: 'cancelled'; approvalId?: string; runId: string; reason?: string };

export interface TraceRecord {
  id: string;
  title: string;
  status: TaskStatus;
  duration: string;
  details: string;
  stepId?: string;
  createdAt?: string;
  runId?: string;
  eventType?: string;
  toolName?: string;
  rawContent?: string | null;
  metadata?: Record<string, unknown>;
  visibleInTimeline?: boolean;
  code?: string | null;
  stdout?: string | null;
  stderr?: string | null;
  language?: string;
  codeLineCount?: number;
  artifactNames?: string[];
}

export interface ArtifactRecord {
  id: string;
  filename: string;
  size: string;
  type: 'image' | 'notebook' | 'data';
  generatedAt: string;
  path?: string;
  mimeType?: string;
  sizeBytes?: number;
  previewKind?: string;
}

export function normalizeTaskStatus(status: string | undefined | null): TaskStatus {
  if (status === 'completed') return 'completed';
  if (status === 'in_progress' || status === 'running') return 'in_progress';
  if (status === 'failed' || status === 'error') return 'failed';
  return 'pending';
}

export function normalizeAgentEvent(value: unknown): AgentEvent {
  if (!value || typeof value !== 'object') return { type: 'trace', content: 'Unknown event payload.', metadata: { raw: String(value) } };
  const record = value as Record<string, unknown>;
  const metadata = record.metadata && typeof record.metadata === 'object' && !Array.isArray(record.metadata) ? (record.metadata as Record<string, unknown>) : null;
  return {
    type: typeof record.type === 'string' && record.type ? record.type : 'trace',
    session_id: typeof record.session_id === 'string' ? record.session_id : undefined,
    run_id: typeof record.run_id === 'string' ? record.run_id : undefined,
    content: typeof record.content === 'string' ? record.content : record.content === null ? null : undefined,
    metadata,
    timestamp: typeof record.timestamp === 'string' ? record.timestamp : undefined,
  };
}
