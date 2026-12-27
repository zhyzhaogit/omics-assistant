import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fusionClient } from '../api/fusionClient';
import { SearchCommandModal } from '../components/modals/SearchCommandModal';
import { TaskInspector } from '../components/workspace/TaskInspector';
import { AllTasksPage } from './AllTasksPage';
import { ProjectHomePage } from './ProjectHomePage';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';

vi.mock('../components/auth/AuthProvider', () => ({
  useAuth: () => ({
    user: { id: 'u-study', username: 'pi_chen', display_name: 'Dr. Chen' },
    authMode: 'local',
    logout: vi.fn(),
  }),
}));

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location-probe">{loc.pathname}</div>;
}

describe('Phase 1 Study Hub, Guided Study Launchpad, and Step 2 UX polish', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      themeMode: 'paper',
      colorScheme: 'light',
      layoutConfig: { todo: true, results: true, notes: true, compute: true },
      searchOpen: false,
      packagesModalOpen: false,
      toasts: [],
      dialog: null,
      dockedTabs: [],
      activeDockedTabId: null,
    });
    useOmicsStore.setState({
      locale: 'zh',
      isLoading: false,
      isStreaming: false,
      activeProjectId: 'proj-omics',
      activeSessionId: '',
      projects: [{ id: 'proj-omics', title: '肺癌多组学队列', description: '' }],
      sessions: [],
      templates: [],
      loadTemplates: vi.fn().mockResolvedValue(undefined),
      capabilities: {
        runtime: { model: 'gpt-4o', streaming: { token: true } },
        executor: { languages: [{ id: 'python', available: true }] },
        mcp_servers: [],
        skills: { count: 12, items: [] },
      },
    });
  });

  it('waits for the routed project before allowing uploads and starts the example in its own task', async () => {
    useOmicsStore.setState({
      activeSessionId: 'prior',
      projects: [...useOmicsStore.getState().projects, { id: 'next', title: 'Next', description: '' }],
    });
    vi.spyOn(fusionClient, 'getProjectOverview').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([]);
    vi.spyOn(fusionClient, 'listProjectTasks').mockResolvedValue([]);
    vi.spyOn(fusionClient, 'createSession').mockResolvedValue({ id: 'demo', project_id: 'next' });
    vi.spyOn(fusionClient, 'loadExampleDataset').mockResolvedValue({
      example_id: 'rna_seq_mini',
      files: [],
      suggested_prompt: 'Run demo',
    });
    vi.spyOn(fusionClient, 'listFiles').mockResolvedValue([]);
    const originalSubmit = useOmicsStore.getState().submitMessage;
    const submit = vi.fn().mockResolvedValue(undefined);
    useOmicsStore.setState({ submitMessage: submit });
    try {
      const { container } = render(
        <MemoryRouter initialEntries={['/app/projects/next']}>
          <Routes>
            <Route path="/app/projects/:projectId" element={<ProjectHomePage />} />
            <Route path="/app/projects/:projectId/tasks/:taskId" element={<LocationProbe />} />
          </Routes>
        </MemoryRouter>,
      );
      expect(container.querySelector('input[type="file"]')).toBeNull();
      await waitFor(() => expect(container.querySelector('#message-input')).toBeInTheDocument());
      act(() => useOmicsStore.setState({ activeSessionId: 'restored' }));
      await userEvent.click(screen.getByTestId('onboarding-rna-seq-mini-card'));
      expect(await screen.findByTestId('location-probe')).toHaveTextContent('/app/projects/next/tasks/demo');
      expect(fusionClient.createSession).toHaveBeenCalledExactlyOnceWith('next');
      expect(fusionClient.loadExampleDataset).toHaveBeenCalledExactlyOnceWith('demo', 'rna_seq_mini');
      expect(submit).toHaveBeenCalledWith('Run demo');
    } finally {
      useOmicsStore.setState({ submitMessage: originalSubmit });
    }
  });

  it('refreshes enabled skills on opening and drops stale names when a refresh fails', async () => {
    vi.spyOn(fusionClient, 'getProjectOverview').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([]);
    vi.spyOn(fusionClient, 'getCapabilities')
      .mockResolvedValueOnce({ skills: { count: 1, items: [{ name: 'Local review' }] } })
      .mockRejectedValueOnce(new Error('offline'));
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-omics']}>
        <Routes>
          <Route path="/app/projects/:projectId" element={<ProjectHomePage />} />
        </Routes>
      </MemoryRouter>,
    );
    const toggle = screen.getByRole('button', { name: '查看计算环境与工具' });
    await userEvent.click(toggle);
    expect(await screen.findByText('Local review')).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveTextContent('可用技能: 1');
    await userEvent.click(toggle);
    await userEvent.click(toggle);
    expect(screen.getByRole('dialog')).toHaveTextContent('可用技能: —');
    expect(screen.queryByText('Local review')).toBeNull();
  });

  it('renders Study Hub asset overview bar and launches a governed study via Guided Study Launchpad', async () => {
    const overviewSpy = vi.spyOn(fusionClient, 'getProjectOverview').mockResolvedValue({
      project_id: 'proj-omics',
      shared_files_count: 2,
      upload_files_count: 2,
      result_files_count: 0,
      tasks_count: 1,
      governed_runs_count: 1,
      signed_reports_count: 1,
      approved_memories_count: 3,
      total_memories_count: 4,
      python_packages_count: 2,
      r_packages_count: 2,
      locked_packages_count: 4,
    });
    const listFilesSpy = vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([
      {
        id: 'pf-counts',
        project_id: 'proj-omics',
        category: 'uploads',
        name: 'counts.csv',
        path: 'uploads/counts.csv',
        mime_type: 'text/csv',
        size_bytes: 1024,
        sha256: 'aaa',
        source_session_id: null,
        source_file_id: null,
        source_kind: 'upload',
        created_at: '2026-12-22T00:00:00Z',
      },
      {
        id: 'pf-meta',
        project_id: 'proj-omics',
        category: 'uploads',
        name: 'metadata.csv',
        path: 'uploads/metadata.csv',
        mime_type: 'text/csv',
        size_bytes: 512,
        sha256: 'bbb',
        source_session_id: null,
        source_file_id: null,
        source_kind: 'upload',
        created_at: '2026-12-22T00:00:00Z',
      },
    ]);
    const preflightSpy = vi.spyOn(fusionClient, 'runStudyPreflight').mockResolvedValue({
      ready_to_launch: true,
      has_hard_fail: false,
      warning_count: 0,
      feature_count: 18400,
      sample_count: 6,
      matched_samples: 6,
      metadata_columns: ['condition', 'donor'],
      column_levels: {
        condition: { treated: 3, control: 3 },
        donor: { D1: 2, D2: 2, D3: 2 },
      },
      suggested_condition_col: 'condition',
      groups: { treated: 3, control: 3 },
      checks: [
        {
          gate_type: 'computational',
          check_name: 'sample_metadata_match',
          passed: true,
          severity: 'INFO',
          message: 'All 6 samples aligned.',
        },
      ],
      contract_preview: { modality: 'bulk_rna_seq', contrast: ['treated', 'control'] },
    });
    vi.spyOn(fusionClient, 'createSession').mockResolvedValue({
      id: 'sess-governed-1',
      project_id: 'proj-omics',
      title: 'Governed RNA',
    });
    vi.spyOn(fusionClient, 'importProjectFileToSession')
      .mockResolvedValueOnce({
        id: 'file-mat-1',
        name: 'counts.csv',
        path: 'uploads/counts.csv',
        mime_type: 'text/csv',
        size_bytes: 1024,
      })
      .mockResolvedValueOnce({
        id: 'file-meta-1',
        name: 'metadata.csv',
        path: 'uploads/metadata.csv',
        mime_type: 'text/csv',
        size_bytes: 512,
      });
    const saveContractSpy = vi.spyOn(fusionClient, 'saveSessionContract').mockResolvedValue({});
    const submitSpy = vi.fn().mockResolvedValue(undefined);
    const origSubmit = useOmicsStore.getState().submitMessage;
    useOmicsStore.setState({ submitMessage: submitSpy });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-omics']}>
        <Routes>
          <Route path="/app/projects/:projectId" element={<ProjectHomePage />} />
          <Route path="/app/projects/:projectId/tasks/:taskId" element={<LocationProbe />} />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => expect(overviewSpy).toHaveBeenCalledWith('proj-omics'));
    expect(screen.getByTestId('study-hub-asset-bar')).toHaveTextContent('4 项');
    expect(screen.getByTestId('study-hub-asset-bar')).toHaveTextContent('3 项');

    await user.click(screen.getByTestId('study-hub-tab-guided'));
    expect(await screen.findByTestId('guided-study-launchpad')).toBeInTheDocument();
    await waitFor(() => expect(listFilesSpy).toHaveBeenCalled());
    await waitFor(() => expect(preflightSpy).toHaveBeenCalled());

    const launchBtn = await screen.findByTestId('launchpad-launch-btn');
    await waitFor(() => expect(launchBtn).not.toBeDisabled());
    await user.click(launchBtn);

    await waitFor(() => {
      expect(vi.mocked(fusionClient.importProjectFileToSession).mock.calls).toEqual([
        ['sess-governed-1', 'pf-counts', false],
        ['sess-governed-1', 'pf-meta', false],
      ]);
      expect(saveContractSpy).toHaveBeenCalledWith(
        'sess-governed-1',
        expect.objectContaining({ modality: 'bulk_rna_seq', project_id: 'proj-omics' }),
      );
      expect(submitSpy).toHaveBeenCalledWith(
        expect.stringContaining('bulk_rna_seq'),
        expect.objectContaining({
          modality: 'bulk_rna_seq',
          matrix_file_id: 'file-mat-1',
          metadata_file_id: 'file-meta-1',
          condition_col: 'condition',
          contrast: ['treated', 'control'],
        }),
        expect.any(Function),
      );
      expect(screen.getByTestId('location-probe')).toHaveTextContent('/app/projects/proj-omics/tasks/sess-governed-1');
    });

    useOmicsStore.setState({ submitMessage: origSubmit });
  });

  it('normalizes stale :projectId URLs on AllTasksPage', async () => {
    render(
      <MemoryRouter initialEntries={['/app/projects/stale-deleted-project/tasks']}>
        <Routes>
          <Route
            path="/app/projects/:projectId/tasks"
            element={
              <>
                <AllTasksPage />
                <LocationProbe />
              </>
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByTestId('location-probe')).toHaveTextContent('/app/projects/proj-omics/tasks');
    });
  });

  it('flushes pending session note edits via keepalive on pagehide', async () => {
    useOmicsStore.setState({ activeSessionId: 'sess-note-1' });
    vi.spyOn(fusionClient, 'getSessionNote').mockResolvedValue({
      session_id: 'sess-note-1',
      content: 'Initial note',
      updated_at: null,
    });
    const keepaliveSpy = vi.spyOn(fusionClient, 'saveSessionNoteKeepalive').mockImplementation(() => {});

    render(
      <MemoryRouter>
        <TaskInspector sessionTitle="Note Test" traces={[]} />
      </MemoryRouter>,
    );

    const notesSection = await screen.findByTestId('inspector-notes-section');
    await waitFor(() => {
      const el = notesSection.querySelector('textarea');
      expect(el).not.toBeNull();
      expect(el!.value).toBe('Initial note');
    });
    const textarea = notesSection.querySelector('textarea')!;

    fireEvent.change(textarea, { target: { value: 'Unsaved critical note before reload' } });
    act(() => {
      window.dispatchEvent(new Event('pagehide'));
    });

    expect(keepaliveSpy).toHaveBeenCalledWith('sess-note-1', 'Unsaved critical note before reload');
  });

  it('distinguishes Project Shared Drive vs Task files in SearchCommandModal', async () => {
    vi.spyOn(fusionClient, 'search').mockResolvedValue([
      {
        key: 'pfile_1',
        scope: 'file',
        id: 'pf-1',
        title: 'cohort_matrix.csv',
        subtitle: 'uploads/cohort_matrix.csv',
        context_title: '肺癌多组学队列',
        project_id: 'proj-omics',
        session_id: null,
        file_kind: 'project_file',
        project_file_id: 'pf-1',
        path: 'uploads/cohort_matrix.csv',
      },
      {
        key: 'artifact_1',
        scope: 'file',
        id: 'art-1',
        title: 'volcano_plot.png',
        subtitle: 'results/volcano_plot.png',
        context_title: 'DEG Run',
        project_id: 'proj-omics',
        session_id: 'sess-1',
        file_id: 'art-1',
        file_kind: 'artifact',
        path: 'results/volcano_plot.png',
      },
    ]);
    useUiStore.setState({ searchOpen: true });

    render(
      <MemoryRouter>
        <SearchCommandModal />
      </MemoryRouter>,
    );

    expect(await screen.findByText('课题共享库')).toBeInTheDocument();
    expect(screen.getByText(/课题共享库 · 肺癌多组学队列/)).toBeInTheDocument();
    expect(screen.getByText(/任务工作区 · DEG Run/)).toBeInTheDocument();
  });

  it('supports single-file clinical survival preflight and blocks launch when batch revalidation fails', async () => {
    vi.spyOn(fusionClient, 'getProjectOverview').mockResolvedValue({
      project_id: 'proj-omics',
      shared_files_count: 1,
      upload_files_count: 1,
      result_files_count: 0,
      tasks_count: 0,
      governed_runs_count: 0,
      signed_reports_count: 0,
      approved_memories_count: 0,
      total_memories_count: 0,
      python_packages_count: 0,
      r_packages_count: 0,
      locked_packages_count: 0,
    });
    vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([
      {
        id: 'pf-cohort',
        project_id: 'proj-omics',
        category: 'uploads',
        name: 'clinical_cohort.tsv',
        path: 'uploads/clinical_cohort.tsv',
        mime_type: 'text/tab-separated-values',
        size_bytes: 512,
        sha256: 'ccc',
        source_session_id: null,
        source_file_id: null,
        source_kind: 'upload',
        created_at: '2026-12-22T00:00:00Z',
      },
    ]);
    const preflightSpy = vi
      .spyOn(fusionClient, 'runStudyPreflight')
      .mockResolvedValueOnce({
        ready_to_launch: false,
        has_hard_fail: false,
        warning_count: 0,
        feature_count: 5,
        sample_count: 24,
        matched_samples: 24,
        metadata_columns: ['arm', 'center_batch'],
        column_levels: {
          arm: { Combo: 12, Mono: 12 },
          center_batch: { C1: 12, C2: 12 },
        },
        suggested_condition_col: 'arm',
        groups: {},
        checks: [],
        contract_preview: {},
      })
      .mockResolvedValueOnce({
        ready_to_launch: true,
        has_hard_fail: false,
        warning_count: 0,
        feature_count: 5,
        sample_count: 24,
        matched_samples: 24,
        metadata_columns: ['arm', 'center_batch'],
        column_levels: {
          arm: { Combo: 12, Mono: 12 },
          center_batch: { C1: 12, C2: 12 },
        },
        suggested_condition_col: 'arm',
        groups: { Combo: 12, Mono: 12 },
        checks: [
          {
            gate_type: 'statistical',
            check_name: 'survival_time_event_integrity',
            passed: true,
            severity: 'INFO',
            message: '24 subjects verified.',
          },
        ],
        contract_preview: {},
      })
      .mockRejectedValueOnce(new Error('Preflight unavailable'))
      .mockResolvedValueOnce({
        ready_to_launch: false,
        has_hard_fail: true,
        warning_count: 0,
        feature_count: 5,
        sample_count: 24,
        matched_samples: 24,
        metadata_columns: ['arm', 'center_batch'],
        column_levels: {
          arm: { Combo: 12, Mono: 12 },
          center_batch: { C1: 12, C2: 12 },
        },
        suggested_condition_col: 'arm',
        groups: { Combo: 12, Mono: 12 },
        checks: [
          {
            gate_type: 'statistical',
            check_name: 'survival_covariate_adjustment',
            passed: false,
            severity: 'HARD_FAIL',
            message: 'Collinear survival predictors.',
          },
        ],
        contract_preview: {},
      });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-omics']}>
        <Routes>
          <Route path="/app/projects/:projectId" element={<ProjectHomePage />} />
        </Routes>
      </MemoryRouter>,
    );

    await user.click(screen.getByTestId('study-hub-tab-guided'));
    await user.selectOptions(screen.getByTestId('launchpad-modality-select'), 'clinical_survival');

    const launchBtn = await screen.findByTestId('launchpad-launch-btn');
    await waitFor(() => expect(launchBtn).not.toBeDisabled());
    expect(preflightSpy).toHaveBeenCalledTimes(2);

    expect(screen.getByText('立项预检通过')).toBeInTheDocument();
    const selects = screen.getAllByRole('combobox');
    await user.selectOptions(selects[selects.length - 1], 'center_batch');
    expect(await screen.findByText('预检未完成')).toBeInTheDocument();
    expect(launchBtn).toBeDisabled();
    expect(screen.queryByText('立项预检通过')).not.toBeInTheDocument();

    // Retry the check after a failed request.
    await user.click(screen.getByTestId('launchpad-run-preflight-btn'));
    expect(await screen.findByText('发现硬性阻断项')).toBeVisible();
    expect(preflightSpy).toHaveBeenCalledTimes(4);
    await waitFor(() => expect(launchBtn).toBeDisabled());
  });
});
