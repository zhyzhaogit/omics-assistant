import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { InputConsole } from './InputConsole';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('InputConsole Stop Generating UX', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useBiomniStore.setState({
      composerDraft: '',
      isStreaming: false,
      activeRunId: null,
      messages: [],
      pendingMessageFiles: [],
    });
  });

  it('renders Send button when not streaming', () => {
    render(<InputConsole />);
    const sendButton = screen.getByRole('button', { name: /发送|send/i });
    expect(sendButton).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /停止|stop/i })).not.toBeInTheDocument();
  });

  it('transforms Send button into Stop button when isStreaming is true', () => {
    useBiomniStore.setState({ isStreaming: true });
    render(<InputConsole />);

    const stopButton = screen.getByRole('button', { name: /停止|stop/i });
    expect(stopButton).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /发送|send/i })).not.toBeInTheDocument();
  });

  it('clicking Stop button triggers stopStreaming', () => {
    const stopStreamingMock = vi.fn();
    useBiomniStore.setState({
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
    useBiomniStore.setState({
      isStreaming: true,
      stopStreaming: stopStreamingMock,
      composerDraft: 'Writing a new idea...',
    });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/Biomni/i);
    fireEvent.keyDown(textarea, { key: 'Escape' });

    expect(stopStreamingMock).toHaveBeenCalledTimes(1);
  });

  it('pressing Enter while streaming does not submit new message', () => {
    const submitMessageMock = vi.fn();
    useBiomniStore.setState({
      isStreaming: true,
      submitMessage: submitMessageMock,
      composerDraft: 'Draft message',
    });

    render(<InputConsole />);
    const textarea = screen.getByLabelText(/Biomni/i);
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitMessageMock).not.toHaveBeenCalled();
  });
});
