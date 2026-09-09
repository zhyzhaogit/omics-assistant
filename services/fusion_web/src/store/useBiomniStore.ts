import { create } from 'zustand';
import { getCurrentAuthUserId, localStorageKeyForUser } from '../auth/browserState';
import type { Locale } from '../i18n';
import {
  ApiStatusError,
  type ApiAgentEvent,
  type ApiCapabilities,
  type ApiEventRecord,
  type ApiFile,
  type ApiMessage,
  type ApiPlanApproval,
  type ApiPlanStep,
  type ApiProject,
  type ApiRun,
  type ApiTrace,
  type ArtifactPreview as ApiArtifactPreview,
  fusionClient,
  type SessionDetail,
  type SessionSummary,
} from '../api/fusionClient';
import { AuthExpiredError } from '../auth/authClient';
import {
  type AgentEvent,
  type ArtifactRecord,
  type GovernanceState,
  type ScientistSignoffState,
  type ScientificReportState,
  type PlanApprovalState,
  type PlanApprovalStep,
  type TaskStatus,
  type TraceRecord,
  normalizeTaskStatus,
} from '../domain/agentEvents';
import { routeAgentEvent } from '../services/agentEventRouter';
import { dedupeArtifactsByPath, handleArtifactCreated } from './reducers/artifactReducer';
import { handlePlanStepEvent, handleTodoWrite, type PlanStepState } from './reducers/planReducer';
import { appendTraceFromEvent, handleTraceUpdate } from './reducers/traceReducer';

export type { TaskStatus } from '../domain/agentEvents';

export interface ProjectSummary {
  id: string;
  title: string;
  description?: string;
}

const defaultProject: ProjectSummary = {
  id: 'biomni-general-biology',
  title: '通用生物研究',
  description: '通用生物医学分析空间',
};

export interface PlanStep extends PlanStepState {}

export interface Artifact extends ArtifactRecord {}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt?: string;
  isPending?: boolean;
  pendingLabel?: string;
}

export interface TraceEvent extends TraceRecord {}

export interface RunSummary {
  id: string;
  status: TaskStatus;
  startedAt?: string;
  errorSummary?: string | null;
}

export interface ArtifactPreviewState {
  kind: 'empty' | 'table' | 'image' | 'text' | 'markdown' | 'link' | 'json';
  name?: string;
  content?: string;
  contentUrl?: string;
  columns?: string[];
  rows?: string[][];
  truncated?: boolean;
}

interface BiomniState {
  activeSessionId: string;
  activeProjectId: string;
  locale: Locale;
  projectTasksExpanded: boolean;
  projects: ProjectSummary[];
  cloudFiles: Artifact[];
  pendingMessageFiles: string[];
  messages: ChatMessage[];
  traces: TraceEvent[];
  planSteps: PlanStep[];
  artifacts: Artifact[];
  sessions: SessionSummary[];
  runs: RunSummary[];
  capabilities: ApiCapabilities | null;
  composerDraft: string;
  composerHistory: string[];
  composerHistoryCursor: number | null;
  statusText: string;
  isLoading: boolean;
  isStreaming: boolean;
  errorMessage: string | null;
  replayUrl: string | null;
  artifactPreview: ArtifactPreviewState;
  planApproval: PlanApprovalState;
  focusedStepId: string | null;
  governance: GovernanceState | null;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
  toggleProjectTasksExpanded: () => void;
  switchProject: (projectId: string) => Promise<void>;
  createProject: () => Promise<void>;
  renameProject: (projectId: string, title: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<void>;
  setComposerDraft: (draft: string) => void;
  recallPreviousComposerHistory: () => void;
  recallNextComposerHistory: () => void;
  focusPlanStep: (stepId: string) => void;
  markRunning: (id: string) => void;
  hydrateFromApi: () => Promise<void>;
  startNewSession: () => void;
  switchSession: (sessionId: string) => Promise<void>;
  deleteSession: (sessionId: string) => Promise<void>;
  uploadCloudFiles: (files: File[]) => Promise<void>;
  submitMessage: (message: string) => Promise<void>;
  createReplayLink: () => Promise<void>;
  previewArtifact: (artifactId: string) => Promise<void>;
  previewArtifactByName: (filename: string) => Promise<boolean>;
  clearArtifactPreview: () => void;
  archivePlanStep: (stepId: string) => Promise<void>;
  approvePlan: () => Promise<void>;
  rejectPlan: (reason?: string) => Promise<void>;
  cancelRun: (runId: string) => Promise<void>;
  submitScientistSignoff: (payload: {
    signer_name: string;
    signer_role?: string;
    decision?: string;
    review_notes?: string;
  }) => Promise<{ status: string; signoff: ScientistSignoffState; report: ScientificReportState } | undefined>;
  hasSeenOnboarding: boolean;
  dismissOnboarding: () => void;
}

const demoSessionId = 'fusion-deseq2-demo';
const BIOMNI_ACTIVE_SESSION_KEY = 'activeSessionId';
const BIOMNI_ACTIVE_PROJECT_KEY = 'activeProjectId';
const BIOMNI_LOCALE_KEY = 'locale';
const BIOMNI_HAS_SEEN_ONBOARDING_KEY = 'biomni.has_seen_onboarding';
const DEFAULT_LOCALE: Locale = 'zh';

const deseq2Artifacts: Artifact[] = [
  {
    id: 'artifact-manhattan',
    filename: '01_GSE223679_virome_manhattan.png',
    size: '842 KB',
    type: 'image',
    generatedAt: '14:32:08',
  },
  {
    id: 'artifact-trace',
    filename: 'execution_trace.ipynb',
    size: '1.8 MB',
    type: 'notebook',
    generatedAt: '14:33:41',
  },
  {
    id: 'artifact-markers',
    filename: 'deseq2_significant_markers.csv',
    size: '116 KB',
    type: 'data',
    generatedAt: '14:34:12',
  },
];

const demoMessages: ChatMessage[] = [
  {
    id: 'msg-user-1',
    role: 'user',
    content: 'Run a reproducible bulkRNA-seq DESeq2 workflow and summarize host-microbiome differential expression signals.',
  },
  {
    id: 'msg-assistant-1',
    role: 'assistant',
    content:
      'I will preserve the raw data lineage, inspect the DESeq2 workflow assumptions, run the executor in a workspace boundary, and report statistically significant findings with notebook records.',
  },
];

const demoTraces: TraceEvent[] = [
  {
    id: 'trace-guide',
    title: 'Reading bulkRNA-seq DESeq2 workflow guide',
    status: 'completed',
    duration: '1.3s',
    stepId: 'plan-guide',
    details: '{\n  "tool": "retrieval",\n  "query": "bulkRNA-seq DESeq2 workflow guide",\n  "result": "best-practice normalization and design matrix notes loaded"\n}',
  },
  {
    id: 'trace-executor',
    title: 'Executing R notebook in workspace executor',
    status: 'in_progress',
    duration: '23.8s',
    stepId: 'plan-run',
    details: 'Rscript deseq2_pipeline.R --counts GSE223679_counts_matrix.tsv --metadata patient_metadata.csv\n[1] estimating size factors\n[2] fitting dispersion model',
  },
  {
    id: 'trace-artifact',
    title: 'Registering reproducible output artifacts',
    status: 'pending',
    duration: 'queued',
    stepId: 'plan-report',
    details: 'Awaiting executor completion before artifact metadata registration.',
  },
];

const demoPlanSteps: PlanStep[] = [
  { id: 'plan-qc', description: 'Validate count matrix, metadata pairing, and covariates', status: 'completed' },
  { id: 'plan-guide', description: 'Check DESeq2 best-practice workflow and assumptions', status: 'completed' },
  { id: 'plan-run', description: 'Run differential expression in isolated executor workspace', status: 'in_progress' },
  { id: 'plan-report', description: 'Generate notebook, figures, and clinical summary', status: 'pending' },
];

function isDemoSession(sessionId: string): boolean {
  return sessionId === demoSessionId;
}

function readInitialActiveSessionId(): string {
  const sessionId = readStoredActiveSessionId();
  return sessionId && !isDemoSession(sessionId) ? sessionId : '';
}

function userScopedStorageUserId(): string {
  return getCurrentAuthUserId();
}

function readStoredActiveSessionId(): string | null {
  try {
    if (typeof localStorage === 'undefined') return null;
    const stored = localStorage.getItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY, userScopedStorageUserId()));
    return stored && stored.trim() ? stored : null;
  } catch {
    return null;
  }
}


