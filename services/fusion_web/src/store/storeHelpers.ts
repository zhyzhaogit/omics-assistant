import { getCurrentAuthUserId, localStorageKeyForUser } from '../auth/browserState';
import type { ScientistSignoffRequest } from '../api/types';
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
  type ApiTemplate,
  type ApiTrace,
  type ArtifactPreview as ApiArtifactPreview,
  fusionClient,
} from '../api/fusionClient';
import { AuthExpiredError } from '../auth/authClient';
import {
  type AgentEvent,
  type ArtifactRecord,
  type GovernanceState,
  type RunUsageTelemetry,
  type ScientistSignoffState,
  type ScientificReportState,
  type SessionTelemetry,
  type StopProofReceipt,
  type PlanApprovalState,
  type PlanApprovalStep,
  type TaskStatus,
  type TraceRecord,
  type StudyDesignContext,
  normalizeTaskStatus,
} from '../domain/agentEvents';
import { parseArtifactSnapshotPath } from './reducers/artifactReducer';
import { type PlanStepState } from './reducers/planReducer';
import {
  appendTraceFromEvent,
  extractStopProofFromAgentEvent,
  handleTraceUpdate,
  reduceTraceEvents,
} from './reducers/traceReducer';
import type { SessionSummary } from '../api/fusionClient';
import type { ArtifactAnchor } from './slices/artifactSlice';
import { detectLanguageFromFilename, isCodeFilename, normalizeCodeLanguage } from '../utils/codeLanguage';

export type { ArtifactAnchor };

export interface NotebookOutputPreview {
  outputType: 'stream' | 'execute_result' | 'display_data' | 'error' | 'text';
  streamName?: 'stdout' | 'stderr' | string;
  text?: string;
  html?: string;
  imagePng?: string;
  imageJpeg?: string;
  imageSvg?: string;
  ename?: string;
  evalue?: string;
  traceback?: string[];
}

export interface NotebookCellPreview {
  cellType: 'markdown' | 'code' | 'raw';
  source: string;
  executionCount?: number | null;
  outputs?: NotebookOutputPreview[];
}

export interface NotebookPreviewData {
  cells: NotebookCellPreview[];
  language?: string | null;
  totalCells?: number;
  truncated?: boolean;
  parseError?: string | null;
}

const ANSI_ESCAPE_REGEX = /\u001b\[[0-9;]*[A-Za-z]/g;

function stripAnsi(value: string): string {
  return value.replace(ANSI_ESCAPE_REGEX, '');
}

function joinNotebookSource(value: unknown): string {
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) {
    return value.map((item) => (typeof item === 'string' ? item : String(item ?? ''))).join('');
  }
  return '';
}

function asNotebookStringArray(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined;
  return value.map((item) => (typeof item === 'string' ? item : String(item ?? '')));
}

function normalizeNotebookImageData(raw: unknown, mime: 'image/png' | 'image/jpeg'): string | undefined {
  const joined = joinNotebookSource(raw).trim();
  if (!joined) return undefined;
  if (joined.startsWith('data:image/')) return joined;
  return `data:${mime};base64,${joined.replace(/\s+/g, '')}`;
}

