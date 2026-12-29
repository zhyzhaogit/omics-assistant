import { beforeEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AnalysisOverviewCard } from './AnalysisOverviewCard';
import { mapRun } from '../../store/storeHelpers';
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

  it('counts zero outputs when the assistant asks for a missing input', () => {
    useOmicsStore.setState({
      runs: [{ id: 'current', status: 'completed' }],
      messages: [
        {
          id: 'request',
          role: 'user',
          runId: 'current',
          content:
            '请计算 absent.csv 的 value 列均值。若找不到文件，只回复‘文件缺失，请上传 absent.csv’，不要生成文件或提供估算。',
        },
        { id: 'reply', role: 'assistant', runId: 'current', content: '文件缺失，请上传 absent.csv' },
      ],
    });
    render(<AnalysisOverviewCard deliverables={[]} />);
    expect(screen.getByText('0')).toBeVisible();
    expect(screen.queryByText(/0\/1|目标交付清单/)).toBeNull();
    expect(screen.getByText('提及的文件')).toBeVisible();
    expect(screen.getByText('本次结果中未找到')).toBeVisible();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('uses the run inputs even after the user adds a draft or removes an upload', () => {
    useOmicsStore.setState({
      runs: [
        mapRun({
          id: 'current',
          session_id: 'session',
          status: 'completed',
          metadata: { input_context: { inputs: [{ path: 'uploads/counts.csv' }] } },
        }),
      ],
      messages: [
        { id: 'm', role: 'user', runId: 'current', content: '从 counts.csv 导出 results/counts.csv 和 draft.csv' },
      ],
      cloudFiles: [
        { id: 'draft', filename: 'draft.csv', path: 'uploads/draft.csv', type: 'data', size: '5 B', generatedAt: '' },
      ],
    });
    render(<AnalysisOverviewCard deliverables={[]} />);
    expect(screen.getByText('本次输入 · 1 个文件')).toBeVisible();
    expect(screen.queryByText('counts.csv')).toBeNull();
    expect(screen.getByText('results/counts.csv')).toBeVisible();
    expect(screen.getByText('draft.csv')).toBeVisible();
  });

  it('does not assign subsequently uploaded files to a run with no inputs', () => {
    useOmicsStore.setState({
      locale: 'en',
      runs: [
        mapRun({
          id: 'no-inputs',
          session_id: 'session',
          status: 'completed',
          metadata: { input_context: { inputs: [] } },
        }),
      ],
      messages: [{ id: 'm', role: 'user', runId: 'no-inputs', content: 'Read absent.csv' }],
      cloudFiles: [
        { id: 'f', filename: 'absent.csv', path: 'uploads/absent.csv', type: 'data', size: '8 B', generatedAt: '' },
      ],
    });
    render(<AnalysisOverviewCard deliverables={[]} />);
    expect(screen.getByText('Unconfirmed')).toBeVisible();
    expect(screen.getByText('absent.csv')).toBeVisible();
    expect(screen.queryByText(/Session files/)).toBeNull();
  });

  it('scopes sources, mentions and outputs to the active run', () => {
    useOmicsStore.setState({
      runs: [
        { id: 'old', status: 'completed' },
        { id: 'current', status: 'in_progress' },
      ],
      activeRunId: 'current',
      isStreaming: true,
      messages: [
        { id: 'previous', role: 'user', runId: 'old', content: 'TCGA history.csv' },
        { id: 'new', role: 'user', runId: 'current', content: 'table.csv' },
      ],
    });
    render(
      <AnalysisOverviewCard
        deliverables={['old', 'current'].map((id) => ({
          id,
          filename: id === 'old' ? 'table.csv' : 'extra.csv',
          path: `.artifacts/${id}/${'a'.repeat(64)}/${id === 'old' ? 'table.csv' : 'extra.csv'}`,
          size: '1 KB',
          type: 'data',
          generatedAt: '',
        }))}
      />,
    );
    expect(screen.queryByText(/history.csv|TCGA/)).toBeNull();
    expect(screen.getByText('1')).toBeVisible();
    expect(screen.getByText('table.csv')).toBeVisible();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('keeps ambiguous mentions inert while matching an exact relative path', () => {
    useOmicsStore.setState({
      runs: [{ id: 'current', status: 'completed' }],
      messages: [{ id: 'm', role: 'user', runId: 'current', content: 'table.csv ./two/table.csv' }],
    });
    render(
      <AnalysisOverviewCard
        deliverables={['one', 'two'].map((id) => ({
          id,
          filename: 'table.csv',
          path: `.artifacts/current/${'a'.repeat(64)}/${id}/table.csv`,
          size: '1 KB',
          type: 'data',
          generatedAt: '',
        }))}
      />,
    );
    expect(screen.getByText('2')).toBeVisible();
    expect(screen.getByText('同名文件')).toBeVisible();
    expect(screen.getByRole('button')).toHaveTextContent('./two/table.csv');
  });

  it('labels a failed synthetic run and excludes previous and empty outputs', () => {
    useOmicsStore.setState({
      locale: 'en',
      messages: [{ id: 'm1', role: 'user', content: 'Report results.csv and plot.png' }],
      runs: [mapRun({ id: 'current', session_id: 'session', status: 'failed', metadata: { use_demo_cohort: true } })],
    });
    render(
      <AnalysisOverviewCard
        deliverables={[
          {
            id: 'a1',
            filename: 'results.csv',
            size: '2 KB',
            type: 'data',
            generatedAt: '',
            path: `.artifacts/old/${'a'.repeat(64)}/results.csv`,
          },
          { id: 'a2', filename: 'plot.png', size: '0 B', type: 'image', generatedAt: '', sizeBytes: 0 },
        ]}
      />,
    );
    expect(screen.getByText('Synthetic demo')).toBeVisible();
    expect(screen.getByText('Failed')).toBeVisible();
    expect(screen.getByText('0')).toBeVisible();
    expect(screen.getByText('Mentioned files')).toBeVisible();
    expect(screen.getAllByText('Not found in this run')).toHaveLength(2);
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
        {
          id: 'f1',
          filename: 'counts.csv',
          size: '1 KB',
          type: 'data',
          path: 'uploads/counts.csv',
          generatedAt: '2026-12-22T00:00:00Z',
        },
        {
          id: 'f2',
          filename: 'metadata.csv',
          size: '200 B',
          type: 'data',
          path: 'uploads/metadata.csv',
          generatedAt: '2026-12-22T00:00:00Z',
        },
      ],
      runs: [{ id: 'r1', status: 'completed', startedAt: '2026-12-22T00:00:00Z', endedAt: '2026-12-22T00:00:10Z' }],
    });

    render(
      <AnalysisOverviewCard
        deliverables={[
          {
            id: 'a1',
            filename: 'deg_results.csv',
            size: '2 KB',
            type: 'data',
            path: 'results/deg_results.csv',
            generatedAt: '2026-12-22T00:00:05Z',
          },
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
        {
          id: 'f1',
          filename: 'counts.csv',
          size: '1 KB',
          type: 'data',
          path: 'uploads/counts.csv',
          generatedAt: '2026-12-22T00:00:00Z',
        },
        {
          id: 'f2',
          filename: 'metadata.csv',
          size: '200 B',
          type: 'data',
          path: 'uploads/metadata.csv',
          generatedAt: '2026-12-22T00:00:00Z',
        },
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