function readStoredLocale(): Locale {
  try {
    if (typeof localStorage === 'undefined') return DEFAULT_LOCALE;
    const stored = localStorage.getItem(localStorageKeyForUser(BIOMNI_LOCALE_KEY, userScopedStorageUserId()));
    return stored === 'en' || stored === 'zh' ? stored : DEFAULT_LOCALE;
  } catch {
    return DEFAULT_LOCALE;
  }
}

function persistLocale(locale: Locale): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(BIOMNI_LOCALE_KEY, userScopedStorageUserId()), locale);
  } catch {
    // localStorage may be blocked in hardened browsers; locale persistence is best-effort.
  }
}

function readStoredHasSeenOnboarding(): boolean {
  try {
    if (typeof localStorage === 'undefined') return false;
    return localStorage.getItem(localStorageKeyForUser(BIOMNI_HAS_SEEN_ONBOARDING_KEY, userScopedStorageUserId())) === 'true';
  } catch {
    return false;
  }
}

function persistHasSeenOnboarding(seen: boolean): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(BIOMNI_HAS_SEEN_ONBOARDING_KEY, userScopedStorageUserId()), seen ? 'true' : 'false');
  } catch {
    // localStorage may be blocked in hardened browsers; onboarding persistence is best-effort.
  }
}

function readStoredActiveProjectId(): string | null {
  try {
    if (typeof localStorage === 'undefined') return null;
    const stored = localStorage.getItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY, userScopedStorageUserId()));
    return stored && stored.trim() ? stored : null;
  } catch {
    return null;
  }
}

function persistActiveSessionId(sessionId: string): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY, userScopedStorageUserId()), sessionId);
  } catch {
    // localStorage may be blocked in hardened browsers; session persistence is best-effort.
  }
}

function persistActiveProjectId(projectId: string): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY, userScopedStorageUserId()), projectId);
  } catch {
    // localStorage may be blocked in hardened browsers; project persistence is best-effort.
  }
}

function clearActiveSessionId(): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(localStorageKeyForUser(BIOMNI_ACTIVE_SESSION_KEY, userScopedStorageUserId()));
  } catch {
    // localStorage may be blocked in hardened browsers; session persistence is best-effort.
  }
}

function clearActiveProjectId(): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(localStorageKeyForUser(BIOMNI_ACTIVE_PROJECT_KEY, userScopedStorageUserId()));
  } catch {
    // localStorage may be blocked in hardened browsers; project persistence is best-effort.
  }
}

function asTaskStatus(status: string | undefined): TaskStatus {
  return normalizeTaskStatus(status);
}

