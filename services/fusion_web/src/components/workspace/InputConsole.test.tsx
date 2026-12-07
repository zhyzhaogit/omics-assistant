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
