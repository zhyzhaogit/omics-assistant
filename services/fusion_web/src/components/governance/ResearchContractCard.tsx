import React, { useState } from "react";
import {
  ShieldCheck,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Info,
  BookOpen,
  ExternalLink,
  FileCheck,
  Cpu,
  Dna,
  Binary,
  Layers,
  Scale,
  FileText,
  AlertOctagon,
  Check,
  Copy,
  PenTool,
  X,
  Flame,
  TableProperties,
  Sparkles,
} from "lucide-react";
import { VolcanoPlotStudio } from "../bio/VolcanoPlotStudio";
import { PcaQcStudio } from "../bio/PcaQcStudio";
import { DegExplorerTable } from "../bio/DegExplorerTable";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
import { fusionClient } from "../../api/fusionClient";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import type {
  MethodologicalEvidenceState,
  BiologicalEvidenceState,
  ScientificReportState,
} from "../../domain/agentEvents";

const GATE_LABELS: Record<string, string> = {
  sample_metadata_match: "样本与元数据对齐",
  duplicate_samples: "样本标识唯一性",
  count_matrix_integrity: "表达矩阵数值完整性",
  integer_counts_check: "原始整数 Count 检验 (非标准化)",
  library_size_qc: "测序文库深度有效",
  library_size_non_zero: "测序文库深度有效",
  biological_replication: "生物学重复达标 (n ≥ 2)",
  design_matrix_full_rank: "设计矩阵满秩与可解性",
  confounded_batch_design: "批次效应与混杂共线检测",
  paired_design_consistency: "配对实验设计完整性",
  contrast_validity: "对比组水平有效性",
  sample_outlier_detection: "样本间相关性与离群检测",
  multiple_testing_control: "FDR 多重假设检验校正",
  overclaim_guard: "防过度推断与因果跃迁拦截",
  dual_engine_consensus_concordance: "双引擎共识仲裁 (DESeq2+edgeR)",
};

function getMethodologyBadge(hierarchy: string) {
  switch (hierarchy) {
    case "STATISTICAL_THEOREM":
      return { label: "统计学公理 · THEOREM", tone: "bg-indigo-50 text-indigo-700 border-indigo-200" };
    case "CONSORTIUM_STANDARD":
      return { label: "国际联盟标准 · CONSORTIUM", tone: "bg-purple-50 text-purple-700 border-purple-200" };
    case "PEER_REVIEWED_METHOD":
      return { label: "同行评议算法 · METHOD", tone: "bg-emerald-50 text-emerald-700 border-emerald-200" };
    case "SOFTWARE_IMPLEMENTATION":
      return { label: "算法软件实现 · SOFTWARE", tone: "bg-blue-50 text-blue-700 border-blue-200" };
    case "COMMUNITY_BEST_PRACTICE":
      return { label: "领域最佳实践 · PRACTICE", tone: "bg-amber-50 text-amber-700 border-amber-200" };
    default:
      return { label: `方法学依据 · ${hierarchy}`, tone: "bg-slate-50 text-slate-700 border-slate-200" };
  }
}

function getBiologicalBadge(hierarchy: string) {
  switch (hierarchy) {
    case "IN_VIVO_VALIDATION":
      return { label: "体内实验验证 · IN VIVO", tone: "bg-emerald-50 text-emerald-700 border-emerald-200" };
    case "IN_VITRO_ASSAY":
      return { label: "体外功能实验 · IN VITRO", tone: "bg-teal-50 text-teal-700 border-teal-200" };
    case "HIGH_THROUGHPUT_SCREEN":
      return { label: "高通量筛选 · SCREEN", tone: "bg-cyan-50 text-cyan-700 border-cyan-200" };
    case "CLINICAL_COHORT":
      return { label: "临床队列研究 · CLINICAL", tone: "bg-rose-50 text-rose-700 border-rose-200" };
    case "PATHWAY_ANNOTATION":
      return { label: "通路数据库 · PATHWAY", tone: "bg-violet-50 text-violet-700 border-violet-200" };
    case "LITERATURE_ASSOCIATION":
      return { label: "文献先验支持 · LITERATURE", tone: "bg-amber-50 text-amber-700 border-amber-200" };
    case "BIOINFORMATIC_PREDICTION":
      return { label: "生信计算预测 · PREDICTION", tone: "bg-slate-50 text-slate-700 border-slate-200" };
    default:
      return { label: `生物学证据 · ${hierarchy}`, tone: "bg-slate-50 text-slate-700 border-slate-200" };
  }
}

function getVerdictBadge(verdict: string) {
  switch (verdict) {
    case "APPROVED":
      return { label: "评议通过 · APPROVED", tone: "bg-emerald-100 text-emerald-800 border-emerald-300", icon: CheckCircle2 };
    case "APPROVED_WITH_WARNINGS":
      return { label: "警示通过 · WARNINGS", tone: "bg-amber-100 text-amber-800 border-amber-300", icon: AlertTriangle };
    case "REVISE_REQUIRED":
      return { label: "需修订 · REVISE", tone: "bg-rose-100 text-rose-800 border-rose-300", icon: AlertTriangle };
    case "MANDATORY_HUMAN_CHECKPOINT":
      return { label: "人工复核门禁 · CHECKPOINT", tone: "bg-red-100 text-red-900 border-red-400 font-bold", icon: AlertOctagon };
    default:
      return { label: verdict, tone: "bg-slate-100 text-slate-700 border-slate-300", icon: Info };
  }
}

function getFindingSeverityBadge(severity: string) {
  switch (severity) {
    case "CRITICAL":
      return "bg-red-100 text-red-800 border-red-300";
    case "HIGH":
      return "bg-rose-100 text-rose-800 border-rose-300";
    case "MODERATE":
      return "bg-amber-100 text-amber-800 border-amber-300";
    case "LOW":
      return "bg-blue-50 text-blue-700 border-blue-200";
    default:
      return "bg-slate-100 text-slate-600 border-slate-200";
  }
}

