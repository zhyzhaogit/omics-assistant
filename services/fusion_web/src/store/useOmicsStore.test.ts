import { beforeEach, describe, expect, it, vi } from 'vitest';

const client = vi.hoisted(() => ({
  disconnectActiveStream: vi.fn(),
  cancelRun: vi.fn(),
  compactSession: vi.fn(),
  createProject: vi.fn(),
  createSession: vi.fn(),
  createTemplate: vi.fn(),
  decidePlanApproval: vi.fn(),
  deleteSession: vi.fn(),
  deleteTemplate: vi.fn(),
  downloadResearchDossier: vi.fn(),
  getCapabilities: vi.fn(),
  getPlanApproval: vi.fn(),
  getProjection: vi.fn(),
  getScientificReport: vi.fn(),
  listEvents: vi.fn(),
  listFiles: vi.fn(),
  listRuns: vi.fn(),
  listArtifacts: vi.fn(),
  listPlan: vi.fn(),
  listProjectTasks: vi.fn(),
  listProjects: vi.fn(),
  listSessions: vi.fn(),
  listSkills: vi.fn(),
  listTemplates: vi.fn(),
  loadExampleDataset: vi.fn(),
  streamMessage: vi.fn(),
  streamRunEvents: vi.fn(),
  submitScientistSignoff: vi.fn(),
  uploadFile: vi.fn(),
  previewFile: vi.fn(),
  previewArtifact: vi.fn(),
}));

vi.mock('../api/fusionClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/fusionClient')>();
  return { ...actual, fusionClient: client };
});

import {
  __setReconnectDelayForTests,
  isAwaitingStopConfirmation,
  STOP_CONFIRMATION_STATUS_TEXT,
  useOmicsStore,
} from './useOmicsStore';
import { useUiStore } from './uiStore';
import { clearActiveSessionId, extractLatestStopProof, persistActiveSessionId } from './storeHelpers';
import { ApiStatusError, FusionClient } from '../api/fusionClient';
import { AuthExpiredError } from '../auth/authClient';

const storageValues = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    get length() {
      return storageValues.size;
    },
    clear: () => storageValues.clear(),
    getItem: (key: string) => storageValues.get(key) ?? null,
    key: (index: number) => [...storageValues.keys()][index] ?? null,
    removeItem: (key: string) => storageValues.delete(key),
    setItem: (key: string, value: string) => storageValues.set(key, String(value)),
  } satisfies Storage,
});

