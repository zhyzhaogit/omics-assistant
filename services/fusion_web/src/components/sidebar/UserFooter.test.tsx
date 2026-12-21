import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { UserFooter } from './UserFooter';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';

const authState = vi.hoisted(() => ({
  authMode: 'local' as 'local' | 'disabled',
  user: {
    id: 'user-1',
    username: 'lin',
    display_name: 'Dr. Lin',
    email: 'lin@omics.local',
  },
  logout: vi.fn(),
}));

vi.mock('../auth/AuthProvider', () => ({
  useAuth: () => authState,
}));

describe('UserFooter', () => {
  const hydrateFromApi = vi.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    vi.clearAllMocks();
    authState.authMode = 'local';
    authState.user = {
      id: 'user-1',
      username: 'lin',
      display_name: 'Dr. Lin',
      email: 'lin@omics.local',
    };
    hydrateFromApi.mockResolvedValue(undefined);
    useUiStore.setState({ dialog: null });
    useOmicsStore.setState({
      locale: 'zh',
      hydrateFromApi,
      projects: [{ id: 'proj-1', title: 'RNA-seq Study' }],
      activeProjectId: 'proj-1',
      sessions: [],
      capabilities: null,
    });
  });

  it('renders user avatar initial, display name, and toggles the account menu', () => {
    render(<UserFooter />);

    expect(screen.getByText('D')).toBeInTheDocument();
    expect(screen.getByText('Dr. Lin')).toBeInTheDocument();

    const trigger = screen.getByRole('button', { name: '账户' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('menu', { name: '账户' })).toBeInTheDocument();

    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('opens UserAccountModal on the selected tab and closes it with Escape', () => {
    render(<UserFooter />);

    fireEvent.click(screen.getByRole('button', { name: '账户' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '设置' }));

    expect(screen.getByRole('dialog', { name: '设置' })).toBeInTheDocument();
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('refreshes connection via hydrateFromApi from the menu', async () => {
    render(<UserFooter />);

    fireEvent.click(screen.getByRole('button', { name: '账户' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '刷新连接' }));

    await waitFor(() => expect(hydrateFromApi).toHaveBeenCalledOnce());
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
  });

  it('opens a confirm dialog for logout when auth is enabled and hides logout when disabled', () => {
    const { rerender } = render(<UserFooter />);

    fireEvent.click(screen.getByRole('button', { name: '账户' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '退出登录' }));

    const dialog = useUiStore.getState().dialog;
    expect(dialog?.kind).toBe('confirm');
    dialog?.onConfirm();
    expect(authState.logout).toHaveBeenCalledOnce();

    authState.authMode = 'disabled';
    rerender(<UserFooter />);
    fireEvent.click(screen.getByRole('button', { name: '账户' }));
    expect(screen.queryByRole('menuitem', { name: '退出登录' })).not.toBeInTheDocument();
  });
});
