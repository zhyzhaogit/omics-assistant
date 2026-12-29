import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Database,
  Download,
  FileCheck2,
  FileText,
  Fingerprint,
  FlaskConical,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import type { ClaimState, GovernanceState, ValidationResultState } from '../../domain/agentEvents';
import { formatCheckName } from '../../domain/qualityChecks';
import type { ScientistSignoffRequest } from '../../api/types';
import { fusionClient, type ValidationPrimersResponse } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { resolveArtifactReference } from '../../store/reducers/artifactReducer';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { MarkdownRenderer } from '../markdown/MarkdownRenderer';
import { extractGovernanceCaveats } from './GovernanceCaveatBanner';

interface ParsedManifestSummary {
  sampleCount: number | null;
  featureCount: number | null;
  groups: Array<{ name: string; count: number }>;
  fileHashes: Array<{ filename: string; sha256: string }>;
  modality: string | null;
  organism: string | null;
}

const MODALITY_LABELS: Record<string, { zh: string; en: string }> = {
  bulk_rna_seq: { zh: 'Bulk RNA-seq 转录组', en: 'Bulk RNA-seq' },
  single_cell: { zh: '单细胞转录组 (scRNA-seq)', en: 'Single-cell RNA-seq' },
  single_cell_rna_seq: { zh: '单细胞转录组 (scRNA-seq)', en: 'Single-cell RNA-seq' },
  clinical_survival: { zh: '临床队列生存分析', en: 'Clinical cohort survival' },
  proteomics: { zh: '蛋白质组学', en: 'Proteomics' },
  metabolomics: { zh: '代谢组学', en: 'Metabolomics' },
  spatial: { zh: '空间组学', en: 'Spatial Omics' },
  epigenomics: { zh: '表观组学', en: 'Epigenomics' },
  genomics: { zh: '基因组学', en: 'Genomics' },
};

const INFERENCE_LABELS: Record<string, { zh: string; en: string }> = {
  exploratory: { zh: '探索性分析', en: 'Exploratory' },
  associative: { zh: '相关性推断', en: 'Associative' },
  confirmatory: { zh: '验证性分析', en: 'Confirmatory' },
};

const GATE_TYPE_LABELS: Record<string, { zh: string; en: string }> = {
  computational: { zh: '计算校验', en: 'Compute' },
  statistical: { zh: '统计校验', en: 'Statistics' },
  biological: { zh: '生物学校验', en: 'Biology' },
  claim: { zh: '结论约束', en: 'Claim' },
};

function isMeaningfulValue(value?: string | null): value is string {
  if (!value) return false;
  const trimmed = value.trim();
  if (!trimmed) return false;
  return trimmed.toLowerCase() !== 'unspecified' && trimmed.toLowerCase() !== 'unknown';
}

function cleanPrimaryQuestion(raw?: string | null): string {
  if (!raw) return '';
  return raw.replace(/^[\s│|]+/, '').trim();
}

function formatModality(value: string, isZh: boolean): string {
  const mapped = MODALITY_LABELS[value.toLowerCase()];
  if (mapped) return isZh ? mapped.zh : mapped.en;
  return value;
}

function formatInferenceLevel(value: string, isZh: boolean): string {
  const mapped = INFERENCE_LABELS[value.toLowerCase()];
  if (mapped) return isZh ? mapped.zh : mapped.en;
  return value;
}

function formatGateType(gateType: string, isZh: boolean): string {
  const mapped = GATE_TYPE_LABELS[gateType.toLowerCase()];
  if (mapped) return isZh ? mapped.zh : mapped.en;
  return gateType;
}

function isValidationNotRun(check: ValidationResultState): boolean {
  const status =
    check.details && typeof check.details.status === 'string' ? check.details.status.trim().toUpperCase() : '';
  return status === 'NOT_RUN';
}

function getValidationResults(governance: GovernanceState | null | undefined): ValidationResultState[] {
  if (!governance) return [];
  if (Array.isArray(governance.validation_results) && governance.validation_results.length > 0) {
    return governance.validation_results;
  }
  if (Array.isArray(governance.validationResults) && governance.validationResults.length > 0) {
    return governance.validationResults;
  }
  return [];
}

function parseManifest(manifest: Record<string, unknown> | null | undefined): ParsedManifestSummary | null {
  if (!manifest || typeof manifest !== 'object') return null;

  const sampleCount =
    typeof manifest.sample_count === 'number' && Number.isFinite(manifest.sample_count) && manifest.sample_count > 0
      ? manifest.sample_count
      : null;
  const featureCount =
    typeof manifest.feature_count === 'number' && Number.isFinite(manifest.feature_count) && manifest.feature_count > 0
      ? manifest.feature_count
      : null;

  const groups: Array<{ name: string; count: number }> = [];
  if (manifest.groups && typeof manifest.groups === 'object' && !Array.isArray(manifest.groups)) {
    for (const [name, rawCount] of Object.entries(manifest.groups as Record<string, unknown>)) {
      const count = typeof rawCount === 'number' ? rawCount : Number(rawCount);
      if (name && Number.isFinite(count)) {
        groups.push({ name, count });
      }
    }
  }

  const fileHashes: Array<{ filename: string; sha256: string }> = [];
  if (manifest.file_hashes && typeof manifest.file_hashes === 'object' && !Array.isArray(manifest.file_hashes)) {
    for (const [filename, hash] of Object.entries(manifest.file_hashes as Record<string, unknown>)) {
      if (filename && typeof hash === 'string' && hash.trim()) {
        fileHashes.push({ filename, sha256: hash.trim() });
      }
    }
  }

  const modality =
    typeof manifest.modality === 'string' && isMeaningfulValue(manifest.modality) ? manifest.modality : null;
  const organism =
    typeof manifest.organism === 'string' && isMeaningfulValue(manifest.organism) ? manifest.organism : null;

  if (sampleCount === null && featureCount === null && groups.length === 0 && fileHashes.length === 0) {
    return null;
  }

  return {
    sampleCount,
    featureCount,
    groups,
    fileHashes,
    modality,
    organism,
  };
}

