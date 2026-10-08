import { beforeEach, describe, expect, it, vi } from 'vitest';

const client = vi.hoisted(() => ({
  abortActiveStream: vi.fn(),
  cancelRun: vi.fn(),
  createProject: vi.fn(),
  getCapabilities: vi.fn(),
  getProjection: vi.fn(),
  listEvents: vi.fn(),
  listProjectTasks: vi.fn(),
  listProjects: vi.fn(),
  listSessions: vi.fn(),
  uploadFile: vi.fn(),
}));

vi.mock('../api/fusionClient', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/fusionClient')>();
  return { ...actual, fusionClient: client };
});

import { useBiomniStore } from './useBiomniStore';

describe('project context transitions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    client.abortActiveStream.mockReturnValue(undefined);
    client.cancelRun.mockResolvedValue(undefined);
    client.getCapabilities.mockResolvedValue(null);
    client.listEvents.mockResolvedValue({ events: [] });
    client.listProjectTasks.mockResolvedValue([]);
    client.listSessions.mockResolvedValue([]);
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
});
