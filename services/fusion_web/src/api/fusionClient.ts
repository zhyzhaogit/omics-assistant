import type {
  ExecutionMode,
  GovernanceState,
  PackageEcosystem,
  PackageInstallRequestPayload,
  PackageSource,
  PlanApprovalAction,
  PlanApprovalKind,
  ScientistSignoffState,
  ScientificReportState,
  StudyDesignContext,
} from '../domain/agentEvents';

export interface SessionSummary {
  id: string;
  project_id?: string;
  workspace_path?: string | null;
  title?: string | null;
  parent_session_id?: string | null;
  forked_from_message_index?: number | null;
  message_count?: number;
  file_count?: number;
  artifact_count?: number;
  latest_run_status?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ApiSessionNote {
  session_id: string;
  content: string;
  updated_at: string | null;
}

export interface ApiMessageFeedback {
  id: string;
  session_id: string;
  message_index: number;
  rating: 'up' | 'down';
  comment: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApiFollowUpSuggestion {
  id: string;
  kind: string;
  label: string;
  prompt: string;
}

export interface ApiProjectFile {
  id: string;
  project_id: string;
  category: 'uploads' | 'results';
  name: string;
  path: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  source_session_id: string | null;
  source_file_id: string | null;
  source_kind: string | null;
  created_at: string;
}

export interface ApiSearchResult {
  key: string;
  scope: 'task' | 'file' | 'project';
  id: string;
  title: string;
  subtitle: string;
  context_title?: string | null;
  project_id: string;
  session_id: string | null;
  file_id?: string | null;
  file_kind?: string | null;
  project_file_id?: string | null;
  path?: string | null;
  updated_at?: string | null;
  match_snippet?: string | null;
}

export interface ApiUserPreferences {
  preferred_language: 'auto' | 'python' | 'r';
  plot_format: 'png' | 'svg' | 'pdf';
  theme_mode: 'paper' | 'slate';
  color_scheme: 'light' | 'dark';
  ui_locale: 'zh' | 'en';
  updated_at: string | null;
}

export interface ApiProjectOverview {
  project_id: string;
  shared_files_count: number;
  upload_files_count: number;
  result_files_count: number;
  tasks_count: number;
  governed_runs_count: number;
  signed_reports_count: number;
  approved_memories_count: number;
  total_memories_count: number;
  python_packages_count: number;
  r_packages_count: number;
  locked_packages_count: number;
}

export interface ApiStudyPreflightCheck {
  gate_type: string;
  check_name: string;
  passed: boolean;
  severity: 'HARD_FAIL' | 'WARN' | 'INFO' | string;
  message: string;
  details?: Record<string, unknown>;
}

export interface ApiStudyPreflightRequest {
  modality: StudyDesignContext['modality'];
  organism?: string | null;
  primary_question?: string;
  study_type?: 'observational' | 'experimental' | 'clinical';
  matrix_project_file_id: string;
  metadata_project_file_id: string;
  condition_col?: string | null;
  contrast?: [string, string] | null;
  subject_col?: string | null;
  batch_col?: string | null;
  covariates?: string[];
  min_replicates?: number;
}

export interface ApiStudyPreflightResponse {
  ready_to_launch: boolean;
  has_hard_fail: boolean;
  warning_count: number;
  feature_count: number;
  sample_count: number;
  matched_samples: number;
  metadata_columns: string[];
  column_levels: Record<string, Record<string, number>>;
  suggested_condition_col: string | null;
  groups: Record<string, number>;
  checks: ApiStudyPreflightCheck[];
  contract_preview: Record<string, unknown>;
}

export interface ApiCustomInstruction {
  id: string;
  title: string;
  content: string;
  enabled: boolean;
  order_index: number;
  created_at: string;
  updated_at: string;
}

export interface ApiSkillItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  category: string;
  enabled: boolean;
  source: 'builtin' | 'custom';
  content?: string;
  sha256?: string;
  bundle_dir?: string;
  skill_dir?: string;
  scripts_count?: number;
  references_count?: number;
  assets_count?: number;
  scripts?: string[];
  references?: string[];
  assets?: string[];
  created_at?: string;
  updated_at?: string;
}

export interface ApiScientificMemory {
  memory_id: string;
  project_id?: string | null;
  session_id?: string | null;
  memory_type: string;
  scope: string;
  organism?: string | null;
  assay?: string | null;
  condition?: string | null;
  generalizable?: boolean;
  confidence?: string;
  approved_by?: string | null;
  statement: string;
  created_at?: string;
}

export interface ApiProject {
  id: string;
  title: string;
  description?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ProjectPackageEntry {
  name: string;
  version: string;
  requested?: boolean;
}

export interface ProjectEcosystemPackages {
  packages: ProjectPackageEntry[];
  requested: string[];
  ready: boolean;
  generation: number;
}

export interface ApiProjectPackages {
  env_id: string;
  python: ProjectEcosystemPackages;
  r: ProjectEcosystemPackages;
  disk_bytes: number;
  disk_limit_bytes: number;
  updated_at?: string | null;
}

export interface ApiProjectPackageInstallRequest {
  ecosystem: PackageEcosystem;
  packages: string[];
  source?: PackageSource | null;
  timeout_seconds?: number;
}

export interface ApiProjectPackageInstallResult {
  env_id: string;
  ecosystem: PackageEcosystem;
  ok: boolean;
  exit_code: number;
  timed_out: boolean;
  error?: string | null;
  requested: string[];
  installed: ProjectPackageEntry[];
  stdout: string;
  stderr: string;
  duration_seconds: number;
  workers_recycled: number;
  disk_bytes: number;
}

export interface ApiProjectPackageResetResult {
  env_id: string;
  ecosystem: string;
  cleared: boolean;
  workers_recycled: number;
}

export interface SessionDetail extends SessionSummary {
  messages?: ApiMessage[];
}

export interface ApiMessage {
  role: 'user' | 'assistant' | string;
  content: string;
  created_at?: string;
}

export interface ArtifactTreeNode {
  type: 'file' | 'directory';
  name: string;
  path: string;
  children?: ArtifactTreeNode[];
  id?: string;
  mime_type?: string;
  size_bytes?: number;
  created_at?: string;
  preview_kind?: string;
  sha256?: string | null;
}

export interface ApiFile {
  id: string;
  name: string;
  path: string;
  mime_type: string;
  size_bytes: number;
  created_at?: string;
  preview_kind?: string;
  children?: ApiFile[];
  type?: 'file' | 'directory';
  sha256?: string | null;
}

export interface ApiTrace {
  type: string;
  payload?: ApiAgentEvent;
  created_at?: string;
}

export interface ApiPlanStep {
  id: string;
  title?: string;
  status?: string;
  error?: string | null;
  order_index?: number;
  created_at?: string;
  updated_at?: string;
  completed_at?: string | null;
  archived_at?: string | null;
}

export interface ApiRun {
  id: string;
  session_id: string;
  status: string;
  started_at?: string;
  ended_at?: string | null;
  error_summary?: string | null;
  metadata?: Record<string, unknown>;
}

export interface ApiCancellation {
  run: ApiRun;
  accepted: boolean;
  terminated: boolean;
  namespace_reset: boolean;
}

export interface ApiPlanApproval {
  approval_id?: string;
  session_id?: string;
  run_id?: string;
  plan_id?: string | null;
  status: 'idle' | 'pending' | 'approved' | 'edited' | 'rejected' | 'expired' | 'cancelled' | string;
  action?: PlanApprovalAction | string | null;
  summary?: string;
  inspection_summary?: string | null;
  inspected_context?: Record<string, unknown> | string | null;
  execution_mode?: ExecutionMode | string | null;
  approval_kind?: PlanApprovalKind | string | null;
  package_request?: PackageInstallRequestPayload | null;
  steps?: unknown[];
  reason?: string | null;
  feedback?: string | null;
  note?: string | null;
  created_at?: string;
  updated_at?: string;
  decided_at?: string | null;
  expires_at?: string | null;
}

export interface ApiPlanApprovalDecision {
  approval?: ApiPlanApproval;
  event?: ApiEventRecord;
  action?: PlanApprovalAction | string;
  resumed?: boolean;
  run?: ApiRun;
}

export interface ApiEventSummary {
  latest_sequence_by_run?: Record<string, number>;
  count?: number;
}

export interface ApiSessionProjection {
  session: SessionDetail;
  messages?: ApiMessage[];
  notes?: ApiSessionNote;
  feedback?: Record<string, ApiMessageFeedback>;
  follow_ups?: ApiFollowUpSuggestion[];
  runs?: ApiRun[];
  active_run?: ApiRun | null;
  events?: ApiEventSummary;
  plan?: { steps?: ApiPlanStep[] };
  plan_approval?: ApiPlanApproval | null;
  files?: ApiFile[];
  artifacts?: ApiFile[];
  replays?: unknown[];
  governance?: GovernanceState | null;
}

export interface ApiEventRecord {
  event_id: string;
  run_id: string;
  session_id: string;
  sequence: number;
  type: string;
  payload?: ApiAgentEvent;
  metadata?: Record<string, unknown>;
  error_summary?: string | null;
  created_at?: string;
}

export interface ApiEventsPage {
  events: ApiEventRecord[];
  pagination?: {
    after_sequence?: number;
    limit?: number;
    next_after_sequence?: number;
    has_more?: boolean;
  };
}

export interface ApiAgentEvent {
  type: string;
  session_id?: string;
  run_id?: string;
  sequence?: number;
  content?: string | null;
  metadata?: Record<string, unknown> | null;
  timestamp?: string;
}

export interface RunStreamCallbacks {
  onEvent: (event: ApiAgentEvent) => void;
  onOpen?: () => void;
  signal?: AbortSignal;
}

export interface ExecutorLanguageCapability {
  id: 'python' | 'bash' | 'r' | string;
  available: boolean;
  timeout_max_seconds?: number;
  reason?: string;
}

export interface ExecutorProfileCapability {
  id: string;
  language: 'python' | 'bash' | 'r' | string;
  available: boolean;
  description?: string;
  packages?: string[];
  default?: boolean;
  timeout_max_seconds?: number;
  reason?: string;
}

export interface McpServerCapability {
  name: string;
  status: string;
  transport?: string | null;
  tool_count?: number;
  tools?: string[];
  description?: string;
}

export interface SkillCapabilityItem {
  name: string;
  description?: string;
}

export interface SkillsCapabilitySummary {
  count: number;
  items: SkillCapabilityItem[];
}

export interface ApiModelProfile {
  id: string;
  label: string;
  provider: string;
  model: string;
  description?: string;
  default?: boolean;
}

export interface ApiTabularSliceResponse {
  name: string;
  columns: string[];
  numeric_columns: string[];
  rows: string[][];
  total_rows: number;
  filtered_rows: number;
  offset: number;
  limit: number;
  sort_by: string | null;
  sort_dir: 'asc' | 'desc';
  q: string;
}

export interface ApiComputeMetrics {
  available: boolean;
  cpu_count: number;
  load_avg_1m: number;
  load_avg_5m: number;
  memory_total_bytes: number;
  memory_available_bytes: number;
  memory_used_pct: number;
  disk_total_bytes: number;
  disk_free_bytes: number;
  active_leases: number;
  max_concurrent_leases: number;
  active_sessions: number;
  max_sessions: number;
  uptime_seconds: number;
}

export interface ApiChemInspection {
  name?: string | null;
  smiles: string;
  canonical_smiles?: string;
  molecular_formula?: string;
  valid: boolean;
  error?: string;
  mw?: number;
  clogp?: number;
  hbd?: number;
  hba?: number;
  tpsa?: number;
  rotatable_bonds?: number;
  qed?: number;
  lipinski_violations?: number;
  lipinski_pass?: boolean;
  svg?: string | null;
}

export interface ApiProtocolParameter {
  key: string;
  label_zh: string;
  label_en: string;
  type: 'string' | 'number';
  default: string | number;
}

export interface ApiProtocolStage {
  id: string;
  language: 'python' | 'r';
  title_zh: string;
  title_en: string;
}

export interface ApiProtocolItem {
  id: string;
  modality: string;
  title_zh: string;
  title_en: string;
  summary_zh: string;
  summary_en: string;
  runtimes: string[];
  qc_gates: string[];
  parameters: ApiProtocolParameter[];
  stages: ApiProtocolStage[];
}

export interface ApiProtocolLaunchResponse {
  protocol_id: string;
  project_id: string;
  session_id: string;
  run_id: string;
  status: string;
}

export interface ApiCapabilities {
  fusion_api?: {
    version?: string;
    storage?: string;
    ui_mode?: string;
  };
  runtime?: {
    service?: string;
    a1_available?: boolean | null;
    availability_status?: string;
    model?: string | null;
    model_profiles?: ApiModelProfile[];
    max_steps?: number | null;
    context_window_tokens?: number | null;
    streaming?: Record<string, unknown>;
  };
  executor?: {
    service?: string;
    browser_direct_access?: boolean;
    languages?: ExecutorLanguageCapability[];
    profiles?: ExecutorProfileCapability[];
  };
  mcp_servers?: McpServerCapability[];
  skills?: SkillsCapabilitySummary;
  limits?: {
    upload_max_bytes?: number;
    event_page_max?: number;
    executor_output_max_bytes?: number;
  };
}

export type CapabilitiesResponse = ApiCapabilities;

export interface ArtifactPreview {
  kind?: string;
  type?: string;
  name?: string;
  path?: string;
  content?: string;
  content_url?: string;
  columns?: unknown[];
  rows?: unknown[];
  truncated?: boolean;
  url?: string;
  [key: string]: unknown;
}

interface JsonObject {
  [key: string]: unknown;
}

import { authenticatedFetch, authenticatedKeepalivePut } from '../auth/authClient';
import { streamSseResponse } from '../services/sseClient';

const jsonHeaders = { 'Content-Type': 'application/json' };
let activeStreamController: AbortController | null = null;

export class ApiStatusError extends Error {
  status: number;
  detail: string;
  retryAfter: number | null;

