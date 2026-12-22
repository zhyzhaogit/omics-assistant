import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { TaskInspector } from './TaskInspector';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import * as zipMod from '../../lib/zip';

describe('TaskInspector', () => {
  const originalPreviewArtifact = useOmicsStore.getState().previewArtifact;
  const originalFocusPlanStep = useOmicsStore.getState().focusPlanStep;

  beforeEach(() => {
    useUiStore.setState({
      layoutConfig: { todo: true, results: true, notes: true, compute: true },
      rightInspectorWidth: 300,
      dockedTabs: [],
      activeDockedTabId: null,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'sess-1',
      activeProjectId: 'proj-1',
      planSteps: [
        { id: 'todo-run-1-0', description: 'QC counts', status: 'completed' },
        { id: 'todo-run-1-1', description: 'Fit DESeq2', status: 'in_progress' },
      ],
      artifacts: [
        {
          id: 'art-1',
          filename: 'de_genes.csv',
          path: 'results/de_genes.csv',
          size: '4 KB',
          sizeBytes: 4096,
          type: 'data',
          generatedAt: '10:02',
        },
        {
          id: 'art-2',
          filename: 'volcano.png',
          path: 'results/volcano.png',
          size: '10 KB',
          sizeBytes: 10240,
          type: 'image',
          generatedAt: '10:03',
        },
      ],
      cloudFiles: [],
      runs: [{ id: 'run-1', status: 'in_progress', startedAt: '2026-12-21T10:00:00Z', errorSummary: null }],
      capabilities: {
        executor: {
          languages: [{ id: 'python', available: true }],
          profiles: [{ id: 'default', language: 'python', available: true, default: true, packages: ['numpy'] }],
        },
      },
      telemetryByRun: {},
      isExportingDossier: false,
      previewArtifact: vi.fn().mockResolvedValue(undefined),
      focusPlanStep: vi.fn(),
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({
      previewArtifact: originalPreviewArtifact,
      focusPlanStep: originalFocusPlanStep,
    });
  });

  it('renders Todo, Results, and Compute panels and opens docked tabs on artifact click', async () => {
    const user = userEvent.setup();
    const onLocateTrace = vi.fn();

    render(<TaskInspector sessionTitle="DEG Task" traces={[]} onLocateTrace={onLocateTrace} />);

    expect(document.getElementById('right-pane')).not.toBeNull();
    expect(document.getElementById('plan-list')).toHaveTextContent('QC counts');
    expect(document.getElementById('plan-list')).toHaveTextContent('Fit DESeq2');

    const rows = screen.getAllByTestId('artifact-row');
    expect(rows).toHaveLength(2);
    await user.click(screen.getAllByTestId('artifact-preview-button')[0]);
    expect(useUiStore.getState().dockedTabs.some((t) => t.id === 'artifact:art-1' || t.id === 'artifact:art-2')).toBe(true);

    // Filter results narrows displayed rows
    const filterInput = screen.getByPlaceholderText(/筛选|Filter/i);
    await user.type(filterInput, 'volcano');
    expect(screen.getAllByTestId('artifact-row')).toHaveLength(1);
    expect(screen.getByText('volcano.png')).toBeInTheDocument();
  });

  it('supports multi-select bulk ZIP download via fetchAndDownloadArtifactsZip', async () => {
    const user = userEvent.setup();
    const zipSpy = vi.spyOn(zipMod, 'fetchAndDownloadArtifactsZip').mockResolvedValue({
      fileCount: 1,
      totalBytes: 4096,
      zipFilename: 'selected.zip',
    });

    render(<TaskInspector sessionTitle="DEG Task" traces={[]} />);

    const selectBtn = screen.getByRole('checkbox', { name: /选择.*de_genes\.csv|Select.*de_genes\.csv/i });
    expect(selectBtn).toHaveAttribute('aria-checked', 'false');
    await user.click(selectBtn);
    expect(selectBtn).toHaveAttribute('aria-checked', 'true');
    const selectedZipBtn = screen.getByTitle(/下载选中|Download selected|ZIP/i);
    await user.click(selectedZipBtn);

    expect(zipSpy).toHaveBeenCalledOnce();
  });

  it('keeps #right-pane vertically scrollable, enforces a Results height floor, and does not clip header popovers when Results collapses', async () => {
    const user = userEvent.setup();
    render(<TaskInspector sessionTitle="DEG Task" traces={[]} />);

    const rightPane = document.getElementById('right-pane');
    const artifactTree = document.getElementById('artifact-tree');
    expect(rightPane?.className).toContain('overflow-y-auto');
    expect(artifactTree?.className).toContain('min-h-[260px]');
    expect(artifactTree?.className).not.toContain('overflow-hidden');

    // Collapse Results: switches to shrink-0 (no dead void) and Sort/Download menus still open cleanly
    await user.click(within(artifactTree!).getByRole('button', { name: '文件与结果' }));
    expect(artifactTree?.className).toContain('shrink-0');
    expect(artifactTree?.className).not.toContain('min-h-[260px]');

    await user.click(within(artifactTree!).getByRole('button', { name: /排序方式|Sort by/i }));
    expect(within(artifactTree!).getByRole('button', { name: /大小|Size/i })).toBeInTheDocument();

    // Notes defaults to collapsed when empty so Results keeps vertical room
    const notesSection = screen.getByTestId('inspector-notes-section');
    expect(notesSection.querySelector('textarea')).toBeNull();
  });
});
