import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { fusionClient } from '../../api/fusionClient';
import { TaskDetailPage } from '../../pages/TaskDetailPage';
import { PromptComposer } from './PromptComposer';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

vi.mock('../workspace/TaskInspector', () => ({ TaskInspector: () => null }));

describe('PromptComposer', () => {
  const originalSubmit = useOmicsStore.getState().submitMessage;
  const originalStop = useOmicsStore.getState().stopStreaming;
  const originalUpload = useOmicsStore.getState().uploadCloudFiles;
  const originalRecallPrev = useOmicsStore.getState().recallPreviousComposerHistory;
  const originalRecallNext = useOmicsStore.getState().recallNextComposerHistory;

  beforeEach(() => {
    useUiStore.setState({
      composerPrefill: '',
      packagesModalOpen: false,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'proj-1',
      activeSessionId: 'sess-1',
      loadedSessionId: 'sess-1',
      isStreaming: false,
      isLoadingExample: false,
      isStoppingRun: false,
      statusText: '',
      executionMode: 'run',
      pendingMessageFiles: [],
      artifactAnchors: [],
      composerPrefill: null,
      composerHistory: ['previous query'],
      composerDraft: '',
      cloudFiles: [
        {
          id: 'file-1',
          filename: 'counts.csv',
          path: 'uploads/counts.csv',
          size: '12 KB',
          type: 'data',
          generatedAt: '10:00',
        },
      ],
      artifacts: [
        {
          id: 'art-1',
          filename: 'de_results.csv',
          path: 'results/de_results.csv',
          size: '24 KB',
          type: 'data',
          generatedAt: '10:05',
        },
      ],
      templates: [
        {
          id: 'tpl-1',
          title: 'DESeq2 Workflow',
          description: 'Run DE',
          category: 'RNA',
          prompt: 'Run PyDESeq2 on counts.csv',
          isBuiltin: true,
        },
      ],
      capabilities: null,
      submitMessage: vi.fn().mockResolvedValue(undefined),
      stopStreaming: vi.fn().mockResolvedValue(undefined),
      uploadCloudFiles: vi.fn().mockResolvedValue(true),
      loadTemplates: vi.fn().mockResolvedValue(undefined),
      recallPreviousComposerHistory: originalRecallPrev,
      recallNextComposerHistory: originalRecallNext,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      submitMessage: originalSubmit,
      stopStreaming: originalStop,
      uploadCloudFiles: originalUpload,
      recallPreviousComposerHistory: originalRecallPrev,
      recallNextComposerHistory: originalRecallNext,
    });
  });

  it('isolates picker and drop uploads from restored chats before sending the same new task', async () => {
    vi.spyOn(fusionClient, 'createSession').mockResolvedValue({ id: 'fresh', project_id: 'proj-1' });
    vi.spyOn(fusionClient, 'listProjectTasks').mockResolvedValue([{ id: 'fresh' }]);
    const upload = vi.spyOn(fusionClient, 'uploadFile').mockImplementation(async (_, file) => ({
      id: file.name,
      name: file.name,
      path: file.name,
      mime_type: 'text/csv',
      size_bytes: 1,
    }));
    useOmicsStore.setState({
      messages: [{ id: 'old', role: 'user', content: 'Prior chat', createdAt: '' }],
      composerDraft: 'Run QC',
      pendingMessageFiles: ['old.csv'],
      uploadCloudFiles: originalUpload,
    });
    const { container } = render(
      <MemoryRouter>
        <PromptComposer variant="home" />
      </MemoryRouter>,
    );
    const picker = container.querySelector('input[type="file"]')!;
    fireEvent.change(picker, { target: { files: [new File(['a'], 'a.csv')] } });
    await waitFor(() => expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['a.csv']));
    fireEvent.drop(picker, { dataTransfer: { getData: () => '', files: [new File(['b'], 'b.csv')] } });
    await waitFor(() => expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['a.csv', 'b.csv']));
    expect(upload.mock.calls.map(([session]) => session)).toEqual(['fresh', 'fresh']);
    expect(useOmicsStore.getState().composerDraft).toBe('Run QC');
    fireEvent.click(document.getElementById('send-button')!);
    expect(useOmicsStore.getState().activeSessionId).toBe('fresh');
    expect(useOmicsStore.getState().submitMessage).toHaveBeenCalledWith('Run QC', undefined, expect.any(Function));
  });

  it('handles a drop once across the thread composer and task pane and clears the overlay', async () => {
    vi.spyOn(fusionClient, 'getProjection').mockResolvedValue({ session: { id: 'sess-1' } });
    vi.spyOn(fusionClient, 'getFollowUps').mockResolvedValue([]);
    const { container, unmount } = render(
      <MemoryRouter>
        <TaskDetailPage />
      </MemoryRouter>,
    );
    const editor = container.querySelector('#message-input')!;
    const pane = container.querySelector('#center-pane')!;
    const file = new File(['x'], 'mine.csv');
    const dataTransfer = { files: [file], types: ['Files'], getData: () => '' };
    const upload = useOmicsStore.getState().uploadCloudFiles;
    fireEvent.dragEnter(editor, { dataTransfer });
    expect(screen.getByTestId('workspace-dropzone-overlay')).toBeVisible();
    await act(async () => {
      fireEvent.drop(editor, { dataTransfer });
    });
    expect(upload).toHaveBeenCalledExactlyOnceWith([file]);
    expect(screen.queryByTestId('workspace-dropzone-overlay')).toBeNull();
    await act(async () => {
      fireEvent.drop(pane, { dataTransfer });
    });
    expect(upload).toHaveBeenCalledTimes(2);

    act(() => useOmicsStore.setState({ isLoadingExample: true }));
    expect(container.querySelector('input[type="file"]')).toBeDisabled();
    fireEvent.drop(editor, { dataTransfer });
    fireEvent.drop(pane, { dataTransfer });
    expect(upload).toHaveBeenCalledTimes(2);
    unmount();
  });

  it('submits on plain Enter and keeps newline on Shift/Ctrl+Enter', async () => {
    const submitMock = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({ submitMessage: submitMock });

    render(
      <MemoryRouter>
        <PromptComposer variant="thread" />
      </MemoryRouter>,
    );

    const input = document.getElementById('message-input') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: 'Run QC' } });
    fireEvent.keyDown(input, { key: 'Enter', shiftKey: true });
    expect(submitMock).not.toHaveBeenCalled();

    fireEvent.keyDown(input, { key: 'Enter' });
    expect(submitMock).toHaveBeenCalledWith('Run QC', undefined, undefined);
  });

  it('supports @ mention autocomplete, / templates, execution mode toggle, and history recall', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <PromptComposer variant="thread" />
      </MemoryRouter>,
    );

    const input = document.getElementById('message-input') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: '@de' } });
    input.setSelectionRange(3, 3);
    fireEvent.keyUp(input);
    expect(await screen.findByTestId('mention-popover')).toBeInTheDocument();
    expect(screen.getByText('de_results.csv')).toBeInTheDocument();

    fireEvent.change(input, { target: { value: '/' } });
    expect(await screen.findByTestId('slash-template-popover')).toBeInTheDocument();
    await user.click(screen.getByText('DESeq2 Workflow'));
    expect(input.value).toContain('Run PyDESeq2');

    await user.click(screen.getByTestId('execution-mode-plan'));
    expect(useOmicsStore.getState().executionMode).toBe('plan');

    fireEvent.change(input, { target: { value: '' } });
    input.setSelectionRange(0, 0);
    fireEvent.keyDown(input, { key: 'ArrowUp' });
    expect(input.value).toBe('previous query');
  });

  it('distinguishes runs in @ and selected chips, deduplicates drops, and rejects stale file identities', async () => {
    const user = userEvent.setup();
    const snapshots = ['run-11111111', 'run-22222222'].map((runId) => ({
      ...useOmicsStore.getState().artifacts[0],
      id: `artifact-${runId}`,
      filename: 'inventory.csv',
      path: `.artifacts/${runId}/${'a'.repeat(64)}/results/inventory.csv`,
    }));
    useOmicsStore.setState({ artifacts: snapshots });
    render(
      <MemoryRouter>
        <PromptComposer variant="thread" />
      </MemoryRouter>,
    );
    const input = document.getElementById('message-input')!;
    await user.type(input, '@inventory');
    expect(screen.getByRole('option', { name: /#11111111/ })).toHaveAttribute('title', snapshots[0].path);
    await user.click(screen.getByRole('option', { name: /#22222222/ }));
    const drop = (id: string, path: string, kind = 'artifact') => {
      const chip = JSON.stringify({ kind, id, name: 'inventory.csv', path });
      fireEvent.drop(input, { dataTransfer: { getData: () => chip } });
    };
    drop(snapshots[1].id, snapshots[1].path);
    drop(snapshots[0].id, snapshots[0].path);
    drop(snapshots[0].id, snapshots[0].path);
    drop('foreign', snapshots[0].path);
    drop('old-upload', 'uploads/counts.csv', 'file');
    expect(screen.getAllByTestId('artifact-anchor-chip')).toHaveLength(2);
    expect(screen.getByText('#11111111')).toBeInTheDocument();
    expect(screen.getByText('#22222222')).toBeInTheDocument();
    expect(useOmicsStore.getState().artifactAnchors).toEqual(
      [snapshots[1], snapshots[0]].map(({ id, path }) => ({ id, path, name: 'inventory.csv', kind: 'data' })),
    );
    await user.click(screen.getByRole('button', { name: '移除产物锚点 inventory.csv #22222222' }));
    expect(screen.getByTestId('artifact-anchor-chip')).toHaveAttribute('title', snapshots[0].path);
    expect(screen.getByText('#11111111')).toBeInTheDocument();
  });

  it('can choose a plan from run options and send the thread draft without the inline shortcuts', async () => {
    const user = userEvent.setup();
    useOmicsStore.setState({
      composerDraft: '下一轮草稿',
      pendingMessageFiles: ['uploads/draft.csv'],
      capabilities: {
        runtime: {
          model_profiles: [{ id: 'standard', label: 'Standard', provider: 'test', model: 'long-model-name' }],
        },
      },
    });
    render(
      <MemoryRouter>
        <PromptComposer variant="thread" />
      </MemoryRouter>,
    );

    const options = screen.getByRole('button', { name: '运行选项' });
    await user.click(options);
    await user.click(screen.getByRole('button', { name: /先生成计划/ }));
    expect(options).toHaveAttribute('aria-expanded', 'false');
    expect(useOmicsStore.getState().executionMode).toBe('plan');
    expect(screen.getByRole('combobox', { name: '切换推理模型档位' })).toHaveValue('standard');
    expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['uploads/draft.csv']);
    await user.click(screen.getByRole('button', { name: '发送' }));
    expect(useOmicsStore.getState().submitMessage).toHaveBeenCalledWith('下一轮草稿', undefined, undefined);
  });

  it('consumes uiStore.composerPrefill and invokes stopStreaming while streaming', async () => {
    const stopMock = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({ isStreaming: true, stopStreaming: stopMock });
    useUiStore.setState({ composerPrefill: 'Prefilled skill prompt' });

    render(
      <MemoryRouter>
        <PromptComposer variant="home" />
      </MemoryRouter>,
    );

    const input = document.getElementById('message-input') as HTMLTextAreaElement;
    expect(input.value).toBe('Prefilled skill prompt');
    expect(useUiStore.getState().composerPrefill).toBe('');

    await userEvent.setup().click(document.getElementById('send-button')!);
    expect(stopMock).toHaveBeenCalledOnce();
  });
});
