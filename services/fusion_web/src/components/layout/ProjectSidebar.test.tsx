import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ProjectSidebar } from './ProjectSidebar';
import { fusionClient } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

describe('ProjectSidebar', () => {
  const originalStartNew = useOmicsStore.getState().startNewSession;
  const originalRename = useOmicsStore.getState().renameSession;
  const originalDelete = useOmicsStore.getState().deleteSession;

  beforeEach(() => {
    useUiStore.setState({
      sidebarCollapsed: false,
      leftSidebarCollapsed: false,
      searchOpen: false,
      createProjectOpen: false,
      projectSettingsId: null,
      dockedTabs: [],
      activeDockedTabId: null,
      dialog: null,
      toasts: [],
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'proj-1',
      activeSessionId: 'sess-1',
      projects: [
        { id: 'proj-1', title: 'Cancer Spatial', description: '' },
        { id: 'proj-2', title: 'Proteomics', description: '' },
      ],
      sessions: [
        { id: 'sess-1', title: 'LUAD Survival', project_id: 'proj-1', latest_run_status: 'completed' },
        { id: 'sess-2', title: 'Running DEG', project_id: 'proj-1', latest_run_status: 'running' },
      ],
      cloudFiles: [
        {
          id: 'file-1',
          filename: 'matrix.csv',
          path: 'uploads/matrix.csv',
          size: '2 KB',
          type: 'data',
          generatedAt: '10:00',
        },
      ],
      artifacts: [],
      startNewSession: vi.fn(),
      renameSession: vi.fn().mockResolvedValue(undefined),
      deleteSession: vi.fn().mockResolvedValue(undefined),
    });
  });

  afterEach(() => {
    useOmicsStore.setState({
      startNewSession: originalStartNew,
      renameSession: originalRename,
      deleteSession: originalDelete,
    });
  });

  it.each([
    'rejected',
    'switched',
    'deleted',
  ])('leaves the current task only after its own deletion: %s', async (outcome) => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    const deletion = vi.spyOn(fusionClient, 'deleteSession').mockImplementation(async () => {
      if (outcome === 'rejected') throw new Error('Task still running');
      if (outcome === 'switched') useOmicsStore.setState({ activeSessionId: 'sess-2' });
    });
    useOmicsStore.setState({ deleteSession: originalDelete, startNewSession: originalStartNew });
    try {
      render(
        <MemoryRouter initialEntries={['/app/projects/proj-1/tasks/sess-1']}>
          <ProjectSidebar onNavigate={onNavigate} />
        </MemoryRouter>,
      );
      await user.click(screen.getAllByRole('button', { name: '任务操作菜单' })[0]);
      await user.click(screen.getByRole('button', { name: '删除 LUAD Survival' }));
      await act(async () => useUiStore.getState().dialog!.onConfirm());
      expect(deletion).toHaveBeenCalledWith('sess-1');
      expect(onNavigate).toHaveBeenCalledTimes(outcome === 'deleted' ? 1 : 0);
    } finally {
      deletion.mockRestore();
    }
  });

  it('keeps the previous drive inaccessible until the routed task is loaded', () => {
    useOmicsStore.setState({ loadedSessionId: 'sess-1' });
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-1/tasks/sess-2']}>
        <ProjectSidebar />
      </MemoryRouter>,
    );
    expect(document.getElementById('file-upload-input')).toBeDisabled();
    expect(screen.queryByText('matrix.csv')).toBeNull();
  });

  it('lists project tasks with status dots, switches projects, and opens Drive files in DockedFileViewer', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-1']}>
        <ProjectSidebar />
      </MemoryRouter>,
    );

    expect(document.getElementById('session-list')).toHaveTextContent('LUAD Survival');
    expect(document.getElementById('session-list')).toHaveTextContent('Running DEG');
    expect(screen.getAllByTestId('session-status-dot')).toHaveLength(1);
    expect(screen.getByTestId('session-status-dot')).toHaveAttribute('data-status', 'running');
    expect(document.getElementById('file-upload-input')).not.toBeNull();

    // Clicking an uploaded Drive file opens a docked tab
    await user.click(screen.getByText('matrix.csv'));
    expect(useUiStore.getState().dockedTabs).toEqual([
      expect.objectContaining({ id: 'file:file-1', kind: 'file', title: 'matrix.csv' }),
    ]);

    // Project switcher opens and shows Create project trigger
    await user.click(screen.getByTestId('workspace-switcher-trigger'));
    expect(screen.getByTestId('workspace-switcher-menu')).toHaveTextContent('Proteomics');
    await user.click(screen.getByRole('button', { name: /新建项目|New project/i }));
    expect(useUiStore.getState().createProjectOpen).toBe(true);
  });

  it('labels only results from distinct runs and opens the selected snapshot with its original name', async () => {
    const user = userEvent.setup();
    const artifacts = ['run-11111111', 'run-22222222'].map((runId) => ({
      ...useOmicsStore.getState().cloudFiles[0],
      id: `artifact-${runId}`,
      path: `.artifacts/${runId}/${'a'.repeat(64)}/matrix.csv`,
    }));
    useOmicsStore.setState({ artifacts });
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-1']}>
        <ProjectSidebar />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: '预览 matrix.csv' })).not.toHaveTextContent('#');
    await user.click(screen.getByRole('button', { name: /分析产物/ }));
    expect(screen.getByRole('button', { name: '预览 matrix.csv #11111111' })).toHaveTextContent('#11111111');
    const second = screen.getByRole('button', { name: '预览 matrix.csv #22222222' });
    expect(second).toHaveAttribute('title', 'matrix.csv #22222222');
    second.focus();
    await user.keyboard('{Enter}');
    expect(useUiStore.getState().dockedTabs).toEqual([
      expect.objectContaining({ artifactId: artifacts[1].id, title: 'matrix.csv', path: artifacts[1].path }),
    ]);
  });

  it('renders compact collapsed rail when sidebarCollapsed is true and expands on click', async () => {
    useUiStore.setState({ sidebarCollapsed: true });
    render(
      <MemoryRouter initialEntries={['/app/projects/proj-1']}>
        <ProjectSidebar />
      </MemoryRouter>,
    );

    expect(document.getElementById('session-list')).toBeNull();
    const expandBtn = screen.getByRole('button', { name: /展开|Expand/i });
    await userEvent.setup().click(expandBtn);
    expect(useUiStore.getState().sidebarCollapsed).toBe(false);
  });
});
