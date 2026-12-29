import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { fusionClient } from '../api/fusionClient';
import { mapFileToArtifact, mapMessage } from '../store/storeHelpers';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { TaskDetailPage } from './TaskDetailPage';

vi.mock('../components/composer/PromptComposer', () => ({ PromptComposer: () => <textarea aria-label="composer" /> }));
vi.mock('../components/workspace/TaskInspector', () => ({ TaskInspector: () => null }));

const scrollTo = HTMLElement.prototype.scrollTo;
afterEach(() => {
  HTMLElement.prototype.scrollTo = scrollTo;
  vi.restoreAllMocks();
  act(() => useUiStore.getState().clearDockedTabs());
});

it('hides the previous task and all task controls while the next projection is pending', async () => {
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  vi.spyOn(fusionClient, 'getProjection').mockImplementation(async () => {
    await pending;
    return {
      session: { id: 'b', project_id: 'p' },
      messages: [{ role: 'user', content: 'B message' }],
      plan_approval: null,
    };
  });
  vi.spyOn(fusionClient, 'getFollowUps').mockResolvedValue([]);
  useOmicsStore.setState({
    activeProjectId: 'p',
    activeSessionId: 'a',
    loadedSessionId: 'a',
    messages: [{ id: 'a', role: 'user', content: 'A message', runId: 'a-run', canRetry: true }],
    locale: 'en',
  });
  const { unmount } = render(
    <MemoryRouter initialEntries={['/app/projects/p/tasks/b']}>
      <Routes>
        <Route path="/app/projects/:projectId/tasks/:taskId" element={<TaskDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
  expect(screen.queryByText('A message')).toBeNull();
  expect(screen.queryByTitle('Retry this prompt')).toBeNull();
  expect(screen.queryByLabelText('composer')).toBeNull();
  expect(fusionClient.getProjection).toHaveBeenCalledExactlyOnceWith('b');
  await act(async () => release());
  expect(await screen.findByText('B message', { selector: 'section div' })).toBeVisible();
  expect(screen.getByLabelText('composer')).toBeVisible();
  unmount();
});

it('previews an exact legacy link and the retry output when the projection refresh fails', async () => {
  HTMLElement.prototype.scrollTo = vi.fn();
  const runs = ['first', 'second'].map((id) => ({ id, session_id: 's', status: 'completed' as const }));
  const csv = { mime_type: 'text/csv', size_bytes: 1 };
  const legacy = { ...csv, id: 'legacy', name: 'unique.csv', path: 'results/unique.csv' };
  const old = { ...csv, id: 'old', name: 'old.csv', path: `.artifacts/first/${'a'.repeat(64)}/results/old.csv` };
  const current = { ...csv, id: 'new', name: 'new.csv', path: `.artifacts/third/${'b'.repeat(64)}/results/new.csv` };
  const messages = [
    { role: 'user', content: 'legacy' },
    { role: 'assistant', content: '[result](results/unique.csv)' },
    { role: 'user', content: 'retry me', run_id: 'first', can_retry: true },
    { role: 'assistant', content: 'done', run_id: 'first' },
  ].map((message, index) => mapMessage(message, index)!);
  useOmicsStore.setState({
    activeSessionId: 's',
    loadedSessionId: 's',
    messages,
    runs,
    artifacts: [mapFileToArtifact(legacy)],
    locale: 'en',
  });
  vi.spyOn(fusionClient, 'getProjection').mockRejectedValue(new Error('offline'));
  vi.spyOn(fusionClient, 'listProjectTasks').mockResolvedValue([]);
  vi.spyOn(fusionClient, 'listRuns').mockResolvedValue([
    { id: 'third', session_id: 's', status: 'completed' },
    ...runs,
  ]);
  vi.spyOn(fusionClient, 'listArtifacts').mockResolvedValue([legacy, old, current]);
  vi.spyOn(fusionClient, 'listPlan').mockResolvedValue([]);
  vi.spyOn(fusionClient, 'getFollowUps').mockResolvedValue([]);
  vi.spyOn(fusionClient, 'getValidationPrimers').mockResolvedValue({
    query: '',
    status: 'NOT_RUN',
    total: 0,
    targets: [],
  });
  const preview = vi.spyOn(fusionClient, 'previewArtifact').mockResolvedValue({ kind: 'text', content: 'ok' });
  vi.spyOn(fusionClient, 'streamMessage').mockImplementation(async (_, __, ___, onEvent) => {
    const content = '[new](results/new.csv) [old](results/old.csv) [legacy](results/unique.csv)';
    onEvent({ type: 'final_answer', run_id: 'third', content });
    onEvent({ type: 'done', run_id: 'third' });
  });
  render(
    <MemoryRouter>
      <TaskDetailPage />
    </MemoryRouter>,
  );
  await act(async () => {
    fireEvent.click(screen.getByTestId('artifact-file-pill'));
  });
  expect(preview).toHaveBeenCalledExactlyOnceWith('s', 'legacy');
  await act(async () => useOmicsStore.getState().retryMessage('first'));
  const replies = useOmicsStore.getState().messages;
  expect(replies[replies.length - 1].content).toContain('results/new.csv');
  const links = screen.queryAllByTestId('artifact-file-pill');
  expect(links.map((link) => link.textContent)).toEqual(['unique.csv', 'new.csv']);
  await act(async () => {
    fireEvent.click(links[1]);
  });
  expect(preview).toHaveBeenLastCalledWith('s', 'new');
});

it('reviews only bound frozen reports and retries only eligible user turns, including failures', async () => {
  HTMLElement.prototype.scrollTo = vi.fn();
  const retryMessage = vi.fn().mockResolvedValue(undefined);
  const finalize = vi.spyOn(fusionClient, 'finalizeGovernance').mockRejectedValue(new Error('unexpected finalize'));
  const getReport = vi.spyOn(fusionClient, 'getScientificReport').mockRejectedValue(new Error('404'));
  vi.spyOn(fusionClient, 'getProjection').mockResolvedValue({ session: { id: 's' } });
  vi.spyOn(fusionClient, 'getFollowUps').mockResolvedValue([]);
  vi.spyOn(fusionClient, 'getValidationPrimers').mockResolvedValue({
    query: '',
    status: 'NOT_RUN',
    total: 0,
    targets: [],
  });
  const messages = [
    { role: 'user', content: 'same', run_id: 'first', can_retry: true },
    { role: 'assistant', content: 'one', run_id: 'first', has_report: true },
    { role: 'user', content: 'same', run_id: 'second', can_retry: false },
    { role: 'assistant', content: 'two', run_id: 'second', has_report: true },
    { role: 'assistant', content: 'chat', run_id: 'chat', has_report: false },
    { role: 'user', content: 'legacy' },
    { role: 'assistant', content: 'legacy', has_report: true },
    { role: 'user', content: 'failed', run_id: 'failed', can_retry: true },
  ].map((message, index) => mapMessage(message, index)!);
  useOmicsStore.setState({ activeSessionId: 's', messages, retryMessage, isLoading: false, locale: 'en' });
  useUiStore.setState({ toasts: [] });
  render(
    <MemoryRouter>
      <TaskDetailPage />
    </MemoryRouter>,
  );
  const prompts = screen.getAllByTitle('Retry this prompt');
  expect(prompts).toHaveLength(2);
  fireEvent.click(prompts[1]);
  fireEvent.click(screen.getByTitle('Retry'));
  expect(retryMessage.mock.calls).toEqual([['failed'], ['first']]);

  const review = screen.getAllByTestId('assistant-review-button');
  expect(review).toHaveLength(2);
  fireEvent.click(review[0]);
  await waitFor(() => expect(getReport).toHaveBeenCalledWith('s', 'first'));
  expect(await screen.findByTestId('scientific-report-unavailable')).toBeVisible();
  expect(useUiStore.getState().toasts).toEqual([]);
  expect(useOmicsStore.getState().errorMessage).toBeNull();
  fireEvent.click(review[1]);
  await waitFor(() => expect(getReport).toHaveBeenCalledWith('s', 'second'));
  expect(finalize).not.toHaveBeenCalled();
  act(() => useOmicsStore.setState({ activeSessionId: 'different' }));
  expect(screen.queryByTestId('scientific-report-unavailable')).toBeNull();
  expect(getReport).toHaveBeenCalledTimes(2);
});