describe('project context transitions', () => {
  function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (error: Error) => void;
    const promise = new Promise<T>((yes, no) => {
      resolve = yes;
      reject = no;
    });
    return { promise, resolve, reject };
  }

  beforeEach(() => {
    vi.clearAllMocks();
    useUiStore.getState().clearSelectedSkills();
    useUiStore.setState({ toasts: [], selectedModelProfileId: null });
    localStorage.clear();
    client.disconnectActiveStream.mockReturnValue(undefined);
    client.cancelRun.mockResolvedValue(undefined);
    client.createSession.mockResolvedValue({ id: 'session-created', project_id: 'project-old' });
    client.decidePlanApproval.mockResolvedValue({ approval: { status: 'approved' }, resumed: true });
    client.deleteSession.mockResolvedValue(undefined);
    client.getCapabilities.mockResolvedValue(null);
    client.getPlanApproval.mockResolvedValue({ status: 'idle' });
    client.listEvents.mockResolvedValue({ events: [] });
    client.listProjectTasks.mockResolvedValue([]);
    client.listSessions.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.streamMessage.mockResolvedValue(undefined);
    client.streamRunEvents.mockImplementation(() => new Promise(() => {}));
    client.downloadResearchDossier.mockResolvedValue(undefined);
    useOmicsStore.setState({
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
      lastSequenceByRun: {},
      executionMode: 'run',
      artifactAnchors: [],
      planApproval: { status: 'idle' },
      artifactPreview: { kind: 'text', content: 'old' },
    });
  });

  it.each([{ valid: [] }, { valid: ['valid'] }])('keeps explicit IDs and reports skips ($valid)', async ({ valid }) => {
    client.getProjection.mockResolvedValueOnce(null);
    useOmicsStore.setState({ locale: 'zh' });
    const ids = ['disabled', ...valid, 'custom:old'];
    for (const id of ids) {
      useUiStore.getState().addSelectedSkill(id, id === 'custom:old' ? 'original' : undefined);
    }
    client.streamMessage.mockImplementationOnce(async (_session, _message, _files, onEvent) => {
      onEvent({
        type: 'trace',
        run_id: 'run-selection',
        content: 'selection warning',
        metadata: {
          phase: 'skill_selection_warning',
          invalid_selected_skills: [
            { id: 'disabled', reason: 'disabled' },
            { id: 'custom:old', reason: 'unavailable' },
          ],
          selected_skill_ids: valid,
        },
      });
    });
    await useOmicsStore.getState().submitMessage('Review a table');
    expect(client.streamMessage.mock.calls[0][7]).toEqual(ids);
    expect(client.streamMessage.mock.calls[0][9]).toEqual({ 'custom:old': 'original' });
    expect(useUiStore.getState().selectedSkills).toEqual([]);
    const warning = useUiStore.getState().toasts[0].message;
    expect(warning).toContain('已停用');
    expect(warning).toContain('已删除、改名');
    expect(warning).toContain(valid.length ? '本次跳过' : '未预加载任何技能');
  });

  it.each([null, 'model-a'])('sends the selected custom row with profile %s without refetching', async (profile) => {
    client.getProjection.mockResolvedValueOnce(null);
    useUiStore.setState({ selectedModelProfileId: profile });
    useUiStore.getState().addSelectedSkill('custom:review', 'original');
    useUiStore.getState().addSelectedSkill('builtin');
    useUiStore.getState().toggleSelectedSkill('custom:other', 'row-2');
    useUiStore.getState().toggleSelectedSkill('custom:other');
    await useOmicsStore.getState().submitMessage('Check results');
    expect(client.listSkills).not.toHaveBeenCalled();
    expect(client.streamMessage.mock.calls[0].slice(7)).toEqual([
      ['custom:review', 'builtin'],
      profile,
      { 'custom:review': 'original' },
    ]);
    expect(useUiStore.getState().selectedCustomIds).toEqual({});
  });

  it('keeps both the original row and slug for retry after an unsuccessful request', async () => {
    useUiStore.getState().addSelectedSkill('custom:review', 'original');
    client.streamMessage.mockRejectedValueOnce(
      new ApiStatusError('SSE request', new Response('', { status: 429 }), 'busy'),
    );
    await useOmicsStore.getState().submitMessage('Check results');
    expect(useUiStore.getState().selectedSkills).toEqual(['custom:review']);
    expect(useUiStore.getState().selectedCustomIds).toEqual({ 'custom:review': 'original' });
  });

  it('cancels a pending custom selection on account change during session creation', async () => {
    const session = deferred<{ id: string }>();
    client.createSession.mockReturnValueOnce(session.promise);
    useOmicsStore.setState({ activeSessionId: '' });
    useUiStore.getState().hydrateUiPrefs('owner-1');
    useUiStore.getState().addSelectedSkill('custom:review', 'original');
    const pending = useOmicsStore.getState().submitMessage('Check results');
    useUiStore.getState().hydrateUiPrefs('owner-2');
    session.resolve({ id: 'previous-owner-session' });
    await pending;
    expect(client.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().activeSessionId).toBe('');
    expect(useOmicsStore.getState().isStreaming).toBe(false);
    expect(useUiStore.getState().selectedSkills).toEqual([]);
    expect(useUiStore.getState().selectedCustomIds).toEqual({});
  });

  it('clears the previous task when creating a project', async () => {
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    await useOmicsStore.getState().createProject();

    const state = useOmicsStore.getState();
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

  it('ignores a delayed cancellation response once a new run is active', async () => {
    const ack = deferred<unknown>();
    client.cancelRun.mockReturnValueOnce(ack.promise);
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'old', latestStopProof: null });
    const request = useOmicsStore.getState().stopStreaming();
    useOmicsStore.setState({ activeRunId: 'new', isStoppingRun: false });
    ack.resolve({ accepted: true, terminated: true, namespace_reset: true });
    await request;
    expect(client.disconnectActiveStream).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({ isStreaming: true, activeRunId: 'new', latestStopProof: null });
  });

  it('keeps the stream and run active while cancellation is only accepted', async () => {
    client.cancelRun.mockResolvedValue({ accepted: true, terminated: false, namespace_reset: false });
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useOmicsStore.getState().stopStreaming();
    expect(client.disconnectActiveStream).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().isStreaming).toBe(true);
    expect(useOmicsStore.getState().activeRunId).toBe('run-active');
  });

  it('does not hide a cancellation failure or unlock the composer', async () => {
    client.cancelRun.mockRejectedValue(new Error('Runtime unavailable'));
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useOmicsStore.getState().stopStreaming();
    expect(client.disconnectActiveStream).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().isStreaming).toBe(true);
    expect(useOmicsStore.getState().errorMessage).toContain('Runtime unavailable');
  });

  it('disconnects only after termination is confirmed and explains namespace reset', async () => {
    client.getProjection.mockRejectedValueOnce(new Error('offline'));
    client.cancelRun.mockResolvedValue({ accepted: true, terminated: true, namespace_reset: true });
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-active' });
    await useOmicsStore.getState().stopStreaming();
    expect(client.disconnectActiveStream).toHaveBeenCalledOnce();
    expect(useOmicsStore.getState().isStreaming).toBe(false);
    expect(useOmicsStore.getState().messages.some((message) => message.content.includes('变量已重置'))).toBe(true);
  });

  it('restores retry ownership after a confirmed stop while keeping the draft and reset notice', async () => {
    client.cancelRun.mockResolvedValueOnce({ accepted: true, terminated: true, namespace_reset: true });
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'session-old', project_id: 'project-old' },
      messages: [{ role: 'user', content: 'same', run_id: 'stopped', can_retry: true }],
    });
    client.listRuns.mockResolvedValueOnce([{ id: 'stopped', status: 'cancelled' }]);
    useOmicsStore.setState({
      isStreaming: true,
      activeRunId: 'stopped',
      composerDraft: 'next question',
      messages: [{ id: 'local', role: 'user', content: 'same' }],
      traces: [{ id: 'failed', runId: 'stopped', title: 'tool', status: 'failed', duration: '1s', details: 'error' }],
    });
    await useOmicsStore.getState().stopStreaming();
    const state = useOmicsStore.getState();
    expect(state.messages).toMatchObject([
      { role: 'user', runId: 'stopped', canRetry: true },
      { id: 'namespace-reset-stopped' },
    ]);
    expect(state.traces.map((trace) => trace.id)).toContain('failed');
    expect(state.latestStopProof?.runId).toBe('stopped');
    expect(state.composerDraft).toBe('next question');
    expect(state.pendingMessageFiles).toEqual(['old.csv']);
    client.getProjection.mockResolvedValueOnce(null);
    await state.retryMessage('stopped');
    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-old',
      'same',
      { retryRunId: 'stopped' },
      expect.any(Function),
    );
  });

  it('ignores late stop results after another load of the same session', async () => {
    const projection = deferred<Record<string, unknown>>();
    client.cancelRun.mockResolvedValueOnce({ accepted: true, terminated: true, namespace_reset: false });
    client.getProjection.mockReturnValueOnce(projection.promise);
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'stopped' });
    const stop = useOmicsStore.getState().stopStreaming();
    await vi.waitFor(() => expect(client.getProjection).toHaveBeenCalledWith('session-old'));
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'session-old' },
      messages: [{ role: 'user', content: 'new' }],
      runs: [{ id: 'new', status: 'completed' }],
      plan_approval: null,
    });
    await useOmicsStore.getState().switchSession('session-old');
    projection.resolve({
      session: { id: 'session-old' },
      messages: [{ role: 'user', content: 'old', run_id: 'stopped', can_retry: true }],
    });
    await stop;
    expect(useOmicsStore.getState()).toMatchObject({ messages: [{ content: 'new' }], runs: [{ id: 'new' }] });
  });

  it('does not let a stale hydration overwrite a newly created project', async () => {
    let releaseProjects!: (projects: Array<{ id: string; title: string }>) => void;
    client.listProjects.mockReturnValue(
      new Promise((resolve) => {
        releaseProjects = resolve;
      }),
    );
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    const hydration = useOmicsStore.getState().hydrateFromApi();
    await Promise.resolve();
    await useOmicsStore.getState().createProject();
    releaseProjects([{ id: 'project-old', title: 'Old project' }]);
    await hydration;

    expect(useOmicsStore.getState().activeProjectId).toBe('project-new');
    expect(useOmicsStore.getState().activeSessionId).toBe('');
  });

  it('does not let an in-flight session load overwrite a newly created project', async () => {
    let releaseProjection!: (projection: Record<string, unknown>) => void;
    client.getProjection.mockReturnValue(
      new Promise((resolve) => {
        releaseProjection = resolve;
      }),
    );
    client.createProject.mockResolvedValue({ id: 'project-new', title: 'New project' });

    const sessionLoad = useOmicsStore.getState().switchSession('session-old');
    await Promise.resolve();
    await useOmicsStore.getState().createProject();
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

    expect(useOmicsStore.getState().activeProjectId).toBe('project-new');
    expect(useOmicsStore.getState().activeSessionId).toBe('');
  });

  it('refreshes only the active project task list after an upload', async () => {
    client.uploadFile.mockResolvedValue({
      id: 'file-new',
      name: 'matrix.csv',
      path: 'uploads/matrix.csv',
      mime_type: 'text/csv',
      size_bytes: 12,
    });
    client.listProjectTasks.mockResolvedValue([{ id: 'session-new', project_id: 'project-new', title: 'New task' }]);
    client.listSessions.mockResolvedValue([{ id: 'session-old', project_id: 'project-old', title: 'Old task' }]);
    useOmicsStore.setState({
      activeProjectId: 'project-new',
      activeSessionId: 'session-new',
      sessions: [],
      cloudFiles: [],
      pendingMessageFiles: [],
    });

    await useOmicsStore
      .getState()
      .uploadCloudFiles([new File(['gene,count\nA,1\n'], 'matrix.csv', { type: 'text/csv' })]);

    expect(client.listProjectTasks).toHaveBeenCalledWith('project-new');
    expect(client.listSessions).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().sessions.map((session) => session.id)).toEqual(['session-new']);
  });

  it('waits for an in-flight upload before submitting its attachment', async () => {
    const upload = deferred<{
      id: string;
      name: string;
      path: string;
      mime_type: string;
      size_bytes: number;
    }>();
    client.uploadFile.mockReturnValue(upload.promise);
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      cloudFiles: [],
      pendingMessageFiles: [],
      isLoading: false,
      isStreaming: false,
    });

    const uploading = useOmicsStore
      .getState()
      .uploadCloudFiles([new File(['gene,count\nA,1\n'], 'matrix.csv', { type: 'text/csv' })]);
    const submitting = useOmicsStore.getState().submitMessage('Analyze this matrix');

    expect(client.streamMessage).not.toHaveBeenCalled();

    upload.resolve({
      id: 'file-new',
      name: 'matrix.csv',
      path: 'uploads/matrix.csv',
      mime_type: 'text/csv',
      size_bytes: 17,
    });
    await Promise.all([uploading, submitting]);

    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-old',
      'Analyze this matrix',
      ['uploads/matrix.csv'],
      expect.any(Function),
      undefined,
      undefined,
      'run',
    );
  });

  it('does not write a completed upload into a session selected later', async () => {
    const upload = deferred<{
      id: string;
      name: string;
      path: string;
      mime_type: string;
      size_bytes: number;
    }>();
    client.uploadFile.mockReturnValue(upload.promise);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-new', project_id: 'project-new', messages: [] },
      messages: [],
      runs: [],
      files: [{ id: 'file-existing', name: 'new.csv', path: 'uploads/new.csv', size_bytes: 3 }],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      cloudFiles: [],
      pendingMessageFiles: [],
    });

    const first = new File(['old'], 'old.csv', { type: 'text/csv' });
    const uploading = useOmicsStore.getState().uploadCloudFiles([first, new File(['queued'], 'queued.csv')]);
    await vi.waitFor(() => expect(client.uploadFile).toHaveBeenCalledWith('session-old', first));
    await useOmicsStore.getState().switchSession('session-new');
    upload.resolve({
      id: 'file-old',
      name: 'old.csv',
      path: 'uploads/old.csv',
      mime_type: 'text/csv',
      size_bytes: 3,
    });
    expect(await uploading).toBe(false);
    expect(client.uploadFile).toHaveBeenCalledOnce();
    expect(client.listProjectTasks).not.toHaveBeenCalledWith('project-old');
    expect(useOmicsStore.getState()).toMatchObject({
      activeProjectId: 'project-new',
      activeSessionId: 'session-new',
      pendingMessageFiles: [],
    });
    expect(useOmicsStore.getState().cloudFiles.map((file) => file.filename)).toEqual(['new.csv']);
  });

  it('does not let a delayed upload-created session reclaim a new blank task', async () => {
    const createdSession = deferred<{ id: string; project_id: string }>();
    client.createSession.mockReturnValue(createdSession.promise);
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: '',
      cloudFiles: [],
      pendingMessageFiles: [],
    });

    const uploading = useOmicsStore.getState().uploadCloudFiles([new File(['old'], 'old.csv', { type: 'text/csv' })]);
    await vi.waitFor(() => expect(client.createSession).toHaveBeenCalledWith('project-old'));
    useOmicsStore.getState().startNewSession();
    createdSession.resolve({ id: 'session-from-old-upload', project_id: 'project-old' });
    expect(await uploading).toBe(false);
    expect(client.createSession).toHaveBeenCalledOnce();
    expect(client.uploadFile).not.toHaveBeenCalled();
    expect(client.listProjectTasks).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({
      activeProjectId: 'project-old',
      activeSessionId: '',
      cloudFiles: [],
      pendingMessageFiles: [],
    });
  });

  it('does not block a new session submission on an upload owned by the prior session', async () => {
    const oldUpload = deferred<{
      id: string;
      name: string;
      path: string;
      mime_type: string;
      size_bytes: number;
    }>();
    client.uploadFile.mockReturnValueOnce(oldUpload.promise);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-new', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      cloudFiles: [],
      pendingMessageFiles: [],
    });

    const uploading = useOmicsStore.getState().uploadCloudFiles([new File(['old'], 'old.csv', { type: 'text/csv' })]);
    await Promise.resolve();
    await useOmicsStore.getState().switchSession('session-new');
    const submitting = useOmicsStore.getState().submitMessage('New task request');

    await vi.waitFor(() =>
      expect(client.streamMessage).toHaveBeenCalledWith(
        'session-new',
        'New task request',
        [],
        expect.any(Function),
        undefined,
        undefined,
        'run',
      ),
    );

    oldUpload.resolve({
      id: 'file-old',
      name: 'old.csv',
      path: 'uploads/old.csv',
      mime_type: 'text/csv',
      size_bytes: 3,
    });
    await Promise.all([uploading, submitting]);
  });

  it('waits for uploads added to the same task while submission is already waiting', async () => {
    const first = deferred<{
      id: string;
      name: string;
      path: string;
      mime_type: string;
      size_bytes: number;
    }>();
    const second = deferred<{
      id: string;
      name: string;
      path: string;
      mime_type: string;
      size_bytes: number;
    }>();
    client.uploadFile.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      cloudFiles: [],
      pendingMessageFiles: [],
      isStreaming: false,
    });

    const firstUpload = useOmicsStore.getState().uploadCloudFiles([new File(['one'], 'one.csv', { type: 'text/csv' })]);
    const submitting = useOmicsStore.getState().submitMessage('Analyze both files');
    const secondUpload = useOmicsStore
      .getState()
      .uploadCloudFiles([new File(['two'], 'two.csv', { type: 'text/csv' })]);
    first.resolve({ id: 'file-one', name: 'one.csv', path: 'uploads/one.csv', mime_type: 'text/csv', size_bytes: 3 });
    await firstUpload;

    expect(client.streamMessage).not.toHaveBeenCalled();

    second.resolve({ id: 'file-two', name: 'two.csv', path: 'uploads/two.csv', mime_type: 'text/csv', size_bytes: 3 });
    await Promise.all([secondUpload, submitting]);

    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-old',
      'Analyze both files',
      ['uploads/one.csv', 'uploads/two.csv'],
      expect.any(Function),
      undefined,
      undefined,
      'run',
    );
  });

  it('shares one created session across concurrent uploads from the same blank task', async () => {
    const createdSession = deferred<{ id: string; project_id: string }>();
    client.createSession.mockReturnValue(createdSession.promise);
    client.uploadFile.mockImplementation(async (_sessionId, file: File) => ({
      id: `file-${file.name}`,
      name: file.name,
      path: `uploads/${file.name}`,
      mime_type: file.type,
      size_bytes: file.size,
    }));
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: '',
      cloudFiles: [],
      pendingMessageFiles: [],
      isStreaming: false,
    });

    const firstUpload = useOmicsStore.getState().uploadCloudFiles([new File(['one'], 'one.csv', { type: 'text/csv' })]);
    const secondUpload = useOmicsStore
      .getState()
      .uploadCloudFiles([new File(['two'], 'two.csv', { type: 'text/csv' })]);
    const submitting = useOmicsStore.getState().submitMessage('Analyze both files');

    expect(client.createSession).toHaveBeenCalledTimes(1);
    expect(client.streamMessage).not.toHaveBeenCalled();

    createdSession.resolve({ id: 'session-shared', project_id: 'project-old' });
    await Promise.all([firstUpload, secondUpload, submitting]);

    expect(client.uploadFile).toHaveBeenCalledTimes(2);
    expect(client.uploadFile).toHaveBeenNthCalledWith(1, 'session-shared', expect.any(File));
    expect(client.uploadFile).toHaveBeenNthCalledWith(2, 'session-shared', expect.any(File));
    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-shared',
      'Analyze both files',
      ['uploads/one.csv', 'uploads/two.csv'],
      expect.any(Function),
      undefined,
      undefined,
      'run',
    );
  });

  it('does not let a prior stream refresh unlock or overwrite a newly selected running session', async () => {
    const oldRuns = deferred<Array<{ id: string; session_id: string; status: string }>>();
    const oldProjection = deferred<Record<string, unknown>>();
    client.streamMessage.mockResolvedValue(undefined);
    client.listRuns.mockReturnValueOnce(oldRuns.promise);
    client.listArtifacts.mockResolvedValueOnce([]);
    client.listPlan.mockResolvedValueOnce([]);
    client.getProjection.mockReturnValueOnce(oldProjection.promise).mockResolvedValueOnce({
      session: { id: 'session-new', project_id: 'project-new', messages: [] },
      messages: [],
      runs: [{ id: 'run-new', session_id: 'session-new', status: 'running' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      isStreaming: false,
      activeRunId: null,
    });

    const oldSubmission = useOmicsStore.getState().submitMessage('Old analysis');
    await vi.waitFor(() => expect(client.listRuns).toHaveBeenCalledWith('session-old'));
    await useOmicsStore.getState().switchSession('session-new');
    oldRuns.resolve([{ id: 'run-old', session_id: 'session-old', status: 'completed' }]);
    oldProjection.resolve({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      runs: [{ id: 'run-old', session_id: 'session-old', status: 'completed' }],
      governance: null,
    });
    await oldSubmission;

    expect(useOmicsStore.getState()).toMatchObject({
      activeProjectId: 'project-new',
      activeSessionId: 'session-new',
      isStreaming: true,
      activeRunId: 'run-new',
    });
    expect(useOmicsStore.getState().runs.map((run) => run.id)).toEqual(['run-new']);
  });

  it('does not let a slower project switch overwrite a later selection', async () => {
    const first = deferred<Array<{ id: string; project_id: string }>>();
    client.listProjectTasks
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce([{ id: 'session-new', project_id: 'project-new' }]);

    const oldSwitch = useOmicsStore.getState().switchProject('project-old');
    await Promise.resolve();
    await useOmicsStore.getState().switchProject('project-new');
    first.resolve([{ id: 'session-old', project_id: 'project-old' }]);
    await oldSwitch;

    expect(useOmicsStore.getState().activeProjectId).toBe('project-new');
    expect(useOmicsStore.getState().sessions.map((session) => session.id)).toEqual(['session-new']);
  });

  it('keeps the newly opened task and its draft when deletion of the previous task finishes', async () => {
    const deletion = deferred<void>();
    client.deleteSession.mockReturnValueOnce(deletion.promise);
    const pending = useOmicsStore.getState().deleteSession('session-old');
    client.getProjection.mockResolvedValueOnce({ session: { id: 'session-new', project_id: 'project-old' } });
    await useOmicsStore.getState().switchSession('session-new');
    useOmicsStore.getState().setComposerDraft('New task draft');
    deletion.resolve();
    await pending;
    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'session-new',
      loadedSessionId: 'session-new',
      composerDraft: 'New task draft',
    });
  });

  it('restores the task list and keeps the active draft when deleting a running task is rejected', async () => {
    client.deleteSession.mockRejectedValue(
      new ApiStatusError('Delete session', new Response('', { status: 409 }), '{"detail":"Session has an active run"}'),
    );
    useOmicsStore.setState({
      activeProjectId: 'project-old',
      activeSessionId: 'session-old',
      sessions: [{ id: 'session-old', project_id: 'project-old', title: 'Running task' }],
      composerDraft: 'Do not lose this draft',
      isStreaming: true,
      activeRunId: 'run-active',
    });

    await useOmicsStore.getState().deleteSession('session-old');

    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'session-old',
      composerDraft: 'Do not lose this draft',
      isStreaming: true,
      activeRunId: 'run-active',
      statusText: 'Delete needs attention',
    });
    expect(useOmicsStore.getState().sessions.map((session) => session.id)).toEqual(['session-old']);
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

    await useOmicsStore.getState().switchSession('session-history');

    const state = useOmicsStore.getState();
    expect(state.planSteps.map((item) => item.id)).toEqual(['todo-run-cancelled-1', 'todo-run-retry-1']);
    expect(state.runs.map((run) => run.rawStatus)).toEqual(['cancelled', 'completed']);
  });

  it('restores and auto-resumes a persisted running run when switching sessions', async () => {
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'running' }],
      events: { latest_sequence_by_run: { 'run-running': 4 }, count: 4 },
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useOmicsStore.getState().switchSession('session-running');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: 'Streaming',
      lastSequenceByRun: { 'run-running': 4 },
    });
    expect(client.streamRunEvents).toHaveBeenCalledWith(
      'session-running',
      'run-running',
      4,
      expect.objectContaining({ onEvent: expect.any(Function) }),
    );
  });

  it('restores and auto-resumes the prefetched persisted running session during hydration', async () => {
    localStorage.setItem('biomni.fusion.user-local-dev.activeSessionId', 'session-running');
    localStorage.setItem('biomni.fusion.user-local-dev.activeProjectId', 'project-old');
    client.listProjects.mockResolvedValue([{ id: 'project-old', title: 'Old project' }]);
    client.listProjectTasks.mockResolvedValue([{ id: 'session-running', project_id: 'project-old' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-running', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [{ id: 'run-running', session_id: 'session-running', status: 'running' }],
      events: { latest_sequence_by_run: { 'run-running': 7 }, count: 7 },
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useOmicsStore.getState().hydrateFromApi();

    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'session-running',
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: 'Streaming',
      lastSequenceByRun: { 'run-running': 7 },
    });
    expect(client.streamRunEvents).toHaveBeenCalledWith(
      'session-running',
      'run-running',
      7,
      expect.objectContaining({ onEvent: expect.any(Function) }),
    );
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
      events: [
        {
          event_id: 'event-cancel-requested',
          run_id: 'run-running',
          session_id: 'session-running',
          sequence: 1,
          type: 'trace',
          payload: { type: 'trace', run_id: 'run-running', metadata: { phase: 'cancellation_requested' } },
          metadata: { phase: 'cancellation_requested' },
        },
      ],
    });

    await useOmicsStore.getState().switchSession('session-running');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-running',
      statusText: '正在停止，等待执行结束确认',
    });
  });

  it('releases restored composer activity after cancellation is confirmed', async () => {
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-running' });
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

    await useOmicsStore.getState().switchSession('session-running');

    expect(useOmicsStore.getState()).toMatchObject({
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

    await useOmicsStore.getState().submitMessage('continue analysis');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-unconfirmed',
      statusText: '等待运行结束确认',
    });
  });

  it('prefers a projected terminal state over an earlier running list entry for the same run', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-finishing', content: 'accepted' });
    });
    client.listRuns.mockResolvedValue([{ id: 'run-finishing', session_id: 'session-old', status: 'running' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      runs: [{ id: 'run-finishing', session_id: 'session-old', status: 'completed' }],
      active_run: null,
      governance: null,
    });

    await useOmicsStore.getState().submitMessage('finish this analysis');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: false,
      activeRunId: null,
      statusText: 'Ready',
    });
    expect(useOmicsStore.getState().runs).toEqual([
      expect.objectContaining({ id: 'run-finishing', rawStatus: 'completed' }),
    ]);
  });

  it.each(['draft', 'explanation', 'revoked'])('handles %s on failure without a projection', async (kind) => {
    useOmicsStore.setState({
      messages: [{ id: 'streaming-assistant', role: 'assistant', runId: 'previous', content: 'previous reply' }],
    });
    client.streamMessage.mockImplementationOnce(async (_sid, _message, _files, emit) => {
      emit({ type: 'assistant_delta', run_id: 'a', content: 'draft' });
      if (kind === 'revoked') emit({ type: 'final_answer', run_id: 'a', content: 'premature' });
      emit({ type: 'error', run_id: 'a', content: 'archive failed', metadata: { error_code: 'finalization_failed' } });
      if (kind === 'explanation') emit({ type: 'final_answer', run_id: 'a', content: 'failure explanation' });
      emit({ type: 'done', run_id: 'a', metadata: { ok: false } });
    });
    client.listRuns.mockResolvedValueOnce([{ id: 'a', status: 'failed' }]);
    client.getProjection.mockRejectedValueOnce(new Error('offline'));
    await useOmicsStore.getState().submitMessage('question');
    expect(useOmicsStore.getState().messages.map((message) => message.content)).toEqual([
      'previous reply',
      'question',
      ...(kind === 'explanation' ? ['failure explanation'] : []),
    ]);
    expect(useOmicsStore.getState().errorMessage).toBe('archive failed');
  });

  it.each([true, false])('recovers one archive error when HTTP beats the SSE receipt (error seen=%s)', async (seen) => {
    const stream = deferred<void>();
    const archive = {
      session_id: 'session-old',
      run_id: 'a',
      sequence: 2,
      type: 'error',
      payload: { type: 'error', content: 'partial archive failed', metadata: { error_code: 'finalization_failed' } },
    };
    client.streamMessage.mockImplementationOnce(async (_sid, _msg, _files, emit) => {
      emit({ type: 'assistant_delta', run_id: 'a', sequence: 1, content: 'partial' });
      if (seen) emit({ ...archive.payload, run_id: 'a', sequence: 2 });
      await stream.promise;
    });
    client.listEvents.mockResolvedValueOnce({
      events: [{ ...archive, sequence: 1, payload: { ...archive.payload, run_id: 'b', content: 'foreign' } }, archive],
    });
    client.cancelRun.mockResolvedValueOnce({ accepted: true, terminated: true, namespace_reset: false });
    client.getProjection.mockRejectedValueOnce(new Error('offline'));
    const send = useOmicsStore.getState().submitMessage('stop me');
    await useOmicsStore.getState().stopStreaming();
    stream.resolve();
    await send;
    const state = useOmicsStore.getState();
    expect(state.errorMessage).toBe('partial archive failed');
    expect(state.latestStopProof).toMatchObject({ runId: 'a', terminated: true });
    expect(state.traces.filter((trace) => trace.metadata?.error_code === 'finalization_failed')).toHaveLength(1);
    expect(state.traces.filter((trace) => trace.eventType === 'run_cancelled')).toHaveLength(1);
    expect(state.messages.map((message) => message.content)).toEqual(['old', 'stop me']);
  });

  describe.each(['approvePlan', 'editAndResumePlan', 'rejectPlan'] as const)('%s ownership', (action) => {
    it.each(['success', 'error'])('ignores a late %s while another run streams', async (outcome) => {
      const decision = deferred<unknown>();
      client.decidePlanApproval.mockReturnValueOnce(decision.promise);
      useOmicsStore.setState({
        activeRunId: 'RA',
        isStreaming: true,
        planApproval: { status: 'pending', approvalId: 'approval-A', runId: 'RA', summary: 'A', steps: [] },
      });
      const submitted = useOmicsStore.getState()[action]('feedback');
      expect(client.decidePlanApproval).toHaveBeenCalledTimes(1);

      useOmicsStore.getState().disconnectActiveStream();
      useOmicsStore.setState({
        activeSessionId: 'B',
        loadedSessionId: 'B',
        activeRunId: 'RB',
        planApproval: { status: 'idle' },
        statusText: 'Streaming',
        messages: [],
      });
      useOmicsStore.getState().ensureRunStreamAttached('B', 'RB');
      try {
        const attached = useOmicsStore.getState();
        if (outcome === 'error') {
          decision.reject(new Error('A failed'));
        } else {
          decision.resolve({
            run: { id: 'RA', session_id: 'session-old', status: action === 'rejectPlan' ? 'cancelled' : 'running' },
          });
        }
        await submitted;
        expect(useOmicsStore.getState()).toBe(attached);
        expect(client.streamRunEvents).toHaveBeenCalledTimes(1);
        const { onEvent } = client.streamRunEvents.mock.calls[0][3];
        onEvent({ type: 'assistant_delta', run_id: 'RB', sequence: 1, content: 'B continues' });
        onEvent.flush();
        expect(useOmicsStore.getState().messages.map((message) => message.content)).toEqual(['B continues']);
      } finally {
        useOmicsStore.getState().disconnectActiveStream();
      }
    });
  });

  it('checks a long pending stop slowly and stops reading on disconnect', async () => {
    vi.useFakeTimers();
    try {
      const run = { id: 'long-stop', session_id: 'session-old', status: 'running' };
      useOmicsStore.setState({ isStreaming: true, isStoppingRun: true, activeRunId: run.id, latestStopProof: null });
      client.getProjection.mockResolvedValue({ runs: [run] });
      client.streamRunEvents.mockResolvedValue(undefined);
      useOmicsStore.getState().ensureRunStreamAttached(run.session_id, run.id);
      await vi.advanceTimersByTimeAsync(59999);
      expect(client.streamRunEvents).toHaveBeenCalledTimes(6);
      expect(useOmicsStore.getState()).toMatchObject({
        isStreaming: true,
        isStoppingRun: true,
        statusText: STOP_CONFIRMATION_STATUS_TEXT,
        latestStopProof: null,
      });
      await vi.advanceTimersByTimeAsync(1);
      expect(client.streamRunEvents).toHaveBeenCalledTimes(7);
      useOmicsStore.getState().disconnectActiveStream();
      await vi.advanceTimersByTimeAsync(120000);
      expect(client.streamRunEvents).toHaveBeenCalledTimes(7);
      expect(client.streamMessage).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
      client.getProjection.mockReset();
      client.streamRunEvents.mockReset();
    }
  });

  it.each([
    true,
    false,
  ])('settles when the pending reader misses its entire terminal tail (valid receipt=%s)', async (valid) => {
    const run = { id: 'missed-stop', session_id: 'session-old', status: 'running' };
    client.streamMessage.mockImplementationOnce(async (_sid, _msg, _files, emit) => {
      emit({ type: 'trace', run_id: run.id, sequence: 1, metadata: { phase: 'cancellation_requested' } });
    });
    client.streamRunEvents.mockResolvedValueOnce(undefined);
    client.getProjection.mockResolvedValueOnce({ runs: [run] }).mockResolvedValueOnce({
      runs: [{ ...run, status: 'cancelled' }],
      events: { latest_sequence_by_run: { [run.id]: 3 } },
    });
    const record = { run_id: run.id, session_id: run.session_id };
    client.listEvents.mockResolvedValueOnce({
      events: [
        {
          ...record,
          type: 'error',
          sequence: 2,
          payload: { type: 'error', content: 'archive failed', metadata: { error_code: 'finalization_failed' } },
        },
        {
          ...record,
          type: 'run_cancelled',
          sequence: 3,
          metadata: { accepted: true, terminated: valid, namespace_reset: false },
        },
      ],
    });
    try {
      await useOmicsStore.getState().submitMessage('stop');
      await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
      expect(useOmicsStore.getState()).toMatchObject({
        isStoppingRun: false,
        latestStopProof: valid ? { runId: run.id, terminated: true } : null,
        lastSequenceByRun: { [run.id]: valid ? 3 : 2 },
        errorMessage: 'archive failed',
      });
      expect(client.streamRunEvents).toHaveBeenCalledOnce();
    } finally {
      useOmicsStore.getState().disconnectActiveStream();
      client.listEvents.mockReset();
    }
  });

  it('tails a pending stop across empty EOFs with backoff until the receipt arrives', async () => {
    const run = { id: 'pending-stop', session_id: 'session-old', status: 'running' };
    const delay = vi.fn().mockResolvedValue(undefined);
    __setReconnectDelayForTests(delay);
    try {
      client.streamMessage.mockImplementationOnce(async (_sid, _msg, _files, emit) => {
        emit({ type: 'trace', run_id: run.id, sequence: 1, metadata: { phase: 'cancellation_requested' } });
      });
      client.getProjection.mockResolvedValue({ runs: [run], events: { latest_sequence_by_run: { [run.id]: 1 } } });
      client.streamRunEvents
        .mockResolvedValueOnce(undefined)
        .mockImplementationOnce(async (_sid, id, _, { onEvent }) => {
          client.getProjection.mockResolvedValueOnce({ runs: [{ ...run, status: 'cancelled' }] });
          onEvent({
            type: 'run_cancelled',
            session_id: run.session_id,
            run_id: id,
            sequence: 2,
            metadata: { accepted: true, terminated: true, namespace_reset: false },
          });
        });
      await useOmicsStore.getState().submitMessage('stop');
      await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
      expect(useOmicsStore.getState().latestStopProof?.runId).toBe(run.id);
      expect(useOmicsStore.getState().isStoppingRun).toBe(false);
      expect(client.streamRunEvents.mock.calls.map((call) => call[2])).toEqual([1, 1]);
      expect(delay).toHaveBeenCalledWith(1000);
      expect(client.streamMessage).toHaveBeenCalledOnce();
      expect(client.cancelRun).not.toHaveBeenCalled();
    } finally {
      __setReconnectDelayForTests(null);
      useOmicsStore.getState().disconnectActiveStream();
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
    }
  });

  it.each(['failed', 'cancelled'])('installs the new projected turn after a %s run', async (status) => {
    const next = { id: 'b', session_id: 'session-old', status: 'running' };
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'session-old' },
      runs: [next, { id: 'a', status, error_summary: 'A failed' }],
      active_run: next,
      messages: [
        { role: 'user', content: 'question A', run_id: 'a' },
        { role: 'user', content: 'question B', run_id: 'b' },
      ],
    });
    if (status === 'cancelled') {
      useOmicsStore.setState({ isStreaming: true, activeRunId: 'a' });
      client.cancelRun.mockResolvedValueOnce({ accepted: true, terminated: true, namespace_reset: false });
      await useOmicsStore.getState().stopStreaming();
    } else {
      client.streamMessage.mockImplementationOnce(async (_sid, _message, _files, emit) => {
        emit({ type: 'assistant_delta', run_id: 'a', content: 'draft A' });
      });
      await useOmicsStore.getState().submitMessage('question A');
    }
    expect(useOmicsStore.getState().messages.map((message) => message.content)).toEqual(['question A', 'question B']);
    expect(useOmicsStore.getState()).toMatchObject({ activeRunId: 'b', isStreaming: true, errorMessage: null });
    expect(client.streamRunEvents).toHaveBeenCalledWith('session-old', 'b', 0, expect.any(Object));
    expect(client.streamMessage).toHaveBeenCalledTimes(status === 'cancelled' ? 0 : 1);
  });

  it('keeps a newer projected active run locked while resolving an older run terminal state', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-old', content: 'accepted' });
    });
    client.listRuns.mockResolvedValue([{ id: 'run-old', session_id: 'session-old', status: 'running' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      runs: [
        { id: 'run-old', session_id: 'session-old', status: 'completed' },
        { id: 'run-new', session_id: 'session-old', status: 'running' },
      ],
      active_run: { id: 'run-new', session_id: 'session-old', status: 'running' },
      governance: null,
    });

    await useOmicsStore.getState().submitMessage('old request');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-new',
      statusText: '等待运行结束确认',
    });
    expect(useOmicsStore.getState().runs).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ id: 'run-old', rawStatus: 'completed' }),
        expect.objectContaining({ id: 'run-new', rawStatus: 'running' }),
      ]),
    );
  });

  it.each([
    ['network error', new TypeError('network connection lost')],
    ['transport abort', new DOMException('stream interrupted', 'AbortError')],
  ])('keeps an accepted run active after a same-session %s', async (_label, streamError) => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-accepted', content: 'accepted' });
      throw streamError;
    });

    await useOmicsStore.getState().submitMessage('continue analysis');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-accepted',
      statusText: '等待运行结束确认',
    });
  });

  it.each([
    ['same', 'session-old'],
    ['other', 'session-other'],
  ])('does not implicitly cancel a restored run when switching to the %s session', async (_label, sessionId) => {
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-restored' });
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

    await useOmicsStore.getState().switchSession(sessionId);

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it.each([
    ['same', 'session-old'],
    ['other', 'session-other'],
  ])('keeps the restored run locked when the %s session projection fails', async (_label, sessionId) => {
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
    });
    client.getProjection.mockRejectedValue(new Error('projection unavailable'));

    await useOmicsStore.getState().switchSession(sessionId);

    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
      statusText: 'Session needs attention',
    });
    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('keeps the restored run locked when event restoration fails after projection', async () => {
    useOmicsStore.setState({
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

    await useOmicsStore.getState().switchSession('session-other');

    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'session-old',
      isStreaming: true,
      activeRunId: 'run-restored',
      statusText: 'Session needs attention',
    });
    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('does not implicitly cancel a restored run when starting a new session', () => {
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-restored' });

    useOmicsStore.getState().startNewSession();

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('does not implicitly cancel a restored run while auth hydration selects a session', async () => {
    useOmicsStore.setState({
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

    await useOmicsStore.getState().hydrateFromApi();

    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('keeps the pending-cancellation label after refreshing the same running run', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({ type: 'trace', run_id: 'run-stopping', content: 'accepted' });
      useOmicsStore.setState({ statusText: '正在停止，等待执行结束确认' });
    });
    client.listRuns.mockResolvedValue([{ id: 'run-stopping', session_id: 'session-old', status: 'running' }]);
    client.getProjection.mockResolvedValue({
      session: { id: 'session-old', project_id: 'project-old', messages: [] },
      runs: [{ id: 'run-stopping', session_id: 'session-old', status: 'running' }],
      active_run: { id: 'run-stopping', session_id: 'session-old', status: 'running' },
      governance: null,
    });

    await useOmicsStore.getState().submitMessage('stop after this step');

    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-stopping',
      statusText: '正在停止，等待执行结束确认',
    });
  });

  it('forwards a confirmed design only with the message that submitted it', async () => {
    useOmicsStore.setState({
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

    await useOmicsStore.getState().submitMessage('Compare the groups', designContext);

    expect(client.streamMessage).toHaveBeenCalledWith(
      'session-old',
      'Compare the groups',
      ['uploads/counts.csv', 'uploads/metadata.csv'],
      expect.any(Function),
      undefined,
      designContext,
      'run',
    );
  });

  it('keeps only the requested report across overlapping runs and sessions', async () => {
    const first = deferred<unknown>();
    const next = { session_id: 'session-old', run_id: 'second' };
    client.getScientificReport.mockReturnValueOnce(first.promise).mockResolvedValueOnce(next);
    const load = useOmicsStore.getState().loadScientificReport;
    const pending = load('first');
    await load('second');
    first.resolve({ session_id: 'session-old', run_id: 'first' });
    expect(await pending).toBeNull();
    expect(useOmicsStore.getState().scientificReport).toEqual(next);
    client.getScientificReport.mockResolvedValueOnce(next);
    expect(await load('first')).toBeNull();
    expect(useOmicsStore.getState().scientificReport).toBeNull();
    client.getScientificReport.mockResolvedValueOnce(next);
    const switched = load('second');
    useOmicsStore.setState({ activeSessionId: 'session-new', isLoadingScientificReport: false });
    expect(await switched).toBeNull();
    expect(useOmicsStore.getState().scientificReport).toBeNull();
  });

  it('exports the dossier for the analysis run projected by governance', async () => {
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await useOmicsStore.getState().exportDossier();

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
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await useOmicsStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });

    expect(client.submitScientistSignoff).toHaveBeenCalledWith('session-old', {
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });
    expect(useOmicsStore.getState().governance).toMatchObject({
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
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-2',
        contract: null,
        manifest: null,
        claims: [],
        signoff: currentSignoff,
      },
    });

    const result = await useOmicsStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });

    expect(result?.signoff).toEqual(olderSignoff);
    expect(useOmicsStore.getState().governance?.signoff).toEqual(currentSignoff);
  });

  it('does not attach a completed sign-off after the user switches sessions', async () => {
    let resolveSignoff!: (value: Record<string, unknown>) => void;
    client.submitScientistSignoff.mockReturnValue(
      new Promise((resolve) => {
        resolveSignoff = resolve;
      }),
    );
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const pending = useOmicsStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });
    useOmicsStore.setState({
      activeSessionId: 'session-new',
      scientificReport: null,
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

    expect(useOmicsStore.getState().activeSessionId).toBe('session-new');
    expect(useOmicsStore.getState().governance).toMatchObject({
      analysis_run_id: 'run-analysis-new',
    });
    expect(useOmicsStore.getState().governance?.signoff).toBeUndefined();
    expect(useOmicsStore.getState().scientificReport).toBeNull();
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
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const result = await useOmicsStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });

    expect(result?.status).toBe('signed');
    expect(useOmicsStore.getState().errorMessage).toContain('Memory distillation failed');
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
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    await expect(
      useOmicsStore.getState().submitScientistSignoff({
        run_id: 'run-analysis-1',
        signer_name: 'Scientist',
        signer_role: 'Editor',
        decision: 'APPROVED_WITH_CAVEATS',
      }),
    ).rejects.toThrow('identity mismatch');

    expect(useOmicsStore.getState().governance?.signoff).toBeUndefined();
    expect(useOmicsStore.getState().errorMessage).toContain('identity mismatch');
  });

  it('does not expose an old sign-off request failure after switching sessions', async () => {
    let rejectSignoff!: (reason: Error) => void;
    client.submitScientistSignoff.mockReturnValue(
      new Promise((_resolve, reject) => {
        rejectSignoff = reject;
      }),
    );
    useOmicsStore.setState({
      activeSessionId: 'session-old',
      errorMessage: null,
      governance: {
        analysis_run_id: 'run-analysis-1',
        contract: null,
        manifest: null,
        claims: [],
      },
    });

    const pending = useOmicsStore.getState().submitScientistSignoff({
      run_id: 'run-analysis-1',
      signer_name: 'Scientist',
      signer_role: 'Editor',
      decision: 'APPROVED_WITH_CAVEATS',
    });
    useOmicsStore.setState({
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
    expect(useOmicsStore.getState().activeSessionId).toBe('session-new');
    expect(useOmicsStore.getState().errorMessage).toBeNull();
  });

  it('rolls back only the rejected optimistic design message and restores user input on 422', async () => {
    const originalMessages = [{ id: 'existing', role: 'assistant' as const, content: 'previous result' }];
    const originalSessions = [{ id: 'session-old', project_id: 'project-old', title: null }];
    const reference = {
      id: 'archive',
      name: 'inventory.csv',
      path: `.artifacts/run-old/${'a'.repeat(64)}/inventory.csv`,
    };
    useOmicsStore.setState({
      loadedSessionId: 'session-old',
      artifacts: [{ ...useOmicsStore.getState().artifacts[0], ...reference, filename: reference.name }],
      artifactAnchors: [reference],
      messages: originalMessages,
      sessions: originalSessions,
      composerDraft: 'Compare treated and control',
      pendingMessageFiles: ['uploads/counts.csv', 'uploads/metadata.csv'],
    });
    client.streamMessage.mockRejectedValue(
      new ApiStatusError('SSE request', new Response('', { status: 422 }), '{"detail":"Unknown condition column"}'),
    );
    const designContext = {
      modality: 'bulk_rna_seq' as const,
      matrix_file_id: 'matrix-id',
      metadata_file_id: 'metadata-id',
      condition_col: 'missing',
      contrast: ['treated', 'control'] as [string, string],
      covariates: [],
    };

    await expect(
      useOmicsStore.getState().submitMessage('Compare treated and control', designContext),
    ).rejects.toMatchObject({ status: 422 });

    const state = useOmicsStore.getState();
    expect(state.messages).toEqual(originalMessages);
    expect(state.sessions).toEqual(originalSessions);
    expect(client.streamMessage.mock.calls[0][2]).toEqual([
      'uploads/counts.csv',
      'uploads/metadata.csv',
      reference.path,
    ]);
    expect(state.artifactAnchors).toEqual([reference]);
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

    await useOmicsStore.getState().submitMessage('ordinary request', undefined, onAccepted);

    expect(onAccepted).toHaveBeenCalledOnce();
  });

  it('disconnects only the local SSE stream without cancelling backend runs on navigation', async () => {
    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-bg' });
    client.getProjection.mockResolvedValue({
      session: { id: 'session-other', project_id: 'project-old', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });

    await useOmicsStore.getState().switchSession('session-other');
    expect(client.disconnectActiveStream).toHaveBeenCalledTimes(1);
    expect(client.cancelRun).not.toHaveBeenCalled();

    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-bg-2' });
    await useOmicsStore.getState().switchProject('project-new');
    expect(client.disconnectActiveStream).toHaveBeenCalledTimes(2);
    expect(client.cancelRun).not.toHaveBeenCalled();

    useOmicsStore.setState({ isStreaming: true, activeRunId: 'run-bg-3' });
    useOmicsStore.getState().startNewSession();
    expect(client.disconnectActiveStream).toHaveBeenCalledTimes(3);
    expect(client.cancelRun).not.toHaveBeenCalled();
  });

  it('resumes an active run from last persisted sequence, dedupes events, and settles to Ready on completion', async () => {
    const streamDeferred = deferred<void>();
    let capturedCallbacks: { onEvent: (e: Record<string, unknown>) => void; onOpen?: () => void } | null = null;
    client.streamRunEvents.mockImplementation(async (_sid, _rid, _afterSeq, callbacks) => {
      capturedCallbacks = callbacks;
      callbacks.onOpen?.();
      await streamDeferred.promise;
    });
    client.listEvents.mockResolvedValueOnce({
      events: [
        {
          event_id: 'ev-1',
          run_id: 'run-live',
          session_id: 'session-live',
          sequence: 1,
          type: 'trace',
          payload: { type: 'trace', run_id: 'run-live', content: 'step 1' },
        },
        {
          event_id: 'ev-2',
          run_id: 'run-live',
          session_id: 'session-live',
          sequence: 2,
          type: 'execution_started',
          payload: { type: 'execution_started', run_id: 'run-live', content: 'python script' },
        },
      ],
    });
    client.getProjection
      .mockResolvedValueOnce({
        session: { id: 'session-live', project_id: 'project-old', messages: [{ role: 'user', content: 'Run DESeq2' }] },
        messages: [{ role: 'user', content: 'Run DESeq2' }],
        runs: [{ id: 'run-live', session_id: 'session-live', status: 'running' }],
        active_run: { id: 'run-live', session_id: 'session-live', status: 'running' },
        events: { latest_sequence_by_run: { 'run-live': 2 }, count: 2 },
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      })
      .mockResolvedValueOnce({
        session: { id: 'session-live', project_id: 'project-old', messages: [] },
        messages: [
          { role: 'user', content: 'Run DESeq2' },
          { role: 'assistant', content: 'DESeq2 completed with 42 DEGs.' },
        ],
        runs: [{ id: 'run-live', session_id: 'session-live', status: 'completed' }],
        active_run: null,
        events: { latest_sequence_by_run: { 'run-live': 4 }, count: 4 },
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      });
    client.listRuns.mockResolvedValueOnce([{ id: 'run-live', session_id: 'session-live', status: 'completed' }]);

    await useOmicsStore.getState().switchSession('session-live');

    expect(client.streamRunEvents).toHaveBeenCalledWith(
      'session-live',
      'run-live',
      2,
      expect.objectContaining({ onEvent: expect.any(Function) }),
    );
    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: true,
      activeRunId: 'run-live',
      statusText: 'Streaming',
      lastSequenceByRun: { 'run-live': 2 },
    });

    const initialTraceCount = useOmicsStore.getState().traces.length;
    // Duplicate sequence <= 2 should be ignored
    capturedCallbacks!.onEvent({ type: 'trace', run_id: 'run-live', sequence: 2, content: 'duplicate' });
    expect(useOmicsStore.getState().traces.length).toBe(initialTraceCount);

    // New live events with sequence > 2 stream seamlessly
    capturedCallbacks!.onEvent({ type: 'trace', run_id: 'run-live', sequence: 3, content: 'step 3 live' });
    capturedCallbacks!.onEvent({
      type: 'final_answer',
      run_id: 'run-live',
      sequence: 4,
      content: 'DESeq2 completed with 42 DEGs.',
    });
    expect(useOmicsStore.getState().lastSequenceByRun['run-live']).toBe(4);
    expect(useOmicsStore.getState().traces.length).toBeGreaterThan(initialTraceCount);

    streamDeferred.resolve(undefined);

    await vi.waitFor(() =>
      expect(useOmicsStore.getState()).toMatchObject({
        isStreaming: false,
        activeRunId: null,
        statusText: 'Ready',
      }),
    );
    expect(useOmicsStore.getState().messages.some((m) => m.content === 'DESeq2 completed with 42 DEGs.')).toBe(true);
  });

  it('recovers cleanly when the run finishes between projection fetch and stream connect', async () => {
    client.streamRunEvents.mockRejectedValueOnce(
      new ApiStatusError('Run SSE stream', new Response('', { status: 404 }), '{"detail":"Run already completed"}'),
    );
    client.getProjection
      .mockResolvedValueOnce({
        session: { id: 'session-race', project_id: 'project-old', messages: [{ role: 'user', content: 'Analyze' }] },
        messages: [{ role: 'user', content: 'Analyze' }],
        runs: [{ id: 'run-race', session_id: 'session-race', status: 'running' }],
        active_run: { id: 'run-race', session_id: 'session-race', status: 'running' },
        events: { latest_sequence_by_run: { 'run-race': 3 }, count: 3 },
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      })
      .mockResolvedValueOnce({
        session: { id: 'session-race', project_id: 'project-old', messages: [] },
        messages: [
          { role: 'user', content: 'Analyze' },
          { role: 'assistant', content: 'Finished right before reconnect.' },
        ],
        runs: [{ id: 'run-race', session_id: 'session-race', status: 'completed' }],
        active_run: null,
        events: { latest_sequence_by_run: { 'run-race': 5 }, count: 5 },
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      });
    client.listRuns.mockResolvedValueOnce([{ id: 'run-race', session_id: 'session-race', status: 'completed' }]);

    await useOmicsStore.getState().switchSession('session-race');

    await vi.waitFor(() =>
      expect(useOmicsStore.getState()).toMatchObject({
        isStreaming: false,
        activeRunId: null,
        statusText: 'Ready',
        errorMessage: null,
      }),
    );
    expect(useOmicsStore.getState().messages.some((m) => m.content === 'Finished right before reconnect.')).toBe(true);
  });

  it('cancels a resumed active run cleanly and shows Durable Stop Proof once', async () => {
    let capturedCallbacks: { onEvent: (e: Record<string, unknown>) => void } | null = null;
    client.streamRunEvents.mockImplementation(async (_sid, _rid, _afterSeq, callbacks) => {
      capturedCallbacks = callbacks;
      await new Promise(() => {});
    });
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'session-stop', project_id: 'project-old', messages: [{ role: 'user', content: 'Long job' }] },
      messages: [{ role: 'user', content: 'Long job' }],
      runs: [{ id: 'run-stop', session_id: 'session-stop', status: 'running' }],
      active_run: { id: 'run-stop', session_id: 'session-stop', status: 'running' },
      events: { latest_sequence_by_run: { 'run-stop': 2 }, count: 2 },
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: { status: 'idle' },
      governance: null,
    });
    client.cancelRun.mockResolvedValueOnce({
      run: { id: 'run-stop', session_id: 'session-stop', status: 'cancelled' },
      accepted: true,
      terminated: true,
      namespace_reset: true,
    });
    client.listRuns.mockResolvedValueOnce([{ id: 'run-stop', session_id: 'session-stop', status: 'cancelled' }]);

    await useOmicsStore.getState().switchSession('session-stop');
    expect(useOmicsStore.getState().activeRunId).toBe('run-stop');

    // Even if stream already delivered a namespace_reset trace, stopStreaming deduplicates the proof notice
    capturedCallbacks!.onEvent({
      type: 'run_cancelled',
      run_id: 'run-stop',
      sequence: 3,
      content: 'Cancelled by user.',
      metadata: { namespace_reset: true, terminated: true },
    });

    await useOmicsStore.getState().stopStreaming();

    expect(client.cancelRun).toHaveBeenCalledWith('session-stop', 'run-stop');
    expect(client.disconnectActiveStream).toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({
      isStreaming: false,
      activeRunId: null,
      statusText: 'Ready',
    });
    const resetMessages = useOmicsStore.getState().messages.filter((m) => m.id === 'namespace-reset-run-stop');
    expect(resetMessages).toHaveLength(1);
  });
});

