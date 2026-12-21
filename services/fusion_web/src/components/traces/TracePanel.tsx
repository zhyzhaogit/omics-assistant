import { useEffect, useMemo, useState } from "react";
import {
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "../ui/accordion";
import {
  CheckCircle2,
  Circle,
  Loader2,
  AlertCircle,
  Code2,
  Terminal,
  Copy,
  Check,
  Dna,
  Ban,
  BarChart2,
  Microscope,
  FlaskConical,
  FileSpreadsheet,
  Table2,
  ShieldCheck,
  RotateCcw,
  ChevronDown,
  ChevronRight,
  Paperclip,
} from "lucide-react";
import type { StopProofReceipt, TaskStatus } from "../../store/useOmicsStore";
import { formatDurationMs } from "../../store/reducers/traceReducer";
import { ArtifactFilePill } from "../markdown/MarkdownRenderer";
import { useI18n } from "../../i18n";
import { highlightCode } from "../../utils/codeHighlight";

export const statusTone: Record<TaskStatus, string> = {
  pending: "border-l-slate-300 text-slate-700",
  in_progress: "border-l-blue-500 text-blue-700",
  completed: "border-l-emerald-500 text-emerald-700",
  failed: "border-l-rose-500 text-rose-700",
};

export interface TracePanelRecord {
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
  terminalOutcome?: "cancelled";
}

function StatusIcon({
  status,
  recovered = false,
  superseded = false,
  cancelled = false,
}: {
  status: TaskStatus;
  recovered?: boolean;
  superseded?: boolean;
  cancelled?: boolean;
}) {
  if (cancelled) return <Ban className="h-4 w-4 text-amber-600 shrink-0" />;
  if (status === "completed") {
    return <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />;
  }
  if (status === "in_progress") {
    return <Loader2 className="h-4 w-4 animate-spin text-blue-600 shrink-0" />;
  }
  if (status === "failed") {
    return (
      <AlertCircle
        className={`h-4 w-4 shrink-0 ${
          superseded ? "text-slate-400" : recovered ? "text-amber-500" : "text-rose-600"
        }`}
      />
    );
  }
  return <Circle className="h-4 w-4 text-slate-400 shrink-0" />;
}

export interface DiagnosedTraceError {
  headline: string;
  guidance: string | null;
  rawText: string;
  technicalDetails: string | null;
}

function extractRawErrorText(trace: TracePanelRecord): string {
  const fromRaw = trace.rawContent?.trim();
  if (fromRaw) return fromRaw;
  const details = trace.details?.trim() ?? "";
  if (details.startsWith("{")) {
    try {
      const parsed = JSON.parse(details) as Record<string, unknown>;
      for (const key of ["content", "message", "error"]) {
        const value = parsed[key];
        if (typeof value === "string" && value.trim()) {
          return value.trim();
        }
      }
    } catch {
      // Fall through to raw details text.
    }
  }
  return details;
}

export function diagnoseTraceError(
  trace: TracePanelRecord,
  isZh: boolean,
): DiagnosedTraceError {
  const rawText = extractRawErrorText(trace);
  const lower = rawText.toLowerCase();
  const isNonRetryable = trace.metadata?.retryable === false;
  const detailsTrimmed = trace.details?.trim() ?? "";
  const technicalDetails = detailsTrimmed || rawText || null;

  if (
    /\b401\b/.test(lower) ||
    lower.includes("unauthorized") ||
    lower.includes("invalidated oauth") ||
    lower.includes("invalid_api_key") ||
    lower.includes("authentication")
  ) {
    return {
      headline: isZh ? "模型服务鉴权失败 (401)" : "Model authentication failed (401)",
      guidance: isZh
        ? "上游 API Key 或 OAuth Token 已失效，请更新后端 .env 凭据配置并重启运行时服务。"
        : "Upstream API key or OAuth token is invalid. Update backend .env credentials and restart the runtime service.",
      rawText,
      technicalDetails,
    };
  }

  if (/\b403\b/.test(lower) || lower.includes("forbidden") || lower.includes("permission denied")) {
    return {
      headline: isZh ? "模型服务访问被拒绝 (403)" : "Model access denied (403)",
      guidance: isZh
        ? "当前凭据无权访问所配置的模型，请检查权限或模型配置。"
        : "Current credentials do not have access to the configured model. Verify permissions or model settings.",
      rawText,
      technicalDetails,
    };
  }

  if (
    /\b429\b/.test(lower) ||
    lower.includes("rate limit") ||
    lower.includes("rate_limit") ||
    lower.includes("too many requests") ||
    lower.includes("insufficient_quota")
  ) {
    return {
      headline: isZh ? "模型请求触发限流或配额不足 (429)" : "Model rate limit or quota exceeded (429)",
      guidance: isZh
        ? "上游模型服务暂时繁忙或配额受限，请稍候片刻后再重试。"
        : "Upstream model service is temporarily rate-limited or out of quota. Wait briefly and try again.",
      rawText,
      technicalDetails,
    };
  }

  if (
    /\b(502|503|504)\b/.test(lower) ||
    lower.includes("timed out") ||
    lower.includes("timeout") ||
    lower.includes("connection refused") ||
    lower.includes("connection error")
  ) {
    return {
      headline: isZh ? "上游服务响应超时或连接中断" : "Upstream service timed out or disconnected",
      guidance: isZh
        ? "可能是网络波动或模型服务临时不可用，可稍后重试本轮分析。"
        : "This may be a transient network or service interruption. You can retry this turn shortly.",
      rawText,
      technicalDetails,
    };
  }

  const firstLine = rawText
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean);
  const compactSummary =
    firstLine && firstLine.length > 220 ? `${firstLine.slice(0, 217)}…` : firstLine;

  return {
    headline: compactSummary || (isZh ? "运行时发生未预期错误" : "An unexpected runtime error occurred"),
    guidance: isNonRetryable
      ? isZh
        ? "该错误无法通过直接重试解决，请先排查后端配置或输入条件。"
        : "This error cannot be resolved by retrying directly. Check backend configuration or inputs first."
      : null,
    rawText,
    technicalDetails:
      technicalDetails && technicalDetails !== compactSummary ? technicalDetails : null,
  };
}

