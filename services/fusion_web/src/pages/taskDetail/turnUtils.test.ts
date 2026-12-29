import { expect, it } from 'vitest';
import { handleTraceUpdate } from '../../store/reducers/traceReducer';
import { buildTurns } from './turnUtils';

const first = { id: 'a', role: 'user', content: 'first', runId: 'A', createdAt: '2026-12-27T00:00:00Z' } as const;
const second = { ...first, id: 'b', runId: 'B', createdAt: '2026-12-27T00:01:00Z' };
const late = {
  ...first,
  id: 'reply',
  role: 'assistant',
  content: 'failed',
  createdAt: '2026-12-27T00:02:00Z',
} as const;

it('routes delayed replies and events to their run while preserving legacy order and timestamps', () => {
  const error = handleTraceUpdate({ type: 'error', run_id: 'A' }, 0, late.createdAt);
  const legacy = { ...error, id: 'legacy', runId: undefined };
  const reply = { ...late, id: 'legacy-reply', runId: undefined };
  const turns = buildTurns([first, second, late, reply], [error, legacy], new Map());
  expect(turns.map((turn) => turn.assistants)).toEqual([[late], [reply]]);
  expect(turns.map((turn) => turn.traces)).toEqual([[error], [legacy]]);
  expect(turns[0].groupedNodes.map((node) => node.kind)).toEqual(['message', 'trace-group']);
});

it('keeps an unmatched explicit run separate from an unrelated question', () => {
  const error = handleTraceUpdate({ type: 'error', run_id: 'A' }, 0);
  const turns = buildTurns([second, late], [error], new Map());
  expect(turns[0]).toMatchObject({ user: second, assistants: [], traces: [] });
  expect(turns[1]).toMatchObject({ user: null, assistants: [late], traces: [error] });
});