  constructor(label: string, response: Response, detail: string) {
    super(`${label} failed: ${response.status}${detail ? ` ${detail}` : ''}`);
    this.name = 'ApiStatusError';
    this.status = response.status;
    this.detail = detail;
    const retryAfter = Number(response.headers.get('Retry-After') ?? '');
    this.retryAfter = Number.isFinite(retryAfter) ? retryAfter : null;
  }
}

export interface PrimerDetails {
  name: string;
  sequence: string;
  length: number;
  tm: number;
  gc_percent: number;
  gc_clamp: boolean;
}

export interface ValidationPrimerTarget {
  gene: string;
  refseq_accession: string;
  description: string;
  role: string;
  regulation: 'up' | 'down' | 'control';
  mean_logfc: number;
  padj: number;
  forward_primer: PrimerDetails;
  reverse_primer: PrimerDetails;
  amplicon_size: number;
  exon_junction_spanning: boolean;
  recommended_annealing_temp: number;
  status: string;
}

export interface ApiTemplate {
  id: string;
  title: string;
  description: string;
  prompt: string;
  category: string;
  is_builtin?: boolean | string | number;
  owner_user_id?: string;
  created_at?: string;
}

export interface ApiLoadExampleResponse {
  example_id: string;
  files: ApiFile[];
  suggested_prompt?: string;
}

export interface ApiCompactSessionResponse {
  compacted: boolean;
  summary: string;
  compacted_message_count: number;
  remaining_message_count: number;
  estimated_tokens_before?: number;
  estimated_tokens_after?: number;
}

export interface ApiReplaySummary {
  id: string;
  replay_id: string;
  session_id: string;
  view_url: string;
  created_at: string;
}

export interface ApiFinalizeGovernanceResponse {
  status: string;
  session_id: string;
}

export interface ValidationPrimersResponse {
  query: string;
  status?: string;
  source?: string | null;
  total: number;
  targets: ValidationPrimerTarget[];
}

export function disconnectActiveFusionStream(): void {
  activeStreamController?.abort();
  activeStreamController = null;
}

function encodePathPart(value: string): string {
  return encodeURIComponent(value);
}

function toJsonObject(value: unknown): JsonObject {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as JsonObject) : {};
}

function requireArray<T>(payload: JsonObject, key: string): T[] {
  const value = payload[key];
  return Array.isArray(value) ? (value as T[]) : [];
}

async function readJson(response: Response): Promise<JsonObject> {
  const payload = (await response.json()) as unknown;
  return toJsonObject(payload);
}

async function requireOk(response: Response, label: string): Promise<Response> {
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new ApiStatusError(label, response, detail);
  }
  return response;
}

