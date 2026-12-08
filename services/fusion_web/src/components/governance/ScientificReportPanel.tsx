import {
  type FormEvent,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  FileCheck2,
  FileText,
  FlaskConical,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import type {
  ClaimState,
  GovernanceState,
  ScientistSignoffState,
  ValidationResultState,
} from "../../domain/agentEvents";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { extractGovernanceCaveats } from "./GovernanceCaveatBanner";

export type SignoffDecisionValue =
  | "APPROVED_FOR_PUBLICATION"
  | "REVISE_REQUIRED"
  | "REJECTED";

function getValidationResults(governance: GovernanceState | null): ValidationResultState[] {
  if (!governance) return [];
  if (Array.isArray(governance.validation_results) && governance.validation_results.length > 0) {
    return governance.validation_results;
  }
  if (Array.isArray(governance.validationResults) && governance.validationResults.length > 0) {
    return governance.validationResults;
  }
  return [];
}

/**
 * True only when the session has real governance/report evidence worth surfacing.
 * Keeps fresh or non-analytical sessions completely free of idle governance UI noise.
 */
export function hasScientificReportEvidence(
  governance: GovernanceState | null | undefined,
): boolean {
  if (!governance) return false;
  if (governance.analysis_run_id) return true;
  if (governance.signoff) return true;
  if (governance.critic_review) return true;
  if (governance.research_brief) return true;
  if (Array.isArray(governance.claims) && governance.claims.length > 0) return true;
  if (getValidationResults(governance).length > 0) return true;
  if (extractGovernanceCaveats(governance).hasCaveats) return true;
  return false;
}

function formatDecisionLabel(decision: string, isZh: boolean): string {
  const normalized = decision.trim().toUpperCase();
  if (normalized === "APPROVED_FOR_PUBLICATION" || normalized === "APPROVED" || normalized === "APPROVE") {
    return isZh ? "批准通过" : "Approved";
  }
  if (normalized === "QUALIFIED_WITH_CAVEATS") {
    return isZh ? "附局限条件通过" : "Qualified with caveats";
  }
  if (normalized === "REVISE_REQUIRED" || normalized === "NEEDS_REVISION") {
    return isZh ? "需修订补充" : "Needs revision";
  }
  if (normalized === "REJECTED" || normalized === "REJECT") {
    return isZh ? "已驳回" : "Rejected";
  }
  return decision;
}

function decisionBadgeTone(decision: string): string {
  const normalized = decision.trim().toUpperCase();
  if (normalized === "APPROVED_FOR_PUBLICATION" || normalized === "APPROVED" || normalized === "APPROVE") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (normalized === "REJECTED" || normalized === "REJECT") {
    return "border-rose-200 bg-rose-50 text-rose-800";
  }
  return "border-amber-200 bg-amber-50 text-amber-900";
}

function verdictBadgeTone(verdict: string): string {
  const normalized = verdict.trim().toUpperCase();
  if (normalized === "APPROVED") {
    return "border-emerald-200 bg-emerald-50 text-emerald-800";
  }
  if (normalized === "REVISE_REQUIRED" || normalized === "MANDATORY_HUMAN_CHECKPOINT") {
    return "border-rose-200 bg-rose-50 text-rose-800";
  }
  return "border-amber-200 bg-amber-50 text-amber-900";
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
  const submitScientistSignoff = useOmicsStore((state) => state.submitScientistSignoff);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const previewArtifactByName = useOmicsStore((state) => state.previewArtifactByName);
  const pushToast = useUiStore((state) => state.pushToast);

  const effectiveRunId = runIdProp ?? governance?.analysis_run_id ?? undefined;

  const [localSignoffs, setLocalSignoffs] = useState<ScientistSignoffState[]>([]);

  // Signoff form state
  const [decision, setDecision] = useState<SignoffDecisionValue>("APPROVED_FOR_PUBLICATION");
  const [signerName, setSignerName] = useState("");
  const [signerRole, setSignerRole] = useState(
    isZh ? "课题负责人 (PI)" : "Principal Investigator",
  );
  const [reviewNotes, setReviewNotes] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [signoffError, setSignoffError] = useState<string | null>(null);

  useEffect(() => {
    setLocalSignoffs([]);
    setSignoffError(null);
    if (!activeSessionId) return;
    void loadScientificReport(effectiveRunId);
  }, [activeSessionId, effectiveRunId, loadScientificReport]);

  const contract = governance?.analysis_contract ?? governance?.contract ?? null;
  const validations = useMemo(() => getValidationResults(governance), [governance]);
  const claims: ClaimState[] = useMemo(
    () => (Array.isArray(governance?.claims) ? governance.claims : []),
    [governance],
  );
  const criticReview = governance?.critic_review ?? null;
  const caveats = useMemo(() => extractGovernanceCaveats(governance), [governance]);

  const signoffHistory = useMemo(() => {
    const entries: ScientistSignoffState[] = [];
    const seenIds = new Set<string>();
    const add = (entry: ScientistSignoffState | null | undefined) => {
      if (!entry || seenIds.has(entry.signoff_id)) return;
      seenIds.add(entry.signoff_id);
      entries.push(entry);
    };
    for (const item of localSignoffs) add(item);
    add(report?.signoff);
    add(governance?.signoff);
    return entries;
  }, [localSignoffs, report?.signoff, governance?.signoff]);

  const resolvedRunId = report?.run_id ?? effectiveRunId ?? "";
  const activeSignoff = signoffHistory.find(
    (item) => !resolvedRunId || item.run_id === resolvedRunId,
  ) ?? null;

  const passedCount = validations.filter((item) => item.passed).length;

  async function handleSubmitSignoff(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!resolvedRunId || !signerName.trim() || isSubmitting) return;
    setIsSubmitting(true);
    setSignoffError(null);
    try {
      const result = await submitScientistSignoff({
        run_id: resolvedRunId,
        signer_name: signerName.trim(),
        signer_role: signerRole.trim() || "Principal Investigator",
        decision,
        review_notes: reviewNotes.trim(),
      });
      if (result) {
        setLocalSignoffs((prev) => [
          result.signoff,
          ...prev.filter((item) => item.signoff_id !== result.signoff.signoff_id),
        ]);
        setReviewNotes("");
        pushToast(
          isZh ? "科学家签审已记录并生成 SHA-256 签名" : "Scientist sign-off recorded with SHA-256 signature",
          "success",
        );
      }
    } catch (error) {
      setSignoffError(error instanceof Error ? error.message : String(error));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section
      data-testid="scientific-report-panel"
      className="flex h-full min-h-0 flex-col bg-white text-[13px] text-slate-700"
    >
      {/* Sticky Editorial Header */}
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2">
        <div className="flex min-w-0 items-center gap-2">
          <button
            type="button"
            data-testid="scientific-report-back-button"
            onClick={onBack}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 py-1 text-[12px] font-medium text-slate-700 shadow-2xs transition hover:bg-[#F4F3EE] hover:text-slate-950 cursor-pointer"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{isZh ? "返回列表" : "Back"}</span>
          </button>
          <div className="flex min-w-0 items-center gap-1.5">
            <FileCheck2 className="h-4 w-4 shrink-0 text-emerald-700" />
            <h2 className="truncate text-[13px] font-semibold text-slate-900">
              {isZh ? "科研报告与签审" : "Scientific Report & Signoff"}
            </h2>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {resolvedRunId ? (
            <span
              title={resolvedRunId}
              className="hidden sm:inline-block rounded-md border border-[#E6E4DD] bg-white px-1.5 py-0.5 font-mono text-[10.5px] text-slate-500"
            >
              #{resolvedRunId.slice(-8)}
            </span>
          ) : null}
          {activeSessionId ? (
            <button
              type="button"
              data-testid="scientific-report-refresh"
              aria-label={isZh ? "刷新科研报告" : "Refresh report"}
              title={isZh ? "刷新科研报告" : "Refresh report"}
              disabled={isLoadingReport}
              onClick={() => void loadScientificReport(effectiveRunId)}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-[#E6E4DD] bg-white text-slate-600 transition hover:bg-[#F4F3EE] hover:text-slate-900 disabled:opacity-50 cursor-pointer"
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
              title={isZh ? "导出可复现科研卷宗 ZIP" : "Export research dossier ZIP"}
              className="inline-flex items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 py-1 text-[11.5px] font-medium text-slate-700 transition hover:bg-[#F4F3EE] hover:text-slate-950 disabled:opacity-50 cursor-pointer"
            >
              {isExportingDossier ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Download className="h-3.5 w-3.5" />
              )}
              <span className="hidden md:inline">{isZh ? "卷宗" : "Dossier"}</span>
            </button>
          ) : null}
        </div>
      </header>

      {/* Scrollable Body */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3.5 py-3.5">
        {/* 1. Methods & Research Contract */}
        {contract ? (
          <div
            data-testid="report-methods-card"
            className="rounded-xl border border-[#E6E4DD] bg-[#FAF9F6] p-3"
          >
            <div className="mb-2 flex items-center gap-1.5 text-[12px] font-semibold text-slate-900">
              <FlaskConical className="h-3.5 w-3.5 text-emerald-700" />
              <span>{isZh ? "研究设计与方法契约" : "Study Design & Methods Contract"}</span>
            </div>
            {contract.primary_question ? (
              <p className="mb-2 text-[12.5px] leading-relaxed text-slate-800">
                {contract.primary_question}
              </p>
            ) : null}
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11.5px]">
              {contract.modality ? (
                <div>
                  <dt className="text-slate-400">{isZh ? "组学模态" : "Modality"}</dt>
                  <dd className="font-mono text-slate-700">{contract.modality}</dd>
                </div>
              ) : null}
              {contract.inference_level ? (
                <div>
                  <dt className="text-slate-400">{isZh ? "推断层级" : "Inference Level"}</dt>
                  <dd className="font-mono text-slate-700">{contract.inference_level}</dd>
                </div>
              ) : null}
              {contract.comparison && contract.comparison !== "unspecified" ? (
                <div>
                  <dt className="text-slate-400">{isZh ? "对比设计" : "Comparison"}</dt>
                  <dd className="font-mono text-slate-700">{contract.comparison}</dd>
                </div>
              ) : null}
              {contract.experimental_unit && contract.experimental_unit !== "unspecified" ? (
                <div>
                  <dt className="text-slate-400">{isZh ? "实验单元" : "Experimental Unit"}</dt>
                  <dd className="font-mono text-slate-700">{contract.experimental_unit}</dd>
                </div>
              ) : null}
            </dl>
          </div>
        ) : null}

        {/* 2. Quality Gates */}
        {validations.length > 0 ? (
          <div
            data-testid="report-quality-gates"
            className="rounded-xl border border-[#E6E4DD] bg-white p-3 shadow-2xs"
          >
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="text-[12px] font-semibold text-slate-900">
                {isZh ? "确定性质量门禁" : "Deterministic Quality Gates"}
              </span>
              <span className="rounded-full bg-[#F4F3EE] px-2 py-0.5 font-mono text-[10.5px] text-slate-600">
                {passedCount}/{validations.length} {isZh ? "通过" : "passed"}
              </span>
            </div>
            <ul className="space-y-1.5">
              {validations.map((check, index) => {
                const sev = String(check.severity ?? "").toUpperCase();
                const isFail = sev === "HARD_FAIL" || (!check.passed && sev !== "WARN" && sev !== "INFO");
                const isWarn = !isFail && (sev === "WARN" || !check.passed);
                return (
                  <li
                    key={`${check.gate_type}-${check.check_name}-${index}`}
                    className="flex items-start gap-2 rounded-lg border border-[#EFECE5] bg-[#FAF9F6]/70 px-2.5 py-2 text-[12px]"
                  >
                    {isFail ? (
                      <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />
                    ) : isWarn ? (
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                    ) : (
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium text-slate-800">
                          {check.check_name.replace(/_/g, " ")}
                        </span>
                        <span className="rounded bg-[#EFECE5] px-1.5 py-0 font-mono text-[10px] uppercase text-slate-500">
                          {check.gate_type}
                        </span>
                        <span
                          className={`rounded px-1.5 py-0 font-mono text-[10px] font-medium ${
                            isFail
                              ? "bg-rose-100 text-rose-800"
                              : isWarn
                                ? "bg-amber-100 text-amber-900"
                                : "bg-emerald-100 text-emerald-800"
                          }`}
                        >
                          {isFail ? "HARD_FAIL" : isWarn ? "WARN" : "PASS"}
                        </span>
                      </div>
                      {check.message ? (
                        <p className="mt-0.5 text-[11.5px] leading-relaxed text-slate-600">
                          {check.message}
                        </p>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}

        {/* 3. Critic Review & Statistical Assumptions / Caveats */}
        {criticReview || caveats.hasCaveats ? (
          <div
            data-testid="report-caveats-section"
            className="rounded-xl border border-amber-200/80 bg-amber-50/40 p-3"
          >
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12px] font-semibold text-slate-900">
                <ShieldAlert className="h-3.5 w-3.5 text-amber-700" />
                <span>{isZh ? "统计假设审查与局限" : "Statistical Review & Caveats"}</span>
              </div>
              {criticReview?.verdict ? (
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${verdictBadgeTone(
                    criticReview.verdict,
                  )}`}
                >
                  {criticReview.verdict}
                </span>
              ) : null}
            </div>
            {criticReview?.summary ? (
              <p className="mb-2 text-[12px] leading-relaxed text-slate-700">
                {criticReview.summary}
              </p>
            ) : null}
            {criticReview?.findings && criticReview.findings.length > 0 ? (
              <ul className="space-y-1.5">
                {criticReview.findings.map((finding, idx) => (
                  <li
                    key={finding.finding_id || idx}
                    className="rounded-lg border border-[#E6E4DD] bg-white px-2.5 py-2 text-[12px]"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className="rounded bg-amber-100 px-1.5 py-0 font-mono text-[10px] font-semibold text-amber-900">
                        {finding.severity}
                      </span>
                      <span className="font-medium text-slate-800">
                        {finding.target_gene_or_claim || finding.category}
                      </span>
                    </div>
                    <p className="mt-1 text-[11.5px] text-slate-600">{finding.description}</p>
                    {finding.recommendation ? (
                      <p className="mt-1 text-[11.5px] text-emerald-800">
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

        {/* 4. Claims & Supporting Artifacts */}
        {claims.length > 0 ? (
          <div
            data-testid="report-claims-section"
            className="rounded-xl border border-[#E6E4DD] bg-white p-3 shadow-2xs"
          >
            <div className="mb-2 text-[12px] font-semibold text-slate-900">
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
                    className="rounded-lg border border-[#EFECE5] bg-[#FAF9F6]/70 p-2.5"
                  >
                    <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[10.5px] font-mono">
                      <span className="rounded bg-[#EFECE5] px-1.5 py-0.5 text-slate-600">
                        {claim.claim_type}
                      </span>
                      {claim.status ? (
                        <span className="rounded bg-amber-100/80 px-1.5 py-0.5 text-amber-900">
                          {claim.status}
                        </span>
                      ) : null}
                      {claim.confidence ? (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                          {isZh ? "置信度" : "confidence"}: {claim.confidence}
                        </span>
                      ) : null}
                      {claim.allowed_inference ? (
                        <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-emerald-800">
                          {claim.allowed_inference}
                        </span>
                      ) : null}
                    </div>
                    <p className="text-[12.5px] leading-relaxed text-slate-800">
                      {claim.statement}
                    </p>
                    {claim.limitations && claim.limitations.length > 0 ? (
                      <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11.5px] text-amber-900/90">
                        {claim.limitations.map((lim, limIdx) => (
                          <li key={limIdx}>{lim}</li>
                        ))}
                      </ul>
                    ) : null}
                    {artifactList.length > 0 ? (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-slate-500">
                          {isZh ? "证据产物：" : "Artifacts:"}
                        </span>
                        {artifactList.map((filename) => (
                          <button
                            key={filename}
                            type="button"
                            onClick={() => void previewArtifactByName(filename)}
                            className="inline-flex items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 py-0.5 font-mono text-[11px] text-emerald-800 transition hover:border-emerald-300 hover:bg-emerald-50/50 cursor-pointer"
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

        {/* 5. Structured Scientific Report Document */}
        <div
          data-testid="report-document-section"
          className="rounded-xl border border-[#E6E4DD] bg-white p-3.5 shadow-2xs"
        >
          <div className="mb-2 flex items-center justify-between gap-2 border-b border-[#F1EFE9] pb-2">
            <span className="text-[12px] font-semibold text-slate-900">
              {report?.title || (isZh ? "结构化科研报告" : "Structured Scientific Report")}
            </span>
            {report?.generated_at ? (
              <span className="font-mono text-[10.5px] text-slate-400">
                {formatTimestamp(report.generated_at)}
              </span>
            ) : null}
          </div>

          {isLoadingReport ? (
            <div
              data-testid="scientific-report-loading"
              className="flex items-center gap-2 py-6 text-[12px] text-slate-500"
            >
              <Loader2 className="h-4 w-4 animate-spin text-emerald-700" />
              <span>{isZh ? "正在加载结构化科研报告…" : "Loading scientific report…"}</span>
            </div>
          ) : report ? (
            <div className="space-y-2.5">
              {report.abstract ? (
                <p className="rounded-lg border border-[#EFECE5] bg-[#FAF9F6] px-3 py-2 text-[12px] leading-relaxed text-slate-700">
                  {report.abstract}
                </p>
              ) : null}
              <div className="text-[13px] leading-relaxed text-slate-800">
                <MarkdownRenderer content={report.markdown_content} density="preview" />
              </div>
            </div>
          ) : (
            <div
              data-testid="scientific-report-unavailable"
              className="rounded-lg border border-dashed border-[#E6E4DD] bg-[#FAF9F6] px-3 py-3 text-[12px] text-slate-500"
            >
              <p>
                {isZh
                  ? "当前会话尚未生成冻结版结构化科研报告，完成差异表达或分析归档后可在此查看。"
                  : "No frozen scientific report is available yet for this session."}
              </p>
            </div>
          )}
        </div>

        {/* 6. Interactive Scientist Signoff */}
        <div
          data-testid="scientist-signoff-section"
          className="rounded-xl border border-[#E6E4DD] bg-[#FAF9F6] p-3.5"
        >
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <ShieldCheck className="h-4 w-4 text-emerald-700" />
              <h3 className="text-[12.5px] font-semibold text-slate-900">
                {isZh ? "科学家签审 (Scientist Sign-off)" : "Scientist Sign-off"}
              </h3>
            </div>
            {activeSignoff ? (
              <span
                className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${decisionBadgeTone(
                  activeSignoff.decision,
                )}`}
              >
                {formatDecisionLabel(activeSignoff.decision, isZh)}
              </span>
            ) : null}
          </div>

          {/* Existing Signoff History */}
          {signoffHistory.length > 0 ? (
            <div data-testid="scientist-signoff-history" className="mb-3 space-y-2">
              {signoffHistory.map((item) => (
                <div
                  key={item.signoff_id}
                  className="rounded-lg border border-emerald-200/80 bg-white p-2.5 text-[12px] shadow-2xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="font-medium text-slate-900">
                      {item.signer_name}
                      {item.signer_role ? (
                        <span className="ml-1.5 font-normal text-slate-500">
                          · {item.signer_role}
                        </span>
                      ) : null}
                    </div>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${decisionBadgeTone(
                        item.decision,
                      )}`}
                    >
                      {formatDecisionLabel(item.decision, isZh)}
                    </span>
                  </div>
                  {item.review_notes ? (
                    <p className="mt-1.5 text-[12px] leading-relaxed text-slate-700">
                      {item.review_notes}
                    </p>
                  ) : null}
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[10.5px] text-slate-400">
                    {item.signed_at ? <span>{formatTimestamp(item.signed_at)}</span> : null}
                    {item.signature_hash ? (
                      <span title={item.signature_hash}>
                        SHA-256: {item.signature_hash.slice(0, 12)}
                      </span>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          ) : null}

          {/* Signoff Form (shown when current run has not been signed yet) */}
          {!activeSignoff ? (
            <form
              data-testid="scientist-signoff-form"
              onSubmit={(e) => void handleSubmitSignoff(e)}
              className="space-y-2.5"
            >
              <div>
                <span className="mb-1 block text-[11.5px] font-medium text-slate-600">
                  {isZh ? "签审结论" : "Review Decision"}
                </span>
                <div
                  role="radiogroup"
                  aria-label={isZh ? "签审结论" : "Review Decision"}
                  className="grid grid-cols-3 gap-1.5"
                >
                  {(
                    [
                      {
                        value: "APPROVED_FOR_PUBLICATION" as const,
                        label: isZh ? "批准通过" : "Approve",
                        activeClass: "border-emerald-600 bg-emerald-50 text-emerald-900",
                      },
                      {
                        value: "REVISE_REQUIRED" as const,
                        label: isZh ? "需修订" : "Needs Revision",
                        activeClass: "border-amber-500 bg-amber-50 text-amber-950",
                      },
                      {
                        value: "REJECTED" as const,
                        label: isZh ? "驳回" : "Reject",
                        activeClass: "border-rose-500 bg-rose-50 text-rose-900",
                      },
                    ]
                  ).map((option) => {
                    const selected = decision === option.value;
                    return (
                      <button
                        key={option.value}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        data-testid={`signoff-decision-${option.value}`}
                        onClick={() => setDecision(option.value)}
                        className={`rounded-lg border px-2 py-1.5 text-[11.5px] font-medium transition cursor-pointer ${
                          selected
                            ? option.activeClass
                            : "border-[#E6E4DD] bg-white text-slate-600 hover:bg-[#F4F3EE]"
                        }`}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <label className="block">
                  <span className="mb-1 block text-[11.5px] font-medium text-slate-600">
                    {isZh ? "签审科学家姓名" : "Reviewer Name"}
                  </span>
                  <input
                    type="text"
                    required
                    data-testid="signoff-signer-name"
                    value={signerName}
                    onChange={(e) => setSignerName(e.target.value)}
                    placeholder={isZh ? "例如：张研究员" : "e.g. Dr. Jane Chen"}
                    className="w-full rounded-lg border border-[#E6E4DD] bg-white px-2.5 py-1.5 text-[12.5px] text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none"
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block text-[11.5px] font-medium text-slate-600">
                    {isZh ? "角色 / 职称" : "Role"}
                  </span>
                  <input
                    type="text"
                    data-testid="signoff-signer-role"
                    value={signerRole}
                    onChange={(e) => setSignerRole(e.target.value)}
                    placeholder={isZh ? "课题负责人" : "Principal Investigator"}
                    className="w-full rounded-lg border border-[#E6E4DD] bg-white px-2.5 py-1.5 text-[12.5px] text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none"
                  />
                </label>
              </div>

              <label className="block">
                <span className="mb-1 block text-[11.5px] font-medium text-slate-600">
                  {isZh ? "签审意见与统计局限备注" : "Review Notes & Caveats"}
                </span>
                <textarea
                  rows={3}
                  data-testid="signoff-review-notes"
                  value={reviewNotes}
                  onChange={(e) => setReviewNotes(e.target.value)}
                  placeholder={
                    isZh
                      ? "记录方法学复核意见、样本量局限说明或后续实验验证要求…"
                      : "Record methodological review notes, sample size caveats, or follow-up requirements…"
                  }
                  className="w-full resize-none rounded-lg border border-[#E6E4DD] bg-white px-2.5 py-1.5 text-[12.5px] text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none"
                />
              </label>

              {signoffError ? (
                <p
                  role="alert"
                  data-testid="signoff-error"
                  className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-[11.5px] text-rose-800"
                >
                  {signoffError}
                </p>
              ) : null}

              <button
                type="submit"
                data-testid="signoff-submit-button"
                disabled={!resolvedRunId || !signerName.trim() || isSubmitting}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3 py-2 text-[12.5px] font-medium text-white shadow-2xs transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-45 cursor-pointer"
              >
                {isSubmitting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ShieldCheck className="h-3.5 w-3.5" />
                )}
                <span>
                  {isSubmitting
                    ? isZh
                      ? "正在提交签审…"
                      : "Submitting sign-off…"
                    : isZh
                      ? "提交科学家签审"
                      : "Submit Scientist Sign-off"}
                </span>
              </button>
              {!resolvedRunId ? (
                <p className="text-[11px] text-slate-500">
                  {isZh
                    ? "需关联已完成的分析运行后方可提交不可篡改签审。"
                    : "A finalized analysis run ID is required before signing off."}
                </p>
              ) : null}
            </form>
          ) : (
            <p className="text-[11.5px] text-slate-500">
              {isZh
                ? "本次分析运行已完成不可篡改 SHA-256 科学家签审封存。"
                : "This analysis run has been sealed with an immutable SHA-256 scientist sign-off."}
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