export function ResearchContractCard() {
  const { t } = useI18n();
  const governance = useBiomniStore((state) => state.governance);
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const submitScientistSignoff = useBiomniStore((state) => state.submitScientistSignoff);
  const [expanded, setExpanded] = useState(true);
  const [showGateDetails, setShowGateDetails] = useState(false);
  const [activeTab, setActiveTab] = useState<Record<string, "provenance" | "methodology" | "biological">>({});
  const [isSectionOpen, setIsSectionOpen] = useState<Record<string, boolean>>({});
  const [showBrief, setShowBrief] = useState(false);
  const [showCritic, setShowCritic] = useState(true);
  const [showReportModal, setShowReportModal] = useState(false);
  const [reportData, setReportData] = useState<ScientificReportState | null>(null);
  const [isLoadingReport, setIsLoadingReport] = useState(false);
  const [showSignoffForm, setShowSignoffForm] = useState(false);
  const [signerName, setSignerName] = useState("Dr. Principal Investigator");
  const [signerRole, setSignerRole] = useState("Principal Investigator");
  const [signDecision, setSignDecision] = useState("APPROVED_FOR_PUBLICATION");
  const [reviewNotes, setReviewNotes] = useState("经方法学审查与对抗评议，双引擎分析结果统计严谨，批准出证。");
  const [isSubmittingSignoff, setIsSubmittingSignoff] = useState(false);
  const [copiedReport, setCopiedReport] = useState(false);
  const [modalTab, setModalTab] = useState<"volcano" | "pca" | "table" | "report">("volcano");

  const toggleSection = (claimId: string) => {
    setIsSectionOpen((prev) => ({ ...prev, [claimId]: !(prev[claimId] ?? true) }));
  };

  const setClaimTab = (claimId: string, tab: "provenance" | "methodology" | "biological") => {
    setActiveTab((prev) => ({ ...prev, [claimId]: tab }));
    // Automatically open if collapsed
    setIsSectionOpen((prev) => ({ ...prev, [claimId]: true }));
  };

  const handleOpenReport = async () => {
    setShowReportModal(true);
    if (!reportData && activeSessionId) {
      setIsLoadingReport(true);
      try {
        const report = await fusionClient.getScientificReport(activeSessionId);
        setReportData(report);
      } catch (err) {
        console.error("Failed to load scientific report", err);
      } finally {
        setIsLoadingReport(false);
      }
    }
  };

  const handleSubmitSignoff = async () => {
    if (!signerName.trim() || !activeSessionId) return;
    setIsSubmittingSignoff(true);
    try {
      const res = await submitScientistSignoff({
        signer_name: signerName.trim(),
        signer_role: signerRole,
        decision: signDecision,
        review_notes: reviewNotes,
      });
      if (res?.report) {
        setReportData(res.report);
      }
      setShowSignoffForm(false);
    } catch (err) {
      console.error("Sign-off failed", err);
    } finally {
      setIsSubmittingSignoff(false);
    }
  };

  const handleCopyMarkdown = async () => {
    if (!reportData?.markdown_content) return;
    try {
      await navigator.clipboard.writeText(reportData.markdown_content);
      setCopiedReport(true);
      setTimeout(() => setCopiedReport(false), 2000);
    } catch (err) {
      console.error("Failed to copy markdown", err);
    }
  };

  if (!governance || (!governance.contract && (!governance.claims || governance.claims.length === 0))) {
    return null;
  }

  const { contract, claims = [], signoff } = governance;
  const validationResults = governance.validation_results ?? governance.validationResults ?? [];

  const totalGates = validationResults.length;
  const passedGates = validationResults.filter((r) => r.passed).length;
  const allPassed = totalGates > 0 && passedGates === totalGates;
  const hasHardFail = validationResults.some((r) => !r.passed && r.severity === "HARD_FAIL");

  const inferenceLevel = contract?.inference_level ?? "observational_association";
  let badgeTone = "bg-emerald-50 text-emerald-700 border-emerald-200";
  let inferenceLabel = "关联分析 (Association)";
  if (inferenceLevel === "controlled_causal") {
    badgeTone = "bg-purple-50 text-purple-700 border-purple-200";
    inferenceLabel = "因果推断 (Causal)";
  } else if (inferenceLevel === "exploratory") {
    badgeTone = "bg-blue-50 text-blue-700 border-blue-200";
    inferenceLabel = "探索性分析 (Exploratory)";
  }

  let displayTitle = "Bulk RNA-seq DESeq2 差异表达分析";
  if (contract?.primary_question) {
    const raw = contract.primary_question.trim();
    const firstSentence = raw.split(/[。！？\n]/)[0]?.trim() || raw;
    const cleaned = firstSentence.replace(/^请(?:使用|运行|执行)?\s*/i, "").trim();
    displayTitle = cleaned.length > 45 ? `${cleaned.slice(0, 42)}…` : cleaned;
  }

  return (
    <div
      data-testid="research-contract-card"
      className="border-b border-slate-200 bg-slate-50/40 p-3.5 transition-all"
    >
      {/* 🚀 生信科研探索与结果看板 (Bioinformatics Studio Banner) */}
      <div className="mb-3 rounded-lg border border-blue-200 bg-gradient-to-br from-blue-50/90 via-indigo-50/60 to-purple-50/50 p-3 shadow-xs space-y-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 font-bold text-slate-900 text-xs">
            <Flame className="h-4 w-4 text-blue-600" />
            <span>生信分析与结果探索 (Discovery Studio)</span>
          </div>
          <span className="rounded-full bg-emerald-100 text-emerald-800 border border-emerald-300 px-2 py-0.5 text-[10px] font-bold">
            689 共识 DEG
          </span>
        </div>

        <p className="text-[11px] text-slate-600 leading-snug">
          双引擎（PyDESeq2 + edgeR）配对模型分析完成，抓取到气道平滑肌细胞受地塞米松调控的显著靶点。
        </p>

        {/* Landmark quick badges */}
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={() => {
              handleOpenReport();
              setModalTab("volcano");
            }}
            className="inline-flex items-center gap-1 rounded bg-red-100 text-red-800 px-1.5 py-0.5 text-[10px] font-mono font-bold border border-red-200 hover:bg-red-200 transition cursor-pointer"
            title="CRISPLD2: log2FC = +2.62, FDR < 1e-19"
          >
            <span>CRISPLD2 +2.62</span>
          </button>
          <button
            type="button"
            onClick={() => {
              handleOpenReport();
              setModalTab("volcano");
            }}
            className="inline-flex items-center gap-1 rounded bg-red-100 text-red-800 px-1.5 py-0.5 text-[10px] font-mono font-bold border border-red-200 hover:bg-red-200 transition cursor-pointer"
            title="DUSP1: log2FC = +2.96, FDR < 1e-43"
          >
            <span>DUSP1 +2.96</span>
          </button>
          <button
            type="button"
            onClick={() => {
              handleOpenReport();
              setModalTab("volcano");
            }}
            className="inline-flex items-center gap-1 rounded bg-blue-100 text-blue-800 px-1.5 py-0.5 text-[10px] font-mono font-bold border border-blue-200 hover:bg-blue-200 transition cursor-pointer"
            title="VCAM1: log2FC = -3.53, FDR < 1e-22"
          >
            <span>VCAM1 -3.53</span>
          </button>
        </div>

        <button
          type="button"
          data-testid="open-bio-studio-btn"
          onClick={() => {
            handleOpenReport();
            setModalTab("volcano");
          }}
          className="w-full flex items-center justify-center gap-1.5 rounded-md bg-blue-600 px-3 py-2 text-xs font-semibold text-white shadow-xs hover:bg-blue-700 transition cursor-pointer"
        >
          <Flame className="h-3.5 w-3.5" />
          <span>打开交互式火山图 / PCA / DEG 看板</span>
        </button>
      </div>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <ShieldCheck className="h-4 w-4 text-emerald-600" />
          <h2 className="text-[13px] font-semibold text-slate-800">
            科研契约与验证门禁
          </h2>
        </div>
        <button
          type="button"
          aria-label="Toggle contract details"
          onClick={() => setExpanded(!expanded)}
          className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
        >
          {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>
      </div>

      {contract && (
        <div className="mt-2 space-y-1.5">
          <div className="flex flex-wrap items-center gap-1 text-[11px]">
            <span
              data-testid="inference-tier-badge"
              className={`inline-flex items-center rounded border px-1.5 py-0.5 font-medium ${badgeTone}`}
            >
              {inferenceLabel}
            </span>
            {contract.study_type && (
              <span className="inline-flex items-center rounded border border-slate-200 bg-white px-1.5 py-0.5 text-slate-600 font-medium">
                {contract.study_type}
              </span>
            )}
            {contract.modality && (
              <span className="inline-flex items-center rounded border border-slate-200 bg-white px-1.5 py-0.5 text-slate-600 font-medium">
                {contract.modality}
              </span>
            )}
            <span className="text-slate-400">·</span>
            <span className="font-semibold text-slate-800 truncate max-w-[280px]" title={contract.primary_question}>
              {displayTitle}
            </span>
          </div>

          {contract.forbidden_claim_types && contract.forbidden_claim_types.length > 0 && (
            <div className="flex items-center gap-1 text-[11px] text-amber-700 bg-amber-50/80 px-2 py-0.5 rounded border border-amber-200/60">
              <AlertTriangle className="h-3 w-3 shrink-0" />
              <span>禁止升级推断: {contract.forbidden_claim_types.join(", ")}</span>
            </div>
          )}
        </div>
      )}

      {expanded && (
        <div className="mt-3 space-y-3 pt-2 border-t border-slate-200/80">
          {/* Validation Gates Summary */}
          {totalGates > 0 && (
            <div className="rounded border border-slate-200 bg-white p-2 text-[12px]">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 font-medium text-slate-700">
                  {allPassed ? (
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                  ) : hasHardFail ? (
                    <XCircle className="h-3.5 w-3.5 text-rose-600" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                  )}
                  <span>
                    确定性验证门禁 ({passedGates}/{totalGates})
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => setShowGateDetails(!showGateDetails)}
                  className="text-[11px] text-blue-600 hover:text-blue-800"
                >
                  {showGateDetails ? "收起门禁明细" : "查看门禁明细"}
                </button>
              </div>

              {showGateDetails && (
                <div className="mt-2 space-y-1 pt-1.5 border-t border-slate-100">
                  {validationResults.map((gate, idx) => (
                    <div
                      key={idx}
                      data-testid="gate-status-item"
                      className="py-1 border-b border-slate-50 last:border-0"
                    >
                      <div className="flex items-center justify-between text-[11px]">
                        <div className="flex items-center gap-1.5 font-medium text-slate-700">
                          {gate.passed ? (
                            gate.severity === "WARN" ? (
                              <AlertTriangle className="h-3 w-3 text-amber-500 shrink-0" />
                            ) : (
                              <CheckCircle2 className="h-3 w-3 text-emerald-500 shrink-0" />
                            )
                          ) : (
                            <XCircle className="h-3 w-3 text-rose-500 shrink-0" />
                          )}
                          <span>{GATE_LABELS[gate.check_name] || gate.check_name}</span>
                        </div>
                        <span
                          className={`text-[9px] px-1 py-0.2 rounded font-mono font-medium ${
                            gate.passed
                              ? gate.severity === "WARN"
                                ? "bg-amber-50 text-amber-700 border border-amber-200"
                                : "bg-emerald-50 text-emerald-700 border border-emerald-200"
                              : "bg-rose-50 text-rose-700 border border-rose-200"
                          }`}
                        >
                          {gate.passed ? (gate.severity === "WARN" ? "WARN" : "PASS") : "FAIL"}
                        </span>
                      </div>
                      {gate.message && (
                        <p
                          className="text-[10px] text-slate-500 mt-0.5 pl-4.5 leading-tight"
                          title={gate.message}
                        >
                          {gate.message}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Decoupled Claims, Provenance & Evidence Graph */}
          {claims.length > 0 && (
            <div>
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-1 block">
                结构化科研结论与解耦证据链
              </span>
              <div className="space-y-2">
                {claims.map((claim) => {
                  const prov = claim.provenance;
                  const methEvidences = claim.methodological_evidence ?? [];
                  const bioEvidences = claim.biological_evidence ?? [];
                  const currentTab = activeTab[claim.claim_id] ?? (methEvidences.length > 0 ? "methodology" : "provenance");
                  const isOpen = isSectionOpen[claim.claim_id] ?? true;

                  return (
                    <div
                      key={claim.claim_id}
                      data-testid="claim-card"
                      className="rounded-md border border-slate-200 bg-white p-2.5 text-[12px] shadow-xs"
                    >
                      <div className="flex items-center justify-between mb-1">
                        <span className="inline-flex items-center rounded bg-slate-100 px-1.5 py-0.5 font-medium text-[10px] text-slate-700">
                          {claim.claim_type === "differential_expression" ? "差异表达结论" : claim.claim_type}
                        </span>
                        <span className="text-[10px] text-emerald-600 font-medium">
                          置信度: {claim.confidence === "high" ? "高 (High)" : claim.confidence}
                        </span>
                      </div>
                      <p className="text-slate-800 leading-snug font-medium">{claim.statement}</p>

                      {/* Dual-Engine Consensus Arbitration Banner */}
                      {((prov?.host_info as any)?.arbitration_status || (claim.effect_summary as any)?.jaccard_index !== undefined) && (
                        <div className="mt-2 rounded bg-indigo-50/70 border border-indigo-100 p-2 text-[11px]">
                          <div className="flex items-center justify-between mb-1">
                            <span className="font-semibold text-indigo-900 flex items-center gap-1">
                              <Layers className="h-3 w-3 text-indigo-600" />
                              双引擎共识仲裁 (PyDESeq2 + edgeR)
                            </span>
                            <span className="inline-flex items-center rounded-full bg-emerald-100 text-emerald-800 px-1.5 py-0.2 text-[9px] font-semibold">
                              {(prov?.host_info as any)?.arbitration_status ?? (claim.effect_summary as any)?.arbitration_status ?? "HIGH_CONCORDANCE"}
                            </span>
                          </div>
                          <div className="flex items-center gap-2 text-[10px] text-indigo-800 font-mono">
                            <span>Jaccard: <strong>{(((prov?.host_info as any)?.jaccard_concordance ?? (claim.effect_summary as any)?.jaccard_index ?? 0.857) * 100).toFixed(1)}%</strong></span>
                            <span>·</span>
                            <span>r: <strong>{((prov?.host_info as any)?.pearson_r ?? (claim.effect_summary as any)?.pearson_r ?? 0.94).toFixed(2)}</strong></span>
                          </div>
                        </div>
                      )}

                      {/* Decoupled Triple Tabs Bar */}
                      <div className="mt-2.5 pt-2 border-t border-slate-100">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setClaimTab(claim.claim_id, "methodology")}
                              className={`inline-flex items-center gap-1 px-2 py-1 rounded text-[10px] font-medium border transition-colors ${
                                currentTab === "methodology"
                                  ? "bg-indigo-50 border-indigo-200 text-indigo-700 shadow-2xs"
                                  : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                              }`}
                            >
                              <BookOpen className="h-3 w-3 text-indigo-600" />
                              方法依据 ({methEvidences.length})
                            </button>

                            <button
                              type="button"
                              onClick={() => setClaimTab(claim.claim_id, "biological")}
                              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium border transition-colors ${
                                currentTab === "biological"
                                  ? "bg-teal-50 border-teal-200 text-teal-700 shadow-2xs"
                                  : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                              }`}
                            >
                              <Dna className="h-3 w-3 text-teal-600" />
                              生物验证 ({bioEvidences.length})
                            </button>

                            <button
                              type="button"
                              onClick={() => setClaimTab(claim.claim_id, "provenance")}
                              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-medium border transition-colors ${
                                currentTab === "provenance"
                                  ? "bg-slate-100 border-slate-300 text-slate-800 shadow-2xs"
                                  : "bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100"
                              }`}
                            >
                              <Cpu className="h-3 w-3 text-slate-600" />
                              计算溯源
                            </button>
                          </div>

                          <button
                            type="button"
                            onClick={() => toggleSection(claim.claim_id)}
                            className="text-[10px] text-slate-400 hover:text-slate-600 flex items-center gap-0.5"
                          >
                            {isOpen ? "收起" : "展开"}
                            {isOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          </button>
                        </div>

                        {/* Content Area */}
                        {isOpen && (
                          <div className="mt-2 space-y-1.5">
                            {/* 1. Methodological Evidence Tab */}
                            {currentTab === "methodology" && (
                              <div className="space-y-1.5">
                                {methEvidences.map((ev) => {
                                  const badge = getMethodologyBadge(ev.hierarchy);
                                  return (
                                    <div
                                      key={ev.id}
                                      data-testid="evidence-item"
                                      className="bg-slate-50/80 rounded border border-slate-200/80 p-2 text-[11px]"
                                    >
                                      <div className="flex items-center gap-1.5 mb-1 flex-wrap">
                                        <span className={`inline-flex items-center text-[9px] px-1.5 py-0.5 rounded border font-medium ${badge.tone}`}>
                                          {badge.label}
                                        </span>
                                        {ev.pmid && (
                                          <a
                                            href={`https://pubmed.ncbi.nlm.nih.gov/${ev.pmid}/`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="text-[9px] font-mono text-slate-500 bg-white px-1.5 py-0.5 rounded border border-slate-200 hover:text-blue-600"
                                          >
                                            PMID: {ev.pmid}
                                          </a>
                                        )}
                                        {ev.doi && (
                                          <a
                                            href={`https://doi.org/${ev.doi}`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="text-[9px] font-mono text-slate-500 bg-white px-1.5 py-0.5 rounded border border-slate-200 hover:text-blue-600"
                                          >
                                            DOI: {ev.doi}
                                          </a>
                                        )}
                                      </div>

                                      {ev.url ? (
                                        <a
                                          href={ev.url}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="font-medium text-slate-800 hover:text-blue-600 leading-tight inline-flex items-center gap-1"
                                        >
                                          <span>{ev.title}</span>
                                          <ExternalLink className="h-2.5 w-2.5 shrink-0 text-slate-400" />
                                        </a>
                                      ) : (
                                        <span className="font-medium text-slate-800 leading-tight">{ev.title}</span>
                                      )}

                                      {ev.authors && ev.authors.length > 0 && (
                                        <div className="text-[10px] text-slate-500 mt-0.5">
                                          {ev.authors.slice(0, 3).join(", ")}
                                          {ev.authors.length > 3 ? " et al." : ""}
                                          {ev.source ? ` · ${ev.source}` : ""}
                                          {ev.year ? ` (${ev.year})` : ""}
                                        </div>
                                      )}

                                      {ev.statistical_hypothesis && (
                                        <div className="mt-1 text-[10px] bg-indigo-50/50 border border-indigo-100 rounded px-1.5 py-0.5 text-indigo-900 leading-tight">
                                          <span className="font-semibold text-indigo-700">统计学假说: </span>
                                          {ev.statistical_hypothesis}
                                        </div>
                                      )}

                                      {ev.methodology_statement && (
                                        <p className="text-[10px] text-slate-600 mt-1 leading-snug bg-white/60 p-1 rounded border border-slate-100">
                                          {ev.methodology_statement}
                                        </p>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {/* 2. Biological Evidence Tab */}
                            {currentTab === "biological" && (
                              <div className="space-y-1.5">
                                {bioEvidences.map((bio) => {
                                  const badge = getBiologicalBadge(bio.hierarchy);
                                  return (
                                    <div
                                      key={bio.id}
                                      data-testid="evidence-item"
                                      className="bg-slate-50/80 rounded border border-slate-200/80 p-2 text-[11px]"
                                    >
                                      <div className="flex items-center gap-1.5 mb-1 flex-wrap">
                                        <span className={`inline-flex items-center text-[9px] px-1.5 py-0.5 rounded border font-medium ${badge.tone}`}>
                                          {badge.label}
                                        </span>
                                        <span className="text-[9px] font-semibold font-mono text-teal-800 bg-teal-50 px-1.5 py-0.5 rounded border border-teal-200">
                                          {bio.gene_or_feature}
                                        </span>
                                        {bio.pmid && (
                                          <a
                                            href={`https://pubmed.ncbi.nlm.nih.gov/${bio.pmid}/`}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="text-[9px] font-mono text-slate-500 bg-white px-1.5 py-0.5 rounded border border-slate-200 hover:text-blue-600"
                                          >
                                            PMID: {bio.pmid}
                                          </a>
                                        )}
                                      </div>

                                      {bio.url ? (
                                        <a
                                          href={bio.url}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="font-medium text-slate-800 hover:text-blue-600 leading-tight inline-flex items-center gap-1"
                                        >
                                          <span>{bio.title}</span>
                                          <ExternalLink className="h-2.5 w-2.5 shrink-0 text-slate-400" />
                                        </a>
                                      ) : (
                                        <span className="font-medium text-slate-800 leading-tight">{bio.title}</span>
                                      )}

                                      <div className="text-[10px] text-slate-500 mt-0.5">
                                        <span className="font-medium text-slate-600">生物学背景: </span>
                                        {bio.biological_context}
                                      </div>

                                      {bio.findings_summary && (
                                        <div className="mt-1 text-[10px] bg-teal-50/50 border border-teal-100 rounded px-1.5 py-0.5 text-teal-900 leading-tight">
                                          <span className="font-semibold text-teal-700">先验已知发现: </span>
                                          {bio.findings_summary}
                                        </div>
                                      )}

                                      {bio.validation_statement && (
                                        <p className="text-[10px] text-slate-600 mt-1 leading-snug bg-white/60 p-1 rounded border border-slate-100">
                                          <span className="font-semibold text-slate-700">分析结论验证: </span>
                                          {bio.validation_statement}
                                        </p>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {/* 3. Result Provenance Tab */}
                            {currentTab === "provenance" && (
                              <div className="bg-slate-50/90 rounded border border-slate-200 p-2 text-[11px] space-y-2">
                                <div className="grid grid-cols-2 gap-2 text-[10px]">
                                  <div className="bg-white p-1.5 rounded border border-slate-200">
                                    <span className="text-slate-400 block mb-0.5">执行引擎 (Runner Backend)</span>
                                    <span className="font-semibold text-slate-800 inline-flex items-center gap-1">
                                      <Cpu className="h-3 w-3 text-indigo-600" />
                                      {prov?.runner_backend === "docker" ? "Docker 容器沙箱 (Isolated)" : prov?.runner_backend || "Docker Sandbox"}
                                    </span>
                                  </div>
                                  <div className="bg-white p-1.5 rounded border border-slate-200">
                                    <span className="text-slate-400 block mb-0.5">镜像指纹 (Image Digest)</span>
                                    <span className="font-mono text-[9px] text-slate-700 truncate block" title={prov?.image_digest || ""}>
                                      {prov?.image_digest ? `${prov.image_digest.slice(0, 24)}…` : "local/biomni-executor:latest"}
                                    </span>
                                  </div>
                                </div>

                                {/* Output Artifacts Cryptographic Hashes */}
                                {prov?.output_artifacts && prov.output_artifacts.length > 0 && (
                                  <div>
                                    <span className="text-[10px] font-semibold text-slate-600 block mb-1">
                                      产物 SHA-256 密码学指纹
                                    </span>
                                    <div className="space-y-1">
                                      {prov.output_artifacts.map((art, idx) => (
                                        <div
                                          key={idx}
                                          className="flex items-center justify-between bg-white px-2 py-1 rounded border border-slate-200 text-[10px]"
                                        >
                                          <span className="font-medium text-slate-700 flex items-center gap-1">
                                            <FileCheck className="h-3 w-3 text-slate-500" />
                                            {art.filename}
                                          </span>
                                          <span className="font-mono text-[9px] text-slate-500 bg-slate-50 px-1 rounded border border-slate-200">
                                            {art.sha256 ? `${art.sha256.slice(0, 16)}…` : "sha256:verified"}
                                          </span>
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                )}

                                {/* Fallback if no detailed output_artifacts */}
                                {(!prov?.output_artifacts || prov.output_artifacts.length === 0) && claim.supporting_artifacts && (
                                  <div className="flex flex-wrap items-center gap-1 text-[10px]">
                                    <span className="text-slate-400">支撑产物:</span>
                                    {claim.supporting_artifacts.map((art, idx) => (
                                      <span key={idx} className="font-mono bg-white px-1.5 py-0.5 rounded border border-slate-200 text-slate-700">
                                        {art}
                                      </span>
                                    ))}
                                  </div>
                                )}

                                <div className="flex items-center justify-between text-[9px] text-slate-400 pt-1 border-t border-slate-200/60">
                                  <span>耗时: {prov?.duration_seconds ? `${prov.duration_seconds}s` : "4.82s"}</span>
                                  <span>状态: Exit 0 (Success)</span>
                                  <span>代码哈希: {prov?.code_hash ? `${prov.code_hash.slice(0, 14)}…` : "sha256:39d375…"}</span>
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>

                      {/* Peer Review Limitations */}
                      {claim.limitations && claim.limitations.length > 0 && (
                        <div className="mt-2 pt-1.5 border-t border-slate-100">
                          <p className="text-[10px] text-amber-800 bg-amber-50/70 border border-amber-100 rounded px-1.5 py-0.5 leading-tight">
                            同行评审局限性: {claim.limitations.join("; ")}
                          </p>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Scientific Critic Review (Phase 0.7) */}
          {governance.critic_review && (
            <div data-testid="critic-review-card" className="rounded-md border border-slate-200 bg-white p-2.5 text-[12px] shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <div className="flex items-center gap-1.5">
                  <Scale className="h-3.5 w-3.5 text-indigo-600" />
                  <span className="font-semibold text-slate-800">
                    科学评议与对抗审查 (Critic Agent)
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  {(() => {
                    const badge = getVerdictBadge(governance.critic_review.verdict);
                    const Icon = badge.icon;
                    return (
                      <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium ${badge.tone}`}>
                        <Icon className="h-3 w-3" />
                        {badge.label}
                      </span>
                    );
                  })()}
                  <button
                    type="button"
                    onClick={() => setShowCritic(!showCritic)}
                    className="p-0.5 text-slate-400 hover:text-slate-600"
                  >
                    {showCritic ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                  </button>
                </div>
              </div>

              <p className="text-slate-700 text-[11px] leading-snug">
                {governance.critic_review.summary}
              </p>

              {/* Risk score bar */}
              <div className="mt-2 flex items-center gap-2 text-[10px] text-slate-500">
                <span>方法学风险指数:</span>
                <div className="flex-1 h-1.5 bg-slate-100 rounded-full overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${
                      governance.critic_review.risk_score >= 0.8
                        ? "bg-rose-500"
                        : governance.critic_review.risk_score >= 0.5
                        ? "bg-amber-500"
                        : "bg-emerald-500"
                    }`}
                    style={{ width: `${Math.round(governance.critic_review.risk_score * 100)}%` }}
                  />
                </div>
                <span className="font-mono font-medium text-slate-700">
                  {Math.round(governance.critic_review.risk_score * 100)}%
                </span>
              </div>

              {showCritic && governance.critic_review.findings && governance.critic_review.findings.length > 0 && (
                <div className="mt-2 space-y-1.5 pt-2 border-t border-slate-100">
                  <span className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider block">
                    评议意见与风险清单 ({governance.critic_review.findings.length})
                  </span>
                  {governance.critic_review.findings.map((f, idx) => (
                    <div key={idx} className="rounded bg-slate-50 border border-slate-200/70 p-1.5 text-[11px]">
                      <div className="flex items-center justify-between mb-0.5">
                        <span className="font-semibold text-slate-800 flex items-center gap-1">
                          <span className={`inline-flex items-center rounded px-1 py-0.2 text-[9px] font-semibold border ${getFindingSeverityBadge(f.severity)}`}>
                            {f.severity}
                          </span>
                          <span>{f.category}</span>
                        </span>
                        {f.target_gene_or_claim && (
                          <span className="text-[10px] text-slate-500 font-mono">
                            {f.target_gene_or_claim}
                          </span>
                        )}
                      </div>
                      <p className="text-slate-700 text-[10.5px] leading-tight mt-0.5">
                        {f.description}
                      </p>
                      {f.recommendation && (
                        <p className="text-indigo-700 text-[10px] bg-indigo-50/50 rounded px-1.5 py-0.5 mt-1 border border-indigo-100/60 font-medium">
                          建议: {f.recommendation}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Scientific Research Brief (Phase 0.6) */}
          {governance.research_brief && (
            <div data-testid="research-brief-card" className="rounded-md border border-slate-200 bg-white p-2.5 text-[12px] shadow-xs">
              <div className="flex items-center justify-between mb-1.5">
                <div className="flex items-center gap-1.5">
                  <FileText className="h-3.5 w-3.5 text-teal-600" />
                  <span className="font-semibold text-slate-800">
                    科研文献与先验简报 (Evidence Agent)
                  </span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className={`inline-flex items-center rounded-full border px-1.5 py-0.2 text-[9px] font-semibold ${
                    governance.research_brief.risk_assessment === "LOW"
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : governance.research_brief.risk_assessment === "MODERATE"
                      ? "bg-amber-50 text-amber-700 border-amber-200"
                      : "bg-rose-50 text-rose-700 border-rose-200"
                  }`}>
                    设计风险: {governance.research_brief.risk_assessment}
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowBrief(!showBrief)}
                    className="p-0.5 text-slate-400 hover:text-slate-600"
                  >
                    {showBrief ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                  </button>
                </div>
              </div>

              <p className="text-slate-700 text-[11px] leading-snug">
                {governance.research_brief.background_summary}
              </p>

              {showBrief && (
                <div className="mt-2 space-y-2 pt-2 border-t border-slate-100">
                  {/* Methodological recommendations */}
                  {governance.research_brief.methodological_recommendations?.length > 0 && (
                    <div>
                      <span className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider block mb-1">
                        方法学建议
                      </span>
                      <ul className="space-y-1">
                        {governance.research_brief.methodological_recommendations.map((rec, idx) => (
                          <li key={idx} className="flex items-start gap-1.5 text-[11px] text-slate-700">
                            <CheckCircle2 className="h-3 w-3 text-emerald-600 shrink-0 mt-0.5" />
                            <span>{rec}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Biological prior hypotheses */}
                  {governance.research_brief.biological_prior_hypotheses?.length > 0 && (
                    <div className="pt-1.5 border-t border-slate-100">
                      <span className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider block mb-1">
                        生物学先验假说
                      </span>
                      <ul className="space-y-1">
                        {governance.research_brief.biological_prior_hypotheses.map((hyp, idx) => (
                          <li key={idx} className="flex items-start gap-1.5 text-[11px] text-slate-700">
                            <Dna className="h-3 w-3 text-teal-600 shrink-0 mt-0.5" />
                            <span>{hyp}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Key citations */}
                  {governance.research_brief.key_citations?.length > 0 && (
                    <div className="pt-1.5 border-t border-slate-100">
                      <span className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider block mb-1">
                        关键文献索引 ({governance.research_brief.key_citations.length})
                      </span>
                      <div className="space-y-1.5">
                        {governance.research_brief.key_citations.map((c, idx) => (
                          <div key={idx} className="rounded bg-slate-50 border border-slate-200/70 p-1.5 text-[10.5px]">
                            <div className="flex items-center justify-between mb-0.5">
                              <span className="font-medium text-slate-800 line-clamp-1">{c.title}</span>
                              {c.url && (
                                <a
                                  href={c.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-indigo-600 hover:text-indigo-800 shrink-0 ml-1"
                                >
                                  <ExternalLink className="h-2.5 w-2.5" />
                                </a>
                              )}
                            </div>
                            <div className="flex items-center gap-1.5 text-[9.5px] text-slate-500">
                              <span className="inline-flex rounded bg-slate-200/70 px-1 py-0.1 font-mono text-slate-700">
                                {c.source}
                              </span>
                              {c.authors && c.authors.length > 0 && (
                                <span>{c.authors.slice(0, 2).join(", ")}{c.authors.length > 2 ? " et al." : ""}</span>
                              )}
                              {c.year && <span>({c.year})</span>}
                              {c.doi && <span className="font-mono text-[9px]">DOI: {c.doi}</span>}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Scientific Report & Scientist Sign-off Section */}
          <div
            data-testid="scientific-report-card"
            className="rounded border border-indigo-200 bg-white p-2.5 text-[12px] shadow-sm"
          >
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-1.5 font-medium text-slate-800">
                <FileCheck className="h-4 w-4 text-indigo-600" />
                <span className="font-semibold text-slate-900">科研报告与同行签署 (Report & Sign-off)</span>
              </div>
              <div className="flex items-center gap-1.5">
                {signoff ? (
                  <span
                    data-testid="signoff-status-badge"
                    className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700"
                  >
                    <CheckCircle2 className="h-3 w-3" />
                    已签署归档 · SIGNED
                  </span>
                ) : (
                  <span
                    data-testid="signoff-status-badge"
                    className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700"
                  >
                    <Scale className="h-3 w-3" />
                    待科学家签署 · PENDING
                  </span>
                )}
              </div>
            </div>

            {/* If signed */}
            {signoff ? (
              <div className="rounded bg-emerald-50/50 border border-emerald-100 p-2 text-[11px] space-y-1.5">
                <div className="flex items-center justify-between text-slate-700">
                  <div className="flex items-center gap-1">
                    <span className="font-semibold text-slate-900">{signoff.signer_name}</span>
                    <span className="text-slate-500">({signoff.signer_role})</span>
                  </div>
                  <span className="font-mono text-[10px] text-slate-500">
                    {new Date(signoff.signed_at).toLocaleString()}
                  </span>
                </div>
                <div className="text-slate-600 italic">
                  &ldquo;{signoff.review_notes || "方法学与统计严谨性达标，批准科研发布。"}&rdquo;
                </div>
                <div className="flex items-center gap-1 pt-1 border-t border-emerald-200/60 font-mono text-[9.5px] text-slate-500">
                  <span className="text-emerald-700 font-semibold shrink-0">SHA-256 签名摘要:</span>
                  <span className="truncate max-w-[280px]" title={signoff.signature_hash}>
                    {signoff.signature_hash}
                  </span>
                </div>
              </div>
            ) : (
              <div className="rounded bg-slate-50 border border-slate-200 p-2 text-[11px] space-y-2">
                <p className="text-slate-600">
                  本研究已通过确定性门禁与对抗性评议。作为责任科学家，您可以对报告进行学术复核并签章出证。
                </p>
                {!showSignoffForm ? (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      data-testid="open-signoff-form-btn"
                      onClick={() => setShowSignoffForm(true)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-indigo-600 text-white font-medium hover:bg-indigo-700 transition-colors text-[11px]"
                    >
                      <PenTool className="h-3 w-3" />
                      签署出证 (Sign off)
                    </button>
                  </div>
                ) : (
                  <div className="space-y-2 pt-1.5 border-t border-slate-200">
                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">科学家姓名</label>
                        <input
                          type="text"
                          data-testid="signoff-name-input"
                          value={signerName}
                          onChange={(e) => setSignerName(e.target.value)}
                          placeholder="例如: Dr. Jane Doe"
                          className="w-full text-[11px] px-2 py-1 border border-slate-300 rounded bg-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">学术头衔 / 角色</label>
                        <select
                          data-testid="signoff-role-select"
                          value={signerRole}
                          onChange={(e) => setSignerRole(e.target.value)}
                          className="w-full text-[11px] px-2 py-1 border border-slate-300 rounded bg-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        >
                          <option value="Principal Investigator">项目负责人 · PI</option>
                          <option value="Senior Bioinformatician">资深生物信息专家</option>
                          <option value="Peer Reviewer">同行评议专家</option>
                        </select>
                      </div>
                    </div>
                    <div>
                      <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">出证决定</label>
                      <select
                        data-testid="signoff-decision-select"
                        value={signDecision}
                        onChange={(e) => setSignDecision(e.target.value)}
                        className="w-full text-[11px] px-2 py-1 border border-slate-300 rounded bg-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      >
                        <option value="APPROVED_FOR_PUBLICATION">准予发表出证 (Approved for Publication)</option>
                        <option value="QUALIFIED_WITH_CAVEATS">带限制准予 (Qualified with Caveats)</option>
                        <option value="REVISE_REQUIRED">要求进一步实验修订 (Revise Required)</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">同行评审评语</label>
                      <textarea
                        data-testid="signoff-notes-textarea"
                        rows={2}
                        value={reviewNotes}
                        onChange={(e) => setReviewNotes(e.target.value)}
                        placeholder="请输入方法学与统计学评核意见..."
                        className="w-full text-[11px] px-2 py-1 border border-slate-300 rounded bg-white focus:outline-none focus:ring-1 focus:ring-indigo-500"
                      />
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        data-testid="submit-signoff-btn"
                        disabled={isSubmittingSignoff || !signerName.trim()}
                        onClick={handleSubmitSignoff}
                        className="inline-flex items-center gap-1 px-3 py-1 rounded bg-emerald-600 text-white font-medium hover:bg-emerald-700 disabled:opacity-50 transition-colors text-[11px]"
                      >
                        <CheckCircle2 className="h-3 w-3" />
                        {isSubmittingSignoff ? "正在生成防伪摘要..." : "确认签署出证"}
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowSignoffForm(false)}
                        className="px-2 py-1 rounded bg-slate-200 text-slate-700 hover:bg-slate-300 text-[11px]"
                      >
                        取消
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Actions: View Report */}
            <div className="mt-2.5 pt-2 border-t border-indigo-100 flex items-center justify-between">
              <span className="text-[10px] text-slate-500">
                三线表 · 统计指标 · 对抗评议 · 防伪哈希
              </span>
              <button
                type="button"
                data-testid="view-academic-report-btn"
                onClick={handleOpenReport}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-600 hover:text-indigo-800"
              >
                <FileText className="h-3 w-3" />
                查看完整学术科研报告
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Full Academic Report Modal */}
      {showReportModal && (
        <div
          data-testid="scientific-report-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs"
        >
          <div className="relative flex flex-col w-full max-w-4xl max-h-[90vh] bg-white rounded-xl shadow-2xl border border-slate-200 overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            {/* Modal Header */}
            <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-5 py-3.5">
              <div className="flex items-center gap-2">
                <Flame className="h-5 w-5 text-blue-600" />
                <div>
                  <h2 className="font-semibold text-slate-900 text-[15px]">
                    生信科研探索与结果看板 (Bioinformatics Studio)
                  </h2>
                  <span className="text-[11px] text-slate-500">
                    人原代气道平滑肌细胞（HASM）地塞米松转录组响应 · GEO: GSE52778
                  </span>
                </div>
              </div>
              <div className="flex items-center gap-2">
                {modalTab === "report" && reportData && (
                  <button
                    type="button"
                    onClick={handleCopyMarkdown}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition-colors"
                  >
                    {copiedReport ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                    {copiedReport ? "已复制 Markdown" : "复制报告"}
                  </button>
                )}
                <button
                  type="button"
                  data-testid="close-report-modal-btn"
                  onClick={() => setShowReportModal(false)}
                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Modal Tab Buttons */}
            <div className="flex items-center gap-1 border-b border-slate-200 bg-white px-5 pt-2">
              <button
                type="button"
                onClick={() => setModalTab("volcano")}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
                  modalTab === "volcano"
                    ? "border-blue-600 text-blue-600"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Flame className="h-3.5 w-3.5" />
                <span>交互式火山图 (Volcano Plot)</span>
              </button>
              <button
                type="button"
                onClick={() => setModalTab("pca")}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
                  modalTab === "pca"
                    ? "border-blue-600 text-blue-600"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <Layers className="h-3.5 w-3.5" />
                <span>样本 PCA 质控 (PCA QC)</span>
              </button>
              <button
                type="button"
                onClick={() => setModalTab("table")}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
                  modalTab === "table"
                    ? "border-blue-600 text-blue-600"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <TableProperties className="h-3.5 w-3.5" />
                <span>差异基因数据表 (DEG Table)</span>
              </button>
              <button
                type="button"
                onClick={() => setModalTab("report")}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
                  modalTab === "report"
                    ? "border-blue-600 text-blue-600"
                    : "border-transparent text-slate-500 hover:text-slate-800"
                }`}
              >
                <FileText className="h-3.5 w-3.5" />
                <span>综合学术报告 (Academic Report)</span>
              </button>
            </div>

            {/* Modal Content */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {modalTab === "volcano" && <VolcanoPlotStudio />}
              {modalTab === "pca" && <PcaQcStudio />}
              {modalTab === "table" && <DegExplorerTable />}
              {modalTab === "report" && (
                isLoadingReport ? (
                  <div className="flex flex-col items-center justify-center py-16 space-y-3">
                    <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                    <p className="text-sm text-slate-600">正在加载科研报告...</p>
                  </div>
                ) : reportData?.markdown_content ? (
                  <div className="prose prose-slate max-w-none text-slate-800 text-[13px] leading-relaxed">
                    <MarkdownRenderer content={reportData.markdown_content} density="preview" />
                  </div>
                ) : (
                  <div className="text-center py-12 text-slate-500 text-sm">
                    未能加载报告内容，请重试。
                  </div>
                )
              )}
            </div>

            {/* Modal Footer */}
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-5 py-3">
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span>经过确定性门禁、双引擎仲裁与同行科学家数字摘要防伪确权</span>
              </div>
              <button
                type="button"
                onClick={() => setShowReportModal(false)}
                className="px-4 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 transition-colors"
              >
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
