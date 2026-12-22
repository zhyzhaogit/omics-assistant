import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  Download,
  FileCheck2,
  FileText,
  Fingerprint,
  FlaskConical,
  Loader2,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type {
  ClaimState,
  GovernanceState,
  ValidationResultState,
} from "../../domain/agentEvents";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { parseArtifactSnapshotPath } from "../../store/reducers/artifactReducer";
import { useI18n } from "../../i18n";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { extractGovernanceCaveats } from "./GovernanceCaveatBanner";

interface ParsedManifestSummary {
  sampleCount: number | null;
  featureCount: number | null;
  groups: Array<{ name: string; count: number }>;
  fileHashes: Array<{ filename: string; sha256: string }>;
  modality: string | null;
  organism: string | null;
}

const CHECK_NAME_LABELS: Record<string, { zh: string; en: string }> = {
  modality_specific_input_validation: {
    zh: "输入数据模态与格式校验",
    en: "Modality Input Validation",
  },
  dual_engine_consensus_concordance: {
    zh: "双引擎一致性核验",
    en: "Dual-Engine Consensus Check",
  },
  multiple_testing_control: {
    zh: "多重检验校正核查",
    en: "Multiple Testing Control",
  },
  biological_replication: {
    zh: "生物学重复数核查",
    en: "Biological Replication Check",
  },
  count_matrix_integrity: {
    zh: "计数矩阵完整性校验",
    en: "Count Matrix Integrity",
  },
  design_matrix_full_rank: {
    zh: "实验设计矩阵满秩检验",
    en: "Design Matrix Full-Rank Check",
  },
};

const MODALITY_LABELS: Record<string, { zh: string; en: string }> = {
  bulk_rna_seq: { zh: "Bulk RNA-seq 转录组", en: "Bulk RNA-seq" },
  single_cell_rna_seq: { zh: "单细胞转录组 (scRNA-seq)", en: "Single-cell RNA-seq" },
  proteomics: { zh: "蛋白质组学", en: "Proteomics" },
  metabolomics: { zh: "代谢组学", en: "Metabolomics" },
};

const INFERENCE_LABELS: Record<string, { zh: string; en: string }> = {
  exploratory: { zh: "探索性分析", en: "Exploratory" },
  associative: { zh: "相关性推断", en: "Associative" },
  confirmatory: { zh: "验证性分析", en: "Confirmatory" },
};

const GATE_TYPE_LABELS: Record<string, { zh: string; en: string }> = {
  computational: { zh: "计算校验", en: "Compute" },
  statistical: { zh: "统计校验", en: "Statistics" },
  biological: { zh: "生物学校验", en: "Biology" },
  claim: { zh: "结论约束", en: "Claim" },
};

function isMeaningfulValue(value?: string | null): value is string {
  if (!value) return false;
  const trimmed = value.trim();
  if (!trimmed) return false;
  return trimmed.toLowerCase() !== "unspecified" && trimmed.toLowerCase() !== "unknown";
}

function cleanPrimaryQuestion(raw?: string | null): string {
  if (!raw) return "";
  return raw.replace(/^[\s│|]+/, "").trim();
}

