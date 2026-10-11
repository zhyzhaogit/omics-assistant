import { beforeEach, describe, expect, it, vi } from 'vitest';

const client = vi.hoisted(() => ({
  abortActiveStream: vi.fn(),
  cancelRun: vi.fn(),
  createProject: vi.fn(),
  downloadResearchDossier: vi.fn(),
  getCapabilities: vi.fn(),
  getProjection: vi.fn(),
  listEvents: vi.fn(),
  listRuns: vi.fn(),
  listArtifacts: vi.fn(),
  listPlan: vi.fn(),
  listProjectTasks: vi.fn(),
  listProjects: vi.fn(),
  listSessions: vi.fn(),
  streamMessage: vi.fn(),
  submitScientistSignoff: vi.fn(),
  uploadFile: vi.fn(),
  previewFile: vi.fn(),
  previewArtifact: vi.fn(),
}));

vi.mock('../api/fusionClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/fusionClient')>();
  return { ...actual, fusionClient: client };
});

import { useBiomniStore } from './useBiomniStore';
import { ApiStatusError } from '../api/fusionClient';

const storageValues = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    get length() { return storageValues.size; },
    clear: () => storageValues.clear(),
    getItem: (key: string) => storageValues.get(key) ?? null,
    key: (index: number) => [...storageValues.keys()][index] ?? null,
    removeItem: (key: string) => storageValues.delete(key),
    setItem: (key: string, value: string) => storageValues.set(key, String(value)),
  } satisfies Storage,
});

