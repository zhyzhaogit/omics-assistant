import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { handleTraceUpdate } from '../../store/reducers/traceReducer';
import { useUiStore } from '../../store/uiStore';
import { useOmicsStore } from '../../store/useOmicsStore';
import { TaskDetailPage } from '../TaskDetailPage';

vi.mock('../../components/composer/PromptComposer', () => ({ PromptComposer: () => null }));
vi.mock('../../components/workspace/TaskInspector', () => ({ TaskInspector: () => null }));

const scrollTo = HTMLElement.prototype.scrollTo;
afterEach(() => {
  cleanup();
  useUiStore.getState().clearDockedTabs();
  HTMLElement.prototype.scrollTo = scrollTo;
  vi.unstubAllGlobals();
});

async function showPage() {
  await act(async () => {
    render(
      <MemoryRouter>
        <TaskDetailPage />
      </MemoryRouter>,
    );
  });
}

it.each([
  ['failed', undefined, false],
  ['failed', 'execution_completed', false],
  ['completed', 'artifact_created', false],
  ['completed', 'execution_started', false],
  ['completed', undefined, false],
  ['completed', 'execution_completed', true],
] as const)('shows recovery only with later execution success (%s, %s)', async (status, next, recovered) => {
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
  const failure = handleTraceUpdate({ type: 'error', run_id: 'r', content: 'error' }, 0, '2026-12-27T00:00:01Z');
  const traces = [failure];
  if (next) traces.push(handleTraceUpdate({ type: next, run_id: 'r' }, 1, '2026-12-27T00:00:02Z'));
  useOmicsStore.setState({
    ...useOmicsStore.getInitialState(),
    activeSessionId: 's',
    loadedSessionId: 's',
    locale: 'en',
    runs: [{ id: 'r', status, rawStatus: status }],
    traces,
    messages: [
      { id: 'u', role: 'user', runId: 'r', content: 'question', canRetry: true },
      { id: 'a', role: 'assistant', runId: 'r', content: 'EXPLAIN-FAILED', createdAt: '2026-12-27T00:00:03Z' },
    ],
  });
  await showPage();
  expect(screen.getByText('EXPLAIN-FAILED')).toBeVisible();
  expect(screen.getByTitle('Retry this prompt')).toBeVisible();
  const group = screen.getByTestId('trace-accordion');
  if (recovered) {
    expect(group).toHaveTextContent('self-heal');
  } else {
    expect(group).toHaveTextContent('1 failed of');
    expect(group).not.toHaveTextContent(/self-heal|steps completed/);
    expect(screen.getByText('执行出错')).toBeVisible();
  }
});

it('keeps an unconfirmed cancellation visible without displaying a durable stop receipt', async () => {
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
  const trace = handleTraceUpdate(
    {
      type: 'run_cancelled',
      content: '运行已安全终止',
      run_id: 'r',
      session_id: 's',
      metadata: { accepted: true, namespace_reset: true },
    },
    0,
  );
  useOmicsStore.setState({
    ...useOmicsStore.getInitialState(),
    activeSessionId: 's',
    loadedSessionId: 's',
    locale: 'en',
    runs: [{ id: 'r', status: 'failed', rawStatus: 'cancelled' }],
    traces: [trace],
    messages: [{ id: 'u', role: 'user', runId: 'r', content: 'question' }],
  });
  useUiStore
    .getState()
    .openDockedTab({ kind: 'trace', id: 'trace:' + trace.id, traceId: trace.id, title: trace.title });
  await showPage();
  expect(screen.getByTestId('trace-accordion')).toHaveTextContent('Stopped');
  expect(screen.getAllByText(/终止未确认/)[0]).toBeVisible();
  expect(screen.queryByText(/安全终止/)).toBeNull();
  expect(screen.queryByTestId('viewer-stop-proof')).toBeNull();
});
