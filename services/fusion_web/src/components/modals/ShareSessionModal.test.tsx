import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ShareSessionModal } from './ShareSessionModal';
import { fusionClient } from '../../api/fusionClient';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

describe('ShareSessionModal', () => {
  const originalExport = useOmicsStore.getState().exportDossier;

  beforeEach(() => {
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'sess-1',
      sessions: [{ id: 'sess-1', title: 'Spatial Analysis', project_id: 'proj-1' }],
      isExportingDossier: false,
      exportDossier: vi.fn().mockResolvedValue(true),
    });
    useUiStore.setState({
      shareSessionId: null,
      dialog: null,
      toasts: [],
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useOmicsStore.setState({ exportDossier: originalExport });
  });

  it('lists replays, creates a new /replay/:id/view link, and revokes via confirmation dialog', async () => {
    const user = userEvent.setup();
    const listSpy = vi
      .spyOn(fusionClient, 'listReplays')
      .mockResolvedValueOnce([
        {
          id: 'share-old',
          replay_id: 'r-old',
          session_id: 'sess-1',
          view_url: '/replay/share-old/view',
          created_at: '2026-12-20T10:00:00Z',
        },
      ])
      .mockResolvedValueOnce([
        {
          id: 'share-new',
          replay_id: 'r-new',
          session_id: 'sess-1',
          view_url: '/replay/share-new/view',
          created_at: '2026-12-21T12:00:00Z',
        },
        {
          id: 'share-old',
          replay_id: 'r-old',
          session_id: 'sess-1',
          view_url: '/replay/share-old/view',
          created_at: '2026-12-20T10:00:00Z',
        },
      ]);
    const createSpy = vi
      .spyOn(fusionClient, 'createReplay')
      .mockResolvedValue('/replay/share-new/view');
    const revokeSpy = vi.spyOn(fusionClient, 'revokeReplay').mockResolvedValue(undefined);

    useUiStore.setState({ shareSessionId: 'sess-1' });
    render(<ShareSessionModal />);

    expect(await screen.findByText('/replay/share-old/view')).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledWith('sess-1');

    await user.click(document.getElementById('create-replay-button')!);
    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith('sess-1');
    });
    expect(document.getElementById('replay-link')).toHaveAttribute(
      'href',
      expect.stringContaining('/replay/share-new/view'),
    );

    const revokeButtons = screen.getAllByRole('button', { name: '撤销' });
    await user.click(revokeButtons[0]);
    const confirmDialog = useUiStore.getState().dialog;
    expect(confirmDialog?.kind).toBe('confirm');
    confirmDialog?.onConfirm();

    await waitFor(() => {
      expect(revokeSpy).toHaveBeenCalledWith('share-new');
    });
    expect(screen.queryByText('/replay/share-new/view')).not.toBeInTheDocument();
  });

  it('closes on Escape and exports Research Dossier for active session', async () => {
    const user = userEvent.setup();
    vi.spyOn(fusionClient, 'listReplays').mockResolvedValue([]);
    const exportMock = vi.fn().mockResolvedValue(true);
    useOmicsStore.setState({ exportDossier: exportMock });
    useUiStore.setState({ shareSessionId: 'sess-1' });

    render(<ShareSessionModal />);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /导出 ZIP 卷宗|Export dossier ZIP/i }));
    await waitFor(() => expect(exportMock).toHaveBeenCalledOnce());

    await user.keyboard('{Escape}');
    expect(useUiStore.getState().shareSessionId).toBeNull();
  });
});