export interface ProjectPackageInstallStreamEvent {
  type: 'install_started' | 'install_stdout' | 'install_stderr' | 'install_completed' | 'error' | string;
  content?: string | null;
  metadata?: Record<string, unknown> | null;
}

export class FusionClient {
  constructor(private readonly baseUrl = '') {}

  private url(path: string): string {
    return `${this.baseUrl}${path}`;
  }

  async listSessions(): Promise<SessionSummary[]> {
    const response = await requireOk(await authenticatedFetch(this.url('/api/v1/sessions')), 'Session list');
    return requireArray<SessionSummary>(await readJson(response), 'sessions');
  }

  async listProjects(): Promise<ApiProject[]> {
    const response = await requireOk(await authenticatedFetch(this.url('/api/v1/projects')), 'Project list');
    return requireArray<ApiProject>(await readJson(response), 'projects');
  }

  async listProjectTasks(projectId: string): Promise<SessionSummary[]> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/tasks`)),
      'Project task list',
    );
    return requireArray<SessionSummary>(await readJson(response), 'tasks');
  }

  async createProject(title: string): Promise<ApiProject> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/projects'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ title }),
      }),
      'Project create',
    );
    return (await readJson(response)) as unknown as ApiProject;
  }

  async updateProject(projectId: string, title: string, description?: string): Promise<ApiProject> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}`), {
        method: 'PATCH',
        headers: jsonHeaders,
        body: JSON.stringify({ title, description }),
      }),
      'Project update',
    );
    return (await readJson(response)) as unknown as ApiProject;
  }

  async deleteProject(projectId: string): Promise<void> {
    await requireOk(await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}`), { method: 'DELETE' }), 'Project delete');
  }

  async getProjectPackages(projectId: string): Promise<ApiProjectPackages> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/packages`)),
      'Project packages load',
    );
    return (await readJson(response)) as unknown as ApiProjectPackages;
  }

  async installProjectPackages(
    projectId: string,
    request: ApiProjectPackageInstallRequest,
  ): Promise<ApiProjectPackageInstallResult> {
    const payload: Record<string, unknown> = {
      ecosystem: request.ecosystem,
      packages: request.packages,
      ...(request.source ? { source: request.source } : {}),
      ...(typeof request.timeout_seconds === 'number' ? { timeout_seconds: request.timeout_seconds } : {}),
    };
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/packages`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Project packages install',
    );
    return (await readJson(response)) as unknown as ApiProjectPackageInstallResult;
  }

  async streamInstallProjectPackages(
    projectId: string,
    request: ApiProjectPackageInstallRequest,
    callbacks: {
      onEvent: (event: ProjectPackageInstallStreamEvent) => void;
      signal?: AbortSignal;
    },
  ): Promise<void> {
    const payload: Record<string, unknown> = {
      ecosystem: request.ecosystem,
      packages: request.packages,
      ...(request.source ? { source: request.source } : {}),
      ...(typeof request.timeout_seconds === 'number' ? { timeout_seconds: request.timeout_seconds } : {}),
    };
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/packages/stream`), {
        method: 'POST',
        headers: { ...jsonHeaders, Accept: 'text/event-stream' },
        body: JSON.stringify(payload),
        signal: callbacks.signal,
      }),
      'Project packages install',
    );
    await streamSseResponse<ProjectPackageInstallStreamEvent>(response, callbacks.onEvent, callbacks.signal);
  }

  async resetProjectPackages(
    projectId: string,
    ecosystem: 'all' | PackageEcosystem = 'all',
  ): Promise<ApiProjectPackageResetResult> {
    const params = new URLSearchParams({ ecosystem });
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/packages?${params.toString()}`),
        { method: 'DELETE' },
      ),
      'Project packages reset',
    );
    return (await readJson(response)) as unknown as ApiProjectPackageResetResult;
  }

  async getCapabilities(): Promise<ApiCapabilities> {
    const response = await requireOk(await authenticatedFetch(this.url('/api/v1/capabilities')), 'Capabilities load');
    return (await readJson(response)) as unknown as ApiCapabilities;
  }

  async listTemplates(): Promise<ApiTemplate[]> {
    const response = await requireOk(await authenticatedFetch(this.url('/api/v1/templates')), 'Template list');
    const data = await readJson(response);
    return Array.isArray(data.templates) ? (data.templates as ApiTemplate[]) : [];
  }

  async createTemplate(
    title: string,
    prompt: string,
    description?: string,
    category?: string,
  ): Promise<{ id: string; title?: string }> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/templates'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ title, prompt, description: description ?? '', category }),
      }),
      'Create template',
    );
    return readJson(response) as Promise<{ id: string; title?: string }>;
  }

  async deleteTemplate(templateId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(this.url('/api/v1/templates/' + encodePathPart(templateId)), { method: 'DELETE' }),
      'Delete template',
    );
  }

  async loadExampleDataset(sessionId: string, exampleId = 'rna_seq_mini'): Promise<ApiLoadExampleResponse> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/load-example`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ example_id: exampleId }),
      }),
      'Load example dataset',
    );
    const data = await readJson(response);
    return {
      example_id: typeof data.example_id === 'string' ? data.example_id : exampleId,
      files: requireArray<ApiFile>(data, 'files'),
      suggested_prompt: typeof data.suggested_prompt === 'string' ? data.suggested_prompt : undefined,
    };
  }

  async compactSession(sessionId: string, keepRecentMessages?: number): Promise<ApiCompactSessionResponse> {
    const payload: Record<string, unknown> = {};
    if (typeof keepRecentMessages === 'number' && Number.isFinite(keepRecentMessages)) {
      payload.keep_recent_messages = Math.max(0, Math.floor(keepRecentMessages));
    }
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/compact`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Compact session',
    );
    const data = await readJson(response);
    return {
      compacted: Boolean(data.compacted),
      summary: typeof data.summary === 'string' ? data.summary : '',
      compacted_message_count: Number(data.compacted_message_count ?? 0) || 0,
      remaining_message_count: Number(data.remaining_message_count ?? 0) || 0,
      estimated_tokens_before:
        typeof data.estimated_tokens_before === 'number' ? data.estimated_tokens_before : undefined,
      estimated_tokens_after:
        typeof data.estimated_tokens_after === 'number' ? data.estimated_tokens_after : undefined,
    };
  }

  async createSession(projectId?: string): Promise<SessionDetail> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/sessions'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(projectId ? { project_id: projectId } : {}),
      }),
      'Session create',
    );
    return (await readJson(response)) as unknown as SessionDetail;
  }

  async getSession(sessionId: string): Promise<SessionDetail> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}`)), 'Session load');
    return (await readJson(response)) as unknown as SessionDetail;
  }

  async getProjection(sessionId: string): Promise<ApiSessionProjection> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/projection`)),
      'Session projection load',
    );
    return (await readJson(response)) as unknown as ApiSessionProjection;
  }

  async updateSession(sessionId: string, title: string): Promise<SessionSummary> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}`), {
        method: 'PATCH',
        headers: jsonHeaders,
        body: JSON.stringify({ title }),
      }),
      'Session update',
    );
    return (await readJson(response)) as unknown as SessionSummary;
  }

  async deleteSession(sessionId: string): Promise<void> {
    await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}`), { method: 'DELETE' }), 'Session delete');
  }

  async listEvents(
    sessionId: string,
    runId?: string,
    afterSequence?: number,
    limit?: number,
    excludeDeltas = true,
  ): Promise<ApiEventsPage> {
    const params = new URLSearchParams();
    if (runId) params.set('run_id', runId);
    if (typeof afterSequence === 'number') params.set('after_sequence', String(afterSequence));
    if (typeof limit === 'number') params.set('limit', String(limit));
    if (excludeDeltas) params.set('exclude_deltas', 'true');
    const query = params.toString();
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/events${query ? `?${query}` : ''}`)),
      'Event list',
    );
    return (await readJson(response)) as unknown as ApiEventsPage;
  }

  async listTraces(sessionId: string): Promise<ApiTrace[]> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/traces`)), 'Trace list');
    return requireArray<ApiTrace>(await readJson(response), 'traces');
  }

  async listFiles(sessionId: string): Promise<ApiFile[]> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files`)), 'File list');
    return requireArray<ApiFile>(await readJson(response), 'files');
  }

  async uploadFile(sessionId: string, file: File): Promise<ApiFile> {
    const params = new URLSearchParams({ filename: file.name, overwrite: 'true' });
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files/upload?${params.toString()}`), {
        method: 'POST',
        headers: { 'Content-Type': file.type || 'application/octet-stream' },
        body: file,
      }),
      'File upload',
    );
    return (await readJson(response)) as unknown as ApiFile;
  }

  async deleteFile(sessionId: string, fileId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files/${encodePathPart(fileId)}`),
        { method: 'DELETE' },
      ),
      'File delete',
    );
  }

  async previewFile(sessionId: string, fileId: string): Promise<ArtifactPreview> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files/${encodePathPart(fileId)}/preview`)),
      'File preview',
    );
    return (await readJson(response)) as ArtifactPreview;
  }

  fileContentUrl(sessionId: string, fileId: string): string {
    return this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files/${encodePathPart(fileId)}/content`);
  }

  async listArtifacts(sessionId: string): Promise<ApiFile[]> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/artifacts`)), 'Artifact list');
    return requireArray<ApiFile>(await readJson(response), 'artifacts');
  }

  async getArtifactTree(sessionId: string): Promise<ArtifactTreeNode[]> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/artifacts/tree`)),
      'Artifact tree load',
    );
    return requireArray<ArtifactTreeNode>(await readJson(response), 'tree');
  }

  async listPlan(sessionId: string): Promise<ApiPlanStep[]> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/plan`)), 'Plan load');
    return requireArray<ApiPlanStep>(await readJson(response), 'steps');
  }

  async archiveTask(sessionId: string, taskId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/tasks/${encodePathPart(taskId)}`), { method: 'DELETE' }),
      'Task archive',
    );
  }

  async listRuns(sessionId: string): Promise<ApiRun[]> {
    const response = await requireOk(await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/runs`)), 'Run list');
    return requireArray<ApiRun>(await readJson(response), 'runs');
  }

  async cancelRun(sessionId: string, runId: string): Promise<ApiCancellation> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/runs/${encodePathPart(runId)}/cancel`), { method: 'POST' }),
      'Run cancel',
    );
    return (await readJson(response)) as unknown as ApiCancellation;
  }


  async getPlanApproval(sessionId: string): Promise<ApiPlanApproval> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/plan-approval`)),
      'Plan approval load',
    );
    return ((await readJson(response)).approval ?? { status: 'idle' }) as ApiPlanApproval;
  }

  async decidePlanApproval(
    sessionId: string,
    runId: string,
    approvalId: string,
    action: PlanApprovalAction,
    feedback?: string,
  ): Promise<ApiPlanApprovalDecision> {
    const trimmedFeedback = feedback?.trim();
    const payload: Record<string, unknown> = {
      approval_id: approvalId,
      action,
      ...(trimmedFeedback ? { feedback: trimmedFeedback } : {}),
    };
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/runs/${encodePathPart(runId)}/plan-approval`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Plan approval decision',
    );
    return (await readJson(response)) as unknown as ApiPlanApprovalDecision;
  }

  async previewArtifact(sessionId: string, artifactId: string): Promise<ArtifactPreview> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/artifacts/${encodePathPart(artifactId)}/preview`)),
      'Artifact preview',
    );
    return (await readJson(response)) as ArtifactPreview;
  }

  artifactContentUrl(sessionId: string, artifactId: string): string {
    return this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/artifacts/${encodePathPart(artifactId)}/content`);
  }

  async createReplay(sessionId: string): Promise<string> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/replay`), { method: 'POST', headers: jsonHeaders }),
      'Replay create',
    );
    const payload = await readJson(response);
    const viewUrl = typeof payload.view_url === 'string' ? payload.view_url.trim() : '';
    if (viewUrl) return viewUrl;
    const shareId = String(payload.id ?? '');
    if (!shareId) throw new Error('Replay create failed: missing share id');
    return `/replay/${encodePathPart(shareId)}/view`;
  }

  async listReplays(sessionId: string): Promise<ApiReplaySummary[]> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/replays`)),
      'Replay list',
    );
    return requireArray<ApiReplaySummary>(await readJson(response), 'replays');
  }

  async revokeReplay(shareId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(this.url(`/api/v1/replays/${encodePathPart(shareId)}`), {
        method: 'DELETE',
      }),
      'Replay revoke',
    );
  }

  async finalizeGovernance(sessionId: string): Promise<ApiFinalizeGovernanceResponse> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/governance/finalize`), {
        method: 'POST',
        headers: jsonHeaders,
      }),
      'Governance finalize',
    );
    const payload = await readJson(response);
    return {
      status: typeof payload.status === 'string' ? payload.status : 'ok',
      session_id: typeof payload.session_id === 'string' ? payload.session_id : sessionId,
    };
  }

  async getScientificReport(sessionId: string, runId?: string): Promise<ScientificReportState> {
    const query = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/scientific-report${query}`)),
      'Scientific report load',
    );
    return ((await readJson(response)).report) as ScientificReportState;
  }

  async submitScientistSignoff(
    sessionId: string,
    payload: {
      run_id: string;
      signer_name: string;
      signer_role?: string;
      decision?: string;
      review_notes?: string;
    },
  ): Promise<{ status: string; signoff: ScientistSignoffState; report: ScientificReportState; warnings?: string[] }> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/signoff`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Scientist sign-off submission',
    );
    return (await readJson(response)) as {
      status: string;
      signoff: ScientistSignoffState;
      report: ScientificReportState;
      warnings?: string[];
    };
  }

  async exportResearchDossier(sessionId: string, runId?: string): Promise<Blob> {
    const query = runId ? `?run_id=${encodeURIComponent(runId)}` : '';
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/export-dossier${query}`)),
      'Scientific dossier export',
    );
    return await response.blob();
  }

  async downloadResearchDossier(sessionId: string, runId?: string): Promise<void> {
    const blob = await this.exportResearchDossier(sessionId, runId);
    const downloadUrl = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.download = `omics-assistant-research-dossier-${sessionId}.zip`;
    document.body.appendChild(link);
    link.click();
    window.URL.revokeObjectURL(downloadUrl);
    link.remove();
  }

  async getValidationPrimers(sessionId: string, gene?: string): Promise<ValidationPrimersResponse> {
    const query = gene ? `?gene=${encodeURIComponent(gene)}` : '';
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/bio/validation-primers${query}`)),
      'Validation primers query',
    );
    return (await readJson(response)) as unknown as ValidationPrimersResponse;
  }

  async streamMessage(
    sessionId: string,
    message: string,
    files: string[],
    onEvent: (event: ApiAgentEvent) => void,
    signal?: AbortSignal,
    designContext?: StudyDesignContext,
    executionMode?: ExecutionMode,
    selectedSkills?: string[],
    modelProfileId?: string | null,
  ): Promise<void> {
    const controller = signal ? null : new AbortController();
    const streamSignal = signal ?? controller?.signal;
    if (controller) {
      disconnectActiveFusionStream();
      activeStreamController = controller;
    }
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/messages`), {
        method: 'POST',
        headers: { ...jsonHeaders, Accept: 'text/event-stream' },
        body: JSON.stringify({
          message,
          files,
          ...(designContext ? { design_context: designContext } : {}),
          ...(executionMode ? { execution_mode: executionMode } : {}),
          ...(selectedSkills && selectedSkills.length > 0 ? { selected_skills: selectedSkills } : {}),
          ...(modelProfileId ? { model_profile_id: modelProfileId } : {}),
        }),
        signal: streamSignal,
      }),
      'SSE request',
    );
    try {
      await streamSseResponse<ApiAgentEvent>(response, onEvent, streamSignal);
    } finally {
      if (controller && activeStreamController === controller) activeStreamController = null;
    }
  }

  // --- Step 2 Workbench APIs ---

  async getSessionNote(sessionId: string): Promise<ApiSessionNote> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/notes`)),
      'Session note load',
    );
    return (await readJson(response)) as unknown as ApiSessionNote;
  }

  async saveSessionNote(sessionId: string, content: string): Promise<ApiSessionNote> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/notes`), {
        method: 'PUT',
        headers: jsonHeaders,
        body: JSON.stringify({ content }),
      }),
      'Session note save',
    );
    return (await readJson(response)) as unknown as ApiSessionNote;
  }

  async forkSession(sessionId: string, messageIndex: number, title?: string): Promise<SessionDetail> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/fork`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ message_index: messageIndex, ...(title ? { title } : {}) }),
      }),
      'Session fork',
    );
    return (await readJson(response)) as unknown as SessionDetail;
  }

  async duplicateSession(sessionId: string, title?: string): Promise<SessionDetail> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/duplicate`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(title ? { title } : {}),
      }),
      'Session duplicate',
    );
    return (await readJson(response)) as unknown as SessionDetail;
  }

  async submitMessageFeedback(
    sessionId: string,
    messageIndex: number,
    rating: 'up' | 'down',
    comment?: string,
  ): Promise<ApiMessageFeedback> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/messages/${messageIndex}/feedback`),
        {
          method: 'PUT',
          headers: jsonHeaders,
          body: JSON.stringify({ rating, ...(comment?.trim() ? { comment: comment.trim() } : {}) }),
        },
      ),
      'Message feedback save',
    );
    return (await readJson(response)) as unknown as ApiMessageFeedback;
  }

  async deleteMessageFeedback(sessionId: string, messageIndex: number): Promise<void> {
    await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/messages/${messageIndex}/feedback`),
        { method: 'DELETE' },
      ),
      'Message feedback clear',
    );
  }

  async getFollowUps(sessionId: string, lang: 'zh' | 'en' = 'zh'): Promise<ApiFollowUpSuggestion[]> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/follow-ups?lang=${encodeURIComponent(lang)}`),
      ),
      'Follow-ups load',
    );
    const data = await readJson(response);
    return Array.isArray(data.follow_ups) ? (data.follow_ups as ApiFollowUpSuggestion[]) : [];
  }

  async deleteArtifact(sessionId: string, artifactId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/artifacts/${encodePathPart(artifactId)}`),
        { method: 'DELETE' },
      ),
      'Artifact delete',
    );
  }

  async listProjectFiles(projectId: string, category?: 'uploads' | 'results'): Promise<ApiProjectFile[]> {
    const query = category ? `?category=${encodeURIComponent(category)}` : '';
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/files${query}`)),
      'Project files load',
    );
    const data = await readJson(response);
    return Array.isArray(data.files) ? (data.files as ApiProjectFile[]) : [];
  }

  async uploadProjectFile(
    projectId: string,
    file: File,
    category: 'uploads' | 'results' = 'uploads',
    overwrite = false,
  ): Promise<ApiProjectFile> {
    const params = new URLSearchParams({
      filename: file.name,
      category,
      overwrite: String(overwrite),
    });
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/files/upload?${params.toString()}`),
        {
          method: 'POST',
          headers: { 'Content-Type': file.type || 'application/octet-stream' },
          body: file,
        },
      ),
      'Project file upload',
    );
    return (await readJson(response)) as unknown as ApiProjectFile;
  }

  async saveSessionItemToProject(
    projectId: string,
    payload: {
      session_id: string;
      item_id: string;
      source_kind: 'file' | 'artifact';
      category?: 'uploads' | 'results';
      overwrite?: boolean;
    },
  ): Promise<ApiProjectFile> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/files/save-from-session`),
        {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(payload),
        },
      ),
      'Save to project',
    );
    return (await readJson(response)) as unknown as ApiProjectFile;
  }

  async importProjectFileToSession(
    sessionId: string,
    projectFileId: string,
    overwrite = false,
  ): Promise<ApiFile> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/files/import-from-project`),
        {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify({ project_file_id: projectFileId, overwrite }),
        },
      ),
      'Import from project',
    );
    return (await readJson(response)) as unknown as ApiFile;
  }

  async deleteProjectFile(projectId: string, fileId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/files/${encodePathPart(fileId)}`),
        { method: 'DELETE' },
      ),
      'Project file delete',
    );
  }

  projectFileContentUrl(projectId: string, fileId: string, inline = false): string {
    return this.url(
      `/api/v1/projects/${encodePathPart(projectId)}/files/${encodePathPart(fileId)}/content${inline ? '?inline=true' : ''}`,
    );
  }

  async search(query: string, scope: 'all' | 'task' | 'file' | 'project' = 'all', limit = 30): Promise<ApiSearchResult[]> {
    const params = new URLSearchParams({ q: query, scope, limit: String(limit) });
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/search?${params.toString()}`)),
      'Global search',
    );
    const data = await readJson(response);
    return Array.isArray(data.results) ? (data.results as ApiSearchResult[]) : [];
  }

  async getPreferences(): Promise<{ preferences: ApiUserPreferences; instructions: ApiCustomInstruction[] }> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/preferences')),
      'Preferences load',
    );
    return (await readJson(response)) as unknown as {
      preferences: ApiUserPreferences;
      instructions: ApiCustomInstruction[];
    };
  }

  async updatePreferences(patch: Partial<Omit<ApiUserPreferences, 'updated_at'>>): Promise<ApiUserPreferences> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/preferences'), {
        method: 'PUT',
        headers: jsonHeaders,
        body: JSON.stringify(patch),
      }),
      'Preferences save',
    );
    return ((await readJson(response)).preferences) as ApiUserPreferences;
  }

  async createInstruction(payload: { title: string; content: string; enabled?: boolean }): Promise<ApiCustomInstruction> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/instructions'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Instruction create',
    );
    return ((await readJson(response)).instruction) as ApiCustomInstruction;
  }

  async updateInstruction(
    instructionId: string,
    patch: Partial<{ title: string; content: string; enabled: boolean; order_index: number }>,
  ): Promise<ApiCustomInstruction> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/instructions/${encodePathPart(instructionId)}`), {
        method: 'PATCH',
        headers: jsonHeaders,
        body: JSON.stringify(patch),
      }),
      'Instruction update',
    );
    return ((await readJson(response)).instruction) as ApiCustomInstruction;
  }

  async deleteInstruction(instructionId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(this.url(`/api/v1/instructions/${encodePathPart(instructionId)}`), {
        method: 'DELETE',
      }),
      'Instruction delete',
    );
  }

  async listSkills(): Promise<{ builtin_skills: ApiSkillItem[]; user_skills: ApiSkillItem[] }> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/skills')),
      'Skills load',
    );
    return (await readJson(response)) as unknown as {
      builtin_skills: ApiSkillItem[];
      user_skills: ApiSkillItem[];
    };
  }

  async getBuiltinSkill(skillId: string): Promise<ApiSkillItem> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/skills/builtin/${encodePathPart(skillId)}`)),
      'Built-in skill load',
    );
    return ((await readJson(response)).skill) as ApiSkillItem;
  }

  async toggleBuiltinSkill(skillId: string, enabled: boolean): Promise<{ id: string; enabled: boolean }> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/skills/builtin/${encodePathPart(skillId)}`), {
        method: 'PATCH',
        headers: jsonHeaders,
        body: JSON.stringify({ enabled }),
      }),
      'Built-in skill toggle',
    );
    return (await readJson(response)) as unknown as { id: string; enabled: boolean };
  }

  async createSkill(payload: {
    slug?: string;
    name: string;
    description?: string;
    category?: string;
    content: string;
    enabled?: boolean;
  }): Promise<ApiSkillItem> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/skills'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Skill create',
    );
    return ((await readJson(response)).skill) as ApiSkillItem;
  }

  async updateSkill(
    skillId: string,
    patch: Partial<{ slug: string; name: string; description: string; category: string; content: string; enabled: boolean }>,
  ): Promise<ApiSkillItem> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/skills/${encodePathPart(skillId)}`), {
        method: 'PATCH',
        headers: jsonHeaders,
        body: JSON.stringify(patch),
      }),
      'Skill update',
    );
    return ((await readJson(response)).skill) as ApiSkillItem;
  }

  async deleteSkill(skillId: string): Promise<void> {
    await requireOk(
      await authenticatedFetch(this.url(`/api/v1/skills/${encodePathPart(skillId)}`), {
        method: 'DELETE',
      }),
      'Skill delete',
    );
  }

  async listProjectMemories(projectId: string, includeGlobal = true): Promise<ApiScientificMemory[]> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/memories?include_global=${String(includeGlobal)}`),
      ),
      'Project memories load',
    );
    const data = await readJson(response);
    return Array.isArray(data.memories) ? (data.memories as ApiScientificMemory[]) : [];
  }

  async listSessionMemories(sessionId: string): Promise<ApiScientificMemory[]> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/memories`)),
      'Session memories load',
    );
    const data = await readJson(response);
    return Array.isArray(data.memories) ? (data.memories as ApiScientificMemory[]) : [];
  }

  async createProjectMemory(
    projectId: string,
    payload: {
      statement: string;
      memory_type?: 'semantic' | 'procedural' | 'episodic';
      source?: string;
      organism?: string;
      assay?: string;
      condition?: string;
    },
  ): Promise<ApiScientificMemory> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/memories`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify(payload),
      }),
      'Memory create',
    );
    return ((await readJson(response)).memory) as ApiScientificMemory;
  }

  async approveMemory(memoryId: string, generalizable = false): Promise<ApiScientificMemory> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/memories/${encodePathPart(memoryId)}/approve`), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ generalizable }),
      }),
      'Memory approve',
    );
    return ((await readJson(response)).memory) as ApiScientificMemory;
  }

  async streamRunEvents(
    sessionId: string,
    runId: string,
    afterSequence: number,
    callbacks: RunStreamCallbacks,
  ): Promise<void> {
    const safeAfterSequence = Number.isFinite(afterSequence) && afterSequence > 0 ? Math.floor(afterSequence) : 0;
    const controller = callbacks.signal ? null : new AbortController();
    const streamSignal = callbacks.signal ?? controller?.signal;
    if (controller) {
      disconnectActiveFusionStream();
      activeStreamController = controller;
    }
    const headers: Record<string, string> = { Accept: 'text/event-stream' };
    if (safeAfterSequence > 0) {
      headers['Last-Event-ID'] = String(safeAfterSequence);
    }
    const params = new URLSearchParams({ after_sequence: String(safeAfterSequence) });
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/runs/${encodePathPart(runId)}/stream?${params.toString()}`),
        {
          method: 'GET',
          headers,
          signal: streamSignal,
        },
      ),
      'Run SSE stream',
    );
    callbacks.onOpen?.();
    try {
      await streamSseResponse<ApiAgentEvent>(response, callbacks.onEvent, streamSignal);
    } finally {
      if (controller && activeStreamController === controller) activeStreamController = null;
    }
  }

  async getProjectOverview(projectId: string): Promise<ApiProjectOverview> {
    const response = await requireOk(
      await authenticatedFetch(this.url(`/api/v1/projects/${encodePathPart(projectId)}/overview`)),
      'Project overview load',
    );
    return (await readJson(response)) as unknown as ApiProjectOverview;
  }

  async runStudyPreflight(
    projectId: string,
    payload: ApiStudyPreflightRequest,
  ): Promise<ApiStudyPreflightResponse> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/projects/${encodePathPart(projectId)}/study-preflight`),
        {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(payload),
        },
      ),
      'Study preflight',
    );
    return (await readJson(response)) as unknown as ApiStudyPreflightResponse;
  }

  async saveSessionContract(
    sessionId: string,
    contract: Record<string, unknown>,
  ): Promise<Record<string, unknown>> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/contract`),
        {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(contract),
        },
      ),
      'Session contract save',
    );
    return (await readJson(response)) as Record<string, unknown>;
  }

  saveSessionNoteKeepalive(sessionId: string, content: string): void {
    authenticatedKeepalivePut(
      this.url(`/api/v1/sessions/${encodePathPart(sessionId)}/notes`),
      { content },
    );
  }

  async queryTabularData(
    sessionId: string,
    targetId: string,
    kind: 'artifact' | 'file',
    params: {
      offset?: number;
      limit?: number;
      sort_by?: string;
      sort_dir?: 'asc' | 'desc';
      q?: string;
    } = {},
  ): Promise<ApiTabularSliceResponse> {
    const sp = new URLSearchParams();
    if (typeof params.offset === 'number') sp.set('offset', String(params.offset));
    if (typeof params.limit === 'number') sp.set('limit', String(params.limit));
    if (params.sort_by) sp.set('sort_by', params.sort_by);
    if (params.sort_dir) sp.set('sort_dir', params.sort_dir);
    if (params.q) sp.set('q', params.q);
    const segment = kind === 'file' ? 'files' : 'artifacts';
    const qs = sp.toString();
    const response = await requireOk(
      await authenticatedFetch(
        this.url(
          `/api/v1/sessions/${encodePathPart(sessionId)}/${segment}/${encodePathPart(targetId)}/table${qs ? `?${qs}` : ''}`,
        ),
      ),
      'Tabular slice query',
    );
    return (await readJson(response)) as unknown as ApiTabularSliceResponse;
  }

  async getComputeMetrics(): Promise<ApiComputeMetrics> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/compute/metrics')),
      'Compute metrics load',
    );
    return (await readJson(response)) as unknown as ApiComputeMetrics;
  }

  async inspectMolecule(smiles: string, name?: string): Promise<ApiChemInspection> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/chem/inspect'), {
        method: 'POST',
        headers: jsonHeaders,
        body: JSON.stringify({ smiles, ...(name ? { name } : {}) }),
      }),
      'Molecule RDKit inspection',
    );
    return (await readJson(response)) as unknown as ApiChemInspection;
  }

  async listProtocols(): Promise<ApiProtocolItem[]> {
    const response = await requireOk(
      await authenticatedFetch(this.url('/api/v1/protocols')),
      'Protocols catalog load',
    );
    const data = await readJson(response);
    return Array.isArray(data.protocols) ? (data.protocols as ApiProtocolItem[]) : [];
  }

  async launchProtocol(
    protocolId: string,
    payload: {
      project_id?: string | null;
      title?: string;
      use_demo_cohort?: boolean;
      matrix_project_file_id?: string | null;
      metadata_project_file_id?: string | null;
      parameters?: Record<string, unknown>;
    },
  ): Promise<ApiProtocolLaunchResponse> {
    const response = await requireOk(
      await authenticatedFetch(
        this.url(`/api/v1/protocols/${encodePathPart(protocolId)}/launch`),
        {
          method: 'POST',
          headers: jsonHeaders,
          body: JSON.stringify(payload),
        },
      ),
      'Launch executable protocol',
    );
    return (await readJson(response)) as unknown as ApiProtocolLaunchResponse;
  }

  disconnectActiveStream(): void {
    disconnectActiveFusionStream();
  }
}

export const fusionClient = new FusionClient();
