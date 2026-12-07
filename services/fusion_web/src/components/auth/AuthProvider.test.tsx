import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const authMocks = vi.hoisted(() => ({
  getAuthConfig: vi.fn(),
  getAuthSession: vi.fn(),
  registerUser: vi.fn(),
}));

vi.mock('../../auth/authClient', async () => {
  const actual = await vi.importActual<typeof import('../../auth/authClient')>('../../auth/authClient');
  return {
    ...actual,
    getAuthConfig: authMocks.getAuthConfig,
    getAuthSession: authMocks.getAuthSession,
    registerUser: authMocks.registerUser,
  };
});

import { AuthGate, AuthProvider } from './AuthProvider';

describe('AuthGate URL synchronization', () => {
  afterEach(() => {
    vi.clearAllMocks();
    window.history.replaceState({}, '', '/');
  });

  it('syncs /login URL back to the next target when already authenticated', async () => {
    window.history.replaceState({}, '', '/login?next=%2Fapp');
    authMocks.getAuthConfig.mockResolvedValue({ mode: 'local', registration_enabled: true });
    authMocks.getAuthSession.mockResolvedValue({
      authenticated: true,
      mode: 'local',
      user: { id: 'u1', username: 'researcher', display_name: 'Researcher' },
    });

    render(
      <AuthProvider>
        <AuthGate>
          <div data-testid="dashboard-ready">ok</div>
        </AuthGate>
      </AuthProvider>,
    );

    await waitFor(() => {
      expect(window.location.pathname).toBe('/app');
    });
  });

  it('shows a clear client-side validation error when registering with an empty username', async () => {
    authMocks.getAuthConfig.mockResolvedValue({ mode: 'local', registration_enabled: true });
    authMocks.getAuthSession.mockResolvedValue({ authenticated: false, mode: 'local', user: null });

    render(
      <AuthProvider>
        <AuthGate>
          <div>dashboard</div>
        </AuthGate>
      </AuthProvider>,
    );

    const toggle = await screen.findByRole('button', { name: '没有账号？去注册' });
    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole('button', { name: '注册' }));

    expect(await screen.findByText('请输入用户名或邮箱')).toBeInTheDocument();
    expect(authMocks.registerUser).not.toHaveBeenCalled();
  });
});
