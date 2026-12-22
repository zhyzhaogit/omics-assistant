import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  Loader2,
  Maximize2,
  Minimize2,
  Paperclip,
  ShieldCheck,
  Terminal,
  Wrench,
} from 'lucide-react';
import type { StopProofReceipt, TaskStatus } from '../../domain/agentEvents';
import { computeDurationMs, formatDurationMs } from '../../store/reducers/traceReducer';
import type { PlanStep } from '../../store/useOmicsStore';
import { cn } from '../../lib/utils';
import { useI18n } from '../../i18n';

export interface TraceAccordionRecord {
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
  terminalOutcome?: 'cancelled';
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

const TOOL_LANGUAGE_LABELS: Record<string, string> = {
  execute_python: 'Python',
  legacy_execute: 'Python',
  execute_r: 'R',
  execute_bash: 'Bash',
};

function parsedTime(value: string | undefined): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function sortTracesByTime(traces: TraceAccordionRecord[]): TraceAccordionRecord[] {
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

function appendUniqueStream(chunks: string[], incoming: string | null | undefined) {
  if (!incoming) return;
  const existing = chunks.join('');
  if (existing === incoming || (existing.length > 0 && existing.includes(incoming))) {
    return;
  }
  chunks.push(incoming);
}

function extractStreamMeta(trace: TraceAccordionRecord, key: 'stdout' | 'stderr'): string | null {
  const direct = trace[key];
  if (typeof direct === 'string' && direct.length > 0) return direct;
  const metaVal = trace.metadata?.[key];
  if (typeof metaVal === 'string' && metaVal.length > 0) return metaVal;
  return null;
}

function appendSection(sections: string[], label: string, value: string | null | undefined) {
  if (!value || !value.trim()) return;
  sections.push(`${label}\n${value.trim()}`);
}

export function extractCodeFromTrace(raw: string | null | undefined): string | null {
  if (!raw || !raw.trim()) return null;
  const trimmed = raw.trim();
  const xmlMatch = trimmed.match(/<execute>([\s\S]*?)<\/execute>/);
  if (xmlMatch?.[1]) return xmlMatch[1].trim();
  if (trimmed.startsWith('{') && trimmed.endsWith('}')) {
    try {
      const parsed = JSON.parse(trimmed) as Record<string, unknown>;
      for (const key of ['code', 'script', 'command', 'content']) {
        const val = parsed[key];
        if (typeof val === 'string' && val.trim()) return val.trim();
      }
    } catch {
      // fall through to raw string
    }
  }
  return trimmed;
}

export function extractArtifactFilenamesFromText(text: string | null | undefined): string[] {
  if (!text) return [];
  const regex = /(?:[\w\-./]+\/)?([\w\-.]+\.(?:png|jpe?g|svg|csv|tsv|parquet|xlsx?|pdf|h5ad|rds|rda|html|ipynb))\b/gi;
  const matches = new Set<string>();
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    const filename = match[1];
    if (!/\.(?:py|ts|js|json)$/i.test(filename)) {
      matches.add(filename);
    }
  }
  return Array.from(matches);
}

function extractLeadingCommentTitle(code: string): string | null {
  const lines = code.split('\n');
  for (let i = 0; i < Math.min(lines.length, 20); i += 1) {
    const line = lines[i].trim();
    if (!line || line.startsWith('#!') || line.includes('coding:') || line.includes('coding=')) continue;
    if (line.startsWith('#')) {
      const cleaned = line.replace(/^[#\s\-_:=]+/, '').trim();
      if (cleaned.length >= 3 && !cleaned.toLowerCase().startsWith('todo')) return cleaned;
    }
    if (line.startsWith('//')) {
      const cleaned = line.replace(/^\/\/\s*/, '').trim();
      if (cleaned.length >= 3) return cleaned;
    }
    if (line.startsWith('"""') || line.startsWith("'''")) {
      const cleaned = line.replace(/^['"]{3}\s*/, '').replace(/['"]{3}$/, '').trim();
      if (cleaned.length >= 3) return cleaned;
    }
    if (!line.startsWith('import ') && !line.startsWith('from ') && !line.startsWith('library(')) {
      break;
    }
  }
  return null;
}

function extractLeadingPrintIntent(code: string): string | null {
  const lines = code.split('\n');
  for (let i = 0; i < Math.min(lines.length, 15); i += 1) {
    const line = lines[i].trim();
    if (!line) continue;
    const match = line.match(/^(?:print|cat)\(\s*["']([^"'\n]{8,140})["']\s*\)/);
    if (!match?.[1]) continue;
    const cleaned = match[1]
      .replace(/^step\s*\d+\s*(?:recovery|retry|fix)?\s*[:：\-]\s*/i, '')
      .replace(/\\n$/g, '')
      .trim();
    if (cleaned.length >= 6 && !/^(ok|done|hello|test|true|false|\d+)$/i.test(cleaned)) {
      return cleaned;
    }
  }
  return null;
}

function deriveTraceTitle(
  trace: TraceAccordionRecord,
  planSteps: PlanStep[] | undefined,
  codeOverride: string | null,
): string {
  const stepId = trace.stepId || (typeof trace.metadata?.step_id === 'string' ? trace.metadata.step_id : undefined);
  if (stepId && planSteps && planSteps.length > 0) {
    const matched = planSteps.find((s) => s.id === stepId);
    const desc = matched?.description?.trim();
    if (desc) return desc;
  }

  const code = codeOverride ?? extractCodeFromTrace(trace.rawContent ?? trace.details);
  if (code) {
    const comment = extractLeadingCommentTitle(code);
    if (comment) return comment;
    const printed = extractLeadingPrintIntent(code);
    if (printed) return printed;
  }

  if (trace.title && trace.title.trim()) return trace.title.trim();

  const lang = (trace.metadata?.language as string) || (trace.toolName ? TOOL_LANGUAGE_LABELS[trace.toolName] : '');
  if (lang) return `${lang} execution`;
  if (trace.toolName) return trace.toolName;
  return 'Trace step';
}

function traceMetaKey(
  trace: TraceAccordionRecord,
  key: 'tool_call_id' | 'call_id' | 'action_id' | 'execution_id',
): string | undefined {
  const value = trace.metadata?.[key];
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

function getToolCallId(trace: TraceAccordionRecord): string | undefined {
  return trace.toolCallId ?? traceMetaKey(trace, 'tool_call_id') ?? traceMetaKey(trace, 'call_id');
}

function getActionId(trace: TraceAccordionRecord): string | undefined {
  return trace.actionId ?? traceMetaKey(trace, 'action_id') ?? traceMetaKey(trace, 'execution_id');
}

function scopedKey(runId: string | undefined, id: string): string {
  return `${runId ?? '_'}|${id}`;
}

interface OpenInvocation {
  trace: TraceAccordionRecord;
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

export function compactTraceInvocations(
  traces: TraceAccordionRecord[],
  planSteps: PlanStep[] | undefined,
  labels: {
    inputSection: string;
    stdoutSection: string;
    stderrSection: string;
    outputSection: string;
    executorSection: string;
  },
): TraceAccordionRecord[] {
  const orderedSlots: Array<
    | { kind: 'invocation'; inv: OpenInvocation }
    | { kind: 'standalone'; trace: TraceAccordionRecord }
  > = [];
  const openInvocations: OpenInvocation[] = [];
  const byToolCallId = new Map<string, OpenInvocation>();
  const byActionId = new Map<string, OpenInvocation>();
  const byStepId = new Map<string, OpenInvocation>();
  const lastInvocationByRun = new Map<string, OpenInvocation>();

  const registerAliases = (inv: OpenInvocation, trace: TraceAccordionRecord) => {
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

  const createInvocation = (trace: TraceAccordionRecord, isExecutionStarted: boolean): OpenInvocation => {
    const code = extractCodeFromTrace(trace.rawContent ?? trace.details);
    const inv: OpenInvocation = {
      trace: {
        ...trace,
        title: deriveTraceTitle(trace, planSteps, code),
        code,
        language:
          trace.language ??
          (typeof trace.metadata?.language === 'string' ? trace.metadata.language : undefined),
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
    appendSection(inv.sections, labels.inputSection, trace.rawContent ?? trace.details);
    registerAliases(inv, trace);
    openInvocations.push(inv);
    lastInvocationByRun.set(trace.runId ?? '_', inv);
    orderedSlots.push({ kind: 'invocation', inv });
    return inv;
  };

  const closeInvocation = (inv: OpenInvocation) => {
    inv.closed = true;
    const idx = openInvocations.indexOf(inv);
    if (idx >= 0) openInvocations.splice(idx, 1);
    const stepId = inv.trace.stepId;
    if (stepId) {
      const key = scopedKey(inv.trace.runId, stepId);
      if (byStepId.get(key) === inv) byStepId.delete(key);
    }
  };

  const findMatchingInvocation = (
    trace: TraceAccordionRecord,
    allowClosedByExactId: boolean,
  ): OpenInvocation | undefined => {
    const runId = trace.runId;
    const callId = getToolCallId(trace);
    const actionId = getActionId(trace);
    const stepId = trace.stepId;

    if (callId) {
      const matched = byToolCallId.get(scopedKey(runId, callId));
      return matched && (!matched.closed || allowClosedByExactId) ? matched : undefined;
    }
    if (actionId) {
      const matched = byActionId.get(scopedKey(runId, actionId));
      if (matched && (!matched.closed || allowClosedByExactId)) return matched;
      for (let i = openInvocations.length - 1; i >= 0; i -= 1) {
        const candidate = openInvocations[i];
        if (runId && candidate.trace.runId && candidate.trace.runId !== runId) continue;
        if (!getActionId(candidate.trace)) return candidate;
      }
      return undefined;
    }
    if (stepId) {
      const matched = byStepId.get(scopedKey(runId, stepId));
      return matched && !matched.closed ? matched : undefined;
    }
    for (let i = openInvocations.length - 1; i >= 0; i -= 1) {
      const candidate = openInvocations[i];
      if (!runId || !candidate.trace.runId || candidate.trace.runId === runId) {
        return candidate;
      }
    }
    return undefined;
  };

  for (const trace of sortTracesByTime(traces)) {
    if (trace.eventType === 'todo_write') continue;
    if (trace.eventType === 'run_cancelled' || trace.stopProof || trace.terminalOutcome === 'cancelled') {
      orderedSlots.push({ kind: 'standalone', trace });
      continue;
    }

    if (trace.eventType === 'tool_call_started') {
      const trimmedRaw = (trace.rawContent ?? '').trim();
      const callId = getToolCallId(trace);
      const actionId = getActionId(trace);
      if (trimmedRaw === '...' && !callId && !actionId) continue;

      const existing =
        (callId ? byToolCallId.get(scopedKey(trace.runId, callId)) : undefined) ??
        (actionId ? byActionId.get(scopedKey(trace.runId, actionId)) : undefined);
      if (existing && !existing.closed) {
        const code = extractCodeFromTrace(trace.rawContent ?? trace.details);
        if (code && !existing.code) {
          existing.code = code;
          existing.trace.code = code;
          existing.trace.title = deriveTraceTitle(trace, planSteps, code);
        }
        if (trace.metadata?.language) {
          existing.trace.language = String(trace.metadata.language);
        }
        registerAliases(existing, trace);
        appendSection(existing.sections, labels.inputSection, trace.rawContent ?? trace.details);
      } else {
        createInvocation(trace, false);
      }
      continue;
    }

    if (trace.eventType === 'execution_started') {
      const callId = getToolCallId(trace);
      const actionId = getActionId(trace);
      const stepId = trace.stepId;
      let target =
        (callId ? byToolCallId.get(scopedKey(trace.runId, callId)) : undefined) ??
        (actionId ? byActionId.get(scopedKey(trace.runId, actionId)) : undefined);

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
        const code = extractCodeFromTrace(trace.rawContent ?? trace.details);
        if (code && !target.code) {
          target.code = code;
          target.trace.code = code;
          target.trace.title = deriveTraceTitle(trace, planSteps, code);
        }
        if (trace.metadata?.language) target.trace.language = String(trace.metadata.language);
        if (!target.startedAt && (trace.startedAt ?? trace.createdAt)) {
          target.startedAt = trace.startedAt ?? trace.createdAt;
        }
        registerAliases(target, trace);
        appendSection(target.sections, labels.inputSection, trace.rawContent ?? trace.details);
      } else {
        createInvocation(trace, true);
      }
      continue;
    }

    const isContinuation =
      trace.eventType === 'execution_stdout' ||
      trace.eventType === 'execution_stderr' ||
      trace.eventType === 'tool_call_log' ||
      trace.eventType === 'tool_call_delta' ||
      trace.eventType === 'tool_result' ||
      trace.eventType === 'tool_call_completed' ||
      trace.eventType === 'execution_completed' ||
      trace.eventType === 'artifact_created';

    if (isContinuation) {
      const allowClosed =
        trace.eventType === 'execution_stdout' ||
        trace.eventType === 'execution_stderr' ||
        trace.eventType === 'tool_result' ||
        trace.eventType === 'tool_call_completed' ||
        trace.eventType === 'artifact_created';
      const target =
        findMatchingInvocation(trace, allowClosed) ??
        (trace.eventType === 'artifact_created' ? lastInvocationByRun.get(trace.runId ?? '_') : undefined);

      if (target) {
        if (trace.eventType === 'execution_stdout') {
          const out = trace.rawContent ?? trace.stdout;
          appendSection(target.sections, labels.stdoutSection, out);
          if (out) target.stdout.push(out);
        } else if (trace.eventType === 'execution_stderr') {
          const err = trace.rawContent ?? trace.stderr;
          appendSection(target.sections, labels.stderrSection, err);
          if (err) target.stderr.push(err);
        } else if (trace.eventType === 'tool_call_log' || trace.eventType === 'tool_call_delta') {
          appendSection(target.sections, trace.title, trace.rawContent ?? trace.details);
        } else if (trace.eventType === 'tool_result') {
          appendSection(target.sections, labels.outputSection, trace.rawContent ?? trace.details);
          const metaStderr = extractStreamMeta(trace, 'stderr');
          if (metaStderr) appendUniqueStream(target.stderr, metaStderr);
          const metaStdout = extractStreamMeta(trace, 'stdout');
          if (metaStdout) appendUniqueStream(target.stdout, metaStdout);
          const currentStderr = target.stderr.join('');
          if (trace.rawContent && trace.rawContent !== metaStderr && trace.rawContent !== currentStderr) {
            appendUniqueStream(target.stdout, trace.rawContent);
          }
        } else if (trace.eventType === 'execution_completed' || trace.eventType === 'tool_call_completed') {
          appendSection(target.sections, labels.executorSection, trace.details);
          const metaStderr = extractStreamMeta(trace, 'stderr');
          if (metaStderr) appendUniqueStream(target.stderr, metaStderr);
          const metaStdout = extractStreamMeta(trace, 'stdout');
          if (metaStdout) appendUniqueStream(target.stdout, metaStdout);
        } else if (trace.eventType === 'artifact_created') {
          const fn =
            (typeof trace.metadata?.filename === 'string' ? trace.metadata.filename : null) ||
            (typeof trace.metadata?.name === 'string' ? trace.metadata.name : null) ||
            (trace.rawContent && !trace.rawContent.includes('\n') ? trace.rawContent.trim() : null);
          if (fn) target.artifacts.add(fn);
          appendSection(target.sections, trace.title, trace.rawContent ?? trace.details);
        }

        registerAliases(target, trace);
        if (trace.status === 'failed') {
          target.trace = { ...target.trace, status: 'failed' };
        }
        if (
          trace.eventType === 'tool_result' ||
          trace.eventType === 'tool_call_completed' ||
          trace.eventType === 'execution_completed'
        ) {
          const completedAt = trace.completedAt ?? trace.createdAt;
          if (completedAt) target.completedAt = completedAt;
          const nextStatus: TaskStatus =
            target.trace.status === 'failed' || trace.status === 'failed' ? 'failed' : 'completed';
          const spanMs = computeDurationMs(target.startedAt, target.completedAt);
          const metaDurationMs = computeDurationMs(undefined, undefined, trace.metadata);
          const durationMs =
            typeof metaDurationMs === 'number' && metaDurationMs > 0
              ? metaDurationMs
              : typeof spanMs === 'number' && spanMs > 0
                ? spanMs
                : typeof trace.durationMs === 'number' && trace.durationMs > 0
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

    orderedSlots.push({ kind: 'standalone', trace });
  }

  return orderedSlots.map((slot) => {
    if (slot.kind === 'standalone') {
      if (slot.trace.eventType === 'artifact_created') {
        const fn =
          (typeof slot.trace.metadata?.filename === 'string' ? slot.trace.metadata.filename : null) ||
          (typeof slot.trace.metadata?.name === 'string' ? slot.trace.metadata.name : null);
        if (fn) {
          return {
            ...slot.trace,
            artifactNames: Array.from(new Set([...(slot.trace.artifactNames ?? []), fn])),
          };
        }
      }
      return slot.trace;
    }

    const { inv } = slot;
    const combinedStdout = inv.stdout.join('');
    const combinedStderr = inv.stderr.join('');
    const detectedArtifacts = Array.from(
      new Set([
        ...inv.artifacts,
        ...(inv.trace.status === 'completed' && inv.artifacts.size === 0
          ? extractArtifactFilenamesFromText(combinedStdout)
          : []),
      ]),
    );
    const spanMs = computeDurationMs(inv.startedAt, inv.completedAt);
    const metaDurationMs = computeDurationMs(undefined, undefined, inv.trace.metadata);
    const durationMs =
      typeof metaDurationMs === 'number' && metaDurationMs > 0
        ? metaDurationMs
        : typeof spanMs === 'number' && spanMs > 0
          ? spanMs
          : typeof inv.trace.durationMs === 'number' && inv.trace.durationMs > 0
            ? inv.trace.durationMs
            : null;
    return {
      ...inv.trace,
      title: inv.trace.title || deriveTraceTitle(inv.trace, planSteps, inv.code),
      startedAt: inv.startedAt,
      completedAt: inv.completedAt,
      durationMs,
      duration: formatDurationMs(durationMs, { running: inv.trace.status === 'in_progress' }),
      code: inv.code,
      stdout: combinedStdout || null,
      stderr: combinedStderr || null,
      codeLineCount: inv.code ? inv.code.split('\n').length : 0,
      artifactNames: detectedArtifacts,
      sourceTraceIds: Array.from(inv.sourceTraceIds),
      details: inv.sections.length > 0 ? inv.sections.join('\n\n---\n\n') : inv.trace.details,
    };
  });
}

export function detectTraceLanguage(trace: TraceAccordionRecord): string | null {
  const rawLang = trace.language ?? (typeof trace.metadata?.language === 'string' ? trace.metadata.language : undefined);
  const lower = (rawLang ?? trace.toolName ?? '').toLowerCase();
  if (lower.includes('python') || lower === 'py' || lower === 'legacy_execute') return 'Python';
  if (lower === 'r' || lower === 'rscript' || lower.includes('execute_r')) return 'R';
  if (lower.includes('bash') || lower.includes('shell') || lower === 'sh') return 'Bash';
  return null;
}

export function isTraceFailureRecovered(
  trace: TraceAccordionRecord,
  siblings: TraceAccordionRecord[],
  index: number,
  options: { turnCompleted: boolean; hasRunning: boolean },
): boolean {
  if (trace.status !== 'failed') return false;
  if (options.hasRunning) return false;
  if (options.turnCompleted) return true;
  return siblings.slice(index + 1).some((later) => !later.stopProof && later.status === 'completed');
}

export function matchesTraceFocus(trace: TraceAccordionRecord, focusedStepId: string | null | undefined): boolean {
  if (!focusedStepId) return false;
  return (
    focusedStepId === trace.stepId ||
    focusedStepId === trace.id ||
    Boolean(trace.sourceTraceIds?.includes(focusedStepId))
  );
}

export function summarizeTraceGroup(
  traces: TraceAccordionRecord[],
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
    if (trace.terminalOutcome === 'cancelled') cancelledSteps += 1;
    else if (trace.status === 'completed') completedSteps += 1;
    else if (trace.status === 'in_progress') runningSteps += 1;
    else if (trace.status === 'failed') {
      failedSteps += 1;
      if (turnCompleted || traces.slice(i + 1).some((later) => later.status === 'completed')) {
        selfHealCount += 1;
      }
    }
    if (trace.metadata?.self_heal_recovered === true && selfHealCount === 0) {
      selfHealCount += 1;
    }
    const lang = detectTraceLanguage(trace);
    if (lang) langMap.set(lang, (langMap.get(lang) ?? 0) + 1);
    for (const fn of trace.artifactNames ?? []) artifacts.add(fn);
    if (typeof trace.durationMs === 'number' && Number.isFinite(trace.durationMs) && trace.durationMs > 0) {
      durationSum += trace.durationMs;
      hasDuration = true;
    }
    const startMs = parsedTime(trace.startedAt ?? trace.createdAt);
    const endMs = parsedTime(trace.completedAt ?? trace.createdAt);
    if (startMs !== null && startMs < earliestStart) earliestStart = startMs;
    if (endMs !== null && endMs > latestEnd) latestEnd = endMs;
  }

  const totalDurationMs = hasDuration
    ? durationSum
    : Number.isFinite(earliestStart) && Number.isFinite(latestEnd) && latestEnd > earliestStart
      ? latestEnd - earliestStart
      : null;

  const languageOrder = ['Python', 'R', 'Bash'];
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
  const isRecovered = hasFailed && !hasRunning && (lastTrace?.status === 'completed' || turnCompleted);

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
    hasUnrecoveredFailed: hasFailed && !isRecovered,
  };
}

function previewTail(text: string, maxLines = 4, maxChars = 320): string {
  const trimmed = text.trim();
  if (!trimmed) return '';
  const lines = trimmed.split('\n');
  const sliced = lines.slice(-maxLines).join('\n');
  if (sliced.length <= maxChars) return sliced;
  return `…${sliced.slice(sliced.length - maxChars)}`;
}

export function formatTraceDisplayTitle(title: string, brandName: string): string {
  return title.replace(/\bbiomni(?:\s+a1|\s+lab)?\b/gi, brandName);
}

export interface TraceAccordionProps {
  traces: TraceAccordionRecord[];
  turnCompleted?: boolean;
  isSupersededTurn?: boolean;
  activeTraceId?: string | null;
  focusedStepId?: string | null;
  forceOpen?: boolean;
  onSelectTrace: (trace: TraceAccordionRecord) => void;
}

export function TraceAccordion({
  traces,
  turnCompleted = false,
  isSupersededTurn = false,
  activeTraceId,
  focusedStepId,
  forceOpen = false,
  onSelectTrace,
}: TraceAccordionProps) {
  const { t } = useI18n();
  const summary = useMemo(() => summarizeTraceGroup(traces, { turnCompleted }), [traces, turnCompleted]);
  const hasFocusedMatch = useMemo(
    () => traces.some((tr) => matchesTraceFocus(tr, focusedStepId)),
    [traces, focusedStepId],
  );
  const defaultOpen = forceOpen || summary.hasRunning || (summary.hasUnrecoveredFailed && !isSupersededTurn) || hasFocusedMatch;

  const [groupOpen, setGroupOpen] = useState(defaultOpen);
  const [expandedAll, setExpandedAll] = useState(false);
  const rowRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (forceOpen || summary.hasRunning || hasFocusedMatch) {
      setGroupOpen(true);
    }
  }, [forceOpen, summary.hasRunning, hasFocusedMatch]);

  useEffect(() => {
    if (!focusedStepId) return;
    const matched = traces.find((tr) => matchesTraceFocus(tr, focusedStepId));
    if (!matched) return;
    setGroupOpen(true);
    const id = window.setTimeout(() => {
      rowRefs.current[matched.id]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 60);
    return () => window.clearTimeout(id);
  }, [focusedStepId, traces]);

  if (traces.length === 0) return null;

  const primaryLabel = summary.hasRunning
    ? t('traceGroupRunning', { done: summary.completedSteps, total: summary.totalSteps })
    : summary.hasUnrecoveredFailed
      ? t('traceGroupFailed', { failed: summary.failedSteps, total: summary.totalSteps })
      : summary.cancelledSteps > 0
        ? t('traceGroupCancelled', { done: summary.completedSteps, total: summary.totalSteps })
        : t('traceGroupCompleted', { count: summary.totalSteps });

  const metaParts: string[] = [];
  if (summary.languageCounts.length > 0) {
    metaParts.push(summary.languageCounts.map((item) => `${item.label} ×${item.count}`).join(' / '));
  }
  if (summary.selfHealCount > 0) {
    metaParts.push(t('traceGroupSelfHeal', { count: summary.selfHealCount }));
  }
  if (summary.totalDurationMs !== null && summary.totalDurationMs >= 50) {
    metaParts.push(t('traceGroupDuration', { duration: formatDurationMs(summary.totalDurationMs) }));
  }
  if (summary.artifactCount > 0) {
    metaParts.push(t('traceGroupArtifacts', { count: summary.artifactCount }));
  }

  return (
    <div
      data-testid="trace-accordion"
      data-expanded={groupOpen ? 'true' : 'false'}
      className="rounded-lg border border-border/20 bg-sidebar/40 overflow-hidden"
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          data-testid="trace-accordion-toggle"
          aria-expanded={groupOpen}
          aria-label={t('traceGroupToggleAria')}
          onClick={() => setGroupOpen((v) => !v)}
          className="flex min-w-0 flex-1 items-center gap-2 text-left text-[12.5px] text-foreground hover:text-foreground/90 cursor-pointer"
        >
          {groupOpen ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          )}
          {summary.hasRunning ? (
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600 dark:text-blue-400" />
          ) : summary.hasUnrecoveredFailed ? (
            <AlertCircle
              className={cn(
                'h-3.5 w-3.5 shrink-0',
                isSupersededTurn ? 'text-muted-foreground' : 'text-rose-600 dark:text-rose-400',
              )}
            />
          ) : summary.cancelledSteps > 0 ? (
            <Ban className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
          ) : (
            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
          )}
          <span className="truncate font-medium">{primaryLabel}</span>
          {metaParts.length > 0 ? (
            <span className="hidden sm:inline truncate font-mono text-[11px] text-muted-foreground">
              · {metaParts.join(' · ')}
            </span>
          ) : null}
        </button>

        {groupOpen ? (
          <button
            type="button"
            onClick={() => setExpandedAll((v) => !v)}
            className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground transition-colors cursor-pointer"
          >
            {expandedAll ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
            <span>{expandedAll ? t('taskDetailShowLessTraces') : t('taskDetailShowMoreTraces')}</span>
          </button>
        ) : null}
      </div>

      {/* Trace Rows */}
      {groupOpen ? (
        <div className="space-y-1.5 border-t border-border/15 bg-card/60 p-2 max-h-[420px] overflow-y-auto">
          {traces.map((tr, idx) => {
            const isActive = activeTraceId === tr.id;
            const isFocused = matchesTraceFocus(tr, focusedStepId);
            const isCancelled = tr.terminalOutcome === 'cancelled' || Boolean(tr.stopProof);
            const isRecovered = isTraceFailureRecovered(tr, traces, idx, {
              turnCompleted,
              hasRunning: summary.hasRunning,
            });
            const isSuperseded = tr.status === 'failed' && isSupersededTurn && !isRecovered;
            const lang = detectTraceLanguage(tr);
            const hasStdout = Boolean(tr.stdout && tr.stdout.trim().length > 0);
            const hasStderr = Boolean(tr.stderr && tr.stderr.trim().length > 0);
            const showPreview =
              expandedAll || tr.status === 'in_progress' || (tr.status === 'failed' && !isRecovered && !isSuperseded);
            const artifactCount = tr.artifactNames?.length ?? 0;

            return (
              <div
                key={tr.id}
                ref={(el) => {
                  rowRefs.current[tr.id] = el;
                }}
                data-trace-id={tr.id}
                data-step-id={tr.stepId ?? tr.id}
                data-focused={isFocused ? 'true' : 'false'}
                className={cn(
                  'rounded-lg border overflow-hidden transition-colors',
                  isFocused
                    ? 'border-primary ring-2 ring-primary/50 bg-accent/40'
                    : isActive
                      ? 'border-border/60 bg-accent/35'
                      : 'border-border/20 bg-background hover:bg-sidebar/60',
                )}
              >
                <button
                  type="button"
                  title={t('taskDetailOpenTrace')}
                  onClick={() => onSelectTrace(tr)}
                  className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left cursor-pointer"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    {tr.stopProof ? (
                      <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                    ) : isCancelled ? (
                      <Ban className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
                    ) : tr.status === 'in_progress' ? (
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-600 dark:text-blue-400" />
                    ) : tr.status === 'failed' ? (
                      <AlertCircle
                        className={cn(
                          'h-3.5 w-3.5 shrink-0',
                          isSuperseded
                            ? 'text-muted-foreground'
                            : isRecovered
                              ? 'text-amber-600 dark:text-amber-400'
                              : 'text-rose-600 dark:text-rose-400',
                        )}
                      />
                    ) : tr.code ? (
                      <Code2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                    ) : tr.toolName ? (
                      <Wrench className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <Terminal className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    )}

                    <span
                      className={cn(
                        'truncate text-[12.5px] font-medium',
                        isSuperseded ? 'text-muted-foreground' : 'text-foreground',
                      )}
                    >
                      {formatTraceDisplayTitle(tr.title, t('brandName'))}
                    </span>

                    {lang ? (
                      <span className="hidden sm:inline shrink-0 rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                        {lang}
                      </span>
                    ) : null}

                    {isCancelled ? (
                      <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">
                        {t('taskDetailTraceCancelled')}
                      </span>
                    ) : tr.status === 'in_progress' ? (
                      <span className="shrink-0 rounded-full border border-blue-500/30 bg-blue-500/10 px-1.5 py-0.5 text-[10px] font-medium text-blue-700 dark:text-blue-300">
                        {t('taskDetailTraceRunning')}
                      </span>
                    ) : isSuperseded ? (
                      <span className="shrink-0 rounded-full border border-border/25 bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                        {t('taskDetailSupersededBadge')}
                      </span>
                    ) : isRecovered ? (
                      <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:text-amber-300">
                        {t('taskDetailRecoveredBadge')}
                      </span>
                    ) : tr.status === 'failed' ? (
                      <span className="shrink-0 rounded-full border border-rose-500/30 bg-rose-500/10 px-1.5 py-0.5 text-[10px] font-medium text-rose-700 dark:text-rose-300">
                        {t('taskDetailTraceFailed')}
                      </span>
                    ) : null}

                    {artifactCount > 0 ? (
                      <span className="hidden md:inline-flex shrink-0 items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:text-emerald-300">
                        <Paperclip className="h-2.5 w-2.5" />
                        <span>{t('taskDetailFilesProduced', { count: artifactCount })}</span>
                      </span>
                    ) : null}
                  </span>

                  <span className="flex shrink-0 items-center gap-1 font-mono text-[11px] text-muted-foreground">
                    {tr.duration && tr.duration !== '—' ? (
                      <>
                        <Clock className="h-3 w-3" />
                        <span>{tr.duration}</span>
                      </>
                    ) : null}
                    <ChevronRight className="h-3.5 w-3.5" />
                  </span>
                </button>

                {showPreview && (tr.stopProof?.summary || (expandedAll && tr.code) || hasStdout || hasStderr) ? (
                  <div className="space-y-1.5 border-t border-border/15 bg-sidebar/30 px-3 py-2 text-[11px]">
                    {tr.stopProof?.summary ? (
                      <div className="text-muted-foreground">{tr.stopProof.summary}</div>
                    ) : null}
                    {expandedAll && tr.code ? (
                      <pre className="max-h-32 overflow-x-auto rounded border border-border/20 bg-card p-2 font-mono text-[11px] text-foreground">
                        {tr.code}
                      </pre>
                    ) : null}
                    {hasStdout ? (
                      <div data-testid="trace-accordion-stdout" className="overflow-hidden rounded border border-border/20 bg-card">
                        <div className="border-b border-border/15 bg-muted/60 px-2 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
                          STDOUT
                        </div>
                        <pre className="max-h-24 overflow-auto p-2 font-mono text-[11px] whitespace-pre-wrap text-foreground/90">
                          {previewTail(tr.stdout!)}
                        </pre>
                      </div>
                    ) : null}
                    {hasStderr ? (
                      <div
                        data-testid="trace-accordion-stderr"
                        className="overflow-hidden rounded border border-rose-500/30 bg-rose-500/10"
                      >
                        <div className="border-b border-rose-500/20 bg-rose-500/15 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-rose-700 dark:text-rose-300">
                          STDERR
                        </div>
                        <pre className="max-h-24 overflow-auto p-2 font-mono text-[11px] whitespace-pre-wrap text-rose-800 dark:text-rose-200">
                          {previewTail(tr.stderr!)}
                        </pre>
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