function normalizeNotebookSvgDataUrl(raw: unknown): string | undefined {
  const joined = joinNotebookSource(raw).trim();
  if (!joined) return undefined;
  if (joined.startsWith('data:image/svg+xml')) return joined;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(joined)}`;
}

export function normalizeNotebookOutput(raw: unknown): NotebookOutputPreview | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const record = raw as Record<string, unknown>;
  const rawType = String(record.output_type ?? record.outputType ?? record.type ?? '').toLowerCase();

  if (rawType === 'error') {
    const traceback = asNotebookStringArray(record.traceback)?.map(stripAnsi);
    return {
      outputType: 'error',
      ename: typeof record.ename === 'string' ? record.ename : 'Error',
      evalue: typeof record.evalue === 'string' ? stripAnsi(record.evalue) : '',
      traceback,
      text: typeof record.text === 'string' ? stripAnsi(record.text) : undefined,
    };
  }

  if (rawType === 'stream') {
    const text = stripAnsi(joinNotebookSource(record.text ?? record.content));
    const streamName =
      typeof record.name === 'string'
        ? record.name
        : typeof record.stream_name === 'string'
          ? record.stream_name
          : typeof record.streamName === 'string'
            ? record.streamName
            : 'stdout';
    return {
      outputType: 'stream',
      streamName,
      text,
    };
  }

  const data =
    record.data && typeof record.data === 'object' && !Array.isArray(record.data)
      ? (record.data as Record<string, unknown>)
      : null;

  const imagePng = normalizeNotebookImageData(
    data?.['image/png'] ??
      record.image_png ??
      record.imagePng ??
      (record.mime === 'image/png' ? record.data : undefined),
    'image/png',
  );
  const imageJpeg = normalizeNotebookImageData(
    data?.['image/jpeg'] ??
      record.image_jpeg ??
      record.imageJpeg ??
      (record.mime === 'image/jpeg' ? record.data : undefined),
    'image/jpeg',
  );
  const imageSvg = normalizeNotebookSvgDataUrl(
    data?.['image/svg+xml'] ??
      record.image_svg ??
      record.imageSvg ??
      (record.mime === 'image/svg+xml' ? record.data : undefined),
  );
  const html = joinNotebookSource(data?.['text/html'] ?? record.html) || undefined;
  const plainText = stripAnsi(joinNotebookSource(data?.['text/plain'] ?? record.text ?? record.content)) || undefined;

  if (!imagePng && !imageJpeg && !imageSvg && !html && !plainText) {
    return null;
  }

  return {
    outputType: rawType === 'execute_result' || rawType === 'display_data' ? rawType : 'text',
    imagePng,
    imageJpeg,
    imageSvg,
    html,
    text: plainText,
  };
}

export function normalizeNotebookCell(raw: unknown): NotebookCellPreview | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const record = raw as Record<string, unknown>;
  const rawType = String(record.cell_type ?? record.cellType ?? 'code').toLowerCase();
  const cellType: NotebookCellPreview['cellType'] =
    rawType === 'markdown' ? 'markdown' : rawType === 'raw' ? 'raw' : 'code';
  const source = joinNotebookSource(record.source);
  const rawExec = record.execution_count ?? record.executionCount;
  const executionCount = typeof rawExec === 'number' && Number.isFinite(rawExec) ? rawExec : null;
  const rawOutputs = Array.isArray(record.outputs) ? record.outputs : [];
  const outputs = rawOutputs
    .map(normalizeNotebookOutput)
    .filter((item): item is NotebookOutputPreview => item !== null);

  return {
    cellType,
    source,
    executionCount,
    outputs: outputs.length > 0 ? outputs : undefined,
  };
}

export function parseNotebookPreview(input: {
  cells?: unknown[];
  content?: string;
  language?: string | null;
  totalCells?: number;
  truncated?: boolean;
  parseError?: string | null;
}): NotebookPreviewData {
  if (input.parseError && (!Array.isArray(input.cells) || input.cells.length === 0)) {
    return {
      cells: [],
      language: input.language ?? null,
      totalCells: input.totalCells ?? 0,
      truncated: input.truncated === true,
      parseError: input.parseError,
    };
  }
  if (Array.isArray(input.cells)) {
    const cells = input.cells.map(normalizeNotebookCell).filter((item): item is NotebookCellPreview => item !== null);
    return {
      cells,
      language: input.language ?? 'python',
      totalCells: input.totalCells ?? cells.length,
      truncated: input.truncated === true,
      parseError: input.parseError ?? null,
    };
  }

  if (typeof input.content === 'string' && input.content.trim()) {
    try {
      const parsed = JSON.parse(input.content) as Record<string, unknown>;
      const rawCells = Array.isArray(parsed.cells) ? parsed.cells : [];
      const cells = rawCells.map(normalizeNotebookCell).filter((item): item is NotebookCellPreview => item !== null);
      const metadata =
        parsed.metadata && typeof parsed.metadata === 'object' && !Array.isArray(parsed.metadata)
          ? (parsed.metadata as Record<string, unknown>)
          : null;
      const kernelspec =
        metadata?.kernelspec && typeof metadata.kernelspec === 'object' && !Array.isArray(metadata.kernelspec)
          ? (metadata.kernelspec as Record<string, unknown>)
          : null;
      const languageInfo =
        metadata?.language_info && typeof metadata.language_info === 'object' && !Array.isArray(metadata.language_info)
          ? (metadata.language_info as Record<string, unknown>)
          : null;
      const detectedLang =
        input.language ??
        (typeof kernelspec?.language === 'string' ? kernelspec.language : null) ??
        (typeof languageInfo?.name === 'string' ? languageInfo.name : null) ??
        'python';
      return {
        cells,
        language: detectedLang,
        totalCells: input.totalCells ?? cells.length,
        truncated: input.truncated === true,
      };
    } catch {
      return {
        cells: [],
        language: input.language ?? null,
        truncated: input.truncated === true,
        parseError: 'invalid_json',
      };
    }
  }

  return {
    cells: [],
    language: input.language ?? null,
    truncated: input.truncated === true,
  };
}

export type {
  RunUsageTelemetry,
  SessionTelemetry,
  StopProofReceipt,
  TaskStatus,
} from '../domain/agentEvents';

export const EMPTY_SESSION_TELEMETRY: SessionTelemetry = {
  generateCalls: 0,
  inputTokens: 0,
  outputTokens: 0,
  totalTokens: 0,
  executionCount: 0,
  executionFailures: 0,
  selfHealRecovered: false,
  selfHealCount: 0,
  lastRunUsage: null,
};

export interface ProjectSummary {
  id: string;
  title: string;
  description?: string;
}

export const defaultProject: ProjectSummary = {
  id: 'biomni-general-biology',
  title: '通用生物研究',
  description: '通用生物医学分析空间',
};

export interface PlanStep extends PlanStepState {}

export interface Artifact extends ArtifactRecord {}

export interface ChatMessage {
  runId?: string;
  hasReport?: boolean;
  canRetry?: boolean;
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
  useDemoCohort?: boolean;
  inputPaths?: string[];
  status: TaskStatus;
  rawStatus?: string;
  startedAt?: string;
  endedAt?: string | null;
  errorSummary?: string | null;
}

export type RunLifecycleStatus = 'pending' | 'running' | 'awaiting_approval' | 'completed' | 'failed' | 'cancelled';

export function getRunLifecycleStatus(run: RunSummary): RunLifecycleStatus {
  const rawStatus = (run.rawStatus ?? '').trim().toLowerCase();
  if (rawStatus === 'cancelled' || rawStatus === 'canceled') return 'cancelled';
  if (rawStatus === 'failed' || rawStatus === 'error') return 'failed';
  if (rawStatus === 'completed' || rawStatus === 'succeeded') return 'completed';
  if (rawStatus === 'awaiting_approval' || rawStatus === 'pending_approval') return 'awaiting_approval';
  if (rawStatus === 'running' || rawStatus === 'in_progress') return 'running';
  if (rawStatus === 'queued' || rawStatus === 'pending') return 'pending';

  if (run.status === 'completed') return 'completed';
  if (run.status === 'failed') return 'failed';
  if (run.status === 'in_progress') return 'running';
  return 'pending';
}

export interface ComposerPrefill {
  text: string;
  nonce: number;
}

export interface PromptTemplate {
  id: string;
  title: string;
  description: string;
  prompt: string;
  category: string;
  isBuiltin: boolean;
}

export interface ArtifactPreviewState {
  kind: 'empty' | 'table' | 'image' | 'text' | 'markdown' | 'link' | 'json' | 'pdf' | 'html' | 'notebook' | 'code';
  artifactId?: string;
  name?: string;
  content?: string;
  contentUrl?: string;
  downloadUrl?: string;
  inlineUrl?: string;
  language?: string;
  cells?: NotebookCellPreview[];
  totalCells?: number;
  parseError?: string | null;
  columns?: string[];
  rows?: string[][];
  truncated?: boolean;
}

export interface OmicsState {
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
  composerPrefill: ComposerPrefill | null;
  composerHistory: string[];
  composerHistoryCursor: number | null;
  templates: PromptTemplate[];
  isLoadingTemplates: boolean;
  isLoadingExample: boolean;
  isCompactingContext: boolean;
  statusText: string;
  isLoading: boolean;
  isStreaming: boolean;
  activeRunId: string | null;
  lastSequenceByRun: Record<string, number>;
  errorMessage: string | null;
  replayUrl: string | null;
  isExportingDossier: boolean;
  artifactPreview: ArtifactPreviewState;
  artifactAnchors: ArtifactAnchor[];
  inputFocusNonce: number;
  planApproval: PlanApprovalState;
  focusedStepId: string | null;
  governance: GovernanceState | null;
  scientificReport: ScientificReportState | null;
  isLoadingScientificReport: boolean;
  telemetry: SessionTelemetry;
  telemetryByRun: Record<string, RunUsageTelemetry>;
  latestStopProof: StopProofReceipt | null;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
  toggleProjectTasksExpanded: () => void;
  switchProject: (projectId: string) => Promise<void>;
  createProject: () => Promise<void>;
  renameProject: (projectId: string, title: string) => Promise<void>;
  deleteProject: (projectId: string) => Promise<void>;
  setComposerDraft: (draft: string) => void;
  prefillComposer: (text: string) => void;
  clearComposerPrefill: () => void;
  retryMessage: (runId: string) => Promise<void>;
  recallPreviousComposerHistory: () => void;
  recallNextComposerHistory: () => void;
  loadTemplates: () => Promise<void>;
  createCustomTemplate: (payload: {
    title: string;
    prompt: string;
    description?: string;
    category?: string;
  }) => Promise<PromptTemplate | null>;
  deleteCustomTemplate: (templateId: string) => Promise<boolean>;
  loadExampleIntoSession: (exampleId?: string, options?: { autoRun?: boolean }) => Promise<void>;
  loadExampleAndRun: (exampleId?: string) => Promise<void>;
  compactCurrentSession: (keepRecentMessages?: number) => Promise<boolean>;
  loadScientificReport: (runId?: string) => Promise<ScientificReportState | null>;
  focusPlanStep: (stepId: string) => void;
  setFocusedStepId: (stepId: string | null) => void;
  focusStepForArtifact: (artifact: { id?: string; filename?: string; path?: string } | string) => string | null;
  markRunning: (id: string) => void;
  hydrateFromApi: () => Promise<void>;
  startNewSession: () => void;
  switchSession: (sessionId: string) => Promise<void>;
  renameSession: (sessionId: string, title: string) => Promise<void>;
  deleteSession: (sessionId: string) => Promise<void>;
  uploadCloudFiles: (files: File[]) => Promise<boolean>;
  deleteCloudFile: (fileId: string) => Promise<boolean>;
  removePendingMessageFile: (path: string) => void;
  clearErrorMessage: () => void;
  submitMessage: (
    message: string | { retryRunId: string },
    designContext?: StudyDesignContext,
    onAccepted?: () => void,
  ) => Promise<void>;
  disconnectActiveStream: () => void;
  stopStreaming: () => Promise<void>;
  createReplayLink: () => Promise<void>;
  exportDossier: (runId?: string) => Promise<boolean>;
  previewCloudFile: (fileId: string) => Promise<void>;
  previewArtifact: (artifactId: string) => Promise<void>;
  previewArtifactByName: (filename: string, runId?: string) => Promise<boolean>;
  clearArtifactPreview: () => void;
  addArtifactAnchor: (anchor: ArtifactAnchor) => void;
  removeArtifactAnchor: (path: string) => void;
  clearArtifactAnchors: () => void;
  archivePlanStep: (stepId: string) => Promise<void>;
  approvePlan: () => Promise<void>;
  rejectPlan: (reason?: string) => Promise<void>;
  cancelRun: (runId: string) => Promise<void>;
  submitScientistSignoff: (payload: ScientistSignoffRequest) => Promise<
    | {
        status: string;
        signoff: ScientistSignoffState;
        report: ScientificReportState;
        warnings?: string[];
      }
    | undefined
  >;
  hasSeenOnboarding: boolean;
  dismissOnboarding: () => void;
}

const ACTIVE_SESSION_KEY = 'activeSessionId';
const ACTIVE_PROJECT_KEY = 'activeProjectId';
const LOCALE_KEY = 'locale';
// Retain the historical key so existing users do not see onboarding again after the rebrand.
const LEGACY_HAS_SEEN_ONBOARDING_KEY = 'biomni.has_seen_onboarding';
const DEFAULT_LOCALE: Locale = 'zh';

function userScopedStorageUserId(): string {
  return getCurrentAuthUserId();
}

export function readInitialActiveSessionId(): string {
  const sessionId = readStoredActiveSessionId();
  return sessionId ?? '';
}

export function readStoredActiveSessionId(): string | null {
  try {
    if (typeof localStorage === 'undefined') return null;
    const stored = localStorage.getItem(localStorageKeyForUser(ACTIVE_SESSION_KEY, userScopedStorageUserId()));
    return stored && stored.trim() ? stored : null;
  } catch {
    return null;
  }
}

export function readStoredLocale(): Locale {
  try {
    if (typeof localStorage === 'undefined') return DEFAULT_LOCALE;
    const stored = localStorage.getItem(localStorageKeyForUser(LOCALE_KEY, userScopedStorageUserId()));
    return stored === 'en' || stored === 'zh' ? stored : DEFAULT_LOCALE;
  } catch {
    return DEFAULT_LOCALE;
  }
}

export function persistLocale(locale: Locale): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(LOCALE_KEY, userScopedStorageUserId()), locale);
  } catch {
    // localStorage may be blocked in hardened browsers; locale persistence is best-effort.
  }
}

export function readStoredHasSeenOnboarding(): boolean {
  try {
    if (typeof localStorage === 'undefined') return false;
    return (
      localStorage.getItem(localStorageKeyForUser(LEGACY_HAS_SEEN_ONBOARDING_KEY, userScopedStorageUserId())) === 'true'
    );
  } catch {
    return false;
  }
}

export function persistHasSeenOnboarding(seen: boolean): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(
      localStorageKeyForUser(LEGACY_HAS_SEEN_ONBOARDING_KEY, userScopedStorageUserId()),
      seen ? 'true' : 'false',
    );
  } catch {
    // localStorage may be blocked in hardened browsers; onboarding persistence is best-effort.
  }
}

export function readStoredActiveProjectId(): string | null {
  try {
    if (typeof localStorage === 'undefined') return null;
    const stored = localStorage.getItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY, userScopedStorageUserId()));
    return stored && stored.trim() ? stored : null;
  } catch {
    return null;
  }
}

export function persistActiveSessionId(sessionId: string): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(ACTIVE_SESSION_KEY, userScopedStorageUserId()), sessionId);
  } catch {
    // localStorage may be blocked in hardened browsers; session persistence is best-effort.
  }
}

export function persistActiveProjectId(projectId: string): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.setItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY, userScopedStorageUserId()), projectId);
  } catch {
    // localStorage may be blocked in hardened browsers; project persistence is best-effort.
  }
}

export function clearActiveSessionId(): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(localStorageKeyForUser(ACTIVE_SESSION_KEY, userScopedStorageUserId()));
  } catch {
    // localStorage may be blocked in hardened browsers; session persistence is best-effort.
  }
}

export function clearActiveProjectId(): void {
  try {
    if (typeof localStorage === 'undefined') return;
    localStorage.removeItem(localStorageKeyForUser(ACTIVE_PROJECT_KEY, userScopedStorageUserId()));
  } catch {
    // localStorage may be blocked in hardened browsers; project persistence is best-effort.
  }
}

export function asTaskStatus(status: string | undefined): TaskStatus {
  return normalizeTaskStatus(status);
}

export function formatBytes(sizeBytes: number | undefined): string {
  const bytes = Number.isFinite(sizeBytes) ? Number(sizeBytes) : 0;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export function formatTime(value: string | undefined): string {
  if (!value) return 'live';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function artifactType(file: Pick<ApiFile, 'path' | 'mime_type' | 'preview_kind'>): Artifact['type'] {
  const path = String(file.path ?? '').toLowerCase();
  const mimeType = String(file.mime_type ?? '').toLowerCase();
  const previewKind = String(file.preview_kind ?? '').toLowerCase();
  if (mimeType.startsWith('image/') || previewKind === 'image') return 'image';
  if (path.endsWith('.ipynb') || previewKind === 'notebook') return 'notebook';
  return 'data';
}

export function mapFileToArtifact(file: ApiFile): Artifact {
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

export function asApprovalStep(value: unknown, index: number): PlanApprovalStep {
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

export function planApprovalFromApi(approval: ApiPlanApproval | null | undefined): PlanApprovalState {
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
  if (approval.status === 'rejected')
    return { status: 'rejected', approvalId, runId, reason: approval.reason ?? undefined };
  return { status: 'idle' };
}

export function planApprovalFromEvent(agentEvent: AgentEvent, fallbackSteps: PlanStep[]): PlanApprovalState {
  const approvalId = String(agentEvent.metadata?.approval_id ?? agentEvent.run_id ?? Date.now());
  const runId = String(agentEvent.run_id ?? '');
  const metadataSteps = Array.isArray(agentEvent.metadata?.steps)
    ? agentEvent.metadata.steps.map(asApprovalStep)
    : fallbackSteps;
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

export function planApprovalFromDecisionEvent(agentEvent: AgentEvent, previous: PlanApprovalState): PlanApprovalState {
  if (agentEvent.type === 'plan_approved') {
    return {
      status: 'approved',
      approvalId:
        typeof agentEvent.metadata?.approval_id === 'string'
          ? agentEvent.metadata.approval_id
          : previous.status !== 'idle'
            ? previous.approvalId
            : undefined,
      runId: String(agentEvent.run_id ?? (previous.status !== 'idle' ? previous.runId : '')),
    };
  }
  if (agentEvent.type === 'plan_rejected') {
    return {
      status: 'rejected',
      approvalId:
        typeof agentEvent.metadata?.approval_id === 'string'
          ? agentEvent.metadata.approval_id
          : previous.status !== 'idle'
            ? previous.approvalId
            : undefined,
      runId: String(agentEvent.run_id ?? (previous.status !== 'idle' ? previous.runId : '')),
      reason: typeof agentEvent.metadata?.reason === 'string' ? agentEvent.metadata.reason : undefined,
    };
  }
  return previous;
}

export function mapPlanStep(step: ApiPlanStep): PlanStep {
  return {
    id: step.id,
    description: step.title ?? step.id,
    status: asTaskStatus(step.status),
    error: step.error ?? null,
  };
}

export function mapRun(run: ApiRun): RunSummary {
  const context = run.metadata?.input_context;
  const inputs = context && typeof context === 'object' && 'inputs' in context ? context.inputs : undefined;
  const inputPaths =
    Array.isArray(inputs) && inputs.every((item) => typeof item?.path === 'string')
      ? inputs.map((item) => item.path)
      : undefined;
  return {
    id: run.id,
    inputPaths,
    status: asTaskStatus(run.status),
    rawStatus: run.status,
    useDemoCohort: typeof run.metadata?.use_demo_cohort === 'boolean' ? run.metadata.use_demo_cohort : undefined,
    startedAt: run.started_at,
    endedAt: run.ended_at,
    errorSummary: run.error_summary,
  };
}

export function mapTemplate(template: ApiTemplate): PromptTemplate {
  const isBuiltin =
    template.is_builtin === true ||
    template.is_builtin === 'true' ||
    template.is_builtin === 1 ||
    template.is_builtin === '1';
  return {
    id: template.id,
    title: template.title,
    description: template.description ?? '',
    prompt: template.prompt,
    category: template.category ?? 'custom',
    isBuiltin,
  };
}

export function isTerminalRunStatus(status: string): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

export function extractEventSequence(event: ApiAgentEvent): number | null {
  if (typeof event.sequence === 'number' && Number.isInteger(event.sequence) && event.sequence >= 0) {
    return event.sequence;
  }
  const metaSeq = event.metadata?.sequence;
  if (typeof metaSeq === 'number' && Number.isInteger(metaSeq) && metaSeq >= 0) {
    return metaSeq;
  }
  return null;
}

export function buildLatestSequenceByRun(
  events: ApiEventRecord[],
  projected?: Record<string, number>,
): Record<string, number> {
  const latest: Record<string, number> = {};
  if (projected) {
    for (const [runId, seq] of Object.entries(projected)) {
      if (typeof seq === 'number' && Number.isFinite(seq) && seq >= 0) {
        latest[runId] = Math.floor(seq);
      }
    }
  }
  for (const event of events) {
    if (typeof event.sequence === 'number' && Number.isFinite(event.sequence) && event.sequence >= 0) {
      latest[event.run_id] = Math.max(latest[event.run_id] ?? 0, Math.floor(event.sequence));
    }
  }
  return latest;
}

export function mergeRunSnapshots(listedRuns: ApiRun[], projectedRuns: ApiRun[]): ApiRun[] {
  const merged = [...listedRuns];
  const indexById = new Map(merged.map((run, index) => [run.id, index]));
  for (const projected of projectedRuns) {
    const index = indexById.get(projected.id);
    if (index === undefined) {
      indexById.set(projected.id, merged.length);
      merged.push(projected);
      continue;
    }
    const listed = merged[index];
    if (!isTerminalRunStatus(listed.status) && isTerminalRunStatus(projected.status)) {
      merged[index] = projected;
    }
  }
  return merged;
}

export function mergeRunSummaries(currentRuns: RunSummary[], incomingRuns: RunSummary[]): RunSummary[] {
  const merged = [...currentRuns];
  const indexById = new Map(merged.map((run, index) => [run.id, index]));
  for (const incoming of incomingRuns) {
    const index = indexById.get(incoming.id);
    if (index === undefined) {
      indexById.set(incoming.id, merged.length);
      merged.push(incoming);
      continue;
    }
    const current = merged[index];
    const currentTerminal = isTerminalRunStatus(getRunLifecycleStatus(current));
    const incomingTerminal = isTerminalRunStatus(getRunLifecycleStatus(incoming));
    if (!currentTerminal || incomingTerminal) {
      merged[index] = incoming;
    }
  }
  return merged;
}

export function restoredRunActivity(
  runs: ApiRun[],
  events: ApiEventRecord[] = [],
  options: { attachingStream?: boolean } = {},
) {
  const activeRun = runs.find((run) => !isTerminalRunStatus(run.status));
  if (!activeRun) {
    return { isStreaming: false, activeRunId: null, statusText: 'Ready', cancellationPending: false };
  }
  let cancellationPending = false;
  for (const event of events) {
    if (event.run_id !== activeRun.id) continue;
    const phase = event.payload?.metadata?.phase ?? event.metadata?.phase;
    if (phase === 'cancellation_requested') cancellationPending = true;
    if (phase === 'cancellation_rejected') cancellationPending = false;
  }
  return {
    isStreaming: true,
    activeRunId: activeRun.id,
    statusText: cancellationPending
      ? '正在停止，等待执行结束确认'
      : options.attachingStream
        ? 'Streaming'
        : '等待运行结束确认',
    cancellationPending,
  };
}

export function eventTitle(type: string): string {
  return type
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

export function traceFromEvent(event: ApiAgentEvent, index: number, createdAt?: string): TraceEvent {
  return handleTraceUpdate(event, index, createdAt);
}

export function mapTrace(trace: ApiTrace, index: number): TraceEvent {
  const payload = trace.payload ?? { type: trace.type };
  return traceFromEvent({ ...payload, type: payload.type ?? trace.type }, index, trace.created_at);
}

function historicalEvent(record: ApiEventRecord, run?: ApiRun | null): AgentEvent {
  const { payload, type, run_id, session_id } = record;
  const metadata = payload?.metadata ?? record.metadata;
  if (type === 'run_cancelled' || payload?.type === 'run_cancelled') {
    const conflicts = ['accepted', 'terminated', 'namespace_reset'].some(
      (key) => record.metadata?.[key] !== undefined && record.metadata[key] !== metadata?.[key],
    );
    if (
      conflicts ||
      (record.metadata?.run_id !== undefined && record.metadata.run_id !== run_id) ||
      (record.metadata?.session_id !== undefined && record.metadata.session_id !== session_id) ||
      !session_id ||
      run === null ||
      (run && (run.status !== 'cancelled' || run.session_id !== session_id || run.id !== run_id)) ||
      (payload?.type !== undefined && payload.type !== type) ||
      (payload?.session_id !== undefined && payload.session_id !== session_id) ||
      (payload?.run_id !== undefined && payload.run_id !== run_id)
    ) {
      return { type, run_id, session_id };
    }
  }
  return { ...payload, type, run_id, session_id, metadata };
}

export function mapEventRecordToTrace(event: ApiEventRecord, index: number): TraceEvent {
  return traceFromEvent(historicalEvent(event), index, event.created_at);
}

export function mapMessage(message: ApiMessage, index: number): ChatMessage | null {
  if (!message || typeof message.content !== 'string') return null;
  const role = message.role === 'assistant' ? 'assistant' : 'user';
  return {
    id: `${role}-${message.created_at ?? index}`,
    runId: message.run_id?.trim() || undefined,
    hasReport: message.role === 'assistant' && message.has_report === true,
    canRetry: message.role === 'user' && message.can_retry === true,
    role,
    content: message.content,
    createdAt: message.created_at,
  };
}

export function mapProject(project: ApiProject): ProjectSummary {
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

export function sortEventRecords(events: ApiEventRecord[]): ApiEventRecord[] {
  return [...events].sort((left, right) => {
    const timeDelta = eventRecordTime(left) - eventRecordTime(right);
    if (timeDelta !== 0) return timeDelta;
    if (left.run_id !== right.run_id) return left.run_id.localeCompare(right.run_id);
    return left.sequence - right.sequence;
  });
}

export async function listAllRunEvents(sessionId: string, runs: ApiRun[]): Promise<ApiEventRecord[]> {
  if (runs.length === 0) {
    const page = await fusionClient.listEvents(sessionId, undefined, undefined, 1000);
    return sortEventRecords((page.events ?? []).filter((event) => event.session_id === sessionId));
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
      return events.filter((event) => event.session_id === sessionId && event.run_id === run.id);
    }),
  );
  return sortEventRecords(perRunEvents.flat());
}

function withInlineQuery(url: string): string {
  if (!url || /[?&]inline=/.test(url)) return url;
  return `${url}${url.includes('?') ? '&' : '?'}inline=1`;
}

function stripInlineQuery(url: string): string {
  if (!url) return url;
  return url.replace(/([?&])inline=[^&]*&?/i, '$1').replace(/[?&]$/, '');
}

export function previewToText(preview: unknown): string {
  if (!preview || typeof preview !== 'object') return 'Preview unavailable.';
  const record = preview as Record<string, unknown>;
  if (typeof record.content === 'string') return record.content;
  if (typeof record.html_content === 'string') return record.html_content;
  if (typeof record.html === 'string') return record.html;
  if (typeof record.text === 'string') return record.text;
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

export function previewToState(preview: ApiArtifactPreview): ArtifactPreviewState {
  const record = preview as Record<string, unknown>;
  const name = typeof record.name === 'string' ? record.name : undefined;
  const truncated = record.truncated === true;
  const rawKind = typeof record.kind === 'string' ? record.kind.toLowerCase() : '';
  const lowerName = (name ?? '').toLowerCase();
  const rawContentUrl =
    typeof record.content_url === 'string'
      ? record.content_url
      : typeof record.url === 'string'
        ? record.url
        : undefined;
  const rawInlineUrl = typeof record.inline_url === 'string' ? record.inline_url : undefined;
  const rawDownloadUrl = typeof record.download_url === 'string' ? record.download_url : undefined;
  const rawLanguage = typeof record.language === 'string' ? record.language : undefined;
  const rawExtension = typeof record.extension === 'string' ? record.extension : undefined;

  if (rawKind === 'image' && rawContentUrl) {
    return { kind: 'image', name, contentUrl: rawContentUrl, truncated };
  }

  if (rawKind === 'table' && Array.isArray(record.columns) && Array.isArray(record.rows)) {
    const columns = record.columns.map((column) => String(column));
    const rows = record.rows
      .slice(0, 50)
      .map((row) => (Array.isArray(row) ? row.map((cell) => String(cell)) : [String(row)]));
    return {
      kind: 'table',
      name,
      columns,
      rows,
      content: previewToText(preview),
      contentUrl: rawContentUrl,
      truncated,
    };
  }

  if (rawKind === 'pdf' || (rawContentUrl && lowerName.endsWith('.pdf'))) {
    const inlineUrl = rawInlineUrl ?? (rawContentUrl ? withInlineQuery(rawContentUrl) : undefined);
    const downloadUrl = rawDownloadUrl ?? (rawContentUrl ? stripInlineQuery(rawContentUrl) : undefined);
    return {
      kind: 'pdf',
      name,
      contentUrl: rawContentUrl,
      downloadUrl,
      inlineUrl,
      truncated,
    };
  }

  if (rawKind === 'html' || lowerName.endsWith('.html') || lowerName.endsWith('.htm')) {
    const htmlContent =
      typeof record.html_content === 'string'
        ? record.html_content
        : typeof record.html === 'string'
          ? record.html
          : typeof record.content === 'string'
            ? record.content
            : typeof record.text === 'string'
              ? record.text
              : undefined;
    return {
      kind: 'html',
      name,
      content: htmlContent,
      contentUrl: rawContentUrl,
      truncated,
    };
  }

  if (rawKind === 'notebook' || lowerName.endsWith('.ipynb')) {
    const nestedNotebook =
      record.notebook && typeof record.notebook === 'object' && !Array.isArray(record.notebook)
        ? (record.notebook as Record<string, unknown>)
        : null;
    const rawCells = Array.isArray(record.cells)
      ? record.cells
      : Array.isArray(nestedNotebook?.cells)
        ? nestedNotebook.cells
        : undefined;
    const rawContent = typeof record.content === 'string' ? record.content : undefined;
    const totalCells =
      typeof record.cell_count === 'number'
        ? record.cell_count
        : typeof record.total_cells === 'number'
          ? record.total_cells
          : typeof record.totalCells === 'number'
            ? record.totalCells
            : undefined;
    const parseError = typeof record.parse_error === 'string' ? record.parse_error : null;
    const parsed = parseNotebookPreview({
      cells: rawCells,
      content: rawContent,
      language: rawLanguage,
      totalCells,
      truncated,
      parseError,
    });
    return {
      kind: 'notebook',
      name,
      cells: parsed.cells,
      language: parsed.language ?? undefined,
      totalCells: parsed.totalCells,
      parseError: parsed.parseError,
      content: rawContent,
      contentUrl: rawContentUrl,
      truncated,
    };
  }

  if ((record.kind === 'markdown' || rawKind === 'markdown') && typeof record.content === 'string') {
    return {
      kind: 'markdown',
      name,
      content: record.content,
      contentUrl: rawContentUrl,
      language: 'markdown',
      truncated,
    };
  }

  if (typeof record.content === 'string' && (rawKind === 'code' || Boolean(rawLanguage) || isCodeFilename(name))) {
    const resolvedLanguage =
      normalizeCodeLanguage(rawLanguage) ??
      normalizeCodeLanguage(rawExtension?.replace(/^\./, '')) ??
      detectLanguageFromFilename(name) ??
      rawLanguage ??
      undefined;
    return {
      kind: 'code',
      name,
      content: record.content,
      contentUrl: rawContentUrl,
      language: resolvedLanguage,
      truncated,
    };
  }

  if (typeof record.content === 'string') {
    return { kind: 'text', name, content: record.content, contentUrl: rawContentUrl, truncated };
  }
  if (rawContentUrl) {
    return { kind: 'link', name, contentUrl: rawContentUrl, truncated };
  }
  return { kind: 'json', name, content: JSON.stringify(preview, null, 2), truncated };
}

function nonNegativeInt(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value) && value >= 0) {
    return Math.floor(value);
  }
  return null;
}

export function extractRunTelemetryFromMetadata(
  metadata: Record<string, unknown> | null | undefined,
  runId?: string,
): RunUsageTelemetry | null {
  if (!metadata || typeof metadata !== 'object') return null;
  const usageRaw =
    metadata.usage && typeof metadata.usage === 'object' && !Array.isArray(metadata.usage)
      ? (metadata.usage as Record<string, unknown>)
      : null;

  const generateCalls = nonNegativeInt(usageRaw?.generate_calls ?? metadata.generate_calls);
  const inputTokens = nonNegativeInt(usageRaw?.input_tokens ?? usageRaw?.prompt_tokens ?? metadata.input_tokens);
  const outputTokens = nonNegativeInt(usageRaw?.output_tokens ?? usageRaw?.completion_tokens ?? metadata.output_tokens);
  const rawTotalTokens = nonNegativeInt(usageRaw?.total_tokens ?? metadata.total_tokens);
  const lastInputTokens = nonNegativeInt(usageRaw?.last_input_tokens ?? metadata.last_input_tokens);
  const executionCount = nonNegativeInt(metadata.execution_count);
  const executionFailures = nonNegativeInt(metadata.execution_failures);
  const hasSelfHealBool = typeof metadata.self_heal_recovered === 'boolean';
  const explicitSelfHealCount = nonNegativeInt(metadata.self_heal_count);

  const hasAnySignal =
    generateCalls !== null ||
    inputTokens !== null ||
    outputTokens !== null ||
    rawTotalTokens !== null ||
    lastInputTokens !== null ||
    executionCount !== null ||
    executionFailures !== null ||
    hasSelfHealBool ||
    explicitSelfHealCount !== null;
  if (!hasAnySignal) return null;

  const safeInput = inputTokens ?? 0;
  const safeOutput = outputTokens ?? 0;
  const safeTotal = rawTotalTokens ?? safeInput + safeOutput;
  const selfHealRecovered = metadata.self_heal_recovered === true || (explicitSelfHealCount ?? 0) > 0;
  const selfHealCount = explicitSelfHealCount ?? (selfHealRecovered ? 1 : 0);

  return {
    runId,
    generateCalls: generateCalls ?? 0,
    inputTokens: safeInput,
    outputTokens: safeOutput,
    totalTokens: safeTotal,
    ...(lastInputTokens !== null ? { lastInputTokens } : {}),
    executionCount: executionCount ?? 0,
    executionFailures: executionFailures ?? 0,
    selfHealRecovered,
    selfHealCount,
  };
}

export function getEffectiveContextTokens(telemetry: SessionTelemetry): number {
  const lastInput = telemetry.lastRunUsage?.lastInputTokens;
  if (typeof lastInput === 'number' && Number.isFinite(lastInput) && lastInput > 0) {
    return lastInput;
  }
  return telemetry.totalTokens;
}

export function summarizeTelemetryByRun(
  telemetryByRun: Record<string, RunUsageTelemetry>,
  lastRunKey?: string,
): SessionTelemetry {
  const entries = Object.entries(telemetryByRun);
  if (entries.length === 0) return EMPTY_SESSION_TELEMETRY;

  let generateCalls = 0;
  let inputTokens = 0;
  let outputTokens = 0;
  let totalTokens = 0;
  let executionCount = 0;
  let executionFailures = 0;
  let selfHealCount = 0;
  let selfHealRecovered = false;

  for (const [, usage] of entries) {
    generateCalls += usage.generateCalls;
    inputTokens += usage.inputTokens;
    outputTokens += usage.outputTokens;
    totalTokens += usage.totalTokens;
    executionCount += usage.executionCount;
    executionFailures += usage.executionFailures;
    selfHealCount += usage.selfHealCount;
    if (usage.selfHealRecovered) selfHealRecovered = true;
  }

  const lastRunUsage =
    lastRunKey && telemetryByRun[lastRunKey] ? telemetryByRun[lastRunKey] : entries[entries.length - 1][1];

  return {
    generateCalls,
    inputTokens,
    outputTokens,
    totalTokens,
    executionCount,
    executionFailures,
    selfHealRecovered,
    selfHealCount,
    lastRunUsage,
  };
}

export function mergeRunTelemetry(
  currentByRun: Record<string, RunUsageTelemetry>,
  runKey: string,
  usage: RunUsageTelemetry,
): { telemetry: SessionTelemetry; telemetryByRun: Record<string, RunUsageTelemetry> } {
  const telemetryByRun = {
    ...currentByRun,
    [runKey]: usage,
  };
  return {
    telemetry: summarizeTelemetryByRun(telemetryByRun, runKey),
    telemetryByRun,
  };
}

export function buildTelemetryFromProjection(
  events: ApiEventRecord[],
  runs: ApiRun[],
): { telemetry: SessionTelemetry; telemetryByRun: Record<string, RunUsageTelemetry> } {
  const telemetryByRun: Record<string, RunUsageTelemetry> = {};
  let lastKey: string | undefined;

  for (const run of runs) {
    const runMeta = run.metadata;
    const candidateMeta =
      runMeta?.telemetry && typeof runMeta.telemetry === 'object' && !Array.isArray(runMeta.telemetry)
        ? (runMeta.telemetry as Record<string, unknown>)
        : runMeta;
    const extracted = extractRunTelemetryFromMetadata(candidateMeta, run.id);
    if (extracted) {
      telemetryByRun[run.id] = extracted;
      lastKey = run.id;
    }
  }

  for (const event of events) {
    const eventType = event.payload?.type ?? event.type;
    if (eventType !== 'done') continue;
    const meta = (event.payload?.metadata ?? event.metadata) as Record<string, unknown> | undefined;
    const runId = event.run_id;
    const extracted = extractRunTelemetryFromMetadata(meta, runId);
    if (extracted) {
      const key = runId || `event-${event.event_id}`;
      telemetryByRun[key] = extracted;
      lastKey = key;
    }
  }

  return {
    telemetry: summarizeTelemetryByRun(telemetryByRun, lastKey),
    telemetryByRun,
  };
}

export function selectLatestRun<T extends { id: string; startedAt?: string; started_at?: string }>(
  runs: T[],
): T | undefined {
  if (runs.length === 0) return undefined;
  let best = runs[0];
  let bestTime = Date.parse(best.startedAt ?? best.started_at ?? '');
  for (let i = 1; i < runs.length; i += 1) {
    const candidate = runs[i];
    const candidateTime = Date.parse(candidate.startedAt ?? candidate.started_at ?? '');
    const bestValid = !Number.isNaN(bestTime);
    const candidateValid = !Number.isNaN(candidateTime);
    if (candidateValid && bestValid) {
      if (candidateTime >= bestTime) {
        best = candidate;
        bestTime = candidateTime;
      }
    } else if (candidateValid || !bestValid) {
      best = candidate;
      bestTime = candidateTime;
    }
  }
  return best;
}

export function extractLatestStopProof(events: ApiEventRecord[], runs: ApiRun[]): StopProofReceipt | null {
  const latestRun = selectLatestRun(runs);
  if (latestRun?.status !== 'cancelled') {
    return null;
  }
  for (let i = events.length - 1; i >= 0; i -= 1) {
    const record = events[i];
    if (record.run_id !== latestRun.id || record.session_id !== latestRun.session_id) continue;
    const proof = extractStopProofFromAgentEvent(historicalEvent(record, latestRun), record.created_at);
    if (proof?.runId === latestRun.id) return proof;
  }
  return null;
}

export function findStepIdForArtifact(
  traces: TraceEvent[],
  artifact: { id?: string; filename?: string; path?: string } | string,
): string | null {
  const ref = typeof artifact === 'string' ? { id: undefined, filename: artifact, path: artifact } : artifact;
  const rawPath = (ref.path ?? ref.filename ?? '').trim().replace(/^(\.\/)+/, '');
  const parsedSnapshot = rawPath ? parseArtifactSnapshotPath(rawPath) : null;
  const sourcePath = parsedSnapshot?.sourcePath ?? rawPath;
  const basename = (ref.filename?.trim() || sourcePath.split('/').pop() || '').trim();
  const snapshotRunId = parsedSnapshot?.runId;
  const targetId = ref.id?.trim();

  if (!basename && !sourcePath && !snapshotRunId && !targetId) return null;

  const visible = traces.filter((trace) => trace.visibleInTimeline !== false);

  const matchesRun = (trace: TraceEvent) => !snapshotRunId || !trace.runId || trace.runId === snapshotRunId;
  const isStartEvent = (trace: TraceEvent) =>
    trace.eventType === 'tool_call_started' || trace.eventType === 'execution_started';
  const isExecutionEvent = (trace: TraceEvent) =>
    isStartEvent(trace) || trace.eventType === 'tool_result' || trace.eventType === 'execution_completed';

  const resolveOwningTraceKey = (index: number): string => {
    const target = visible[index];
    if (target.stepId) return target.stepId;
    if (isStartEvent(target)) return target.id;
    // Prefer the owning start trace of the same invocation so the returned ID matches the compacted trace directly
    for (let j = index - 1; j >= 0; j -= 1) {
      const prev = visible[j];
      if (target.runId && prev.runId && prev.runId !== target.runId) continue;
      if (!isStartEvent(prev)) continue;
      if (target.toolCallId && prev.toolCallId && prev.toolCallId !== target.toolCallId) continue;
      if (target.actionId && prev.actionId && prev.actionId !== target.actionId) continue;
      return prev.stepId ?? prev.id;
    }
    return target.id;
  };

  // 1. Direct match on artifact_created or artifactNames
  for (let i = visible.length - 1; i >= 0; i -= 1) {
    const trace = visible[i];
    if (!matchesRun(trace)) continue;
    const meta = trace.metadata ?? {};
    const metaId = typeof meta.artifact_id === 'string' ? meta.artifact_id : undefined;
    const metaPath = typeof meta.path === 'string' ? meta.path.replace(/^(\.\/)+/, '') : undefined;
    const metaFilename =
      typeof meta.filename === 'string' ? meta.filename : typeof meta.name === 'string' ? meta.name : undefined;

    const directHit =
      (targetId && metaId === targetId) ||
      (sourcePath &&
        metaPath &&
        (metaPath === sourcePath || metaPath === rawPath || metaPath.endsWith(`/${basename}`))) ||
      (basename && metaFilename && (metaFilename === basename || metaFilename.endsWith(`/${basename}`))) ||
      (basename &&
        trace.artifactNames?.some((name) => name === basename || name === sourcePath || name.endsWith(`/${basename}`)));

    if (directHit) {
      return resolveOwningTraceKey(i);
    }
  }

  // 2. Mention match inside stdout / rawContent / details of an execution trace
  if (basename) {
    for (let i = visible.length - 1; i >= 0; i -= 1) {
      const trace = visible[i];
      if (!matchesRun(trace)) continue;
      const haystack = `${trace.stdout ?? ''}\n${trace.rawContent ?? ''}\n${trace.details ?? ''}`;
      if (haystack.includes(basename)) {
        return resolveOwningTraceKey(i);
      }
    }
  }

  // 3. Fallback to the last execution trace of the snapshot's runId
  if (snapshotRunId) {
    for (let i = visible.length - 1; i >= 0; i -= 1) {
      const trace = visible[i];
      if (trace.runId === snapshotRunId && isExecutionEvent(trace)) {
        return resolveOwningTraceKey(i);
      }
    }
    for (let i = visible.length - 1; i >= 0; i -= 1) {
      const trace = visible[i];
      if (trace.runId === snapshotRunId) {
        return trace.stepId ?? trace.id;
      }
    }
  }

  return null;
}

export function appendTrace(state: OmicsState, event: ApiAgentEvent): TraceEvent[] {
  return appendTraceFromEvent(state.traces, event);
}

export async function refreshSessionProjection(sessionId: string) {
  const projection = await fusionClient.getProjection(sessionId);
  const projectedRuns = projection.runs ?? [];
  const runs =
    projection.active_run && !projectedRuns.some((run) => run.id === projection.active_run?.id)
      ? [projection.active_run, ...projectedRuns]
      : projectedRuns;
  const [events, planApproval] = await Promise.all([
    listAllRunEvents(sessionId, runs),
    projection.plan_approval !== undefined
      ? Promise.resolve(projection.plan_approval)
      : fusionClient.getPlanApproval(sessionId),
  ]);
  const session = { ...projection.session, messages: projection.messages ?? projection.session.messages };
  const runsById = new Map(runs.map((run) => [run.id, run]));
  const traces = reduceTraceEvents(
    events.map((record) => ({
      event: historicalEvent(record, runsById.get(record.run_id) ?? null),
      createdAt: record.created_at,
    })),
  );
  const files = projection.files ?? [];
  const artifacts = projection.artifacts ?? [];
  const planSteps = projection.plan?.steps ?? [];
  const governance = projection.governance ?? null;
  const runActivity = restoredRunActivity(runs, events, { attachingStream: true });
  const latestSequenceByRun = buildLatestSequenceByRun(events, projection.events?.latest_sequence_by_run);
  const { telemetry, telemetryByRun } = buildTelemetryFromProjection(events, runs);
  const latestStopProof = extractLatestStopProof(events, runs);
  return {
    session,
    traces,
    files,
    artifacts,
    planSteps,
    runs,
    planApproval,
    governance,
    runActivity,
    latestSequenceByRun,
    telemetry,
    telemetryByRun,
    latestStopProof,
  };
}

export async function refreshCancelledSession(sessionId: string, projectId: string) {
  const [sessions, runs, artifacts, planSteps] = await Promise.all([
    fusionClient.listProjectTasks(projectId),
    fusionClient.listRuns(sessionId),
    fusionClient.listArtifacts(sessionId),
    fusionClient.listPlan(sessionId),
  ]);
  return { sessions, runs, artifacts, planSteps };
}

export function previewErrorMessage(error: unknown): string {
  if (error instanceof AuthExpiredError || (error instanceof Error && error.name === 'AuthExpiredError')) {
    return 'Preview requires login.';
  }
  if (error instanceof ApiStatusError) {
    if (error.status === 401) return 'Preview requires login.';
    if (error.status === 404) {
      return error.detail.includes('Artifact file not found') ? 'Artifact file missing.' : 'Artifact not found.';
    }
    if (error.status === 429)
      return `Preview rate limited.${error.retryAfter ? ` Retry after ${error.retryAfter}s.` : ''}`;
  }
  return 'Preview unavailable.';
}
