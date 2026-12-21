import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Ban,
  ArrowDown,
  BarChart2,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Copy,
  Dna,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Loader2,
  RotateCcw,
  SlidersHorizontal,
  Sparkles,
  User,
} from "lucide-react";
import { Accordion } from "../ui/accordion";
import { GovernanceCaveatBanner } from "../governance/GovernanceCaveatBanner";
import { OnboardingGuide } from "../onboarding/OnboardingGuide";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import { TracePanel, type TracePanelRecord } from "../traces/TracePanel";
import { computeDurationMs, formatDurationMs } from "../../store/reducers/traceReducer";
import { useOmicsStore, type PlanStep } from "../../store/useOmicsStore";
import { getRunLifecycleStatus, type RunSummary } from "../../store/storeHelpers";
import { useUiStore } from "../../store/uiStore";
import { type I18nKey, useI18n } from "../../i18n";

type ChatMessageView = {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt?: string;
  isPending?: boolean;
  pendingLabel?: string;
};

export type TurnStreamNode =
  | { kind: "message"; id: string; message: ChatMessageView; createdAt?: string }
  | { kind: "trace"; id: string; trace: TracePanelRecord; createdAt?: string };

export type GroupedTurnNode =
  | { kind: "message"; id: string; message: ChatMessageView; createdAt?: string }
  | { kind: "trace"; id: string; trace: TracePanelRecord; createdAt?: string }
  | { kind: "trace-group"; id: string; traces: TracePanelRecord[]; createdAt?: string };

type ConversationTurn = {
  id: string;
  user: ChatMessageView | null;
  assistants: ChatMessageView[];
  traces: TracePanelRecord[];
  streamNodes: TurnStreamNode[];
  groupedNodes: GroupedTurnNode[];
};

const TOOL_LANGUAGE_LABELS: Record<string, string> = {
  execute_python: "Python",
  legacy_execute: "Python",
  execute_r: "R",
  execute_bash: "Bash",
};

function parsedTime(value: string | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function sortTracesByTime(traces: TracePanelRecord[]): TracePanelRecord[] {
  return traces
    .map((trace, index) => ({ trace, index }))
    .sort((left, right) => {
      const leftTime = parsedTime(left.trace.createdAt) ?? Number.MAX_SAFE_INTEGER;
      const rightTime = parsedTime(right.trace.createdAt) ?? Number.MAX_SAFE_INTEGER;
      if (leftTime !== rightTime) return leftTime - rightTime;
      return left.index - right.index;
    })
    .map((entry) => entry.trace);
}

function appendSection(sections: string[], label: string, value: string | null | undefined) {
  if (!value || !value.trim()) return;
  sections.push(`${label}\n${value.trim()}`);
}

function appendUniqueStream(chunks: string[], incoming: string | null | undefined) {
  if (!incoming) return;
  const existing = chunks.join("");
  if (existing === incoming || (existing.length > 0 && existing.includes(incoming))) {
    return;
  }
  chunks.push(incoming);
}

function extractStreamMeta(trace: TracePanelRecord, key: "stdout" | "stderr"): string | null {
  const direct = trace[key];
  if (typeof direct === "string" && direct.length > 0) return direct;
  const metaVal = trace.metadata?.[key];
  if (typeof metaVal === "string" && metaVal.length > 0) return metaVal;
  return null;
}

export function extractCodeContent(raw: string | null | undefined): string | null {
  if (!raw || !raw.trim()) return null;
  const trimmed = raw.trim();

  // 1. XML legacy format: <execute>...</execute>
  const xmlMatch = trimmed.match(/<execute>([\s\S]*?)<\/execute>/);
  if (xmlMatch && xmlMatch[1]) {
    return xmlMatch[1].trim();
  }

  // 2. JSON format: {"code": "..."} or {"script": "..."} or {"command": "..."} or {"content": "..."}
  if (trimmed.startsWith("{") && trimmed.endsWith("}")) {
    try {
      const parsed = JSON.parse(trimmed);
      if (typeof parsed.code === "string" && parsed.code.trim()) return parsed.code.trim();
      if (typeof parsed.script === "string" && parsed.script.trim()) return parsed.script.trim();
      if (typeof parsed.command === "string" && parsed.command.trim()) return parsed.command.trim();
      if (typeof parsed.content === "string" && parsed.content.trim()) return parsed.content.trim();
    } catch {
      // not valid JSON, continue
    }
  }

  // 3. Raw script string
  return trimmed;
}

export function extractArtifactFilenames(text: string | null | undefined): string[] {
  if (!text) return [];
  const regex = /(?:[\w\-./]+\/)?([\w\-.]+\.(?:png|jpe?g|svg|csv|tsv|parquet|xlsx?|pdf|h5ad|rds|rda))\b/gi;
  const matches = new Set<string>();
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    const filename = match[1];
    if (!filename.endsWith(".py") && !filename.endsWith(".ts") && !filename.endsWith(".js") && !filename.endsWith(".json")) {
      matches.add(filename);
    }
  }
  return Array.from(matches);
}

