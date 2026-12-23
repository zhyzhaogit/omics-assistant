import type { ChatMessage } from '../../store/useOmicsStore';
import { formatDurationMs } from '../../store/reducers/traceReducer';
import type { TraceAccordionRecord } from '../../components/workspace/TraceAccordion';

export type TurnNode =
  | { kind: 'message'; id: string; message: ChatMessage; createdAt?: string }
  | { kind: 'trace'; id: string; trace: TraceAccordionRecord; createdAt?: string }
  | { kind: 'trace-group'; id: string; traces: TraceAccordionRecord[]; createdAt?: string };

export interface ConversationTurn {
  id: string;
  user: ChatMessage | null;
  assistants: ChatMessage[];
  traces: TraceAccordionRecord[];
  groupedNodes: TurnNode[];
}

export function parseTimestamp(value?: string): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

export function formatCompactTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return '0';
  if (tokens < 1000) return String(Math.round(tokens));
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}

export function hasCompletedAssistant(turn: ConversationTurn): boolean {
  return turn.assistants.some((m) => !m.isPending && m.content.trim().length > 0);
}

export function buildTurns(
  messages: ChatMessage[],
  compactedTraces: TraceAccordionRecord[],
  runStatusById: Map<string, string>,
): ConversationTurn[] {
  const turns: ConversationTurn[] = [];
  let current: ConversationTurn | null = null;

  for (const message of messages) {
    if (message.role === 'user') {
      current = {
        id: `turn-${message.id}`,
        user: message,
        assistants: [],
        traces: [],
        groupedNodes: [],
      };
      turns.push(current);
      continue;
    }
    if (!current) {
      current = {
        id: `turn-orphan-${message.id}`,
        user: null,
        assistants: [],
        traces: [],
        groupedNodes: [],
      };
      turns.push(current);
    }
    current.assistants.push(message);
  }

  if (turns.length === 0) return [];

  for (const trace of compactedTraces) {
    const traceTime = parseTimestamp(trace.createdAt);
    if (traceTime === null) {
      turns[turns.length - 1].traces.push(trace);
      continue;
    }
    const targetIdx = turns.findIndex((turn, index) => {
      const start = parseTimestamp(turn.user?.createdAt) ?? Number.NEGATIVE_INFINITY;
      const nextStart =
        parseTimestamp(turns[index + 1]?.user?.createdAt) ?? Number.POSITIVE_INFINITY;
      return traceTime >= start && traceTime < nextStart;
    });
    turns[targetIdx >= 0 ? targetIdx : turns.length - 1].traces.push(trace);
  }

  for (const turn of turns) {
    const turnDone = hasCompletedAssistant(turn);
    turn.traces = turn.traces.map((tr) => {
      if (tr.status !== 'in_progress') return tr;
      const runStatus = tr.runId ? runStatusById.get(tr.runId) : undefined;
      const settled =
        runStatus === 'completed' || (turnDone && !runStatus)
          ? 'completed'
          : runStatus === 'failed'
            ? 'failed'
            : undefined;
      if (!settled) return tr;
      return {
        ...tr,
        status: settled,
        duration: formatDurationMs(tr.durationMs, { running: false }),
      };
    });

    const items: Array<
      | { kind: 'message'; id: string; message: ChatMessage; createdAt?: string }
      | { kind: 'trace'; id: string; trace: TraceAccordionRecord; createdAt?: string }
    > = [
      ...turn.traces.map((trace) => ({
        kind: 'trace' as const,
        id: trace.id,
        trace,
        createdAt: trace.createdAt,
      })),
      ...turn.assistants.map((message) => ({
        kind: 'message' as const,
        id: `msg-${message.id}`,
        message,
        createdAt: message.createdAt,
      })),
    ];

    items.sort((a, b) => {
      const tA = parseTimestamp(a.createdAt) ?? Number.MIN_SAFE_INTEGER;
      const tB = parseTimestamp(b.createdAt) ?? Number.MIN_SAFE_INTEGER;
      if (tA !== tB) return tA - tB;
      if (a.kind !== b.kind) return a.kind === 'message' ? -1 : 1;
      return a.id.localeCompare(b.id);
    });

    const grouped: TurnNode[] = [];
    let pending: TraceAccordionRecord[] = [];
    let groupIdx = 0;

    const flush = () => {
      if (pending.length === 0) return;
      grouped.push({
        kind: 'trace-group',
        id: `${turn.id}-tg-${groupIdx++}`,
        traces: pending,
        createdAt: pending[0].createdAt,
      });
      pending = [];
    };

    for (const item of items) {
      if (item.kind === 'trace') {
        pending.push(item.trace);
      } else {
        flush();
        grouped.push(item);
      }
    }
    flush();

    turn.groupedNodes = grouped;
  }

  return turns;
}