describe('project context transitions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    client.abortActiveStream.mockReturnValue(undefined);
    client.cancelRun.mockResolvedValue(undefined);
    client.getCapabilities.mockResolvedValue(null);
    client.listEvents.mockResolvedValue({ events: [] });
    client.listProjectTasks.mockResolvedValue([]);
    client.listSessions.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.streamMessage.mockResolvedValue(undefined);
    client.downloadResearchDossier.mockResolvedValue(undefined);
    useBiomniStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      projects: [{ id: 'project-old', title: 'Old project' }],
      sessions: [{ id: 'session-old', project_id: 'project-old' }],
      messages: [{ id: 'message-old', role: 'user', content: 'old' }],
      cloudFiles: [{ id: 'file-old', filename: 'old.csv', size: '1 B', type: 'data', generatedAt: 'now' }],
      pendingMessageFiles: ['old.csv'],
      artifacts: [{ id: 'artifact-old', filename: 'old.txt', size: '1 B', type: 'data', generatedAt: 'now' }],
      traces: [{ id: 'trace-old', title: 'old', status: 'completed', duration: '1s', details: 'old' }],
      planSteps: [{ id: 'plan-old', description: 'old', status: 'completed' }],
      runs: [{ id: 'run-old', status: 'completed' }],
      isStreaming: false,
      activeRunId: null,
      artifactPreview: { kind: 'text', content: 'old' },
    });
  });

  it('clears the previous task when creating a project', async () => {
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    await useBiomniStore.getState().createProject();

    const state = useBiomniStore.getState();
    expect(state.activeProjectId).toBe('project-new');
    expect(state.activeSessionId).toBe('');
    expect(state.sessions).toEqual([]);
    expect(state.messages).toEqual([]);
    expect(state.cloudFiles).toEqual([]);
    expect(state.pendingMessageFiles).toEqual([]);
    expect(state.artifacts).toEqual([]);
    expect(state.planSteps).toEqual([]);
    expect(state.runs).toEqual([]);
    expect(state.artifactPreview).toEqual({ kind: 'empty' });
  });

  it('keeps the stream and run active while cancellation is only accepted', async () => {
    client.cancelRun.mockResolvedValue({ accepted: true, terminated: false, namespace_reset: false });
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useBiomniStore.getState().stopStreaming();
    expect(client.abortActiveStream).not.toHaveBeenCalled();
    expect(useBiomniStore.getState().isStreaming).toBe(true);
    expect(useBiomniStore.getState().activeRunId).toBe('run-active');
  });

  it('does not hide a cancellation failure or unlock the composer', async () => {
    client.cancelRun.mockRejectedValue(new Error('Runtime unavailable'));
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useBiomniStore.getState().stopStreaming();
    expect(client.abortActiveStream).not.toHaveBeenCalled();
    expect(useBiomniStore.getState().isStreaming).toBe(true);
    expect(useBiomniStore.getState().errorMessage).toContain('Runtime unavailable');
  });

  it('aborts only after termination is confirmed and explains namespace reset', async () => {
    client.cancelRun.mockResolvedValue({ accepted: true, terminated: true, namespace_reset: true });
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useBiomniStore.getState().stopStreaming();
    expect(client.abortActiveStream).toHaveBeenCalledOnce();
    expect(useBiomniStore.getState().isStreaming).toBe(false);
    expect(useBiomniStore.getState().messages.some((message) => message.content.includes('变量已重置'))).toBe(true);
  });

  it('does not let a stale hydration overwrite a newly created project', async () => {
    let releaseProjects!: (projects: Array<{ id: string; title: string }>) => void;
    client.listProjects.mockReturnValue(new Promise((resolve) => { releaseProjects = resolve; }));
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    const hydration = useBiomniStore.getState().hydrateFromApi();
    await Promise.resolve();
    await useBiomniStore.getState().createProject();
    releaseProjects([{ id: 'project-old', title: 'Old project' }]);
    await hydration;

    expect(useBiomniStore.getState().activeProjectId).toBe('project-new');
    expect(useBiomniStore.getState().activeSessionId).toBe('');
  });

  it('does not let an in-flight session load overwrite a newly created project', async () => {
    let releaseProjection!: (projection: Record<string, unknown>) => void;
    client.getProjection.mockReturnValue(new Promise((resolve) => { releaseProjection = resolve; }));
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    const sessionLoad = useBiomniStore.getState().switchSession('session-old');
    await Promise.resolve();
    await useBiomniStore.getState().createProject();
    releaseProjection({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: null,
      governance: null,
    });
    await sessionLoad;

    expect(useBiomniStore.getState().activeProjectId).toBe('project-new');
    expect(useBiomniStore.getState().activeSessionId).toBe('');
  });

  it('refreshes only the active project task list after an upload', async () => {
    client.uploadFile.mockResolvedValue({
      id: 'file-new',
      name: 'matrix.csv',
      path: 'uploads/matrix.csv',
      mime_type: 'text/csv',
      size_bytes: 12,
    });
    client.listProjectTasks.mockResolvedValue([
      { id: 'session-new', project_id: 'project-new', title: 'New task' },
    ]);
    client.listSessions.mockResolvedValue([
      { id: 'session-old', project_id: 'project-old', title: 'Old task' },
    ]);
    useBiomniStore.setState({
      activeProjectId: 'project-new',
      activeSessionId: 'session-new',
      sessions: [],
      cloudFiles: [],
      pendingMessageFiles: [],
    });

    await useBiomniStore.getState().uploadCloudFiles([
      new File(['gene,count\nA,1\n'], 'matrix.csv', { type: 'text/csv' }),
    ]);

    expect(client.listProjectTasks).toHaveBeenCalledWith('project-new');
    expect(client.listSessions).not.toHaveBeenCalled();
    expect(useBiomniStore.getState().sessions.map((session) => session.id)).toEqual(['session-new']);
  });

  it('preserves run-scoped plan ids and cancellation status when refreshing a projection', async () => {
    client.getProjection.mockResolvedValue({
      session: { id: 'session-history', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [
        { id: 'run-cancelled', session_id: 'session-history', status: 'cancelled', started_at: '2026-10-08T01:00:00Z' },
        { id: 'run-retry', session_id: 'session-history', status: 'completed', started_at: '2026-10-08T02:00:00Z' },
      ],
      files: [],
      artifacts: [],
      plan: {
        steps: [
          { id: 'todo-run-cancelled-1', title: 'Interrupted work', status: 'in_progress' },
          { id: 'todo-run-retry-1', title: 'Retry complete', status: 'completed' },
        ],
      },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    client.listEvents.mockResolvedValue({ events: [] });

    await useBiomniStore.getState().switchSession('session-history');

    const state = useBiomniStore.getState();
    expect(state.planSteps.map((item) => item.id)).toEqual([
      'todo-run-cancelled-1',
      'todo-run-retry-1',
    ]);
    expect(state.runs.map((run) => run.rawStatus)).toEqual(['cancelled', 'completed']);
  });

  it('restores composer activity from a persisted running run when switching sessions', async () => {
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'running' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useBiomniStore.getState().switchSession('session-running');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: '等待运行结束确认',
    });
  });

  it('restores composer activity from the prefetched persisted session during hydration', async () => {
    localStorage.setItem('biomni.fusion.user-local-dev.activeSessionId', 'session-running');
    localStorage.setItem('biomni.fusion.user-local-dev.activeProjectId', 'project-old');
    client.listProjects.mockResolvedValue([{ id: 'project-old', title: 'Old project' }]);
    client.listProjectTasks.mockResolvedValue([{ id: 'session-running', project_id: 'project-old' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'running' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useBiomniStore.getState().hydrateFromApi();

    expect(useBiomniStore.getState()).toMatchObject({
      activeSessionId: 'session-running',
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: '等待运行结束确认',
    });
  });

  it('restores the durable cancellation wait state until termination is confirmed', async () => {
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'running' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    client.listEvents.mockResolvedValue({
      events: [{
        event_id: 'event-cancel-requested',
        run_id: 'run-running',
        session_id: 'session-running',
        sequence: 1,
        type: 'trace',
        payload: { type: 'trace', run_id: 'run-running', metadata: { phase: 'cancellation_requested' } },
        metadata: { phase: 'cancellation_requested' },
      }],
    });

    await useBiomniStore.getState().switchSession('session-running');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: '正在停止，等待执行结束确认',
    });
  });

  it('releases restored composer activity after cancellation is confirmed', async () => {
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-running' });
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'cancelled' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useBiomniStore.getState().switchSession('session-running');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: false,
      activeRunId: null,
      statusText: 'Ready',
    });
  });

  it('keeps the composer locked when the stream ends before run status can be refreshed', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-unconfirmed', content: 'accepted' });
    });
    client.listRuns.mockRejectedValue(new Error('projection temporarily unavailable'));
    client.getProjection.mockResolvedValue({ governance: null });

    await useBiomniStore.getState().submitMessage('continue analysis');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-unconfirmed',
      statusText: '等待运行结束确认',
    });
  });

  it.each([
    ['network error', new TypeError('network connection lost')],
    ['transport abort', new DOMException('stream interrupted', 'AbortError')],
  ])('keeps an accepted run active after a same-session %s', async (_label, streamError) => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-accepted', content: 'accepted' });
      throw streamError;
    });

    await useBiomniStore.getState().submitMessage('continue analysis');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-accepted',
      statusText: '等待运行结束确认',
    });
  });

  it.each([
    ['same', 'session-old'],
    ['other', 'session-other'],
  ])('does not implicitly cancel a restored run when switching to the %s session', async (_label, sessionId) => {
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-restored' });
    client.getProjection.mockResolvedValue({
      session: { id: sessionId, project_id: 'project-old', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useBiomniStore.getState().switchSession(sessionId);

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it.each([
    ['same', 'session-old'],
    ['other', 'session-other'],
  ])('keeps the restored run locked when the %s session projection fails', async (_label, sessionId) => {
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
    });
    client.getProjection.mockRejectedValue(new Error('projection unavailable'));

    await useBiomniStore.getState().switchSession(sessionId);

    expect(useBiomniStore.getState()).toMatchObject({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
      statusText: 'Session needs attention',
    });
    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('keeps the restored run locked when event restoration fails after projection', async () => {
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
    });
    client.getProjection.mockResolvedValue({
      session: { id: 'session-other', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-other', session_id: 'session-other', status: 'running' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    client.listEvents.mockRejectedValue(new Error('events unavailable'));

    await useBiomniStore.getState().switchSession('session-other');

    expect(useBiomniStore.getState()).toMatchObject({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
      statusText: 'Session needs attention',
    });
    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('does not implicitly cancel a restored run when starting a new session', () => {
    useBiomniStore.setState({ isStreaming: true, activeRunId: 'run-restored' });

    useBiomniStore.getState().startNewSession();

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('does not implicitly cancel a restored run while auth hydration selects a session', async () => {
    useBiomniStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
    });
    client.listProjects.mockResolvedValue([{ id: 'project-old', title: 'Old project' }]);
    client.listProjectTasks.mockResolvedValue([{ id: 'session-old', project_id: 'project-old' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useBiomniStore.getState().hydrateFromApi();

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('keeps the pending-cancellation label after refreshing the same running run', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-stopping', content: 'accepted' });
      useBiomniStore.setState({ statusText: '正在停止，等待执行结束确认' });
    });
    client.listRuns.mockResolvedValue([
      { id: 'run-stopping', session_id: 'session-old', status: 'running' },
    ]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      runs: [{ id: 'run-stopping', session_id: 'session-old', status: 'running' }],
      active_run: { id: 'run-stopping', session_id: 'session-old', status: 'running' },
      governance: null,
    });

    await useBiomniStore.getState().submitMessage('stop after this step');

    expect(useBiomniStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-stopping',
      statusText: '正在停止，等待执行结束确认',
    });
  });

  it('forwards a confirmed design only with the message that submitted it', async () => {
    useBiomniStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      pendingMessageFiles: ['uploads/counts.csv', 'uploads/metadata.csv'],
    });
    const designContext = {
      modality: 'bulk_rna_seq' as const,
      matrix_file_id: 'matrix-id',
      metadata_file_id: 'metadata-id',
      condition_col: 'condition',
      contrast: ['treated', 'control'] as [string, string],
      covariates: [],
    };

    await useBiomniStore.getState().submitMessage('Compare the groups', designContext);

    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-old',
      'Compare the groups',
      ['uploads/counts.csv', 'uploads/metadata.csv'],
      expect.any(Function),
      undefined,
      designContext,
    );
  });

  it('exports the dossier for the analysis run projected by governance', async () => {
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await useBiomniStore.getState().exportDossier();

    expect(client.downloadResearchDossier).toHaveBeenCalledWith('session-old', 'run-analysis-1');
  });

  it('forwards and preserves the signed analysis run identity', async () => {
    const signoff = {
      signoff_id: 'signoff-1',
      run_id: 'run-analysis-1',
      session_id: 'session-old',
      signer_name: 'Scientist',
      signer_role: 'PI',
      decision: 'approved',
      signature_hash: 'hash',
      signed_at: '2026-10-11T00:00:00Z',
    };
    client.submitScientistSignoff.mockResolvedValue({
      status: 'signed',
      signoff,
      report: {
        report_id: 'report-1',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        title: 'Report',
        abstract: 'Summary',
        markdown_content: '# Report',
      },
    });
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });

    expect(client.submitScientistSignoff).toHaveBeenCalledWith('session-old', {
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });
    expect(useBiomniStore.getState().governance).toMatchObject({
      analysis_run_id: 'run-analysis-1',
      signoff,
    });
  });

  it('does not attach an older run sign-off to the current analysis', async () => {
    const currentSignoff = {
      signoff_id: 'signoff-current',
      run_id: 'run-analysis-2',
      session_id: 'session-old',
      signer_name: 'Current scientist',
      signer_role: 'PI',
      decision: 'approved',
      signature_hash: 'current-hash',
      signed_at: '2026-10-11T00:00:00Z',
    };
    const olderSignoff = { ...currentSignoff, signoff_id: 'signoff-old', run_id: 'run-analysis-1' };
    client.submitScientistSignoff.mockResolvedValue({
      status: 'signed',
      signoff: olderSignoff,
      report: {
        report_id: 'report-old',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        title: 'Old report',
        abstract: 'Summary',
        markdown_content: '# Old report',
      },
    });
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-2',
        contract: null,
        manifest: null,
        claims: [],
        signoff: currentSignoff,
      },
    });

    const result = await useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });

    expect(result?.signoff).toEqual(olderSignoff);
    expect(useBiomniStore.getState().governance?.signoff).toEqual(currentSignoff);
  });

  it('does not attach a completed sign-off after the user switches sessions', async () => {
    let resolveSignoff!: (value: Record<string, unknown>) => void;
    client.submitScientistSignoff.mockReturnValue(new Promise((resolve) => { resolveSignoff = resolve; }));
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const pending = useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });
    useBiomniStore.setState({
      activeSessionId: 'session-new',
      governance: {
        analysis_run_id: 'run-analysis-new',
        contract: null,
        manifest: null,
        claims: [],
      },
    });
    resolveSignoff({
      status: 'signed',
      signoff: {
        signoff_id: 'signoff-old',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        signer_name: 'Scientist',
        signer_role: 'PI',
        decision: 'approved',
        signature_hash: 'hash',
        signed_at: '2026-10-11T00:00:00Z',
      },
      report: {
        report_id: 'report-old',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        title: 'Old report',
        abstract: 'Summary',
        markdown_content: '# Old report',
      },
    });
    await pending;

    expect(useBiomniStore.getState().activeSessionId).toBe('session-new');
    expect(useBiomniStore.getState().governance).toMatchObject({
      analysis_run_id: 'run-analysis-new',
    });
    expect(useBiomniStore.getState().governance?.signoff).toBeUndefined();
  });

  it('surfaces sign-off warnings without rejecting a valid same-session response', async () => {
    client.submitScientistSignoff.mockResolvedValue({
      status: 'signed',
      warnings: ['Memory distillation failed; the signed report is still valid.'],
      signoff: {
        signoff_id: 'signoff-1',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        signer_name: 'Scientist',
        signer_role: 'PI',
        decision: 'approved',
        signature_hash: 'hash',
        signed_at: '2026-10-11T00:00:00Z',
      },
      report: {
        report_id: 'report-1',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        title: 'Report',
        abstract: 'Summary',
        markdown_content: '# Report',
      },
    });
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const result = await useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });

    expect(result?.status).toBe('signed');
    expect(useBiomniStore.getState().errorMessage).toContain('Memory distillation failed');
  });

  it('rejects a sign-off response whose report identity does not match the request', async () => {
    client.submitScientistSignoff.mockResolvedValue({
      status: 'signed',
      signoff: {
        signoff_id: 'signoff-1',
        run_id: 'run-analysis-1',
        session_id: 'session-old',
        signer_name: 'Scientist',
        signer_role: 'PI',
        decision: 'approved',
        signature_hash: 'hash',
        signed_at: '2026-10-11T00:00:00Z',
      },
      report: {
        report_id: 'report-wrong',
        run_id: 'run-analysis-2',
        session_id: 'session-old',
        title: 'Wrong report',
        abstract: 'Summary',
        markdown_content: '# Wrong report',
      },
    });
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await expect(useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    })).rejects.toThrow('identity mismatch');

    expect(useBiomniStore.getState().governance?.signoff).toBeUndefined();
    expect(useBiomniStore.getState().errorMessage).toContain('identity mismatch');
  });

  it('does not expose an old sign-off request failure after switching sessions', async () => {
    let rejectSignoff!: (reason: Error) => void;
    client.submitScientistSignoff.mockReturnValue(new Promise((_resolve, reject) => { rejectSignoff = reject; }));
    useBiomniStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const pending = useBiomniStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
    });
    useBiomniStore.setState({
      activeSessionId: 'session-new',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-new',
        contract: null,
        manifest: null,
        claims: [],
      },
    });
    rejectSignoff(new Error('Old session request failed'));

    await expect(pending).rejects.toThrow('Old session request failed');
    expect(useBiomniStore.getState().activeSessionId).toBe('session-new');
    expect(useBiomniStore.getState().errorMessage).toBeNull();
  });

  it('rolls back only the rejected optimistic design message and restores user input on 422', async () => {
    const originalMessages = [{ id: 'existing', role: 'assistant' as const, content: 'previous result' }];
    const originalSessions = [{ id: 'session-old', project_id: 'project-old', title: null }];
    useBiomniStore.setState({
      messages: originalMessages,
      sessions: originalSessions,
      composerDraft: 'Compare treated and control',
      pendingMessageFiles: ['uploads/counts.csv', 'uploads/metadata.csv'],
    });
    client.streamMessage.mockRejectedValue(new ApiStatusError(
      'SSE request',
      new Response('', { status: 422 }),
      '{"detail":"Unknown condition column"}',
    ));
    const designContext = {
      modality: 'bulk_rna_seq' as const,
      matrix_file_id: 'matrix-id',
      metadata_file_id: 'metadata-id',
      condition_col: 'missing',
      contrast: ['treated', 'control'] as [string, string],
      covariates: [],
    };

    await expect(useBiomniStore.getState().submitMessage('Compare treated and control', designContext))
      .rejects.toMatchObject({ status: 422 });

    const state = useBiomniStore.getState();
    expect(state.messages).toEqual(originalMessages);
    expect(state.sessions).toEqual(originalSessions);
    expect(state.pendingMessageFiles).toEqual(['uploads/counts.csv', 'uploads/metadata.csv']);
    expect(state.composerDraft).toBe('Compare treated and control');
    expect(state.isStreaming).toBe(false);
    expect(state.activeRunId).toBeNull();
  });

  it('reports acceptance once on the first guarded SSE event', async () => {
    const onAccepted = vi.fn();
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-accepted', content: 'accepted' });
    });

    await useBiomniStore.getState().submitMessage('ordinary request', undefined, onAccepted);

    expect(onAccepted).toHaveBeenCalledOnce();
  });

});