function formatCheckName(name: string, isZh: boolean): string {
  const mapped = CHECK_NAME_LABELS[name];
  if (mapped) return isZh ? mapped.zh : mapped.en;
  return name.replace(/_/g, " ");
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
  const status = check.details && typeof check.details.status === "string"
    ? check.details.status.trim().toUpperCase()
    : "";
  return status === "NOT_RUN";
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
  if (!manifest || typeof manifest !== "object") return null;

  const sampleCount =
    typeof manifest.sample_count === "number" && Number.isFinite(manifest.sample_count) && manifest.sample_count > 0
      ? manifest.sample_count
      : null;
  const featureCount =
    typeof manifest.feature_count === "number" && Number.isFinite(manifest.feature_count) && manifest.feature_count > 0
      ? manifest.feature_count
      : null;

  const groups: Array<{ name: string; count: number }> = [];
  if (manifest.groups && typeof manifest.groups === "object" && !Array.isArray(manifest.groups)) {
    for (const [name, rawCount] of Object.entries(manifest.groups as Record<string, unknown>)) {
      const count = typeof rawCount === "number" ? rawCount : Number(rawCount);
      if (name && Number.isFinite(count)) {
        groups.push({ name, count });
      }
    }
  }

  const fileHashes: Array<{ filename: string; sha256: string }> = [];
  if (manifest.file_hashes && typeof manifest.file_hashes === "object" && !Array.isArray(manifest.file_hashes)) {
    for (const [filename, hash] of Object.entries(manifest.file_hashes as Record<string, unknown>)) {
      if (filename && typeof hash === "string" && hash.trim()) {
        fileHashes.push({ filename, sha256: hash.trim() });
      }
    }
  }

  const modality = typeof manifest.modality === "string" && isMeaningfulValue(manifest.modality)
    ? manifest.modality
    : null;
  const organism = typeof manifest.organism === "string" && isMeaningfulValue(manifest.organism)
    ? manifest.organism
    : null;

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
export function hasScientificReportEvidence(
  governance: GovernanceState | null | undefined,
): boolean {
  if (!governance) return false;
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
  if (normalized === "APPROVED") {
    return "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  }
  if (normalized === "REVISE_REQUIRED" || normalized === "MANDATORY_HUMAN_CHECKPOINT") {
    return "border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300";
  }
  return "border-amber-500/30 bg-amber-500/15 text-amber-800 dark:text-amber-300";
}

function formatTimestamp(value?: string | null): string {
  if (!value) return "";
  const parsed = Date.parse(value);
  if (Number.isNaN(parsed)) return value;
  return new Date(parsed).toLocaleString();
}

export function ScientificReportPanel({
  onBack,
  runId: runIdProp,
}: {
  onBack: () => void;
  runId?: string;
}) {
  const { locale } = useI18n();
  const isZh = locale === "zh";

  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const governance = useOmicsStore((state) => state.governance);
  const report = useOmicsStore((state) => state.scientificReport);
  const isLoadingReport = useOmicsStore((state) => state.isLoadingScientificReport);
  const loadScientificReport = useOmicsStore((state) => state.loadScientificReport);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const previewArtifactByName = useOmicsStore((state) => state.previewArtifactByName);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const openDockedTab = useUiStore((state) => state.openDockedTab);

  const handleOpenArtifactByName = async (filename: string) => {
    const found = await previewArtifactByName(filename);
    if (!found) return;
    const reference = filename.trim().replace(/^(\.\/)+/, "");
    const matches = artifacts.filter((item) => {
      const path = item.path || item.filename;
      const sourcePath = parseArtifactSnapshotPath(path)?.sourcePath ?? path;
      return (
        path === reference ||
        sourcePath === reference ||
        (!reference.includes("/") && sourcePath.split("/").pop() === reference)
      );
    });
    if (matches.length === 1) {
      const art = matches[0];
      openDockedTab({
        id: `artifact:${art.id}`,
        kind: "artifact",
        artifactId: art.id,
        title: art.filename,
        path: art.path || art.filename,
      });
    }
  };

  const effectiveRunId = runIdProp ?? governance?.analysis_run_id ?? undefined;

  const [showNotRunChecks, setShowNotRunChecks] = useState(false);
  const [showRawMarkdown, setShowRawMarkdown] = useState(false);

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
  const notRunValidations = useMemo(
    () => allValidations.filter((item) => isValidationNotRun(item)),
    [allValidations],
  );
  const claims: ClaimState[] = useMemo(
    () => (Array.isArray(governance?.claims) ? governance.claims : []),
    [governance],
  );
  const criticReview = governance?.critic_review ?? null;
  const caveats = useMemo(() => extractGovernanceCaveats(governance), [governance]);

  const resolvedRunId = report?.run_id ?? effectiveRunId ?? "";
  const passedCount = executedValidations.filter((item) => item.passed).length;
  const primaryQuestion = cleanPrimaryQuestion(contract?.primary_question);
  const resolvedModality = isMeaningfulValue(contract?.modality)
    ? contract.modality
    : manifestSummary?.modality ?? null;
  const resolvedComparison = isMeaningfulValue(contract?.comparison) ? contract.comparison : null;
  const resolvedExperimentalUnit = isMeaningfulValue(contract?.experimental_unit)
    ? contract.experimental_unit
    : null;
  const resolvedInference = isMeaningfulValue(contract?.inference_level)
    ? contract.inference_level
    : null;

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
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-border/20 bg-sidebar/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            data-testid="scientific-report-back-button"
            onClick={onBack}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-border/25 bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent cursor-pointer"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{isZh ? "返回列表" : "Back"}</span>
          </button>
          <div className="flex min-w-0 items-center gap-1.5">
            <FileCheck2 className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <h2 className="truncate text-[13.5px] font-semibold text-foreground">
              {isZh ? "分析报告与溯源" : "Analysis Report & Provenance"}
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
              aria-label={isZh ? "刷新分析报告" : "Refresh report"}
              title={isZh ? "刷新分析报告" : "Refresh report"}
              disabled={isLoadingReport}
              onClick={() => void loadScientificReport(effectiveRunId)}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border/25 bg-card text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoadingReport ? "animate-spin" : ""}`} />
            </button>
          ) : null}
          {activeSessionId && resolvedRunId ? (
            <button
              type="button"
              data-testid="scientific-report-export-dossier"
              disabled={isExportingDossier}
              onClick={() => void exportDossier()}
              title={isZh ? "导出可复现研究卷宗 ZIP" : "Export research dossier ZIP"}
              className="inline-flex items-center gap-1.5 rounded-md border border-border/25 bg-card px-2.5 py-1 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50 cursor-pointer"
            >
              {isExportingDossier ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              <span>{isZh ? "导出卷宗" : "Export Dossier"}</span>
            </button>
          ) : null}
        </div>
      </header>

      {/* Scrollable Body */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {/* 1. Study Design & Dataset Overview */}
        {(contract || manifestSummary) ? (
          <div
            data-testid="report-methods-card"
            className="rounded-xl border border-border/20 bg-sidebar/40 p-4"
          >
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                <FlaskConical className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                <span>{isZh ? "分析概览与实验设计" : "Analysis Overview & Design"}</span>
              </div>
              {report?.generated_at ? (
                <span className="font-mono text-[11px] text-muted-foreground">
                  {formatTimestamp(report.generated_at)}
                </span>
              ) : null}
            </div>

            {primaryQuestion ? (
              <p className="mb-3 text-[13px] leading-relaxed text-foreground">
                {primaryQuestion}
              </p>
            ) : null}

            {/* Dataset Metric Pills */}
            {hasDatasetMetrics && manifestSummary ? (
              <div
                data-testid="report-dataset-summary"
                className="mb-3 flex flex-wrap items-center gap-2 border-t border-border/15 pt-3"
              >
                <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-muted-foreground mr-1">
                  <Database className="h-3.5 w-3.5 text-muted-foreground" />
                  <span>{isZh ? "数据维度" : "Dataset"}</span>
                </div>
                {manifestSummary.sampleCount !== null ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? "样本" : "Samples"}{" "}
                    <strong className="font-mono text-foreground">{manifestSummary.sampleCount}</strong>
                  </span>
                ) : null}
                {manifestSummary.featureCount !== null ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? "特征" : "Features"}{" "}
                    <strong className="font-mono text-foreground">{manifestSummary.featureCount}</strong>
                  </span>
                ) : null}
                {manifestSummary.groups.length > 0 ? (
                  <span className="rounded-md border border-border/20 bg-card px-2 py-0.5 text-[12px] text-muted-foreground">
                    {isZh ? "分组：" : "Groups: "}
                    {manifestSummary.groups.map((group, idx) => (
                      <span key={group.name} className="font-mono text-foreground">
                        {idx > 0 ? " · " : ""}
                        {group.name} ({group.count})
                      </span>
                    ))}
                  </span>
                ) : null}
              </div>
            ) : null}

            {/* Only display non-unspecified contract metadata */}
            {(resolvedModality || resolvedInference || resolvedComparison || resolvedExperimentalUnit) ? (
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 border-t border-border/15 pt-3 text-[12px]">
                {resolvedModality ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? "组学模态" : "Modality"}</dt>
                    <dd className="font-medium text-foreground">{formatModality(resolvedModality, isZh)}</dd>
                  </div>
                ) : null}
                {resolvedInference ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? "推断边界" : "Inference Level"}</dt>
                    <dd className="font-medium text-foreground">{formatInferenceLevel(resolvedInference, isZh)}</dd>
                  </div>
                ) : null}
                {resolvedComparison ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? "对比设计" : "Comparison"}</dt>
                    <dd className="font-mono text-foreground">{resolvedComparison}</dd>
                  </div>
                ) : null}
                {resolvedExperimentalUnit ? (
                  <div>
                    <dt className="text-[11px] text-muted-foreground">{isZh ? "实验单元" : "Experimental Unit"}</dt>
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
                <span>{isZh ? "统计假设审查与局限" : "Statistical Review & Caveats"}</span>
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
              <p className="mb-2.5 text-[12.5px] leading-relaxed text-foreground/85">
                {criticReview.summary}
              </p>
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
                        {isZh ? "建议：" : "Recommendation: "}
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
        {(executedValidations.length > 0 || notRunValidations.length > 0) ? (
          <div
            data-testid="report-quality-gates"
            className="rounded-xl border border-border/20 bg-card p-4"
          >
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-semibold text-foreground">
                {isZh ? "确定性质控核验" : "Deterministic Quality Checks"}
              </span>
              {executedValidations.length > 0 ? (
                <span className="rounded-full bg-muted px-2 py-0.5 font-mono text-[11px] text-muted-foreground">
                  {passedCount}/{executedValidations.length} {isZh ? "通过" : "passed"}
                </span>
              ) : (
                <span className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                  {isZh ? "常规模式" : "Standard mode"}
                </span>
              )}
            </div>

            {executedValidations.length > 0 ? (
              <ul className="space-y-2">
                {executedValidations.map((check, index) => {
                  const sev = String(check.severity ?? "").toUpperCase();
                  const isFail = sev === "HARD_FAIL" || (!check.passed && sev !== "WARN" && sev !== "INFO");
                  const isWarn = !isFail && (sev === "WARN" || !check.passed);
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
                          <span className="font-medium text-foreground">
                            {formatCheckName(check.check_name, isZh)}
                          </span>
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[10.5px] text-muted-foreground">
                            {formatGateType(check.gate_type, isZh)}
                          </span>
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10.5px] font-medium ${
                              isFail
                                ? "bg-rose-500/15 text-rose-700 dark:text-rose-300"
                                : isWarn
                                  ? "bg-amber-500/15 text-amber-800 dark:text-amber-300"
                                  : "bg-emerald-500/15 text-emerald-800 dark:text-emerald-300"
                            }`}
                          >
                            {isFail
                              ? isZh ? "未通过" : "Failed"
                              : isWarn
                                ? isZh ? "需留意" : "Warning"
                                : isZh ? "通过" : "Passed"}
                          </span>
                        </div>
                        {check.message ? (
                          <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
                            {check.message}
                          </p>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-[12px] leading-relaxed text-muted-foreground">
                {isZh
                  ? "本次分析以自由对话方式执行，未触发专项双引擎强制门禁；数据输入与生成产物已通过 SHA-256 指纹归档。"
                  : "This run executed in standard conversational mode without strict multi-engine gates; input and output files are archived with SHA-256 fingerprints."}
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
                            {isZh ? "未触发" : "Not run"}
                          </span>
                        </div>
                        {check.message ? (
                          <p className="mt-0.5 text-muted-foreground">{check.message}</p>
                        ) : null}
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
          <div
            data-testid="report-claims-section"
            className="rounded-xl border border-border/20 bg-card p-4"
          >
            <div className="mb-2.5 text-[12.5px] font-semibold text-foreground">
              {isZh ? "科研结论与证据链" : "Scientific Claims & Evidence"}
            </div>
            <div className="space-y-2.5">
              {claims.map((claim, idx) => {
                const artifacts = new Set<string>(claim.supporting_artifacts ?? []);
                for (const output of claim.provenance?.output_artifacts ?? []) {
                  if (output.filename) artifacts.add(output.filename);
                }
                const artifactList = Array.from(artifacts);
                return (
                  <div
                    key={claim.claim_id || idx}
                    className="rounded-lg border border-border/15 bg-sidebar/35 p-3"
                  >
                    <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[10.5px] font-mono">
                      <span className="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">
                        {claim.claim_type}
                      </span>
                      {claim.status ? (
                        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-800 dark:text-amber-300">
                          {claim.status}
                        </span>
                      ) : null}
                      {claim.confidence ? (
                        <span className="rounded bg-muted px-1.5 py-0.5 text-muted-foreground">
                          {isZh ? "置信度" : "confidence"}: {claim.confidence}
                        </span>
                      ) : null}
                    </div>
                    <p className="text-[12.5px] leading-relaxed text-foreground">
                      {claim.statement}
                    </p>
                    {claim.limitations && claim.limitations.length > 0 ? (
                      <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11.5px] text-amber-800 dark:text-amber-300">
                        {claim.limitations.map((lim, limIdx) => (
                          <li key={limIdx}>{lim}</li>
                        ))}
                      </ul>
                    ) : null}
                    {artifactList.length > 0 ? (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-muted-foreground">
                          {isZh ? "证据产物：" : "Artifacts:"}
                        </span>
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
          <div
            data-testid="report-provenance-section"
            className="rounded-xl border border-border/20 bg-card p-4"
          >
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-foreground">
                <Fingerprint className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                <span>{isZh ? "文件指纹与溯源清单" : "File SHA-256 Provenance"}</span>
              </div>
              <span className="font-mono text-[11px] text-muted-foreground">
                {manifestSummary.fileHashes.length} {isZh ? "个文件" : "files"}
              </span>
            </div>
            <ul className="divide-y divide-border/15">
              {manifestSummary.fileHashes.map(({ filename, sha256 }) => (
                <li
                  key={filename}
                  className="flex items-center justify-between gap-3 py-2 text-[12px]"
                >
                  <button
                    type="button"
                    onClick={() => void handleOpenArtifactByName(filename)}
                    className="inline-flex min-w-0 items-center gap-1.5 truncate font-mono text-foreground transition hover:text-emerald-700 dark:hover:text-emerald-300 cursor-pointer"
                  >
                    <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{filename}</span>
                  </button>
                  <span
                    title={sha256}
                    className="shrink-0 rounded bg-muted px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground"
                  >
                    sha256:{sha256.slice(0, 10)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {/* 6. Archived Markdown Report (Collapsed when structured cards already render the data) */}
        <div
          data-testid="report-document-section"
          className="rounded-xl border border-border/20 bg-card p-4"
        >
          {isLoadingReport ? (
            <div
              data-testid="scientific-report-loading"
              className="flex items-center gap-2 py-4 text-[12px] text-muted-foreground"
            >
              <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
              <span>{isZh ? "正在加载归档报告…" : "Loading archived report…"}</span>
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
                    <span>
                      {isZh ? "查看归档报告原文 (Markdown)" : "View archived report source (Markdown)"}
                    </span>
                  </button>
                  {showRawMarkdown ? (
                    <div className="mt-3 space-y-3 overflow-x-auto border-t border-border/15 pt-3 text-[13px] leading-relaxed text-foreground">
                      {report.abstract ? (
                        <p className="rounded-lg border border-border/15 bg-sidebar/40 px-3 py-2 text-[12px] leading-relaxed text-muted-foreground">
                          {report.abstract}
                        </p>
                      ) : null}
                      <MarkdownRenderer content={report.markdown_content} density="preview" />
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="overflow-x-auto text-[13px] leading-relaxed text-foreground">
                  <MarkdownRenderer content={report.markdown_content} density="preview" />
                </div>
              )}
            </div>
          ) : (
            <div
              data-testid="scientific-report-unavailable"
              className="rounded-lg border border-dashed border-border/25 bg-sidebar/30 px-3 py-3 text-[12px] text-muted-foreground"
            >
              <p>
                {isZh
                  ? "当前会话尚未生成冻结版归档报告，完成分析后可在此查看或导出卷宗。"
                  : "No frozen archived report is available yet for this session."}
              </p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
