import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ApiStatusError, fusionClient } from '../../api/fusionClient';
import { TaskInspector } from './TaskInspector';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import * as zipMod from '../../lib/zip';

function inventorySnapshot(runId: string, directory: string) {
  return {
    id: `artifact-${runId}-${directory}`,
    filename: 'inventory.csv',
    path: `.artifacts/${runId}/${'a'.repeat(64)}/${directory}/inventory.csv`,
    size: '4 KB',
    sizeBytes: 4096,
    type: 'data' as const,
    generatedAt: '10:02',
  };
}

describe('TaskInspector', () => {
  const originalPreviewArtifact = useOmicsStore.getState().previewArtifact;
  const originalFocusPlanStep = useOmicsStore.getState().focusPlanStep;
  const originalAddAnchor = useOmicsStore.getState().addArtifactAnchor;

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
      addArtifactAnchor: originalAddAnchor,
    });
  });

  it('saves inputs and results without replacing project files and names the conflict', async () => {
    const save = vi
      .spyOn(fusionClient, 'saveSessionItemToProject')
      .mockRejectedValue(new ApiStatusError('save', new Response(null, { status: 409 }), 'File already exists'));
    const artifact = { ...useOmicsStore.getState().artifacts[0], id: 'artifact-1' };
    useOmicsStore.setState({
      artifacts: [artifact],
      cloudFiles: [{ ...artifact, id: 'file-1', filename: 'input.csv', path: 'uploads/input.csv' }],
    });
    render(<TaskInspector sessionTitle="DEG Task" traces={[]} />);
    const user = userEvent.setup();
    await user.click(screen.getByTitle('保存到项目空间'));
    await user.click(screen.getByText('输入文件'));
    await user.click(screen.getAllByTitle('保存到项目空间')[1]);
    expect(save.mock.calls).toEqual([
      [
        'proj-1',
        { session_id: 'sess-1', item_id: 'artifact-1', source_kind: 'artifact', category: 'results', overwrite: false },
      ],
      [
        'proj-1',
        { session_id: 'sess-1', item_id: 'file-1', source_kind: 'file', category: 'uploads', overwrite: false },
      ],
    ]);
    expect(useUiStore.getState().toasts.map((toast) => toast.message)).toEqual([
      expect.stringContaining('已存在“de_genes.csv”'),
      expect.stringContaining('已存在“input.csv”'),
    ]);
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
    expect(useUiStore.getState().dockedTabs.some((t) => t.id === 'artifact:art-1' || t.id === 'artifact:art-2')).toBe(
      true,
    );

    // Filter results narrows displayed rows
    const filterInput = screen.getByPlaceholderText(/筛选|Filter/i);
    await user.type(filterInput, 'volcano');
    expect(screen.getAllByTestId('artifact-row')).toHaveLength(1);
    expect(screen.getByText('volcano.png')).toBeInTheDocument();
  });

  it('keeps run labels across filtering and grid view and asks about the exact snapshot', async () => {
    const user = userEvent.setup();
    const first = inventorySnapshot('run-11111111', 'results');
    const second = inventorySnapshot('run-22222222', 'archive');
    const addArtifactAnchor = vi.fn();
    useOmicsStore.setState({ artifacts: [first, second], addArtifactAnchor });
    render(<TaskInspector sessionTitle="Inventory" traces={[]} />);

    const preview = screen.getByRole('button', { name: '预览 inventory.csv #11111111' });
    expect(preview).toHaveTextContent('#11111111');
    expect(preview).toHaveAttribute('title', 'results/inventory.csv #11111111');
    expect(screen.getByRole('checkbox', { name: '选择文件 inventory.csv #22222222' })).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText('筛选文件…'), 'archive/');
    expect(screen.getAllByTestId('artifact-row')).toHaveLength(1);
    expect(screen.getByText('#22222222')).toHaveAttribute('title', 'run-22222222');
    await user.click(screen.getByTitle('追问此文件'));
    expect(addArtifactAnchor).toHaveBeenCalledWith(
      expect.objectContaining({ id: second.id, name: second.filename, path: second.path }),
    );

    await user.click(screen.getByTitle('分栏视图'));
    const gridPreview = screen.getByRole('button', { name: '预览 inventory.csv #22222222' });
    expect(gridPreview).toHaveTextContent('#22222222');
    expect(gridPreview).toHaveAttribute('title', 'archive/inventory.csv #22222222');
    await user.click(gridPreview);
    expect(useUiStore.getState().dockedTabs).toEqual([
      expect.objectContaining({ artifactId: second.id, title: second.filename, path: second.path }),
    ]);
  });

  it('uses full run directories only for paths shared by different runs in the selected ZIP', async () => {
    const user = userEvent.setup();
    const first = inventorySnapshot('run-long-11111111', 'results');
    const second = inventorySnapshot('run-long-22222222', 'results');
    const other = inventorySnapshot('run-long-33333333', 'archive');
    useOmicsStore.setState({ artifacts: [first, second, other] });
    const zip = vi.spyOn(zipMod, 'fetchAndDownloadArtifactsZip').mockResolvedValue({
      fileCount: 1,
      totalBytes: 4096,
      zipFilename: 'selected.zip',
    });
    render(<TaskInspector sessionTitle="Inventory" traces={[]} />);
    await user.click(screen.getByRole('checkbox', { name: /inventory.csv #11111111/ }));
    await user.click(screen.getByTitle('下载所选 ZIP'));
    expect(zip.mock.calls[0][1]).toEqual([expect.objectContaining({ id: first.id, path: 'results/inventory.csv' })]);

    await user.click(screen.getByRole('checkbox', { name: /inventory.csv #22222222/ }));
    await user.click(screen.getByRole('checkbox', { name: /inventory.csv #33333333/ }));
    await user.click(screen.getByTitle('下载所选 ZIP'));
    expect(zip.mock.calls[1][0]).toBe('sess-1');
    expect(zip.mock.calls[1][1]).toEqual([
      expect.objectContaining({ id: first.id, name: first.filename, path: 'run-long-11111111/results/inventory.csv' }),
      expect.objectContaining({
        id: second.id,
        name: second.filename,
        path: 'run-long-22222222/results/inventory.csv',
      }),
      expect.objectContaining({ id: other.id, name: other.filename, path: 'archive/inventory.csv' }),
    ]);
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
