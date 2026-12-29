import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fusionClient } from '../api/fusionClient';
import { mapFileToArtifact } from './storeHelpers';
import { useOmicsStore } from './useOmicsStore';
import { useUiStore } from './uiStore';

const project = { id: 'project-a', title: 'A' };
const fresh = { id: 'new-task', project_id: project.id };
const old = { id: 'prior-task', project_id: project.id };

function stored(name: string) {
  return { id: name, name, path: `uploads/${name}`, size_bytes: 1, mime_type: 'text/csv' };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

describe('project home uploads', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/app/projects/project-a');
    useOmicsStore.getState().startNewSession();
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: project.id,
      activeSessionId: old.id,
      projects: [project],
      sessions: [old],
      composerDraft: 'Run QC',
      pendingMessageFiles: ['uploads/old.csv'],
    });
    vi.spyOn(fusionClient, 'createSession').mockResolvedValue(fresh);
    vi.spyOn(fusionClient, 'listProjectTasks').mockResolvedValue([fresh, old]);
    vi.spyOn(fusionClient, 'streamMessage').mockResolvedValue(undefined);
    vi.spyOn(fusionClient, 'getProjection').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'listRuns').mockResolvedValue([]);
    vi.spyOn(fusionClient, 'listArtifacts').mockResolvedValue([]);
    vi.spyOn(fusionClient, 'listPlan').mockResolvedValue([]);
  });

  afterEach(() => {
    window.history.replaceState({}, '', '/');
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('blocks task actions until the route, project and loaded projection agree', async () => {
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    const projection = deferred<{ session: typeof fresh; plan_approval: null }>();
    vi.mocked(fusionClient.getProjection).mockReturnValueOnce(projection.promise);
    const upload = vi.spyOn(fusionClient, 'uploadFile').mockResolvedValue(stored('b.csv'));
    const files = [new File(['b'], 'b.csv')];
    useOmicsStore.setState({
      loadedSessionId: old.id,
      messages: [{ id: 'm', role: 'user', content: 'old', runId: 'r', canRetry: true }],
    });
    const { switchSession, uploadCloudFiles, submitMessage, retryMessage } = useOmicsStore.getState();
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
    expect(await uploadCloudFiles(files)).toBe(false);
    const loading = switchSession(fresh.id);
    expect(await uploadCloudFiles(files)).toBe(false);
    expect(await useOmicsStore.getState().deleteCloudFile('old')).toBe(false);
    await submitMessage('wrong task');
    await retryMessage('r');
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    projection.resolve({ session: fresh, plan_approval: null });
    await loading;
    expect(useOmicsStore.getState()).toMatchObject({ activeSessionId: fresh.id, isLoading: false });
    window.history.replaceState({}, '', '/app/projects/project-b/tasks/new-task');
    expect(await uploadCloudFiles(files)).toBe(false);
    expect(upload).not.toHaveBeenCalled();
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
    expect(await uploadCloudFiles(files)).toBe(true);
    expect(upload).toHaveBeenCalledExactlyOnceWith(fresh.id, files[0]);
  });

  it.each([
    'account',
    'project',
    'session',
    'project route',
    'task route',
  ])('stops before the next file POST when the %s changes during upload', async (change) => {
    const ui = useUiStore.getState();
    useUiStore.setState({ uiPrefsUserId: 'alice' });
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({ loadedSessionId: old.id, pendingMessageFiles: [] });
    const first = deferred<Response>();
    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(first.promise)
      .mockResolvedValue(Response.json(stored('two.csv')));
    vi.stubGlobal('fetch', fetchMock);
    const { uploadCloudFiles, switchProject, switchSession } = useOmicsStore.getState();
    const file = new File(['1'], 'one + 1.csv');
    const batch = uploadCloudFiles([file, new File(['2'], 'two.csv')]);
    try {
      await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
      if (change === 'account') {
        window.dispatchEvent(new CustomEvent('biomni:auth-restored', { detail: { userId: 'bob' } }));
        ui.hydrateUiPrefs('bob');
      } else if (change === 'project' || change === 'project route') {
        window.history.replaceState({}, '', '/app/projects/project-b');
        if (change === 'project') await switchProject('project-b');
      } else {
        window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
        if (change === 'session') {
          vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
          vi.mocked(fusionClient.getProjection).mockResolvedValueOnce({ session: fresh, plan_approval: null });
          await switchSession(fresh.id);
        }
      }
      first.resolve(Response.json(stored(file.name)));
      const result = await batch;
      expect(fetchMock).toHaveBeenCalledOnce();
      const [url, options] = fetchMock.mock.calls[0];
      expect(url).toContain('/sessions/prior-task/files/upload?');
      expect(new URL(url, window.location.origin).searchParams.get('filename')).toBe(file.name);
      expect(options.method).toBe('POST');
      expect(options.body).toBe(file);
      expect(result).toBe(false);
      expect(fusionClient.listProjectTasks).not.toHaveBeenCalledWith(project.id);
      expect(useOmicsStore.getState()).toMatchObject({ cloudFiles: [], pendingMessageFiles: [], isLoading: false });
    } finally {
      useUiStore.setState({ uiPrefsUserId: ui.uiPrefsUserId });
    }
  });

  it.each([
    'account',
    'project',
    'new draft',
  ])('sends no files or queued message when %s invalidates pending session creation', async (change) => {
    const ui = useUiStore.getState();
    useUiStore.setState({ uiPrefsUserId: 'alice' });
    const creation = deferred<typeof fresh>();
    vi.mocked(fusionClient.createSession).mockReturnValue(creation.promise);
    const fetchMock = vi.fn().mockRejectedValue(new Error('unexpected request'));
    vi.stubGlobal('fetch', fetchMock);
    const { uploadCloudFiles, submitMessage, switchProject, startNewSession } = useOmicsStore.getState();
    const batch = uploadCloudFiles([new File(['1'], 'one.csv'), new File(['2'], 'two.csv')]);
    const send = submitMessage('Run QC');
    try {
      expect(fusionClient.createSession).toHaveBeenCalledExactlyOnceWith(project.id);
      if (change === 'account') {
        window.dispatchEvent(new CustomEvent('biomni:auth-restored', { detail: { userId: 'bob' } }));
        ui.hydrateUiPrefs('bob');
      } else if (change === 'project') {
        window.history.replaceState({}, '', '/app/projects/project-b');
        await switchProject('project-b');
      } else {
        startNewSession();
      }
      creation.resolve(fresh);
      const [result] = await Promise.all([batch, send]);
      expect(fetchMock).not.toHaveBeenCalled();
      expect(result).toBe(false);
      expect(fusionClient.streamMessage).not.toHaveBeenCalled();
      expect(useOmicsStore.getState()).toMatchObject({
        activeSessionId: '',
        pendingMessageFiles: [],
        composerDraft: '',
      });
    } finally {
      useUiStore.setState({ uiPrefsUserId: ui.uiPrefsUserId });
    }
  });

  it('discards creation after navigation and uploads the original files on a fresh attempt', async () => {
    const creation = deferred<typeof fresh>();
    vi.mocked(fusionClient.createSession).mockReturnValueOnce(creation.promise);
    const files = [new File(['1'], 'one.csv'), new File(['2'], 'two + 2.csv')];
    const fetchMock = vi.fn(async (_url: string, { body }: { body: File }) => Response.json(stored(body.name)));
    vi.stubGlobal('fetch', fetchMock);
    const { uploadCloudFiles } = useOmicsStore.getState();
    const stale = uploadCloudFiles(files);
    window.history.replaceState({}, '', '/app/projects/project-b');
    creation.resolve({ ...fresh, id: 'stale' });
    expect(await stale).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({ activeSessionId: '', isLoading: false });
    window.history.replaceState({}, '', '/app/projects/project-a');
    expect(await uploadCloudFiles(files)).toBe(true);
    expect(fusionClient.createSession).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    fetchMock.mock.calls.forEach(([url, options], index) => {
      expect(url).toContain('/sessions/new-task/files/upload?');
      expect(new URL(url, window.location.origin).searchParams.get('filename')).toBe(files[index].name);
      expect(options.body).toBe(files[index]);
    });
    expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['uploads/one.csv', 'uploads/two + 2.csv']);
  });

  it('unlocks the selected task immediately and ignores an older example while another loads', async () => {
    const example = { example_id: 'rna_seq_mini', files: [stored('counts.csv')], suggested_prompt: 'Review' };
    const first = deferred<typeof example>();
    const second = deferred<typeof example>();
    const load = vi
      .spyOn(fusionClient, 'loadExampleDataset')
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);
    vi.spyOn(fusionClient, 'listFiles').mockResolvedValue(example.files);
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.getProjection).mockResolvedValueOnce({ session: old, plan_approval: null });
    const { loadExampleAndRun, switchSession, startNewSession, loadExampleIntoSession } = useOmicsStore.getState();
    const previous = loadExampleAndRun();
    await vi.waitFor(() => expect(load).toHaveBeenCalledOnce());
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    await switchSession(old.id);
    expect(useOmicsStore.getState()).toMatchObject({ loadedSessionId: old.id, isLoadingExample: false });

    window.history.replaceState({}, '', '/app/projects/project-a');
    startNewSession();
    const next = loadExampleIntoSession(example.example_id, { autoRun: false });
    await vi.waitFor(() => expect(load).toHaveBeenCalledTimes(2));
    first.resolve(example);
    await previous;
    expect(useOmicsStore.getState().isLoadingExample).toBe(true);
    await useOmicsStore.getState().submitMessage('Wait for the example');
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    second.resolve(example);
    await next;
    expect(useOmicsStore.getState()).toMatchObject({ isLoadingExample: false, composerDraft: 'Review' });
  });

  it.each([true, false])('isolates attachments while the example loads (autoRun=%s)', async (autoRun) => {
    const files = [stored('counts.csv'), stored('metadata.csv')];
    const example = { example_id: 'rna_seq_mini', files, suggested_prompt: 'Review example' };
    const dataset = deferred<typeof example>();
    const pendingUpload = deferred<ReturnType<typeof stored>>();
    vi.spyOn(fusionClient, 'loadExampleDataset').mockReturnValue(dataset.promise);
    vi.spyOn(fusionClient, 'listFiles').mockResolvedValue(files);
    const upload = vi.spyOn(fusionClient, 'uploadFile').mockReturnValue(pendingUpload.promise);
    const { startNewSession, loadExampleIntoSession, uploadCloudFiles } = useOmicsStore.getState();
    startNewSession();
    const loading = loadExampleIntoSession(example.example_id, { autoRun });
    await vi.waitFor(() => expect(fusionClient.loadExampleDataset).toHaveBeenCalledOnce());
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
    const mine = new File(['x'], 'mine.csv');
    const attempt = uploadCloudFiles([mine]);
    // Exercise both orderings: early upload in edit mode, late upload during automatic submission.
    if (!autoRun) {
      pendingUpload.resolve(stored(mine.name));
      await attempt;
    }
    dataset.resolve(example);
    if (autoRun) {
      await vi.waitFor(() => expect(useOmicsStore.getState().isLoadingExample).toBe(false));
      pendingUpload.resolve(stored(mine.name));
    }
    const [accepted] = await Promise.all([attempt, loading]);

    const paths = files.map((file) => file.path);
    if (autoRun) {
      expect(fusionClient.streamMessage).toHaveBeenCalledOnce();
      expect(vi.mocked(fusionClient.streamMessage).mock.calls[0][2]).toEqual(paths);
    } else {
      expect(fusionClient.streamMessage).not.toHaveBeenCalled();
      expect(useOmicsStore.getState().pendingMessageFiles).toEqual(paths);
    }
    expect(accepted).toBe(false);
    expect(upload).not.toHaveBeenCalled();
    if (!autoRun) {
      expect(await uploadCloudFiles([mine])).toBe(true);
      expect(useOmicsStore.getState().pendingMessageFiles).toEqual([...paths, 'uploads/mine.csv']);
    }
  });

  it('shares one new session through delayed hydration, concurrent uploads and immediate send', async () => {
    const projects = deferred<(typeof project)[]>();
    const creation = deferred<typeof fresh>();
    vi.spyOn(fusionClient, 'getCapabilities').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'listProjects').mockReturnValue(projects.promise);
    vi.mocked(fusionClient.createSession).mockReturnValue(creation.promise);
    const upload = vi.spyOn(fusionClient, 'uploadFile').mockImplementation(async (_, file) => stored(file.name));
    const { hydrateFromApi, uploadCloudFiles, submitMessage } = useOmicsStore.getState();
    const hydrate = hydrateFromApi();
    const first = uploadCloudFiles([new File(['a'], 'a.csv')]);
    const second = uploadCloudFiles([new File(['b'], 'b.csv')]);
    const send = submitMessage('Run QC');
    projects.resolve([project]);
    await hydrate;
    expect(useOmicsStore.getState()).toMatchObject({ activeSessionId: '', composerDraft: 'Run QC' });
    expect(upload).not.toHaveBeenCalled();
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    creation.resolve(fresh);
    expect(await Promise.all([first, second, send])).toEqual([true, true, undefined]);
    expect(fusionClient.createSession).toHaveBeenCalledExactlyOnceWith(project.id);
    expect(upload.mock.calls.map(([id, file]) => [id, file.name])).toEqual([
      [fresh.id, 'a.csv'],
      [fresh.id, 'b.csv'],
    ]);
    expect(vi.mocked(fusionClient.streamMessage).mock.calls[0].slice(0, 3)).toEqual([
      fresh.id,
      'Run QC',
      ['uploads/a.csv', 'uploads/b.csv'],
    ]);
  });

  it('keeps home text typed while history loads', async () => {
    const projection = deferred<{ session: typeof fresh; plan_approval: null }>();
    vi.spyOn(fusionClient, 'listProjects').mockResolvedValue([project]);
    vi.spyOn(fusionClient, 'getCapabilities').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.getProjection).mockReturnValueOnce(projection.promise);
    const store = useOmicsStore.getState();
    store.startNewSession();
    const loading = store.hydrateFromApi();
    await vi.waitFor(() => expect(fusionClient.getProjection).toHaveBeenCalledWith(fresh.id));
    store.setComposerDraft('New question');
    projection.resolve({ session: fresh, plan_approval: null });
    await loading;
    expect(useOmicsStore.getState().composerDraft).toBe('New question');
  });

  it.each(['text', 'upload', 'switch'])('keeps failed input in history alongside a new %s', async (action) => {
    const response = deferred<void>();
    vi.mocked(fusionClient.streamMessage).mockImplementationOnce(async () => {
      await response.promise;
      throw new TypeError('offline');
    });
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({ loadedSessionId: old.id, pendingMessageFiles: [], composerHistory: [] });
    const store = useOmicsStore.getState();
    const send = store.submitMessage('Run QC');
    if (action === 'text') store.setComposerDraft('Next question');
    if (action === 'upload') {
      vi.spyOn(fusionClient, 'uploadFile').mockResolvedValue(stored('next.csv'));
      await store.uploadCloudFiles([new File(['x'], 'next.csv')]);
    }
    if (action === 'switch') {
      vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
      vi.mocked(fusionClient.getProjection)
        .mockResolvedValueOnce({ session: fresh, plan_approval: null })
        .mockResolvedValueOnce({ session: old, plan_approval: null });
      await store.switchSession(fresh.id);
    }
    response.resolve();
    await send;
    if (action === 'switch') await store.switchSession(old.id);
    const nextDraft = action === 'text' ? 'Next question' : '';
    expect(useOmicsStore.getState().composerDraft).toBe(nextDraft);
    store.recallPreviousComposerHistory();
    expect(useOmicsStore.getState().composerDraft).toBe('Run QC');
    store.recallNextComposerHistory();
    expect(useOmicsStore.getState().composerDraft).toBe(nextDraft);
    if (action === 'upload') expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['uploads/next.csv']);
  });

  it('keeps an upload newer than the compaction snapshot through queued send', async () => {
    const tasks = deferred<(typeof old)[]>();
    const events = deferred<{ events: [] }>();
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({ loadedSessionId: old.id, pendingMessageFiles: [] });
    vi.spyOn(fusionClient, 'compactSession').mockResolvedValue({
      compacted: true,
      summary: 'summary',
      compacted_message_count: 2,
      remaining_message_count: 1,
    });
    vi.mocked(fusionClient.getProjection).mockResolvedValueOnce({ session: old, files: [], plan_approval: null });
    vi.spyOn(fusionClient, 'listEvents').mockReturnValueOnce(events.promise);
    vi.spyOn(fusionClient, 'uploadFile').mockResolvedValue(stored('new.csv'));
    vi.mocked(fusionClient.listProjectTasks).mockReturnValueOnce(tasks.promise);
    const store = useOmicsStore.getState();
    const compact = store.compactCurrentSession();
    await vi.waitFor(() => expect(fusionClient.listEvents).toHaveBeenCalled());
    const upload = store.uploadCloudFiles([new File(['x'], 'new.csv')]);
    const send = store.submitMessage('Run QC');
    await vi.waitFor(() => expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['uploads/new.csv']));
    events.resolve({ events: [] });
    await compact;
    tasks.resolve([old]);
    await Promise.all([upload, send]);
    expect(useOmicsStore.getState().cloudFiles.map((file) => file.path)).toEqual(['uploads/new.csv']);
    expect(vi.mocked(fusionClient.streamMessage).mock.calls[0]?.[2]).toEqual(['uploads/new.csv']);
  });

  it('restores the unsent draft with its attachment after browsing history and switching tasks', async () => {
    const file = stored('old.csv');
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.getProjection)
      .mockResolvedValueOnce({ session: fresh, plan_approval: null })
      .mockResolvedValueOnce({ session: old, files: [file], plan_approval: null });
    useOmicsStore.setState({ composerHistory: ['Earlier prompt'], cloudFiles: [mapFileToArtifact(file)] });
    const { recallPreviousComposerHistory, switchSession } = useOmicsStore.getState();
    recallPreviousComposerHistory();
    expect(useOmicsStore.getState().composerDraft).toBe('Earlier prompt');
    await switchSession(fresh.id);
    await switchSession(old.id);
    expect(useOmicsStore.getState()).toMatchObject({
      composerDraft: 'Run QC',
      pendingMessageFiles: [file.path],
      composerHistoryCursor: null,
    });
  });

  it('isolates unsent text and attachments across tasks and restores them on return', async () => {
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    const attachment = stored('old.csv');
    vi.mocked(fusionClient.getProjection)
      .mockResolvedValueOnce({ session: fresh, plan_approval: null })
      .mockResolvedValueOnce({ session: old, files: [attachment], plan_approval: null })
      .mockResolvedValueOnce({ session: fresh, plan_approval: null });
    const { switchSession, setComposerDraft } = useOmicsStore.getState();
    const anchor = { id: attachment.id, path: attachment.path, name: attachment.name };
    useOmicsStore.setState({
      loadedSessionId: old.id,
      cloudFiles: [mapFileToArtifact(attachment), mapFileToArtifact(stored('removed.csv'))],
      pendingMessageFiles: [attachment.path, 'uploads/removed.csv'],
      artifactAnchors: [anchor],
    });
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
    await switchSession(fresh.id);
    expect(useOmicsStore.getState().loadedSessionId).toBe(fresh.id);
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: '', pendingMessageFiles: [], artifactAnchors: [] });
    setComposerDraft('Draft B');
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    await switchSession(old.id);
    expect(useOmicsStore.getState()).toMatchObject({
      composerDraft: 'Run QC',
      pendingMessageFiles: [attachment.path],
      artifactAnchors: [anchor],
    });
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/new-task');
    await switchSession(fresh.id);
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Draft B', pendingMessageFiles: [] });
  });

  it.each(['new session', 'project switch'])('restores the prior task after a %s', async (action) => {
    const task = { ...old, id: 'draft-origin' };
    const file = stored('old.csv');
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.getProjection).mockResolvedValue({ session: task, files: [file], plan_approval: null });
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/draft-origin');
    useOmicsStore.setState({
      activeSessionId: task.id,
      loadedSessionId: task.id,
      cloudFiles: [mapFileToArtifact(file)],
    });
    const { startNewSession, switchProject, switchSession } = useOmicsStore.getState();
    if (action === 'new session') startNewSession();
    else {
      await switchProject('project-b');
      await switchProject(project.id);
    }
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: '', pendingMessageFiles: [] });
    await switchSession(task.id);
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Run QC', pendingMessageFiles: [file.path] });
  });

  it('ignores late project and task loads and saves edits made before the winning switch', async () => {
    const tasks = deferred<(typeof old)[]>();
    const projection = deferred<{ session: typeof fresh; plan_approval: null }>();
    const winner = { ...fresh, id: 'winner' };
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.listProjectTasks).mockReturnValueOnce(tasks.promise);
    vi.mocked(fusionClient.getProjection)
      .mockReturnValueOnce(projection.promise)
      .mockResolvedValueOnce({ session: winner, plan_approval: null })
      .mockResolvedValueOnce({ session: old, plan_approval: null });
    const { switchSession, switchProject, setComposerDraft } = useOmicsStore.getState();
    const projectLoad = switchProject('project-b');
    const taskLoad = switchSession(fresh.id);
    const selected = switchSession(winner.id);
    setComposerDraft('late edit');
    await selected;
    setComposerDraft('winner draft');
    tasks.resolve([]);
    projection.resolve({ session: fresh, plan_approval: null });
    await Promise.all([projectLoad, taskLoad]);
    expect(useOmicsStore.getState()).toMatchObject({ activeSessionId: winner.id, composerDraft: 'winner draft' });
    await switchSession(old.id);
    expect(useOmicsStore.getState().composerDraft).toBe('late edit');
  });

  it.each(['return', 'reload', 'delete'])('does not send a stale upload path after %s', async (action) => {
    const file = stored('old.csv');
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    useOmicsStore.setState({ loadedSessionId: old.id, cloudFiles: [mapFileToArtifact(file)] });
    const { switchSession, submitMessage } = useOmicsStore.getState();
    if (action === 'return') {
      vi.mocked(fusionClient.getProjection).mockResolvedValueOnce({ session: fresh, plan_approval: null });
      await switchSession(fresh.id);
    }
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    vi.mocked(fusionClient.getProjection).mockResolvedValueOnce({
      session: old,
      files: action === 'delete' ? [] : [{ ...file, id: 'replacement' }],
      plan_approval: null,
    });
    await switchSession(old.id);
    await submitMessage('Run QC');
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Run QC', pendingMessageFiles: [] });
    const { toasts } = useUiStore.getState();
    expect(toasts[toasts.length - 1]?.message).toContain('old.csv');
    useOmicsStore.getState().setComposerDraft('New question');
    await submitMessage('New question');
    expect(vi.mocked(fusionClient.streamMessage).mock.calls[0]?.slice(0, 3)).toEqual([old.id, 'New question', []]);
  });

  it.each([
    'attachment',
    'reference',
  ])('checks the digest of an overwritten %s even when the id survives', async (kind) => {
    const file = { ...stored('old.csv'), sha256: 'a'.repeat(64) };
    const replacement = { ...file, sha256: 'b'.repeat(64) };
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.mocked(fusionClient.getProjection)
      .mockResolvedValueOnce({ session: fresh, plan_approval: null })
      .mockResolvedValueOnce({ session: old, files: [replacement], plan_approval: null });
    useOmicsStore.setState({
      loadedSessionId: old.id,
      cloudFiles: [mapFileToArtifact(file)],
      pendingMessageFiles: kind === 'attachment' ? [file.path] : [],
    });
    const { switchSession, submitMessage, addArtifactAnchor } = useOmicsStore.getState();
    const anchor = { id: file.id, name: file.name, path: file.path };
    if (kind === 'reference') addArtifactAnchor(anchor);
    await switchSession(fresh.id);
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    await switchSession(old.id);
    expect(useOmicsStore.getState().cloudFiles[0].sha256).toBe(replacement.sha256);
    await submitMessage('Run QC');
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().composerDraft).toBe('Run QC');
    addArtifactAnchor(anchor);
    await submitMessage('Run QC');
    expect(vi.mocked(fusionClient.streamMessage).mock.calls[0][2]).toEqual([file.path]);
  });

  it.each(['same account', 'compaction'])('rechecks uploads on projection refresh after %s', async (action) => {
    const file = { ...stored('old.csv'), sha256: 'a'.repeat(64) };
    const same = { ...stored('keep.csv'), sha256: 'c'.repeat(64) };
    const ui = useUiStore.getState();
    ui.hydrateUiPrefs('alice');
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.spyOn(fusionClient, 'listProjects').mockResolvedValue([project]);
    vi.spyOn(fusionClient, 'getCapabilities').mockRejectedValue(new Error('offline'));
    vi.mocked(fusionClient.getProjection).mockResolvedValue({
      session: old,
      files: [{ ...file, sha256: 'b'.repeat(64) }, same],
      plan_approval: null,
    });
    useOmicsStore.setState({
      loadedSessionId: old.id,
      cloudFiles: [file, same].map(mapFileToArtifact),
      pendingMessageFiles: [file.path, same.path],
    });
    if (action === 'same account') {
      window.dispatchEvent(new CustomEvent('biomni:auth-restored', { detail: { userId: 'alice' } }));
      await useOmicsStore.getState().hydrateFromApi();
    } else {
      vi.spyOn(fusionClient, 'compactSession').mockResolvedValue({
        compacted: true,
        summary: 'summary',
        compacted_message_count: 2,
        remaining_message_count: 1,
      });
      await useOmicsStore.getState().compactCurrentSession();
    }
    useUiStore.setState({ uiPrefsUserId: ui.uiPrefsUserId });
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Run QC', pendingMessageFiles: [same.path] });
  });

  it('does not restore a deleted upload when the pending send fails', async () => {
    const file = stored('old.csv');
    const response = deferred<void>();
    vi.mocked(fusionClient.streamMessage).mockImplementationOnce(async () => {
      await response.promise;
      throw new Error('offline');
    });
    vi.spyOn(fusionClient, 'deleteFile').mockResolvedValue(undefined);
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({ loadedSessionId: old.id, cloudFiles: [mapFileToArtifact(file)] });
    const { submitMessage, deleteCloudFile } = useOmicsStore.getState();
    const send = submitMessage('Run QC');
    expect(await deleteCloudFile(file.id)).toBe(true);
    response.resolve();
    await send;
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Run QC', pendingMessageFiles: [] });
    await submitMessage('Run QC');
    expect(fusionClient.streamMessage).toHaveBeenCalledOnce();
  });

  it('cancels queued send when an earlier attachment is removed during upload', async () => {
    const file = deferred<ReturnType<typeof stored>>();
    vi.spyOn(fusionClient, 'uploadFile').mockReturnValue(file.promise);
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({ loadedSessionId: old.id, cloudFiles: [mapFileToArtifact(stored('old.csv'))] });
    const { uploadCloudFiles, submitMessage, removePendingMessageFile } = useOmicsStore.getState();
    const upload = uploadCloudFiles([new File(['b'], 'b.csv')]);
    const send = submitMessage('Run QC');
    removePendingMessageFile('uploads/old.csv');
    file.resolve(stored('b.csv'));
    await Promise.all([upload, send]);
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({ composerDraft: 'Run QC', pendingMessageFiles: ['uploads/b.csv'] });
  });

  it('discards the previous account draft and late session load on reauthentication', async () => {
    const projection = deferred<{ session: typeof fresh; plan_approval: null }>();
    vi.spyOn(fusionClient, 'listEvents').mockResolvedValue({ events: [] });
    vi.spyOn(fusionClient, 'listProjects').mockRejectedValue(new Error('offline'));
    vi.spyOn(fusionClient, 'getCapabilities').mockRejectedValue(new Error('offline'));
    vi.mocked(fusionClient.getProjection).mockReturnValueOnce(projection.promise);
    const ui = useUiStore.getState();
    ui.hydrateUiPrefs('alice');
    useOmicsStore.setState({ composerHistory: ['alice input'] });
    const loading = useOmicsStore.getState().switchSession(fresh.id);
    window.dispatchEvent(new CustomEvent('biomni:auth-restored', { detail: { userId: 'bob' } }));
    ui.hydrateUiPrefs('bob');
    projection.resolve({ session: fresh, plan_approval: null });
    await loading;
    useUiStore.setState({ uiPrefsUserId: ui.uiPrefsUserId });
    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: '',
      composerDraft: '',
      composerHistory: [],
      pendingMessageFiles: [],
    });
  });

  it('keeps edits made while a send is waiting for an upload', async () => {
    const file = deferred<ReturnType<typeof stored>>();
    vi.spyOn(fusionClient, 'uploadFile').mockReturnValue(file.promise);
    const { uploadCloudFiles, submitMessage, setComposerDraft } = useOmicsStore.getState();
    const upload = uploadCloudFiles([new File(['a'], 'a.csv')]);
    const send = submitMessage('Run QC');
    setComposerDraft('Run QC only on controls');
    file.resolve(stored('a.csv'));
    await Promise.all([upload, send]);
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({
      composerDraft: 'Run QC only on controls',
      pendingMessageFiles: ['uploads/a.csv'],
    });
  });

  it('keeps a historical retry independent of edits and uploads for the next message', async () => {
    window.history.replaceState({}, '', '/app/projects/project-a/tasks/prior-task');
    useOmicsStore.setState({
      loadedSessionId: old.id,
      messages: [{ id: 'm', role: 'user', content: 'Original', runId: 'failed', canRetry: true }],
    });
    const file = deferred<ReturnType<typeof stored>>();
    vi.spyOn(fusionClient, 'uploadFile').mockReturnValue(file.promise);
    const { uploadCloudFiles, retryMessage, setComposerDraft } = useOmicsStore.getState();
    const upload = uploadCloudFiles([new File(['a'], 'a.csv')]);
    const retry = retryMessage('failed');
    setComposerDraft('Next prompt');
    file.resolve(stored('a.csv'));
    await Promise.all([upload, retry]);
    expect(fusionClient.streamMessage).toHaveBeenCalledExactlyOnceWith(
      old.id,
      'Original',
      { retryRunId: 'failed' },
      expect.any(Function),
    );
    expect(useOmicsStore.getState()).toMatchObject({
      composerDraft: 'Next prompt',
      pendingMessageFiles: ['uploads/old.csv', 'uploads/a.csv'],
    });
  });

  it('retains successful files and the draft on conflict, blocks queued send and reuses the session on retry', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(Response.json(stored('a.csv')))
      .mockResolvedValueOnce(new Response('File already exists', { status: 409 }))
      .mockResolvedValueOnce(Response.json(stored('b.csv')));
    vi.stubGlobal('fetch', fetchMock);
    const { uploadCloudFiles, submitMessage } = useOmicsStore.getState();
    const batch = uploadCloudFiles([new File(['a'], 'a.csv'), new File(['x'], 'a.csv')]);
    const send = submitMessage('Run QC');
    expect(await batch).toBe(false);
    await send;
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: fresh.id,
      isLoading: false,
      composerDraft: 'Run QC',
      pendingMessageFiles: ['uploads/a.csv'],
      errorMessage: expect.stringContaining('a.csv 已存在'),
    });
    expect(useUiStore.getState().toasts.slice(-1)[0]?.message).toContain('重命名');
    expect(await uploadCloudFiles([new File(['x'], 'b.csv')])).toBe(true);
    expect(fusionClient.createSession).toHaveBeenCalledOnce();
    expect(useOmicsStore.getState().pendingMessageFiles).toEqual(['uploads/a.csv', 'uploads/b.csv']);
    for (const [url, options] of fetchMock.mock.calls) {
      expect(url).toContain('/sessions/new-task/files/upload?');
      expect(new URL(url, window.location.origin).searchParams.get('overwrite')).toBe('false');
      expect(options.method).toBe('POST');
    }
  });

  it('keeps a delayed upload and queued send out of the newly selected project', async () => {
    const file = deferred<ReturnType<typeof stored>>();
    vi.spyOn(fusionClient, 'uploadFile').mockReturnValue(file.promise);
    const { uploadCloudFiles, submitMessage, switchProject } = useOmicsStore.getState();
    const upload = uploadCloudFiles([new File(['a'], 'a.csv')]);
    const send = submitMessage('Run QC');
    await vi.waitFor(() => expect(fusionClient.uploadFile).toHaveBeenCalledOnce());
    window.history.replaceState({}, '', '/app/projects/project-b');
    expect(await uploadCloudFiles([new File(['b'], 'b.csv')])).toBe(false);
    await switchProject('project-b');
    file.resolve(stored('a.csv'));
    await Promise.all([upload, send]);
    expect(fusionClient.streamMessage).not.toHaveBeenCalled();
    expect(useOmicsStore.getState()).toMatchObject({
      activeProjectId: 'project-b',
      activeSessionId: '',
      pendingMessageFiles: [],
      cloudFiles: [],
    });
  });
});
