import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ArtifactPreviewPanel, ArtifactTree, classifyArtifactTier } from './ArtifactTree';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { fusionClient } from '../../api/fusionClient';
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
  it('keeps replay access and hides ZIP export button until artifacts exist', () => {
    useOmicsStore.setState({
      activeSessionId: 'session-actions',
      artifacts: [],
      replayUrl: null,
      isExportingDossier: false,
    });

    render(<ArtifactTree />);
    expect(screen.getByRole('button', { name: '复现' })).toBeInTheDocument();
    expect(screen.queryByText('导出卷宗')).not.toBeInTheDocument();
    expect(screen.queryByTestId('export-dossier-button')).not.toBeInTheDocument();
  });

  it('triggers dossier ZIP export when artifacts are present', async () => {
    const originalExport = useOmicsStore.getState().exportDossier;
    const exportDossier = vi.fn().mockResolvedValue(true);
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

describe('ArtifactTree 3-tier unification and directory tree toggle (P1-2)', () => {
  const originalPreviewArtifact = useOmicsStore.getState().previewArtifact;
  const originalPreviewCloudFile = useOmicsStore.getState().previewCloudFile;
  const originalDeleteCloudFile = useOmicsStore.getState().deleteCloudFile;
  const originalUploadCloudFiles = useOmicsStore.getState().uploadCloudFiles;

  afterEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      previewArtifact: originalPreviewArtifact,
      previewCloudFile: originalPreviewCloudFile,
      deleteCloudFile: originalDeleteCloudFile,
      uploadCloudFiles: originalUploadCloudFiles,
      cloudFiles: [],
      artifacts: [],
    });
    useUiStore.setState({ dialog: null, toasts: [] });
  });

  it('classifies deliverables vs intermediates reliably', () => {
    expect(classifyArtifactTier({ filename: 'volcano.png', path: 'results/volcano.png' })).toBe('deliverable');
    expect(classifyArtifactTier({ filename: 'de_genes.csv', path: `.artifacts/run-1/${'d'.repeat(64)}/results/de_genes.csv` })).toBe('deliverable');
    expect(classifyArtifactTier({ filename: 'deseq2.log', path: 'logs/deseq2.log' })).toBe('intermediate');
    expect(classifyArtifactTier({ filename: 'tmp_counts.csv', path: 'tmp/tmp_counts.csv' })).toBe('intermediate');
  });

  it('displays Inputs (upload/preview/download/delete), Deliverables, and collapsed-by-default Intermediates', async () => {
    const user = userEvent.setup();
    const previewCloudFile = vi.fn().mockResolvedValue(undefined);
    const deleteCloudFile = vi.fn().mockResolvedValue(true);
    const uploadCloudFiles = vi.fn().mockResolvedValue(true);
    const digest = 'e'.repeat(64);

    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-tiers',
      cloudFiles: [
        {
          id: 'file-in-1',
          filename: 'counts.csv',
          size: '15 KB',
          type: 'data',
          generatedAt: '10:00',
          path: 'uploads/counts.csv',
        },
      ],
      artifacts: [
        {
          id: 'artifact-del-1',
          filename: 'volcano.png',
          size: '42 KB',
          type: 'image',
          generatedAt: '10:02',
          path: `.artifacts/run-1/${digest}/plots/volcano.png`,
          sha256: digest,
        },
        {
          id: 'artifact-int-1',
          filename: 'run.log',
          size: '2 KB',
          type: 'data',
          generatedAt: '10:01',
          path: `.artifacts/run-1/${digest}/logs/run.log`,
        },
      ],
      previewCloudFile,
      deleteCloudFile,
      uploadCloudFiles,
    });

    render(<ArtifactTree />);

    // Tier 1: Inputs
    const inputsTier = screen.getByTestId('tier-inputs');
    expect(within(inputsTier).getByText('counts.csv')).toBeVisible();
    const downloadLink = within(inputsTier).getByRole('link', { name: '下载 counts.csv' });
    expect(downloadLink).toHaveAttribute('href', '/api/v1/sessions/session-tiers/files/file-in-1/content');

    await user.click(within(inputsTier).getByText('counts.csv'));
    expect(previewCloudFile).toHaveBeenCalledWith('file-in-1');

    // Delete opens confirm dialog
    await user.click(within(inputsTier).getByRole('button', { name: '删除文件 counts.csv' }));
    const dialog = useUiStore.getState().dialog;
    expect(dialog?.kind).toBe('confirm');
    dialog?.onConfirm();
    expect(deleteCloudFile).toHaveBeenCalledWith('file-in-1');

    // Tier 2: Verified Deliverables
    const deliverablesTier = screen.getByTestId('tier-deliverables');
    expect(within(deliverablesTier).getByText('volcano.png')).toBeVisible();
    expect(within(deliverablesTier).queryByText('run.log')).not.toBeInTheDocument();

    // Tier 3: Intermediates collapsed by default, then expands on toggle
    const intermediatesTier = screen.getByTestId('tier-intermediates');
    expect(within(intermediatesTier).queryByText('run.log')).not.toBeInTheDocument();
    await user.click(screen.getByTestId('intermediates-toggle'));
    expect(within(intermediatesTier).getByText('run.log')).toBeVisible();
  });

  it('fetches /artifacts/tree when toggling to directory tree view and previews files on click', async () => {
    const user = userEvent.setup();
    const previewArtifact = vi.fn().mockResolvedValue(undefined);
    const digest = 'f'.repeat(64);
    const treeSpy = vi.spyOn(fusionClient, 'getArtifactTree').mockResolvedValue([
      {
        type: 'directory',
        name: '.artifacts',
        path: '.artifacts',
        children: [
          {
            type: 'directory',
            name: 'run-tree',
            path: '.artifacts/run-tree',
            children: [
              {
                type: 'directory',
                name: digest,
                path: `.artifacts/run-tree/${digest}`,
                children: [
                  {
                    type: 'directory',
                    name: 'figures',
                    path: `.artifacts/run-tree/${digest}/figures`,
                    children: [
                      {
                        type: 'file',
                        id: 'artifact-fig-1',
                        name: 'heatmap.png',
                        path: `.artifacts/run-tree/${digest}/figures/heatmap.png`,
                        mime_type: 'image/png',
                        size_bytes: 2048,
                        sha256: digest,
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ]);

    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-tree',
      artifacts: [
        {
          id: 'artifact-fig-1',
          filename: 'heatmap.png',
          size: '2 KB',
          type: 'image',
          generatedAt: '10:05',
          path: `.artifacts/run-tree/${digest}/figures/heatmap.png`,
          sha256: digest,
        },
      ],
      previewArtifact,
    });

    render(<ArtifactTree />);
    await user.click(screen.getByTestId('artifact-view-tree'));

    expect(treeSpy).toHaveBeenCalledWith('session-tree');
    expect(await screen.findByText('figures')).toBeVisible();
    const fileItem = await screen.findByText('heatmap.png');
    await user.click(fileItem);
    expect(previewArtifact).toHaveBeenCalledWith('artifact-fig-1');
  });

  it('shows dynamic AnalysisOverviewCard for public API tasks, tracks requested deliverables, and collapses empty inputs', async () => {
    const user = userEvent.setup();
    const previewArtifact = vi.fn().mockResolvedValue(undefined);
    const digest = 'a'.repeat(64);

    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-public-api',
      isStreaming: true,
      cloudFiles: [],
      messages: [
        {
          id: 'u-1',
          role: 'user',
          content: '请直接调用 cBioPortal 公开 API 获取 TCGA-LUAD 数据，输出 km_tp53.png 和 luad_driver_mutations.csv',
          createdAt: '2026-12-21T10:00:00Z',
        },
      ],
      runs: [
        {
          id: 'run-luad',
          status: 'in_progress',
          startedAt: '2026-12-21T10:00:01Z',
          errorSummary: null,
        },
      ],
      activeRunId: 'run-luad',
      artifacts: [
        {
          id: 'artifact-csv-1',
          filename: 'luad_driver_mutations.csv',
          size: '34 KB',
          type: 'data',
          generatedAt: '10:02',
          path: `.artifacts/run-luad/${digest}/luad_driver_mutations.csv`,
          sha256: digest,
        },
      ],
      previewArtifact,
    });

    render(<ArtifactTree />);

    const overview = screen.getByTestId('analysis-overview-card');
    expect(overview).toHaveTextContent('分析概览');
    expect(overview).toHaveTextContent('公开 API · cBioPortal / TCGA');
    expect(overview).toHaveTextContent('1/2');

    const checklist = screen.getByTestId('overview-deliverables-checklist');
    expect(within(checklist).getByText('luad_driver_mutations.csv')).toBeVisible();
    expect(within(checklist).getByText('已生成')).toBeVisible();
    expect(within(checklist).getByText('km_tp53.png')).toBeVisible();
    expect(within(checklist).getByText('待生成')).toBeVisible();

    await user.click(within(checklist).getByRole('button', { name: 'luad_driver_mutations.csv' }));
    expect(previewArtifact).toHaveBeenCalledWith('artifact-csv-1');

    // Empty inputs tier auto-collapses when session uses public APIs with 0 uploaded files
    const inputsTier = screen.getByTestId('tier-inputs');
    expect(within(inputsTier).queryByText(/暂无上传数据/)).not.toBeInTheDocument();
  });

  it('shows error toasts and never success/info toasts when upload, delete, or export fails', async () => {
    const user = userEvent.setup();
    const deleteCloudFile = vi.fn().mockResolvedValue(false);
    const uploadCloudFiles = vi.fn().mockResolvedValue(false);
    const exportDossier = vi.fn().mockResolvedValue(false);
    const originalExport = useOmicsStore.getState().exportDossier;
    const digest = 'f'.repeat(64);

    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-fail',
      cloudFiles: [
        {
          id: 'file-fail-1',
          filename: 'counts.csv',
          size: '1 KB',
          type: 'data',
          generatedAt: '10:00',
          path: 'uploads/counts.csv',
        },
      ],
      artifacts: [
        {
          id: 'artifact-fail-1',
          filename: 'de.csv',
          size: '1 KB',
          type: 'data',
          generatedAt: '10:01',
          path: `.artifacts/run-fail/${digest}/de.csv`,
          sha256: digest,
        },
      ],
      deleteCloudFile,
      uploadCloudFiles,
      exportDossier,
      isExportingDossier: false,
    });

    try {
      render(<ArtifactTree />);
      await user.click(screen.getByTestId('export-dossier-button'));
      await user.click(within(screen.getByTestId('tier-inputs')).getByRole('button', { name: '删除文件 counts.csv' }));
      useUiStore.getState().dialog?.onConfirm?.();

      const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
      const sampleFile = new File(['a,b\n1,2\n'], 'bad.csv', { type: 'text/csv' });
      fireEvent.change(fileInput, { target: { files: [sampleFile] } });

      await vi.waitFor(() => {
        const toasts = useUiStore.getState().toasts;
        expect(toasts.filter((item) => item.variant === 'error')).toHaveLength(3);
      });
      const toasts = useUiStore.getState().toasts;
      expect(toasts.some((item) => item.variant === 'success' || item.variant === 'info')).toBe(false);
    } finally {
      useOmicsStore.setState({ exportDossier: originalExport });
    }
  });
});
