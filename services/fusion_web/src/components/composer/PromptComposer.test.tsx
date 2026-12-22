import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { PromptComposer } from './PromptComposer';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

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
      isStreaming: false,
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
    useOmicsStore.setState({
      submitMessage: originalSubmit,
      stopStreaming: originalStop,
      uploadCloudFiles: originalUpload,
      recallPreviousComposerHistory: originalRecallPrev,
      recallNextComposerHistory: originalRecallNext,
    });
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