function formatBytes(sizeBytes: number | undefined): string {
  const bytes = Number.isFinite(sizeBytes) ? Number(sizeBytes) : 0;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function formatTime(value: string | undefined): string {
  if (!value) return 'live';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function artifactType(file: Pick<ApiFile, 'path' | 'mime_type' | 'preview_kind'>): Artifact['type'] {
  const path = String(file.path ?? '').toLowerCase();
  const mimeType = String(file.mime_type ?? '').toLowerCase();
  const previewKind = String(file.preview_kind ?? '').toLowerCase();
  if (mimeType.startsWith('image/') || previewKind === 'image') return 'image';
  if (path.endsWith('.ipynb') || previewKind === 'notebook') return 'notebook';
  return 'data';
}

function mapFileToArtifact(file: ApiFile): Artifact {
  return {
    id: file.id,
    filename: file.name,
    size: formatBytes(file.size_bytes),
    type: artifactType(file),
    generatedAt: formatTime(file.created_at),
    path: file.path,
    mimeType: file.mime_type,
    sizeBytes: file.size_bytes,
    previewKind: file.preview_kind,
    sha256: file.sha256 ?? undefined,
  };
}


function asApprovalStep(value: unknown, index: number): PlanApprovalStep {
  const record = value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  const id = typeof record.id === 'string' && record.id ? record.id : `approval-step-${index + 1}`;
  const description = String(record.title ?? record.description ?? id);
  return {
    id,
    description,
    status: asTaskStatus(typeof record.status === 'string' ? record.status : undefined),
    error: typeof record.error === 'string' ? record.error : null,
  };
}

function planApprovalFromApi(approval: ApiPlanApproval | null | undefined): PlanApprovalState {
  if (!approval || approval.status === 'idle') return { status: 'idle' };
  const runId = String(approval.run_id ?? '');
  const approvalId = typeof approval.approval_id === 'string' ? approval.approval_id : undefined;
  if (approval.status === 'pending') {
    if (!approvalId || !runId) return { status: 'idle' };
    return {
      status: 'pending',
      approvalId,
      runId,
      planId: typeof approval.plan_id === 'string' ? approval.plan_id : undefined,
      summary: approval.summary || 'Review the proposed plan before continuing.',
      steps: Array.isArray(approval.steps) ? approval.steps.map(asApprovalStep) : [],
      createdAt: approval.created_at,
    };
  }
  if (approval.status === 'approved') return { status: 'approved', approvalId, runId };
  if (approval.status === 'rejected') return { status: 'rejected', approvalId, runId, reason: approval.reason ?? undefined };
  return { status: 'idle' };
}

function planApprovalFromEvent(agentEvent: AgentEvent, fallbackSteps: PlanStep[]): PlanApprovalState {
  const approvalId = String(agentEvent.metadata?.approval_id ?? agentEvent.run_id ?? Date.now());
  const runId = String(agentEvent.run_id ?? '');
  const metadataSteps = Array.isArray(agentEvent.metadata?.steps) ? agentEvent.metadata.steps.map(asApprovalStep) : fallbackSteps;
  return {
    status: 'pending',
    approvalId,
    runId,
    planId: typeof agentEvent.metadata?.plan_id === 'string' ? agentEvent.metadata.plan_id : undefined,
    summary: agentEvent.content ?? 'Review the proposed plan before continuing.',
    steps: metadataSteps,
    createdAt: agentEvent.timestamp,
  };
}

function planApprovalFromDecisionEvent(agentEvent: AgentEvent, previous: PlanApprovalState): PlanApprovalState {
  if (agentEvent.type === 'plan_approved') {
    return {
      status: 'approved',
      approvalId: typeof agentEvent.metadata?.approval_id === 'string' ? agentEvent.metadata.approval_id : previous.status !== 'idle' ? previous.approvalId : undefined,
      runId: String(agentEvent.run_id ?? (previous.status !== 'idle' ? previous.runId : '')),
    };
  }
  if (agentEvent.type === 'plan_rejected') {
    return {
      status: 'rejected',
      approvalId: typeof agentEvent.metadata?.approval_id === 'string' ? agentEvent.metadata.approval_id : previous.status !== 'idle' ? previous.approvalId : undefined,
      runId: String(agentEvent.run_id ?? (previous.status !== 'idle' ? previous.runId : '')),
      reason: typeof agentEvent.metadata?.reason === 'string' ? agentEvent.metadata.reason : undefined,
    };
  }
  return previous;
}

function mapPlanStep(step: ApiPlanStep): PlanStep {
  return {
    id: step.id,
    description: step.title ?? step.id,
    status: asTaskStatus(step.status),
    error: step.error ?? null,
  };
}

function mapRun(run: ApiRun): RunSummary {
  return {
    id: run.id,
    status: asTaskStatus(run.status),
    startedAt: run.started_at,
    errorSummary: run.error_summary,
  };
}

function eventTitle(type: string): string {
  return type
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function traceFromEvent(event: ApiAgentEvent, index: number, createdAt?: string): TraceEvent {
  return handleTraceUpdate(event, index, createdAt);
}

function mapTrace(trace: ApiTrace, index: number): TraceEvent {
  const payload = trace.payload ?? { type: trace.type };
  return traceFromEvent({ ...payload, type: payload.type ?? trace.type }, index, trace.created_at);
}

function mapEventRecordToTrace(event: ApiEventRecord, index: number): TraceEvent {
  const payload = event.payload ?? { type: event.type, metadata: event.metadata };
  return traceFromEvent({ ...payload, type: payload.type ?? event.type, run_id: payload.run_id ?? event.run_id }, index, event.created_at);
}

function mapMessage(message: ApiMessage, index: number): ChatMessage | null {
  if (!message || typeof message.content !== 'string') return null;
  const role = message.role === 'assistant' ? 'assistant' : 'user';
  return {
    id: `${role}-${message.created_at ?? index}`,
    role,
    content: message.content,
    createdAt: message.created_at,
  };
}

function mapProject(project: ApiProject): ProjectSummary {
  return {
    id: project.id,
    title: project.title,
    description: project.description ?? undefined,
  };
}

function eventRecordTime(event: ApiEventRecord): number {
  if (!event.created_at) return Number.MAX_SAFE_INTEGER;
  const parsed = Date.parse(event.created_at);
  return Number.isNaN(parsed) ? Number.MAX_SAFE_INTEGER : parsed;
}

function sortEventRecords(events: ApiEventRecord[]): ApiEventRecord[] {
  return [...events].sort((left, right) => {
    const timeDelta = eventRecordTime(left) - eventRecordTime(right);
    if (timeDelta !== 0) return timeDelta;
    if (left.run_id !== right.run_id) return left.run_id.localeCompare(right.run_id);
    return left.sequence - right.sequence;
  });
}

async function listAllRunEvents(sessionId: string, runs: ApiRun[]): Promise<ApiEventRecord[]> {
  if (runs.length === 0) {
    const page = await fusionClient.listEvents(sessionId, undefined, undefined, 1000);
    return sortEventRecords(page.events ?? []);
  }
  const perRunEvents = await Promise.all(
    runs.map(async (run) => {
      const events: ApiEventRecord[] = [];
      let afterSequence = 0;
      let page = await fusionClient.listEvents(sessionId, run.id, afterSequence, 1000);
      events.push(...(page.events ?? []));
      while (page.pagination?.has_more) {
        const nextAfterSequence = page.pagination.next_after_sequence;
        if (typeof nextAfterSequence !== 'number' || nextAfterSequence <= afterSequence) break;
        afterSequence = nextAfterSequence;
        page = await fusionClient.listEvents(sessionId, run.id, afterSequence, 1000);
        events.push(...(page.events ?? []));
      }
      return events;
    }),
  );
  return sortEventRecords(perRunEvents.flat());
}

function previewToText(preview: unknown): string {
  if (!preview || typeof preview !== 'object') return 'Preview unavailable.';
  const record = preview as Record<string, unknown>;
  if (typeof record.content === 'string') return record.content;
  if (Array.isArray(record.columns) && Array.isArray(record.rows)) {
    const columns = record.columns.map((column) => String(column));
    const rows = record.rows
      .slice(0, 12)
      .map((row) => (Array.isArray(row) ? row.map((cell) => String(cell)).join(',') : String(row)));
    return [columns.join(','), ...rows].join('\n');
  }
  if (Array.isArray(record.rows)) return JSON.stringify(record.rows.slice(0, 12), null, 2);
  if (typeof record.url === 'string') return record.url;
  return JSON.stringify(record, null, 2);
}

function previewToState(preview: ApiArtifactPreview): ArtifactPreviewState {
  const record = preview as Record<string, unknown>;
  const name = typeof record.name === 'string' ? record.name : undefined;
  const truncated = record.truncated === true;
  if (record.kind === 'image' && typeof record.content_url === 'string') {
    return { kind: 'image', name, contentUrl: record.content_url, truncated };
  }
  if (record.kind === 'table' && Array.isArray(record.columns) && Array.isArray(record.rows)) {
    const columns = record.columns.map((column) => String(column));
    const rows = record.rows
      .slice(0, 50)
      .map((row) => (Array.isArray(row) ? row.map((cell) => String(cell)) : [String(row)]));
    return { kind: 'table', name, columns, rows, content: previewToText(preview), truncated };
  }
  if (record.kind === 'markdown' && typeof record.content === 'string') {
    return { kind: 'markdown', name, content: record.content, truncated };
  }
  if (typeof record.content === 'string') {
    return { kind: 'text', name, content: record.content, truncated };
  }
  if (typeof record.content_url === 'string' || typeof record.url === 'string') {
    return { kind: 'link', name, contentUrl: String(record.content_url ?? record.url), truncated };
  }
  return { kind: 'json', name, content: JSON.stringify(preview, null, 2), truncated };
}

function appendTrace(state: BiomniState, event: ApiAgentEvent): TraceEvent[] {
  return appendTraceFromEvent(state.traces, event);
}

async function refreshSessionProjection(sessionId: string) {
  const projection = await fusionClient.getProjection(sessionId);
  const projectedRuns = projection.runs ?? [];
  const runs = projection.active_run && !projectedRuns.some((run) => run.id === projection.active_run?.id)
    ? [projection.active_run, ...projectedRuns]
    : projectedRuns;
  const [events, planApproval] = await Promise.all([
    listAllRunEvents(sessionId, runs),
    projection.plan_approval !== undefined
      ? Promise.resolve(projection.plan_approval)
      : fusionClient.getPlanApproval(sessionId),
  ]);
  const session = { ...projection.session, messages: projection.messages ?? projection.session.messages };
  const traces = events.map(mapEventRecordToTrace);
  const files = projection.files ?? [];
  const artifacts = projection.artifacts ?? [];
  const planSteps = projection.plan?.steps ?? [];
  const governance = projection.governance ?? null;
  return { session, traces, files, artifacts, planSteps, runs, planApproval, governance };
}

function previewErrorMessage(error: unknown): string {
  if (error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError')) {
    return 'Preview requires login.';
  }
  if (error instanceof ApiStatusError) {
    if (error.status === 401) return 'Preview requires login.';
    if (error.status === 404) {
      return error.detail.includes('Artifact file not found') ? 'Artifact file missing.' : 'Artifact not found.';
    }
    if (error.status === 429) return `Preview rate limited.${error.retryAfter ? ` Retry after ${error.retryAfter}s.` : ''}`;
  }
  return 'Preview unavailable.';
}

let inFlightHydration: Promise<void> | null = null;

export const useBiomniStore = create<BiomniState>((set, get) => ({
  activeSessionId: readInitialActiveSessionId(),
  activeProjectId: readStoredActiveProjectId() ?? defaultProject.id,
  hasSeenOnboarding: readStoredHasSeenOnboarding(),
  locale: readStoredLocale(),
  projectTasksExpanded: false,
  projects: [],
  cloudFiles: [],
  pendingMessageFiles: [],
  messages: [],
  traces: [],
  planSteps: [],
  artifacts: [],
  sessions: [],
  runs: [],
  capabilities: null,
  composerDraft: '',
  composerHistory: [],
  composerHistoryCursor: null,
  statusText: 'Ready',
  isLoading: false,
  isStreaming: false,
  errorMessage: null,
  replayUrl: null,
  artifactPreview: { kind: 'empty' },
  planApproval: { status: 'idle' },
  focusedStepId: null,
  governance: null,
  dismissOnboarding: () => {
    persistHasSeenOnboarding(true);
    set({ hasSeenOnboarding: true });
  },
  setLocale: (locale) => {
    persistLocale(locale);
    set({ locale });
  },
  toggleLocale: () => set((state) => {
    const locale: Locale = state.locale === 'zh' ? 'en' : 'zh';
    persistLocale(locale);
    return { locale };
  }),
  toggleProjectTasksExpanded: () => set((state) => ({ projectTasksExpanded: !state.projectTasksExpanded })),
  switchProject: async (projectId) => {
    set({ isLoading: true, statusText: 'Loading project tasks', errorMessage: null });
    try {
      const sessions = await fusionClient.listProjectTasks(projectId);
      persistActiveProjectId(projectId);
      set({
        activeProjectId: projectId,
        sessions,
        isLoading: false,
        statusText: 'Ready',
      });
    } catch (error) {
      set({ isLoading: false, statusText: 'Project needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  createProject: async () => {
    set({ isLoading: true, statusText: 'Creating project', errorMessage: null });
    try {
      const project = mapProject(await fusionClient.createProject(get().locale === 'zh' ? '新建 Biomni 项目' : 'New Biomni Project'));
      const sessions = await fusionClient.listProjectTasks(project.id);
      persistActiveProjectId(project.id);
      set((state) => ({
        projects: [...state.projects, project],
        activeProjectId: project.id,
        sessions,
        isLoading: false,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ isLoading: false, statusText: 'Project create needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  renameProject: async (projectId, title) => {
    const nextTitle = title.trim();
    if (!nextTitle) return;
    const previousProjects = get().projects;
    set((state) => ({
      projects: state.projects.map((project) => (project.id === projectId ? { ...project, title: nextTitle } : project)),
      statusText: 'Renaming project',
      errorMessage: null,
    }));
    try {
      const project = mapProject(await fusionClient.updateProject(projectId, nextTitle));
      set((state) => ({
        projects: state.projects.map((candidate) => (candidate.id === projectId ? project : candidate)),
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ projects: previousProjects, statusText: 'Project rename needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  deleteProject: async (projectId) => {
    const previousProjects = get().projects;
    const previousSessions = get().sessions;
    const previousActiveProjectId = get().activeProjectId;
    const remainingProjects = previousProjects.filter((project) => project.id !== projectId);
    const nextProjectId = remainingProjects[0]?.id ?? defaultProject.id;
    persistActiveProjectId(nextProjectId);
    set({ projects: remainingProjects, activeProjectId: nextProjectId, sessions: [], statusText: 'Archiving project', errorMessage: null });
    try {
      await fusionClient.deleteProject(projectId);
      const sessions = await fusionClient.listProjectTasks(nextProjectId).catch(() => []);
      set({ sessions, statusText: 'Ready' });
    } catch (error) {
      set({
        projects: previousProjects,
        sessions: previousSessions,
        activeProjectId: previousActiveProjectId,
        statusText: 'Project archive needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
      persistActiveProjectId(previousActiveProjectId);
    }
  },
  setComposerDraft: (composerDraft) => set({ composerDraft, composerHistoryCursor: null }),
  recallPreviousComposerHistory: () =>
    set((state) => {
      if (state.composerHistory.length === 0) return {};
      const nextCursor =
        state.composerHistoryCursor === null ? state.composerHistory.length - 1 : Math.max(0, state.composerHistoryCursor - 1);
      return { composerDraft: state.composerHistory[nextCursor], composerHistoryCursor: nextCursor };
    }),
  recallNextComposerHistory: () =>
    set((state) => {
      if (state.composerHistoryCursor === null) return {};
      if (state.composerHistoryCursor >= state.composerHistory.length - 1) {
        return { composerDraft: '', composerHistoryCursor: null };
      }
      const nextCursor = state.composerHistoryCursor + 1;
      return { composerDraft: state.composerHistory[nextCursor], composerHistoryCursor: nextCursor };
    }),
  focusPlanStep: (focusedStepId) => set({ focusedStepId }),
  markRunning: (id) =>
    set((state) => ({
      planSteps: handlePlanStepEvent(state.planSteps, { type: 'plan_step_started', metadata: { step_id: id } }),
    })),
  hydrateFromApi: async () => {
    if (inFlightHydration) return inFlightHydration;
    inFlightHydration = (async () => {
      set({ isLoading: true, statusText: 'Loading sessions', errorMessage: null });
      try {
        const storedActiveId = readStoredActiveSessionId();
        const storedActiveProjectId = readStoredActiveProjectId();

        const prefetchSessionPromise = (storedActiveId && !isDemoSession(storedActiveId))
          ? refreshSessionProjection(storedActiveId).catch(() => null)
          : null;

        const [projectsPayload, capabilities] = await Promise.all([
          fusionClient.listProjects(),
          fusionClient.getCapabilities().catch(() => null),
        ]);
        const projects = projectsPayload.map(mapProject);
        const preferredProjectId = storedActiveProjectId ?? get().activeProjectId;
        const activeProjectId = projects.find((project) => project.id === preferredProjectId)?.id ?? projects[0]?.id ?? defaultProject.id;
        const sessions = projects.length > 0
          ? await fusionClient.listProjectTasks(activeProjectId).catch(() => fusionClient.listSessions())
          : await fusionClient.listSessions();
        persistActiveProjectId(activeProjectId);

        if (sessions.length > 0) {
          persistHasSeenOnboarding(true);
        }

        const activeId = storedActiveId ?? get().activeSessionId;
        const target = sessions.find((session) => session.id === activeId)?.id ?? sessions[0]?.id;
        if (target) {
          if (target === storedActiveId && prefetchSessionPromise) {
            const prefetched = await prefetchSessionPromise;
            if (prefetched) {
              const { session, traces, files, artifacts, planSteps, runs, planApproval, governance } = prefetched;
              const targetProjectId = session.project_id ?? activeProjectId;
              persistActiveProjectId(targetProjectId);
              persistActiveSessionId(session.id);
              set({
                projects,
                activeProjectId: activeProjectId,
                sessions,
                capabilities,
                hasSeenOnboarding: true,
                activeSessionId: session.id,
                messages: (session.messages ?? []).map(mapMessage).filter((message): message is ChatMessage => message !== null),
                traces,
                cloudFiles: files.map(mapFileToArtifact),
                pendingMessageFiles: [],
                artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
                planSteps: planSteps.map(mapPlanStep),
                runs: runs.map(mapRun),
                isLoading: false,
                statusText: 'Ready',
                replayUrl: null,
                artifactPreview: { kind: 'empty' },
                focusedStepId: null,
                planApproval: planApprovalFromApi(planApproval),
                governance: governance ?? null,
              });
              return;
            }
          }
          set({ projects, activeProjectId: activeProjectId, sessions, capabilities });
          await get().switchSession(target);
        } else {
          clearActiveSessionId();
          set({
            projects,
            activeProjectId: activeProjectId,
            sessions,
            capabilities,
            activeSessionId: '',
            messages: [],
            traces: [],
            cloudFiles: [],
            pendingMessageFiles: [],
            artifacts: [],
            planSteps: [],
            runs: [],
            isLoading: false,
            statusText: 'Ready',
            replayUrl: null,
            artifactPreview: { kind: 'empty' },
            focusedStepId: null,
            planApproval: { status: 'idle' },
            governance: null,
          });
        }
      } catch (error) {
        set({ isLoading: false, statusText: 'Offline demo', errorMessage: error instanceof Error ? error.message : String(error) });
      }
    })().finally(() => {
      inFlightHydration = null;
    });
    return inFlightHydration;
  },
  startNewSession: () => {
    clearActiveSessionId();
    set({
      activeSessionId: '',
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      pendingMessageFiles: [],
      runs: [],
      composerDraft: '',
      composerHistoryCursor: null,
      statusText: 'Ready',
      errorMessage: null,
      replayUrl: null,
      artifactPreview: { kind: 'empty' },
      focusedStepId: null,
      planApproval: { status: 'idle' },
    });
  },
  switchSession: async (sessionId) => {
    if (isDemoSession(sessionId)) {
      set({
        activeSessionId: demoSessionId,
        messages: demoMessages,
        traces: demoTraces,
        cloudFiles: [
          { id: 'cloud-counts', filename: 'GSE223679_counts_matrix.tsv', size: '2.4 GB', type: 'data', generatedAt: '09:10:04' },
          { id: 'cloud-metadata', filename: 'patient_metadata.csv', size: '4.1 MB', type: 'data', generatedAt: '09:12:51' },
        ],
        pendingMessageFiles: [],
        artifacts: deseq2Artifacts,
        planSteps: demoPlanSteps,
        runs: [],
        isLoading: false,
        statusText: 'Ready',
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: { status: 'idle' },
      });
      return;
    }
    set({ isLoading: true, statusText: 'Loading session', errorMessage: null });
    try {
      const { session, traces, files, artifacts, planSteps, runs, planApproval, governance } = await refreshSessionProjection(sessionId);
      const activeProjectId = session.project_id ?? get().activeProjectId;
      persistActiveProjectId(activeProjectId);
      set({
        activeSessionId: session.id,
        activeProjectId,
        messages: (session.messages ?? []).map(mapMessage).filter((message): message is ChatMessage => message !== null),
        traces,
        cloudFiles: files.map(mapFileToArtifact),
        pendingMessageFiles: [],
        artifacts: dedupeArtifactsByPath(artifacts.map(mapFileToArtifact)),
        planSteps: planSteps.map(mapPlanStep),
        runs: runs.map(mapRun),
        isLoading: false,
        statusText: 'Ready',
        replayUrl: null,
        artifactPreview: { kind: 'empty' },
        focusedStepId: null,
        planApproval: planApprovalFromApi(planApproval),
        governance: governance ?? null,
      });
      persistActiveSessionId(session.id);
    } catch (error) {
      set({ isLoading: false, statusText: 'Session needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  deleteSession: async (sessionId) => {
    if (isDemoSession(sessionId)) {
      get().startNewSession();
      return;
    }
    const previous = get();
    set({ sessions: previous.sessions.filter((session) => session.id !== sessionId), statusText: 'Deleting session' });
    try {
      await fusionClient.deleteSession(sessionId);
      if (previous.activeSessionId === sessionId) get().startNewSession();
      set({ statusText: 'Ready' });
    } catch (error) {
      set({ sessions: previous.sessions, statusText: 'Delete needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  uploadCloudFiles: async (files) => {
    if (files.length === 0) return;
    set({ isLoading: true, statusText: 'Uploading files', errorMessage: null });
    try {
      let sessionId = get().activeSessionId;
      if (!sessionId || isDemoSession(sessionId)) {
        const session = await fusionClient.createSession(get().activeProjectId);
        sessionId = session.id;
        persistActiveSessionId(session.id);
        if (session.project_id) persistActiveProjectId(session.project_id);
        set({ activeSessionId: session.id, messages: [], traces: [], planSteps: [], artifacts: [], cloudFiles: [], pendingMessageFiles: [] });
      }
      const uploaded: Artifact[] = [];
      for (const file of files) {
        uploaded.push(mapFileToArtifact(await fusionClient.uploadFile(sessionId, file)));
      }
      const uploadedPaths = uploaded.map((file) => file.path ?? file.filename);
      const sessions = await fusionClient.listSessions().catch(() => get().sessions);
      set((state) => ({
        cloudFiles: [...state.cloudFiles, ...uploaded],
        pendingMessageFiles: [...state.pendingMessageFiles, ...uploadedPaths],
        sessions,
        isLoading: false,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ isLoading: false, statusText: 'Upload needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  submitMessage: async (message) => {
    const trimmed = message.trim();
    if (!trimmed || get().isStreaming) return;
    const messageFiles = get().pendingMessageFiles;
    const now = Date.now();
    const userMessage: ChatMessage = { id: `local-user-${now}`, role: 'user', content: trimmed, createdAt: new Date(now).toISOString() };
    const streamingPlaceholder: ChatMessage = {
      id: 'streaming-assistant',
      role: 'assistant',
      content: '',
      createdAt: new Date(now + 1).toISOString(),
      isPending: true,
      pendingLabel: '正在生成回答…',
    };
    persistHasSeenOnboarding(true);
    set((state) => ({
      hasSeenOnboarding: true,
      composerDraft: '',
      composerHistory: state.composerHistory[state.composerHistory.length - 1] === trimmed ? state.composerHistory : [...state.composerHistory, trimmed].slice(-50),
      composerHistoryCursor: null,
      pendingMessageFiles: [],
      messages: [...state.messages, userMessage, streamingPlaceholder],
      traces: isDemoSession(state.activeSessionId) ? [] : state.traces,
      isStreaming: true,
      statusText: 'Streaming',
      errorMessage: null,
    }));
    try {
      let sessionId = get().activeSessionId;
      if (!sessionId || isDemoSession(sessionId)) {
        const session = await fusionClient.createSession(get().activeProjectId);
        sessionId = session.id;
        persistActiveSessionId(session.id);
        if (session.project_id) persistActiveProjectId(session.project_id);
        set({ activeSessionId: session.id, activeProjectId: session.project_id ?? get().activeProjectId, sessions: [session, ...get().sessions], planSteps: [], artifacts: [], cloudFiles: [], runs: [], planApproval: { status: 'idle' } });
      }
      let assistantContent = '';
      await fusionClient.streamMessage(
        sessionId,
        trimmed,
        messageFiles,
        (event) => {
          routeAgentEvent(event as AgentEvent, {
            onAssistantDelta: (content, event) => {
              const streamingAssistantCreatedAt = event.timestamp ?? new Date().toISOString();
              assistantContent += content;
              set((state) => {
                const messages = [...state.messages];
                const last = messages[messages.length - 1];
                if (last?.id === 'streaming-assistant') {
                  messages[messages.length - 1] = { ...last, content: assistantContent, createdAt: last.createdAt ?? streamingAssistantCreatedAt, isPending: false, pendingLabel: undefined };
                } else {
                  messages.push({ id: 'streaming-assistant', role: 'assistant', content: assistantContent, createdAt: streamingAssistantCreatedAt, isPending: false });
                }
                return { messages };
              });
            },
            onFinalAnswer: (content, event) => {
              if (!content) return;
              assistantContent = content;
              set((state) => ({
                messages: [
                  ...state.messages.filter((candidate) => candidate.id !== 'streaming-assistant'),
                  { id: `assistant-${Date.now()}`, role: 'assistant', content, createdAt: event.timestamp ?? new Date().toISOString() },
                ],
                isStreaming: false,
                statusText: 'Ready',
              }));
            },
            onArtifactCreated: (agentEvent) => set((state) => ({ artifacts: handleArtifactCreated(state.artifacts, agentEvent) })),
            onPlanEvent: (agentEvent) => set((state) => ({ planSteps: handlePlanStepEvent(state.planSteps, agentEvent) })),
            onPlanApprovalPending: (agentEvent) => set((state) => ({ planApproval: planApprovalFromEvent(agentEvent, state.planSteps) })),
            onPlanApprovalExit: () => set({ planApproval: { status: 'idle' } }),
            onPlanApprovalDecision: (agentEvent) => set((state) => ({ planApproval: planApprovalFromDecisionEvent(agentEvent, state.planApproval) })),
            onTrace: (agentEvent) => set((state) => ({ traces: appendTrace(state, agentEvent) })),
          });
        },
      );
      const [sessions, runs, artifacts, planSteps, projection] = await Promise.all([
        fusionClient.listSessions().catch(() => get().sessions),
        fusionClient.listRuns(sessionId).catch(() => []),
        fusionClient.listArtifacts(sessionId).catch(() => []),
        fusionClient.listPlan(sessionId).catch(() => []),
        fusionClient.getProjection(sessionId).catch(() => null),
      ]);
      const liveArtifacts = get().artifacts;
      const livePlanSteps = get().planSteps;
      const projectedArtifacts = dedupeArtifactsByPath(artifacts.map(mapFileToArtifact));
      set({
        sessions,
        runs: runs.map(mapRun),
        artifacts: projectedArtifacts.length > 0 ? projectedArtifacts : liveArtifacts,
        planSteps: planSteps.length > 0 ? planSteps.map(mapPlanStep) : livePlanSteps,
        governance: projection?.governance ?? get().governance,
        isStreaming: false,
        statusText: 'Ready',
      });
    } catch (error) {
      const authExpired = error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError');
      const rateLimited = error instanceof ApiStatusError && error.status === 429;
      set((state) => ({
        traces: [...state.traces, { id: `error-${Date.now()}`, title: 'Connection needs attention', status: 'failed', duration: 'live', details: error instanceof Error ? error.message : String(error) }],
        isStreaming: false,
        composerDraft: authExpired ? trimmed : state.composerDraft,
        statusText: rateLimited ? 'Retry later' : 'Connection needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      }));
    }
  },
  createReplayLink: async () => {
    const sessionId = get().activeSessionId;
    if (!sessionId || isDemoSession(sessionId)) return;
    set({ statusText: 'Creating replay', errorMessage: null });
    try {
      const replayUrl = await fusionClient.createReplay(sessionId);
      set({ replayUrl, statusText: 'Replay ready' });
    } catch (error) {
      set({ statusText: 'Replay needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  previewArtifact: async (artifactId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || isDemoSession(sessionId)) {
      const artifact = get().artifacts.find((item) => item.id === artifactId);
      set({
        artifactPreview: artifact
          ? { kind: 'text', name: artifact.filename, content: `${artifact.filename}\n${artifact.size} · ${artifact.generatedAt}` }
          : { kind: 'text', content: 'Preview unavailable.' },
      });
      return;
    }
    set({ statusText: 'Loading preview', errorMessage: null });
    try {
      const preview = await fusionClient.previewArtifact(sessionId, artifactId);
      set({ artifactPreview: previewToState(preview), statusText: 'Ready' });
    } catch (error) {
      const content = previewErrorMessage(error);
      set({
        artifactPreview: { kind: 'text', content },
        statusText: 'Preview needs attention',
        errorMessage: error instanceof Error ? error.message : String(error),
      });
    }
  },
  previewArtifactByName: async (filename: string) => {
    const trimmed = filename.trim();
    if (!trimmed) return false;
    const clean = trimmed.split('/').pop()?.toLowerCase();
    if (!clean) return false;
    const match = get().artifacts.find((item) => {
      const itemBase = item.filename.trim().split('/').pop()?.toLowerCase();
      return itemBase === clean || item.filename.toLowerCase() === trimmed.toLowerCase();
    });
    if (match) {
      await get().previewArtifact(match.id);
      return true;
    }
    return false;
  },
  clearArtifactPreview: () => set({ artifactPreview: { kind: 'empty' } }),
  archivePlanStep: async (stepId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || isDemoSession(sessionId)) {
      set((state) => ({ planSteps: state.planSteps.filter((step) => step.id !== stepId) }));
      return;
    }
    const previousPlanSteps = get().planSteps;
    set((state) => ({ planSteps: state.planSteps.filter((step) => step.id !== stepId), statusText: 'Archiving task' }));
    try {
      await fusionClient.archiveTask(sessionId, stepId);
      set({ statusText: 'Ready' });
    } catch (error) {
      set({ planSteps: previousPlanSteps, statusText: 'Archive needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  approvePlan: async () => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId || isDemoSession(sessionId)) return;
    set({ planApproval: { status: 'approved', approvalId: current.approvalId, runId: current.runId }, statusText: 'Approving plan', errorMessage: null });
    try {
      const response = await fusionClient.decidePlanApproval(sessionId, current.runId, current.approvalId, 'approve');
      set((state) => ({
        planApproval: planApprovalFromApi(response.approval),
        traces: response.event ? [...state.traces, mapEventRecordToTrace(response.event, state.traces.length)] : state.traces,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ planApproval: current, statusText: 'Plan approval needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  rejectPlan: async (reason) => {
    const current = get().planApproval;
    const sessionId = get().activeSessionId;
    if (current.status !== 'pending' || !sessionId || isDemoSession(sessionId)) return;
    set({ planApproval: { status: 'rejected', approvalId: current.approvalId, runId: current.runId, reason }, statusText: 'Rejecting plan', errorMessage: null });
    try {
      const response = await fusionClient.decidePlanApproval(sessionId, current.runId, current.approvalId, 'reject', reason);
      set((state) => ({
        planApproval: planApprovalFromApi(response.approval),
        traces: response.event ? [...state.traces, mapEventRecordToTrace(response.event, state.traces.length)] : state.traces,
        statusText: 'Ready',
      }));
    } catch (error) {
      set({ planApproval: current, statusText: 'Plan rejection needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  cancelRun: async (runId) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || isDemoSession(sessionId)) return;
    set({ statusText: 'Cancelling run', errorMessage: null });
    try {
      await fusionClient.cancelRun(sessionId, runId);
      const runs = await fusionClient.listRuns(sessionId);
      set({ runs: runs.map(mapRun), statusText: 'Ready' });
    } catch (error) {
      set({ statusText: 'Cancel needs attention', errorMessage: error instanceof Error ? error.message : String(error) });
    }
  },
  submitScientistSignoff: async (payload) => {
    const sessionId = get().activeSessionId;
    if (!sessionId || isDemoSession(sessionId)) return;
    try {
      const res = await fusionClient.submitScientistSignoff(sessionId, payload);
      if (get().governance) {
        set({
          governance: {
            ...get().governance!,
            signoff: res.signoff,
          },
        });
      }
      return res;
    } catch (error) {
      set({ errorMessage: error instanceof Error ? error.message : String(error) });
      throw error;
    }
  },
}));

if (typeof window !== 'undefined') {
  window.addEventListener('biomni:auth-restored', () => {
    const { activeSessionId, hydrateFromApi } = useBiomniStore.getState();
    if (activeSessionId && !isDemoSession(activeSessionId)) void hydrateFromApi();
  });
}