function CategoryIcon({ trace }: { trace: TracePanelRecord }) {
  const lower = `${trace.title} ${trace.toolName ?? ""}`.toLowerCase();
  const iconClass = "h-3.5 w-3.5 shrink-0 text-slate-400";
  if (lower.includes("差异") || lower.includes("deg") || lower.includes("deseq") || lower.includes("rna")) {
    return <Dna className={iconClass} />;
  }
  if (lower.includes("火山") || lower.includes("热图") || lower.includes("图") || lower.includes("plot") || lower.includes("可视化")) {
    return <BarChart2 className={iconClass} />;
  }
  if (lower.includes("单细胞") || lower.includes("scanpy") || lower.includes("cell")) {
    return <Microscope className={iconClass} />;
  }
  if (lower.includes("富集") || lower.includes("pathway") || lower.includes("kegg") || lower.includes("go")) {
    return <FlaskConical className={iconClass} />;
  }
  if (lower.includes("表格") || lower.includes("csv") || lower.includes("tsv") || lower.includes("解析")) {
    return <FileSpreadsheet className={iconClass} />;
  }
  if (lower.includes("矩阵") || lower.includes("count") || lower.includes("模拟")) {
    return <Table2 className={iconClass} />;
  }
  return <Terminal className={iconClass} />;
}

function getDisplayLanguage(trace: TracePanelRecord): string | null {
  if (trace.language) return trace.language.toUpperCase();
  const metaLang = trace.metadata?.language;
  if (typeof metaLang === "string" && metaLang.trim()) return metaLang.toUpperCase();
  if (trace.toolName) {
    if (trace.toolName.includes("python")) return "PYTHON";
    if (trace.toolName.includes("r")) return "R";
    if (trace.toolName.includes("bash") || trace.toolName.includes("shell")) return "SHELL";
  }
  return null;
}

