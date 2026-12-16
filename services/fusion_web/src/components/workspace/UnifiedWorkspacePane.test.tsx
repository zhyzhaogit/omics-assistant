import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { UnifiedWorkspacePane } from './UnifiedWorkspacePane';
import { requestOpenScientificReport } from '../governance/GovernanceCaveatBanner';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

describe('UnifiedWorkspacePane', () => {
  const originalPreviewArtifact = useOmicsStore.getState().previewArtifact;
  const originalPreviewCloudFile = useOmicsStore.getState().previewCloudFile;
  const originalClearPreview = useOmicsStore.getState().clearArtifactPreview;
  const originalFocusPlanStep = useOmicsStore.getState().focusPlanStep;
  const originalLoadScientificReport = useOmicsStore.getState().loadScientificReport;

  beforeEach(() => {
    useUiStore.setState({
      rightTab: 'files',
      isMobileWorkspaceOpen: false,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-1',
      cloudFiles: [
        {
          id: 'file-1',
          filename: 'counts.csv',
          size: '12 KB',
          type: 'data',
          generatedAt: '10:00',
          path: 'uploads/counts.csv',
        },
      ],
      artifacts: [
        {
          id: 'artifact-1',
          filename: 'de_results.csv',
          size: '8 KB',
          type: 'data',
          generatedAt: '10:05',
          path: `.artifacts/run-abc/${'a'.repeat(64)}/results/de_results.csv`,
          sha256: 'a'.repeat(64),
        },
      ],
      planSteps: [
        { id: 'run-abc:step-1', description: 'Run DESeq2 differential analysis', status: 'completed' },
      ],
      traces: [
        {
          id: 'trace-1',
          stepId: 'step-deseq2',
          runId: 'run-abc',
          title: 'DESeq2',
          status: 'completed',
          duration: '3.2s',
          details: 'Generated de_results.csv',
        },
      ],
      artifactPreview: { kind: 'empty' },
      governance: null,
      scientificReport: null,
      runs: [],
      activeRunId: null,
    });
  });

  afterEach(() => {
    useOmicsStore.setState({
      previewArtifact: originalPreviewArtifact,
      previewCloudFile: originalPreviewCloudFile,
      clearArtifactPreview: originalClearPreview,
      focusPlanStep: originalFocusPlanStep,
      loadScientificReport: originalLoadScientificReport,
      governance: null,
      scientificReport: null,
      runs: [],
    });
  });

  it('renders strictly 2 segmented tabs (Files & Artifacts default, Plan & Runs) in list state', () => {
    render(<UnifiedWorkspacePane />);

    const tabs = screen.getAllByRole('tab');
    expect(tabs).toHaveLength(2);
    expect(screen.getByTestId('right-tab-files')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('right-tab-plan')).toHaveAttribute('aria-selected', 'false');
    expect(screen.getByText('counts.csv')).toBeInTheDocument();
    expect(screen.getByText('de_results.csv')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('right-tab-plan'));
    expect(useUiStore.getState().rightTab).toBe('plan');
    expect(screen.getByTestId('right-tab-plan')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Run DESeq2 differential analysis')).toBeInTheDocument();
  });

  it('switches the same right pane into preview mode with back, quick switcher, and locate step', () => {
    const previewArtifact = vi.fn().mockResolvedValue(undefined);
    const previewCloudFile = vi.fn().mockResolvedValue(undefined);

    useOmicsStore.setState({
      previewArtifact,
      previewCloudFile,
      focusedStepId: null,
      artifactPreview: {
        kind: 'table',
        artifactId: 'artifact-1',
        name: 'de_results.csv',
        columns: ['gene', 'log2FoldChange', 'padj'],
        rows: [['TP53', '2.5', '0.001']],
      },
    });

    render(<UnifiedWorkspacePane />);

    expect(screen.getByTestId('unified-workspace-pane')).toHaveAttribute('data-mode', 'preview');
    expect(screen.getByTestId('preview-back-button')).toHaveTextContent('返回列表');
    expect(screen.getByText('TP53')).toBeInTheDocument();

    // Quick switcher lists both artifact and input file and switches cleanly
    const switcher = screen.getByTestId('preview-file-switcher') as HTMLSelectElement;
    expect(switcher.value).toBe('artifact:artifact-1');
    fireEvent.change(switcher, { target: { value: 'file:file-1' } });
    expect(previewCloudFile).toHaveBeenCalledWith('file-1');

    // Locate generating step button focuses the linked trace step via store integration
    fireEvent.click(screen.getByTestId('locate-generating-step-button'));
    expect(useOmicsStore.getState().focusedStepId).toBe('step-deseq2');

    // Back to list clears preview and restores files tab
    fireEvent.click(screen.getByTestId('preview-back-button'));
    expect(useOmicsStore.getState().artifactPreview.kind).toBe('empty');
    expect(useUiStore.getState().rightTab).toBe('files');
  });

  it('prefers focusStepForArtifact when exposed on store', () => {
    const focusStepForArtifact = vi.fn().mockReturnValue('step-from-helper');
    const prevHelper = (useOmicsStore.getState() as unknown as Record<string, unknown>).focusStepForArtifact;
    useOmicsStore.setState({
      focusStepForArtifact,
      artifactPreview: {
        kind: 'image',
        artifactId: 'artifact-1',
        name: 'de_results.csv',
        contentUrl: '/api/v1/sessions/session-1/artifacts/artifact-1/content',
      },
    } as unknown as Partial<ReturnType<typeof useOmicsStore.getState>>);

    try {
      render(<UnifiedWorkspacePane />);
      fireEvent.click(screen.getByTestId('locate-generating-step-button'));
      expect(focusStepForArtifact).toHaveBeenCalledWith({
        id: 'artifact-1',
        filename: 'de_results.csv',
        path: `.artifacts/run-abc/${'a'.repeat(64)}/results/de_results.csv`,
      });
    } finally {
      useOmicsStore.setState({
        focusStepForArtifact: prevHelper,
      } as unknown as Partial<ReturnType<typeof useOmicsStore.getState>>);
    }
  });

  it('provides universal Download, Copy content with toast, and Ask-about-artifact anchor actions in preview header', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    });

    useOmicsStore.setState({
      artifactAnchors: [],
      inputFocusNonce: 0,
      artifactPreview: {
        kind: 'code',
        artifactId: 'artifact-1',
        name: 'de_results.py',
        language: 'python',
        content: 'import pandas as pd\nprint(1)',
      },
    });

    render(<UnifiedWorkspacePane />);

    // Universal Download link
    const downloadLink = screen.getByTestId('preview-download-link');
    expect(downloadLink).toHaveAttribute(
      'href',
      '/api/v1/sessions/session-1/artifacts/artifact-1/content',
    );
    expect(downloadLink).toHaveAttribute('download');

    // Copy content writes text & pushes success toast
    fireEvent.click(screen.getByTestId('preview-copy-button'));
    await vi.waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('import pandas as pd\nprint(1)');
    });
    expect(useUiStore.getState().toasts.some((toast) => toast.variant === 'success')).toBe(true);

    // Ask about this artifact attaches anchor chip and bumps inputFocusNonce
    fireEvent.click(screen.getByTestId('ask-about-artifact-button'));
    expect(useOmicsStore.getState().artifactAnchors).toEqual([
      {
        id: 'artifact-1',
        name: 'de_results.py',
        path: 'results/de_results.csv',
        kind: 'code',
      },
    ]);
    expect(useOmicsStore.getState().inputFocusNonce).toBe(1);
  });

  it('mounts collapsible RunList in Plan & Runs tab and expands on toggle', () => {
    useUiStore.setState({ rightTab: 'plan' });
    useOmicsStore.setState({
      runs: [
        {
          id: 'run-done-1',
          status: 'completed',
          rawStatus: 'completed',
          startedAt: '2026-12-08T10:00:00Z',
          endedAt: '2026-12-08T10:00:18Z',
        },
      ],
    });

    render(<UnifiedWorkspacePane />);

    const toggle = screen.getByTestId('run-list-toggle');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('run-row-run-done-1')).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('run-row-run-done-1')).toBeInTheDocument();
    expect(screen.getByTestId('run-duration-run-done-1')).toHaveTextContent('18s');
  });

  it('does not auto-expand a stale running run when another run is active', () => {
    useUiStore.setState({ rightTab: 'plan' });
    useOmicsStore.setState({
      isStreaming: true,
      activeRunId: 'run-current',
      runs: [
        { id: 'run-stale', status: 'in_progress', rawStatus: 'running', startedAt: '2026-12-16T10:00:00Z' },
        { id: 'run-current', status: 'in_progress', rawStatus: 'running', startedAt: '2026-12-16T10:05:00Z' },
      ],
    });

    render(<UnifiedWorkspacePane />);

    expect(screen.getByTestId('run-list-toggle')).toHaveAttribute('aria-expanded', 'true');
  });

  it('does not auto-expand a stale running run after the active run reaches a terminal state', () => {
    useUiStore.setState({ rightTab: 'plan' });
    useOmicsStore.setState({
      isStreaming: false,
      activeRunId: null,
      runs: [
        { id: 'run-stale', status: 'in_progress', rawStatus: 'running', startedAt: '2026-12-16T10:00:00Z' },
        { id: 'run-current', status: 'failed', rawStatus: 'failed', startedAt: '2026-12-16T10:05:00Z' },
      ],
    });

    render(<UnifiedWorkspacePane />);

    expect(screen.getByTestId('run-list-toggle')).toHaveAttribute('aria-expanded', 'false');
  });

  it('shows conditional Analysis Report & Provenance entry only when governance evidence exists and switches into report mode', () => {
    const loadScientificReport = vi.fn().mockResolvedValue(null);
    useUiStore.setState({ isScientificReportOpen: false, scientificReportRunId: undefined });
    useOmicsStore.setState({ loadScientificReport, governance: null });

    const { rerender } = render(<UnifiedWorkspacePane />);
    // Zero idle noise when no governance evidence exists
    expect(screen.queryByTestId('open-scientific-report-button')).not.toBeInTheDocument();

    act(() => {
      useOmicsStore.setState({
        governance: {
          analysis_run_id: 'run-gov-9',
          contract: { primary_question: 'DEG analysis' },
          manifest: null,
          validation_results: [
            {
              gate_type: 'statistical',
              check_name: 'biological_replication',
              passed: false,
              severity: 'WARN',
              message: 'Low replicate count',
            },
          ],
          claims: [],
        },
      });
    });
    rerender(<UnifiedWorkspacePane />);

    const entryBtn = screen.getByTestId('open-scientific-report-button');
    expect(entryBtn).toHaveTextContent('分析报告与溯源');
    fireEvent.click(entryBtn);

    expect(screen.getByTestId('unified-workspace-pane')).toHaveAttribute('data-mode', 'report');
    expect(screen.getByTestId('scientific-report-panel')).toBeInTheDocument();
    expect(useUiStore.getState().isScientificReportOpen).toBe(true);
    expect(loadScientificReport).toHaveBeenCalledWith('run-gov-9');

    // Back returns to list mode
    fireEvent.click(screen.getByTestId('scientific-report-back-button'));
    expect(screen.getByTestId('right-pane')).toHaveAttribute('data-mode', 'list');
    expect(useUiStore.getState().isScientificReportOpen).toBe(false);

    // Opening via banner custom event switches cleanly to report mode
    act(() => {
      requestOpenScientificReport('run-gov-9');
    });
    rerender(<UnifiedWorkspacePane />);
    expect(screen.getByTestId('unified-workspace-pane')).toHaveAttribute('data-mode', 'report');
  });
});
