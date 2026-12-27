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
import type { ApiSchema } from './http';

export type OpenApiChatMessageRequest = ApiSchema<'ChatMessageRequest'>;
export type OpenApiCreateProjectRequest = ApiSchema<'CreateProjectRequest'>;
export type OpenApiUpdateProjectRequest = ApiSchema<'UpdateProjectRequest'>;
export type OpenApiCreateChatSessionRequest = ApiSchema<'CreateChatSessionRequest'>;
export type OpenApiUpdateChatSessionRequest = ApiSchema<'UpdateChatSessionRequest'>;
export type OpenApiPlanApprovalDecisionRequest = ApiSchema<'PlanApprovalDecisionRequest'>;
export type OpenApiScientistSignoffRequest = ApiSchema<'ScientistSignoffRequest'>;
export type ScientistSignoffRequest = Omit<OpenApiScientistSignoffRequest, 'review_notes'> &
  Partial<Pick<OpenApiScientistSignoffRequest, 'review_notes'>>;
export type OpenApiStudyPreflightRequest = ApiSchema<'StudyPreflightRequest'>;
export type OpenApiProtocolLaunchRequest = ApiSchema<'ProtocolLaunchRequest'>;
export type OpenApiChemInspectRequest = ApiSchema<'ChemInspectRequest'>;
export type OpenApiCompactSessionRequest = ApiSchema<'CompactSessionRequest'>;
export type OpenApiLoadExampleRequest = ApiSchema<'LoadExampleRequest'>;
export type OpenApiForkSessionRequest = ApiSchema<'ForkSessionRequest'>;
export type OpenApiDuplicateSessionRequest = ApiSchema<'DuplicateSessionRequest'>;
export type OpenApiMessageFeedbackRequest = ApiSchema<'MessageFeedbackRequest'>;
export type OpenApiSessionNoteUpdateRequest = ApiSchema<'SessionNoteUpdateRequest'>;
export type OpenApiCreateTemplateRequest = ApiSchema<'CreateTemplateRequest'>;
export type OpenApiUserPreferencesUpdateRequest = ApiSchema<'UserPreferencesUpdateRequest'>;
export type OpenApiCustomInstructionCreateRequest = ApiSchema<'CustomInstructionCreateRequest'>;
export type OpenApiCustomInstructionUpdateRequest = ApiSchema<'CustomInstructionUpdateRequest'>;
export type OpenApiUserSkillCreateRequest = ApiSchema<'UserSkillCreateRequest'>;
export type OpenApiUserSkillUpdateRequest = ApiSchema<'UserSkillUpdateRequest'>;
export type OpenApiBuiltinSkillToggleRequest = ApiSchema<'BuiltinSkillToggleRequest'>;
export type OpenApiCreateProjectMemoryRequest = ApiSchema<'CreateProjectMemoryRequest'>;
export type OpenApiApproveScientificMemoryRequest = ApiSchema<'ApproveScientificMemoryRequest'>;
export type OpenApiProjectPackageInstallRequest = ApiSchema<'ProjectPackageInstallRequest'>;
export type OpenApiSaveProjectFileFromSessionRequest = ApiSchema<'SaveProjectFileFromSessionRequest'>;
export type OpenApiImportProjectFileRequest = ApiSchema<'ImportProjectFileRequest'>;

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

export interface ApiSkillCatalog {
  builtin_skills: ApiSkillItem[];
  user_skills: ApiSkillItem[];
  catalog_error?: string;
}

export interface ApiSkillItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  category: string;
  enabled: boolean;
  source: 'builtin' | 'custom';
  aliases?: string[];
  license?: { declaration?: string | null; status?: string };
  author?: string;
  provenance?: string | null;
  provenance_status?: 'recorded' | 'content_changed' | 'unrecorded';
  scope?: string;
  requirements?: string;
  version?: string | null;
  test_status?: string;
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

export interface ProjectPackageInstallStreamEvent {
  type: 'install_started' | 'install_stdout' | 'install_stderr' | 'install_completed' | 'error' | string;
  content?: string | null;
  metadata?: Record<string, unknown> | null;
}

export interface SessionDetail extends SessionSummary {
  messages?: ApiMessage[];
}

export interface ApiMessage {
  run_id?: string | null;
  has_report?: boolean;
  can_retry?: boolean;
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

export interface MessageStreamHandler {
  (event: ApiAgentEvent): void;
  onRunId?: (runId: string) => void;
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
    engine?: 'native';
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

export type ScientistSignoffResponse = {
  status: string;
  signoff: ScientistSignoffState;
  report: ScientificReportState;
  warnings?: string[];
};