describe('artifact preview selection ownership', () => {
  function deferred() {
    let resolve!: (value: { kind: string; name: string; content: string }) => void;
    let reject!: (error: Error) => void;
    const promise = new Promise<{ kind: string; name: string; content: string }>((yes, no) => {
      resolve = yes;
      reject = no;
    });
    return { promise, resolve, reject };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    useBiomniStore.setState({
      activeSessionId: 'session-preview',
      cloudFiles: [{ id: 'file-a', filename: 'input.csv', size: '1 B', type: 'data', generatedAt: 'now' }],
      artifacts: [
        { id: 'artifact-a', filename: 'results.csv', size: '1 B', type: 'data', generatedAt: 'now' },
        { id: 'artifact-b', filename: 'results.csv', size: '2 B', type: 'data', generatedAt: 'later' },
      ],
      artifactPreview: { kind: 'image', name: 'old.png', contentUrl: '/old-version/content' },
      statusText: 'Ready',
      errorMessage: null,
    });
  });

  it.each([
    ['artifact', 'artifact'], ['file', 'artifact'], ['artifact', 'file'],
  ] as const)('ignores a slow %s after selecting another %s', async (first, second) => {
    const pending = deferred();
    const latest = { kind: 'text', name: 'latest.txt', content: 'latest result' };
    (first === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    (second === 'file' ? client.previewFile : client.previewArtifact).mockResolvedValueOnce(latest);
    const state = useBiomniStore.getState();
    const oldRequest = first === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    await (second === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-b'));
    pending.resolve({ kind: 'text', name: 'old.txt', content: 'stale result' });
    await oldRequest;
    expect(useBiomniStore.getState().artifactPreview).toMatchObject(latest);
  });

  it.each(['file', 'artifact'] as const)('clears prior preview while %s is loading', async (kind) => {
    const pending = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    const state = useBiomniStore.getState();
    const request = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    expect(useBiomniStore.getState().artifactPreview).toMatchObject({
      kind: 'text', name: kind === 'file' ? 'input.csv' : 'results.csv', content: 'Loading preview…',
    });
    expect(useBiomniStore.getState().artifactPreview.contentUrl).toBeUndefined();
    pending.resolve({ kind: 'text', name: 'new.txt', content: 'new' });
    await request;
  });

  it.each(['file', 'artifact'] as const)('uses distinct loading objects for same-name %s selections', async (kind) => {
    const first = deferred();
    const second = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact)
      .mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const state = useBiomniStore.getState();
    const a = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    const firstLoading = useBiomniStore.getState().artifactPreview;
    const b = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-b');
    const secondLoading = useBiomniStore.getState().artifactPreview;
    expect(secondLoading).not.toBe(firstLoading);
    first.reject(new Error('old preview failed'));
    await a;
    expect(useBiomniStore.getState().artifactPreview).toBe(secondLoading);
    expect(useBiomniStore.getState().errorMessage).toBeNull();
    second.resolve({ kind: 'text', name: 'results.csv', content: 'new version' });
    await b;
    expect(useBiomniStore.getState().artifactPreview.content).toBe('new version');
  });

  it.each(['file', 'artifact'] as const)('reports current %s preview failures honestly', async (kind) => {
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockRejectedValueOnce(new Error('current preview failed'));
    const state = useBiomniStore.getState();
    await (kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a'));
    expect(useBiomniStore.getState().errorMessage).toBe('current preview failed');
    expect(useBiomniStore.getState().artifactPreview.kind).toBe('text');
    expect(useBiomniStore.getState().statusText).toBe('Preview needs attention');
  });

  it.each([
    ['file', 'close', 'success'], ['file', 'close', 'error'],
    ['artifact', 'close', 'success'], ['artifact', 'close', 'error'],
    ['file', 'session', 'success'], ['file', 'session', 'error'],
    ['artifact', 'session', 'success'], ['artifact', 'session', 'error'],
  ] as const)('ignores late %s %s preview %s', async (kind, action, outcome) => {
    const pending = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    const state = useBiomniStore.getState();
    const request = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    if (action === 'close') state.clearArtifactPreview();
    else useBiomniStore.setState({ activeSessionId: 'another-session', artifactPreview: { kind: 'empty' } });
    useBiomniStore.setState({ statusText: 'Other action', errorMessage: null });
    if (outcome === 'success') pending.resolve({ kind: 'text', name: 'stale.txt', content: 'stale' });
    else pending.reject(new Error('stale failure'));
    await request;
    expect(useBiomniStore.getState().artifactPreview).toEqual({ kind: 'empty' });
    expect(useBiomniStore.getState().statusText).toBe('Other action');
    expect(useBiomniStore.getState().errorMessage).toBeNull();
  });

  it('keeps metadata-only previews available without a session', async () => {
    useBiomniStore.setState({ activeSessionId: '' });
    await useBiomniStore.getState().previewCloudFile('file-a');
    expect(useBiomniStore.getState().artifactPreview.content).toContain('input.csv');
    await useBiomniStore.getState().previewArtifact('artifact-a');
    expect(useBiomniStore.getState().artifactPreview.content).toContain('results.csv');
    expect(client.previewFile).not.toHaveBeenCalled();
    expect(client.previewArtifact).not.toHaveBeenCalled();
  });
});
