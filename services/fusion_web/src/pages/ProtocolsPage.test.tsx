import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { type ApiProjectFile, fusionClient } from '../api/fusionClient';
import { TableArtifactPreview } from '../components/artifacts/ArtifactPreviewContent';
import { MoleculeStudioModal } from '../components/modals/MoleculeStudioModal';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { ProtocolsPage } from './ProtocolsPage';

async function renderProjectPicker(modality = 'bulk_rna_seq') {
  vi.spyOn(fusionClient, 'listProtocols').mockResolvedValue([
    {
      id: 'demo',
      modality,
      title_zh: '示例',
      title_en: 'Demo',
      summary_zh: '',
      summary_en: '',
      runtimes: [],
      qc_gates: [],
      parameters: [],
      stages: [],
    },
  ]);
  const launch = vi.spyOn(fusionClient, 'launchProtocol').mockResolvedValue({
    protocol_id: 'demo',
    project_id: 'second',
    session_id: 'session',
    run_id: 'run',
    status: 'running',
  });
  useOmicsStore.setState({
    switchSession: vi.fn(),
    ensureRunStreamAttached: vi.fn(),
  });
  render(
    <MemoryRouter>
      <ProtocolsPage />
    </MemoryRouter>,
  );
  const select = await screen.findByTestId('protocol-project-select');
  return {
    select,
    launch,
    button: screen.getByTestId('protocol-launch-button'),
  };
}

const projects = [
  { id: 'first', title: 'First' },
  { id: 'second', title: 'Second' },
];