function useLiveTraceDuration(trace: TracePanelRecord): string {
  const isRunning = trace.status === "in_progress";
  const startMs = trace.startedAt ? Date.parse(trace.startedAt) : Number.NaN;
  const hasValidStart = !Number.isNaN(startMs);

  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!isRunning || !hasValidStart) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isRunning, hasValidStart]);

  if (isRunning && hasValidStart) {
    return formatDurationMs(Math.max(0, nowMs - startMs), { running: true });
  }
  if (typeof trace.durationMs === "number" && Number.isFinite(trace.durationMs) && trace.durationMs >= 0) {
    return formatDurationMs(trace.durationMs);
  }
  return trace.duration;
}

export function DurableStopProofCard({
  proof,
  focused = false,
  setRef,
}: {
  proof: StopProofReceipt;
  focused?: boolean;
  setRef?: (node: HTMLDivElement | null) => void;
}) {
  const { t } = useI18n();
  const shortRunId = proof.runId ? proof.runId.slice(-8) : "";

  return (
    <div
      ref={setRef}
      data-testid="durable-stop-proof-card"
      className={`rounded-xl border border-amber-300/80 bg-amber-50/70 px-3.5 py-2.5 text-[12px] text-amber-950 shadow-2xs ${
        focused ? "ring-2 ring-emerald-500/40" : ""
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 font-medium text-amber-950">
          <ShieldCheck className="h-4 w-4 shrink-0 text-amber-700" />
          <span>{t("durableStopProofTitle")}</span>
          {proof.terminated ? (
            <span className="rounded-full bg-emerald-100/90 px-2 py-0.5 font-mono text-[10.5px] font-medium text-emerald-800">
              {t("durableStopTerminated")}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2 font-mono text-[10.5px] text-amber-800/80">
          <span>{t("durableStopCancelledBy", { source: proof.cancelledBy })}</span>
          {shortRunId ? <span>· #{shortRunId}</span> : null}
        </div>
      </div>
      {proof.namespaceReset ? (
        <div className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-amber-900">
          <RotateCcw className="h-3.5 w-3.5 shrink-0 text-amber-700" />
          <span>{t("durableStopNamespaceReset")}</span>
        </div>
      ) : proof.summary ? (
        <p className="mt-1 text-[11.5px] text-amber-900/90">{proof.summary}</p>
      ) : null}
    </div>
  );
}

function extractLastErrorLine(stderr: string): string {
  const lines = stderr
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const line = lines[i];
    if (!line.startsWith("^") && !line.startsWith("~") && !line.startsWith("File ")) {
      return line.length > 160 ? `${line.slice(0, 157)}…` : line;
    }
  }
  const fallback = lines[lines.length - 1] ?? "";
  return fallback.length > 160 ? `${fallback.slice(0, 157)}…` : fallback;
}

function summarizeStepOutcome(
  trace: TracePanelRecord,
  options: { isZh: boolean; isRecoveredFailure: boolean },
): string[] {
  const { isZh, isRecoveredFailure } = options;

  if (trace.terminalOutcome === "cancelled") {
    return [isZh ? "该步骤随运行一同终止，未完成。" : "This step was stopped with its run and did not complete."];
  }

  if (isRecoveredFailure && trace.stderr?.trim()) {
    const errLine = extractLastErrorLine(trace.stderr);
    return [
      isZh
        ? `首次执行遇到异常（${errLine}），后续步骤已自动修复。`
        : `First attempt encountered an error (${errLine}) and recovered in a later step.`,
    ];
  }

  const rawOut = trace.stdout?.trim() ?? "";
  if (rawOut) {
    const usefulLines: string[] = [];
    for (const rawLine of rawOut.split("\n")) {
      const line = rawLine.trim();
      if (!line) continue;
      // Skip raw HTML / boilerplate / step echo / giant single-line repr dumps
      if (/^(?:<!doctype|<\/?(?:html|head|body|meta|link|script|style|title|h[1-6]|pre|hr|table|tr|td|div|span|a\b))/i.test(line)) {
        continue;
      }
      if (/^step\s*\d+\s*(?:recovery|retry|fix)?\s*[:：\-]/i.test(line)) {
        continue;
      }
      if (/^line\s+\d+\s+repr\s+prefix:/i.test(line)) {
        continue;
      }
      if (line.startsWith("^DATABASE") || line.startsWith("!Database_")) {
        continue;
      }
      const cleaned = line.length > 160 ? `${line.slice(0, 157)}…` : line;
      usefulLines.push(cleaned);
      if (usefulLines.length >= 3) break;
    }
    if (usefulLines.length > 0) {
      return usefulLines;
    }
    return [
      isZh
        ? "已获取返回结果并完成处理（需要核对原始文本时可展开下方执行日志）。"
        : "Completed request and processed output (expand execution logs below for raw text).",
    ];
  }

  const plainDetails =
    !rawOut && trace.details?.trim() && !trace.details.trim().startsWith("{")
      ? trace.details.trim()
      : "";
  if (plainDetails) {
    const detailLines = plainDetails
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .slice(0, 3)
      .map((line) => (line.length > 160 ? `${line.slice(0, 157)}…` : line));
    if (detailLines.length > 0) {
      return detailLines;
    }
  }

  if (trace.artifactNames && trace.artifactNames.length > 0) {
    return [
      isZh
        ? `已生成 ${trace.artifactNames.length} 个文件，可直接点击下方预览。`
        : `Generated ${trace.artifactNames.length} file(s); click below to preview.`,
    ];
  }

  if (trace.status === "in_progress") {
    return [isZh ? "正在执行该步骤…" : "Executing this step…"];
  }

  return [isZh ? "该步骤已执行完成。" : "Step completed."];
}

export function TracePanel({
  trace,
  focused,
  setRef,
  onRetry,
  retryDisabled = false,
  recovered = false,
  superseded = false,
}: {
  trace: TracePanelRecord;
  focused: boolean;
  setRef: (node: HTMLDivElement | null) => void;
  onRetry?: () => void;
  retryDisabled?: boolean;
  recovered?: boolean;
  superseded?: boolean;
}) {
  const { t, locale } = useI18n();
  const isZh = locale === "zh";
  const [copied, setCopied] = useState(false);
  const [showCode, setShowCode] = useState(false);
  const [showLogs, setShowLogs] = useState(false);
  const displayLanguage = getDisplayLanguage(trace);
  const displayDuration = useLiveTraceDuration(trace);
  const showDuration =
    Boolean(displayDuration) &&
    displayDuration !== "—" &&
    (trace.status === "in_progress" || displayDuration !== "0.0s");
  const highlightedCode = useMemo(
    () => (showCode && trace.code ? highlightCode(trace.code, trace.language ?? displayLanguage) : null),
    [showCode, trace.code, trace.language, displayLanguage],
  );
  const isRecoveredFailure = trace.status === "failed" && recovered;
  const isSupersededFailure = trace.status === "failed" && superseded && !isRecoveredFailure;
  const isCancelledStep = trace.terminalOutcome === "cancelled";
  const isNonRetryable = trace.metadata?.retryable === false;
  const hasStderr = Boolean(trace.stderr && trace.stderr.trim().length > 0);
  const hasStdout = Boolean(trace.stdout && trace.stdout.trim().length > 0);
  const hasFallbackDetails =
    !hasStderr && !hasStdout && Boolean(trace.details && trace.details.trim().length > 0);
  const showStderrByDefault =
    hasStderr && trace.status === "failed" && !isRecoveredFailure && !isSupersededFailure;
  const hasExpandableLogs =
    hasStdout || (hasStderr && !showStderrByDefault) || (Boolean(trace.code) && hasFallbackDetails);
  const isStandaloneError =
    trace.status === "failed" &&
    !trace.code &&
    !hasStderr &&
    !hasStdout &&
    (trace.eventType === "error" ||
      Boolean(trace.rawContent?.trim()) ||
      Boolean(trace.details?.trim().startsWith("{")));
  const diagnosedError = useMemo(
    () => (isStandaloneError ? diagnoseTraceError(trace, isZh) : null),
    [isStandaloneError, trace, isZh],
  );
  const outcomeLines = useMemo(
    () =>
      !diagnosedError && (
        trace.terminalOutcome === "cancelled" ||
        Boolean(trace.code) || hasStdout || hasStderr || Boolean(trace.artifactNames?.length)
      )
        ? summarizeStepOutcome(trace, { isZh, isRecoveredFailure })
        : [],
    [diagnosedError, trace, hasStdout, hasStderr, isZh, isRecoveredFailure],
  );
  const displayTitle =
    diagnosedError && (trace.title === "执行出错" || trace.title === "error")
      ? diagnosedError.headline
      : trace.title;
  const showRetryBanner =
    trace.status === "failed" && !recovered && !isSupersededFailure && !isNonRetryable && Boolean(onRetry);

  if (trace.stopProof) {
    return <DurableStopProofCard proof={trace.stopProof} focused={focused} setRef={setRef} />;
  }

  const handleCopyCode = async (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!trace.code) return;
    try {
      await navigator.clipboard.writeText(trace.code);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore clipboard error
    }
  };

  const renderStderrBlock = () =>
    hasStderr ? (
      <div
        data-testid="trace-stderr-block"
        className="overflow-hidden rounded-md border border-rose-200/90 bg-rose-50/40 shadow-xs"
      >
        <div className="flex items-center justify-between border-b border-rose-200/80 bg-rose-100/70 px-3 py-1 text-[11px] font-medium text-rose-800">
          <div className="flex items-center gap-1.5">
            <AlertCircle className="h-3.5 w-3.5 text-rose-600" />
            <span>{t("stderrSection")}</span>
          </div>
          <span className="rounded bg-rose-200/80 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-rose-800">
            STDERR
          </span>
        </div>
        <pre className="max-h-60 overflow-auto bg-rose-50/50 p-3 font-mono text-[11px] leading-5 whitespace-pre-wrap text-rose-900">
          {trace.stderr}
        </pre>
      </div>
    ) : null;

  const renderStdoutBlock = () =>
    hasStdout || hasFallbackDetails ? (
      <div
        data-testid="trace-stdout-block"
        className="overflow-hidden rounded-md border border-slate-200 bg-slate-50 shadow-xs"
      >
        <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-100/80 px-3 py-1 text-[11px] text-slate-600 font-medium">
          <div className="flex items-center gap-1.5">
            <Terminal className="h-3.5 w-3.5 text-slate-500" />
            <span>{hasStdout && hasStderr ? t("stdoutSection") : t("consoleOutput")}</span>
          </div>
          {!hasStderr && trace.status === "failed" && !isRecoveredFailure ? (
            <span className="rounded bg-rose-100 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-rose-700">
              ERROR
            </span>
          ) : (
            <span className="font-mono text-[10px] text-slate-400">
              {hasStdout ? "STDOUT" : "LOGS"}
            </span>
          )}
        </div>
        <pre
          className={`max-h-60 overflow-auto p-3 font-mono text-[11px] leading-5 whitespace-pre-wrap ${
            !hasStderr && trace.status === "failed" && !isRecoveredFailure
              ? "bg-rose-50/50 text-rose-900"
              : "text-slate-700"
          }`}
        >
          {hasStdout ? trace.stdout : trace.details}
        </pre>
      </div>
    ) : null;

  const artifactCount = trace.artifactNames?.length ?? 0;
  const isHighlightedStep =
    isCancelledStep ||
    trace.status === "in_progress" ||
    (trace.status === "failed" && !isRecoveredFailure && !isSupersededFailure) ||
    focused;

  return (
    <AccordionItem
      ref={setRef}
      value={trace.id}
      data-step-id={trace.stepId ?? trace.id}
      data-trace-id={trace.id}
      data-focused={focused ? "true" : "false"}
      data-recovered={isRecoveredFailure ? "true" : "false"}
      data-superseded={isSupersededFailure ? "true" : "false"}
      data-terminal-outcome={trace.terminalOutcome}
      data-highlighted={isHighlightedStep ? "true" : "false"}
      className={`${
        isHighlightedStep
          ? `rounded-lg border border-[#E6E4DD] border-l-2 mb-1.5 shadow-2xs ${
              isCancelledStep
                ? "border-l-amber-400 bg-amber-50/40 text-amber-800"
                : `${statusTone[trace.status]} bg-white`
            }`
          : `rounded-lg border border-transparent mb-0.5 ${
              isSupersededFailure
                ? "bg-transparent text-slate-500"
                : isRecoveredFailure
                  ? "bg-transparent text-amber-700"
                  : "bg-transparent text-slate-700"
            }`
      } transition-colors ${
        isHighlightedStep ? "hover:border-[#D6D3CB]" : "hover:bg-[#FAF9F6]"
      } ${focused ? "ring-2 ring-emerald-500/50 bg-emerald-50/15" : ""}`}
    >
      <AccordionTrigger className="hover:no-underline py-1.5 px-2.5 hover:bg-[#FAF9F6]/80 rounded-lg transition-colors">
        <div className="flex min-w-0 flex-1 items-center gap-2 text-left">
          <StatusIcon
            status={trace.status}
            recovered={isRecoveredFailure}
            superseded={isSupersededFailure}
            cancelled={isCancelledStep}
          />
          {!diagnosedError ? <CategoryIcon trace={trace} /> : null}
          <span
            className={`truncate font-medium text-[13px] ${
              isSupersededFailure ? "text-slate-500" : "text-slate-800"
            }`}
          >
            {displayTitle}
          </span>
          {isCancelledStep ? (
            <span className="shrink-0 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10.5px] font-medium text-amber-800">
              {isZh ? "随运行终止" : "Stopped with run"}
            </span>
          ) : null}
          {isSupersededFailure ? (
            <span
              data-testid="trace-superseded-badge"
              className="rounded-full border border-[#E6E4DD] bg-white px-2 py-0.5 text-[10.5px] font-medium text-slate-500 shrink-0"
            >
              {isZh ? "上次失败" : "Earlier error"}
            </span>
          ) : isRecoveredFailure ? (
            <span
              data-testid="trace-recovered-badge"
              className="rounded-full border border-amber-200/90 bg-amber-50 px-2 py-0.5 text-[10.5px] font-medium text-amber-800 shrink-0"
            >
              {isZh ? "已自动恢复" : "Recovered"}
            </span>
          ) : null}
          {artifactCount > 0 ? (
            <span className="hidden sm:inline-flex items-center gap-1 rounded-full border border-emerald-200/80 bg-emerald-50/70 px-2 py-0.5 text-[10.5px] font-medium text-emerald-800 shrink-0">
              <Paperclip className="h-2.5 w-2.5" />
              <span>{isZh ? `产出 ${artifactCount} 文件` : `${artifactCount} file(s)`}</span>
            </span>
          ) : null}
        </div>
        {showDuration ? (
          <span
            data-testid="trace-duration"
            className="ml-2 mr-1 font-mono text-[11px] text-slate-500 shrink-0"
          >
            {displayDuration}
          </span>
        ) : null}
      </AccordionTrigger>
      <AccordionContent className="px-3 pb-3 pt-1">
        {diagnosedError ? (
          <div
            data-testid="trace-error-summary"
            className={`rounded-lg border px-3 py-2.5 text-[12.5px] ${
              isSupersededFailure
                ? "border-[#E6E4DD] bg-[#FAF9F6] text-slate-600"
                : "border-rose-200/80 bg-rose-50/45 text-rose-950"
            }`}
          >
            <p className={`font-medium leading-5 ${isSupersededFailure ? "text-slate-700" : "text-rose-900"}`}>
              {diagnosedError.headline}
            </p>
            {diagnosedError.guidance ? (
              <p className="mt-1 text-[12px] leading-5 text-slate-600">
                {diagnosedError.guidance}
              </p>
            ) : null}
            {diagnosedError.technicalDetails ? (
              <details
                data-testid="trace-error-technical-details"
                className="mt-2 group"
              >
                <summary className="cursor-pointer select-none text-[11.5px] font-medium text-slate-500 hover:text-slate-800">
                  {isZh ? "查看技术详情" : "View technical details"}
                </summary>
                <pre className="mt-1.5 max-h-56 overflow-auto rounded-md bg-slate-100 p-2.5 font-mono text-[11px] leading-5 whitespace-pre-wrap text-slate-700">
                  {diagnosedError.technicalDetails}
                </pre>
              </details>
            ) : null}
          </div>
        ) : trace.terminalOutcome === "cancelled" || trace.code || hasStderr || hasStdout || artifactCount > 0 ? (
          <div className="space-y-2.5">
            {/* Concise Outcome Summary (Researcher-first) */}
            {outcomeLines.length > 0 ? (
              <div
                data-testid="trace-step-outcome"
                className={`rounded-lg border px-3 py-2 text-[12.5px] leading-relaxed ${
                  isRecoveredFailure
                    ? "border-amber-200/80 bg-amber-50/40 text-amber-950"
                    : "border-[#EAE8E1] bg-[#FAF9F6]/80 text-slate-700"
                }`}
              >
                {outcomeLines.map((line, index) => (
                  <p key={index} className={index > 0 ? "mt-1 text-[12px] text-slate-600" : ""}>
                    {line}
                  </p>
                ))}
              </div>
            ) : null}

            {/* Artifact Pills */}
            {trace.artifactNames && trace.artifactNames.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-emerald-100 bg-emerald-50/40 px-3 py-2 text-[12px]">
                <span className="font-medium text-slate-600">{t("generatedArtifacts")}</span>
                {trace.artifactNames.map((name) => (
                  <ArtifactFilePill key={name} filename={name} />
                ))}
              </div>
            ) : null}

            {/* Unrecovered failures keep STDERR visible immediately for troubleshooting */}
            {showStderrByDefault ? renderStderrBlock() : null}

            {/* On-demand Technical Details Toggles (Code & Logs collapsed by default) */}
            {trace.code || hasExpandableLogs ? (
              <div className="flex flex-wrap items-center gap-2 pt-0.5">
                {trace.code ? (
                  <button
                    type="button"
                    data-testid="trace-code-toggle"
                    aria-expanded={showCode}
                    onClick={() => setShowCode((open) => !open)}
                    className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11.5px] font-medium transition cursor-pointer ${
                      showCode
                        ? "border-emerald-300 bg-emerald-50/70 text-emerald-900"
                        : "border-[#E6E4DD] bg-[#FAF9F6] text-slate-600 hover:bg-[#F1EFE9] hover:text-slate-900"
                    }`}
                  >
                    {showCode ? (
                      <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                    )}
                    <Code2 className="h-3.5 w-3.5 text-slate-500" />
                    <span>{showCode ? (isZh ? "收起代码" : "Hide code") : (isZh ? "查看代码" : "View code")}</span>
                    {displayLanguage || trace.codeLineCount ? (
                      <span className="font-mono text-[10.5px] text-slate-400">
                        {[
                          displayLanguage,
                          trace.codeLineCount ? t("codeLines", { count: trace.codeLineCount }) : null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    ) : null}
                  </button>
                ) : null}

                {hasExpandableLogs ? (
                  <button
                    type="button"
                    data-testid="trace-logs-toggle"
                    aria-expanded={showLogs}
                    onClick={() => setShowLogs((open) => !open)}
                    className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-[11.5px] font-medium transition cursor-pointer ${
                      showLogs
                        ? "border-slate-300 bg-slate-100 text-slate-900"
                        : "border-[#E6E4DD] bg-[#FAF9F6] text-slate-600 hover:bg-[#F1EFE9] hover:text-slate-900"
                    }`}
                  >
                    {showLogs ? (
                      <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                    )}
                    <Terminal className="h-3.5 w-3.5 text-slate-500" />
                    <span>
                      {showLogs
                        ? isZh
                          ? "收起执行日志"
                          : "Hide logs"
                        : hasStderr && !showStderrByDefault
                          ? isZh
                            ? "查看详细日志（含异常）"
                            : "View logs & stderr"
                          : isZh
                            ? "查看执行日志"
                            : "View logs"}
                    </span>
                  </button>
                ) : null}
              </div>
            ) : null}

            {/* Collapsible Executed Code Box (Opt-in) */}
            {showCode && trace.code ? (
              <div
                data-testid="trace-code-block"
                className="overflow-hidden rounded-lg border border-[#E6E4DD] bg-white text-slate-800 shadow-2xs"
              >
                <div className="flex items-center justify-between border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-1.5 text-[11px]">
                  <div className="flex items-center gap-2 font-mono text-slate-600">
                    <Code2 className="h-3.5 w-3.5 text-emerald-700" />
                    <span className="font-semibold uppercase tracking-wider text-slate-700">
                      {displayLanguage ?? "CODE"}
                    </span>
                    {trace.codeLineCount ? (
                      <span className="text-slate-500">
                        · {t("codeLines", { count: trace.codeLineCount })}
                      </span>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={handleCopyCode}
                    className="flex items-center gap-1 rounded px-1.5 py-0.5 font-sans text-[11px] text-slate-500 hover:bg-stone-200/70 hover:text-slate-800 transition-colors cursor-pointer"
                    title={t("copyCode")}
                  >
                    {copied ? (
                      <>
                        <Check className="h-3 w-3 text-emerald-600" />
                        <span className="text-emerald-700">{t("codeCopied")}</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        <span>{t("copyCode")}</span>
                      </>
                    )}
                  </button>
                </div>
                <div className="max-h-80 overflow-auto bg-white py-2 font-mono text-[12px] leading-5">
                  <table className="w-full border-collapse">
                    <tbody>
                      {(highlightedCode?.lines ?? []).map((lineHtml, idx) => (
                        <tr key={idx} className="hover:bg-[#FAF9F6]/80">
                          <td
                            data-testid="trace-code-line-number"
                            className="w-10 select-none border-r border-[#EFECE5] bg-[#FAF9F6]/70 px-2.5 text-right align-top text-[11px] text-slate-400 tabular-nums"
                          >
                            {idx + 1}
                          </td>
                          <td className="px-3 align-top whitespace-pre text-slate-800">
                            <code
                              className="hljs !bg-transparent !p-0"
                              dangerouslySetInnerHTML={{ __html: lineHtml || " " }}
                            />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}

            {/* Collapsible Raw Output / Logs (Opt-in; stderr shown first if present) */}
            {showLogs ? (
              <div className="space-y-2">
                {!showStderrByDefault ? renderStderrBlock() : null}
                {renderStdoutBlock()}
              </div>
            ) : null}
          </div>
        ) : (
          <pre className="overflow-auto rounded-md bg-slate-100 p-3 font-mono text-[12px] leading-5 text-slate-700">
            {trace.details}
          </pre>
        )}
        {showRetryBanner ? (
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-200/80 bg-rose-50/70 px-3 py-2 text-[12px] text-rose-900">
            <span className="text-[11.5px]">
              {isZh
                ? "执行失败 · 保留历史产物不变，可线性重试本轮分析"
                : "Execution failed · Retry this turn linearly without mutating prior artifacts"}
            </span>
            <button
              type="button"
              data-testid="trace-retry-button"
              disabled={retryDisabled}
              onClick={onRetry}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-rose-300/90 bg-white px-2.5 py-1 text-[11.5px] font-medium text-rose-800 shadow-2xs transition hover:bg-rose-100/60 disabled:cursor-not-allowed disabled:opacity-45 cursor-pointer"
            >
              <RotateCcw className="h-3 w-3" />
              <span>{isZh ? "重新运行" : "Retry"}</span>
            </button>
          </div>
        ) : null}
      </AccordionContent>
    </AccordionItem>
  );
}
