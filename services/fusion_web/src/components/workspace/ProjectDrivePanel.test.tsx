import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiStatusError, fusionClient, type ApiProjectFile } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { GuidedStudyLaunchpad } from '../study/GuidedStudyLaunchpad';
import { ProjectDrivePanel } from './ProjectDrivePanel';

const counts: ApiProjectFile = {
  id: 'matrix',
  project_id: 'project',
  category: 'uploads',
  name: 'counts.csv',
  path: 'uploads/counts.csv',
  mime_type: 'text/csv',
  size_bytes: 2,
  sha256: 'abc',
  created_at: '2026-12-22T00:00:00Z',
  source_kind: 'upload',
  source_session_id: null,
  source_file_id: null,
};
const metadata = { ...counts, id: 'metadata', name: 'meta.csv', path: 'uploads/meta.csv' };
const conflict = new ApiStatusError('upload', new Response(null, { status: 409 }), 'File already exists');

function selectFiles(container: HTMLElement, ...names: string[]) {
  fireEvent.change(container.querySelector('input[type="file"]')!, {
    target: { files: names.map((name) => new File(['ab'], name)) },
  });
}

describe('project drive file ownership', () => {
  beforeEach(() => {
    useOmicsStore.setState({
      activeProjectId: 'project',
      activeSessionId: 'task',
      locale: 'en',
      cloudFiles: [],
      pendingMessageFiles: [],
    });
    useUiStore.setState({ toasts: [] });
    vi.spyOn(fusionClient, 'listProjectFiles').mockResolvedValue([counts]);
  });

  afterEach(() => vi.restoreAllMocks());

  it('explains upload and task import conflicts without replacing either file', async () => {
    const upload = vi.spyOn(fusionClient, 'uploadProjectFile').mockRejectedValue(conflict);
    const attach = vi.spyOn(fusionClient, 'importProjectFileToSession').mockRejectedValue(conflict);
    const { container } = render(<ProjectDrivePanel projectId="project" activeSessionId="task" />);
    await screen.findByText('counts.csv');
    selectFiles(container, 'counts.csv');
    await waitFor(() => expect(useUiStore.getState().toasts).toHaveLength(1));
    fireEvent.click(screen.getByRole('button', { name: /task/i }));
    await waitFor(() => expect(useUiStore.getState().toasts).toHaveLength(2));
    expect(upload).toHaveBeenCalledExactlyOnceWith('project', expect.any(File), 'uploads', false);
    expect(attach).toHaveBeenCalledExactlyOnceWith('task', 'matrix', false);
    expect(useUiStore.getState().toasts.map((toast) => toast.message)).toEqual([
      expect.stringContaining('“counts.csv” already exists in the project drive'),
      expect.stringContaining('“counts.csv” already exists in the task inputs'),
    ]);
    expect(useOmicsStore.getState().cloudFiles).toEqual([]);
  });

  it('discards an import response after selecting another task', async () => {
    vi.spyOn(fusionClient, 'importProjectFileToSession').mockResolvedValue(counts);
    render(<ProjectDrivePanel projectId="project" activeSessionId="task" />);
    await screen.findByText('counts.csv');
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /task/i }));
      useOmicsStore.setState({ activeSessionId: 'other' });
    });
    expect(fusionClient.importProjectFileToSession).toHaveBeenCalledOnce();
    expect(useOmicsStore.getState().cloudFiles).toEqual([]);
    expect(useUiStore.getState().toasts).toEqual([]);
  });

  it('refreshes the launchpad and project assets after partial success and identifies the failed file', async () => {
    vi.mocked(fusionClient.listProjectFiles).mockResolvedValueOnce([]).mockResolvedValue([counts, metadata]);
    const upload = vi
      .spyOn(fusionClient, 'uploadProjectFile')
      .mockResolvedValueOnce(counts)
      .mockRejectedValue(conflict);
    const changed = vi.fn();
    const { container } = render(
      <GuidedStudyLaunchpad projectId="project" onLaunched={vi.fn()} onAssetsChanged={changed} />,
    );
    selectFiles(container, 'counts.csv', 'meta.csv', 'unused.csv');
    expect(await screen.findByTestId('launchpad-matrix-select')).toHaveTextContent('counts.csv');
    expect(screen.getByTestId('launchpad-metadata-select')).toHaveValue('');
    expect(
      upload.mock.calls.map(([project, file, category, overwrite]) => [project, file.name, category, overwrite]),
    ).toEqual([
      ['project', 'counts.csv', 'uploads', false],
      ['project', 'meta.csv', 'uploads', false],
    ]);
    expect(changed).toHaveBeenCalledOnce();
    expect(useUiStore.getState().toasts).toMatchObject([
      { variant: 'error', message: expect.stringContaining('Uploaded 1 of 3 files. “meta.csv” already exists') },
    ]);
  });

  it('keeps partial imports in their own task and stops before saving or submitting a contract', async () => {
    vi.mocked(fusionClient.listProjectFiles).mockResolvedValue([counts, metadata]);
    vi.spyOn(fusionClient, 'runStudyPreflight').mockResolvedValue({
      ready_to_launch: true,
      has_hard_fail: false,
      warning_count: 0,
      feature_count: 2,
      sample_count: 6,
      matched_samples: 6,
      metadata_columns: ['condition'],
      column_levels: { condition: { A: 3, B: 3 } },
      suggested_condition_col: 'condition',
      groups: { A: 3, B: 3 },
      checks: [],
      contract_preview: {},
    });
    vi.spyOn(fusionClient, 'createSession').mockResolvedValue({ id: 'partial', project_id: 'project' });
    const attach = vi
      .spyOn(fusionClient, 'importProjectFileToSession')
      .mockResolvedValueOnce(counts)
      .mockRejectedValueOnce(conflict);
    const save = vi.spyOn(fusionClient, 'saveSessionContract').mockResolvedValue({});
    const launched = vi.fn();
    render(<GuidedStudyLaunchpad projectId="project" onLaunched={launched} />);
    const launch = await screen.findByTestId('launchpad-launch-btn');
    await waitFor(() => expect(launch).toBeEnabled());
    fireEvent.click(launch);
    await waitFor(() =>
      expect(useUiStore.getState().toasts).toMatchObject([
        { variant: 'error', message: expect.stringContaining('“meta.csv” already exists in the task inputs') },
      ]),
    );
    expect(attach.mock.calls).toEqual([
      ['partial', 'matrix', false],
      ['partial', 'metadata', false],
    ]);
    expect(save).not.toHaveBeenCalled();
    expect(launched).not.toHaveBeenCalled();
    expect(useOmicsStore.getState().sessions[0].id).toBe('partial');
    expect(useOmicsStore.getState()).toMatchObject({
      activeSessionId: 'task',
      cloudFiles: [],
      pendingMessageFiles: [],
    });
  });

  it('stops an old batch after changing projects and leaves the new drive alone', async () => {
    const upload = vi.spyOn(fusionClient, 'uploadProjectFile').mockResolvedValue(counts);
    const changed = vi.fn();
    const { container } = render(
      <GuidedStudyLaunchpad projectId="project" onLaunched={vi.fn()} onAssetsChanged={changed} />,
    );
    await act(async () => {
      selectFiles(container, 'counts.csv', 'meta.csv');
      useOmicsStore.setState({ activeProjectId: 'other' });
    });
    expect(upload).toHaveBeenCalledOnce();
    expect(changed).not.toHaveBeenCalled();
    expect(fusionClient.listProjectFiles).toHaveBeenCalledOnce();
    expect(useUiStore.getState().toasts).toEqual([]);
  });
});
