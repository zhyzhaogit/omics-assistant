import { MAX_SELECTED_SKILLS } from '../lib/skills';
import { create } from 'zustand';
import { getCurrentAuthUserId, localStorageKeyForUser } from '../auth/browserState';

export type ToastVariant = 'success' | 'error' | 'info';

export interface ToastItem {
  id: string;
  message: string;
  variant: ToastVariant;
}

export interface DialogRequest {
  kind: 'confirm' | 'prompt';
  title: string;
  message?: string;
  defaultValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  destructive?: boolean;
  onConfirm: (value?: string) => void;
}

export type RightWorkspaceTab = 'files' | 'plan';

export type ThemeMode = 'paper' | 'slate';
export type ColorScheme = 'light' | 'dark';

export interface LayoutConfig {
  todo: boolean;
  results: boolean;
  notes: boolean;
  compute: boolean;
}

export type DockedTab =
  | { id: string; kind: 'artifact'; artifactId: string; sessionId?: string; title: string; path: string }
  | { id: string; kind: 'file'; fileId: string; sessionId?: string; title: string; path: string }
  | { id: string; kind: 'trace'; traceId: string; sessionId?: string; title: string }
  | { id: string; kind: 'report'; runId?: string; sessionId?: string; title: string };

interface PersistedUiPrefs {
  themeMode: ThemeMode;
  colorScheme: ColorScheme;
  sidebarCollapsed: boolean;
  layoutConfig: LayoutConfig;
  rightInspectorWidth: number;
}

const UI_PREFS_STORAGE_KEY = 'uiPrefs';
const DEFAULT_LAYOUT_CONFIG: LayoutConfig = { todo: true, results: true, notes: true, compute: true };
const DEFAULT_INSPECTOR_WIDTH = 280;
const MIN_INSPECTOR_WIDTH = 255;
const MAX_INSPECTOR_WIDTH = 520;

export function clampInspectorWidth(width: number): number {
  if (!Number.isFinite(width)) return DEFAULT_INSPECTOR_WIDTH;
  return Math.min(MAX_INSPECTOR_WIDTH, Math.max(MIN_INSPECTOR_WIDTH, Math.round(width)));
}

export function applyThemeToHtml(themeMode: ThemeMode, colorScheme: ColorScheme): void {
  if (typeof document === 'undefined') return;
  const html = document.documentElement;
  html.classList.toggle('dark', colorScheme === 'dark');
  html.classList.toggle('light', colorScheme !== 'dark');
  html.classList.toggle('theme-paper', themeMode === 'paper');
  html.classList.toggle('theme-slate', themeMode === 'slate');
}

function resolveUserId(userId?: string | null): string {
  const trimmed = userId?.trim();
  return trimmed && trimmed.length > 0 ? trimmed : getCurrentAuthUserId();
}

function readPersistedUiPrefs(userId?: string | null): PersistedUiPrefs {
  const fallback: PersistedUiPrefs = {
    themeMode: 'paper',
    colorScheme: 'light',
    sidebarCollapsed: false,
    layoutConfig: { ...DEFAULT_LAYOUT_CONFIG },
    rightInspectorWidth: DEFAULT_INSPECTOR_WIDTH,
  };
  if (typeof localStorage === 'undefined') return fallback;
  try {
    const raw = localStorage.getItem(localStorageKeyForUser(UI_PREFS_STORAGE_KEY, resolveUserId(userId)));
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<PersistedUiPrefs>;
    const themeMode: ThemeMode = parsed.themeMode === 'slate' ? 'slate' : 'paper';
    const colorScheme: ColorScheme = parsed.colorScheme === 'dark' ? 'dark' : 'light';
    const sidebarCollapsed = typeof parsed.sidebarCollapsed === 'boolean' ? parsed.sidebarCollapsed : false;
    const lc = parsed.layoutConfig;
    const layoutConfig: LayoutConfig = {
      todo: typeof lc?.todo === 'boolean' ? lc.todo : true,
      results: typeof lc?.results === 'boolean' ? lc.results : true,
      notes: typeof lc?.notes === 'boolean' ? lc.notes : true,
      compute: typeof lc?.compute === 'boolean' ? lc.compute : true,
    };
    const rightInspectorWidth =
      typeof parsed.rightInspectorWidth === 'number'
        ? clampInspectorWidth(parsed.rightInspectorWidth)
        : DEFAULT_INSPECTOR_WIDTH;
    return { themeMode, colorScheme, sidebarCollapsed, layoutConfig, rightInspectorWidth };
  } catch {
    return fallback;
  }
}

function writePersistedUiPrefs(prefs: PersistedUiPrefs, userId?: string | null): void {
  if (typeof localStorage === 'undefined') return;
  try {
    localStorage.setItem(localStorageKeyForUser(UI_PREFS_STORAGE_KEY, resolveUserId(userId)), JSON.stringify(prefs));
  } catch {
    // Hardened browsers may block localStorage; persistence is best-effort.
  }
}