/**
 * True only when the session has meaningful analytical evidence worth surfacing
 * (executed quality checks, caveats, claims, critic review, or a populated dataset/file manifest).
 * Keeps fresh or chat-only sessions completely free of idle governance UI noise.
 */
export function hasScientificReportEvidence(governance: GovernanceState | null | undefined): boolean {
  if (!governance) return false;
  if (governance.signoff) return true;
  if (governance.critic_review) return true;
  if (governance.research_brief) return true;
  if (Array.isArray(governance.claims) && governance.claims.length > 0) return true;
  if (extractGovernanceCaveats(governance).hasCaveats) return true;
  const validations = getValidationResults(governance);
  if (validations.some((item) => !isValidationNotRun(item))) return true;
  if (parseManifest(governance.manifest) !== null) return true;
  return false;
}

function verdictBadgeTone(verdict: string): string {
  const normalized = verdict.trim().toUpperCase();
  if (normalized === 'APPROVED') {
    return 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
  }
  if (normalized === 'REVISE_REQUIRED' || normalized === 'MANDATORY_HUMAN_CHECKPOINT') {
    return 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300';
  }
  return 'border-amber-500/30 bg-amber-500/15 text-amber-800 dark:text-amber-300';
}

function formatTimestamp(value?: string | null): string {
  if (!value) return '';
  const parsed = Date.parse(value);
  if (Number.isNaN(parsed)) return value;
  return new Date(parsed).toLocaleString();
}

