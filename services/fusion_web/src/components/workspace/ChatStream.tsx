import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  BarChart2,
  Check,
  ChevronsDownUp,
  ChevronsUpDown,
  Copy,
  Dna,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Sparkles,
  User,
} from "lucide-react";
import { Accordion } from "../ui/accordion";
import { OnboardingGuide } from "../onboarding/OnboardingGuide";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import { TracePanel, type TracePanelRecord } from "../traces/TracePanel";
import { useOmicsStore, type PlanStep } from "../../store/useOmicsStore";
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

type ConversationTurn = {
  id: string;
  user: ChatMessageView | null;
  assistants: ChatMessageView[];
  traces: TracePanelRecord[];
  streamNodes: TurnStreamNode[];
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
  return [...traces].sort((left, right) => {
    const leftTime = parsedTime(left.createdAt) ?? Number.MAX_SAFE_INTEGER;
    const rightTime = parsedTime(right.createdAt) ?? Number.MAX_SAFE_INTEGER;
    if (leftTime !== rightTime) return leftTime - rightTime;
    return left.id.localeCompare(right.id);
  });
}

function appendSection(sections: string[], label: string, value: string | null | undefined) {
  if (!value || !value.trim()) return;
  sections.push(`${label}\n${value.trim()}`);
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

function detectBioinformaticsHeuristics(code: string): string | null {
  const lower = code.toLowerCase();
  if (lower.includes("pydeseq2") || lower.includes("deseqdataset") || lower.includes("deseqstats")) {
    return "差异表达分析：运行 PyDESeq2 负二项模型拟合";
  }
  if (lower.includes("deseq2") || lower.includes("deseq(")) {
    return "差异表达分析：运行 DESeq2 广义线性模型";
  }
  if (lower.includes("volcano") || (lower.includes("log2foldchange") && lower.includes("pvalue") && lower.includes("scatter"))) {
    return "绘制差异表达火山图 (Volcano Plot)";
  }
  if (lower.includes("clustermap") || (lower.includes("heatmap") && lower.includes("seaborn"))) {
    return "绘制基因表达聚类热图 (Heatmap)";
  }
  if (lower.includes("scanpy") || lower.includes("sc.pp.") || lower.includes("anndata")) {
    return "单细胞转录组数据处理 (Scanpy)";
  }
  if (lower.includes("gsea") || lower.includes("enrichr") || lower.includes("clusterprofiler")) {
    return "基因功能与通路富集分析 (GSEA / ORA)";
  }
  if (lower.includes("negative_binomial") || (lower.includes("np.random") && lower.includes("count"))) {
    return "构建 Bulk RNA-seq 模拟表达量矩阵与样本元数据";
  }
  if (lower.includes("fastqc") || lower.includes("trimmomatic") || lower.includes("hisat2")) {
    return "生信高通量测序质控与序列比对";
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

function compactToolInvocationTraces(
  traces: TracePanelRecord[],
  planSteps: PlanStep[] | undefined,
  t: (key: I18nKey) => string
): TracePanelRecord[] {
  const compacted: TracePanelRecord[] = [];
  let activeTool: TracePanelRecord | null = null;
  let activeSections: string[] = [];
  let activeCode: string | null = null;
  let activeStdout: string[] = [];
  let activeStderr: string[] = [];
  let activeArtifacts = new Set<string>();

  const flushActiveTool = () => {
    if (!activeTool) return;
    const combinedStdout = activeStdout.join("");
    const combinedStderr = activeStderr.join("");
    const detectedArtifacts = Array.from(
      new Set([
        ...activeArtifacts,
        ...extractArtifactFilenames(combinedStdout),
        ...extractArtifactFilenames(combinedStderr),
        ...(activeTool.rawContent ? extractArtifactFilenames(activeTool.rawContent) : []),
      ])
    );

    compacted.push({
      ...activeTool,
      title: activeTool.title || deriveActionTitle(activeTool, planSteps, activeCode),
      code: activeCode,
      stdout: combinedStdout || null,
      stderr: combinedStderr || null,
      codeLineCount: activeCode ? activeCode.split("\n").length : 0,
      artifactNames: detectedArtifacts,
      details: activeSections.length > 0 ? activeSections.join("\n\n---\n\n") : activeTool.details,
    });
    activeTool = null;
    activeSections = [];
    activeCode = null;
    activeStdout = [];
    activeStderr = [];
    activeArtifacts = new Set();
  };

  for (const trace of sortTracesByTime(traces)) {
    // Hide pure internal todo_write control flow events from the chat timeline
    if (trace.eventType === "todo_write") {
      continue;
    }

    const isExecutionStart =
      trace.eventType === "tool_call_started" || trace.eventType === "execution_started";

    if (isExecutionStart) {
      if (activeTool && trace.runId && trace.runId === activeTool.runId) {
        // Same run execution event: merge code if we didn't have code yet
        const code = extractCodeContent(trace.rawContent ?? trace.details);
        if (code && !activeCode) {
          activeCode = code;
          activeTool.code = code;
          activeTool.title = deriveActionTitle(trace, planSteps, code);
        }
        if (trace.metadata?.language) {
          activeTool.language = String(trace.metadata.language);
        }
        appendSection(activeSections, t("inputSection"), trace.rawContent ?? trace.details);
        continue;
      }

      flushActiveTool();
      activeTool = { ...trace };
      activeSections = [];
      activeStdout = [];
      activeStderr = [];
      activeArtifacts = new Set();

      const code = extractCodeContent(trace.rawContent ?? trace.details);
      activeCode = code;
      const smartTitle = deriveActionTitle(trace, planSteps, code);
      activeTool.title = smartTitle;

      appendSection(activeSections, t("inputSection"), trace.rawContent ?? trace.details);
      continue;
    }

    if (activeTool && (!trace.runId || trace.runId === activeTool.runId)) {
      if (trace.eventType === "execution_stdout") {
        appendSection(activeSections, t("stdoutSection"), trace.rawContent);
        if (trace.rawContent) activeStdout.push(trace.rawContent);
      } else if (trace.eventType === "execution_stderr") {
        appendSection(activeSections, t("stderrSection"), trace.rawContent);
        if (trace.rawContent) activeStderr.push(trace.rawContent);
      } else if (trace.eventType === "tool_call_log") {
        appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      } else if (trace.eventType === "tool_call_delta") {
        appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      } else if (trace.eventType === "tool_result") {
        appendSection(activeSections, t("outputSection"), trace.rawContent ?? trace.details);
        if (trace.rawContent) activeStdout.push(trace.rawContent);
      } else if (trace.eventType === "execution_completed") {
        appendSection(activeSections, t("executorSection"), trace.details);
      } else if (trace.eventType === "artifact_created") {
        const fn =
          (typeof trace.metadata?.filename === "string" ? trace.metadata.filename : null) ||
          (typeof trace.metadata?.name === "string" ? trace.metadata.name : null) ||
          (trace.rawContent && !trace.rawContent.includes("\n") ? trace.rawContent.trim() : null);
        if (fn) {
          activeArtifacts.add(fn);
        }
        appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      } else {
        appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      }

      if (trace.status === "failed") activeTool = { ...activeTool, status: "failed" };
      if (trace.eventType === "tool_result" || trace.eventType === "execution_completed") {
        activeTool = { ...activeTool, status: trace.status === "failed" ? "failed" : "completed" };
      }
      continue;
    }

    flushActiveTool();

    // Standalone trace handling
    const standaloneCode = extractCodeContent(trace.rawContent ?? trace.details);
    if (standaloneCode && (trace.eventType === "execution_started" || trace.eventType === "tool_call_started")) {
      compacted.push({
        ...trace,
        title: deriveActionTitle(trace, planSteps, standaloneCode),
        code: standaloneCode,
        codeLineCount: standaloneCode.split("\n").length,
        artifactNames: extractArtifactFilenames(trace.details + "\n" + (trace.rawContent ?? "")),
      });
      continue;
    }

    compacted.push(trace);
  }

  flushActiveTool();
  return compacted;
}

function buildConversationTurns(
  messages: ChatMessageView[],
  traces: TracePanelRecord[],
  planSteps: PlanStep[] | undefined,
  translateTraceLabel: (key: I18nKey) => string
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
      };
      turns.push(currentTurn);
    }
    currentTurn.assistants.push(message);
  }

  if (turns.length === 0) {
    return [];
  }

  const meaningfulTraces = compactToolInvocationTraces(
    traces.filter((trace) => trace.visibleInTimeline !== false),
    planSteps,
    translateTraceLabel
  );

  meaningfulTraces.forEach((trace) => {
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
  });

  return turns;
}

