import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AnalysisOverviewCard } from './AnalysisOverviewCard';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('AnalysisOverviewCard', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      locale: 'zh',
      messages: [],
      cloudFiles: [],
      runs: [],
      activeRunId: null,
      isStreaming: false,
      traces: [],
    });
  });

  it('excludes uploaded input filenames from the expected deliverables checklist', () => {
    useOmicsStore.setState({
      messages: [
        {
          id: 'm1',
          role: 'user',
          content: '请分析 counts.csv 和 metadata.csv，并输出 deg_results.csv 与 volcano.png',
          createdAt: '2026-12-22T00:00:00Z',
        },
      ],
      cloudFiles: [
        { id: 'f1', filename: 'counts.csv', size: '1 KB', type: 'data', path: 'uploads/counts.csv', generatedAt: '2026-12-22T00:00:00Z' },
        { id: 'f2', filename: 'metadata.csv', size: '200 B', type: 'data', path: 'uploads/metadata.csv', generatedAt: '2026-12-22T00:00:00Z' },
      ],
      runs: [{ id: 'r1', status: 'completed', startedAt: '2026-12-22T00:00:00Z', endedAt: '2026-12-22T00:00:10Z' }],
    });

    render(
      <AnalysisOverviewCard
        deliverables={[
          { id: 'a1', filename: 'deg_results.csv', size: '2 KB', type: 'data', path: 'results/deg_results.csv', generatedAt: '2026-12-22T00:00:05Z' },
        ]}
      />,
    );

    const checklist = screen.getByTestId('overview-deliverables-checklist');
    expect(checklist).toHaveTextContent('deg_results.csv');
    expect(checklist).toHaveTextContent('volcano.png');
    expect(checklist).not.toHaveTextContent('counts.csv');
    expect(checklist).not.toHaveTextContent('metadata.csv');
  });

  it('filters uploaded input filenames before applying the 6-deliverable cap', () => {
    useOmicsStore.setState({
      messages: [
        {
          id: 'm1',
          role: 'user',
          content: '请用 counts.csv 和 metadata.csv 生成 out1.csv out2.csv out3.csv out4.csv out5.csv out6.csv',
          createdAt: '2026-12-22T00:00:00Z',
        },
      ],
      cloudFiles: [
        { id: 'f1', filename: 'counts.csv', size: '1 KB', type: 'data', path: 'uploads/counts.csv', generatedAt: '2026-12-22T00:00:00Z' },
        { id: 'f2', filename: 'metadata.csv', size: '200 B', type: 'data', path: 'uploads/metadata.csv', generatedAt: '2026-12-22T00:00:00Z' },
      ],
      runs: [{ id: 'r1', status: 'completed', startedAt: '2026-12-22T00:00:00Z', endedAt: '2026-12-22T00:00:10Z' }],
    });

    render(<AnalysisOverviewCard deliverables={[]} />);
    const checklist = screen.getByTestId('overview-deliverables-checklist');
    expect(checklist).toHaveTextContent('out5.csv');
    expect(checklist).toHaveTextContent('out6.csv');
    expect(checklist).not.toHaveTextContent('counts.csv');
  });
});
