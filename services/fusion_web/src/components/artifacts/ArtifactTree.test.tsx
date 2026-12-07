import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ArtifactPreviewPanel, ArtifactTree } from './ArtifactTree';
import { useOmicsStore } from '../../store/useOmicsStore';
import { handleArtifactCreated } from '../../store/reducers/artifactReducer';

describe('ArtifactTree action isolation', () => {
  const originalPreview = useOmicsStore.getState().previewArtifact;
  const preview = vi.fn().mockResolvedValue(undefined);
  const digest = 'b'.repeat(64);
  const artifacts = handleArtifactCreated([], {
    type: 'artifact_created', run_id: 'run-actions', metadata: {
      id: 'artifact-actions', name: 'results.csv',
      path: `.artifacts/run-actions/${digest}/results/results.csv`, sha256: digest,
    },
  });

  beforeEach(() => {
    preview.mockClear();
    useOmicsStore.setState({
      locale: 'zh', activeSessionId: 'session-actions', artifacts,
      previewArtifact: preview, replayUrl: null,
    });
  });

  afterEach(() => useOmicsStore.setState({ previewArtifact: originalPreview }));

  it('previews a row exactly once by its artifact ID', async () => {
    render(<ArtifactTree />);
    await userEvent.setup().click(screen.getByText('results.csv'));
    expect(preview).toHaveBeenCalledExactlyOnceWith('artifact-actions');
  });

  it.each(['click', 'Enter', 'Space'] as const)('previews exactly once when activating the eye with %s', async (activation) => {
    const user = userEvent.setup();
    render(<ArtifactTree />);
    const button = screen.getByRole('button', { name: '预览 results.csv' });
    if (activation === 'click') {
      await user.click(button);
    } else {
      button.focus();
      await user.keyboard(activation === 'Enter' ? '{Enter}' : ' ');
    }
    expect(preview).toHaveBeenCalledExactlyOnceWith('artifact-actions');
  });

  it('keeps native exact-ID downloading without also opening a preview', async () => {
    render(<ArtifactTree />);
    const link = screen.getByRole('link', { name: '下载 results.csv' });
    expect(link).toHaveAttribute('href', '/api/v1/sessions/session-actions/artifacts/artifact-actions/content');
    expect(link).toHaveAttribute('download');
    // Avoid jsdom navigation, but preserve bubbling to expose any unwanted preview.
    link.addEventListener('click', (event) => event.preventDefault(), { once: true });
    await userEvent.setup().click(link);
    expect(preview).not.toHaveBeenCalled();
  });

  it.each(['missing-session', 'unregistered-file'] as const)('disables an unavailable download for %s', async (reason) => {
    useOmicsStore.setState(reason === 'missing-session'
      ? { activeSessionId: '' }
      : { artifacts: [{ ...artifacts[0], id: 'unregistered-file' }] });
    render(<ArtifactTree />);
    const button = screen.getByRole('button', { name: '下载 results.csv' });
    expect(button).toBeDisabled();
    await userEvent.setup().click(button);
    expect(preview).not.toHaveBeenCalled();
  });

  it('shows the server-provided streamed fingerprint before any refresh', () => {
    render(<ArtifactTree />);
    expect(screen.getByTestId('artifact-sha256')).toHaveTextContent(`sha256:${digest.slice(0, 7)}`);
    expect(screen.getByTestId('artifact-sha256')).toHaveAttribute('title', `SHA-256: ${digest}`);
  });
});

describe('ArtifactTree core result actions', () => {
  it('keeps replay access without rendering the retired dossier export control and disables ZIP export when empty', () => {
    useOmicsStore.setState({
      activeSessionId: 'session-actions',
      artifacts: [],
      replayUrl: null,
      isExportingDossier: false,
    });

    render(<ArtifactTree />);
    expect(screen.getByRole('button', { name: '复现' })).toBeInTheDocument();
    expect(screen.queryByText('导出卷宗')).not.toBeInTheDocument();
    expect(screen.getByTestId('export-dossier-button')).toBeDisabled();
    expect(screen.getByTestId('export-dossier-button')).toHaveTextContent('打包归档');
  });

  it('triggers dossier ZIP export when artifacts are present', async () => {
    const originalExport = useOmicsStore.getState().exportDossier;
    const exportDossier = vi.fn().mockResolvedValue(undefined);
    const digest = 'c'.repeat(64);
    const artifacts = handleArtifactCreated([], {
      type: 'artifact_created',
      run_id: 'run-export',
      metadata: {
        id: 'artifact-export',
        name: 'de.csv',
        path: `.artifacts/run-export/${digest}/results/de.csv`,
        sha256: digest,
      },
    });
    useOmicsStore.setState({
      activeSessionId: 'session-export',
      artifacts,
      isExportingDossier: false,
      exportDossier,
    });

    try {
      render(<ArtifactTree />);
      const button = screen.getByTestId('export-dossier-button');
      expect(button).toBeEnabled();
      await userEvent.setup().click(button);
      expect(exportDossier).toHaveBeenCalledOnce();
    } finally {
      useOmicsStore.setState({ exportDossier: originalExport });
    }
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
          'href', `/api/v1/sessions/session-links/artifacts/${artifacts[index].id}/content`,
        );
        fireEvent.click(within(rows[index]).getByTestId('artifact-preview-button'));
        expect(preview).toHaveBeenLastCalledWith(artifacts[index].id);
      }
    } finally {
      useOmicsStore.setState({ previewArtifact: previousPreview });
    }
  });
});