describe('artifact references', () => {
  const snapshot = (run: string, source: string) => `.artifacts/${run}/${'a'.repeat(64)}/${source}`;
  const artifact = (id: string, path: string) => ({
    id,
    path,
    filename: path.split('/').pop()!,
    size: '1 B',
    type: 'data' as const,
    generatedAt: 'now',
  });

  beforeEach(() => {
    vi.clearAllMocks();
    client.previewArtifact.mockResolvedValue({ kind: 'text', name: 'summary.csv', content: 'selected' });
    useOmicsStore.setState({ activeSessionId: 'session-links', artifacts: [] });
  });

  it.each([
    'results/metabolomics/summary.csv',
    './results/metabolomics/summary.csv',
  ])('resolves the full source path %s instead of the first matching basename', async (reference) => {
    useOmicsStore.setState({
      artifacts: [
        artifact('rna', snapshot('run-rna', 'results/rna/summary.csv')),
        artifact('metabolomics', snapshot('run-metabolomics', 'results/metabolomics/summary.csv')),
      ],
    });
    expect(await useOmicsStore.getState().previewArtifactByName(reference)).toBe(true);
    expect(client.previewArtifact).toHaveBeenCalledExactlyOnceWith('session-links', 'metabolomics');
  });

  it.each([
    ['inventory.csv', 'run-old', 'original'],
    ['./results/inventory.csv', 'run-new', 'retry'],
    [snapshot('run-new', 'results/inventory.csv'), 'run-new', 'retry'],
  ])('resolves %s within the owning run %s', async (reference, runId, expectedId) => {
    useOmicsStore.setState({
      artifacts: [
        artifact('original', snapshot('run-old', 'results/inventory.csv')),
        artifact('retry', snapshot('run-new', 'results/inventory.csv')),
      ],
    });
    expect(await useOmicsStore.getState().previewArtifactByName(reference, runId)).toBe(true);
    expect(client.previewArtifact).toHaveBeenCalledExactlyOnceWith('session-links', expectedId);
  });

  it.each([
    ['inventory.csv', snapshot('other', 'results/inventory.csv')],
    ['results/inventory.csv', snapshot('other', 'results/inventory.csv')],
    [snapshot('other', 'results/inventory.csv'), snapshot('other', 'results/inventory.csv')],
    ['inventory.csv', 'results/inventory.csv'],
  ])('rejects %s when only %s exists outside the owning run', async (reference, path) => {
    useOmicsStore.setState({ artifacts: [artifact('other', path)] });
    expect(await useOmicsStore.getState().previewArtifactByName(reference, 'run-new')).toBe(false);
    expect(client.previewArtifact).not.toHaveBeenCalled();
  });

  it('resolves the exact frozen path without substituting another run', async () => {
    const currentPath = snapshot('run-new', 'results/summary.csv');
    useOmicsStore.setState({
      artifacts: [artifact('old', snapshot('run-old', 'results/summary.csv')), artifact('new', currentPath)],
    });
    expect(await useOmicsStore.getState().previewArtifactByName(currentPath)).toBe(true);
    expect(client.previewArtifact).toHaveBeenCalledExactlyOnceWith('session-links', 'new');
  });

  it.each([
    'summary.csv',
    'results/summary.csv',
  ])('does not guess a run from an ambiguous reference %s', async (reference) => {
    const artifacts = [
      artifact('old', snapshot('run-old', 'results/summary.csv')),
      artifact('new', snapshot('run-new', 'results/summary.csv')),
    ];
    useOmicsStore.setState({ artifacts });
    expect(await useOmicsStore.getState().previewArtifactByName(reference)).toBe(false);
    expect(client.previewArtifact).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().artifacts).toEqual(artifacts);
  });

  it('does not guess a directory for an ambiguous basename', async () => {
    useOmicsStore.setState({
      artifacts: [
        artifact('rna', snapshot('run-one', 'results/rna/summary.csv')),
        artifact('metabolomics', snapshot('run-one', 'results/metabolomics/summary.csv')),
      ],
    });
    expect(await useOmicsStore.getState().previewArtifactByName('summary.csv')).toBe(false);
    expect(client.previewArtifact).not.toHaveBeenCalled();
  });

  it.each([
    'missing/summary.csv',
    snapshot('missing-run', 'results/summary.csv'),
    'Summary.csv',
  ])('does not reduce a missing or case-mismatched reference %s to a basename', async (reference) => {
    useOmicsStore.setState({ artifacts: [artifact('only', snapshot('run-one', 'results/summary.csv'))] });
    expect(await useOmicsStore.getState().previewArtifactByName(reference)).toBe(false);
    expect(client.previewArtifact).not.toHaveBeenCalled();
  });

  it('distinguishes case-sensitive filenames', async () => {
    useOmicsStore.setState({
      artifacts: [
        artifact('lower', snapshot('run-one', 'results/summary.csv')),
        artifact('upper', snapshot('run-one', 'results/Summary.csv')),
      ],
    });
    expect(await useOmicsStore.getState().previewArtifactByName('Summary.csv')).toBe(true);
    expect(client.previewArtifact).toHaveBeenCalledExactlyOnceWith('session-links', 'upper');
  });

  it('still resolves a unique basename', async () => {
    useOmicsStore.setState({ artifacts: [artifact('only', snapshot('run-one', 'results/summary.csv'))] });
    expect(await useOmicsStore.getState().previewArtifactByName('summary.csv')).toBe(true);
    expect(client.previewArtifact).toHaveBeenCalledExactlyOnceWith('session-links', 'only');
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
    useOmicsStore.setState({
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
    ['artifact', 'artifact'],
    ['file', 'artifact'],
    ['artifact', 'file'],
  ] as const)('ignores a slow %s after selecting another %s', async (first, second) => {
    const pending = deferred();
    const latest = { kind: 'text', name: 'latest.txt', content: 'latest result' };
    (first === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    (second === 'file' ? client.previewFile : client.previewArtifact).mockResolvedValueOnce(latest);
    const state = useOmicsStore.getState();
    const oldRequest = first === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    await (second === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-b'));
    pending.resolve({ kind: 'text', name: 'old.txt', content: 'stale result' });
    await oldRequest;
    expect(useOmicsStore.getState().artifactPreview).toMatchObject(latest);
  });

  it.each(['file', 'artifact'] as const)('clears prior preview while %s is loading', async (kind) => {
    const pending = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    const state = useOmicsStore.getState();
    const request = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    expect(useOmicsStore.getState().artifactPreview).toMatchObject({
      kind: 'text',
      name: kind === 'file' ? 'input.csv' : 'results.csv',
      content: 'Loading preview…',
    });
    expect(useOmicsStore.getState().artifactPreview.contentUrl).toBeUndefined();
    pending.resolve({ kind: 'text', name: 'new.txt', content: 'new' });
    await request;
  });

  it.each(['file', 'artifact'] as const)('uses distinct loading objects for same-name %s selections', async (kind) => {
    const first = deferred();
    const second = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact)
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);
    const state = useOmicsStore.getState();
    const a = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    const firstLoading = useOmicsStore.getState().artifactPreview;
    const b = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-b');
    const secondLoading = useOmicsStore.getState().artifactPreview;
    expect(secondLoading).not.toBe(firstLoading);
    first.reject(new Error('old preview failed'));
    await a;
    expect(useOmicsStore.getState().artifactPreview).toBe(secondLoading);
    expect(useOmicsStore.getState().errorMessage).toBeNull();
    second.resolve({ kind: 'text', name: 'results.csv', content: 'new version' });
    await b;
    expect(useOmicsStore.getState().artifactPreview.content).toBe('new version');
  });

  it.each(['file', 'artifact'] as const)('reports current %s preview failures honestly', async (kind) => {
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockRejectedValueOnce(
      new Error('current preview failed'),
    );
    const state = useOmicsStore.getState();
    await (kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a'));
    expect(useOmicsStore.getState().errorMessage).toBe('current preview failed');
    expect(useOmicsStore.getState().artifactPreview.kind).toBe('text');
    expect(useOmicsStore.getState().statusText).toBe('Preview needs attention');
  });

  it.each([
    ['file', 'close', 'success'],
    ['file', 'close', 'error'],
    ['artifact', 'close', 'success'],
    ['artifact', 'close', 'error'],
    ['file', 'session', 'success'],
    ['file', 'session', 'error'],
    ['artifact', 'session', 'success'],
    ['artifact', 'session', 'error'],
  ] as const)('ignores late %s %s preview %s', async (kind, action, outcome) => {
    const pending = deferred();
    (kind === 'file' ? client.previewFile : client.previewArtifact).mockReturnValueOnce(pending.promise);
    const state = useOmicsStore.getState();
    const request = kind === 'file' ? state.previewCloudFile('file-a') : state.previewArtifact('artifact-a');
    if (action === 'close') state.clearArtifactPreview();
    else useOmicsStore.setState({ activeSessionId: 'another-session', artifactPreview: { kind: 'empty' } });
    useOmicsStore.setState({ statusText: 'Other action', errorMessage: null });
    if (outcome === 'success') pending.resolve({ kind: 'text', name: 'stale.txt', content: 'stale' });
    else pending.reject(new Error('stale failure'));
    await request;
    expect(useOmicsStore.getState().artifactPreview).toEqual({ kind: 'empty' });
    expect(useOmicsStore.getState().statusText).toBe('Other action');
    expect(useOmicsStore.getState().errorMessage).toBeNull();
  });

  it('keeps metadata-only previews available without a session', async () => {
    useOmicsStore.setState({ activeSessionId: '' });
    await useOmicsStore.getState().previewCloudFile('file-a');
    expect(useOmicsStore.getState().artifactPreview.content).toContain('input.csv');
    await useOmicsStore.getState().previewArtifact('artifact-a');
    expect(useOmicsStore.getState().artifactPreview.content).toContain('results.csv');
    expect(client.previewFile).not.toHaveBeenCalled();
    expect(client.previewArtifact).not.toHaveBeenCalled();
  });
});

describe('Phase 1 telemetry parsing, hydration & artifact-to-trace jump (P1-3 & P1-4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    client.disconnectActiveStream.mockReturnValue(undefined);
    client.listProjectTasks.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.getProjection.mockResolvedValue({
      session: { id: 'sess-tel', project_id: 'proj-1', messages: [] },
      messages: [],
      runs: [],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: null,
      governance: null,
    });
    useOmicsStore.setState({
      activeProjectId: 'proj-1',
      activeSessionId: 'sess-tel',
      messages: [],
      traces: [],
      runs: [],
      artifacts: [],
      isStreaming: false,
      activeRunId: null,
      lastSequenceByRun: {},
      focusedStepId: null,
      latestStopProof: null,
      telemetry: {
        generateCalls: 0,
        inputTokens: 0,
        outputTokens: 0,
        totalTokens: 0,
        executionCount: 0,
        executionFailures: 0,
        selfHealRecovered: false,
        selfHealCount: 0,
        lastRunUsage: null,
      },
      telemetryByRun: {},
    });
  });

  it('parses done.metadata.usage, execution_count, and self_heal_recovered during live SSE streaming', async () => {
    client.streamMessage.mockImplementation(async (_sessionId, _message, _files, onEvent) => {
      onEvent({
        type: 'done',
        run_id: 'run-usage-1',
        sequence: 10,
        metadata: {
          ok: true,
          usage: {
            generate_calls: 5,
            input_tokens: 12000,
            output_tokens: 3400,
            total_tokens: 15400,
          },
          execution_count: 6,
          execution_failures: 1,
          self_heal_recovered: true,
        },
      });
    });

    await useOmicsStore.getState().submitMessage('Run differential expression');

    const { telemetry } = useOmicsStore.getState();
    expect(telemetry.generateCalls).toBe(5);
    expect(telemetry.inputTokens).toBe(12000);
    expect(telemetry.outputTokens).toBe(3400);
    expect(telemetry.totalTokens).toBe(15400);
    expect(telemetry.executionCount).toBe(6);
    expect(telemetry.executionFailures).toBe(1);
    expect(telemetry.selfHealRecovered).toBe(true);
    expect(telemetry.selfHealCount).toBe(1);
  });

  it('requires explicit termination evidence scoped to the latest cancelled run', () => {
    const run = { id: 'target', session_id: 'sess-tel', status: 'cancelled' };
    const record = {
      event_id: 'one',
      run_id: run.id,
      session_id: run.session_id,
      sequence: 1,
      type: 'run_cancelled',
      metadata: { accepted: true, terminated: true, namespace_reset: false },
    };
    expect(extractLatestStopProof([record], [run])?.runId).toBe('target');
    expect(extractLatestStopProof([], [run])).toBeNull();
    for (const change of [
      { metadata: {} },
      { metadata: { accepted: true, terminated: false } },
      { metadata: { accepted: false, terminated: true } },
      { metadata: { ...record.metadata, run_id: 'old' } },
      { session_id: 'other' },
      { run_id: 'old', payload: { type: 'run_cancelled', run_id: run.id } },
      { type: 'error', metadata: { error_code: 'run_cancelled' } },
    ]) {
      expect(extractLatestStopProof([{ ...record, ...change }], [run])).toBeNull();
    }
  });

  it.each([
    ['run_cancelled', 'cancelled', null],
    ['executor_execution_rejected', 'completed', null],
    ['executor_execution_rejected', 'failed', 'Failed to complete task'],
    ['finalization_failed', 'cancelled', 'Archive failure'],
  ] as const)('reconciles the %s banner with a %s run while retaining its trace', async (code, status, banner) => {
    client.streamMessage.mockImplementationOnce(async (_sessionId, _message, _files, onEvent) => {
      onEvent.onRunId('current');
      onEvent({ type: 'error', run_id: 'current', content: 'Archive failure', metadata: { error_code: code } });
      expect(useOmicsStore.getState().latestStopProof).toBeNull();
      onEvent({ type: 'done', run_id: 'current', metadata: { ok: status === 'completed' } });
    });
    client.listRuns.mockResolvedValueOnce([
      { id: 'current', status, error_summary: status === 'failed' ? 'Failed to complete task' : null },
    ]);
    await useOmicsStore.getState().submitMessage('test outcome');
    expect(useOmicsStore.getState().traces.some((trace) => trace.metadata?.error_code === code)).toBe(true);
    expect(useOmicsStore.getState().errorMessage).toBe(banner);
  });

  it('ignores events from a different session or run after accepting the run header', async () => {
    client.streamMessage.mockImplementationOnce(async (_sid, _message, _files, onEvent) => {
      onEvent.onRunId('current');
      const metadata = { accepted: true, terminated: true, namespace_reset: true };
      onEvent({ type: 'run_cancelled', run_id: 'other', metadata });
      onEvent({ type: 'run_cancelled', run_id: 'current', session_id: 'other', metadata });
      onEvent({ type: 'final_answer', run_id: 'other', content: 'Not ours' });
      onEvent({ type: 'final_answer', run_id: 'current', content: 'Ours' });
    });
    client.listRuns.mockResolvedValueOnce([{ id: 'current', status: 'completed' }]);
    await useOmicsStore.getState().submitMessage('check stream identity');
    const state = useOmicsStore.getState();
    expect(state.latestStopProof).toBeNull();
    expect(state.messages.map((message) => message.content)).toEqual(['check stream identity', 'Ours']);
  });

  it('hydrates persisted telemetry and Durable Stop Proof on switchSession', async () => {
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'sess-hydrated', project_id: 'proj-1', messages: [] },
      messages: [],
      runs: [{ id: 'run-hist-1', session_id: 'sess-hydrated', status: 'cancelled' }],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: null,
      governance: null,
    });
    client.listEvents.mockResolvedValueOnce({
      events: [
        {
          event_id: 'ev-1',
          run_id: 'run-hist-1',
          session_id: 'sess-hydrated',
          sequence: 1,
          type: 'done',
          payload: {
            type: 'done',
            run_id: 'run-hist-1',
            metadata: {
              usage: { generate_calls: 3, input_tokens: 4000, output_tokens: 1000, total_tokens: 5000 },
              execution_count: 2,
              self_heal_recovered: true,
            },
          },
          created_at: '2026-09-08T10:00:10.000Z',
        },
        {
          event_id: 'ev-2',
          run_id: 'run-hist-1',
          session_id: 'sess-hydrated',
          sequence: 2,
          type: 'run_cancelled',
          payload: {
            type: 'run_cancelled',
            run_id: 'run-hist-1',
            content: 'Cancelled by user.',
            metadata: { cancelled_by: 'user', accepted: true, terminated: true, namespace_reset: true },
          },
          created_at: '2026-09-08T10:00:15.000Z',
        },
      ],
    });

    await useOmicsStore.getState().switchSession('sess-hydrated');

    const state = useOmicsStore.getState();
    expect(state.telemetry.totalTokens).toBe(5000);
    expect(state.telemetry.generateCalls).toBe(3);
    expect(state.telemetry.executionCount).toBe(2);
    expect(state.telemetry.selfHealRecovered).toBe(true);
    expect(state.latestStopProof).toMatchObject({
      runId: 'run-hist-1',
      terminated: true,
      namespaceReset: true,
    });
  });

  it('resolves focusStepForArtifact by artifact metadata or snapshot run_id and updates focusedStepId', () => {
    useOmicsStore.setState({
      traces: [
        {
          id: 'trace-exec-1',
          title: '绘制火山图',
          status: 'completed',
          duration: '2.5s',
          durationMs: 2500,
          details: 'saved volcano_plot.png',
          runId: 'run-42',
          stepId: 'step-volcano',
          eventType: 'tool_call_started',
          artifactNames: ['volcano_plot.png'],
        },
      ],
      focusedStepId: null,
    });

    const matched = useOmicsStore.getState().focusStepForArtifact({
      id: 'art-1',
      filename: 'volcano_plot.png',
      path: '.artifacts/run-42/abcdef123456/volcano_plot.png',
    });

    expect(matched).toBe('step-volcano');
    expect(useOmicsStore.getState().focusedStepId).toBe('step-volcano');

    useOmicsStore.getState().setFocusedStepId(null);
    expect(useOmicsStore.getState().focusedStepId).toBeNull();
  });

  it('clears historical stop proof on hydration when a newer run has completed', async () => {
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'sess-recovered', project_id: 'proj-1', messages: [] },
      messages: [],
      // Ascending order (oldest first), matching backend list_runs
      runs: [
        { id: 'run-1', session_id: 'sess-recovered', status: 'cancelled', started_at: '2026-09-08T10:00:00Z' },
        { id: 'run-2', session_id: 'sess-recovered', status: 'completed', started_at: '2026-09-08T10:05:00Z' },
      ],
      files: [],
      artifacts: [],
      plan: { steps: [] },
      plan_approval: null,
      governance: null,
    });
    client.listEvents
      .mockResolvedValueOnce({
        events: [
          {
            event_id: 'ev-cancel-1',
            run_id: 'run-1',
            session_id: 'sess-recovered',
            sequence: 1,
            type: 'run_cancelled',
            payload: {
              type: 'run_cancelled',
              run_id: 'run-1',
              content: 'Cancelled by user.',
              metadata: { cancelled_by: 'user', accepted: true, terminated: true, namespace_reset: true },
            },
            created_at: '2026-09-08T10:00:15Z',
          },
        ],
      })
      .mockResolvedValueOnce({
        events: [
          {
            event_id: 'ev-done-2',
            run_id: 'run-2',
            session_id: 'sess-recovered',
            sequence: 1,
            type: 'done',
            payload: {
              type: 'done',
              run_id: 'run-2',
              metadata: {
                ok: true,
                usage: { generate_calls: 2, input_tokens: 1000, output_tokens: 500, total_tokens: 1500 },
              },
            },
            created_at: '2026-09-08T10:05:10Z',
          },
        ],
      });

    await useOmicsStore.getState().switchSession('sess-recovered');

    expect(useOmicsStore.getState().latestStopProof).toBeNull();
    expect(useOmicsStore.getState().telemetry.totalTokens).toBe(1500);
  });
});

