import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ArtifactPreviewPanel, ArtifactTree } from './ArtifactTree';
import { useOmicsStore } from '../../store/useOmicsStore';

describe('ArtifactTree core result actions', () => {
  it('keeps replay access without rendering the retired dossier export control', () => {
    useOmicsStore.setState({
      artifacts: [],
      replayUrl: null,
    });

    render(<ArtifactTree />);
    expect(screen.getByRole('button', { name: '复现' })).toBeInTheDocument();
    expect(screen.queryByText('导出卷宗')).not.toBeInTheDocument();
  });

  it('keeps a clear partial-preview warning in volcano mode', async () => {
    const user = userEvent.setup();
    render(
      <ArtifactPreviewPanel
        preview={{
          kind: 'table',
          name: 'de.csv',
          columns: ['gene', 'log2FoldChange', 'padj'],
          rows: [['GENE1', '2.0', '0.01']],
          truncated: true,
        }}
      />,
    );
    await user.click(screen.getByRole('button', { name: '交互火山图' }));
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('仅基于当前预览');
    expect(screen.getByTestId('chart-preview-truncated-warning')).toHaveTextContent('不能代表完整结果');
  });

  it('distinguishes same-name files by source and run while preserving exact-ID actions', () => {
    const preview = vi.fn().mockResolvedValue(undefined);
    const previousPreview = useOmicsStore.getState().previewArtifact;
    const digest = 'a'.repeat(64);
    const artifacts = [
      { id: 'artifact-rna', filename: 'summary.csv', path: `.artifacts/run-rna/${digest}/results/rna/summary.csv`,
        size: '1 B', type: 'data' as const, generatedAt: '12:00' },
      { id: 'artifact-metabolomics', filename: 'summary.csv', path: `.artifacts/run-metabolomics/${digest}/results/metabolomics/summary.csv`,
        size: '1 B', type: 'data' as const, generatedAt: '12:00' },
    ];
    useOmicsStore.setState({ artifacts, activeSessionId: 'session-links', replayUrl: null, previewArtifact: preview });
    try {
      render(<ArtifactTree />);
      const rows = screen.getAllByTestId('artifact-row');
      for (const [index, source, run] of [
        [0, 'results/rna/summary.csv', 'run-rna'],
        [1, 'results/metabolomics/summary.csv', 'run-metabolomics'],
      ] as const) {
        expect(within(rows[index]).getByText(source)).toBeVisible();
        expect(within(rows[index]).getByTitle(run)).toHaveTextContent(run.slice(0, 12));
        expect(rows[index]).not.toHaveTextContent('.artifacts/');
        expect(rows[index]).not.toHaveTextContent(digest);
        expect(within(rows[index]).getByRole('link', { name: '下载 summary.csv' })).toHaveAttribute(
          'href', `/chat/sessions/session-links/artifacts/${artifacts[index].id}/content`,
        );
        fireEvent.click(within(rows[index]).getByTestId('artifact-preview-button'));
        expect(preview).toHaveBeenLastCalledWith(artifacts[index].id);
      }
    } finally {
      useOmicsStore.setState({ previewArtifact: previousPreview });
    }
  });
});
