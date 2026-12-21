import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { UserAccountModal } from './UserAccountModal';
import { useOmicsStore } from '../../store/useOmicsStore';

vi.mock('../auth/AuthProvider', () => ({
  useAuth: () => ({
    user: {
      id: 'user-1',
      username: 'researcher',
      display_name: 'Dr. Lin',
      email: 'lin@omics.local',
    },
    authMode: 'local',
    logout: vi.fn(),
  }),
}));

describe('UserAccountModal', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      locale: 'zh',
      projects: [{ id: 'proj-1', title: 'RNA-seq Study' }],
      activeProjectId: 'proj-1',
      sessions: [{ id: 'sess-1', project_id: 'proj-1' }],
      capabilities: null,
    });
  });

  it('syncs activeTab whenever initialTab or open state changes', () => {
    const { rerender } = render(
      <UserAccountModal isOpen={true} onClose={vi.fn()} initialTab="profile" />,
    );
    expect(screen.getByRole('dialog', { name: '个人资料' })).toBeInTheDocument();
    expect(screen.getByText('researcher')).toBeInTheDocument();

    rerender(<UserAccountModal isOpen={false} onClose={vi.fn()} initialTab="profile" />);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    rerender(<UserAccountModal isOpen={true} onClose={vi.fn()} initialTab="settings" />);
    expect(screen.getByRole('dialog', { name: '设置' })).toBeInTheDocument();
    expect(screen.getByText('执行环境')).toBeInTheDocument();

    rerender(<UserAccountModal isOpen={true} onClose={vi.fn()} initialTab="profile" />);
    expect(screen.getByRole('dialog', { name: '个人资料' })).toBeInTheDocument();
  });

  it('displays real executor capabilities including R offline reason and key packages', () => {
    useOmicsStore.setState({
      capabilities: {
        executor: {
          service: 'omics-assistant-executor',
          browser_direct_access: false,
          languages: [
            { id: 'python', available: true },
            { id: 'bash', available: true },
            { id: 'r', available: false, reason: 'Rscript not found' },
          ],
          profiles: [
            {
              id: 'python-general',
              language: 'python',
              available: true,
              packages: ['pandas', 'scipy', 'scanpy', 'pydeseq2'],
            },
            {
              id: 'bash-general',
              language: 'bash',
              available: true,
              packages: ['awk', 'sed'],
            },
            {
              id: 'r-base',
              language: 'r',
              available: false,
              packages: ['DESeq2', 'ggplot2'],
              reason: 'R container unavailable',
            },
          ],
        },
      },
    });

    render(<UserAccountModal isOpen={true} onClose={vi.fn()} initialTab="settings" />);

    const pythonRow = screen.getByTestId('executor-lang-python');
    expect(within(pythonRow).getByText('Python 运行时')).toBeInTheDocument();
    expect(within(pythonRow).getByText('正常运行')).toBeInTheDocument();
    expect(within(pythonRow).getByText(/pandas, scipy, scanpy, pydeseq2/)).toBeInTheDocument();

    const bashRow = screen.getByTestId('executor-lang-bash');
    expect(within(bashRow).getByText('Bash 执行器')).toBeInTheDocument();
    expect(within(bashRow).getByText('正常运行')).toBeInTheDocument();
    expect(within(bashRow).getByText(/awk, sed/)).toBeInTheDocument();

    const rRow = screen.getByTestId('executor-lang-r');
    expect(within(rRow).getByText('R 统计环境')).toBeInTheDocument();
    expect(within(rRow).getByText('未连接')).toBeInTheDocument();
    expect(within(rRow).queryByText('正常运行')).not.toBeInTheDocument();
    expect(within(rRow).getByText('Rscript not found')).toBeInTheDocument();
  });

  it('never shows fake green online indicators when capabilities are not loaded', () => {
    useOmicsStore.setState({ capabilities: null });

    render(<UserAccountModal isOpen={true} onClose={vi.fn()} initialTab="settings" />);

    expect(screen.queryByText('正常运行')).not.toBeInTheDocument();
    for (const id of ['python', 'bash', 'r']) {
      const row = screen.getByTestId(`executor-lang-${id}`);
      expect(within(row).getByText('未连接')).toBeInTheDocument();
      expect(within(row).getByText('未获取到执行环境状态')).toBeInTheDocument();
    }
  });

  it('closes the modal when Escape is pressed while open', () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <UserAccountModal isOpen={false} onClose={onClose} initialTab="profile" />,
    );

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();

    rerender(<UserAccountModal isOpen={true} onClose={onClose} initialTab="profile" />);
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledOnce();
  });
});
