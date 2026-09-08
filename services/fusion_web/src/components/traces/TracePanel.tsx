import { useState } from "react";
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
} from "lucide-react";
import type { TaskStatus } from "../../store/useBiomniStore";
import { ArtifactFilePill } from "../markdown/MarkdownRenderer";
import { useI18n } from "../../i18n";

export const statusTone: Record<TaskStatus, string> = {
  pending: "border-slate-300 text-slate-700",
  in_progress: "border-blue-600 text-blue-700",
  completed: "border-emerald-600 text-emerald-700",
  failed: "border-rose-600 text-rose-700",
};

export interface TracePanelRecord {
  id: string;
  title: string;
  status: TaskStatus;
  duration: string;
  details: string;
  stepId?: string;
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
}

function StatusIcon({ status }: { status: TaskStatus }) {
  if (status === "completed") {
    return <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />;
  }
  if (status === "in_progress") {
    return <Loader2 className="h-4 w-4 animate-spin text-blue-600 shrink-0" />;
  }
  if (status === "failed") {
    return <AlertCircle className="h-4 w-4 text-rose-600 shrink-0" />;
  }
  return <Circle className="h-4 w-4 text-slate-400 shrink-0" />;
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

export function TracePanel({
  trace,
  focused,
  setRef,
}: {
  trace: TracePanelRecord;
  focused: boolean;
  setRef: (node: HTMLDivElement | null) => void;
}) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const displayLanguage = getDisplayLanguage(trace);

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

  return (
    <AccordionItem
      ref={setRef}
      value={trace.id}
      data-step-id={trace.stepId}
      className={`${statusTone[trace.status]} border-l-2 bg-white/80 rounded-r-md border border-slate-200/80 mb-2 shadow-2xs ${
        focused ? "ring-2 ring-blue-500/50" : ""
      }`}
    >
      <AccordionTrigger className="hover:no-underline py-2.5 px-3 hover:bg-slate-50/80 transition-colors">
        <div className="flex min-w-0 flex-1 items-center gap-2.5 text-left">
          <StatusIcon status={trace.status} />
          <span className="truncate font-medium text-[13px] text-slate-800">
            {trace.title}
          </span>
          {displayLanguage ? (
            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600 uppercase border border-slate-200/80 shrink-0">
              {displayLanguage}
            </span>
          ) : null}
          {trace.codeLineCount && trace.codeLineCount > 0 ? (
            <span className="hidden sm:inline-block rounded bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 border border-slate-200/60 shrink-0">
              {t("codeLines", { count: trace.codeLineCount })}
            </span>
          ) : null}
        </div>
        <span className="ml-2 mr-1 font-mono text-[11px] text-slate-400 shrink-0">
          {trace.duration}
        </span>
      </AccordionTrigger>
      <AccordionContent className="px-3 pb-3 pt-1">
        {trace.code ? (
          <div className="space-y-2.5">
            {/* Executed Code Box */}
            <div className="overflow-hidden rounded-md border border-slate-800 bg-slate-950 text-slate-100 shadow-sm">
              <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-3 py-1.5 text-[11px]">
                <div className="flex items-center gap-2 font-mono text-slate-400">
                  <Code2 className="h-3.5 w-3.5 text-blue-400" />
                  <span className="font-semibold uppercase tracking-wider text-slate-300">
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
                  className="flex items-center gap-1 rounded px-1.5 py-0.5 font-sans text-[11px] text-slate-400 hover:bg-slate-800 hover:text-slate-200 transition-colors cursor-pointer"
                  title={t("copyCode")}
                >
                  {copied ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-400" />
                      <span className="text-emerald-400">{t("codeCopied")}</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      <span>{t("copyCode")}</span>
                    </>
                  )}
                </button>
              </div>
              <pre className="max-h-80 overflow-auto p-3 font-mono text-[12px] leading-5 text-slate-200 selection:bg-blue-700 selection:text-white">
                <code>{trace.code}</code>
              </pre>
            </div>

            {/* Output / Logs */}
            {(trace.stdout || trace.stderr || trace.details) ? (
              <div className="overflow-hidden rounded-md border border-slate-200 bg-slate-50 shadow-xs">
                <div className="flex items-center justify-between border-b border-slate-200/80 bg-slate-100/80 px-3 py-1 text-[11px] text-slate-600 font-medium">
                  <div className="flex items-center gap-1.5">
                    <Terminal className="h-3.5 w-3.5 text-slate-500" />
                    <span>{t("consoleOutput")}</span>
                  </div>
                  {trace.status === "failed" ? (
                    <span className="rounded bg-rose-100 px-1.5 py-0.2 font-mono text-[10px] font-semibold text-rose-700">
                      ERROR
                    </span>
                  ) : (
                    <span className="font-mono text-[10px] text-slate-400">
                      LOGS
                    </span>
                  )}
                </div>
                <pre
                  className={`max-h-60 overflow-auto p-3 font-mono text-[11px] leading-5 whitespace-pre-wrap ${
                    trace.status === "failed" ? "bg-rose-50/50 text-rose-900" : "text-slate-700"
                  }`}
                >
                  {trace.stdout || trace.stderr || trace.details}
                </pre>
              </div>
            ) : null}

            {/* Artifact Pills */}
            {trace.artifactNames && trace.artifactNames.length > 0 ? (
              <div className="flex flex-wrap items-center gap-1.5 rounded-md border border-blue-100 bg-blue-50/50 px-3 py-2 text-[12px]">
                <span className="font-medium text-slate-600">{t("generatedArtifacts")}</span>
                {trace.artifactNames.map((name) => (
                  <ArtifactFilePill key={name} filename={name} />
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <pre className="overflow-auto rounded-md bg-slate-100 p-3 font-mono text-[12px] leading-5 text-slate-700">
            {trace.details}
          </pre>
        )}
      </AccordionContent>
    </AccordionItem>
  );
}