function SessionValidationReview({ sessionId }: { sessionId: string }) {
  const { locale, t } = useI18n();
  const isZh = locale === 'zh';
  const [response, setResponse] = useState<ValidationPrimersResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState('');

  useEffect(() => {
    let cancelled = false;
    void fusionClient
      .getValidationPrimers(sessionId)
      .then((result) => {
        if (!cancelled) setResponse(result);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const records =
    response?.status === 'READY' && Array.isArray(response.targets)
      ? response.targets.filter(
          (record) =>
            (!record?.status || record.status === 'READY') &&
            typeof record?.gene === 'string' &&
            record.gene.trim() &&
            typeof record.refseq_accession === 'string' &&
            record.refseq_accession.trim(),
        )
      : [];
  const matches = records.filter((record) => record.gene.toLowerCase().includes(filter.trim().toLowerCase()));

  function reviewMessage() {
    if (failed)
      return isZh
        ? '无法加载会话验证记录。请刷新报告重试。'
        : 'Could not load validation records. Refresh the report to retry.';
    if (!response) return t('commonLoading');
    if (records.length)
      return isZh
        ? '以下是会话中已有的候选记录，实验验证状态未确认。'
        : 'Saved session candidates for research review. Experimental validation is unconfirmed.';
    switch (response.status) {
      case 'NOT_RUN':
        return isZh ? '本会话未记录验证候选项。' : 'No validation candidates were recorded in this session.';
      case 'NOT_FOUND':
        return isZh ? '未找到匹配的验证候选项。' : 'No matching validation candidates found.';
      case 'INVALID':
        return isZh ? '验证记录无效或格式不受支持。' : 'The validation record is invalid or unsupported.';
      default:
        return isZh ? '没有可供复核的验证候选项。' : 'No validation candidates available for review.';
    }
  }

  return (
    <section
      data-testid="report-validation-review"
      className="space-y-2 rounded-xl border border-border/20 bg-card p-4"
    >
      <h3 className="text-[12.5px] font-semibold">{isZh ? '会话验证记录复核' : 'Session validation review'}</h3>
      <p role="status" className="text-xs text-muted-foreground">
        {reviewMessage()}
      </p>
      {records.length > 0 && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="break-all font-mono text-[11px] text-muted-foreground">{response?.source}</span>
            <input
              type="search"
              value={filter}
              onChange={(event) => setFilter(event.currentTarget.value)}
              aria-label={isZh ? '按基因筛选' : 'Filter by gene'}
              placeholder={isZh ? '按基因筛选' : 'Filter by gene'}
              className="h-8 w-36 rounded-md border border-border/25 bg-background px-2 text-xs focus-visible:ring-2 focus-visible:ring-primary"
            />
          </div>
          <ul className="space-y-1 text-xs">
            {matches.map((record, index) => (
              <li key={index} className="flex flex-wrap gap-2 break-all rounded-lg bg-sidebar/35 p-2 font-mono">
                <strong>{record.gene}</strong>
                <span>{record.refseq_accession}</span>
              </li>
            ))}
          </ul>
          {!matches.length && <p role="status">{isZh ? '没有匹配的记录。' : 'No matching records.'}</p>}
        </>
      )}
    </section>
  );
}

type ReviewDecision = ScientistSignoffRequest['decision'] | '';

function offlineCheckLabel(scope: string | null | undefined, isZh: boolean) {
  switch (scope) {
    case 'kaplan_meier/v1':
      return isZh ? 'KM 风险表、曲线数值和中位生存时间' : 'KM risk table, curve values and median survival';
    case 'clinical_survival_cox_km/cohort_baseline_summary.csv':
      return isZh ? '临床基线汇总' : 'clinical baseline summary';
    case 'dual_engine_consensus_deg/consensus_metrics.json':
      return isZh ? '双引擎一致性指标' : 'dual-engine agreement metrics';
    default:
      return null;
  }
}

export function ScientificReportPanel({ onBack, runId: runIdProp }: { onBack: () => void; runId?: string }) {
  const { locale, t } = useI18n();
  const isZh = locale === 'zh';

  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const sessionGovernance = useOmicsStore((state) => state.governance);
  const effectiveRunId = runIdProp ?? sessionGovernance?.analysis_run_id ?? undefined;
  const report = useOmicsStore((state) => {
    const current = state.scientificReport;
    if (current?.session_id !== activeSessionId || (effectiveRunId && current?.run_id !== effectiveRunId)) return null;
    return current;
  });
  const governance =
    report?.governance && report.governance.analysis_run_id === report.run_id
      ? report.governance
      : runIdProp && sessionGovernance?.analysis_run_id !== runIdProp
        ? null
        : sessionGovernance;
  const demoRun = useOmicsStore(
    (state) => state.runs.find((run) => run.id === (effectiveRunId ?? report?.run_id))?.useDemoCohort,
  );
  const isLoadingReport = useOmicsStore((state) => state.isLoadingScientificReport);
  const loadScientificReport = useOmicsStore((state) => state.loadScientificReport);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const submitScientistSignoff = useOmicsStore((state) => state.submitScientistSignoff);
  const previewArtifactByName = useOmicsStore((state) => state.previewArtifactByName);
  const sessionArtifacts = useOmicsStore((state) => state.artifacts);
  const pushToast = useUiStore((state) => state.pushToast);

  const handleOpenArtifactByName = async (filename: string) => {
    const found = await previewArtifactByName(filename, report?.run_id ?? effectiveRunId);
    if (!found) pushToast(t('artifactReferenceUnresolved'), 'info');
  };

  const [showNotRunChecks, setShowNotRunChecks] = useState(false);
  const [showRawMarkdown, setShowRawMarkdown] = useState(false);
  const [signerName, setSignerName] = useState('');
  const [signerRole, setSignerRole] = useState('');
  const [signoffDecision, setSignoffDecision] = useState<ReviewDecision>('');
  const [reviewNotes, setReviewNotes] = useState('');
  const [isSubmittingSignoff, setIsSubmittingSignoff] = useState(false);
  const signoffRequest = useRef<Promise<unknown> | null>(null);
  const [signoffError, setSignoffError] = useState<string | null>(null);
  const [copiedHash, setCopiedHash] = useState(false);
  const [refreshIndex, setRefreshIndex] = useState(0);

  useEffect(() => {
    setShowNotRunChecks(false);
    setShowRawMarkdown(false);
    if (!activeSessionId) return;
    void loadScientificReport(effectiveRunId);
  }, [activeSessionId, effectiveRunId, loadScientificReport]);

  const contract = governance?.analysis_contract ?? governance?.contract ?? null;
  const manifestSummary = useMemo(() => parseManifest(governance?.manifest), [governance?.manifest]);
  const allValidations = useMemo(() => getValidationResults(governance), [governance]);
  const executedValidations = useMemo(
    () => allValidations.filter((item) => !isValidationNotRun(item)),
    [allValidations],
  );
  const notRunValidations = useMemo(() => allValidations.filter((item) => isValidationNotRun(item)), [allValidations]);
  const claims: ClaimState[] = useMemo(
    () => (Array.isArray(governance?.claims) ? governance.claims : []),
    [governance],
  );
  const criticReview = governance?.critic_review ?? null;
  const caveats = useMemo(() => extractGovernanceCaveats(governance), [governance]);

  const resolvedRunId = report?.run_id ?? effectiveRunId ?? '';
  const offlineCheck = offlineCheckLabel(report?.offline_verification_scope, isZh);
  const unrecorded = isZh ? '未记录' : 'Not recorded';
  useEffect(() => {
    setSignerName('');
    setSignerRole('');
    setSignoffDecision('');
    setReviewNotes('');
    setSignoffError(null);
    setCopiedHash(false);
    setIsSubmittingSignoff(false);
    return () => {
      signoffRequest.current = null;
    };
  }, [activeSessionId, resolvedRunId]);

  const candidateSignoff = report?.signoff ?? governance?.signoff ?? null;
  const activeSignoff =
    candidateSignoff && candidateSignoff.session_id === activeSessionId && candidateSignoff.run_id === resolvedRunId
      ? candidateSignoff
      : null;

  const handleSignoffSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanSigner = signerName.trim();
    if (!cleanSigner || !signerRole.trim() || !signoffDecision || !resolvedRunId || isSubmittingSignoff) return;
    setIsSubmittingSignoff(true);
    setSignoffError(null);
    const request = submitScientistSignoff({
      run_id: resolvedRunId,
      signer_name: cleanSigner,
      signer_role: signerRole.trim(),
      decision: signoffDecision,
      review_notes: reviewNotes.trim() || undefined,
    });
    signoffRequest.current = request;
    try {
      await request;
      if (signoffRequest.current !== request) return;
      pushToast(isZh ? '已记录人工复核决定' : 'Review decision recorded', 'success');
    } catch (err) {
      if (signoffRequest.current !== request) return;
      setSignoffError(err instanceof Error ? err.message : String(err));
    } finally {
      if (signoffRequest.current === request) {
        signoffRequest.current = null;
        setIsSubmittingSignoff(false);
      }
    }
  };

  const handleCopySignatureHash = async (hash: string) => {
    try {
      await navigator.clipboard.writeText(hash);
      setCopiedHash(true);
      window.setTimeout(() => setCopiedHash(false), 1800);
    } catch {
      // Ignore clipboard failures in restricted test/browser contexts
    }
  };
  const passedCount = executedValidations.filter((item) => item.passed && item.severity === 'INFO').length;
  const primaryQuestion = cleanPrimaryQuestion(contract?.primary_question);
  const resolvedModality = isMeaningfulValue(contract?.modality)
    ? contract.modality
    : (manifestSummary?.modality ?? null);
  const resolvedComparison = isMeaningfulValue(contract?.comparison) ? contract.comparison : null;
  const resolvedExperimentalUnit = isMeaningfulValue(contract?.experimental_unit) ? contract.experimental_unit : null;
  const resolvedInference = isMeaningfulValue(contract?.inference_level) ? contract.inference_level : null;

  const hasDatasetMetrics = Boolean(
    manifestSummary &&
      (manifestSummary.sampleCount !== null ||
        manifestSummary.featureCount !== null ||
        manifestSummary.groups.length > 0),
  );

  const hasStructuredContent = Boolean(
    primaryQuestion ||
      hasDatasetMetrics ||
      executedValidations.length > 0 ||
      claims.length > 0 ||
      criticReview ||
      caveats.hasCaveats,
  );

  return (
    <section
      data-testid="scientific-report-panel"
      className="flex h-full min-h-0 flex-col bg-background text-[13px] text-foreground"
    >
      {/* Sticky Editorial Header */}
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/20 bg-sidebar/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            data-testid="scientific-report-back-button"
            onClick={onBack}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border/25 bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent cursor-pointer"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{isZh ? '返回列表' : 'Back'}</span>
          </button>
          <div className="flex min-w-0 items-center gap-1.5">
            <FileCheck2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <h2 className="truncate text-[13.5px] font-semibold text-foreground">
              {isZh ? '分析报告与溯源' : 'Analysis Report & Provenance'}
            </h2>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {resolvedRunId ? (
            <span
              title={resolvedRunId}
              className="hidden sm:inline-block rounded-md border border-border/20 bg-card px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground"
            >
              #{resolvedRunId.slice(-8)}
            </span>
          ) : null}
          {activeSessionId ? (
            <button
              type="button"
              data-testid="scientific-report-refresh"
              aria-label={isZh ? '刷新分析报告' : 'Refresh report'}
              title={isZh ? '刷新分析报告' : 'Refresh report'}
              disabled={isLoadingReport}
              onClick={() => {
                setRefreshIndex((value) => value + 1);
                void loadScientificReport(effectiveRunId);
              }}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border/25 bg-card text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoadingReport ? 'animate-spin' : ''}`} />
            </button>
          ) : null}
          {activeSessionId && resolvedRunId ? (
            <button
              type="button"
              data-testid="scientific-report-export-dossier"
              disabled={isExportingDossier}
              onClick={() => void exportDossier(resolvedRunId || undefined)}
              title={isZh ? '导出研究卷宗 ZIP' : 'Export research dossier ZIP'}
              className="inline-flex items-center gap-1.5 rounded-md border border-border/25 bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50 cursor-pointer"
            >
              {isExportingDossier ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              <span>{isZh ? '导出卷宗' : 'Export Dossier'}</span>
            </button>
          ) : null}
        </div>
      </header>

      {/* Scrollable Body */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {report && (
          <p
            data-testid="offline-verification-scope"
            className="break-words text-xs leading-relaxed text-muted-foreground"
          >
            {offlineCheck
              ? isZh
                ? `可离线复核的范围为${offlineCheck}，不含模型全量重拟合。请导出 ZIP 后运行离线复核。`
                : `Offline checks cover the ${offlineCheck} and exclude full model refitting. Export the ZIP and run the offline verifier.`
              : isZh
                ? 'ZIP 仅供归档，暂无对应的离线复核项。'
                : 'The ZIP is for archiving only. No offline check applies.'}
          </p>
        )}
        {demoRun && (
          <p className="rounded-lg border border-hairline bg-sidebar/60 px-3 py-2 text-xs font-medium">
            {isZh ? '演示报告 · 本次运行使用模拟数据。' : 'Demo report · This run used synthetic data.'}
          </p>
        )}
        {/* 1. Study Design & Dataset Overview */}
        {contract || manifestSummary ? (
          <div data-testid="report-methods-card" className="rounded-xl border border-border/20 bg-sidebar/40 p-4">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                <FlaskConical className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                <span>{isZh ? '分析概览与实验设计' : 'Analysis Overview & Design'}</span>
              </div>
              {report?.generated_at ? (
                <span className="font-mono text-[11px] text-muted-foreground">
                  {formatTimestamp(report.generated_at)}
                </span>
              ) : null}
            </div>

            {primaryQuestion ? (
              <p className="mb-3 text-[13px] leading-relaxed text-foreground">{primaryQuestion}</p>
            ) : null}

            {/* Dataset Metric Pills */}
            {hasDatasetMetrics && manifestSummary ? (
              <div
                data-testid="report-dataset-summary"
                className="mb-3 flex flex-wrap items-center gap-2 border-t border-border/15 pt-3"
              >
                <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-muted-foreground mr-1">
                  <Database className="h-3.5 w-3.5 text-muted-foreground" />
                  <span>{isZh ? '数据维度' : 'Dataset'}</span>
                </div>
                {manifestSummary.sampleCount !== null ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? '样本' : 'Samples'}{' '}
                    <strong className="font-mono text-foreground">{manifestSummary.sampleCount}</strong>
                  </span>
                ) : null}
                {manifestSummary.featureCount !== null ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? '特征' : 'Features'}{' '}
                    <strong className="font-mono text-foreground">{manifestSummary.featureCount}</strong>
                  </span>
                ) : null}
                {manifestSummary.groups.length > 0 ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? '分组：' : 'Groups: '}
                    {manifestSummary.groups.map((group, idx) => (
                      <span key={group.name} className="font-mono text-foreground">
                        {idx > 0 ? ' · ' : ''}
                        {group.name} ({group.count})
                      </span>
                    ))}
                  </span>
                ) : null}
              </div>
            ) : null}

            {/* Only display non-unspecified contract metadata */}
            {resolvedModality || resolvedInference || resolvedComparison || resolvedExperimentalUnit ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 border-t border-border/15 pt-3 text-[12px]">
                {resolvedModality ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? '组学模态' : 'Modality'}</dt>
                    <dd className="font-medium text-foreground">{formatModality(resolvedModality, isZh)}</dd>
                  </div>
                ) : null}
                {resolvedInference ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? '推断边界' : 'Inference Level'}</dt>
                    <dd className="font-medium text-foreground">{formatInferenceLevel(resolvedInference, isZh)}</dd>
                  </div>
                ) : null}
                {resolvedComparison ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? '对比设计' : 'Comparison'}</dt>
                    <dd className="font-mono text-foreground">{resolvedComparison}</dd>
                  </div>
                ) : null}
                {resolvedExperimentalUnit ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? '实验单元' : 'Experimental Unit'}</dt>
                    <dd className="font-mono text-foreground">{resolvedExperimentalUnit}</dd>
                  </div>
                ) : null}
              </dl>
            ) : null}
          </div>
        ) : null}

        {/* 2. Statistical Review & Caveats (Only when real caveats or critic review exist) */}
        {criticReview || caveats.hasCaveats ? (
          <div
            data-testid="report-caveats-section"
            className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4"
          >
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                <span>{isZh ? '统计假设审查与局限' : 'Statistical Review & Caveats'}</span>
              </div>
              {criticReview?.verdict ? (
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono text-[10.5px] font-semibold ${verdictBadgeTone(
                    criticReview.verdict,
                  )}`}
                >
                  {criticReview.verdict}
                </span>
              ) : null}
            </div>
            {criticReview?.summary ? (
              <p className="mb-2.5 text-[12.5px] leading-relaxed text-foreground/85">{criticReview.summary}</p>
            ) : null}
            {criticReview?.findings && criticReview.findings.length > 0 ? (
              <ul className="space-y-2">
                {criticReview.findings.map((finding, idx) => (
                  <li
                    key={finding.finding_id || idx}
                    className="rounded-lg border border-border/20 bg-card px-3 py-2.5 text-[12px]"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-800 dark:text-amber-300">
                        {finding.severity}
                      </span>
                      <span className="font-medium text-foreground">
                        {finding.target_gene_or_claim || finding.category}
                      </span>
                    </div>
                    <p className="mt-1 text-[12px] text-muted-foreground">{finding.description}</p>
                    {finding.recommendation ? (
                      <p className="mt-1 text-[12px] text-emerald-700 dark:text-emerald-300">
                        {isZh ? '建议：' : 'Recommendation: '}
                        {finding.recommendation}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {/* 3. Executed Quality Checks (NOT_RUN collapsed quietly instead of spamming cards/tables) */}
        {executedValidations.length > 0 || notRunValidations.length > 0 ? (
          <div data-testid="report-quality-gates" className="rounded-xl border border-border/20 bg-card p-4">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-semibold text-foreground">
                {isZh ? '确定性质控核验' : 'Deterministic Quality Checks'}
              </span>
              {executedValidations.length > 0 ? (
                <span className="rounded-full bg-muted px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                  {passedCount}/{executedValidations.length} {isZh ? '通过' : 'passed'}
                </span>
              ) : (
                <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                  {isZh ? '未执行' : 'Not run'}
                </span>
              )}
            </div>

            {executedValidations.length > 0 ? (
              <ul className="space-y-2">
                {executedValidations.map((check, index) => {
                  const sev = String(check.severity ?? '').toUpperCase();
                  const isFail = sev === 'HARD_FAIL' || (!check.passed && sev !== 'WARN' && sev !== 'INFO');
                  const isWarn = !isFail && (sev === 'WARN' || !check.passed);
                  return (
                    <li
                      key={`${check.gate_type}-${check.check_name}-${index}`}
                      className="flex items-start gap-2.5 rounded-lg border border-border/15 bg-sidebar/35 px-3 py-2.5 text-[12px]"
                    >
                      {isFail ? (
                        <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400" />
                      ) : isWarn ? (
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
                      ) : (
                        <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-medium text-foreground">{formatCheckName(check.check_name, isZh)}</span>
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[10.5px] text-muted-foreground">
                            {formatGateType(check.gate_type, isZh)}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10.5px] font-medium ${
                              isFail
                                ? 'bg-rose-500/15 text-rose-700 dark:text-rose-300'
                                : isWarn
                                  ? 'bg-amber-500/15 text-amber-800 dark:text-amber-300'
                                  : 'bg-emerald-500/15 text-emerald-800 dark:text-emerald-300'
                            }`}
                          >
                            {isFail
                              ? isZh
                                ? '未通过'
                                : 'Failed'
                              : isWarn
                                ? isZh
                                  ? '需留意'
                                  : 'Warning'
                                : isZh
                                  ? '通过'
                                  : 'Passed'}
                          </span>
                        </div>
                        {check.message ? (
                          <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">{check.message}</p>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-[12px] leading-relaxed text-muted-foreground">
                {isZh ? '本次运行没有已执行的质控检查记录。' : 'No executed quality checks were recorded for this run.'}
              </p>
            )}

            {notRunValidations.length > 0 ? (
              <div className="mt-2.5 border-t border-border/15 pt-2">
                <button
                  type="button"
                  data-testid="toggle-not-run-checks"
                  aria-expanded={showNotRunChecks}
                  onClick={() => setShowNotRunChecks((v) => !v)}
                  className="inline-flex items-center gap-1 text-[11.5px] text-muted-foreground transition hover:text-foreground cursor-pointer"
                >
                  {showNotRunChecks ? (
                    <ChevronDown className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5" />
                  )}
                  <span>
                    {isZh
                      ? `另有 ${notRunValidations.length} 项专项门禁未触发`
                      : `${notRunValidations.length} optional gate(s) not triggered`}
                  </span>
                </button>
                {showNotRunChecks ? (
                  <ul className="mt-2 space-y-1.5">
                    {notRunValidations.map((check, index) => (
                      <li
                        key={`notrun-${check.check_name}-${index}`}
                        className="rounded-lg border border-border/15 bg-sidebar/30 px-3 py-2 text-[11.5px] text-muted-foreground"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-medium text-foreground/85">
                            {formatCheckName(check.check_name, isZh)}
                          </span>
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                            {isZh ? '未触发' : 'Not run'}
                          </span>
                        </div>
                        {check.message ? <p className="mt-0.5 text-muted-foreground">{check.message}</p> : null}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}

        {/* 4. Claims & Supporting Artifacts */}
        {claims.length > 0 ? (
          <div data-testid="report-claims-section" className="rounded-xl border border-border/20 bg-card p-4">
            <div className="mb-2.5 text-[12.5px] font-semibold text-foreground">
              {isZh ? '科研结论与证据链' : 'Scientific Claims & Evidence'}
            </div>
            <div className="space-y-2.5">
              {claims.map((claim, idx) => {
                const artifacts = new Set<string>(claim.supporting_artifacts ?? []);
                for (const output of claim.provenance?.output_artifacts ?? []) {
                  if (output.filename) artifacts.add(output.filename);
                }
                const artifactList = Array.from(artifacts);
                return (
                  <div key={claim.claim_id || idx} className="rounded-lg border border-border/15 bg-sidebar/35 p-3">
                    <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[10.5px] font-mono">
                      <span className="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">{claim.claim_type}</span>
                      {claim.status ? (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-800 dark:text-amber-300">
                          {claim.status}
                        </span>
                      ) : null}
                      {claim.confidence ? (
                        <span className="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">
                          {isZh ? '置信度' : 'confidence'}: {claim.confidence}
                        </span>
                      ) : null}
                    </div>
                    <p className="text-[12.5px] leading-relaxed text-foreground">{claim.statement}</p>
                    {claim.limitations && claim.limitations.length > 0 ? (
                      <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11.5px] text-amber-800 dark:text-amber-300">
                        {claim.limitations.map((lim, limIdx) => (
                          <li key={limIdx}>{lim}</li>
                        ))}
                      </ul>
                    ) : null}
                    {artifactList.length > 0 ? (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-muted-foreground">{isZh ? '证据产物：' : 'Artifacts:'}</span>
                        {artifactList.map((filename) => (
                          <button
                            key={filename}
                            type="button"
                            onClick={() => void handleOpenArtifactByName(filename)}
                            className="inline-flex items-center gap-1 rounded-md border border-border/20 bg-card px-2 py-0.5 font-mono text-[11px] text-emerald-700 dark:text-emerald-300 transition hover:border-emerald-500/40 hover:bg-emerald-500/10 cursor-pointer"
                          >
                            <FileText className="h-3 w-3" />
                            <span>{filename}</span>
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </div>
        ) : null}

        {/* 5. File & Artifact SHA-256 Provenance Ledger */}
        {manifestSummary && manifestSummary.fileHashes.length > 0 ? (
          <div data-testid="report-provenance-section" className="rounded-xl border border-border/20 bg-card p-4">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                <Fingerprint className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                <span>{isZh ? '文件指纹与溯源清单' : 'File SHA-256 Provenance'}</span>
              </div>
              <span className="font-mono text-[11px] text-muted-foreground">
                {manifestSummary.fileHashes.length} {isZh ? '个文件' : 'files'}
              </span>
            </div>
            <ul className="divide-y divide-border/15">
              {manifestSummary.fileHashes.map(({ filename, sha256 }) => {
                const output = resolvedRunId && resolveArtifactReference(sessionArtifacts, filename, resolvedRunId);
                const path = output && output.sha256 === sha256 ? output.path : undefined;
                return (
                  <li key={filename} className="flex items-center justify-between gap-3 py-2 text-[12px]">
                    <span
                      className="inline-flex min-w-0 items-center gap-1.5 font-mono text-foreground"
                      title={filename}
                    >
                      <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      {path ? (
                        <button
                          type="button"
                          onClick={() => void handleOpenArtifactByName(path)}
                          className="truncate transition hover:text-emerald-700 dark:hover:text-emerald-300 cursor-pointer"
                        >
                          {filename}
                        </button>
                      ) : (
                        <span className="truncate">{filename}</span>
                      )}
                    </span>
                    <span
                      title={sha256}
                      className="shrink-0 rounded bg-muted px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground"
                    >
                      sha256:{sha256.slice(0, 10)}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}

        {activeSessionId && (
          <SessionValidationReview
            key={JSON.stringify([activeSessionId, effectiveRunId, refreshIndex])}
            sessionId={activeSessionId}
          />
        )}

        {/* 6. Human review */}
        {activeSessionId && resolvedRunId && (report || activeSignoff) ? (
          <div
            data-testid="scientist-signoff-section"
            className={`rounded-xl border p-4 ${
              activeSignoff ? 'border-amber-500/40 bg-amber-500/10' : 'border-border/25 bg-card'
            }`}
          >
            {activeSignoff ? (
              <div data-testid="scientist-signoff-seal" className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="oa-seal-badge inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[10.5px] font-semibold">
                      <ShieldCheck className="h-3.5 w-3.5" />
                      <span>{isZh ? '已记录人工复核' : 'Human review recorded'}</span>
                    </span>
                    <span className="rounded-md border border-border/25 bg-card px-2 py-0.5 font-mono text-[10.5px] font-semibold text-foreground">
                      {activeSignoff.decision?.trim() || unrecorded}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {activeSignoff.signed_at ? formatTimestamp(activeSignoff.signed_at) : unrecorded}
                  </span>
                </div>

                <div className="text-[12px]">
                  <span className="text-[11px] text-muted-foreground">{isZh ? '复核人：' : 'Reviewed by: '}</span>
                  <strong className="font-medium text-foreground">
                    {activeSignoff.signer_name?.trim() || unrecorded}
                  </strong>
                  <span className="ml-1.5 text-[11.5px] text-muted-foreground">
                    ({activeSignoff.signer_role?.trim() || unrecorded})
                  </span>
                </div>

                <p className="rounded-lg border border-border/20 bg-card/80 px-3 py-2 text-[12px] leading-relaxed text-foreground/90">
                  {isZh ? '复核意见：' : 'Review notes: '}
                  {activeSignoff.review_notes?.trim() || unrecorded}
                </p>

                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/20 bg-card px-3 py-2">
                  <div className="min-w-0 flex-1">
                    <div className="text-[10.5px] uppercase tracking-wider text-muted-foreground">
                      {isZh ? '报告签核摘要 (SHA-256)' : 'Report Review Digest (SHA-256)'}
                    </div>
                    <div
                      data-testid="signoff-signature-hash"
                      className="truncate font-mono text-[11.5px] text-foreground"
                      title={activeSignoff.signature_hash}
                    >
                      {activeSignoff.signature_hash || unrecorded}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      data-testid="signoff-copy-hash-btn"
                      disabled={!activeSignoff.signature_hash}
                      onClick={() => void handleCopySignatureHash(activeSignoff.signature_hash)}
                      className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-sidebar px-2 text-[11px] font-medium text-foreground transition hover:bg-sidebar-accent cursor-pointer"
                    >
                      {copiedHash ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                      <span>{copiedHash ? (isZh ? '已复制' : 'Copied') : isZh ? '复制哈希' : 'Copy Hash'}</span>
                    </button>
                    <button
                      type="button"
                      data-testid="signoff-export-dossier-btn"
                      disabled={isExportingDossier}
                      onClick={() => void exportDossier(resolvedRunId)}
                      className="inline-flex h-7 items-center gap-1.5 rounded-md bg-primary px-2.5 text-[11.5px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50 cursor-pointer"
                    >
                      {isExportingDossier ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Download className="h-3 w-3" />
                      )}
                      <span>{isZh ? '导出签核卷宗 (Dossier ZIP)' : 'Export Signed Dossier ZIP'}</span>
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <form
                data-testid="scientist-signoff-form"
                onSubmit={(e) => void handleSignoffSubmit(e)}
                className="space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                    <ShieldCheck className="h-4 w-4 text-primary-text" />
                    <span>{isZh ? '人工科研复核' : 'Scientific review'}</span>
                  </div>
                  <span className="oa-seal-badge rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold">
                    SHA-256
                  </span>
                </div>
                <p className="text-[11.5px] leading-relaxed text-muted-foreground">
                  {isZh
                    ? '每次运行只能记录一次复核。请确认姓名、角色和决定后提交。'
                    : 'Each run accepts one review. Check your name, role and decision before submitting.'}
                </p>

                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  <label className="block space-y-1 text-[11.5px]">
                    <span className="font-medium text-foreground">{isZh ? '签核人姓名 *' : 'Signer Name *'}</span>
                    <input
                      data-testid="signoff-signer-name"
                      type="text"
                      required
                      value={signerName}
                      onChange={(e) => setSignerName(e.target.value)}
                      placeholder={isZh ? '例如：张教授 / Dr. Chen' : 'e.g. Prof. Sarah Chen'}
                      className="h-8 w-full rounded-md border border-border/30 bg-background px-2.5 text-[12px] text-foreground outline-none focus:border-border"
                    />
                  </label>
                  <label className="block space-y-1 text-[11.5px]">
                    <span className="font-medium text-foreground">{isZh ? '复核角色 *' : 'Reviewer Role *'}</span>
                    <input
                      data-testid="signoff-signer-role"
                      required
                      type="text"
                      value={signerRole}
                      onChange={(e) => setSignerRole(e.target.value)}
                      className="h-8 w-full rounded-md border border-border/30 bg-background px-2.5 text-[12px] text-foreground outline-none focus:border-border"
                    />
                  </label>
                  <label className="block space-y-1 text-[11.5px]">
                    <span className="font-medium text-foreground">{isZh ? '复核决定 *' : 'Review Decision *'}</span>
                    <select
                      data-testid="signoff-decision"
                      required
                      value={signoffDecision}
                      onChange={(e) => setSignoffDecision(e.target.value as ReviewDecision)}
                      className="h-8 w-full rounded-md border border-border/30 bg-background px-2 text-[12px] text-foreground outline-none focus:border-border"
                    >
                      <option value="" disabled>
                        {isZh ? '请选择复核决定' : 'Select a decision'}
                      </option>
                      <option value="APPROVED_FOR_PUBLICATION">
                        {isZh ? '批准定稿发表 (APPROVED_FOR_PUBLICATION)' : 'APPROVED_FOR_PUBLICATION'}
                      </option>
                      <option value="APPROVED_WITH_CAVEATS">
                        {isZh ? '附局限条件通过 (APPROVED_WITH_CAVEATS)' : 'APPROVED_WITH_CAVEATS'}
                      </option>
                      <option value="REVISION_REQUESTED">
                        {isZh ? '要求补充复核 (REVISION_REQUESTED)' : 'REVISION_REQUESTED'}
                      </option>
                    </select>
                  </label>
                </div>

                <label className="block space-y-1 text-[11.5px]">
                  <span className="font-medium text-foreground">
                    {isZh ? '复核批注（可选）' : 'Review Notes (optional)'}
                  </span>
                  <textarea
                    data-testid="signoff-review-notes"
                    rows={2}
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                    placeholder={
                      isZh
                        ? '记录复核意见、统计局限或交付说明…'
                        : 'Document review findings, cohort limitations or release notes…'
                    }
                    className="w-full rounded-md border border-border/30 bg-background px-2.5 py-1.5 text-[12px] text-foreground outline-none focus:border-border"
                  />
                </label>

                {signoffError ? (
                  <p data-testid="signoff-error-banner" className="text-[11.5px] text-rose-600 dark:text-rose-400">
                    {signoffError}
                  </p>
                ) : null}

                <div className="flex items-center justify-end gap-2">
                  <button
                    type="submit"
                    data-testid="signoff-submit-button"
                    disabled={!signerName.trim() || !signerRole.trim() || !signoffDecision || isSubmittingSignoff}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[12px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50 cursor-pointer"
                  >
                    {isSubmittingSignoff ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <ShieldCheck className="h-3.5 w-3.5" />
                    )}
                    <span>{isZh ? '提交复核记录' : 'Record review'}</span>
                  </button>
                </div>
              </form>
            )}
          </div>
        ) : null}

        {/* 7. Archived Markdown Report (Collapsed when structured cards already render the data) */}
        <div data-testid="report-document-section" className="rounded-xl border border-border/20 bg-card p-4">
          {isLoadingReport ? (
            <div
              data-testid="scientific-report-loading"
              className="flex items-center gap-2 py-4 text-[12px] text-muted-foreground"
            >
              <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
              <span>{isZh ? '正在加载归档报告…' : 'Loading archived report…'}</span>
            </div>
          ) : report ? (
            <div className="space-y-3">
              {report.abstract && !hasStructuredContent ? (
                <p className="rounded-lg border border-border/15 bg-sidebar/40 px-3 py-2.5 text-[12.5px] leading-relaxed text-foreground/90">
                  {report.abstract}
                </p>
              ) : null}

              {hasStructuredContent ? (
                <div>
                  <button
                    type="button"
                    data-testid="toggle-raw-report-markdown"
                    aria-expanded={showRawMarkdown}
                    onClick={() => setShowRawMarkdown((v) => !v)}
                    className="inline-flex items-center gap-1.5 text-[12px] font-medium text-muted-foreground transition hover:text-foreground cursor-pointer"
                  >
                    {showRawMarkdown ? (
                      <ChevronDown className="h-3.5 w-3.5" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" />
                    )}
                    <span>{isZh ? '查看归档报告原文 (Markdown)' : 'View archived report source (Markdown)'}</span>
                  </button>
                  {showRawMarkdown ? (
                    <div className="mt-3 space-y-3 overflow-x-auto border-t border-border/15 pt-3 text-[13px] leading-relaxed text-foreground">
                      {report.abstract ? (
                        <p className="rounded-lg border border-border/15 bg-sidebar/40 px-3 py-2 text-[12px] leading-relaxed text-muted-foreground">
                          {report.abstract}
                        </p>
                      ) : null}
                      <MarkdownRenderer content={report.markdown_content} density="preview" runId={report.run_id} />
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="overflow-x-auto text-[13px] leading-relaxed text-foreground">
                  <MarkdownRenderer content={report.markdown_content} density="preview" runId={report.run_id} />
                </div>
              )}
            </div>
          ) : (
            <div
              data-testid="scientific-report-unavailable"
              className="rounded-lg border border-dashed border-border/25 bg-sidebar/30 px-3 py-3 text-[12px] text-muted-foreground"
            >
              <p>
                {effectiveRunId
                  ? isZh
                    ? '无法加载此运行的归档报告。'
                    : 'The archived report for this run is unavailable.'
                  : isZh
                    ? '当前会话尚未生成冻结版归档报告，完成分析后可在此查看或导出卷宗。'
                    : 'No frozen archived report is available yet for this session.'}
              </p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