function formatTraceClipboard(
  traces: TracePanelRecord[],
  planSteps: PlanStep[] | undefined,
  translateTraceLabel: (key: I18nKey) => string
): string {
  return compactToolInvocationTraces(
    traces.filter((trace) => trace.visibleInTimeline !== false),
    planSteps,
    translateTraceLabel
  )
    .map((trace, index) => {
      const lines = [
        `#${index + 1} ${trace.title}`,
        `status=${trace.status}`,
        `time=${trace.duration}`,
      ];
      if (trace.createdAt) lines.push(`created_at=${trace.createdAt}`);
      if (trace.details) lines.push("", trace.details);
      return lines.join("\n");
    })
    .join("\n\n---\n\n");
}

export function ChatStream() {
  const { t } = useI18n();
  const messages = useOmicsStore((state) => state.messages);
  const traces = useOmicsStore((state) => state.traces);
  const planSteps = useOmicsStore((state) => state.planSteps);
  const focusedStepId = useOmicsStore((state) => state.focusedStepId);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const sessions = useOmicsStore((state) => state.sessions);
  const hasSeenOnboarding = useOmicsStore((state) => state.hasSeenOnboarding);
  const setComposerDraft = useOmicsStore((state) => state.setComposerDraft);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const pushToast = useUiStore((state) => state.pushToast);
  const traceRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const scrollViewportRef = useRef<HTMLDivElement | null>(null);
  const isNearBottomRef = useRef(true);
  const turns = useMemo(
    () => buildConversationTurns(messages, traces, planSteps, t),
    [messages, traces, planSteps, t]
  );
  const [showTraces, setShowTraces] = useState(true);
  const [_autoExpanded, _setAutoExpanded] = useState(false);
  const [expandedTraceIds, setExpandedTraceIds] = useState<string[]>([]);
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [showScrollToBottom, setShowScrollToBottom] = useState(false);
  const visibleTraceCount = turns.reduce((count, turn) => count + turn.traces.length, 0);
  const traceIds = turns.flatMap((turn) => turn.traces.map((trace) => trace.id));

  const copyTraces = () => {
    void navigator.clipboard.writeText(formatTraceClipboard(traces, planSteps, t));
  };

  useEffect(() => {
    if (!focusedStepId) return;
    if (!showTraces) {
      setShowTraces(true);
    }
    const target = turns.flatMap((turn) => turn.traces).find((trace) => focusedStepId === trace.stepId);
    if (!target) return;
    setExpandedTraceIds((prev) => (prev.includes(target.id) ? prev : [...prev, target.id]));
    traceRefs.current[target.id]?.scrollIntoView({
      block: "center",
      behavior: "smooth",
    });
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

  async function copyAssistantMessage(messageId: string, content: string) {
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
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
    <ScrollArea ref={scrollViewportRef} onScroll={handleScroll} className="flex-1 px-4 py-4 md:px-6">
      <div className="w-full space-y-6">
        {visibleTraceCount > 0 ? (
          <div className="flex items-center justify-end">
            <div className="inline-flex items-center gap-1 rounded-full border border-[#E6E4DD] bg-white/90 px-2 py-1 text-[12px] text-slate-600 shadow-2xs">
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
                onClick={() => setExpandedTraceIds(traceIds)}
              >
                <ChevronsUpDown className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                aria-label={t("collapseAll")}
                title={t("collapseAll")}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-slate-500 transition-colors hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
                onClick={() => setExpandedTraceIds([])}
              >
                <ChevronsDownUp className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        ) : null}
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
          {turns.map((turn) => (
            <section key={turn.id} className="space-y-3.5">
              {turn.user ? (
                <article className="rounded-2xl border border-[#E6E4DD] bg-[#F1EFE9]/90 px-4 py-3 shadow-2xs">
                  <div className="mb-1.5 flex items-center gap-2">
                    <div className="flex h-5 w-5 items-center justify-center rounded-full bg-slate-800 text-white">
                      <User className="h-3 w-3" />
                    </div>
                    <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                      {t("user")}
                    </span>
                  </div>
                  <p className="text-[14px] leading-relaxed text-slate-900 whitespace-pre-wrap selection:bg-emerald-100">
                    {turn.user.content}
                  </p>
                </article>
              ) : null}

              {/* Interleaved Timeline: turn.user -> turn.traces -> turn.assistants */}
              <div className="space-y-3">
                {turn.streamNodes.map((item) => {
                  if (item.kind === "trace") {
                    if (!showTraces) return null;
                    const trace = item.trace;
                    return (
                      <div key={item.id} className="my-2 pl-2 sm:pl-3">
                        <TracePanel
                          trace={trace}
                          focused={focusedStepId === trace.stepId}
                          setRef={(node) => {
                            traceRefs.current[trace.id] = node;
                          }}
                        />
                      </div>
                    );
                  }

                  return (
                    <article key={item.id} className="rounded-2xl border border-[#E6E4DD] bg-white p-5 shadow-2xs">
                      <div className="mb-3 flex items-center justify-between border-b border-[#F1EFE9] pb-2">
                        <div className="flex items-center gap-2">
                          <div className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-600 text-white shadow-2xs">
                            <Sparkles className="h-3 w-3" />
                          </div>
                          <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-emerald-800">
                            {t("assistant")}
                          </span>
                        </div>
                        {!item.message.isPending && item.message.content.trim() ? (
                          <button
                            type="button"
                            data-testid="copy-assistant-message"
                            aria-label={t("copyResponse")}
                            title={t("copyResponse")}
                            onClick={() => void copyAssistantMessage(item.id, item.message.content)}
                            className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-400 transition hover:bg-[#F4F3EE] hover:text-slate-700 cursor-pointer"
                          >
                            {copiedMessageId === item.id ? (
                              <>
                                <Check className="h-3 w-3 text-emerald-600" />
                                <span className="text-emerald-700">{t("copied")}</span>
                              </>
                            ) : (
                              <>
                                <Copy className="h-3 w-3" />
                                <span>{t("copyResponse")}</span>
                              </>
                            )}
                          </button>
                        ) : null}
                      </div>
                      {item.message.isPending && !item.message.content ? (
                        <div
                          className="flex items-center gap-2 py-1 text-[14px] leading-6 text-slate-500"
                          aria-label={t("generatingResponse")}
                        >
                          <span className="h-2 w-2 rounded-full bg-slate-500 animate-pulse" />
                          <span>{item.message.pendingLabel ?? t("generatingResponse")}</span>
                        </div>
                      ) : (
                        <div className="text-[14px] leading-relaxed text-slate-800">
                          <MarkdownRenderer
                            content={item.message.content}
                            density="chat"
                          />
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            </section>
          ))}
        </Accordion>
      </div>
    </ScrollArea>
    {showScrollToBottom ? (
      <button
        type="button"
        data-testid="scroll-to-bottom-button"
        aria-label={t("scrollToBottom")}
        onClick={() => scrollToBottom(true)}
        className="absolute bottom-4 right-6 z-20 inline-flex items-center gap-1.5 rounded-full border border-[#E6E4DD] bg-white/95 px-3 py-1.5 text-[12px] font-medium text-slate-700 shadow-md backdrop-blur-xs transition hover:border-slate-300 hover:bg-white hover:text-slate-950 cursor-pointer"
      >
        <ArrowDown className="h-3.5 w-3.5 text-emerald-600" />
        <span>{t("scrollToBottom")}</span>
      </button>
    ) : null}
    </div>
  );
}
