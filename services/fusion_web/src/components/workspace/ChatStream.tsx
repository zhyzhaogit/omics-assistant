import { useEffect, useMemo, useRef, useState } from "react";
import { Accordion } from "../ui/accordion";
import { OnboardingGuide } from "../onboarding/OnboardingGuide";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import { TracePanel, type TracePanelRecord } from "../traces/TracePanel";
import { useBiomniStore } from "../../store/useBiomniStore";
import { type I18nKey, useI18n } from "../../i18n";

type ChatMessageView = {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt?: string;
  isPending?: boolean;
  pendingLabel?: string;
};

export type TimelineItem =
  | { kind: "message"; id: string; message: ChatMessageView; createdAt?: string }
  | { kind: "trace"; id: string; trace: TracePanelRecord; createdAt?: string };

type ConversationTurn = {
  id: string;
  user: ChatMessageView | null;
  assistants: ChatMessageView[];
  traces: TracePanelRecord[];
  timelineItems: TimelineItem[];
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

function compactToolInvocationTraces(traces: TracePanelRecord[], t: (key: I18nKey) => string): TracePanelRecord[] {
  const compacted: TracePanelRecord[] = [];
  let activeTool: TracePanelRecord | null = null;
  let activeSections: string[] = [];

  const flushActiveTool = () => {
    if (!activeTool) return;
    compacted.push({
      ...activeTool,
      details: activeSections.length > 0 ? activeSections.join("\n\n---\n\n") : activeTool.details,
    });
    activeTool = null;
    activeSections = [];
  };

  for (const trace of sortTracesByTime(traces)) {
    if (trace.eventType === "tool_call_started") {
      flushActiveTool();
      activeTool = { ...trace };
      activeSections = [];
      appendSection(activeSections, t("inputSection"), trace.rawContent ?? trace.details);
      continue;
    }

    if (activeTool && trace.runId === activeTool.runId) {
      if (trace.eventType === "execution_stdout") appendSection(activeSections, t("stdoutSection"), trace.rawContent);
      else if (trace.eventType === "execution_stderr") appendSection(activeSections, t("stderrSection"), trace.rawContent);
      else if (trace.eventType === "tool_call_log") appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      else if (trace.eventType === "tool_call_delta") appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);
      else if (trace.eventType === "tool_result") appendSection(activeSections, t("outputSection"), trace.rawContent ?? trace.details);
      else if (trace.eventType === "execution_completed") appendSection(activeSections, t("executorSection"), trace.details);
      else appendSection(activeSections, trace.title, trace.rawContent ?? trace.details);

      if (trace.status === "failed") activeTool = { ...activeTool, status: "failed" };
      if (trace.eventType === "tool_result" || trace.eventType === "execution_completed") {
        activeTool = { ...activeTool, status: trace.status === "failed" ? "failed" : "completed" };
      }
      continue;
    }

    flushActiveTool();
    compacted.push(trace);
  }

  flushActiveTool();
  return compacted;
}

