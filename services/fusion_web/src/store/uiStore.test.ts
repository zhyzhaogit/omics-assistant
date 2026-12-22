import { beforeEach, describe, expect, it } from 'vitest';
import { clampInspectorWidth, useUiStore } from './uiStore';
import { localStorageKeyForUser } from '../auth/browserState';

const storageValues = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: {
    get length() { return storageValues.size; },
    clear: () => storageValues.clear(),
    getItem: (key: string) => storageValues.get(key) ?? null,
    key: (index: number) => [...storageValues.keys()][index] ?? null,
    removeItem: (key: string) => storageValues.delete(key),
    setItem: (key: string, value: string) => storageValues.set(key, String(value)),
  } satisfies Storage,
});

describe('useUiStore Step 1 preferences, tabs, and layout contracts', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.className = '';
    useUiStore.setState({
      uiPrefsUserId: null,
      themeMode: 'classic',
      colorScheme: 'light',
      sidebarCollapsed: false,
      leftSidebarCollapsed: false,
      rightSidebarCollapsed: false,
      layoutConfig: { todo: true, results: true, notes: true, compute: true },
      rightInspectorWidth: 280,
      isFocusMode: false,
      rightTab: 'files',
      isScientificReportOpen: false,
      scientificReportRunId: undefined,
      dockedTabs: [],
      activeDockedTabId: null,
      searchOpen: false,
      createProjectOpen: false,
      projectSettingsId: null,
      shareSessionId: null,
      packagesModalOpen: false,
      allCapabilitiesOpen: false,
      composerPrefill: '',
      isMobileNavOpen: false,
      isMobileWorkspaceOpen: false,
      sessionSearchQuery: '',
      toasts: [],
      dialog: null,
    });
  });

  it('exposes defaults and toggles focus mode / mobile overlays', () => {
    const state = useUiStore.getState();
    expect(state.themeMode).toBe('classic');
    expect(state.colorScheme).toBe('light');
    expect(state.isFocusMode).toBe(false);
    expect(state.rightInspectorWidth).toBe(280);

    useUiStore.setState({ isMobileNavOpen: true, isMobileWorkspaceOpen: true });
    useUiStore.getState().toggleFocusMode();
    expect(useUiStore.getState().isFocusMode).toBe(true);
    expect(useUiStore.getState().isMobileNavOpen).toBe(false);
    expect(useUiStore.getState().isMobileWorkspaceOpen).toBe(false);

    useUiStore.getState().setFocusMode(false);
    expect(useUiStore.getState().isFocusMode).toBe(false);
  });

  it('exits focus mode when explicitly toggling left or right sidebar', () => {
    useUiStore.setState({ isFocusMode: true, leftSidebarCollapsed: true });
    useUiStore.getState().toggleLeftSidebar();
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(useUiStore.getState().leftSidebarCollapsed).toBe(false);
    expect(useUiStore.getState().sidebarCollapsed).toBe(false);

    useUiStore.setState({ isFocusMode: true, rightSidebarCollapsed: true });
    useUiStore.getState().toggleRightSidebar();
    expect(useUiStore.getState().isFocusMode).toBe(false);
    expect(useUiStore.getState().rightSidebarCollapsed).toBe(false);
  });

  it('persists and hydrates uiPrefs per user and updates <html> theme classes', () => {
    useUiStore.getState().hydrateUiPrefs('alice');
    useUiStore.getState().setThemeMode('modern');
    useUiStore.getState().setColorScheme('dark');
    useUiStore.getState().setSidebarCollapsed(true);
    useUiStore.getState().toggleLayoutPanel('compute');
    useUiStore.getState().setRightInspectorWidth(999);

    expect(document.documentElement.classList.contains('theme-modern')).toBe(true);
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    expect(useUiStore.getState().rightInspectorWidth).toBe(520);
    expect(clampInspectorWidth(100)).toBe(255);
    expect(clampInspectorWidth(Number.NaN)).toBe(280);

    const saved = JSON.parse(localStorage.getItem(localStorageKeyForUser('uiPrefs', 'alice')) ?? '{}');
    expect(saved.themeMode).toBe('modern');
    expect(saved.colorScheme).toBe('dark');
    expect(saved.layoutConfig.compute).toBe(false);

    // Switching to another user isolates preferences cleanly
    useUiStore.getState().hydrateUiPrefs('bob');
    expect(useUiStore.getState().themeMode).toBe('classic');
    expect(useUiStore.getState().colorScheme).toBe('light');
    expect(useUiStore.getState().sidebarCollapsed).toBe(false);
    expect(document.documentElement.classList.contains('theme-classic')).toBe(true);
    expect(document.documentElement.classList.contains('light')).toBe(true);
  });

  it('manages multi-tab dockedTabs and delegates report open/close cleanly', () => {
    const store = useUiStore.getState();
    store.openDockedTab({
      id: 'artifact:a1',
      kind: 'artifact',
      artifactId: 'a1',
      title: 'de.csv',
      path: 'results/de.csv',
    });
    store.openDockedTab({ id: 'trace:t1', kind: 'trace', traceId: 't1', title: 'Python run' });
    store.openScientificReport('run-9');

    expect(useUiStore.getState().dockedTabs).toHaveLength(3);
    expect(useUiStore.getState().activeDockedTabId).toBe('report');
    expect(useUiStore.getState().isScientificReportOpen).toBe(true);
    expect(useUiStore.getState().scientificReportRunId).toBe('run-9');

    useUiStore.getState().closeScientificReport();
    expect(useUiStore.getState().isScientificReportOpen).toBe(false);
    expect(useUiStore.getState().activeDockedTabId).toBe('trace:t1');

    useUiStore.getState().setActiveDockedTab('artifact:a1');
    expect(useUiStore.getState().activeDockedTabId).toBe('artifact:a1');

    useUiStore.getState().clearDockedTabs();
    expect(useUiStore.getState().dockedTabs).toEqual([]);
    expect(useUiStore.getState().activeDockedTabId).toBeNull();
  });

  it('handles modal flags and composer prefill', () => {
    useUiStore.getState().setSearchOpen(true);
    useUiStore.getState().setShareSessionId('sess-42');
    useUiStore.getState().setComposerPrefill('Run DESeq2');
    expect(useUiStore.getState().searchOpen).toBe(true);
    expect(useUiStore.getState().shareSessionId).toBe('sess-42');
    expect(useUiStore.getState().composerPrefill).toBe('Run DESeq2');

    useUiStore.getState().clearComposerPrefill();
    expect(useUiStore.getState().composerPrefill).toBe('');
  });
});
