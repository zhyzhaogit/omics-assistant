import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { useOmicsStore } from './store/useOmicsStore';
import { useUiStore } from './store/uiStore';
import { localStorageKeyForUser } from './auth/browserState';

class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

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

beforeAll(() => {
  vi.stubGlobal('ResizeObserver', MockResizeObserver);
  if (!Element.prototype.scrollTo) {
    Element.prototype.scrollTo = vi.fn();
  }
});

afterAll(() => {
  vi.unstubAllGlobals();
});

vi.mock('./components/auth/AuthProvider', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  AuthGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useAuth: () => ({
    user: { id: 'user-1', username: 'researcher', display_name: 'Researcher' },
    authMode: 'disabled',
    logout: vi.fn(),
  }),
}));

describe('App Step 1 routing and global orchestration', () => {
  const originalHydrate = useOmicsStore.getState().hydrateFromApi;
  const originalLoadTemplates = useOmicsStore.getState().loadTemplates;
  const originalInnerWidth = window.innerWidth;
  let hydrateMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    localStorage.clear();
    document.documentElement.className = '';
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: 1440,
    });
    hydrateMock = vi.fn().mockResolvedValue(undefined);
    useUiStore.setState({
      uiPrefsUserId: null,
      themeMode: 'paper',
      colorScheme: 'light',
      sidebarCollapsed: false,
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      isFocusMode: false,
      layoutConfig: { todo: true, results: true, notes: true, compute: true },
      dockedTabs: [],
      activeDockedTabId: null,
      searchOpen: false,
      createProjectOpen: false,
      projectSettingsId: null,
      shareSessionId: null,
      packagesModalOpen: false,
      allCapabilitiesOpen: false,
      isMobileNavOpen: false,
      isMobileWorkspaceOpen: false,
      toasts: [],
      dialog: null,
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeProjectId: 'proj-alpha',
      activeSessionId: 'session-1',
      loadedSessionId: 'session-1',
      isLoading: false,
      isStreaming: false,
      hydrateFromApi: hydrateMock as unknown as () => Promise<void>,
      loadTemplates: vi.fn().mockResolvedValue(undefined),
      artifactPreview: { kind: 'empty' },
      messages: [],
      traces: [],
      runs: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      sessions: [{ id: 'session-1', title: 'RNA-seq Demo', project_id: 'proj-alpha' }],
      projects: [{ id: 'proj-alpha', title: 'Alpha Project', description: '' }],
      templates: [],
      capabilities: null,
      errorMessage: null,
    });
  });

  afterEach(() => {
    window.history.replaceState({}, '', '/');
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: originalInnerWidth,
    });
    useOmicsStore.setState({
      hydrateFromApi: originalHydrate,
      loadTemplates: originalLoadTemplates,
    });
  });

  it('redirects /login and /app to the active project home without basename breakage', async () => {
    window.history.replaceState({}, '', '/login');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/app/projects/proj-alpha');
    });
    expect(await screen.findByTestId('onboarding-rna-seq-mini-card', {}, { timeout: 5000 })).toBeInTheDocument();
    expect(hydrateMock).toHaveBeenCalledOnce();
  });

  it('hydrates per-user uiPrefs and applies persisted theme classes to <html>', async () => {
    localStorage.setItem(
      localStorageKeyForUser('uiPrefs', 'user-1'),
      JSON.stringify({
        themeMode: 'slate',
        colorScheme: 'dark',
        sidebarCollapsed: true,
        layoutConfig: { todo: true, results: false, compute: true },
        rightInspectorWidth: 320,
      }),
    );

    window.history.replaceState({}, '', '/app/projects/proj-alpha');
    render(<App />);

    await waitFor(() => {
      expect(document.documentElement.classList.contains('theme-slate')).toBe(true);
      expect(document.documentElement.classList.contains('dark')).toBe(true);
    });
    expect(useUiStore.getState().rightInspectorWidth).toBe(320);
    expect(useUiStore.getState().layoutConfig.results).toBe(false);
  });

  it('discards a previous account’s pending skill prompt and explains the reset', async () => {
    useUiStore.setState({ uiPrefsUserId: 'other', composerPrefill: 'private prompt' });
    useUiStore.getState().addSelectedSkill('custom:table', 'private-row');
    useOmicsStore.setState({ composerDraft: 'private prompt', composerPrefill: { text: 'private prompt', nonce: 1 } });
    window.history.replaceState({}, '', '/app/skills');
    render(<App />);
    await waitFor(() => expect(useUiStore.getState().uiPrefsUserId).toBe('user-1'));
    expect(useUiStore.getState().selectedSkills).toEqual([]);
    expect(useUiStore.getState().composerPrefill).toBe('');
    expect(useOmicsStore.getState().composerDraft).toBe('');
    expect(useOmicsStore.getState().composerPrefill).toBeNull();
    expect(useUiStore.getState().toasts[0].message).toContain('已切换账号');
  });

  it('renders /app/projects/:id/tasks, /tasks/:taskId, /app/skills, and /app/settings cleanly', async () => {
    window.history.replaceState({}, '', '/app/projects/proj-alpha/tasks/session-1');
    const { unmount } = render(<App />);
    await act(() => vi.dynamicImportSettled());
    expect(screen.getByRole('button', { name: '发送' })).toBeInTheDocument();
    expect(document.getElementById('center-pane')).not.toBeNull();
    expect(document.getElementById('right-pane')).not.toBeNull();
    unmount();

    window.history.replaceState({}, '', '/app/projects/proj-alpha/tasks');
    const allTasksView = render(<App />);
    await waitFor(
      () => {
        expect(screen.getAllByText('RNA-seq Demo').length).toBeGreaterThanOrEqual(2);
      },
      { timeout: 5000 },
    );
    allTasksView.unmount();

    window.history.replaceState({}, '', '/app/skills');
    const skillsView = render(<App />);
    expect(await screen.findByRole('heading', { level: 1 }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.getElementById('session-list')).toBeNull();
    skillsView.unmount();

    window.history.replaceState({}, '', '/app/settings');
    const settingsView = render(<App />);
    expect(await screen.findByRole('heading', { level: 1 }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.getElementById('session-list')).toBeNull();
    settingsView.unmount();
  }, 15000);

  it('toggles focus mode with Cmd/Ctrl+. and toggles SearchCommandModal once with Cmd/Ctrl+K', async () => {
    window.history.replaceState({}, '', '/app/projects/proj-alpha');
    render(<App />);
    expect(await screen.findByTestId('onboarding-rna-seq-mini-card', {}, { timeout: 5000 })).toBeInTheDocument();

    expect(document.getElementById('session-list')).not.toBeNull();

    fireEvent.keyDown(window, { key: '.', metaKey: true });
    expect(useUiStore.getState().isFocusMode).toBe(true);
    expect(document.getElementById('session-list')).toBeNull();

    fireEvent.keyDown(window, { key: '.', ctrlKey: true });
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(document.getElementById('session-list')).not.toBeNull();

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(useUiStore.getState().searchOpen).toBe(true);
    expect(await screen.findByRole('dialog', {}, { timeout: 5000 })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    expect(useUiStore.getState().searchOpen).toBe(false);
  });

  it('mounts ToastHost, ProjectModals, and AllCapabilitiesModal inside the router', async () => {
    window.history.replaceState({}, '', '/app/projects/proj-alpha');
    render(<App />);
    expect(await screen.findByTestId('onboarding-rna-seq-mini-card', {}, { timeout: 5000 })).toBeInTheDocument();

    act(() => {
      useUiStore.getState().pushToast('Saved workspace', 'success');
      useUiStore.getState().setCreateProjectOpen(true);
    });
    expect(screen.getByTestId('toast-container')).toHaveTextContent('Saved workspace');
    expect(await screen.findByRole('dialog', {}, { timeout: 5000 })).toBeInTheDocument();

    act(() => {
      useUiStore.getState().setCreateProjectOpen(false);
      useUiStore.getState().setAllCapabilitiesOpen(true);
    });
    expect(await screen.findByRole('dialog', {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