describe('Phase 2 HITL Plan/Run mode, 3-state approval lifecycle & artifact anchor context', () => {
  const archives = ['run-old', 'run-new'].map((runId) => ({
    id: `artifact-${runId}`,
    filename: 'inventory.csv',
    path: `.artifacts/${runId}/${'a'.repeat(64)}/results/inventory.csv`,
    type: 'data' as const,
    size: '1 B',
    generatedAt: 'now',
  }));
  const upload = { ...archives[0], id: 'file-1', filename: 'counts.csv', path: 'uploads/counts.csv' };

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    client.disconnectActiveStream.mockReturnValue(undefined);
    client.listProjectTasks.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.getProjection.mockResolvedValue(null);
    client.streamMessage.mockResolvedValue(undefined);
    client.streamRunEvents.mockResolvedValue(undefined);
    useOmicsStore.setState({
      activeProjectId: 'proj-hitl',
      activeSessionId: 'sess-hitl',
      loadedSessionId: 'sess-hitl',
      sessions: [{ id: 'sess-hitl', project_id: 'proj-hitl' }],
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      pendingMessageFiles: [],
      artifactAnchors: [],
      runs: [],
      isStreaming: false,
      activeRunId: null,
      lastSequenceByRun: {},
      statusText: 'Ready',
      errorMessage: null,
      executionMode: 'run',
      planApproval: { status: 'idle' },
    });
  });

  it('sends both selected snapshots and uploaded references once per full path, keeping virtual references textual', async () => {
    const extra = { ...upload, id: 'file-2', filename: 'extra.csv', path: 'uploads/extra.csv' };
    useOmicsStore.setState({
      artifacts: archives,
      cloudFiles: [upload, extra],
      pendingMessageFiles: [upload.path],
    });
    const { addArtifactAnchor, submitMessage } = useOmicsStore.getState();
    for (const file of [...archives, upload, extra, archives[0]]) {
      addArtifactAnchor({ id: file.id, name: file.filename, path: file.path });
    }
    addArtifactAnchor({ id: 'task:other', name: 'Prior task', kind: 'task', path: 'task://other' });
    addArtifactAnchor({ id: 'chem:O', name: 'Water', kind: 'molecule', path: 'SMILES:O' });
    await submitMessage('Compare them');

    const [session, message, files] = client.streamMessage.mock.calls[0];
    expect(session).toBe('sess-hitl');
    expect(files).toEqual([upload.path, archives[0].path, archives[1].path, extra.path]);
    expect(message).toContain('[Referenced Artifacts]');
    for (const path of [...files, 'task://other', 'SMILES:O']) expect(message.split(path)).toHaveLength(2);
    expect(useOmicsStore.getState()).toMatchObject({ artifactAnchors: [], pendingMessageFiles: [] });
  });

  it.each([
    ['sess-hitl', 'deleted', archives[0].path],
    ['sess-hitl', archives[0].id, archives[1].path],
    ['sess-hitl', 'old-upload', upload.path],
    ['other-session', upload.id, upload.path],
  ])('keeps unresolved file references in the draft (%s, %s)', async (loadedSessionId, id, path) => {
    const draft = { composerDraft: 'Inspect', artifactAnchors: [{ id, name: 'file.csv', path }] };
    useOmicsStore.setState({ ...draft, loadedSessionId, artifacts: archives, cloudFiles: [upload] });
    await useOmicsStore.getState().submitMessage('Inspect');
    expect(client.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({ ...draft, isStreaming: false });
    expect(useUiStore.getState().toasts.slice(-1)[0]?.variant).toBe('error');
  });

  it.each([
    new AuthExpiredError(),
    new DOMException('Request interrupted', 'AbortError'),
    new ApiStatusError('SSE', new Response('', { status: 429 }), 'busy'),
  ])('restores the draft, pending files and references separately after %s', async (error) => {
    const draft = {
      composerDraft: '  Inspect  ',
      pendingMessageFiles: [upload.path],
      artifactAnchors: [{ id: archives[0].id, name: archives[0].filename, path: archives[0].path }],
    };
    useOmicsStore.setState({ ...draft, artifacts: archives, cloudFiles: [upload] });
    client.streamMessage.mockRejectedValueOnce(error);
    await useOmicsStore.getState().submitMessage('Inspect');
    expect(client.streamMessage.mock.calls[0][2]).toEqual([upload.path, archives[0].path]);
    expect(useOmicsStore.getState()).toMatchObject({ ...draft, messages: [], isStreaming: false });
  });

  it('forwards executionMode="plan" and attaches structured artifact anchor context without polluting files[]', async () => {
    useOmicsStore.getState().setExecutionMode('plan');
    useOmicsStore.getState().addArtifactAnchor({
      id: 'art-1',
      name: 'volcano.png',
      path: 'results/volcano.png',
      kind: 'image',
    });
    useOmicsStore.setState({ pendingMessageFiles: ['uploads/counts.csv'] });

    await useOmicsStore.getState().submitMessage('请把显著基因标签调大并改为 padj < 0.01');

    expect(client.streamMessage).toHaveBeenCalledTimes(1);
    const [sessionId, sentMessage, sentFiles, , , , executionMode] = client.streamMessage.mock.calls[0];
    expect(sessionId).toBe('sess-hitl');
    expect(sentFiles).toEqual(['uploads/counts.csv']);
    expect(executionMode).toBe('plan');
    expect(sentMessage).toContain('[Referenced Artifacts]');
    expect(sentMessage).toContain('volcano.png');
    expect(sentMessage).toContain('results/volcano.png');
    expect(sentMessage).toContain('请把显著基因标签调大并改为 padj < 0.01');
    expect(useOmicsStore.getState().artifactAnchors).toEqual([]);
  });

  it('suspends on enter_plan_mode, resumes in-place on approvePlan without duplicating an open stream, and finishes cleanly', async () => {
    let releaseStream!: () => void;
    let emitEvent!: (event: Record<string, unknown>) => void;
    client.streamMessage.mockImplementation(async (_sid, _msg, _files, onEvent) => {
      emitEvent = onEvent;
      onEvent({
        type: 'enter_plan_mode',
        run_id: 'run-plan-1',
        sequence: 3,
        content: 'Run PyDESeq2 on Treated vs Control',
        metadata: {
          approval_id: 'appr-plan-1',
          execution_mode: 'plan',
          phase: 'plan_approval_requested',
          inspected_context: { summary: 'counts.csv: 18000 genes x 6 samples' },
          steps: [{ id: 's1', title: 'Fit NB GLM', status: 'pending' }],
        },
      });
      await new Promise<void>((resolve) => {
        releaseStream = resolve;
      });
    });

    client.decidePlanApproval.mockResolvedValue({
      approval: {
        approval_id: 'appr-plan-1',
        session_id: 'sess-hitl',
        run_id: 'run-plan-1',
        status: 'approved',
        action: 'approve',
      },
      event: {
        event_id: 'ev-4',
        run_id: 'run-plan-1',
        session_id: 'sess-hitl',
        sequence: 4,
        type: 'plan_approved',
        payload: {
          type: 'plan_approved',
          run_id: 'run-plan-1',
          sequence: 4,
          metadata: { approval_id: 'appr-plan-1', action: 'approve', decision: 'approved', resumed: true },
        },
      },
      run: { id: 'run-plan-1', session_id: 'sess-hitl', status: 'running' },
      action: 'approve',
      resumed: true,
    });

    useOmicsStore.getState().setExecutionMode('plan');
    const streamPromise = useOmicsStore.getState().submitMessage('Run DE analysis');

    await vi.waitFor(() => expect(useOmicsStore.getState().planApproval.status).toBe('pending'));
    const pending = useOmicsStore.getState().planApproval;
    expect(pending).toMatchObject({
      status: 'pending',
      approvalId: 'appr-plan-1',
      runId: 'run-plan-1',
      inspectionSummary: 'counts.csv: 18000 genes x 6 samples',
      executionMode: 'plan',
    });
    expect(useOmicsStore.getState().statusText).toBe('Awaiting approval');

    await useOmicsStore.getState().approvePlan();

    expect(client.decidePlanApproval).toHaveBeenCalledWith('sess-hitl', 'run-plan-1', 'appr-plan-1', 'approve');
    // Original SSE stream is still live, so we MUST NOT open a duplicate streamRunEvents connection.
    expect(client.streamRunEvents).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().planApproval).toMatchObject({
      status: 'approved',
      approvalId: 'appr-plan-1',
      runId: 'run-plan-1',
      action: 'approve',
    });
    expect(useOmicsStore.getState().statusText).toBe('Streaming');

    // Duplicate sequence 4 emitted over SSE is deduped cleanly; sequence 5 & 6 continue normally.
    const tracesAfterApprove = useOmicsStore.getState().traces.length;
    emitEvent({
      type: 'plan_approved',
      run_id: 'run-plan-1',
      sequence: 4,
      metadata: { approval_id: 'appr-plan-1', action: 'approve', decision: 'approved', resumed: true },
    });
    expect(useOmicsStore.getState().traces.length).toBe(tracesAfterApprove);

    emitEvent({
      type: 'final_answer',
      run_id: 'run-plan-1',
      sequence: 5,
      content: 'DESeq2 completed with 42 DEGs.',
    });
    emitEvent({
      type: 'done',
      run_id: 'run-plan-1',
      sequence: 6,
      metadata: { ok: true },
    });
    client.listRuns.mockResolvedValue([{ id: 'run-plan-1', session_id: 'sess-hitl', status: 'completed' }]);
    releaseStream();
    await streamPromise;

    expect(useOmicsStore.getState().isStreaming).toBe(false);
    expect(useOmicsStore.getState().messages.some((m) => m.content.includes('DESeq2 completed'))).toBe(true);
  });

  it('editAndResumePlan re-attaches SSE via streamRunEvents when stream was detached after reload', async () => {
    useOmicsStore.setState({
      activeSessionId: 'sess-hitl',
      activeRunId: 'run-detached-1',
      isStreaming: true,
      lastSequenceByRun: { 'run-detached-1': 5 },
      statusText: 'Awaiting approval',
      planApproval: {
        status: 'pending',
        approvalId: 'appr-detached-1',
        runId: 'run-detached-1',
        summary: 'Proposed Python analysis',
        steps: [],
      },
    });

    client.decidePlanApproval.mockResolvedValue({
      approval: {
        approval_id: 'appr-detached-1',
        session_id: 'sess-hitl',
        run_id: 'run-detached-1',
        status: 'approved',
        feedback: '改用 R DESeq2 并指定 Control 为参考组',
      },
      run: { id: 'run-detached-1', session_id: 'sess-hitl', status: 'running' },
      action: 'edit_and_resume',
      resumed: true,
    });

    client.streamRunEvents.mockImplementation(async (_sid, _rid, _afterSeq, callbacks) => {
      callbacks.onOpen?.();
      callbacks.onEvent({
        type: 'final_answer',
        run_id: 'run-detached-1',
        sequence: 6,
        content: 'Resumed with R DESeq2 using Control as reference.',
      });
      client.listRuns.mockResolvedValue([{ id: 'run-detached-1', session_id: 'sess-hitl', status: 'completed' }]);
    });

    await useOmicsStore.getState().editAndResumePlan('改用 R DESeq2 并指定 Control 为参考组');

    expect(client.decidePlanApproval).toHaveBeenCalledWith(
      'sess-hitl',
      'run-detached-1',
      'appr-detached-1',
      'edit_and_resume',
      '改用 R DESeq2 并指定 Control 为参考组',
    );
    await vi.waitFor(() => {
      expect(client.streamRunEvents).toHaveBeenCalledWith(
        'sess-hitl',
        'run-detached-1',
        5,
        expect.objectContaining({ onEvent: expect.any(Function) }),
      );
    });
    expect(useOmicsStore.getState().planApproval).toMatchObject({
      status: 'approved',
      action: 'edit_and_resume',
      feedback: '改用 R DESeq2 并指定 Control 为参考组',
    });
    await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
    expect(useOmicsStore.getState().messages.some((m) => m.content.includes('Resumed with R DESeq2'))).toBe(true);
  });

  it('rejectPlan submits reject with optional feedback and transitions run cleanly', async () => {
    useOmicsStore.setState({
      activeSessionId: 'sess-hitl',
      activeRunId: 'run-rej-1',
      isStreaming: true,
      statusText: 'Awaiting approval',
      planApproval: {
        status: 'pending',
        approvalId: 'appr-rej-1',
        runId: 'run-rej-1',
        summary: 'Proposed analysis',
        steps: [],
      },
    });

    client.decidePlanApproval.mockResolvedValue({
      approval: {
        approval_id: 'appr-rej-1',
        session_id: 'sess-hitl',
        run_id: 'run-rej-1',
        status: 'rejected',
        feedback: 'Need batch covariate',
        reason: 'Need batch covariate',
      },
      run: { id: 'run-rej-1', session_id: 'sess-hitl', status: 'cancelled' },
      action: 'reject',
      resumed: false,
    });

    await useOmicsStore.getState().rejectPlan('Need batch covariate');

    expect(client.decidePlanApproval).toHaveBeenCalledWith(
      'sess-hitl',
      'run-rej-1',
      'appr-rej-1',
      'reject',
      'Need batch covariate',
    );
    expect(useOmicsStore.getState().planApproval).toMatchObject({
      status: 'rejected',
      reason: 'Need batch covariate',
    });
    expect(useOmicsStore.getState().isStreaming).toBe(false);
    expect(useOmicsStore.getState().activeRunId).toBeNull();
  });
});

