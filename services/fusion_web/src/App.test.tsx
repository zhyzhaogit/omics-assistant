import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { useOmicsStore } from './store/useOmicsStore';
import { useUiStore } from './store/uiStore';

class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeAll(() => {
  vi.stubGlobal('ResizeObserver', MockResizeObserver);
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

describe('App Phase 1 layout orchestration', () => {
  const originalHydrate = useOmicsStore.getState().hydrateFromApi;
  const originalInnerWidth = window.innerWidth;

  beforeEach(() => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: 1440,
    });
    useUiStore.setState({
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      isFocusMode: false,
      rightTab: 'files',
      isMobileNavOpen: false,
      isMobileWorkspaceOpen: false,
      toasts: [],
      dialog: null,
    });
    useOmicsStore.setState({
      locale: 'zh',
      activeSessionId: 'session-1',
      hydrateFromApi: vi.fn().mockResolvedValue(undefined),
      artifactPreview: { kind: 'empty' },
      messages: [],
      traces: [],
      planSteps: [],
      artifacts: [],
      cloudFiles: [],
      sessions: [],
      projects: [],
    });
  });

  afterEach(() => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: originalInnerWidth,
    });
    useOmicsStore.setState({ hydrateFromApi: originalHydrate });
  });

  it('toggles Focus Mode with Cmd/Ctrl+.', () => {
    render(<App />);
    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'three-col');

    fireEvent.keyDown(window, { key: '.', metaKey: true });
    expect(useUiStore.getState().isFocusMode).toBe(true);
    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'focus');

    fireEvent.keyDown(window, { key: '.', ctrlKey: true });
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'three-col');
  });

  it('auto-collapses Left Nav into Golden 2-col split on preview open and restores on close', () => {
    render(<App />);
    expect(useUiStore.getState().leftSidebarCollapsed).toBe(false);
    expect(document.getElementById('preview-pane')).toBeNull();

    act(() => {
      useOmicsStore.setState({
        artifactPreview: {
          kind: 'text',
          artifactId: 'artifact-1',
          name: 'report.txt',
          content: 'Summary content',
        },
      });
    });

    expect(useUiStore.getState().leftSidebarCollapsed).toBe(true);
    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'golden-split');
    expect(document.getElementById('preview-pane')).toBeNull();
    expect(screen.getByText('Summary content')).toBeInTheDocument();

    act(() => {
      useOmicsStore.setState({ artifactPreview: { kind: 'empty' } });
    });

    expect(useUiStore.getState().leftSidebarCollapsed).toBe(false);
    expect(screen.getByTestId('app-shell')).toHaveAttribute('data-layout-mode', 'three-col');
  });
});
