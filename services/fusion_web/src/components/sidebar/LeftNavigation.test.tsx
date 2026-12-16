import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { useOmicsStore } from '../../store/useOmicsStore';
import { LeftNavigation } from './LeftNavigation';

vi.mock('../auth/AuthProvider', () => ({
  useAuth: () => ({
    user: { id: 'user-1', username: 'researcher', display_name: 'Researcher' },
    authMode: 'disabled',
    logout: vi.fn(),
  }),
}));

describe('LeftNavigation product branding', () => {
  beforeEach(() => {
    useOmicsStore.setState({ locale: 'zh' });
  });

  it('presents the Omics Assistant brand without the retired product name', () => {
    render(<LeftNavigation />);

    expect(screen.getByRole('heading', { name: '组学助手' })).toBeInTheDocument();
    expect(screen.getByLabelText('组学助手 logo')).toBeInTheDocument();
    expect(screen.queryByText(/Biomni/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '切换界面语言' }));
    expect(screen.getByRole('heading', { name: 'Omics Assistant' })).toBeInTheDocument();
    expect(screen.getByLabelText('Omics Assistant logo')).toBeInTheDocument();
  });

  it('removes uploaded cloudFiles section from LeftNavigation completely (Decision 2 Option A)', () => {
    useOmicsStore.setState({
      locale: 'zh',
      cloudFiles: [
        {
          id: 'file-1',
          filename: 'matrix.csv',
          size: '4 KB',
          type: 'data',
          generatedAt: '10:00',
          path: 'uploads/matrix.csv',
        },
      ],
    });

    render(<LeftNavigation />);

    expect(screen.queryByText('matrix.csv')).not.toBeInTheDocument();
    expect(screen.queryByText('会话文件')).not.toBeInTheDocument();
    expect(document.getElementById('file-upload-input')).toBeNull();
  });

  it('renders live session status indicator dots for running, awaiting_approval, and failed sessions', () => {
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-idle',
      isStreaming: false,
      planApproval: { status: 'idle' },
      sessions: [
        { id: 'session-run', title: 'RNA-seq run', message_count: 2, latest_run_status: 'running' },
        { id: 'session-wait', title: 'Plan review', message_count: 1, latest_run_status: 'awaiting_approval' },
        { id: 'session-fail', title: 'Failed task', message_count: 3, latest_run_status: 'failed' },
        { id: 'session-idle', title: 'Completed task', message_count: 4, latest_run_status: 'completed' },
        { id: 'session-stopped', title: 'Stopped task', message_count: 1, latest_run_status: 'cancelled' },
      ],
    });

    render(<LeftNavigation />);

    const dots = screen.getAllByTestId('session-status-dot');
    const statuses = dots.map((dot) => dot.getAttribute('data-status'));
    expect(statuses).toEqual(['running', 'awaiting_approval', 'failed', 'stopped']);
    expect(dots[0].className).toContain('animate-pulse');
    expect(dots[0].className).toContain('bg-blue-500');
    expect(dots[1].className).toContain('bg-amber-500');
    expect(dots[2].className).toContain('bg-rose-500');
    const stoppedDot = screen.getByLabelText('已终止');
    expect(stoppedDot.className).toContain('bg-amber-500');
    expect(stoppedDot).toHaveAttribute('data-status', 'stopped');
    expect(screen.getByText('Completed task')).toBeInTheDocument();
  });

  it('syncs active session message count live with streamed messages while ignoring empty pending placeholders', () => {
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-live',
      isStreaming: true,
      sessions: [
        { id: 'session-live', title: '找数据', message_count: 1 },
      ],
      messages: [
        { id: 'u1', role: 'user', content: '你能帮我找数据吗' },
        { id: 'u2', role: 'user', content: '再试一次' },
        { id: 'a-pending', role: 'assistant', content: '', isPending: true },
      ],
    });

    render(<LeftNavigation />);
    expect(screen.getByText(/2 条消息/)).toBeInTheDocument();
  });

  it('displays saved and user-renamed titles verbatim without overwriting them via domain keyword patterns', () => {
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-custom',
      sessions: [
        { id: 'session-custom', title: '乳腺癌 BRCA1 生存分析', message_count: 2 },
      ],
      messages: [],
    });

    render(<LeftNavigation />);
    expect(screen.getByText('乳腺癌 BRCA1 生存分析')).toBeInTheDocument();
    expect(screen.queryByText('临床队列 Kaplan-Meier 生存分析')).not.toBeInTheDocument();
  });

  it('allows long task titles to wrap and exposes the complete title on hover', () => {
    const title = 'TCGA 肺腺癌驱动基因突变频率、互斥性与总体生存分析';
    useOmicsStore.setState({
      locale: 'zh',
      sessions: [{ id: 'session-long-title', title, message_count: 1 }],
      messages: [],
    });

    render(<LeftNavigation />);

    const titleButton = screen.getAllByRole('button', { name: /TCGA 肺腺癌驱动基因/ })
      .find((button) => button.getAttribute('title') === title);
    expect(titleButton).toBeDefined();
    expect(titleButton).toHaveAttribute('title', title);
    expect(titleButton?.querySelector('p')).toHaveClass('line-clamp-2');
  });
});