describe('Phase 3 store actions (prefill, retry, templates, rna_seq_mini example, compaction)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useUiStore.setState({ toasts: [] });
    client.listProjectTasks.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.listEvents.mockResolvedValue({ events: [] });
    client.getPlanApproval.mockResolvedValue({ status: 'idle' });
    client.streamMessage.mockResolvedValue(undefined);
    useOmicsStore.setState({
      activeProjectId: 'proj-1',
      activeSessionId: 'sess-p3',
      locale: 'zh',
      messages: [],
      cloudFiles: [],
      pendingMessageFiles: [],
      artifacts: [],
      templates: [],
      composerDraft: '',
      composerPrefill: null,
      isStreaming: false,
      isLoadingExample: false,
      isCompactingContext: false,
      telemetry: {
        generateCalls: 0,
        inputTokens: 0,
        outputTokens: 0,
        totalTokens: 0,
        executionCount: 0,
        executionFailures: 0,
        selfHealRecovered: false,
        selfHealCount: 0,
        lastRunUsage: null,
      },
      telemetryByRun: {},
      scientificReport: null,
    });
  });

  it('prefillComposer sets composerPrefill with monotonic nonce and updates composerDraft', () => {
    useOmicsStore.getState().prefillComposer('Rerun with padj < 0.01');
    const first = useOmicsStore.getState().composerPrefill;
    expect(first?.text).toBe('Rerun with padj < 0.01');
    expect(useOmicsStore.getState().composerDraft).toBe('Rerun with padj < 0.01');

    useOmicsStore.getState().prefillComposer('Rerun with padj < 0.01');
    const second = useOmicsStore.getState().composerPrefill;
    expect(second?.nonce).toBeGreaterThan(first?.nonce ?? 0);

    useOmicsStore.getState().clearComposerPrefill();
    expect(useOmicsStore.getState().composerPrefill).toBeNull();
  });

  it('retries a failed historical run without using or clearing pending composer state', async () => {
    const original = { role: 'user', content: '  original  ', run_id: 'failed', can_retry: true };
    const later = { role: 'user', content: 'later', run_id: 'newer', can_retry: true };
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'sess-p3' },
      messages: [original, later, { ...original, run_id: 'retry' }],
    });
    const composer = {
      composerDraft: 'draft',
      composerHistory: ['last'],
      composerHistoryCursor: 0,
      artifactAnchors: [
        { id: 'pending', name: 'pending', path: 'pending.csv' },
        { id: 'deleted', name: 'draft.csv', path: `.artifacts/draft/${'a'.repeat(64)}/draft.csv` },
      ],
      pendingMessageFiles: ['new.csv'],
      executionMode: 'plan' as const,
    };
    const selections = {
      selectedSkills: ['custom:next'],
      selectedCustomIds: { 'custom:next': 'row' },
      selectedModelProfileId: 'next',
    };
    const previousUi = useUiStore.getState();
    const previous = useOmicsStore.getState();
    useUiStore.setState(selections);
    useOmicsStore.setState({
      ...composer,
      messages: [
        { id: 'one', role: 'user', content: original.content, runId: 'failed', canRetry: true },
        { id: 'two', role: 'user', content: later.content, runId: 'newer', canRetry: true },
      ],
    });
    try {
      client.streamMessage.mockImplementationOnce(async (_session, _message, _input, onEvent) => {
        expect(useOmicsStore.getState()).toMatchObject(composer);
        expect(useUiStore.getState()).toMatchObject(selections);
        onEvent.onRunId('retry');
      });
      await useOmicsStore.getState().retryMessage('failed');
      expect(client.streamMessage).toHaveBeenCalledWith(
        'sess-p3',
        original.content,
        { retryRunId: 'failed' },
        expect.any(Function),
      );
      expect(useOmicsStore.getState()).toMatchObject(composer);
      expect(useUiStore.getState()).toMatchObject(selections);
      expect(useOmicsStore.getState().messages[2]).toMatchObject({ runId: 'retry', canRetry: true });
      client.streamMessage.mockRejectedValueOnce(new Error('unavailable'));
      const messages = useOmicsStore.getState().messages;
      await useOmicsStore.getState().retryMessage('failed');
      expect(useOmicsStore.getState()).toMatchObject({ ...composer, messages, errorMessage: 'unavailable' });
      expect(useUiStore.getState()).toMatchObject(selections);
    } finally {
      useOmicsStore.setState(previous);
      useUiStore.setState(previousUi);
    }
  });

  it('restores historical controls from the session projection on reload', async () => {
    client.getProjection.mockResolvedValueOnce({
      session: {
        id: 'reloaded',
        messages: [
          { role: 'user', content: 'query', run_id: 'first', can_retry: true },
          { role: 'assistant', content: 'reply', run_id: 'first', has_report: true },
          { role: 'user', content: 'query', run_id: 'failed', can_retry: true },
        ],
      },
    });
    await useOmicsStore.getState().switchSession('reloaded');
    expect(useOmicsStore.getState().messages).toMatchObject([
      { runId: 'first', canRetry: true },
      { runId: 'first', hasReport: true },
      { runId: 'failed', canRetry: true },
    ]);
  });

  it('rejects unavailable, unbound and busy retries', async () => {
    useOmicsStore.setState({
      messages: [
        { id: 'a', role: 'user', content: 'legacy' },
        { id: 'b', role: 'user', content: 'protocol', runId: 'protocol', canRetry: false },
        { id: 'c', role: 'user', content: 'chat', runId: 'chat', canRetry: true },
      ],
    });
    await useOmicsStore.getState().retryMessage('legacy');
    await useOmicsStore.getState().retryMessage('protocol');
    useOmicsStore.setState({ isStreaming: true });
    await useOmicsStore.getState().retryMessage('chat');
    expect(client.streamMessage).not.toHaveBeenCalled();
  });

  it.each(['completed', 'failed'])('syncs bound messages on a %s stream even with partial output', async (status) => {
    client.streamMessage.mockImplementationOnce(async (_sid, _message, _input, onEvent) => {
      onEvent({ type: 'assistant_delta', run_id: 'bound', content: 'partial' });
    });
    client.listRuns.mockResolvedValueOnce([{ id: 'bound', status }]);
    client.getProjection.mockResolvedValueOnce({
      messages: [
        { role: 'user', content: 'query', run_id: 'bound', can_retry: true },
        ...(status === 'completed' ? [{ role: 'assistant', content: 'final', run_id: 'bound', has_report: true }] : []),
      ],
    });
    await useOmicsStore.getState().submitMessage('query');
    const messages = useOmicsStore.getState().messages;
    expect(messages[0]).toMatchObject({ runId: 'bound', canRetry: true });
    if (status === 'completed') {
      expect(messages[1]).toMatchObject({ runId: 'bound', hasReport: true, content: 'final' });
    } else {
      expect(messages).toHaveLength(1);
    }
  });

  it('loads, creates, and deletes prompt templates via /api/v1/templates', async () => {
    client.listTemplates.mockResolvedValueOnce([
      {
        id: 'tpl-builtin',
        title: 'RNA-seq QC',
        description: 'Inspect RNA-seq',
        prompt: 'Check counts.csv',
        category: 'rna_seq',
        is_builtin: 'true',
      },
    ]);

    await useOmicsStore.getState().loadTemplates();
    expect(useOmicsStore.getState().templates).toEqual([
      {
        id: 'tpl-builtin',
        title: 'RNA-seq QC',
        description: 'Inspect RNA-seq',
        prompt: 'Check counts.csv',
        category: 'rna_seq',
        isBuiltin: true,
      },
    ]);

    client.createTemplate.mockResolvedValueOnce({ id: 'tpl-custom-1', title: 'Strict DEG' });
    client.listTemplates.mockResolvedValueOnce([
      {
        id: 'tpl-custom-1',
        title: 'Strict DEG',
        description: '',
        prompt: 'Run DESeq2 with padj < 0.01',
        category: 'custom',
        is_builtin: 'false',
      },
      {
        id: 'tpl-builtin',
        title: 'RNA-seq QC',
        description: 'Inspect RNA-seq',
        prompt: 'Check counts.csv',
        category: 'rna_seq',
        is_builtin: 'true',
      },
    ]);

    const created = await useOmicsStore.getState().createCustomTemplate({
      title: 'Strict DEG',
      prompt: 'Run DESeq2 with padj < 0.01',
    });
    expect(created?.id).toBe('tpl-custom-1');
    expect(useOmicsStore.getState().templates.map((t) => t.id)).toEqual(['tpl-custom-1', 'tpl-builtin']);

    client.deleteTemplate.mockResolvedValueOnce(undefined);
    const deleted = await useOmicsStore.getState().deleteCustomTemplate('tpl-custom-1');
    expect(deleted).toBe(true);
    expect(client.deleteTemplate).toHaveBeenCalledWith('tpl-custom-1');
    expect(useOmicsStore.getState().templates.map((t) => t.id)).toEqual(['tpl-builtin']);
  });

  it('loadExampleAndRun creates session if empty, loads rna_seq_mini files, and runs DE prompt', async () => {
    useOmicsStore.setState({ activeSessionId: '', cloudFiles: [], pendingMessageFiles: [] });
    client.createSession.mockResolvedValueOnce({ id: 'sess-demo', project_id: 'proj-1' });
    const exampleFiles = [
      { id: 'file-c', name: 'counts.csv', path: 'uploads/counts.csv', mime_type: 'text/csv', size_bytes: 664 },
      { id: 'file-m', name: 'metadata.csv', path: 'uploads/metadata.csv', mime_type: 'text/csv', size_bytes: 134 },
    ];
    client.loadExampleDataset.mockResolvedValueOnce({
      example_id: 'rna_seq_mini',
      files: exampleFiles,
      suggested_prompt: 'Run DESeq2 differential expression and plot volcano_plot.png',
    });
    client.listFiles.mockResolvedValueOnce(exampleFiles);
    client.getProjection.mockResolvedValueOnce({
      session: { id: 'sess-demo', messages: [] },
      messages: [],
      runs: [],
      files: exampleFiles,
      artifacts: [],
      plan: { steps: [] },
    });

    await useOmicsStore.getState().loadExampleAndRun('rna_seq_mini');

    expect(client.createSession).toHaveBeenCalledWith('proj-1');
    expect(client.loadExampleDataset).toHaveBeenCalledWith('sess-demo', 'rna_seq_mini');
    expect(useOmicsStore.getState().cloudFiles.map((f) => f.filename)).toEqual(['counts.csv', 'metadata.csv']);
    expect(client.streamMessage).toHaveBeenCalledWith(
      'sess-demo',
      'Run DESeq2 differential expression and plot volcano_plot.png',
      ['uploads/counts.csv', 'uploads/metadata.csv'],
      expect.any(Function),
      undefined,
      undefined,
      'run',
    );
  });

  it('compactCurrentSession compacts history, resets token counter, preserves files/artifacts, and pushes toast', async () => {
    const existingFiles = [
      {
        id: 'f1',
        filename: 'counts.csv',
        size: '664 B',
        type: 'data' as const,
        generatedAt: '10:00',
        path: 'uploads/counts.csv',
      },
    ];
    const existingArtifacts = [
      {
        id: 'a1',
        filename: 'volcano.png',
        size: '12 KB',
        type: 'image' as const,
        generatedAt: '10:05',
        path: 'results/volcano.png',
        sha256: 'abc123',
      },
    ];
    useOmicsStore.setState({
      activeSessionId: 'sess-p3',
      cloudFiles: existingFiles,
      artifacts: existingArtifacts,
      messages: [
        { id: 'm1', role: 'user', content: 'Turn 1' },
        { id: 'm2', role: 'assistant', content: 'Reply 1' },
        { id: 'm3', role: 'user', content: 'Turn 2' },
        { id: 'm4', role: 'assistant', content: 'Reply 2' },
      ],
      telemetry: {
        generateCalls: 8,
        inputTokens: 82000,
        outputTokens: 6000,
        totalTokens: 88000,
        executionCount: 4,
        executionFailures: 0,
        selfHealRecovered: false,
        selfHealCount: 0,
        lastRunUsage: null,
      },
      telemetryByRun: {
        'run-1': {
          generateCalls: 8,
          inputTokens: 82000,
          outputTokens: 6000,
          totalTokens: 88000,
          executionCount: 4,
          executionFailures: 0,
          selfHealRecovered: false,
          selfHealCount: 0,
        },
      },
    });

    client.compactSession.mockResolvedValueOnce({
      compacted: true,
      summary: '## Research Memo',
      compacted_message_count: 2,
      remaining_message_count: 3,
      estimated_tokens_before: 88000,
      estimated_tokens_after: 4200,
    });
    client.getProjection.mockResolvedValueOnce({
      session: {
        id: 'sess-p3',
        messages: [
          { role: 'assistant', content: '## Research Memo' },
          { role: 'user', content: 'Turn 2' },
          { role: 'assistant', content: 'Reply 2' },
        ],
      },
      messages: [
        { role: 'assistant', content: '## Research Memo' },
        { role: 'user', content: 'Turn 2' },
        { role: 'assistant', content: 'Reply 2' },
      ],
      runs: [],
      files: [{ id: 'f1', name: 'counts.csv', path: 'uploads/counts.csv', mime_type: 'text/csv', size_bytes: 664 }],
      artifacts: [
        {
          id: 'a1',
          name: 'volcano.png',
          path: 'results/volcano.png',
          mime_type: 'image/png',
          size_bytes: 12000,
          sha256: 'abc123',
        },
      ],
      plan: { steps: [] },
    });

    const ok = await useOmicsStore.getState().compactCurrentSession(2);
    expect(ok).toBe(true);
    expect(client.compactSession).toHaveBeenCalledWith('sess-p3', 2);
    const state = useOmicsStore.getState();
    expect(state.messages).toHaveLength(3);
    expect(state.messages[0].content).toContain('Research Memo');
    expect(state.telemetry.totalTokens).toBe(4200);
    expect(state.telemetryByRun).toEqual({});
    expect(state.cloudFiles.map((f) => f.filename)).toEqual(['counts.csv']);
    expect(state.artifacts.map((a) => a.filename)).toEqual(['volcano.png']);
    expect(useUiStore.getState().toasts.some((toast) => toast.variant === 'success')).toBe(true);
  });

  it.each([
    { prefix: '', cursor: 0 },
    { prefix: 'A', cursor: 1 },
  ])('resumes an accepted POST after an early EOF at cursor $cursor', async ({ prefix, cursor }) => {
    const run = { id: 'run-early', session_id: 'sess-p3' };
    const first = { type: 'assistant_delta', run_id: run.id, sequence: 1, content: prefix };
    const response = new Response(prefix ? `data: ${JSON.stringify(first)}\n\n` : '', {
      headers: { 'X-Run-Id': run.id, 'Content-Type': 'text/event-stream' },
    });
    const fetch = vi.fn().mockResolvedValue(response);
    vi.stubGlobal('fetch', fetch);
    const accepted = vi.fn();
    try {
      useOmicsStore.setState({ lastSequenceByRun: {} });
      client.streamMessage.mockImplementationOnce(new FusionClient('http://example.test').streamMessage);
      client.getProjection
        .mockResolvedValueOnce({
          runs: [{ ...run, status: 'running' }],
          events: { latest_sequence_by_run: { [run.id]: cursor } },
        })
        .mockResolvedValueOnce({
          runs: [{ ...run, status: 'completed' }],
          events: { latest_sequence_by_run: { [run.id]: cursor + 2 } },
        });
      client.streamRunEvents.mockImplementationOnce(async (_sid, runId, _after, { onEvent }) => {
        onEvent({ type: 'assistant_delta', run_id: runId, sequence: cursor + 1, content: 'B' });
        onEvent({ type: 'done', run_id: runId, sequence: cursor + 2, metadata: { ok: true } });
      });
      await useOmicsStore.getState().submitMessage('Analyze', undefined, accepted);
      expect(client.streamRunEvents).toHaveBeenCalledWith(run.session_id, run.id, cursor, expect.any(Object));
      await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
      expect(fetch).toHaveBeenCalledTimes(1);
      expect(accepted).toHaveBeenCalledTimes(1);
      expect(useOmicsStore.getState().messages.map((message) => message.content)).toEqual(['Analyze', prefix + 'B']);
    } finally {
      vi.unstubAllGlobals();
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
    }
  });

  it('backs off and tails a running GET after EOF even when the server cursor matches', async () => {
    const delay = vi.fn().mockResolvedValue(undefined);
    __setReconnectDelayForTests(delay);
    try {
      const run = { id: 'run-equal', session_id: 'sess-p3' };
      useOmicsStore.setState({ activeRunId: run.id, isStreaming: true, lastSequenceByRun: { [run.id]: 4 } });
      client.streamRunEvents
        .mockResolvedValueOnce(undefined)
        .mockImplementationOnce(async (_sid, id, _, { onEvent }) => {
          onEvent({ type: 'done', run_id: id, sequence: 5, metadata: { ok: true } });
        });
      client.getProjection
        .mockResolvedValueOnce({
          runs: [{ ...run, status: 'running' }],
          events: { latest_sequence_by_run: { [run.id]: 4 } },
        })
        .mockResolvedValueOnce({
          runs: [{ ...run, status: 'completed' }],
          events: { latest_sequence_by_run: { [run.id]: 5 } },
        });
      useOmicsStore.getState().ensureRunStreamAttached(run.session_id, run.id);
      await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
      expect(delay.mock.calls).toEqual([[1000]]);
      expect(client.streamRunEvents.mock.calls.map((call) => call.slice(0, 3))).toEqual([
        [run.session_id, run.id, 4],
        [run.session_id, run.id, 4],
      ]);
    } finally {
      __setReconnectDelayForTests(null);
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
    }
  });

  it('stops retrying an empty response after a deliberate disconnect during backoff', async () => {
    const run = { id: 'run-leave', session_id: 'sess-p3', status: 'running' };
    const delay = vi.fn(async () => useOmicsStore.getState().disconnectActiveStream());
    __setReconnectDelayForTests(delay);
    try {
      useOmicsStore.setState({ activeRunId: run.id, isStreaming: true, lastSequenceByRun: {} });
      client.streamRunEvents.mockResolvedValue(undefined);
      client.getProjection.mockResolvedValue({ runs: [run], events: { latest_sequence_by_run: {} } });
      useOmicsStore.getState().ensureRunStreamAttached(run.session_id, run.id);
      await vi.waitFor(() => expect(delay).toHaveBeenCalledTimes(1));
      expect(client.streamRunEvents).toHaveBeenCalledTimes(1);
      expect(client.cancelRun).not.toHaveBeenCalled();
    } finally {
      __setReconnectDelayForTests(null);
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
    }
  });

  it.each([
    { status: 'running', disconnect: 'error' },
    { status: 'completed', disconnect: 'error' },
    { status: 'completed', disconnect: 'EOF' },
    { status: 'cancelled', disconnect: 'error' },
    { status: 'failed', disconnect: 'error' },
  ])('replays missing deltas for $status on $disconnect', async ({ status, disconnect }) => {
    __setReconnectDelayForTests(async () => undefined);
    try {
      const run = { id: 'run-gap', session_id: 'sess-p3' };
      const finalStatus = status === 'running' ? 'completed' : status;
      useOmicsStore.setState({
        activeRunId: run.id,
        isStreaming: true,
        lastSequenceByRun: { 'run-gap': 3, 'run-old': 4 },
        messages: [{ id: 'old', role: 'assistant', content: 'Earlier reply' }],
      });
      client.streamRunEvents
        .mockImplementationOnce(async (_sid, runId, _cursor, { onEvent }) => {
          onEvent({ type: 'assistant_delta', run_id: runId, sequence: 4, content: 'A' });
          if (disconnect === 'error') throw new TypeError('network dropped');
        })
        .mockImplementationOnce(async (_sid, runId, cursor, { onEvent }) => {
          onEvent({ type: 'assistant_delta', run_id: runId, sequence: 4, content: 'A' });
          for (const [index, content] of [...'BCD'].entries()) {
            const sequence = index + 5;
            if (sequence > cursor) onEvent({ type: 'assistant_delta', run_id: runId, sequence, content });
          }
          onEvent({ type: 'done', run_id: runId, sequence: 8, metadata: { ok: finalStatus === 'completed' } });
        });
      client.getProjection
        .mockResolvedValueOnce({
          runs: [{ ...run, status }],
          messages:
            disconnect === 'EOF'
              ? [
                  { role: 'assistant', content: 'Earlier reply' },
                  { role: 'assistant', content: 'ABCD' },
                ]
              : [],
          events: { latest_sequence_by_run: { 'run-gap': status === 'running' ? 6 : 8, 'run-old': 99 } },
        })
        .mockResolvedValueOnce({
          runs: [{ ...run, status: finalStatus }],
          events: { latest_sequence_by_run: { 'run-gap': 8 } },
        });

      useOmicsStore.getState().ensureRunStreamAttached(run.session_id, run.id);
      await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
      const state = useOmicsStore.getState();
      expect(state.messages.map((message) => message.content)).toEqual(
        finalStatus === 'completed' ? ['Earlier reply', 'ABCD'] : ['Earlier reply'],
      );
      expect(client.streamRunEvents.mock.calls.map((call) => call.slice(0, 3))).toEqual([
        [run.session_id, run.id, 3],
        [run.session_id, run.id, 4],
      ]);
      expect(state.lastSequenceByRun).toEqual({ 'run-gap': 8, 'run-old': 4 });
      expect(state.runs[0].rawStatus).toBe(finalStatus);
    } finally {
      __setReconnectDelayForTests(null);
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
    }
  });

  it.each(['error', 'EOF'])('preserves the submitted assistant prefix on POST %s', async (disconnect) => {
    useOmicsStore.setState({ lastSequenceByRun: {} });
    client.streamMessage.mockImplementationOnce(async (_sid, _message, _files, onEvent) => {
      onEvent({ type: 'assistant_delta', run_id: 'run-post', sequence: 1, content: 'AB' });
      if (disconnect === 'error') throw new TypeError('network dropped');
    });
    client.streamRunEvents.mockImplementationOnce(async (_sid, runId, _cursor, { onEvent }) => {
      onEvent({ type: 'assistant_delta', run_id: runId, sequence: 2, content: 'CD' });
      onEvent({ type: 'done', run_id: runId, sequence: 3, metadata: { ok: true } });
    });
    const projection = {
      runs: [{ id: 'run-post', session_id: 'sess-p3', status: 'completed' }],
      events: { latest_sequence_by_run: { 'run-post': 3 } },
    };
    if (disconnect === 'EOF') client.getProjection.mockResolvedValueOnce(projection);
    client.getProjection.mockResolvedValueOnce(projection);

    await useOmicsStore.getState().submitMessage('Analyze');
    await vi.waitFor(() => expect(useOmicsStore.getState().isStreaming).toBe(false));
    expect(client.streamRunEvents).toHaveBeenCalledWith('sess-p3', 'run-post', 1, expect.any(Object));
    expect(useOmicsStore.getState().messages.map((message) => message.content)).toEqual(['Analyze', 'ABCD']);
  });

  it('reconnects attachToActiveRun with backoff using lastSequenceByRun and skips retries on 401', async () => {
    __setReconnectDelayForTests(async () => undefined);
    try {
      useOmicsStore.setState({
        activeSessionId: 'sess-rec',
        activeProjectId: 'proj-1',
        activeRunId: 'run-rec',
        isStreaming: true,
        locale: 'en',
        lastSequenceByRun: { 'run-rec': 3 },
      });

      const seenCursors: number[] = [];
      client.streamRunEvents
        .mockImplementationOnce(async (_sid, _rid, cursor, { onEvent }) => {
          seenCursors.push(cursor);
          onEvent({ type: 'assistant_delta', run_id: 'run-rec', sequence: 5, content: 'chunk ' });
          throw new TypeError('network dropped');
        })
        .mockImplementationOnce(async (_sid, _rid, cursor, { onEvent }) => {
          seenCursors.push(cursor);
          onEvent({ type: 'done', run_id: 'run-rec', sequence: 6, metadata: { ok: true } });
        });
      client.getProjection
        .mockResolvedValueOnce({
          session: { id: 'sess-rec' },
          runs: [{ id: 'run-rec', session_id: 'sess-rec', status: 'running' }],
          events: { latest_sequence_by_run: { 'run-rec': 5 } },
        })
        .mockResolvedValueOnce({
          session: { id: 'sess-rec' },
          runs: [{ id: 'run-rec', session_id: 'sess-rec', status: 'completed' }],
          events: { latest_sequence_by_run: { 'run-rec': 6 } },
        });

      useOmicsStore.getState().ensureRunStreamAttached('sess-rec', 'run-rec');
      await vi.waitFor(() => {
        expect(seenCursors).toEqual([3, 5]);
        expect(useOmicsStore.getState().isStreaming).toBe(false);
      });

      // Verify HTTP 401 stops retrying immediately.
      client.streamRunEvents.mockReset();
      client.getProjection.mockReset();
      useOmicsStore.setState({
        activeSessionId: 'sess-401',
        activeRunId: 'run-401',
        isStreaming: true,
        lastSequenceByRun: { 'run-401': 1 },
      });
      client.streamRunEvents.mockRejectedValueOnce(
        new ApiStatusError('Run stream', new Response('unauthorized', { status: 401 }), 'unauthorized'),
      );
      client.getProjection.mockResolvedValueOnce({
        session: { id: 'sess-401' },
        runs: [{ id: 'run-401', session_id: 'sess-401', status: 'running' }],
        events: { latest_sequence_by_run: { 'run-401': 1 } },
      });
      useOmicsStore.getState().ensureRunStreamAttached('sess-401', 'run-401');
      await vi.waitFor(() => {
        expect(client.streamRunEvents).toHaveBeenCalledTimes(1);
      });
    } finally {
      __setReconnectDelayForTests(null);
    }
  });
});

