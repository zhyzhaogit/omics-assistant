export type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'failed';

export type ExecutionMode = 'run' | 'plan';

export type PlanApprovalAction = 'approve' | 'edit_and_resume' | 'reject';

export type PlanApprovalKind = 'plan' | 'package_install';

export type PackageEcosystem = 'python' | 'r';

export type PackageSource = 'pypi' | 'cran' | 'bioconductor';

export interface PackageInstallRequestPayload {
  ecosystem: PackageEcosystem;
  packages: string[];
  source?: PackageSource | null;
  reason?: string | null;
  env_id?: string | null;
}

export type StudyModality =
  | 'bulk_rna_seq'
  | 'single_cell'
  | 'clinical_survival'
  | 'metabolomics'
  | 'proteomics'
  | 'spatial'
  | 'epigenomics'
  | 'genomics'
  | 'unspecified';

export interface StudyDesignContext {
  modality: StudyModality;
  organism?: string | null;
  matrix_file_id: string;
  metadata_file_id: string;
  condition_col: string;
  contrast: [string, string];
  subject_col?: string | null;
  covariates: string[];
}

export interface AgentEvent {
  type: string;
  session_id?: string;
  run_id?: string;
  sequence?: number;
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
  | {
      status: 'pending';
      approvalId: string;
      runId: string;
      planId?: string;
      summary: string;
      inspectionSummary?: string;
      steps: PlanApprovalStep[];
      executionMode?: ExecutionMode;
      approvalKind?: PlanApprovalKind;
      packageRequest?: PackageInstallRequestPayload;
      createdAt?: string;
      expiresAt?: string;
    }
  | {
      status: 'approved';
      approvalId?: string;
      runId: string;
      action?: 'approve' | 'edit_and_resume';
      feedback?: string;
    }
  | {
      status: 'rejected';
      approvalId?: string;
      runId: string;
      reason?: string;
      feedback?: string;
    }
  | { status: 'expired'; approvalId?: string; runId: string; reason?: string }
  | { status: 'cancelled'; approvalId?: string; runId: string; reason?: string };

export interface RunUsageTelemetry {
  runId?: string;
  generateCalls: number;
  inputTokens: number;
  outputTokens: number;
  totalTokens: number;
  lastInputTokens?: number;
  executionCount: number;
  executionFailures: number;
  selfHealRecovered: boolean;
  selfHealCount: number;
}

export interface SessionTelemetry {
  generateCalls: number;
  inputTokens: number;
  outputTokens: number;
  totalTokens: number;
  executionCount: number;
  executionFailures: number;
  selfHealRecovered: boolean;
  selfHealCount: number;
  lastRunUsage: RunUsageTelemetry | null;
}

export interface StopProofReceipt {
  runId: string;
  cancelledBy: string;
  accepted: boolean;
  terminated: boolean;
  namespaceReset: boolean;
  summary?: string;
  timestamp?: string;
}

export interface TraceRecord {
  id: string;
  title: string;
  status: TaskStatus;
  duration: string;
  durationMs?: number | null;
  startedAt?: string;
  completedAt?: string;
  details: string;
  stepId?: string;
  toolCallId?: string;
  actionId?: string;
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
  sourceTraceIds?: string[];
  stopProof?: StopProofReceipt;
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
  sha256?: string;
}

export interface ResearchContractState {
  session_id?: string;
  project_id?: string;
  primary_question: string;
  study_type?: string;
  modality?: StudyModality;
  experimental_unit?: string;
  comparison?: string;
  minimum_replicates_per_group?: number;
  inference_level?: string;
  forbidden_claim_types?: string[];
  decision_rights?: Record<string, string>;
  required_validation?: string[];
  organism?: string | null;
  matrix_file_id?: string;
  metadata_file_id?: string;
  condition_col?: string;
  contrast?: [string, string];
  subject_col?: string | null;
  covariates?: string[];
  design_input_hashes?: Record<string, string>;
  design_input_paths?: Record<string, string>;
  design_confirmed_at?: string;
}

export interface ValidationResultState {
  gate_type: 'computational' | 'statistical' | 'biological' | 'claim';
  check_name: string;
  passed: boolean;
  severity: 'HARD_FAIL' | 'WARN' | 'INFO';
  message: string;
  details?: Record<string, unknown>;
}

export interface ResultProvenanceState {
  execution_id: string;
  runner_backend: string;
  image?: string;
  image_digest?: string;
  code_hash?: string;
  input_hashes?: Record<string, string>;
  output_artifacts?: Array<{
    artifact_id?: string;
    filename: string;
    sha256: string;
    size_bytes?: number;
  }>;
  parameters?: Record<string, unknown>;
  duration_seconds?: number;
  exit_code?: number;
  executed_at?: string;
  host_info?: Record<string, unknown>;
}

export interface MethodologicalEvidenceState {
  id: string;
  hierarchy:
    | 'STATISTICAL_THEOREM'
    | 'CONSORTIUM_STANDARD'
    | 'PEER_REVIEWED_METHOD'
    | 'SOFTWARE_IMPLEMENTATION'
    | 'COMMUNITY_BEST_PRACTICE'
    | string;
  title: string;
  authors?: string[];
  source: string;
  year?: number;
  doi?: string;
  pmid?: string;
  statistical_hypothesis: string;
  methodology_statement: string;
  url?: string;
  confidence?: number;
}

export interface BiologicalEvidenceState {
  id: string;
  hierarchy:
    | 'IN_VIVO_VALIDATION'
    | 'IN_VITRO_ASSAY'
    | 'HIGH_THROUGHPUT_SCREEN'
    | 'CLINICAL_COHORT'
    | 'PATHWAY_ANNOTATION'
    | 'LITERATURE_ASSOCIATION'
    | 'BIOINFORMATIC_PREDICTION'
    | string;
  gene_or_feature: string;
  biological_context: string;
  title: string;
  authors?: string[];
  source: string;
  year?: number;
  doi?: string;
  pmid?: string;
  findings_summary: string;
  validation_statement: string;
  url?: string;
  confidence?: number;
}

export interface ClaimState {
  claim_id: string;
  session_id?: string;
  statement: string;
  claim_type: string;
  status?: string;
  confidence: string;
  provenance?: ResultProvenanceState;
  methodological_evidence?: MethodologicalEvidenceState[];
  biological_evidence?: BiologicalEvidenceState[];
  supporting_artifacts?: string[];
  effect_summary: Record<string, unknown>;
  limitations: string[];
  allowed_inference: string;
}

export interface CitationState {
  source: string;
  citation_id: string;
  title: string;
  authors?: string[];
  year?: number;
  doi?: string;
  pmid?: string;
  url?: string;
  snippet?: string;
}

export interface ResearchBriefState {
  brief_id: string;
  session_id?: string;
  title: string;
  research_question: string;
  modality: string;
  background_summary: string;
  methodological_recommendations: string[];
  biological_prior_hypotheses: string[];
  key_citations: CitationState[];
  risk_assessment: 'LOW' | 'MODERATE' | 'HIGH' | string;
  created_at?: string;
}

export interface CriticFindingState {
  finding_id: string;
  severity: 'CRITICAL' | 'HIGH' | 'MODERATE' | 'LOW' | 'INFO' | string;
  category: string;
  target_gene_or_claim: string;
  description: string;
  recommendation: string;
}

export interface CriticReviewState {
  review_id: string;
  session_id?: string;
  verdict: 'APPROVED' | 'APPROVED_WITH_WARNINGS' | 'REVISE_REQUIRED' | 'MANDATORY_HUMAN_CHECKPOINT' | string;
  summary: string;
  findings: CriticFindingState[];
  risk_score: number;
  reviewed_at?: string;
}

export interface ScientistSignoffState {
  signoff_id: string;
  run_id: string;
  session_id: string;
  signer_name: string;
  signer_role?: string | null;
  decision?: string | null;
  review_notes?: string;
  signature_hash: string;
  signed_at: string;
}

export interface ScientificReportState {
  governance?: GovernanceState;
  report_id: string;
  run_id: string;
  session_id: string;
  offline_verification_scope?: string | null;
  title: string;
  abstract: string;
  markdown_content: string;
  signoff?: ScientistSignoffState | null;
  generated_at?: string;
}

export interface GovernanceState {
  analysis_run_id?: string | null;
  analysis_contract?: ResearchContractState | null;
  contract: ResearchContractState | null;
  manifest: Record<string, unknown> | null;
  validation_results?: ValidationResultState[];
  validationResults?: ValidationResultState[];
  claims: ClaimState[];
  evidences?: Array<MethodologicalEvidenceState | BiologicalEvidenceState>;
  research_brief?: ResearchBriefState | null;
  critic_review?: CriticReviewState | null;
  signoff?: ScientistSignoffState | null;
}

export function normalizeTaskStatus(status: string | undefined | null): TaskStatus {
  if (status === 'completed') return 'completed';
  if (status === 'in_progress' || status === 'running') return 'in_progress';
  if (status === 'failed' || status === 'error') return 'failed';
  return 'pending';
}

export function normalizeAgentEvent(value: unknown): AgentEvent {
  if (!value || typeof value !== 'object')
    return { type: 'trace', content: 'Unknown event payload.', metadata: { raw: String(value) } };
  const record = value as Record<string, unknown>;
  const metadata =
    record.metadata && typeof record.metadata === 'object' && !Array.isArray(record.metadata)
      ? (record.metadata as Record<string, unknown>)
      : null;
  return {
    type: typeof record.type === 'string' && record.type ? record.type : 'trace',
    session_id: typeof record.session_id === 'string' ? record.session_id : undefined,
    run_id: typeof record.run_id === 'string' ? record.run_id : undefined,
    sequence:
      typeof record.sequence === 'number' && Number.isInteger(record.sequence) && record.sequence >= 0
        ? record.sequence
        : undefined,
    content: typeof record.content === 'string' ? record.content : record.content === null ? null : undefined,
    metadata,
    timestamp: typeof record.timestamp === 'string' ? record.timestamp : undefined,
  };
}
