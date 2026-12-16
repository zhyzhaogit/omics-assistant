import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { InputConsole } from './InputConsole';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('InputConsole Stop Generating UX', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      locale: 'zh',
      composerDraft: '',
      isStreaming: false,
      activeRunId: null,
      messages: [],
      pendingMessageFiles: [],
      artifactAnchors: [],
      inputFocusNonce: 0,
      executionMode: 'run',
    });
  });

  it('renders Send button when not streaming', () => {
    render(<InputConsole />);
    const sendButton = screen.getByRole('button', { name: /发送|send/i });
    expect(sendButton).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /停止|stop/i })).not.toBeInTheDocument();
  });

  it('transforms Send button into Stop button when isStreaming is true', () => {
    useOmicsStore.setState({ isStreaming: true });
    render(<InputConsole />);

    const stopButton = screen.getByRole('button', { name: /停止|stop/i });
    expect(stopButton).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /发送|send/i })).not.toBeInTheDocument();
    const modeToggle = screen.getByTestId('execution-mode-toggle');
    expect(modeToggle).toHaveAttribute('data-streaming', 'true');
    expect(modeToggle.className).toContain('opacity-50');
  });

  it('clicking Stop button triggers stopStreaming', () => {
    const stopStreamingMock = vi.fn();
    useOmicsStore.setState({
      isStreaming: true,
      stopStreaming: stopStreamingMock,
    });

    render(<InputConsole />);
    const stopButton = screen.getByRole('button', { name: /停止|stop/i });
    fireEvent.click(stopButton);

    expect(stopStreamingMock).toHaveBeenCalledTimes(1);
  });

  it('pressing Escape key while streaming triggers stopStreaming', () => {
    const stopStreamingMock = vi.fn();
    useOmicsStore.setState({
      isStreaming: true,
      stopStreaming: stopStreamingMock,
      composerDraft: 'Writing a new idea...',
    });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);
    fireEvent.keyDown(textarea, { key: 'Escape' });

    expect(stopStreamingMock).toHaveBeenCalledTimes(1);
  });

  it('pressing Enter while streaming does not submit new message', () => {
    const submitMessageMock = vi.fn();
    useOmicsStore.setState({
      isStreaming: true,
      submitMessage: submitMessageMock,
      composerDraft: 'Draft message',
    });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitMessageMock).not.toHaveBeenCalled();
  });
});

describe('InputConsole Plan/Run mode toggle & Artifact Anchor chips', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      locale: 'zh',
      composerDraft: '',
      isStreaming: false,
      activeRunId: null,
      messages: [],
      pendingMessageFiles: [],
      artifactAnchors: [],
      inputFocusNonce: 0,
      executionMode: 'run',
    });
  });

  it('defaults to run mode and toggles to plan mode with explanatory tooltip', () => {
    render(<InputConsole />);

    const runBtn = screen.getByTestId('execution-mode-run');
    const planBtn = screen.getByTestId('execution-mode-plan');

    expect(runBtn).toHaveAttribute('aria-pressed', 'true');
    expect(planBtn).toHaveAttribute('aria-pressed', 'false');
    expect(planBtn.getAttribute('title')).toMatch(/只读数据检查|read-only/i);

    fireEvent.click(planBtn);
    expect(useOmicsStore.getState().executionMode).toBe('plan');
    expect(planBtn).toHaveAttribute('aria-pressed', 'true');
    expect(runBtn).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(runBtn);
    expect(useOmicsStore.getState().executionMode).toBe('run');
  });

  it('renders artifact anchor chips with individual remove and bulk clear', () => {
    useOmicsStore.setState({
      artifactAnchors: [
        { id: 'art-1', name: 'volcano.png', path: 'results/volcano.png', kind: 'image' },
        { id: 'art-2', name: 'deg_results.csv', path: 'results/deg_results.csv', kind: 'table' },
      ],
    });

    render(<InputConsole />);

    expect(screen.getByTestId('artifact-anchors-bar')).toBeInTheDocument();
    expect(screen.getAllByTestId('artifact-anchor-chip')).toHaveLength(2);
    expect(screen.getByText('volcano.png')).toBeInTheDocument();
    expect(screen.getByText('deg_results.csv')).toBeInTheDocument();

    const removeButtons = screen.getAllByTestId('remove-artifact-anchor');
    fireEvent.click(removeButtons[0]);

    expect(useOmicsStore.getState().artifactAnchors).toEqual([
      { id: 'art-2', name: 'deg_results.csv', path: 'results/deg_results.csv', kind: 'table' },
    ]);
    expect(screen.getAllByTestId('artifact-anchor-chip')).toHaveLength(1);

    act(() => {
      useOmicsStore.getState().addArtifactAnchor({
        id: 'art-3',
        name: 'report.html',
        path: 'results/report.html',
        kind: 'html',
      });
    });
    expect(screen.getAllByTestId('artifact-anchor-chip')).toHaveLength(2);

    fireEvent.click(screen.getByTestId('clear-artifact-anchors'));
    expect(useOmicsStore.getState().artifactAnchors).toEqual([]);
    expect(screen.queryByTestId('artifact-anchors-bar')).not.toBeInTheDocument();
  });

  it('automatically focuses the textarea when inputFocusNonce increments via addArtifactAnchor', () => {
    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);
    expect(textarea).not.toHaveFocus();

    act(() => {
      useOmicsStore.getState().addArtifactAnchor({
        id: 'art-1',
        name: 'volcano.png',
        path: 'results/volcano.png',
        kind: 'image',
      });
    });

    expect(textarea).toHaveFocus();
    expect(screen.getByText('volcano.png')).toBeInTheDocument();
  });
});