describe('Phase 3 Workstation UI (Protocols Hub, RDKit Studio & Virtualized Table)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      moleculeStudioOpen: false,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'proj-p3',
      activeSessionId: 'sess-p3',
      composerDraft: '',
      artifactAnchors: [],
      projects: [{ id: 'proj-p3', title: 'NSCLC Multi-Omics Cohort' }],
    });
  });

  it('waits for owned projects and submits the active project that arrives after the catalog', async () => {
    useOmicsStore.setState({
      projects: [],
      activeProjectId: 'biomni-general-biology',
    });
    const { select, button, launch } = await renderProjectPicker();
    expect(select).toBeDisabled();
    expect(button).toBeDisabled();
    fireEvent.click(button);
    expect(launch).not.toHaveBeenCalled();
    act(() => useOmicsStore.setState({ projects, activeProjectId: 'second' }));
    expect(select).toHaveValue('second');
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(launch).toHaveBeenCalledWith('demo', expect.objectContaining({ project_id: 'second' })));
  });

  it('respects an explicit selection until it disappears from the project list', async () => {
    useOmicsStore.setState({ projects, activeProjectId: 'stale' });
    const { select, button, launch } = await renderProjectPicker();
    expect(select).toHaveValue('first');
    fireEvent.change(select, { target: { value: 'second' } });
    act(() =>
      useOmicsStore.setState({
        activeProjectId: 'first',
        projects: [...projects],
      }),
    );
    expect(select).toHaveValue('second');
    act(() => useOmicsStore.setState({ projects: [projects[0]] }));
    expect(select).toHaveValue('first');
    fireEvent.click(button);
    await waitFor(() => expect(launch).toHaveBeenCalledWith('demo', expect.objectContaining({ project_id: 'first' })));
  });

  it('ignores late drive responses and clears file IDs when changing projects', async () => {
    useOmicsStore.setState({ projects, activeProjectId: 'first' });
    let finishFirst!: (files: ApiProjectFile[]) => void;
    const delayed = new Promise<ApiProjectFile[]>((resolve) => {
      finishFirst = resolve;
    });
    const file = (id: string, project_id: string): ApiProjectFile => ({
      id,
      project_id,
      name: id + '.csv',
      path: id + '.csv',
      category: 'uploads',
      mime_type: 'text/csv',
      size_bytes: 12,
      sha256: '',
      source_session_id: null,
      source_file_id: null,
      source_kind: null,
      created_at: '',
    });
    vi.spyOn(fusionClient, 'listProjectFiles')
      .mockReturnValueOnce(delayed)
      .mockResolvedValueOnce([file('matrix', 'second'), file('metadata', 'second')])
      .mockResolvedValueOnce([]);
    const { select, button } = await renderProjectPicker();
    fireEvent.click(screen.getByRole('button', { name: '课题共享资料库' }));
    fireEvent.change(select, { target: { value: 'second' } });
    expect(await screen.findAllByText('matrix.csv')).toHaveLength(2);
    await act(async () => finishFirst([file('stale', 'first')]));
    expect(screen.queryAllByText('stale.csv')).toHaveLength(0);
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText('计数矩阵'), { target: { value: 'matrix' } });
    expect(button).toBeDisabled();
    const metadata = screen.getByLabelText('元数据（必填）');
    fireEvent.change(metadata, { target: { value: 'matrix' } });
    expect(button).toBeDisabled();
    fireEvent.change(metadata, { target: { value: 'metadata' } });
    expect(button).toBeEnabled();
    fireEvent.change(select, { target: { value: 'first' } });
    expect(button).toBeDisabled();
    await waitFor(() => expect(screen.queryAllByText('matrix.csv')).toHaveLength(0));
    expect(button).toBeDisabled();
  });

  it('submits a single nonempty clinical table without an unrelated metadata selection', async () => {
    const file: ApiProjectFile = {
      id: 'cohort',
      project_id: 'proj-p3',
      name: 'cohort.tsv',
      path: 'cohort.tsv',
      category: 'uploads',
      mime_type: 'text/tab-separated-values',
      size_bytes: 12,
      sha256: '',
      source_session_id: null,
      source_file_id: null,
      source_kind: null,
      created_at: '',
    };
    vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([
      file,
      { ...file, id: 'empty', name: 'empty.csv', size_bytes: 0 },
    ]);
    const { button, launch } = await renderProjectPicker('clinical_survival');
    fireEvent.click(screen.getByRole('button', { name: '课题共享资料库' }));
    await screen.findByText('cohort.tsv');
    expect(screen.queryByText('empty.csv')).toBeNull();
    expect(screen.queryByLabelText('元数据（必填）')).toBeNull();
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText('临床队列表'), { target: { value: 'cohort' } });
    fireEvent.click(button);
    await waitFor(() =>
      expect(launch).toHaveBeenCalledWith(
        'demo',
        expect.objectContaining({
          use_demo_cohort: false,
          matrix_project_file_id: 'cohort',
          metadata_project_file_id: null,
          title: '示例',
        }),
      ),
    );
  });

  it('renders Protocols Hub catalog, updates parameters, and launches executable playbook', async () => {
    vi.spyOn(fusionClient, 'listProtocols').mockResolvedValue([
      {
        id: 'dual_engine_consensus_deg',
        modality: 'bulk_rna_seq',
        title_zh: '双引擎 logCPM 差异分析 (Python + R)',
        title_en: 'Dual-Engine logCPM Differential Expression (Python + R)',
        summary_zh: '比较 Python 与 R 的检验结果。',
        summary_en: 'Compare Python and R results.',
        runtimes: ['python', 'r'],
        qc_gates: ['count_matrix_integrity', 'dual_engine_consensus_concordance'],
        parameters: [
          {
            key: 'fdr_threshold',
            label_zh: 'FDR 显著性阈值',
            label_en: 'FDR Cutoff',
            type: 'number',
            default: 0.05,
          },
          {
            key: 'effect_cutoff',
            label_zh: '效应阈值',
            label_en: 'Effect cutoff',
            type: 'number',
            default: 10,
          },
        ],
        stages: [
          {
            id: 's1',
            language: 'python',
            title_zh: '样本质控与 Python 建模',
            title_en: 'Sample QC & Python Modeling',
          },
          {
            id: 's2',
            language: 'r',
            title_zh: 'R 独立引擎建模',
            title_en: 'Independent R Engine Modeling',
          },
        ],
      },
    ]);
    const launchSpy = vi.spyOn(fusionClient, 'launchProtocol').mockResolvedValue({
      protocol_id: 'dual_engine_consensus_deg',
      project_id: 'proj-p3',
      session_id: 'sess-launched-1',
      run_id: 'run-launched-1',
      status: 'running',
    });
    const switchSession = vi.fn().mockResolvedValue(undefined);
    const ensureRunStreamAttached = vi.fn();
    useOmicsStore.setState({ switchSession, ensureRunStreamAttached });

    render(
      <MemoryRouter initialEntries={['/app/protocols']}>
        <ProtocolsPage />
      </MemoryRouter>,
    );

    expect(await screen.findByTestId('protocol-card-dual_engine_consensus_deg')).toHaveTextContent(
      '双引擎 logCPM 差异分析 (Python + R)',
    );
    expect(screen.getByRole('button', { name: '模拟数据' })).toHaveAttribute('aria-pressed', 'true');
    const button = screen.getByTestId('protocol-launch-button');
    expect(button).toHaveTextContent('运行演示');
    const effect = screen.getByTestId('protocol-param-effect_cutoff');
    fireEvent.change(effect, { target: { value: '' } });
    expect(button).toBeDisabled();
    fireEvent.change(effect, { target: { value: '0' } });
    expect(button).toBeEnabled();
    fireEvent.change(screen.getByTestId('protocol-param-fdr_threshold'), { target: { value: '0' } });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByTestId('protocol-param-fdr_threshold'), {
      target: { value: '0.01' },
    });
    expect(screen.getByTestId('protocol-param-fdr_threshold')).toHaveValue(0.01);
    fireEvent.click(screen.getByTestId('protocol-launch-button'));

    await waitFor(() => {
      expect(launchSpy).toHaveBeenCalledWith(
        'dual_engine_consensus_deg',
        expect.objectContaining({
          project_id: 'proj-p3',
          use_demo_cohort: true,
          title: expect.stringContaining('[模拟数据]'),
          parameters: { fdr_threshold: 0.01, effect_cutoff: 0 },
        }),
      );
    });
  });

  it('preserves edits on reselection and resets shared fields when switching protocols', async () => {
    const protocols = ['first', 'second'].map((id, index) => ({
      id,
      modality: 'bulk_rna_seq',
      title_zh: id,
      title_en: id,
      summary_zh: '',
      summary_en: '',
      stages: [],
      runtimes: [],
      qc_gates: [],
      parameters: [
        {
          key: 'fdr_threshold',
          label_zh: 'FDR',
          label_en: 'FDR',
          type: 'number' as const,
          default: index ? 0.1 : 0.05,
        },
        {
          key: 'constructor',
          label_zh: '方法',
          label_en: 'Method',
          type: 'string' as const,
          default: 'auto',
        },
      ],
    }));
    vi.spyOn(fusionClient, 'listProtocols').mockResolvedValue(protocols);
    const launch = vi.spyOn(fusionClient, 'launchProtocol').mockResolvedValue({
      protocol_id: 'second',
      project_id: 'proj-p3',
      session_id: 'sess-test',
      run_id: 'run-test',
      status: 'running',
    });
    useOmicsStore.setState({
      switchSession: vi.fn(),
      ensureRunStreamAttached: vi.fn(),
    });
    render(
      <MemoryRouter>
        <ProtocolsPage />
      </MemoryRouter>,
    );
    const first = await screen.findByTestId('protocol-card-first');
    const second = screen.getByTestId('protocol-card-second');
    const threshold = () => screen.getByTestId('protocol-param-fdr_threshold');
    fireEvent.change(threshold(), { target: { value: '0.01' } });
    fireEvent.click(first);
    expect(threshold()).toHaveValue(0.01);
    fireEvent.click(second);
    expect(threshold()).toHaveValue(0.1);
    fireEvent.click(first);
    expect(threshold()).toHaveValue(0.05);
    fireEvent.click(second);
    fireEvent.click(screen.getByTestId('protocol-launch-button'));
    await waitFor(() =>
      expect(launch).toHaveBeenCalledWith(
        'second',
        expect.objectContaining({
          parameters: { fdr_threshold: 0.1, constructor: 'auto' },
        }),
      ),
    );
  });

  it('reports a failed launch without attaching a running stream', async () => {
    const { button, launch } = await renderProjectPicker();
    launch.mockResolvedValueOnce({
      protocol_id: 'demo',
      project_id: 'proj-p3',
      session_id: 'failed-session',
      run_id: 'run',
      status: 'failed',
    });
    fireEvent.click(button);
    await waitFor(() =>
      expect(useUiStore.getState().toasts).toContainEqual(
        expect.objectContaining({ message: expect.stringContaining('方案执行失败') }),
      ),
    );
    expect(useOmicsStore.getState().ensureRunStreamAttached).not.toHaveBeenCalled();
  });

  it('clears stale inspection data and reports missing depictions', async () => {
    vi.spyOn(fusionClient, 'inspectMolecule')
      .mockResolvedValueOnce({ valid: true, smiles: 'C', name: 'Example', lipinski_violations: 0 })
      .mockRejectedValueOnce(new Error('Inspection unavailable'));
    useUiStore.setState({ moleculeStudioOpen: true });
    render(<MoleculeStudioModal />);
    expect(await screen.findByTestId('molecule-result-card')).toHaveTextContent('暂无二维结构图');
    fireEvent.change(screen.getByTestId('molecule-smiles-input'), { target: { value: 'new' } });
    expect(screen.getByTestId('molecule-attach-btn')).toBeDisabled();
    fireEvent.click(screen.getByTestId('molecule-inspect-btn'));
    expect(await screen.findByTestId('molecule-error-banner')).toHaveTextContent('Inspection unavailable');
    expect(screen.queryByTestId('molecule-result-card')).toBeNull();
  });

  it('validates SMILES via RDKit Studio, renders 2D SVG, and attaches molecule chip to composer', async () => {
    vi.spyOn(fusionClient, 'inspectMolecule').mockResolvedValue({
      name: 'Osimertinib',
      smiles: 'COc1cc...',
      canonical_smiles: 'COc1cc(N(C)CCN(C)C)c(NC(=O)C=C)cc1',
      molecular_formula: 'C28H33N7O2',
      valid: true,
      mw: 499.62,
      clogp: 4.51,
      hbd: 2,
      hba: 7,
      tpsa: 87.55,
      rotatable_bonds: 10,
      qed: 0.42,
      lipinski_violations: 0,
      lipinski_pass: true,
      svg: '<svg viewBox="0 0 100 100"><script>window.__xss=1</script><circle cx="50" cy="50" r="20" /></svg>',
    });

    useUiStore.setState({ moleculeStudioOpen: true });
    const { container } = render(<MoleculeStudioModal />);

    expect(await screen.findByTestId('molecule-result-card')).toHaveTextContent('C28H33N7O2');
    const svgImg = screen.getByTestId('molecule-2d-svg');
    expect(svgImg.tagName).toBe('IMG');
    expect(svgImg.getAttribute('src')).toContain('data:image/svg+xml;charset=utf-8,');
    expect(container.querySelector('script')).toBeNull();

    fireEvent.click(screen.getByTestId('molecule-attach-btn'));
    expect(useOmicsStore.getState().artifactAnchors).toHaveLength(1);
    expect(useOmicsStore.getState().composerDraft).toContain('Osimertinib');
  });

  it('virtualizes large 5,000-row result tables so DOM stays bounded', () => {
    const bigRows = Array.from({ length: 5000 }, (_, i) => [`GENE_${i}`, String((i % 10) - 5), '0.001']);
    const { container } = render(
      <TableArtifactPreview
        name="large_deg.csv"
        columns={['gene', 'log2FoldChange', 'padj']}
        rows={bigRows}
        expanded={true}
      />,
    );

    expect(screen.getByTestId('virtual-table-row-counter')).toHaveTextContent('5000 / 5000');
    const renderedRows = container.querySelectorAll('tbody tr');
    // Only visible window + 2 virtual spacer rows should be mounted (< 60 vs 5000!)
    expect(renderedRows.length).toBeLessThan(60);
  });
});
