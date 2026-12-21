import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { WorkspaceHeader, formatCompactTokens } from './WorkspaceHeader';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { EMPTY_SESSION_TELEMETRY } from '../../store/storeHelpers';

describe('WorkspaceHeader & CapabilitiesPopover (P1-4)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      isFocusMode: false,
      rightTab: 'files',
      isMobileNavOpen: false,
      isMobileWorkspaceOpen: false,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'sess-1',
      sessions: [{ id: 'sess-1', title: 'RNA-seq 差异分析' }],
      messages: [{ id: 'u1', role: 'user', content: 'Run DESeq2' }],
      runs: [{ id: 'run-1', status: 'completed', rawStatus: 'completed' }],
      traces: [],
      isStreaming: false,
      activeRunId: null,
      errorMessage: null,
      artifacts: [],
      isExportingDossier: false,
      planApproval: { status: 'idle' },
      latestStopProof: null,
      telemetry: {
        generateCalls: 4,
        inputTokens: 14200,
        outputTokens: 4200,
        totalTokens: 18400,
        executionCount: 6,
        executionFailures: 1,
        selfHealRecovered: true,
        selfHealCount: 1,
        lastRunUsage: {
          runId: 'run-1',
          generateCalls: 4,
          inputTokens: 14200,
          outputTokens: 4200,
          totalTokens: 18400,
          lastInputTokens: 6000,
          executionCount: 6,
          executionFailures: 1,
          selfHealRecovered: true,
          selfHealCount: 1,
        },
      },
      capabilities: {
        runtime: {
          service: 'omics-assistant-runtime',
          model: 'claude-3-7-sonnet',
          max_steps: 50,
          context_window_tokens: 200000,
          streaming: {
            mode: 'token_delta',
            provider: 'anthropic',
            model_family: 'claude',
            token_delta: true,
          },
        },
        executor: {
          service: 'omics-assistant-executor',
          browser_direct_access: false,
          languages: [
            { id: 'python', available: true },
            { id: 'bash', available: true },
            { id: 'r', available: false, reason: 'Rscript not found' },
          ],
          profiles: [
            {
              id: 'python-general',
              language: 'python',
              available: true,
              description: 'Python scientific stack',
              packages: ['pandas', 'scipy'],
            },
            {
              id: 'r-base',
              language: 'r',
              available: false,
              description: 'Standalone R',
              packages: ['base'],
              reason: 'R container offline',
            },
          ],
        },
        mcp_servers: [
          {
            name: 'chembl',
            status: 'configured',
            transport: 'stdio',
            tool_count: 2,
            tools: ['search_compounds', 'get_target'],
            description: 'ChEMBL bioactivity database',
          } as never,
        ],
        skills: {
          count: 2,
          items: [
            { name: 'deseq2-audit', description: 'Verify replicates before DESeq2' },
            { name: 'volcano-plot', description: 'Generate publication volcano plot' },
          ],
        } as never,
      },
    });
  });

  it('formats token counts compactly', () => {
    expect(formatCompactTokens(0)).toBe('0');
    expect(formatCompactTokens(850)).toBe('850');
    expect(formatCompactTokens(18400)).toBe('18.4k');
    expect(formatCompactTokens(1_250_000)).toBe('1.25M');
  });

  it('renders read-only telemetry capsule (Model | Steps | Tokens) with single-request context % and NO step denominator', () => {
    render(<WorkspaceHeader />);

    expect(screen.getByTestId('telemetry-model')).toHaveTextContent('claude-3-7-sonnet');
    expect(screen.getByTestId('telemetry-steps')).toHaveTextContent('4 步');
    expect(screen.getByTestId('telemetry-steps').textContent).not.toContain('/');
    // Context percent uses lastInputTokens (6000 / 200000 = 3%), while totalTokens displays cumulative 18.4k
    expect(screen.getByTestId('telemetry-tokens')).toHaveTextContent('18.4k (3%)');

    const capsule = screen.getByTestId('telemetry-capsule');
    expect(capsule.getAttribute('title')).toContain('14.2k');
    expect(capsule.getAttribute('title')).toContain('4.2k');
    expect(capsule.getAttribute('title')).toContain('执行 6 次');
    expect(capsule.getAttribute('title')).toContain('自动重试 1 次');
    expect(capsule.getAttribute('title')).toContain('3% (6.0k / 200.0k)');

    // Strictly read-only: no select / model dropdown
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('displays active step phrasing while streaming without a quota denominator', () => {
    useOmicsStore.setState({
      isStreaming: true,
      activeRunId: 'run-live',
      traces: [
        { id: 't1', runId: 'run-live', eventType: 'execution_started', title: 'Step 1', status: 'completed', duration: '1s', details: '' },
        { id: 't2', runId: 'run-live', eventType: 'execution_started', title: 'Step 2', status: 'in_progress', duration: '', details: '' },
      ],
    });

    render(<WorkspaceHeader />);
    expect(screen.getByTestId('telemetry-steps')).toHaveTextContent('第 2 步');
    expect(screen.getByTestId('telemetry-steps').textContent).not.toContain('/');
  });

  it('uses the matching terminal run status when a stale stream flag remains set', () => {
    useOmicsStore.setState({
      isStreaming: true,
      activeRunId: 'run-failed',
      runs: [
        { id: 'run-failed', status: 'failed', rawStatus: 'failed', startedAt: '2026-12-16T10:00:00Z' },
      ],
      errorMessage: null,
    });

    render(<WorkspaceHeader />);

    expect(screen.getByTestId('workspace-run-status-pill')).toHaveAttribute('data-status', 'failed');
    expect(screen.getByTestId('workspace-run-status-pill')).toHaveTextContent('异常');
    expect(screen.getByTestId('telemetry-steps')).not.toHaveTextContent('第');
  });

  it('shows elapsed time for the current terminal run', () => {
    useOmicsStore.setState({
      isStreaming: false,
      activeRunId: null,
      runs: [
        {
          id: 'run-failed',
          status: 'failed',
          rawStatus: 'failed',
          startedAt: '2026-12-16T10:00:00Z',
          endedAt: '2026-12-16T10:34:27Z',
        },
      ],
    });

    render(<WorkspaceHeader />);

    expect(screen.getByTestId('workspace-run-duration')).toHaveTextContent('34m 27s');
  });

  it('opens read-only CapabilitiesPopover displaying Runtime, Executor, MCP servers, and Skills with zero edit forms', () => {
    render(<WorkspaceHeader />);

    expect(screen.queryByTestId('capabilities-popover')).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId('capabilities-popover-trigger'));

    const popover = screen.getByTestId('capabilities-popover');
    expect(popover).toBeInTheDocument();
    expect(popover).toHaveTextContent('只读');
    expect(popover).toHaveTextContent('claude-3-7-sonnet');
    expect(popover).toHaveTextContent('Rscript not found');

    const mcpSection = screen.getByTestId('capabilities-mcp-section');
    expect(mcpSection).toHaveTextContent('chembl');
    expect(mcpSection).toHaveTextContent('search_compounds');
    expect(mcpSection).toHaveTextContent('get_target');
    expect(mcpSection).toHaveTextContent('2 个工具');

    const skillsSection = screen.getByTestId('capabilities-skills-section');
    expect(skillsSection).toHaveTextContent('deseq2-audit');
    expect(skillsSection).toHaveTextContent('volcano-plot');

    // Anti-bloat: strictly read-only, no text inputs or forms inside popover
    expect(popover.querySelectorAll('input, textarea, form')).toHaveLength(0);
  });

  it('supports inline session title editing, Focus Mode toggle, Export Dossier, and Durable Stop Proof status pill', async () => {
    const renameSession = vi.fn().mockResolvedValue(undefined);
    const exportDossier = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({
      renameSession,
      exportDossier,
      artifacts: [
        {
          id: 'art-1',
          filename: 'results.csv',
          path: 'results/results.csv',
          size: '1 KB',
          type: 'data',
          generatedAt: '10:00',
        },
      ],
      telemetry: EMPTY_SESSION_TELEMETRY,
      runs: [
        { id: 'run-prev', status: 'completed', rawStatus: 'completed', startedAt: '2026-09-08T10:00:00Z' },
        { id: 'run-stop-9', status: 'failed', rawStatus: 'cancelled', startedAt: '2026-09-08T10:05:00Z' },
      ],
      latestStopProof: {
        runId: 'run-stop-9',
        cancelledBy: 'user',
        accepted: true,
        terminated: true,
        namespaceReset: true,
      },
    });

    render(<WorkspaceHeader />);

    // Durable stop proof status pill
    const pill = screen.getByTestId('workspace-run-status-pill');
    expect(pill).toHaveAttribute('data-status', 'stopped');
    expect(pill).toHaveTextContent('已终止');
    expect(pill.getAttribute('title')).toContain('持久停止证明');

    // In standard 3-pane mode (right sidebar open), header export button stays hidden to avoid duplicating ArtifactTree's button
    expect(screen.queryByTestId('header-export-dossier-button')).not.toBeInTheDocument();

    // Focus mode toggle wired to uiStore; once right pane is hidden, contextual export button appears
    fireEvent.click(screen.getByTestId('toggle-focus-mode-button'));
    expect(useUiStore.getState().isFocusMode).toBe(true);

    // One-click Export Dossier
    fireEvent.click(screen.getByTestId('header-export-dossier-button'));
    await waitFor(() => expect(exportDossier).toHaveBeenCalledOnce());

    // Inline rename session title
    fireEvent.click(screen.getByTestId('edit-session-title-button'));
    const input = screen.getByTestId('session-title-input');
    fireEvent.change(input, { target: { value: 'DESeq2 复核' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => expect(renameSession).toHaveBeenCalledWith('sess-1', 'DESeq2 复核'));
  });

  it('shows idle (not failed/stopped) when Run 1 failed/cancelled and newer Run 2 completed (ascending runs list)', () => {
    useOmicsStore.setState({
      isStreaming: false,
      errorMessage: null,
      planApproval: { status: 'idle' },
      // Backend list_runs returns ascending (oldest first)
      runs: [
        { id: 'run-1', status: 'failed', rawStatus: 'cancelled', startedAt: '2026-09-08T10:00:00Z' },
        { id: 'run-2', status: 'completed', rawStatus: 'completed', startedAt: '2026-09-08T10:05:00Z' },
      ],
      // Even if a stale stop proof from run-1 lingered, run-2 completed supersedes it
      latestStopProof: {
        runId: 'run-1',
        cancelledBy: 'user',
        accepted: true,
        terminated: true,
        namespaceReset: false,
      },
    });

    render(<WorkspaceHeader />);

    const pill = screen.getByTestId('workspace-run-status-pill');
    expect(pill).toHaveAttribute('data-status', 'idle');
    expect(pill).toHaveTextContent('就绪');
  });

  it('hides zero token count in telemetry capsule and hides header export dossier when right pane is collapsed with 0 artifacts', () => {
    useUiStore.setState({ rightSidebarCollapsed: true, isFocusMode: false });
    useOmicsStore.setState({
      artifacts: [],
      telemetry: EMPTY_SESSION_TELEMETRY,
    });

    render(<WorkspaceHeader />);

    expect(screen.getByTestId('telemetry-model')).toHaveTextContent('claude-3-7-sonnet');
    expect(screen.getByTestId('telemetry-steps')).toHaveTextContent('0 步');
    expect(screen.queryByTestId('telemetry-tokens')).not.toBeInTheDocument();
    expect(screen.queryByTestId('header-export-dossier-button')).not.toBeInTheDocument();
  });

  it('shows error toast instead of success toast when header dossier export fails', async () => {
    const exportDossier = vi.fn().mockResolvedValue(false);
    useUiStore.setState({ rightSidebarCollapsed: true, isFocusMode: false, toasts: [] });
    useOmicsStore.setState({
      activeSessionId: 'sess-1',
      exportDossier,
      isExportingDossier: false,
      artifacts: [
        {
          id: 'art-1',
          filename: 'results.csv',
          path: 'results/results.csv',
          size: '1 KB',
          type: 'data',
          generatedAt: '10:00',
        },
      ],
    });

    render(<WorkspaceHeader />);
    fireEvent.click(screen.getByTestId('header-export-dossier-button'));
    await waitFor(() => {
      const toasts = useUiStore.getState().toasts;
      expect(toasts.some((item) => item.variant === 'error')).toBe(true);
    });
    expect(useUiStore.getState().toasts.some((item) => item.variant === 'success')).toBe(false);
  });
});