function buildConversationTurns(messages: ChatMessageView[], traces: TracePanelRecord[], translateTraceLabel: (key: I18nKey) => string): ConversationTurn[] {
  const turns: ConversationTurn[] = [];
  let currentTurn: ConversationTurn | null = null;

  for (const message of messages) {
    if (message.role === "user") {
      currentTurn = {
        id: `turn-${message.id}`,
        user: message,
        assistants: [],
        traces: [],
        timelineItems: [],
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
        timelineItems: [],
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
    translateTraceLabel,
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
    const items: TimelineItem[] = [
      ...turn.assistants.map((msg) => ({
        kind: "message" as const,
        id: `msg-${msg.id}`,
        message: msg,
        createdAt: msg.createdAt,
      })),
      ...turn.traces.map((tr) => ({
        kind: "trace" as const,
        id: tr.id,
        trace: tr,
        createdAt: tr.createdAt,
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

    turn.timelineItems = items;
  });

  return turns;
}

function formatTraceClipboard(traces: TracePanelRecord[], translateTraceLabel: (key: I18nKey) => string): string {
  return compactToolInvocationTraces(traces.filter((trace) => trace.visibleInTimeline !== false), translateTraceLabel)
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
  const messages = useBiomniStore((state) => state.messages);
  const traces = useBiomniStore((state) => state.traces);
  const focusedStepId = useBiomniStore((state) => state.focusedStepId);
  const traceRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const turns = useMemo(() => buildConversationTurns(messages, traces, t), [messages, traces, t]);
  const [expandedTraceIds, setExpandedTraceIds] = useState<string[]>([]);
  const visibleTraceCount = turns.reduce((count, turn) => count + turn.traces.length, 0);
  const traceIds = turns.flatMap((turn) => turn.traces.map((trace) => trace.id));

  const copyTraces = () => {
    void navigator.clipboard.writeText(formatTraceClipboard(traces, t));
  };

  useEffect(() => {
    if (!focusedStepId) return;
    const target = turns.flatMap((turn) => turn.traces).find((trace) => trace.stepId === focusedStepId);
    if (!target) return;
    setExpandedTraceIds((prev) => (prev.includes(target.id) ? prev : [...prev, target.id]));
    traceRefs.current[target.id]?.scrollIntoView({
      block: "center",
      behavior: "smooth",
    });
  }, [focusedStepId, turns]);

  return (
    <ScrollArea className="flex-1 px-5 py-4">
      <div className="w-full space-y-4">
        {visibleTraceCount > 0 ? (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-[13px] text-slate-600">
            <div className="flex items-center gap-1.5 font-medium text-slate-700">
              <span>{t("conversationTracesAria")}</span>
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500">
                {visibleTraceCount}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                aria-label={t("copyTraces")}
                className="font-medium text-slate-600 hover:text-slate-950 transition-colors"
                onClick={copyTraces}
              >
                {t("copyTraces")}
              </button>
              <span className="text-slate-300">/</span>
              <button
                type="button"
                aria-label={t("expandAll")}
                className="font-medium text-slate-600 hover:text-slate-950 transition-colors"
                onClick={() => setExpandedTraceIds(traceIds)}
              >
                {t("expandAll")}
              </button>
              <span className="text-slate-300">/</span>
              <button
                type="button"
                aria-label={t("collapseAll")}
                className="font-medium text-slate-600 hover:text-slate-950 transition-colors"
                onClick={() => setExpandedTraceIds([])}
              >
                {t("collapseAll")}
              </button>
              <span className="font-mono text-[11px] text-slate-400">({t("defaultCollapsed")})</span>
            </div>
          </div>
        ) : null}
        {turns.length === 0 ? <OnboardingGuide /> : null}
        <Accordion type="multiple" value={expandedTraceIds} onValueChange={setExpandedTraceIds} className="space-y-4">
          {turns.map((turn) => (
            <section key={turn.id} className="space-y-3">
              {turn.user ? (
                <article className="rounded-md bg-slate-100 px-3 py-2">
                  <div className="mb-1 font-mono text-[11px] uppercase tracking-wide text-slate-400">
                    {t("user")}
                  </div>
                  <p className="text-[14px] leading-6 text-slate-900">
                    {turn.user.content}
                  </p>
                </article>
              ) : null}

              {/* Interleaved Timeline: Conversation + Collapsible Trace + Conversation */}
              <div className="space-y-3">
                {turn.timelineItems.map((item) => {
                  if (item.kind === "trace") {
                    return (
                      <div key={item.id} className="my-2 pl-1">
                        <TracePanel
                          trace={item.trace}
                          focused={focusedStepId === item.trace.stepId}
                          setRef={(node) => {
                            traceRefs.current[item.trace.id] = node;
                          }}
                        />
                      </div>
                    );
                  }

                  return (
                    <article key={item.id} className="px-1 py-1">
                      <div className="mb-1 font-mono text-[11px] uppercase tracking-wide text-slate-400">
                        {t("assistant")}
                      </div>
                      {item.message.isPending && !item.message.content ? (
                        <div
                          className="flex items-center gap-2 text-[14px] leading-6 text-slate-500"
                          aria-label={t("generatingResponse")}
                        >
                          <span className="h-2 w-2 rounded-full bg-slate-500 animate-pulse" />
                          <span>{t("generatingResponse")}</span>
                        </div>
                      ) : (
                        <MarkdownRenderer
                          content={item.message.content}
                          density="chat"
                        />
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
  );
}
