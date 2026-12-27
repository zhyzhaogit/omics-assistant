export interface MentionTrigger {
  query: string;
  start: number;
  end: number;
}

export interface MentionCandidate {
  id: string;
  name: string;
  path: string;
  runTag?: string;
  kind?: string;
  group: 'input' | 'artifact';
}

export function detectMentionTrigger(text: string, cursor: number): MentionTrigger | null {
  const safeCursor = Math.max(0, Math.min(cursor, text.length));
  const beforeCursor = text.slice(0, safeCursor);
  const match = /(^|\s)@([^\s@]*)$/.exec(beforeCursor);
  if (!match) return null;
  const query = match[2] ?? '';
  const start = safeCursor - query.length - 1;
  return { query, start, end: safeCursor };
}

export function fuzzyScore(rawQuery: string, rawTarget: string): number {
  const query = rawQuery.trim().toLowerCase();
  if (!query) return 100;
  const target = rawTarget.toLowerCase();
  if (!target) return 0;
  const substringIndex = target.indexOf(query);
  if (substringIndex !== -1) {
    return 200 - substringIndex;
  }
  let qIndex = 0;
  let gaps = 0;
  let prevMatch = -1;
  for (let i = 0; i < target.length && qIndex < query.length; i += 1) {
    if (target[i] === query[qIndex]) {
      if (prevMatch !== -1 && i > prevMatch + 1) {
        gaps += i - prevMatch - 1;
      }
      prevMatch = i;
      qIndex += 1;
    }
  }
  if (qIndex === query.length) {
    return Math.max(1, 50 - gaps);
  }
  return 0;
}

export function formatCompactCount(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return '0';
  if (tokens < 1000) return String(Math.round(tokens));
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}
