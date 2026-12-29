import { afterEach, expect, it, vi } from 'vitest';
import { fusionClient, type ApiEventRecord } from '../api/fusionClient';
import { handleTraceUpdate } from './reducers/traceReducer';
import { mapEventRecordToTrace, refreshSessionProjection } from './storeHelpers';

const run = { id: 'r', session_id: 's', status: 'cancelled' };
const metadata = { accepted: true, terminated: true, namespace_reset: false };
const payload = { type: 'run_cancelled', session_id: 's', run_id: 'r', metadata };
const record = { event_id: 'event', sequence: 1, ...payload, payload };

afterEach(() => {
  vi.restoreAllMocks();
});

async function hydrate(event: ApiEventRecord, status = 'cancelled') {
  vi.spyOn(fusionClient, 'getProjection').mockResolvedValue({
    session: { id: 's', project_id: 'p' },
    runs: [{ ...run, status }],
    plan_approval: null,
  });
  vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [event] });
  return refreshSessionProjection('s');
}

it.each([
  { ...record, run_id: 'other' },
  { ...record, payload: { ...payload, session_id: 'other' } },
  { ...record, payload: { ...payload, run_id: 'other' } },
  { ...record, type: 'error' },
  { ...record, metadata: { ...metadata, terminated: false } },
  { ...record, payload: { ...payload, metadata: { accepted: true, namespace_reset: false } } },
])('rejects inconsistent or incomplete cancellation record %# in the viewer and header', async (event) => {
  const state = await hydrate(event);
  expect(state.latestStopProof).toBeNull();
  for (const trace of [mapEventRecordToTrace(event, 0), ...state.traces]) {
    expect(trace.stopProof).toBeUndefined();
    expect(trace.title).not.toContain('安全终止');
  }
});

it('checks the projected run status before displaying historical proof', async () => {
  const state = await hydrate(record, 'failed');
  expect(state.latestStopProof).toBeNull();
  expect(state.traces[0].stopProof).toBeUndefined();
  expect(state.traces[0].title).not.toContain('安全终止');
});

it('uses the same proof for confirmed history and streaming even without a namespace reset', async () => {
  const state = await hydrate(record);
  expect(state.latestStopProof).toMatchObject({ runId: 'r', terminated: true, namespaceReset: false });
  expect(state.traces[0].stopProof).toEqual(state.latestStopProof);
  expect(handleTraceUpdate(payload, 0).stopProof).toEqual(state.latestStopProof);
});

it.each([
  { session_id: 'other' },
  { run_id: 'other' },
  { terminated: false },
  { accepted: false },
])('does not claim safe termination for an invalid live receipt %#', (change) => {
  const trace = handleTraceUpdate({ ...payload, metadata: { ...metadata, ...change } }, 0);
  expect(trace.stopProof).toBeUndefined();
  expect(trace.title).not.toContain('安全终止');
});

it('keeps delayed history and sequence numbers on the requested run while retaining its valid receipt', async () => {
  const next = { ...run, id: 'next', status: 'completed', started_at: '2026-12-27T00:01:00Z' };
  const late = { ...record, sequence: 4, created_at: '2026-12-27T00:02:00Z' };
  vi.spyOn(fusionClient, 'getProjection').mockResolvedValue({
    session: { id: 's', project_id: 'p' },
    runs: [next, { ...run, started_at: '2026-12-27T00:00:00Z' }],
    plan_approval: null,
  });
  vi.spyOn(fusionClient, 'listEvents').mockImplementation(async (_, id) => ({
    events: id === 'r' ? [late] : [late, { ...late, session_id: 'foreign', run_id: 'next', sequence: 9 }],
  }));
  const state = await refreshSessionProjection('s');
  expect(state.latestSequenceByRun).toEqual({ r: 4 });
  expect(state.latestStopProof).toBeNull();
  expect(state.traces).toHaveLength(1);
  expect(state.traces[0]).toMatchObject({ runId: 'r', stopProof: { runId: 'r', terminated: true } });
});