describe('U-17 streaming batching, rAF coalescing & stop confirmation flag', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    client.disconnectActiveStream.mockReturnValue(undefined);
    client.listProjectTasks.mockResolvedValue([]);
    client.listRuns.mockResolvedValue([]);
    client.listArtifacts.mockResolvedValue([]);
    client.listPlan.mockResolvedValue([]);
    client.getProjection.mockResolvedValue(null);
    useOmicsStore.setState({
      activeProjectId: 'proj-perf',
      activeSessionId: 'sess-perf',
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      runs: [],
      isStreaming: false,
      isStoppingRun: false,
      activeRunId: null,
      lastSequenceByRun: {},
      statusText: 'Ready',
      errorMessage: null,
      planApproval: { status: 'idle' },
    });
  });

  it('commits sequence watermark and assistant delta in a single batched set()', async () => {
    const previous = { id: 'streaming-assistant', role: 'assistant' as const, runId: 'previous', content: 'Earlier' };
    useOmicsStore.setState({ messages: [previous] });
    const assistants = () => useOmicsStore.getState().messages.filter((message) => message.role === 'assistant');
    let releaseStream!: () => void;
    let emitEvent!: (event: Record<string, unknown>) => void;
    client.streamMessage.mockImplementation(async (_sid, _msg, _files, onEvent) => {
      emitEvent = onEvent;
      await new Promise<void>((resolve) => {
        releaseStream = resolve;
      });
    });

    const streamPromise = useOmicsStore.getState().submitMessage('Stream test');
    await vi.waitFor(() => expect(emitEvent).toBeTypeOf('function'));

    const rafCallbacks: FrameRequestCallback[] = [];
    const origRaf = window.requestAnimationFrame;
    const origCaf = window.cancelAnimationFrame;
    window.requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      rafCallbacks.push(cb);
      return rafCallbacks.length;
    });
    window.cancelAnimationFrame = vi.fn();

    try {
      const listener = vi.fn();
      const unsub = useOmicsStore.subscribe(listener);

      // First token with sequence commits BOTH lastSequenceByRun and messages in exactly ONE set().
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 1, content: 'Hello ' });
      expect(listener).toHaveBeenCalledTimes(1);
      expect(useOmicsStore.getState().lastSequenceByRun['run-batch']).toBe(1);
      expect(useOmicsStore.getState().activeRunId).toBe('run-batch');
      expect(assistants()).toMatchObject([previous, { runId: 'run-batch', content: 'Hello ', isPending: false }]);

      // Rapid subsequent deltas in the same frame coalesce with 0 extra store notifications.
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 2, content: 'world' });
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 3, content: '!' });
      expect(listener).toHaveBeenCalledTimes(1);

      // Duplicate buffered sequence is ignored.
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 3, content: 'DUP' });
      expect(listener).toHaveBeenCalledTimes(1);

      // Flushing animation frame commits all coalesced deltas in one single set().
      const frameCb = rafCallbacks.shift();
      expect(frameCb).toBeTypeOf('function');
      frameCb!(16);
      expect(listener).toHaveBeenCalledTimes(2);
      expect(useOmicsStore.getState().lastSequenceByRun['run-batch']).toBe(3);
      expect(assistants()).toMatchObject([previous, { runId: 'run-batch', content: 'Hello world!', isPending: false }]);

      // Subsequent burst coalesces while rAF gate is armed, then flushes synchronously on final_answer in a single set().
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 4, content: ' Next' });
      const countBeforeSecondBurst = listener.mock.calls.length;
      emitEvent({ type: 'assistant_delta', run_id: 'run-batch', sequence: 5, content: ' chunk' });
      expect(listener).toHaveBeenCalledTimes(countBeforeSecondBurst);

      emitEvent({ type: 'final_answer', run_id: 'run-batch', sequence: 6, content: 'Final answer.' });
      expect(listener).toHaveBeenCalledTimes(countBeforeSecondBurst + 1);
      expect(useOmicsStore.getState().lastSequenceByRun['run-batch']).toBe(6);
      expect(assistants()).toMatchObject([previous, { runId: 'run-batch', content: 'Final answer.' }]);
      expect(assistants()[1]?.isPending).toBeFalsy();

      unsub();
    } finally {
      window.requestAnimationFrame = origRaf;
      window.cancelAnimationFrame = origCaf;
      releaseStream();
      await streamPromise;
    }
  });

  it('tracks stop confirmation via isStoppingRun and isAwaitingStopConfirmation without fragile string checks', async () => {
    let releaseStream!: () => void;
    let emitEvent!: (event: Record<string, unknown>) => void;
    client.streamMessage.mockImplementation(async (_sid, _msg, _files, onEvent) => {
      emitEvent = onEvent;
      await new Promise<void>((resolve) => {
        releaseStream = resolve;
      });
    });

    const streamPromise = useOmicsStore.getState().submitMessage('Long analysis');
    await vi.waitFor(() => expect(emitEvent).toBeTypeOf('function'));

    expect(useOmicsStore.getState().isStoppingRun).toBe(false);
    expect(isAwaitingStopConfirmation(useOmicsStore.getState())).toBe(false);

    // Custom localized statusText still recognized when isStoppingRun flag is true.
    useOmicsStore.setState({ isStoppingRun: true, statusText: 'Stopping…' });
    expect(isAwaitingStopConfirmation(useOmicsStore.getState())).toBe(true);

    // Stream event phase cancellation_rejected clears isStoppingRun cleanly.
    emitEvent({
      type: 'trace',
      run_id: 'run-stop-flag',
      sequence: 1,
      metadata: { phase: 'cancellation_rejected' },
    });
    expect(useOmicsStore.getState().isStoppingRun).toBe(false);
    expect(isAwaitingStopConfirmation(useOmicsStore.getState())).toBe(false);

    // Stream event phase cancellation_requested sets both flag and label.
    emitEvent({
      type: 'trace',
      run_id: 'run-stop-flag',
      sequence: 2,
      metadata: { phase: 'cancellation_requested' },
    });
    expect(useOmicsStore.getState().isStoppingRun).toBe(true);
    expect(useOmicsStore.getState().statusText).toBe(STOP_CONFIRMATION_STATUS_TEXT);
    expect(isAwaitingStopConfirmation(useOmicsStore.getState())).toBe(true);

    // Confirmed termination resets isStoppingRun back to false.
    client.cancelRun.mockResolvedValueOnce({ accepted: true, terminated: true, namespace_reset: false });
    await useOmicsStore.getState().stopStreaming();
    expect(useOmicsStore.getState().isStoppingRun).toBe(false);
    expect(useOmicsStore.getState().isStreaming).toBe(false);
    expect(isAwaitingStopConfirmation(useOmicsStore.getState())).toBe(false);

    releaseStream();
    await streamPromise;
  });

  it('preserves deep-link URL task across switchSession -> hydrateFromApi race and clears loading when already active', async () => {
    window.history.replaceState({}, '', '/app/projects/proj-real/tasks/task-1');
    try {
      let resolveProjects!: (value: Array<{ id: string; title: string }>) => void;
      client.listProjects.mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveProjects = resolve;
          }),
      );
      client.listProjectTasks.mockResolvedValueOnce([
        { id: 'task-2', project_id: 'proj-real', title: 'Task Two' },
        { id: 'task-1', project_id: 'proj-real', title: 'Task One' },
      ]);
      client.getProjection.mockResolvedValue({
        session: { id: 'task-1', project_id: 'proj-real', title: 'Task One', messages: [] },
        runs: [],
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      });

      const hydratePromise = useOmicsStore.getState().hydrateFromApi();
      const switchPromise = useOmicsStore.getState().switchSession('task-1');
      await switchPromise;
      resolveProjects([{ id: 'proj-real', title: 'Real Project' }]);
      await hydratePromise;

      expect(useOmicsStore.getState()).toMatchObject({
        activeProjectId: 'proj-real',
        activeSessionId: 'task-1',
        isLoading: false,
      });
      expect(useOmicsStore.getState().sessions.map((s) => s.id)).toEqual(expect.arrayContaining(['task-1', 'task-2']));

      // Re-hydrating while urlSessionId is already loaded must clear isLoading instead of deadlocking true.
      client.listProjects.mockResolvedValueOnce([{ id: 'proj-real', title: 'Real Project' }]);
      client.listProjectTasks.mockResolvedValueOnce([
        { id: 'task-2', project_id: 'proj-real', title: 'Task Two' },
        { id: 'task-1', project_id: 'proj-real', title: 'Task One' },
      ]);
      await useOmicsStore.getState().hydrateFromApi();
      expect(useOmicsStore.getState()).toMatchObject({
        activeProjectId: 'proj-real',
        activeSessionId: 'task-1',
        isLoading: false,
      });

      // Simulate cold page reload where localStorage pre-seeded activeSessionId === urlSessionId with empty messages.
      useOmicsStore.getState().startNewSession();
      persistActiveSessionId('task-1');
      useOmicsStore.setState({
        activeProjectId: 'proj-real',
        activeSessionId: 'task-1',
        messages: [],
      });
      client.listProjects.mockResolvedValueOnce([{ id: 'proj-real', title: 'Real Project' }]);
      client.listProjectTasks.mockResolvedValueOnce([{ id: 'task-1', project_id: 'proj-real', title: 'Task One' }]);
      client.getProjection.mockResolvedValueOnce({
        session: {
          id: 'task-1',
          project_id: 'proj-real',
          title: 'Task One',
          messages: [{ role: 'assistant', content: 'Loaded after reload', created_at: '2026-12-22T00:00:00Z' }],
        },
        messages: [{ role: 'assistant', content: 'Loaded after reload', created_at: '2026-12-22T00:00:00Z' }],
        runs: [],
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      });
      await useOmicsStore.getState().hydrateFromApi();
      expect(useOmicsStore.getState().messages.map((m) => m.content)).toEqual(['Loaded after reload']);
      expect(useOmicsStore.getState().isLoading).toBe(false);
    } finally {
      clearActiveSessionId();
      window.history.replaceState({}, '', '/');
    }
  });

  it('recovers activeProjectId and does not leak in-flight switch guard after supersede or failed deep link', async () => {
    window.history.replaceState({}, '', '/app/projects/biomni-general-biology-0123456789ab/tasks/task-deleted');
    try {
      useOmicsStore.setState({
        activeProjectId: 'biomni-general-biology',
        activeSessionId: '',
        projects: [],
        sessions: [],
      });
      let resolveProjects!: (value: Array<{ id: string; title: string }>) => void;
      client.listProjects.mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveProjects = resolve;
          }),
      );
      client.listProjectTasks.mockResolvedValueOnce([
        { id: 'task-live', project_id: 'biomni-general-biology-0123456789ab', title: 'Live Task' },
      ]);
      client.getProjection.mockRejectedValueOnce(new Error('Session not found'));

      const hydratePromise = useOmicsStore.getState().hydrateFromApi();
      await useOmicsStore.getState().switchSession('task-deleted');
      resolveProjects([{ id: 'biomni-general-biology-0123456789ab', title: 'Omics Research' }]);
      await hydratePromise;

      expect(useOmicsStore.getState().activeProjectId).toBe('biomni-general-biology-0123456789ab');
      expect(useOmicsStore.getState().isLoading).toBe(false);

      // Superseding an in-flight switchSession with startNewSession must not leave urlSessionId permanently guarded.
      let rejectStaleSwitch!: (error: Error) => void;
      client.getProjection.mockImplementationOnce(
        () =>
          new Promise((_, reject) => {
            rejectStaleSwitch = reject;
          }),
      );
      const staleSwitch = useOmicsStore.getState().switchSession('task-deleted');
      useOmicsStore.getState().startNewSession();
      rejectStaleSwitch(new Error('aborted'));
      await staleSwitch;

      client.listProjects.mockResolvedValueOnce([
        { id: 'biomni-general-biology-0123456789ab', title: 'Omics Research' },
      ]);
      client.listProjectTasks.mockResolvedValueOnce([
        { id: 'task-live', project_id: 'biomni-general-biology-0123456789ab', title: 'Live Task' },
      ]);
      client.getProjection.mockResolvedValueOnce({
        session: { id: 'task-deleted', project_id: 'biomni-general-biology-0123456789ab', messages: [] },
        runs: [],
        files: [],
        artifacts: [],
        plan: { steps: [] },
        plan_approval: { status: 'idle' },
        governance: null,
      });
      await useOmicsStore.getState().hydrateFromApi();
      expect(useOmicsStore.getState().activeSessionId).toBe('task-deleted');
      expect(useOmicsStore.getState().isLoading).toBe(false);
    } finally {
      window.history.replaceState({}, '', '/');
    }
  });
});
