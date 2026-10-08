import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { PlanList } from './PlanList';
import { useBiomniStore } from '../../store/useBiomniStore';

describe('PlanList run history', () => {
  beforeEach(() => {
    useBiomniStore.setState({
      activeRunId: null,
      planSteps: [],
      runs: [],
    });
  });

  it('uses only the latest run for progress and keeps stopped history collapsed', () => {
    useBiomniStore.setState({
      planSteps: [
        { id: 'todo-run-cancelled-1', description: 'Interrupted work', status: 'in_progress' },
        { id: 'todo-run-cancelled-2', description: 'Old pending work', status: 'pending' },
        { id: 'todo-run-retry-1', description: 'Retry complete', status: 'completed' },
        { id: 'todo-run-retry-2', description: 'Retry pending', status: 'pending' },
      ],
      runs: [
        { id: 'run-cancelled', status: 'pending', rawStatus: 'cancelled', startedAt: '2026-10-08T01:00:00Z' },
        { id: 'run-retry', status: 'completed', rawStatus: 'completed', startedAt: '2026-10-08T02:00:00Z' },
      ],
    });

    render(<PlanList />);

    expect(screen.getByText('1/2')).toBeInTheDocument();
    expect(screen.getByText('Retry complete')).toBeInTheDocument();
    expect(screen.getByText('Retry pending')).toBeInTheDocument();
    expect(screen.queryByText('Old pending work')).not.toBeInTheDocument();

    const historyButton = screen.getByRole('button', { name: '展开历史运行 run-cancelled' });
    expect(historyButton).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(historyButton);
    expect(screen.getByRole('button', { name: '收起历史运行 run-cancelled' })).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Interrupted work')).toBeInTheDocument();
    expect(screen.getByText('Old pending work')).toBeInTheDocument();
    expect(screen.getByText('已停止')).toBeInTheDocument();
  });

  it('shows ungrouped legacy tasks without claiming pending work completed', () => {
    useBiomniStore.setState({
      planSteps: [
        { id: 'legacy-done', description: 'Legacy complete', status: 'completed' },
        { id: 'legacy-pending', description: 'Legacy pending', status: 'pending' },
      ],
    });

    render(<PlanList />);

    expect(screen.getByText('1/2')).toBeInTheDocument();
    expect(screen.getByText('Legacy pending')).not.toHaveClass('line-through');
  });

  it.each([
    ['cancelled', '已停止'],
    ['failed', '失败'],
  ])('shows the terminal status of the latest %s run', (rawStatus, label) => {
    useBiomniStore.setState({
      planSteps: [{ id: 'todo-run-latest-1', description: 'Latest work', status: 'pending' }],
      runs: [{
        id: 'run-latest',
        status: rawStatus === 'failed' ? 'failed' : 'pending',
        rawStatus,
        startedAt: '2026-10-08T03:00:00Z',
      }],
    });

    render(<PlanList />);

    expect(screen.getByText(`最近一次运行 · ${label}`)).toBeInTheDocument();
  });
});