interface UiStoreState {
  // Persisted per-user preferences
  uiPrefsUserId: string | null;
  themeMode: ThemeMode;
  colorScheme: ColorScheme;
  sidebarCollapsed: boolean;
  layoutConfig: LayoutConfig;
  rightInspectorWidth: number;

  // Legacy & shell layout controls
  leftSidebarCollapsed: boolean;
  rightSidebarCollapsed: boolean;
  isFocusMode: boolean;
  rightTab: RightWorkspaceTab;
  isScientificReportOpen: boolean;
  scientificReportRunId: string | undefined;
  isMobileNavOpen: boolean;
  isMobileWorkspaceOpen: boolean;
  sessionSearchQuery: string;

  // Multi-tab Docked Viewer state
  dockedTabs: DockedTab[];
  activeDockedTabId: string | null;

  // Modal flags
  searchOpen: boolean;
  createProjectOpen: boolean;
  projectSettingsId: string | null;
  shareSessionId: string | null;
  packagesModalOpen: boolean;
  allCapabilitiesOpen: boolean;
  moleculeStudioOpen: boolean;

  // Composer prefill (e.g. SkillsPage -> ProjectHomePage)
  composerPrefill: string;
  selectedSkills: string[];
  selectedCustomIds: Record<string, string>;
  selectedModelProfileId: string | null;

  // Notifications & dialogs
  toasts: ToastItem[];
  dialog: DialogRequest | null;

  // Preference actions
  hydrateUiPrefs: (userId?: string | null) => void;
  setThemeMode: (mode: ThemeMode) => void;
  setColorScheme: (scheme: ColorScheme) => void;
  setSidebarCollapsed: (collapsed: boolean) => void;
  setLayoutConfig: (patch: Partial<LayoutConfig>) => void;
  toggleLayoutPanel: (key: keyof LayoutConfig) => void;
  setRightInspectorWidth: (width: number) => void;

  // Layout actions
  toggleLeftSidebar: () => void;
  setLeftSidebarCollapsed: (collapsed: boolean) => void;
  toggleRightSidebar: () => void;
  setRightSidebarCollapsed: (collapsed: boolean) => void;
  toggleFocusMode: () => void;
  setFocusMode: (focusMode: boolean) => void;
  setRightTab: (tab: RightWorkspaceTab) => void;
  openScientificReport: (runId?: string) => void;
  closeScientificReport: () => void;
  setMobileNavOpen: (open: boolean) => void;
  setMobileWorkspaceOpen: (open: boolean) => void;
  setSessionSearchQuery: (query: string) => void;

  // Docked Viewer actions
  openDockedTab: (tab: DockedTab) => void;
  closeDockedTab: (id: string) => void;
  setActiveDockedTab: (id: string | null) => void;
  clearDockedTabs: () => void;

  // Modal actions
  setSearchOpen: (open: boolean) => void;
  setCreateProjectOpen: (open: boolean) => void;
  setProjectSettingsId: (id: string | null) => void;
  setShareSessionId: (id: string | null) => void;
  setPackagesModalOpen: (open: boolean) => void;
  setAllCapabilitiesOpen: (open: boolean) => void;
  setMoleculeStudioOpen: (open: boolean) => void;

  // Composer prefill actions
  setComposerPrefill: (text: string) => void;
  clearComposerPrefill: () => void;
  addSelectedSkill: (skillId: string, customId?: string) => boolean;
  toggleSelectedSkill: (skillId: string, customId?: string) => void;
  clearSelectedSkills: () => void;
  setSelectedModelProfileId: (profileId: string | null) => void;

  // Toast & dialog actions
  pushToast: (message: string, variant?: ToastVariant) => void;
  dismissToast: (id: string) => void;
  openDialog: (dialog: DialogRequest) => void;
  closeDialog: () => void;
}

let toastSeq = 0;

function persistFromState(state: UiStoreState): void {
  writePersistedUiPrefs(
    {
      themeMode: state.themeMode,
      colorScheme: state.colorScheme,
      sidebarCollapsed: state.sidebarCollapsed,
      layoutConfig: state.layoutConfig,
      rightInspectorWidth: state.rightInspectorWidth,
    },
    state.uiPrefsUserId,
  );
}