describe('InputConsole Phase 3: @ mentions, / templates, prefillComposer, and >75% compaction bar', () => {
  const originalState = useOmicsStore.getInitialState();

  beforeEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      ...originalState,
      locale: 'zh',
      activeSessionId: 'sess-p3',
      composerDraft: '',
      composerPrefill: null,
      isStreaming: false,
      activeRunId: null,
      messages: [],
      pendingMessageFiles: [],
      artifactAnchors: [],
      cloudFiles: [
        {
          id: 'file-1',
          filename: 'counts.csv',
          path: 'uploads/counts.csv',
          size: '1 KB',
          type: 'data',
          generatedAt: '10:00',
          previewKind: 'table',
        },
        {
          id: 'file-2',
          filename: 'metadata.csv',
          path: 'uploads/metadata.csv',
          size: '256 B',
          type: 'data',
          generatedAt: '10:00',
          previewKind: 'table',
        },
      ],
      artifacts: [
        {
          id: 'art-1',
          filename: 'volcano_plot.png',
          path: 'results/volcano_plot.png',
          size: '42 KB',
          type: 'image',
          generatedAt: '10:05',
          previewKind: 'image',
        },
      ],
      templates: [],
      capabilities: {
        runtime: { context_window_tokens: 100000 },
      },
      telemetry: {
        generateCalls: 0,
        inputTokens: 0,
        outputTokens: 0,
        totalTokens: 0,
        executionCount: 0,
        executionFailures: 0,
        selfHealRecovered: false,
        selfHealCount: 0,
        lastRunUsage: null,
      },
      isCompactingContext: false,
    });
  });

  it('opens @ mention popover, fuzzy-filters cloudFiles & artifacts, navigates via keyboard, and inserts ArtifactAnchor chip', () => {
    const submitMock = vi.fn();
    useOmicsStore.setState({ submitMessage: submitMock });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);

    fireEvent.change(textarea, { target: { value: '请对比 @', selectionStart: 5 } });
    expect(screen.getByTestId('mention-popover')).toBeInTheDocument();
    expect(screen.getAllByTestId('mention-option')).toHaveLength(3);

    // Fuzzy filter for volcano_plot.png
    fireEvent.change(textarea, { target: { value: '请对比 @volc', selectionStart: 9 } });
    const options = screen.getAllByTestId('mention-option');
    expect(options).toHaveLength(1);
    expect(options[0]).toHaveTextContent('volcano_plot.png');

    // Pressing Enter selects the mention instead of submitting the message
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(submitMock).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().composerDraft).toBe('请对比 ');
    expect(useOmicsStore.getState().artifactAnchors).toEqual([
      {
        id: 'art-1',
        name: 'volcano_plot.png',
        path: 'results/volcano_plot.png',
        kind: 'image',
      },
    ]);
    expect(screen.queryByTestId('mention-popover')).not.toBeInTheDocument();

    // Keyboard ArrowDown + Escape closes popover cleanly
    fireEvent.change(textarea, { target: { value: '@', selectionStart: 1 } });
    expect(screen.getByTestId('mention-popover')).toBeInTheDocument();
    fireEvent.keyDown(textarea, { key: 'ArrowDown' });
    expect(screen.getAllByTestId('mention-option')[1]).toHaveAttribute('aria-selected', 'true');
    fireEvent.keyDown(textarea, { key: 'Escape' });
    expect(screen.queryByTestId('mention-popover')).not.toBeInTheDocument();
  });

  it('opens / template popover, loads templates, inserts prompt, creates and deletes custom templates', async () => {
    const loadTemplatesMock = vi.fn().mockResolvedValue(undefined);
    const createTemplateMock = vi.fn().mockResolvedValue({
      id: 'tpl-new',
      title: 'Strict DESeq2',
      description: '',
      prompt: 'Run DESeq2 with padj < 0.01',
      category: 'custom',
      isBuiltin: false,
    });
    const deleteTemplateMock = vi.fn().mockResolvedValue(true);

    useOmicsStore.setState({
      templates: [
        {
          id: 'tpl-builtin-1',
          title: 'DESeq2 标准流程',
          description: '差异表达分析',
          prompt: '请执行标准 DESeq2 分析',
          category: 'rna_seq',
          isBuiltin: true,
        },
        {
          id: 'tpl-custom-1',
          title: '我的自定义火山图',
          description: '标注 Top 15 基因',
          prompt: '请绘制带 Top 15 基因标签的火山图',
          category: 'custom',
          isBuiltin: false,
        },
      ],
      loadTemplates: loadTemplatesMock,
      createCustomTemplate: createTemplateMock,
      deleteCustomTemplate: deleteTemplateMock,
    });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);

    fireEvent.change(textarea, { target: { value: '/', selectionStart: 1 } });
    expect(screen.getByTestId('slash-template-popover')).toBeInTheDocument();
    expect(loadTemplatesMock).toHaveBeenCalledTimes(1);
    expect(screen.getByText('DESeq2 标准流程')).toBeInTheDocument();
    expect(screen.getByText('我的自定义火山图')).toBeInTheDocument();

    // Only custom templates have a delete button
    const deleteButtons = screen.getAllByTestId('template-delete-btn');
    expect(deleteButtons).toHaveLength(1);
    fireEvent.click(deleteButtons[0]);
    expect(deleteTemplateMock).toHaveBeenCalledWith('tpl-custom-1');

    // Inline create form
    fireEvent.click(screen.getByTestId('template-create-toggle'));
    expect(screen.getByTestId('template-create-form')).toBeInTheDocument();
    fireEvent.change(screen.getByTestId('template-title-input'), { target: { value: 'Strict DESeq2' } });
    fireEvent.change(screen.getByTestId('template-prompt-input'), { target: { value: 'Run DESeq2 with padj < 0.01' } });
    await act(async () => {
      fireEvent.click(screen.getByTestId('template-save-submit'));
    });

    expect(createTemplateMock).toHaveBeenCalledWith({
      title: 'Strict DESeq2',
      prompt: 'Run DESeq2 with padj < 0.01',
      category: 'custom',
    });

    // Selecting a template replaces / draft with template prompt
    fireEvent.mouseDown(screen.getByText('DESeq2 标准流程'));
    expect(useOmicsStore.getState().composerDraft).toBe('请执行标准 DESeq2 分析');
    expect(screen.queryByTestId('slash-template-popover')).not.toBeInTheDocument();
  });

  it('reacts to prefillComposer by populating textarea, focusing it, and clearing composerPrefill', () => {
    render(<InputConsole />);
    const textarea = screen.getByLabelText(/组学助手/i);
    expect(textarea).not.toHaveFocus();

    act(() => {
      useOmicsStore.getState().prefillComposer('重跑分析，将 padj 阈值调整为 0.01');
    });

    expect(textarea).toHaveValue('重跑分析，将 padj 阈值调整为 0.01');
    expect(textarea).toHaveFocus();
    expect(useOmicsStore.getState().composerPrefill).toBeNull();
  });

  it('hides context compaction bar at <=75% and renders it at >75% triggering compactCurrentSession', () => {
    const compactMock = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({
      compactCurrentSession: compactMock,
      capabilities: { runtime: { context_window_tokens: 100000 } },
      telemetry: {
        ...originalState.telemetry,
        totalTokens: 70000,
      },
    });

    const { rerender } = render(<InputConsole />);
    // 70% -> zero DOM footprint
    expect(screen.queryByTestId('context-compaction-bar')).not.toBeInTheDocument();

    // Exactly 75% -> still hidden (must be strictly > 75%)
    act(() => {
      useOmicsStore.setState({
        telemetry: { ...originalState.telemetry, totalTokens: 75000 },
      });
    });
    rerender(<InputConsole />);
    expect(screen.queryByTestId('context-compaction-bar')).not.toBeInTheDocument();

    // 80% -> shown with percentage and compact action
    act(() => {
      useOmicsStore.setState({
        telemetry: { ...originalState.telemetry, totalTokens: 80000 },
      });
    });
    rerender(<InputConsole />);
    const bar = screen.getByTestId('context-compaction-bar');
    expect(bar).toBeInTheDocument();
    expect(bar).toHaveTextContent('80%');
    expect(bar).toHaveTextContent('SHA-256');

    fireEvent.click(screen.getByTestId('compact-context-button'));
    expect(compactMock).toHaveBeenCalledTimes(1);

    // When lastRunUsage.lastInputTokens is reported (20k of 100k), cumulative totalTokens (140k) must NOT trigger compaction
    act(() => {
      useOmicsStore.setState({
        telemetry: {
          ...originalState.telemetry,
          totalTokens: 140000,
          lastRunUsage: {
            runId: 'run-multi',
            generateCalls: 8,
            inputTokens: 120000,
            outputTokens: 20000,
            totalTokens: 140000,
            lastInputTokens: 20000,
            executionCount: 7,
            executionFailures: 0,
            selfHealRecovered: false,
            selfHealCount: 0,
          },
        },
      });
    });
    rerender(<InputConsole />);
    expect(screen.queryByTestId('context-compaction-bar')).not.toBeInTheDocument();
  });
});
