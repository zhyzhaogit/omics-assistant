import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fusionClient } from '../api/fusionClient';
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
    await Promise.all([first, second, send]);
    expect(fusionClient.createSession).toHaveBeenCalledExactlyOnceWith(project.id);
    expect(upload.mock.calls.map(([id]) => id)).toEqual([fresh.id, fresh.id]);
    expect(vi.mocked(fusionClient.streamMessage).mock.calls[0].slice(0, 3)).toEqual([
      fresh.id,
      'Run QC',
      ['uploads/a.csv', 'uploads/b.csv'],
    ]);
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