export const useUiStore = create<UiStoreState>((set, get) => ({
  uiPrefsUserId: null,
  themeMode: 'paper',
  colorScheme: 'light',
  sidebarCollapsed: false,
  layoutConfig: { ...DEFAULT_LAYOUT_CONFIG },
  rightInspectorWidth: DEFAULT_INSPECTOR_WIDTH,

  leftSidebarCollapsed: false,
  rightSidebarCollapsed: false,
  isFocusMode: false,
  rightTab: 'files',
  isScientificReportOpen: false,
  scientificReportRunId: undefined,
  isMobileNavOpen: false,
  isMobileWorkspaceOpen: false,
  sessionSearchQuery: '',

  dockedTabs: [],
  activeDockedTabId: null,

  searchOpen: false,
  createProjectOpen: false,
  projectSettingsId: null,
  shareSessionId: null,
  packagesModalOpen: false,
  allCapabilitiesOpen: false,
  moleculeStudioOpen: false,

  composerPrefill: '',
  selectedSkills: [],
  selectedCustomIds: {},
  selectedModelProfileId: null,

  toasts: [],
  dialog: null,

  hydrateUiPrefs: (userId) => {
    const resolvedId = resolveUserId(userId);
    const prefs = readPersistedUiPrefs(resolvedId);
    applyThemeToHtml(prefs.themeMode, prefs.colorScheme);
    set({
      ...(resolvedId !== get().uiPrefsUserId && {
        selectedSkills: [],
        selectedCustomIds: {},
        composerPrefill: '',
      }),
      uiPrefsUserId: resolvedId,
      themeMode: prefs.themeMode,
      colorScheme: prefs.colorScheme,
      sidebarCollapsed: prefs.sidebarCollapsed,
      leftSidebarCollapsed: prefs.sidebarCollapsed,
      layoutConfig: prefs.layoutConfig,
      rightInspectorWidth: prefs.rightInspectorWidth,
    });
  },
  setThemeMode: (themeMode) => {
    set((state) => {
      applyThemeToHtml(themeMode, state.colorScheme);
      const next = { ...state, themeMode };
      persistFromState(next);
      return { themeMode };
    });
  },
  setColorScheme: (colorScheme) => {
    set((state) => {
      applyThemeToHtml(state.themeMode, colorScheme);
      const next = { ...state, colorScheme };
      persistFromState(next);
      return { colorScheme };
    });
  },
  setSidebarCollapsed: (collapsed) => {
    set((state) => {
      const next = { ...state, sidebarCollapsed: collapsed, leftSidebarCollapsed: collapsed };
      persistFromState(next);
      return { sidebarCollapsed: collapsed, leftSidebarCollapsed: collapsed };
    });
  },
  setLayoutConfig: (patch) => {
    set((state) => {
      const layoutConfig = { ...state.layoutConfig, ...patch };
      const next = { ...state, layoutConfig };
      persistFromState(next);
      return { layoutConfig };
    });
  },
  toggleLayoutPanel: (key) => {
    set((state) => {
      const layoutConfig = { ...state.layoutConfig, [key]: !state.layoutConfig[key] };
      const next = { ...state, layoutConfig };
      persistFromState(next);
      return { layoutConfig };
    });
  },
  setRightInspectorWidth: (width) => {
    const rightInspectorWidth = clampInspectorWidth(width);
    set((state) => {
      const next = { ...state, rightInspectorWidth };
      persistFromState(next);
      return { rightInspectorWidth };
    });
  },

  toggleLeftSidebar: () =>
    set((state) => {
      const collapsed = state.isFocusMode ? false : !state.leftSidebarCollapsed;
      const next = { ...state, sidebarCollapsed: collapsed, leftSidebarCollapsed: collapsed };
      persistFromState(next);
      return state.isFocusMode
        ? { isFocusMode: false, leftSidebarCollapsed: false, sidebarCollapsed: false }
        : { leftSidebarCollapsed: collapsed, sidebarCollapsed: collapsed };
    }),
  setLeftSidebarCollapsed: (collapsed) => {
    set((state) => {
      const next = { ...state, sidebarCollapsed: collapsed, leftSidebarCollapsed: collapsed };
      persistFromState(next);
      return { leftSidebarCollapsed: collapsed, sidebarCollapsed: collapsed };
    });
  },
  toggleRightSidebar: () =>
    set((state) =>
      state.isFocusMode
        ? { isFocusMode: false, rightSidebarCollapsed: false }
        : { rightSidebarCollapsed: !state.rightSidebarCollapsed },
    ),
  setRightSidebarCollapsed: (collapsed) => set({ rightSidebarCollapsed: collapsed }),
  toggleFocusMode: () =>
    set((state) => {
      const next = !state.isFocusMode;
      return next
        ? { isFocusMode: true, isMobileNavOpen: false, isMobileWorkspaceOpen: false }
        : { isFocusMode: false };
    }),
  setFocusMode: (focusMode) =>
    set(
      focusMode ? { isFocusMode: true, isMobileNavOpen: false, isMobileWorkspaceOpen: false } : { isFocusMode: false },
    ),
  setRightTab: (rightTab) => set({ rightTab }),

  openDockedTab: (tab) =>
    set((state) => {
      const existingIndex = state.dockedTabs.findIndex((item) => item.id === tab.id);
      const dockedTabs =
        existingIndex >= 0
          ? state.dockedTabs.map((item, idx) => (idx === existingIndex ? tab : item))
          : [...state.dockedTabs, tab];
      if (tab.kind === 'report') {
        return {
          dockedTabs,
          activeDockedTabId: tab.id,
          isScientificReportOpen: true,
          scientificReportRunId: tab.runId,
          rightSidebarCollapsed: false,
        };
      }
      return {
        dockedTabs,
        activeDockedTabId: tab.id,
      };
    }),
  closeDockedTab: (id) =>
    set((state) => {
      const closingTab = state.dockedTabs.find((item) => item.id === id);
      const dockedTabs = state.dockedTabs.filter((item) => item.id !== id);
      const activeDockedTabId =
        state.activeDockedTabId === id ? (dockedTabs[dockedTabs.length - 1]?.id ?? null) : state.activeDockedTabId;
      if (closingTab?.kind === 'report' || id === 'report') {
        return {
          dockedTabs,
          activeDockedTabId,
          isScientificReportOpen: false,
          scientificReportRunId: undefined,
        };
      }
      return {
        dockedTabs,
        activeDockedTabId,
      };
    }),
  setActiveDockedTab: (activeDockedTabId) =>
    set((state) => {
      if (!activeDockedTabId) return { activeDockedTabId: null };
      const exists = state.dockedTabs.some((item) => item.id === activeDockedTabId);
      return exists ? { activeDockedTabId } : {};
    }),
  clearDockedTabs: () =>
    set({
      dockedTabs: [],
      activeDockedTabId: null,
      isScientificReportOpen: false,
      scientificReportRunId: undefined,
    }),

  openScientificReport: (runId) =>
    get().openDockedTab({
      id: 'report',
      kind: 'report',
      runId,
      title: 'Scientific Report',
    }),
  closeScientificReport: () => get().closeDockedTab('report'),

  setMobileNavOpen: (isMobileNavOpen) => set({ isMobileNavOpen }),
  setMobileWorkspaceOpen: (isMobileWorkspaceOpen) => set({ isMobileWorkspaceOpen }),
  setSessionSearchQuery: (query) => set({ sessionSearchQuery: query }),

  setSearchOpen: (searchOpen) => set({ searchOpen }),
  setCreateProjectOpen: (createProjectOpen) => set({ createProjectOpen }),
  setProjectSettingsId: (projectSettingsId) => set({ projectSettingsId }),
  setShareSessionId: (shareSessionId) => set({ shareSessionId }),
  setPackagesModalOpen: (packagesModalOpen) => set({ packagesModalOpen }),
  setAllCapabilitiesOpen: (allCapabilitiesOpen) => set({ allCapabilitiesOpen }),
  setMoleculeStudioOpen: (moleculeStudioOpen) => set({ moleculeStudioOpen }),

  setComposerPrefill: (composerPrefill) => set({ composerPrefill }),
  clearComposerPrefill: () => set({ composerPrefill: '' }),
  addSelectedSkill: (skillId, customId) => {
    const { selectedSkills, selectedCustomIds } = get();
    const picked = selectedSkills.includes(skillId);
    if (!picked && selectedSkills.length >= MAX_SELECTED_SKILLS) return false;
    set({
      selectedSkills: picked ? selectedSkills : [...selectedSkills, skillId],
      selectedCustomIds: customId ? { ...selectedCustomIds, [skillId]: customId } : selectedCustomIds,
    });
    return true;
  },
  toggleSelectedSkill: (skillId, customId) => {
    const { selectedSkills, selectedCustomIds } = get();
    if (!selectedSkills.includes(skillId)) {
      get().addSelectedSkill(skillId, customId);
      return;
    }
    const remaining = { ...selectedCustomIds };
    delete remaining[skillId];
    set({ selectedSkills: selectedSkills.filter((id) => id !== skillId), selectedCustomIds: remaining });
  },
  clearSelectedSkills: () => set({ selectedSkills: [], selectedCustomIds: {} }),
  setSelectedModelProfileId: (selectedModelProfileId) => set({ selectedModelProfileId }),

  pushToast: (message, variant = 'info') => {
    const id = `toast-${Date.now()}-${++toastSeq}`;
    set((state) => ({
      toasts: [...state.toasts.slice(-3), { id, message, variant }],
    }));
    if (typeof window !== 'undefined') {
      window.setTimeout(() => {
        set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) }));
      }, 3600);
    }
  },
  dismissToast: (id) => set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
  openDialog: (dialog) => set({ dialog }),
  closeDialog: () => set({ dialog: null }),
}));
