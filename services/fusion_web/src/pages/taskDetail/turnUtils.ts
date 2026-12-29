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
  runId?: string;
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

export function buildTurns(
  messages: ChatMessage[],
  compactedTraces: TraceAccordionRecord[],
  runStatusById: Map<string, string>,
): ConversationTurn[] {
  const turns: ConversationTurn[] = [];
  const byRun = new Map<string, ConversationTurn>();
  function createTurn(id: string, user: ChatMessage | null, runId = user?.runId): ConversationTurn {
    const turn = { id, user, runId, assistants: [], traces: [], groupedNodes: [] };
    turns.push(turn);
    if (runId) byRun.set(runId, turn);
    return turn;
  }

  function owner(runId: string | undefined, fallback: ConversationTurn | undefined, id: string) {
    if (!runId) return fallback ?? createTurn(`turn-orphan-${id}`, null);
    const known = byRun.get(runId);
    if (known) return known;
    // Optimistic prompts and older projections can acquire their run id from the first reply.
    if (fallback?.user && !fallback.runId) {
      fallback.runId = runId;
      byRun.set(runId, fallback);
      return fallback;
    }
    return createTurn(`turn-run-${runId}`, null, runId);
  }

  let current: ConversationTurn | undefined;
  for (const message of messages) {
    if (message.role === 'user') {
      current = createTurn(`turn-${message.id}`, message);
      continue;
    }
    const target = owner(message.runId, current, message.id);
    target.assistants.push(message);
    current ??= target;
  }

  const timeline = turns.filter((turn) => turn.user);
  for (const trace of compactedTraces) {
    const known = trace.runId && byRun.get(trace.runId);
    if (known) {
      known.traces.push(trace);
      continue;
    }
    const time = parseTimestamp(trace.createdAt);
    const match =
      time === null
        ? undefined
        : timeline.find((turn, index) => {
            const start = parseTimestamp(turn.user?.createdAt) ?? Number.NEGATIVE_INFINITY;
            const next = parseTimestamp(timeline[index + 1]?.user?.createdAt) ?? Number.POSITIVE_INFINITY;
            return time >= start && time < next;
          });
    owner(trace.runId, match ?? current, trace.id).traces.push(trace);
  }

  for (const turn of turns) {
    const runStatus = turn.runId ? runStatusById.get(turn.runId) : undefined;
    const legacyReply = !turn.runId && turn.assistants.some((m) => !m.isPending && m.content.trim().length > 0);
    turn.traces = turn.traces.map((tr) => {
      if (tr.status !== 'in_progress') {
        return tr.status === 'failed' && runStatus ? { ...tr, runStatus } : tr;
      }
      const settled = legacyReply ? 'completed' : runStatus;
      if (settled !== 'completed' && settled !== 'failed') return tr;
      return {
        ...tr,
        runStatus,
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
      return 0;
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