function extractLeadingCommentTitle(code: string): string | null {
  const lines = code.split("\n");
  for (let i = 0; i < Math.min(lines.length, 20); i++) {
    const line = lines[i].trim();
    if (!line) continue;
    if (line.startsWith("#!") || line.includes("coding:") || line.includes("coding=")) continue;

    if (line.startsWith("#")) {
      const cleaned = line.replace(/^[#\s\-_:=]+/, "").trim();
      if (cleaned.length >= 3 && !cleaned.toLowerCase().startsWith("todo")) {
        return cleaned;
      }
    }
    if (line.startsWith("//")) {
      const cleaned = line.replace(/^\/\/\s*/, "").trim();
      if (cleaned.length >= 3) {
        return cleaned;
      }
    }
    if (line.startsWith('"""') || line.startsWith("'''")) {
      const cleaned = line.replace(/^['"]{3}\s*/, "").replace(/['"]{3}$/, "").trim();
      if (cleaned.length >= 3) {
        return cleaned;
      }
    }
    if (!line.startsWith("import ") && !line.startsWith("from ") && !line.startsWith("library(")) {
      break;
    }
  }
  return null;
}

function extractLeadingPrintIntent(code: string): string | null {
  const lines = code.split("\n");
  for (let i = 0; i < Math.min(lines.length, 15); i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const match = line.match(/^(?:print|cat)\(\s*["']([^"'\n]{8,140})["']\s*\)/);
    if (!match?.[1]) continue;
    const cleaned = match[1]
      .replace(/^step\s*\d+\s*(?:recovery|retry|fix)?\s*[:：\-]\s*/i, "")
      .replace(/\\n$/g, "")
      .trim();
    if (cleaned.length >= 6 && !/^(ok|done|hello|test|true|false|\d+)$/i.test(cleaned)) {
      return cleaned;
    }
  }
  return null;
}

function extractPrimaryAccession(code: string): string | null {
  const match = code.match(/\b(GSE\d+|GSM\d+|SRP\d+|PRJNA\d+|TCGA-[A-Z0-9-]+|CHEMBL\d+)\b/);
  return match?.[1] ?? null;
}

function extractReferencedFilenames(code: string): string[] {
  const regex = /["'](?:[^"'\n]*\/)?([\w.\-]+\.(?:txt\.gz|soft\.gz|diff\.gz|tsv\.gz|csv\.gz|csv|tsv|xlsx?|parquet|h5ad|rds|png|pdf|svg|html|py|r|json))["']/gi;
  const seen = new Set<string>();
  let match: RegExpExecArray | null;
  while ((match = regex.exec(code)) !== null) {
    const fn = match[1];
    if (fn && !fn.startsWith(".")) {
      seen.add(fn);
    }
  }
  return Array.from(seen);
}

function detectBioinformaticsHeuristics(code: string): string | null {
  const lower = code.toLowerCase();
  const accession = extractPrimaryAccession(code);
  const accTag = accession ? ` ${accession}` : "";
  const files = extractReferencedFilenames(code);

  // Only match actual PyDESeq2 execution/imports, NOT importlib.util.find_spec("pydeseq2") probes
  if (
    /\b(?:from\s+pydeseq2|import\s+pydeseq2)\b/.test(lower) ||
    /\bdeseqdataset\s*\(/.test(lower) ||
    /\bdeseqstats\s*\(/.test(lower)
  ) {
    return "差异表达分析：运行 PyDESeq2 负二项模型拟合";
  }
  if (/\blibrary\s*\(\s*["']?deseq2["']?\s*\)/.test(lower) || /\bdeseqdatasetfrommatrix\s*\(/.test(lower)) {
    return "差异表达分析：运行 DESeq2 广义线性模型";
  }
  if (lower.includes("volcano") || (lower.includes("log2foldchange") && lower.includes("pvalue") && lower.includes("scatter"))) {
    return "绘制差异表达火山图 (Volcano Plot)";
  }
  if (lower.includes("clustermap") || (lower.includes("heatmap") && (lower.includes("seaborn") || lower.includes("pheatmap")))) {
    return "绘制基因表达聚类热图 (Heatmap)";
  }
  if (lower.includes("kaplanmeier") || lower.includes("lifelines") || lower.includes("logrank") || lower.includes("survfit")) {
    return "执行生存分析与 Kaplan-Meier 曲线绘制";
  }
  if (/\bpca\s*\(/.test(lower) || lower.includes("pca_plot") || lower.includes("prcomp(")) {
    return "执行主成分分析 (PCA) 降维与质控绘图";
  }
  if (lower.includes("scanpy") || lower.includes("sc.pp.") || lower.includes("anndata")) {
    return "单细胞转录组数据处理 (Scanpy)";
  }
  if (lower.includes("gsea") || lower.includes("enrichr") || lower.includes("clusterprofiler")) {
    return "基因功能与通路富集分析 (GSEA / ORA)";
  }
  if (/\b(?:from\s+rdkit|import\s+rdkit)\b/.test(lower) || lower.includes("molfromsmiles")) {
    return "使用 RDKit 计算小分子理化性质与成药性筛选";
  }
  if (lower.includes("negative_binomial") || (lower.includes("np.random") && lower.includes("count"))) {
    return "构建 Bulk RNA-seq 模拟表达量矩阵与样本元数据";
  }
  if (lower.includes("fastqc") || lower.includes("trimmomatic") || lower.includes("hisat2")) {
    return "生信高通量测序质控与序列比对";
  }

  // Concrete public database retrieval & validation steps
  if (lower.includes("query_geo")) {
    return accession
      ? `通过 GEO 工具检索 ${accession} 数据集与样本元数据`
      : "通过 GEO 工具检索公开数据集与样本元数据";
  }
  if (lower.includes("geo/query/acc.cgi")) {
    return `直连 NCBI GEO 页面核查${accTag} 元数据`;
  }
  if (lower.includes("ftp.ncbi.nlm.nih.gov/geo")) {
    const writesFile = lower.includes(".write(") || lower.includes("urlretrieve");
    if (writesFile) {
      const hasMatrixOrDiff = files.some(
        (f) =>
          /fpkm|count|diff|expr/i.test(f) ||
          (/matrix/i.test(f) && !/series_matrix/i.test(f)),
      );
      const hasMeta = files.some((f) => /series_matrix|family\.soft/i.test(f));
      if (hasMeta && !hasMatrixOrDiff) {
        return `下载${accTag} 样本元数据与系列矩阵 (${files.length} 个文件)`;
      }
      if (hasMatrixOrDiff) {
        return `下载${accTag} 表达矩阵与差异补充文件 (${files.length} 个文件)`;
      }
      if (files.length > 0) {
        return `下载 ${files[0]}${files.length > 1 ? ` 等 ${files.length} 个文件` : ""}`;
      }
      return `从 NCBI GEO FTP 下载${accTag} 数据文件`;
    }
    if (lower.includes("validat") || lower.includes("feasib") || lower.includes("find_spec")) {
      return `校验${accTag} 矩阵类型、样本配对与分析可行性`;
    }
    return `探测 NCBI GEO FTP / E-utilities 目录${accession ? ` (${accession})` : ""}`;
  }
  if (lower.includes("cbioportal.org")) {
    return "调用 cBioPortal API 获取肿瘤队列突变与临床数据";
  }
  if (lower.includes("ebi.ac.uk/chembl")) {
    return "调用 ChEMBL API 检索靶点小分子活性数据";
  }
  if (lower.includes("rest.uniprot.org")) {
    return "调用 UniProt API 获取蛋白功能与序列注释";
  }
  if (lower.includes("string-db.org")) {
    return "调用 STRING API 获取蛋白互作网络与通路富集";
  }
  if (lower.includes("eutils.ncbi.nlm.nih.gov")) {
    return lower.includes("pubmed")
      ? "调用 NCBI PubMed API 检索并统计相关文献"
      : `调用 NCBI E-utilities 检索${accTag || "生物医学"}数据库`;
  }

  // Concrete file parsing / inspection / export
  if (files.length > 0) {
    const primaryFile = files[0];
    if (lower.includes("delimiter") || lower.includes("tab_count") || lower.includes("repr(") || lower.includes("next(f)")) {
      return `检查 ${primaryFile} 的分隔符与表头结构`;
    }
    if (lower.includes("to_csv(")) {
      const outMatch = code.match(/to_csv\(\s*["'](?:[^"'\n]*\/)?([\w.\-]+\.csv)["']/i);
      if (outMatch?.[1]) {
        return `整理并导出结果表 ${outMatch[1]}`;
      }
    }
    if (lower.includes("read_csv") || lower.includes("read_table") || lower.includes("gzip.open")) {
      return `读取并解析 ${primaryFile}`;
    }
  }

  // Descriptive print statement fallback before generic label
  const printIntent = extractLeadingPrintIntent(code);
  if (printIntent) {
    return printIntent;
  }

  if (lower.includes("to_csv") || lower.includes("read_csv") || lower.includes("dataframe")) {
    return "数据处理与表格解析导出";
  }
  return null;
}

export function deriveActionTitle(
  trace: {
    title?: string;
    toolName?: string;
    stepId?: string;
    rawContent?: string | null;
    details?: string;
    metadata?: Record<string, unknown>;
  },
  planSteps?: Array<{ id: string; description?: string; title?: string }>,
  codeOverride?: string | null
): string {
  // 1. Associated plan step
  const stepId = trace.stepId || (typeof trace.metadata?.step_id === "string" ? trace.metadata.step_id : undefined);
  if (stepId && planSteps && planSteps.length > 0) {
    const matched = planSteps.find((s) => s.id === stepId);
    if (matched) {
      const desc = (matched.description || matched.title || "").trim();
      if (desc) {
        return desc;
      }
    }
  }

  // 2. Code comment or docstring extraction
  const code = codeOverride ?? extractCodeContent(trace.rawContent ?? trace.details);
  if (code) {
    const commentTitle = extractLeadingCommentTitle(code);
    if (commentTitle) {
      return commentTitle;
    }
  }

  // 3. Domain bioinformatics feature heuristics
  if (code) {
    const heuristicTitle = detectBioinformaticsHeuristics(code);
    if (heuristicTitle) {
      return heuristicTitle;
    }
  }

  // 4. Clean fallback by tool / language
  const lang = (trace.metadata?.language as string) || (trace.toolName ? TOOL_LANGUAGE_LABELS[trace.toolName] : "");
  if (lang?.toLowerCase().includes("python") || trace.toolName?.includes("python")) {
    return "Python 数据计算与建模";
  }
  if (lang?.toLowerCase().includes("r") || trace.toolName?.includes("r")) {
    return "R 统计建模与生物信息分析";
  }
  if (lang?.toLowerCase().includes("bash") || trace.toolName?.includes("bash")) {
    return "执行系统环境与数据处理脚本";
  }
  if (trace.toolName) {
    return `执行 ${trace.toolName} 任务`;
  }
  return trace.title || "⚡ 执行分析任务";
}

interface OpenInvocation {
  trace: TracePanelRecord;
  sections: string[];
  code: string | null;
  stdout: string[];
  stderr: string[];
  artifacts: Set<string>;
  sourceTraceIds: Set<string>;
  startedAt?: string;
  completedAt?: string;
  hasExecutionStarted: boolean;
  closed: boolean;
}

function traceMetaKey(trace: TracePanelRecord, key: "tool_call_id" | "call_id" | "action_id" | "execution_id"): string | undefined {
  const value = trace.metadata?.[key];
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

function getToolCallId(trace: TracePanelRecord): string | undefined {
  return trace.toolCallId ?? traceMetaKey(trace, "tool_call_id") ?? traceMetaKey(trace, "call_id");
}

function getActionId(trace: TracePanelRecord): string | undefined {
  return trace.actionId ?? traceMetaKey(trace, "action_id") ?? traceMetaKey(trace, "execution_id");
}

function scopedKey(runId: string | undefined, id: string): string {
  return `${runId ?? "_"}|${id}`;
}

export function compactToolInvocationTraces(
  traces: TracePanelRecord[],
  planSteps: PlanStep[] | undefined,
  t: (key: I18nKey) => string
): TracePanelRecord[] {
  const orderedSlots: Array<
    | { kind: "invocation"; inv: OpenInvocation }
    | { kind: "standalone"; trace: TracePanelRecord }
  > = [];
  const openInvocations: OpenInvocation[] = [];
  const byToolCallId = new Map<string, OpenInvocation>();
  const byActionId = new Map<string, OpenInvocation>();
  const byStepId = new Map<string, OpenInvocation>();
  const lastInvocationByRun = new Map<string, OpenInvocation>();

  const registerAliases = (inv: OpenInvocation, trace: TracePanelRecord) => {
    inv.sourceTraceIds.add(trace.id);
    if (trace.sourceTraceIds) {
      for (const sourceId of trace.sourceTraceIds) {
        inv.sourceTraceIds.add(sourceId);
      }
    }
    const runId = inv.trace.runId ?? trace.runId;
    const callId = getToolCallId(trace) ?? getToolCallId(inv.trace);
    const actionId = getActionId(trace) ?? getActionId(inv.trace);
    const stepId = trace.stepId ?? inv.trace.stepId;
    if (callId) {
      inv.trace.toolCallId = callId;
      byToolCallId.set(scopedKey(runId, callId), inv);
    }
    if (actionId) {
      inv.trace.actionId = actionId;
      byActionId.set(scopedKey(runId, actionId), inv);
    }
    if (stepId) {
      inv.trace.stepId = stepId;
      if (!inv.closed) {
        byStepId.set(scopedKey(runId, stepId), inv);
      }
    }
  };

  const createInvocation = (trace: TracePanelRecord, isExecutionStarted: boolean): OpenInvocation => {
    const code = extractCodeContent(trace.rawContent ?? trace.details);
    const smartTitle = deriveActionTitle(trace, planSteps, code);
    const inv: OpenInvocation = {
      trace: {
        ...trace,
        title: smartTitle,
        code,
        language:
          trace.language ??
          (typeof trace.metadata?.language === "string" ? trace.metadata.language : undefined),
      },
      sections: [],
      code,
      stdout: trace.stdout ? [trace.stdout] : [],
      stderr: trace.stderr ? [trace.stderr] : [],
      artifacts: new Set(trace.artifactNames ?? []),
      sourceTraceIds: new Set([trace.id, ...(trace.sourceTraceIds ?? [])]),
      startedAt: trace.startedAt ?? trace.createdAt,
      completedAt: trace.completedAt,
      hasExecutionStarted: isExecutionStarted,
      closed: false,
    };
    appendSection(inv.sections, t("inputSection"), trace.rawContent ?? trace.details);
    registerAliases(inv, trace);
    openInvocations.push(inv);
    lastInvocationByRun.set(trace.runId ?? "_", inv);
    orderedSlots.push({ kind: "invocation", inv });
    return inv;
  };

  const closeInvocation = (inv: OpenInvocation) => {
    inv.closed = true;
    const idx = openInvocations.indexOf(inv);
    if (idx >= 0) openInvocations.splice(idx, 1);
    const stepId = inv.trace.stepId;
    if (stepId) {
      const key = scopedKey(inv.trace.runId, stepId);
      if (byStepId.get(key) === inv) {
        byStepId.delete(key);
      }
    }
  };

  const findMatchingInvocation = (
    trace: TracePanelRecord,
    options: { allowClosedByExactId?: boolean } = {},
  ): OpenInvocation | undefined => {
    const runId = trace.runId;
    const callId = getToolCallId(trace);
    const actionId = getActionId(trace);
    const stepId = trace.stepId;

    if (callId) {
      const matched = byToolCallId.get(scopedKey(runId, callId));
      if (matched && (!matched.closed || options.allowClosedByExactId)) {
        return matched;
      }
      return undefined;
    }

    if (actionId) {
      const matched = byActionId.get(scopedKey(runId, actionId));
      if (matched && (!matched.closed || options.allowClosedByExactId)) {
        return matched;
      }
      // Pair with the most recent open invocation in the same run that hasn't bound an actionId yet
      for (let i = openInvocations.length - 1; i >= 0; i -= 1) {
        const candidate = openInvocations[i];
        if (runId && candidate.trace.runId && candidate.trace.runId !== runId) continue;
        if (!getActionId(candidate.trace)) {
          return candidate;
        }
      }
      return undefined;
    }

    if (stepId) {
      const matched = byStepId.get(scopedKey(runId, stepId));
      if (matched && !matched.closed) {
        return matched;
      }
      return undefined;
    }

    // Only fall back to the most recent open invocation in the same run when the event has no correlation IDs.
    for (let i = openInvocations.length - 1; i >= 0; i -= 1) {
      const candidate = openInvocations[i];
      if (!runId || !candidate.trace.runId || candidate.trace.runId === runId) {
        return candidate;
      }
    }
    return undefined;
  };

  for (const trace of sortTracesByTime(traces)) {
    // Hide pure internal todo_write control flow events from the chat timeline
    if (trace.eventType === "todo_write") {
      continue;
    }

    // Durable Stop Proof receipts always render standalone in the timeline
    if (trace.eventType === "run_cancelled" || trace.stopProof) {
      orderedSlots.push({ kind: "standalone", trace });
      continue;
    }

    if (trace.terminalOutcome === "cancelled") {
      orderedSlots.push({ kind: "standalone", trace });
      continue;
    }

    if (trace.eventType === "tool_call_started") {
      // Drop legacy empty placeholder stubs (e.g. "..." extracted from self-healing directives)
      const trimmedRaw = (trace.rawContent ?? "").trim();
      const callId = getToolCallId(trace);
      const actionId = getActionId(trace);
      if (trimmedRaw === "..." && !callId && !actionId) {
        continue;
      }
      const existing =
        (callId ? byToolCallId.get(scopedKey(trace.runId, callId)) : undefined) ??
        (actionId ? byActionId.get(scopedKey(trace.runId, actionId)) : undefined);
      if (existing && !existing.closed) {
        const code = extractCodeContent(trace.rawContent ?? trace.details);
        if (code && !existing.code) {
          existing.code = code;
          existing.trace.code = code;
          existing.trace.title = deriveActionTitle(trace, planSteps, code);
        }
        if (trace.metadata?.language) {
          existing.trace.language = String(trace.metadata.language);
        }
        registerAliases(existing, trace);
        appendSection(existing.sections, t("inputSection"), trace.rawContent ?? trace.details);
      } else {
        createInvocation(trace, false);
      }
      continue;
    }

    if (trace.eventType === "execution_started") {
      const callId = getToolCallId(trace);
      const actionId = getActionId(trace);
      const stepId = trace.stepId;
      let target =
        (callId ? byToolCallId.get(scopedKey(trace.runId, callId)) : undefined) ??
        (actionId ? byActionId.get(scopedKey(trace.runId, actionId)) : undefined);

      // Pair an unattached tool_call_started in the same run when execution_started arrives right after it
      if (!target) {
        for (let i = openInvocations.length - 1; i >= 0; i -= 1) {
          const candidate = openInvocations[i];
          if (candidate.hasExecutionStarted) continue;
          if (trace.runId && candidate.trace.runId && candidate.trace.runId !== trace.runId) continue;
          const candidateCallId = getToolCallId(candidate.trace);
          if (callId && candidateCallId && candidateCallId !== callId) continue;
          if (stepId && candidate.trace.stepId && candidate.trace.stepId !== stepId) continue;
          target = candidate;
          break;
        }
      }

      if (target && !target.closed) {
        target.hasExecutionStarted = true;
        const code = extractCodeContent(trace.rawContent ?? trace.details);
        if (code && !target.code) {
          target.code = code;
          target.trace.code = code;
          target.trace.title = deriveActionTitle(trace, planSteps, code);
        }
        if (trace.metadata?.language) {
          target.trace.language = String(trace.metadata.language);
        }
        if (!target.startedAt && (trace.startedAt ?? trace.createdAt)) {
          target.startedAt = trace.startedAt ?? trace.createdAt;
        }
        registerAliases(target, trace);
        appendSection(target.sections, t("inputSection"), trace.rawContent ?? trace.details);
      } else {
        createInvocation(trace, true);
      }
      continue;
    }

    const isInvocationContinuation =
      trace.eventType === "execution_stdout" ||
      trace.eventType === "execution_stderr" ||
      trace.eventType === "tool_call_log" ||
      trace.eventType === "tool_call_delta" ||
      trace.eventType === "tool_result" ||
      trace.eventType === "tool_call_completed" ||
      trace.eventType === "execution_completed" ||
      trace.eventType === "artifact_created";

    if (isInvocationContinuation) {
      const allowClosed =
        trace.eventType === "execution_stdout" ||
        trace.eventType === "execution_stderr" ||
        trace.eventType === "tool_result" ||
        trace.eventType === "tool_call_completed" ||
        trace.eventType === "artifact_created";
      const target =
        findMatchingInvocation(trace, { allowClosedByExactId: allowClosed }) ??
        (trace.eventType === "artifact_created"
          ? lastInvocationByRun.get(trace.runId ?? "_")
          : undefined);
      if (target) {
        if (trace.eventType === "execution_stdout") {
          const out = trace.rawContent ?? trace.stdout;
          appendSection(target.sections, t("stdoutSection"), out);
          if (out) target.stdout.push(out);
        } else if (trace.eventType === "execution_stderr") {
          const err = trace.rawContent ?? trace.stderr;
          appendSection(target.sections, t("stderrSection"), err);
          if (err) target.stderr.push(err);
        } else if (trace.eventType === "tool_call_log") {
          appendSection(target.sections, trace.title, trace.rawContent ?? trace.details);
        } else if (trace.eventType === "tool_call_delta") {
          appendSection(target.sections, trace.title, trace.rawContent ?? trace.details);
        } else if (trace.eventType === "tool_result") {
          appendSection(target.sections, t("outputSection"), trace.rawContent ?? trace.details);
          const metaStderr = extractStreamMeta(trace, "stderr");
          if (metaStderr) {
            appendUniqueStream(target.stderr, metaStderr);
          }
          const metaStdout = extractStreamMeta(trace, "stdout");
          if (metaStdout) {
            appendUniqueStream(target.stdout, metaStdout);
          }
          const currentStderr = target.stderr.join("");
          if (
            trace.rawContent &&
            trace.rawContent !== metaStderr &&
            trace.rawContent !== currentStderr
          ) {
            appendUniqueStream(target.stdout, trace.rawContent);
          }
        } else if (trace.eventType === "execution_completed" || trace.eventType === "tool_call_completed") {
          appendSection(target.sections, t("executorSection"), trace.details);
          const metaStderr = extractStreamMeta(trace, "stderr");
          if (metaStderr) {
            appendUniqueStream(target.stderr, metaStderr);
          }
          const metaStdout = extractStreamMeta(trace, "stdout");
          if (metaStdout) {
            appendUniqueStream(target.stdout, metaStdout);
          }
        } else if (trace.eventType === "artifact_created") {
          const fn =
            (typeof trace.metadata?.filename === "string" ? trace.metadata.filename : null) ||
            (typeof trace.metadata?.name === "string" ? trace.metadata.name : null) ||
            (trace.rawContent && !trace.rawContent.includes("\n") ? trace.rawContent.trim() : null);
          if (fn) {
            target.artifacts.add(fn);
          }
          appendSection(target.sections, trace.title, trace.rawContent ?? trace.details);
        }

        registerAliases(target, trace);

        if (trace.status === "failed") {
          target.trace = { ...target.trace, status: "failed" };
        }
        if (
          trace.eventType === "tool_result" ||
          trace.eventType === "tool_call_completed" ||
          trace.eventType === "execution_completed"
        ) {
          const completedAt = trace.completedAt ?? trace.createdAt;
          if (completedAt) target.completedAt = completedAt;
          const nextStatus =
            target.trace.status === "failed" || trace.status === "failed"
              ? "failed"
              : "completed";
          const spanMs = computeDurationMs(target.startedAt, target.completedAt);
          const metaDurationMs = computeDurationMs(undefined, undefined, trace.metadata);
          const durationMs =
            typeof metaDurationMs === "number" && metaDurationMs > 0
              ? metaDurationMs
              : typeof spanMs === "number" && spanMs > 0
                ? spanMs
                : typeof trace.durationMs === "number" && trace.durationMs > 0
                  ? trace.durationMs
                  : null;
          target.trace = {
            ...target.trace,
            status: nextStatus,
            startedAt: target.startedAt,
            completedAt: target.completedAt,
            durationMs,
            duration: formatDurationMs(durationMs, { running: false }),
          };
          closeInvocation(target);
        }
        continue;
      }
    }

    // Standalone trace handling
    orderedSlots.push({ kind: "standalone", trace });
  }

  const compactedRecords = orderedSlots.map((slot) => {
    if (slot.kind === "standalone") {
      if (slot.trace.eventType === "artifact_created") {
        const fn =
          (typeof slot.trace.metadata?.filename === "string" ? slot.trace.metadata.filename : null) ||
          (typeof slot.trace.metadata?.name === "string" ? slot.trace.metadata.name : null);
        if (fn) {
          return {
            ...slot.trace,
            title: `生成文件 ${fn}`,
            artifactNames: Array.from(new Set([...(slot.trace.artifactNames ?? []), fn])),
          };
        }
      }
      return slot.trace;
    }
    const { inv } = slot;
    const combinedStdout = inv.stdout.join("");
    const combinedStderr = inv.stderr.join("");
    const detectedArtifacts = Array.from(
      new Set([
        ...inv.artifacts,
        ...(inv.trace.status === "completed" && inv.artifacts.size === 0
          ? extractArtifactFilenames(combinedStdout)
          : []),
      ]),
    );
    const spanMs = computeDurationMs(inv.startedAt, inv.completedAt);
    const metaDurationMs = computeDurationMs(undefined, undefined, inv.trace.metadata);
    const durationMs =
      typeof metaDurationMs === "number" && metaDurationMs > 0
        ? metaDurationMs
        : typeof spanMs === "number" && spanMs > 0
          ? spanMs
          : typeof inv.trace.durationMs === "number" && inv.trace.durationMs > 0
            ? inv.trace.durationMs
            : null;
    return {
      ...inv.trace,
      title: inv.trace.title || deriveActionTitle(inv.trace, planSteps, inv.code),
      startedAt: inv.startedAt,
      completedAt: inv.completedAt,
      durationMs,
      duration: formatDurationMs(durationMs, { running: inv.trace.status === "in_progress" }),
      code: inv.code,
      stdout: combinedStdout || null,
      stderr: combinedStderr || null,
      codeLineCount: inv.code ? inv.code.split("\n").length : 0,
      artifactNames: detectedArtifacts,
      sourceTraceIds: Array.from(inv.sourceTraceIds),
      details: inv.sections.length > 0 ? inv.sections.join("\n\n---\n\n") : inv.trace.details,
    };
  });

  // Deduplicate identical titles within the same run so users never see repeated vague rows
  const titleSeenCounts = new Map<string, number>();
  return compactedRecords.map((record) => {
    const key = `${record.runId ?? "_"}::${record.title}`;
    const count = (titleSeenCounts.get(key) ?? 0) + 1;
    titleSeenCounts.set(key, count);
    if (count === 1) return record;
    return {
      ...record,
      title: `${record.title}（第 ${count} 次）`,
    };
  });
}

function detectLanguageLabel(trace: TracePanelRecord): string | null {
  const rawLang =
    trace.language ??
    (typeof trace.metadata?.language === "string" ? trace.metadata.language : undefined);
  const lower = (rawLang ?? trace.toolName ?? "").toLowerCase();
  if (lower.includes("python") || lower === "py" || lower === "legacy_execute") return "Python";
  if (lower === "r" || lower === "rscript" || lower.includes("execute_r")) return "R";
  if (lower.includes("bash") || lower.includes("shell") || lower === "sh") return "Bash";
  return null;
}

export interface TraceGroupSummary {
  totalSteps: number;
  completedSteps: number;
  cancelledSteps: number;
  runningSteps: number;
  failedSteps: number;
  languageCounts: Array<{ label: string; count: number }>;
  selfHealCount: number;
  totalDurationMs: number | null;
  artifactCount: number;
  hasRunning: boolean;
  hasFailed: boolean;
  isRecovered: boolean;
  hasUnrecoveredFailed: boolean;
}

function isFailedTraceRecovered(
  trace: TracePanelRecord,
  siblings: TracePanelRecord[],
  index: number,
  options: { turnCompleted: boolean; hasRunning: boolean },
): boolean {
  if (trace.status !== "failed") return false;
  if (options.hasRunning) return false;
  if (options.turnCompleted) return true;
  return siblings.slice(index + 1).some((later) => !later.stopProof && later.status === "completed");
}

export function summarizeTraceGroup(
  traces: TracePanelRecord[],
  options: { turnCompleted?: boolean } = {},
): TraceGroupSummary {
  const turnCompleted = options.turnCompleted ?? false;
  let completedSteps = 0;
  let cancelledSteps = 0;
  let runningSteps = 0;
  let failedSteps = 0;
  let selfHealCount = 0;
  const langMap = new Map<string, number>();
  const artifacts = new Set<string>();

  let durationSum = 0;
  let hasDuration = false;
  let earliestStart = Number.POSITIVE_INFINITY;
  let latestEnd = Number.NEGATIVE_INFINITY;

  for (let i = 0; i < traces.length; i += 1) {
    const trace = traces[i];
    if (trace.terminalOutcome === "cancelled") cancelledSteps += 1;
    else if (trace.status === "completed") completedSteps += 1;
    else if (trace.status === "in_progress") runningSteps += 1;
    else if (trace.status === "failed") {
      failedSteps += 1;
      const recoveredLater =
        traces.slice(i + 1).some((later) => later.status === "completed") || turnCompleted;
      if (recoveredLater) selfHealCount += 1;
    }

    if (trace.metadata?.self_heal_recovered === true && selfHealCount === 0) {
      selfHealCount += 1;
    }

    const lang = detectLanguageLabel(trace);
    if (lang) {
      langMap.set(lang, (langMap.get(lang) ?? 0) + 1);
    }

    for (const fn of trace.artifactNames ?? []) {
      artifacts.add(fn);
    }

    if (typeof trace.durationMs === "number" && Number.isFinite(trace.durationMs) && trace.durationMs > 0) {
      durationSum += trace.durationMs;
      hasDuration = true;
    }
    const startMs = parsedTime(trace.startedAt ?? trace.createdAt);
    const endMs = parsedTime(trace.completedAt ?? trace.createdAt);
    if (startMs !== null && startMs < earliestStart) earliestStart = startMs;
    if (endMs !== null && endMs > latestEnd) latestEnd = endMs;
  }

  let totalDurationMs: number | null = null;
  if (hasDuration) {
    totalDurationMs = durationSum;
  } else if (
    Number.isFinite(earliestStart) &&
    Number.isFinite(latestEnd) &&
    latestEnd >= earliestStart &&
    latestEnd > earliestStart
  ) {
    totalDurationMs = latestEnd - earliestStart;
  }

  const languageOrder = ["Python", "R", "Bash"];
  const languageCounts = Array.from(langMap.entries())
    .sort((a, b) => {
      const ai = languageOrder.indexOf(a[0]);
      const bi = languageOrder.indexOf(b[0]);
      return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
    })
    .map(([label, count]) => ({ label, count }));

  const hasRunning = runningSteps > 0;
  const hasFailed = failedSteps > 0;
  const lastTrace = traces.length > 0 ? traces[traces.length - 1] : undefined;
  const isRecovered = hasFailed && !hasRunning && (lastTrace?.status === "completed" || turnCompleted);
  const hasUnrecoveredFailed = hasFailed && !isRecovered;

  return {
    totalSteps: traces.length,
    completedSteps,
    cancelledSteps,
    runningSteps,
    failedSteps,
    languageCounts,
    selfHealCount,
    totalDurationMs,
    artifactCount: artifacts.size,
    hasRunning,
    hasFailed,
    isRecovered,
    hasUnrecoveredFailed,
  };
}

function groupConsecutiveStreamNodes(turnId: string, nodes: TurnStreamNode[]): GroupedTurnNode[] {
  const grouped: GroupedTurnNode[] = [];
  let pendingTraces: TracePanelRecord[] = [];
  let groupIndex = 0;

  const flushPending = () => {
    if (pendingTraces.length === 0) return;
    if (pendingTraces.length === 1) {
      const single = pendingTraces[0];
      grouped.push({
        kind: "trace",
        id: single.id,
        trace: single,
        createdAt: single.createdAt,
      });
    } else {
      grouped.push({
        kind: "trace-group",
        id: `${turnId}-trace-group-${groupIndex++}`,
        traces: pendingTraces,
        createdAt: pendingTraces[0].createdAt,
      });
    }
    pendingTraces = [];
  };

  for (const node of nodes) {
    if (node.kind === "trace" && !node.trace.stopProof) {
      pendingTraces.push(node.trace);
    } else {
      flushPending();
      grouped.push(node);
    }
  }
  flushPending();
  return grouped;
}

function buildConversationTurns(
  messages: ChatMessageView[],
  compactedTraces: TracePanelRecord[],
  runStatusById: Map<string, string>,
): ConversationTurn[] {
  const turns: ConversationTurn[] = [];
  let currentTurn: ConversationTurn | null = null;

  for (const message of messages) {
    if (message.role === "user") {
      currentTurn = {
        id: `turn-${message.id}`,
        user: message,
        assistants: [],
        traces: [],
        streamNodes: [],
        groupedNodes: [],
      };
      turns.push(currentTurn);
      continue;
    }

    if (!currentTurn) {
      currentTurn = {
        id: `turn-orphan-${message.id}`,
        user: null,
        assistants: [],
        traces: [],
        streamNodes: [],
        groupedNodes: [],
      };
      turns.push(currentTurn);
    }
    currentTurn.assistants.push(message);
  }

  if (turns.length === 0) {
    return [];
  }

  compactedTraces.forEach((trace) => {
    const traceTime = parsedTime(trace.createdAt);
    if (traceTime === null) {
      turns[turns.length - 1].traces.push(trace);
      return;
    }

    const targetIndex = turns.findIndex((turn, index) => {
      const start = parsedTime(turn.user?.createdAt) ?? Number.NEGATIVE_INFINITY;
      const nextStart = parsedTime(turns[index + 1]?.user?.createdAt) ?? Number.POSITIVE_INFINITY;
      return traceTime >= start && traceTime < nextStart;
    });
    turns[targetIndex >= 0 ? targetIndex : turns.length - 1].traces.push(trace);
  });

  // Interleave assistants and traces chronologically into a unified timeline
  turns.forEach((turn) => {
    const turnCompleted = hasCompletedAssistantReply(turn);
    turn.traces = turn.traces.map((trace) => {
      if (trace.status !== "in_progress") return trace;
      const runStatus = trace.runId ? runStatusById.get(trace.runId) : undefined;
      const settledStatus =
        runStatus === "completed" || (turnCompleted && !runStatus)
          ? "completed"
          : runStatus === "failed"
            ? "failed"
            : undefined;
      if (!settledStatus) return trace;
      return {
        ...trace,
        status: settledStatus,
        visibleInTimeline: true,
        duration: formatDurationMs(trace.durationMs, { running: false }),
      };
    });

    const items: TurnStreamNode[] = [
      ...turn.traces.map((tr) => ({
        kind: "trace" as const,
        id: tr.id,
        trace: tr,
        createdAt: tr.createdAt,
      })),
      ...turn.assistants.map((msg) => ({
        kind: "message" as const,
        id: `msg-${msg.id}`,
        message: msg,
        createdAt: msg.createdAt,
      })),
    ];

    items.sort((a, b) => {
      const timeA = parsedTime(a.createdAt) ?? Number.MIN_SAFE_INTEGER;
      const timeB = parsedTime(b.createdAt) ?? Number.MIN_SAFE_INTEGER;
      if (timeA !== timeB) return timeA - timeB;
      if (a.kind !== b.kind) {
        return a.kind === "message" ? -1 : 1;
      }
      return a.id.localeCompare(b.id);
    });

    turn.streamNodes = items;
    turn.groupedNodes = groupConsecutiveStreamNodes(turn.id, items);
  });

  return turns;
}

function hasCompletedAssistantReply(turn: ConversationTurn): boolean {
  return turn.assistants.some((m) => !m.isPending && m.content.trim().length > 0);
}

function formatTraceClipboard(traces: TracePanelRecord[]): string {
  return traces
    .map((trace, index) => {
      const lines = [
        `#${index + 1} ${trace.title}`,
        `status=${trace.status}`,
        `duration=${trace.duration}`,
      ];
      if (trace.createdAt) lines.push(`created_at=${trace.createdAt}`);
      if (trace.details) lines.push("", trace.details);
      return lines.join("\n");
    })
    .join("\n\n---\n\n");
}

const UserMessageCard = memo(function UserMessageCard({
  content,
  userLabel,
  tweakLabel,
  tweakTitle,
  onPrefill,
}: {
  content: string;
  userLabel: string;
  tweakLabel: string;
  tweakTitle: string;
  onPrefill: (text: string) => void;
}) {
  return (
    <article className="group mx-auto w-full max-w-[960px] rounded-xl border border-[#E6E4DD] bg-[#F1EFE9]/90 px-4 py-3">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-white">
            <User className="h-3 w-3" />
          </div>
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-600">
            {userLabel}
          </span>
        </div>
        {content.trim() ? (
          <button
            type="button"
            data-testid="tweak-rerun-button"
            aria-label={tweakLabel}
            title={tweakTitle}
            onClick={() => onPrefill(content)}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-500 opacity-0 transition hover:bg-white/90 hover:text-slate-800 focus-visible:opacity-100 group-hover:opacity-100 cursor-pointer"
          >
            <SlidersHorizontal className="h-3 w-3" />
            <span>{tweakLabel}</span>
          </button>
        ) : null}
      </div>
      <p className="text-[14px] leading-relaxed text-slate-900 whitespace-pre-wrap selection:bg-emerald-100">
        {content}
      </p>
    </article>
  );
});

const AssistantMessageCard = memo(function AssistantMessageCard({
  itemId,
  message,
  assistantLabel,
  copyResponseLabel,
  copiedLabel,
  generatingResponseLabel,
  isCopied,
  onCopy,
}: {
  itemId: string;
  message: ChatMessageView;
  assistantLabel: string;
  copyResponseLabel: string;
  copiedLabel: string;
  generatingResponseLabel: string;
  isCopied: boolean;
  onCopy: (messageId: string, content: string) => void;
}) {
  return (
    <article className="mx-auto w-full max-w-[1000px] rounded-xl border border-[#E6E4DD] bg-white p-4">
      <div className="mb-3 flex items-center justify-between border-b border-[#F1EFE9] pb-2">
        <div className="flex items-center gap-2">
          <div className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-600 text-white shadow-2xs">
            <Sparkles className="h-3 w-3" />
          </div>
          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-emerald-800">
            {assistantLabel}
          </span>
        </div>
        {!message.isPending && message.content.trim() ? (
          <button
            type="button"
            data-testid="copy-assistant-message"
            aria-label={copyResponseLabel}
            title={copyResponseLabel}
            onClick={() => onCopy(itemId, message.content)}
            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-400 transition hover:bg-[#F4F3EE] hover:text-slate-700 cursor-pointer"
          >
            {isCopied ? (
              <>
                <Check className="h-3 w-3 text-emerald-600" />
                <span className="text-emerald-700">{copiedLabel}</span>
              </>
            ) : (
              <>
                <Copy className="h-3 w-3" />
                <span>{copyResponseLabel}</span>
              </>
            )}
          </button>
        ) : null}
      </div>
      {message.isPending && !message.content ? (
        <div
          className="flex items-center gap-2 py-1 text-[14px] leading-6 text-slate-500"
          aria-label={generatingResponseLabel}
        >
          <span className="h-2 w-2 rounded-full bg-slate-500 animate-pulse" />
          <span>{message.pendingLabel ?? generatingResponseLabel}</span>
        </div>
      ) : (
        <div className="text-[14px] leading-relaxed text-slate-800">
          <MarkdownRenderer
            content={message.content}
            density="chat"
          />
        </div>
      )}
    </article>
  );
});

function matchesFocusedStep(trace: TracePanelRecord, focusedStepId: string | null): boolean {
  if (!focusedStepId) return false;
  return (
    focusedStepId === trace.stepId ||
    focusedStepId === trace.id ||
    Boolean(trace.sourceTraceIds?.includes(focusedStepId))
  );
}

export function ChatStream() {
  const { t, locale } = useI18n();
  const isZh = locale === "zh";
  const messages = useOmicsStore((state) => state.messages);
  const traces = useOmicsStore((state) => state.traces);
  const runs = useOmicsStore((state) => state.runs);
  const planSteps = useOmicsStore((state) => state.planSteps);
  const focusedStepId = useOmicsStore((state) => state.focusedStepId);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const sessions = useOmicsStore((state) => state.sessions);
  const hasSeenOnboarding = useOmicsStore((state) => state.hasSeenOnboarding);
  const setComposerDraft = useOmicsStore((state) => state.setComposerDraft);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);
  const retryMessage = useOmicsStore((state) => state.retryMessage);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const pushToast = useUiStore((state) => state.pushToast);
  const traceRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const scrollViewportRef = useRef<HTMLDivElement | null>(null);
  const isNearBottomRef = useRef(true);
  const autoExpandedStepsRef = useRef<Set<string>>(new Set());
  const autoCollapsedSupersededRef = useRef<Set<string>>(new Set());

  const runStatusById = useMemo(
    () =>
      new Map(
        runs.map((run) => {
          const rawStatus = run.rawStatus?.trim().toLowerCase();
          const status = rawStatus === "cancelled" || rawStatus === "canceled"
            ? "cancelled"
            : getRunLifecycleStatus(run);
          return [run.id, status] as const;
        }),
      ),
    [runs],
  );

  // Compact traces independently of messages so incoming streaming tokens never re-compact traces.
  const compactedTraces = useMemo(() => {
    const timelineTraces = traces
      .filter((trace) =>
        trace.visibleInTimeline !== false ||
        (trace.status === "in_progress" && trace.runId && runStatusById.get(trace.runId) === "cancelled"),
      )
      .map((trace) => {
        if (trace.status !== "in_progress" || !trace.runId || runStatusById.get(trace.runId) !== "cancelled") {
          return trace;
        }
        return {
          ...trace,
          status: "pending" as const,
          terminalOutcome: "cancelled" as const,
          visibleInTimeline: true,
        };
      });
    return compactToolInvocationTraces(timelineTraces, planSteps, t);
  }, [traces, runStatusById, planSteps, t]);

  const turns = useMemo(
    () => buildConversationTurns(messages, compactedTraces, runStatusById),
    [messages, compactedTraces, runStatusById],
  );
  const [showTraces, setShowTraces] = useState(true);
  const [_allGroupsExpanded, setAllGroupsExpanded] = useState(false);
  const [groupExpandedOverrides, setGroupExpandedOverrides] = useState<Record<string, boolean>>({});
  const [expandedTraceIds, setExpandedTraceIds] = useState<string[]>([]);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);

  const visibleTraceCount = turns.reduce((count, turn) => count + turn.traces.length, 0);
  const hasExecutionTrace = useMemo(
    () =>
      turns.some((turn) =>
        turn.traces.some(
          (tr) =>
            !tr.stopProof &&
            (Boolean(tr.code) ||
              Boolean(tr.toolName) ||
              Boolean(tr.language) ||
              tr.eventType !== "error"),
        ),
      ),
    [turns],
  );
  const showTraceToolbar = visibleTraceCount > 0 && hasExecutionTrace;
  const traceIds = useMemo(
    () => turns.flatMap((turn) => turn.traces.map((trace) => trace.id)),
    [turns],
  );
  const groupIds = useMemo(
    () =>
      turns.flatMap((turn) =>
        turn.groupedNodes
          .filter((node): node is Extract<GroupedTurnNode, { kind: "trace-group" }> => node.kind === "trace-group")
          .map((node) => node.id),
      ),
    [turns],
  );

  // Auto-expand active or unrecovered failed steps in the latest turn;
  // auto-collapse superseded turn errors once the user moves on to a newer turn.
  useEffect(() => {
    const activeIds: string[] = [];
    const supersededIdsToCollapse: string[] = [];
    const supersededGroupIdsToCollapse: string[] = [];

    turns.forEach((turn, turnIndex) => {
      const isSupersededTurn = turnIndex < turns.length - 1;
      const turnCompleted = hasCompletedAssistantReply(turn);
      const turnTraces = turn.traces.filter((tr) => !tr.stopProof);
      const turnHasRunning = turnTraces.some((tr) => tr.status === "in_progress");

      if (isSupersededTurn) {
        for (const trace of turnTraces) {
          if (trace.status === "failed" && !autoCollapsedSupersededRef.current.has(trace.id)) {
            autoCollapsedSupersededRef.current.add(trace.id);
            supersededIdsToCollapse.push(trace.id);
          }
        }
        for (const node of turn.groupedNodes) {
          if (node.kind === "trace-group" && !autoCollapsedSupersededRef.current.has(node.id)) {
            autoCollapsedSupersededRef.current.add(node.id);
            supersededGroupIdsToCollapse.push(node.id);
          }
        }
      }

      for (let i = 0; i < turnTraces.length; i += 1) {
        const trace = turnTraces[i];
        const recovered = isFailedTraceRecovered(trace, turnTraces, i, {
          turnCompleted,
          hasRunning: turnHasRunning,
        });
        const shouldAutoExpand =
          trace.status === "in_progress" ||
          (trace.status === "failed" && !recovered && !isSupersededTurn);
        if (shouldAutoExpand) {
          const stateKey = `${trace.id}:${trace.status}`;
          if (!autoExpandedStepsRef.current.has(stateKey)) {
            autoExpandedStepsRef.current.add(stateKey);
            activeIds.push(trace.id);
          }
        }
      }
    });

    if (activeIds.length > 0 || supersededIdsToCollapse.length > 0) {
      setExpandedTraceIds((prev) => {
        const collapseSet = new Set(supersededIdsToCollapse);
        const next = prev.filter((id) => !collapseSet.has(id));
        for (const id of activeIds) {
          if (!next.includes(id)) next.push(id);
        }
        if (next.length === prev.length && next.every((id, idx) => id === prev[idx])) {
          return prev;
        }
        return next;
      });
    }

    if (supersededGroupIdsToCollapse.length > 0) {
      setGroupExpandedOverrides((prev) => {
        let changed = false;
        const next = { ...prev };
        for (const gid of supersededGroupIdsToCollapse) {
          if (next[gid] === true) {
            delete next[gid];
            changed = true;
          }
        }
        return changed ? next : prev;
      });
    }
  }, [turns]);

  const copyTraces = () => {
    void navigator.clipboard.writeText(formatTraceClipboard(compactedTraces));
  };

  const expandAllTraces = () => {
    setAllGroupsExpanded(true);
    const overrides: Record<string, boolean> = {};
    for (const id of groupIds) overrides[id] = true;
    setGroupExpandedOverrides(overrides);
    setExpandedTraceIds(traceIds);
  };

  const collapseAllTraces = () => {
    setAllGroupsExpanded(false);
    const overrides: Record<string, boolean> = {};
    for (const id of groupIds) overrides[id] = false;
    setGroupExpandedOverrides(overrides);
    setExpandedTraceIds([]);
  };

  useEffect(() => {
    if (!focusedStepId) return;
    if (!showTraces) {
      setShowTraces(true);
    }
    let target: TracePanelRecord | undefined;
    let containingGroupId: string | null = null;
    for (const turn of turns) {
      for (const node of turn.groupedNodes) {
        if (node.kind === "trace" && matchesFocusedStep(node.trace, focusedStepId)) {
          target = node.trace;
          break;
        }
        if (node.kind === "trace-group") {
          const matched = node.traces.find((trace) => matchesFocusedStep(trace, focusedStepId));
          if (matched) {
            target = matched;
            containingGroupId = node.id;
            break;
          }
        }
      }
      if (target) break;
    }
    if (!target) return;

    if (containingGroupId) {
      setGroupExpandedOverrides((prev) =>
        prev[containingGroupId] === true ? prev : { ...prev, [containingGroupId]: true },
      );
    }
    setExpandedTraceIds((prev) => (prev.includes(target.id) ? prev : [...prev, target.id]));

    const targetId = target.id;
    const scrollToTarget = () => {
      traceRefs.current[targetId]?.scrollIntoView({
        block: "center",
        behavior: "smooth",
      });
    };
    scrollToTarget();
    if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(scrollToTarget);
    }
  }, [focusedStepId, showTraces, turns]);

  const handleScroll = useCallback(() => {
    const el = scrollViewportRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom < 96;
    isNearBottomRef.current = nearBottom;
    setShowScrollToBottom(!nearBottom && el.scrollHeight > el.clientHeight + 120);
  }, []);

  const scrollToBottom = useCallback((smooth = true) => {
    const el = scrollViewportRef.current;
    if (!el) return;
    isNearBottomRef.current = true;
    setShowScrollToBottom(false);
    if (smooth && typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    } else {
      el.scrollTop = el.scrollHeight;
    }
  }, []);

  const latestMessageLength = messages.length > 0 ? messages[messages.length - 1]?.content.length ?? 0 : 0;
  useEffect(() => {
    if (turns.length === 0) {
      setShowScrollToBottom(false);
      return;
    }
    if (isNearBottomRef.current) {
      scrollToBottom(false);
    }
  }, [turns.length, messages.length, latestMessageLength, isStreaming, scrollToBottom]);

  const copyAssistantMessage = useCallback(async (messageId: string, content: string) => {
    if (!content.trim() || !navigator.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(content);
      setCopiedMessageId(messageId);
      pushToast(t("responseCopied"), "success");
      window.setTimeout(() => {
        setCopiedMessageId((current) => (current === messageId ? null : current));
      }, 2000);
    } catch {
      // ignore clipboard denial
    }
  }, [pushToast, t]);

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
    <ScrollArea ref={scrollViewportRef} onScroll={handleScroll} className="flex-1 px-4 py-4 md:px-6">
      <div className="w-full space-y-6">
        {showTraceToolbar ? (
          <div data-testid="trace-toolbar" className="mx-auto -mt-1 -mb-3 flex w-full max-w-[1200px] items-center justify-end">
            <div className="inline-flex items-center gap-0.5 rounded-full border border-[#E6E4DD] bg-white/90 px-1.5 py-0.5 text-[11.5px] text-slate-600">
              <button
                type="button"
                aria-label={showTraces ? t("hideTraces") : t("showTraces")}
                title={showTraces ? t("hideTraces") : t("showTraces")}
                className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 font-medium text-slate-700 transition-colors hover:bg-[#F4F3EE] hover:text-slate-950 cursor-pointer"
                onClick={() => setShowTraces((value) => !value)}
              >
                {showTraces ? <EyeOff className="h-3.5 w-3.5 text-slate-500" /> : <Eye className="h-3.5 w-3.5 text-slate-500" />}
                <span>{showTraces ? t("hideTraces") : t("showTraces")}</span>
                <span className="rounded-full bg-[#F4F3EE] px-1.5 py-0 font-mono text-[11px] text-slate-500">
                  {visibleTraceCount}
                </span>
              </button>
              <span className="h-3.5 w-px bg-[#E6E4DD]" aria-hidden="true" />
              <button
                type="button"
                aria-label={t("copyTraces")}
                title={t("copyTraces")}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
                onClick={copyTraces}
              >
                <Copy className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                aria-label={t("expandAll")}
                title={t("expandAll")}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
                onClick={expandAllTraces}
              >
                <ChevronsUpDown className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                aria-label={t("collapseAll")}
                title={t("collapseAll")}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
                onClick={collapseAllTraces}
              >
                <ChevronsDownUp className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ) : null}
        <GovernanceCaveatBanner />
        {turns.length === 0 ? (
          isLoading ? (
            <div
              data-testid="chat-loading-skeleton"
              className="my-auto flex flex-col items-center justify-center py-20 text-center"
            >
              <div className="flex items-center gap-2.5 rounded-full bg-slate-100 px-4 py-2 text-xs font-medium text-slate-500 shadow-2xs animate-pulse">
                <span className="relative flex h-2 w-2">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                </span>
                {t("loadingConversation")}
              </div>
            </div>
          ) : !hasSeenOnboarding && sessions.length === 0 ? (
            <OnboardingGuide />
          ) : (
            <div
              data-testid="empty-workspace-state"
              className="my-auto flex flex-col items-center justify-center py-14 px-4 text-center"
            >
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl border border-[#E6E4DD] bg-white shadow-2xs">
                <Sparkles className="h-5 w-5 text-emerald-700" />
              </div>
              <h3 className="text-[15px] font-semibold tracking-tight text-slate-900">
                {t("emptySessionTitle")}
              </h3>
              <p className="mt-1 max-w-md text-[13px] text-slate-500 leading-relaxed">
                {t("emptySessionSubtitle")}
              </p>
              <div className="mt-6 grid w-full max-w-2xl grid-cols-1 gap-2.5 text-left sm:grid-cols-3">
                {[
                  {
                    icon: FileSpreadsheet,
                    title: t("starterQcTitle"),
                    desc: t("starterQcDesc"),
                    prompt: t("starterQcPrompt"),
                  },
                  {
                    icon: Dna,
                    title: t("starterDegTitle"),
                    desc: t("starterDegDesc"),
                    prompt: t("starterDegPrompt"),
                  },
                  {
                    icon: BarChart2,
                    title: t("starterPlotTitle"),
                    desc: t("starterPlotDesc"),
                    prompt: t("starterPlotPrompt"),
                  },
                ].map(({ icon: Icon, title, desc, prompt }) => (
                  <button
                    key={title}
                    type="button"
                    onClick={() => setComposerDraft(prompt)}
                    className="group flex flex-col items-start rounded-xl border border-[#E6E4DD] bg-white p-3.5 text-left shadow-2xs transition hover:border-emerald-600/40 hover:bg-[#FAF9F6] cursor-pointer"
                  >
                    <div className="mb-2 flex h-7 w-7 items-center justify-center rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] text-slate-600 transition group-hover:border-emerald-200 group-hover:bg-emerald-50 group-hover:text-emerald-700">
                      <Icon className="h-3.5 w-3.5" />
                    </div>
                    <span className="text-[13px] font-medium text-slate-800 group-hover:text-slate-950">
                      {title}
                    </span>
                    <span className="mt-1 text-[11.5px] leading-relaxed text-slate-500">
                      {desc}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )
        ) : null}
        <Accordion type="multiple" value={expandedTraceIds} onValueChange={setExpandedTraceIds} className="space-y-6">
          {turns.map((turn, turnIndex) => {
            const isSupersededTurn = turnIndex < turns.length - 1;
            return (
            <section key={turn.id} className="space-y-3.5">
              {turn.user ? (
                <UserMessageCard
                  content={turn.user.content}
                  userLabel={t("user")}
                  tweakLabel={isZh ? "微调重跑" : "Edit & Re-run"}
                  tweakTitle={
                    isZh
                      ? "回填到输入框微调参数后线性重跑"
                      : "Prefill composer to tweak parameters and re-run linearly"
                  }
                  onPrefill={prefillComposer}
                />
              ) : null}

              {/* Interleaved Timeline: turn.user -> turn.traces -> turn.assistants */}
              <div className="space-y-3">
                {(() => {
                  const turnCompleted = hasCompletedAssistantReply(turn);
                  const turnTraces = turn.traces.filter((tr) => !tr.stopProof);
                  const turnHasRunning = turnTraces.some((tr) => tr.status === "in_progress");
                  return turn.groupedNodes.map((item) => {
                    if (item.kind === "trace-group") {
                      if (!showTraces) return null;
                      const summary = summarizeTraceGroup(item.traces, { turnCompleted });
                      const hasFocused = item.traces.some((tr) => matchesFocusedStep(tr, focusedStepId));
                      const defaultExpanded =
                        summary.hasRunning ||
                        (summary.hasUnrecoveredFailed && !isSupersededTurn) ||
                        hasFocused;
                      const isExpanded = hasFocused
                        ? true
                        : (groupExpandedOverrides[item.id] ?? defaultExpanded);
                      const hasRetryableFailure = item.traces.some(
                        (tr) => tr.status === "failed" && tr.metadata?.retryable !== false,
                      );
                      const groupCancelled = summary.cancelledSteps > 0;
                      const showGroupRetryButton =
                        summary.hasUnrecoveredFailed &&
                        !isSupersededTurn &&
                        hasRetryableFailure &&
                        Boolean(turn.user?.content.trim());
                      const primaryLabel = summary.hasRunning
                        ? t("traceGroupRunning", {
                            done: summary.completedSteps,
                            total: summary.totalSteps,
                          })
                        : summary.hasUnrecoveredFailed
                          ? t("traceGroupFailed", {
                              failed: summary.failedSteps,
                              total: summary.totalSteps,
                            })
                          : groupCancelled
                            ? t("traceGroupCancelled", {
                                done: summary.completedSteps,
                                total: summary.totalSteps,
                              })
                            : t("traceGroupCompleted", { count: summary.totalSteps });

                      const metaSegments: string[] = [];
                      if (summary.languageCounts.length > 0) {
                        metaSegments.push(
                          summary.languageCounts
                            .map((entry) => `${entry.label} ×${entry.count}`)
                            .join(" / "),
                        );
                      }
                      if (summary.selfHealCount > 0) {
                        metaSegments.push(t("traceGroupSelfHeal", { count: summary.selfHealCount }));
                      }
                      if (summary.totalDurationMs !== null && summary.totalDurationMs >= 50) {
                        metaSegments.push(
                          t("traceGroupDuration", {
                            duration: formatDurationMs(summary.totalDurationMs),
                          }),
                        );
                      }
                      if (summary.artifactCount > 0) {
                        metaSegments.push(t("traceGroupArtifacts", { count: summary.artifactCount }));
                      }

                      return (
                        <div
                          key={item.id}
                          data-testid="turn-trace-group"
                          data-expanded={isExpanded ? "true" : "false"}
                          data-recovered={summary.isRecovered ? "true" : "false"}
                          className="my-1.5"
                        >
                          <div className="overflow-hidden rounded-lg border border-[#E6E4DD] bg-[#FAF9F6]/75">
                            <div className="flex items-center justify-between gap-1">
                              <button
                                type="button"
                                data-testid="turn-trace-group-toggle"
                                aria-expanded={isExpanded}
                                aria-label={t("traceGroupToggleAria")}
                                onClick={() =>
                                  setGroupExpandedOverrides((prev) => ({
                                    ...prev,
                                    [item.id]: !isExpanded,
                                  }))
                                }
                                className="flex min-w-0 flex-1 items-center justify-between gap-2 px-3 py-2 text-left transition-colors hover:bg-[#F3F1EB] cursor-pointer"
                              >
                                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-0.5 text-[12.5px]">
                                  {summary.hasRunning ? (
                                    <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600" />
                                  ) : summary.hasUnrecoveredFailed ? (
                                    <AlertCircle
                                      className={`h-3.5 w-3.5 shrink-0 ${
                                        isSupersededTurn ? "text-slate-400" : "text-rose-600"
                                      }`}
                                    />
                                  ) : groupCancelled ? (
                                    <Ban className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                                  ) : (
                                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                                  )}
                                  <span
                                    className={`font-medium ${
                                      summary.hasUnrecoveredFailed && isSupersededTurn
                                        ? "text-slate-500"
                                        : "text-slate-800"
                                    }`}
                                  >
                                    {primaryLabel}
                                  </span>
                                  {metaSegments.length > 0 ? (
                                    <span className="truncate font-mono text-[11.5px] text-slate-500">
                                      · {metaSegments.join(" · ")}
                                    </span>
                                  ) : null}
                                </div>
                                {isExpanded ? (
                                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                                ) : (
                                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                                )}
                              </button>
                              {showGroupRetryButton ? (
                                <button
                                  type="button"
                                  data-testid="turn-retry-button"
                                  disabled={isStreaming}
                                  onClick={() => void retryMessage(turn.user!.content)}
                                  className="mr-2 inline-flex shrink-0 items-center gap-1 rounded-md border border-rose-300/90 bg-white px-2 py-1 text-[11px] font-medium text-rose-800 shadow-2xs transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-45 cursor-pointer"
                                >
                                  <RotateCcw className="h-3 w-3" />
                                  <span>{isZh ? "重新运行" : "Retry"}</span>
                                </button>
                              ) : null}
                            </div>

                            {isExpanded ? (
                              <div
                                data-testid="trace-timeline-rail"
                                className="relative border-t border-[#E6E4DD]/80 bg-white/75 py-2 pl-4 pr-2.5 before:pointer-events-none before:absolute before:left-[15px] before:top-3 before:bottom-3 before:w-px before:bg-[#E6E4DD]"
                              >
                                {item.traces.map((trace, idx) => {
                                  const recovered =
                                    summary.isRecovered ||
                                    isFailedTraceRecovered(trace, item.traces, idx, {
                                      turnCompleted,
                                      hasRunning: summary.hasRunning,
                                    });
                                  return (
                                    <TracePanel
                                      key={trace.id}
                                      trace={trace}
                                      recovered={recovered}
                                      superseded={isSupersededTurn}
                                      focused={focusedStepId === trace.stepId || matchesFocusedStep(trace, focusedStepId)}
                                      onRetry={
                                        turn.user?.content.trim()
                                          ? () => void retryMessage(turn.user!.content)
                                          : undefined
                                      }
                                      retryDisabled={isStreaming}
                                      setRef={(node) => {
                                        traceRefs.current[trace.id] = node;
                                      }}
                                    />
                                  );
                                })}
                              </div>
                            ) : null}
                          </div>
                        </div>
                      );
                    }

                    if (item.kind === "trace") {
                      if (!showTraces) return null;
                      const trace = item.trace;
                      const traceIdx = turnTraces.findIndex((tr) => tr.id === trace.id);
                      const recovered =
                        traceIdx >= 0
                          ? isFailedTraceRecovered(trace, turnTraces, traceIdx, {
                              turnCompleted,
                              hasRunning: turnHasRunning,
                            })
                          : false;
                      return (
                      <div key={item.id} className="mx-auto my-2 w-full max-w-[1200px] pl-2 sm:pl-3">
                          <TracePanel
                            trace={trace}
                            recovered={recovered}
                            superseded={isSupersededTurn}
                            focused={focusedStepId === trace.stepId || matchesFocusedStep(trace, focusedStepId)}
                            onRetry={
                              turn.user?.content.trim()
                                ? () => void retryMessage(turn.user!.content)
                                : undefined
                            }
                            retryDisabled={isStreaming}
                            setRef={(node) => {
                              traceRefs.current[trace.id] = node;
                            }}
                          />
                        </div>
                      );
                    }

                    return (
                      <AssistantMessageCard
                        key={item.id}
                        itemId={item.id}
                        message={item.message}
                        assistantLabel={t("assistant")}
                        copyResponseLabel={t("copyResponse")}
                        copiedLabel={t("copied")}
                        generatingResponseLabel={t("generatingResponse")}
                        isCopied={copiedMessageId === item.id}
                        onCopy={copyAssistantMessage}
                      />
                    );
                  });
                })()}
              </div>
            </section>
            );
          })}
        </Accordion>
      </div>
    </ScrollArea>
    {showScrollToBottom ? (
      <button
        type="button"
        data-testid="scroll-to-bottom-button"
        onClick={() => scrollToBottom(true)}
        className="absolute bottom-4 left-1/2 -translate-x-1/2 z-10 inline-flex items-center gap-1.5 rounded-full border border-[#E6E4DD] bg-white/95 px-3 py-1.5 text-[12px] font-medium text-slate-700 shadow-md backdrop-blur-xs transition hover:border-emerald-600/40 hover:bg-[#FAF9F6] hover:text-slate-950 cursor-pointer"
      >
        <ArrowDown className="h-3.5 w-3.5 text-emerald-700" />
        <span>{t("scrollToBottom")}</span>
      </button>
    ) : null}
    </div>
  );
}
