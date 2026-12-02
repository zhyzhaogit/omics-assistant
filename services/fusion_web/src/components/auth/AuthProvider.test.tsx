import { render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const authMocks = vi.hoisted(() => ({
  getAuthConfig: vi.fn(),
  getAuthSession: vi.fn(),
}));

vi.mock('../../auth/authClient', async () => {
  const actual = await vi.importActual<typeof import('../../auth/authClient')>('../../auth/authClient');
  return {
    ...actual,
    getAuthConfig: authMocks.getAuthConfig,
    getAuthSession: authMocks.getAuthSession,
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
});
