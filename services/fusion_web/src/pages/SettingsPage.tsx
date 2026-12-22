import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Brain,
  Cpu,
  Edit3,
  Folder,
  Lock,
  LogOut,
  Monitor,
  Moon,
  Package,
  Palette,
  Plug,
  Plus,
  RefreshCw,
  Settings2,
  Sun,
  Trash2,
  User,
} from 'lucide-react';
import { useAuth } from '../components/auth/AuthProvider';
import { logoutAllRequest } from '../auth/authClient';
import { clearSensitiveUserScopedStorage } from '../auth/browserState';
import {
  disconnectActiveFusionStream,
  fusionClient,
  type ApiCustomInstruction,
  type ApiUserPreferences,
} from '../api/fusionClient';
import { MemoriesPanel } from '../components/governance/MemoriesPanel';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { translate, useI18n, type Locale } from '../i18n';
import { cn } from '../lib/utils';

type TabKey = 'profile' | 'personalization' | 'memories' | 'projects' | 'compute' | 'connectors';

const VALID_TABS: readonly TabKey[] = [
  'profile',
  'personalization',
  'memories',
  'projects',
  'compute',
  'connectors',
];

function parseTab(value: string | null): TabKey {
  return value && VALID_TABS.includes(value as TabKey) ? (value as TabKey) : 'profile';
}

export function SettingsPage() {
  const { t, locale, setLocale } = useI18n();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { user, authMode, logout } = useAuth();

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const sessions = useOmicsStore((state) => state.sessions);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const switchProject = useOmicsStore((state) => state.switchProject);

  const themeMode = useUiStore((state) => state.themeMode);
  const colorScheme = useUiStore((state) => state.colorScheme);
  const layoutConfig = useUiStore((state) => state.layoutConfig);
  const setThemeMode = useUiStore((state) => state.setThemeMode);
  const setColorScheme = useUiStore((state) => state.setColorScheme);
  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);
  const setCreateProjectOpen = useUiStore((state) => state.setCreateProjectOpen);
  const setProjectSettingsId = useUiStore((state) => state.setProjectSettingsId);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const [activeTab, setActiveTab] = useState<TabKey>(() => parseTab(searchParams.get('tab')));
  const [refreshingCaps, setRefreshingCaps] = useState(false);
  const [prefs, setPrefs] = useState<ApiUserPreferences | null>(null);
  const [instructions, setInstructions] = useState<ApiCustomInstruction[]>([]);
  const [newInstTitle, setNewInstTitle] = useState('');
  const [newInstContent, setNewInstContent] = useState('');
  const [editingInstId, setEditingInstId] = useState<string | null>(null);
  const [editInstTitle, setEditInstTitle] = useState('');
  const [editInstContent, setEditInstContent] = useState('');
  const [savingInst, setSavingInst] = useState(false);
  const [memoryProjectId, setMemoryProjectId] = useState(activeProjectId);

  useEffect(() => {
    setMemoryProjectId(activeProjectId);
  }, [activeProjectId]);

  useEffect(() => {
    let cancelled = false;
    void fusionClient
      .getPreferences()
      .then((res) => {
        if (cancelled) return;
        setPrefs(res.preferences);
        setInstructions(res.instructions);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const persistPrefsPatch = (patch: Partial<Omit<ApiUserPreferences, 'updated_at'>>) => {
    const previous = prefs;
    setPrefs((prev) =>
      prev
        ? { ...prev, ...patch }
        : {
            preferred_language: 'auto',
            plot_format: 'png',
            theme_mode: themeMode,
            color_scheme: colorScheme,
            ui_locale: locale,
            updated_at: null,
            ...patch,
          },
    );
    void fusionClient
      .updatePreferences(patch)
      .then((saved) => {
        setPrefs(saved);
        const activeLocale = patch.ui_locale ?? useOmicsStore.getState().locale;
        pushToast(translate(activeLocale, 'settingsPrefsSaved'), 'success');
      })
      .catch((err) => {
        setPrefs(previous);
        pushToast(
          translate(useOmicsStore.getState().locale, 'toastActionFailed', {
            message: err instanceof Error ? err.message : String(err),
          }),
          'error',
        );
      });
  };

  const handleSaveEditedInstruction = async (instructionId: string) => {
    if (!editInstTitle.trim() || !editInstContent.trim() || savingInst) return;
    setSavingInst(true);
    try {
      const updated = await fusionClient.updateInstruction(instructionId, {
        title: editInstTitle.trim(),
        content: editInstContent.trim(),
      });
      setInstructions((prev) => prev.map((entry) => (entry.id === instructionId ? updated : entry)));
      setEditingInstId(null);
      pushToast(t('settingsInstructionUpdateSaved'), 'success');
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setSavingInst(false);
    }
  };

  const handleCreateInstruction = async () => {
    if (!newInstTitle.trim() || !newInstContent.trim() || savingInst) return;
    setSavingInst(true);
    try {
      const created = await fusionClient.createInstruction({
        title: newInstTitle.trim(),
        content: newInstContent.trim(),
        enabled: true,
      });
      setInstructions((prev) => [...prev, created]);
      setNewInstTitle('');
      setNewInstContent('');
      pushToast(t('settingsPrefsSaved'), 'success');
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setSavingInst(false);
    }
  };

  const handleToggleInstruction = async (item: ApiCustomInstruction) => {
    try {
      const updated = await fusionClient.updateInstruction(item.id, { enabled: !item.enabled });
      setInstructions((prev) => prev.map((entry) => (entry.id === item.id ? updated : entry)));
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    }
  };

  const handleDeleteInstruction = (item: ApiCustomInstruction) => {
    openDialog({
      kind: 'confirm',
      title: t('commonDelete'),
      message: t('settingsInstructionDeleteConfirm', { title: item.title }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          try {
            await fusionClient.deleteInstruction(item.id);
            setInstructions((prev) => prev.filter((entry) => entry.id !== item.id));
          } catch (err) {
            pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
          }
        })();
      },
    });
  };

  useEffect(() => {
    setActiveTab(parseTab(searchParams.get('tab')));
  }, [searchParams]);

  const selectTab = (tab: TabKey) => {
    setActiveTab(tab);
    setSearchParams({ tab });
  };

  const refreshCapabilities = async () => {
    if (refreshingCaps) return;
    setRefreshingCaps(true);
    try {
      const next = await fusionClient.getCapabilities();
      useOmicsStore.setState({ capabilities: next });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      pushToast(t('toastActionFailed', { message }), 'error');
    } finally {
      setRefreshingCaps(false);
    }
  };

  const handleLogout = () => {
    openDialog({
      kind: 'confirm',
      title: t('logout'),
      message: t('logoutConfirm'),
      confirmLabel: t('logout'),
      destructive: true,
      onConfirm: () => {
        void logout();
      },
    });
  };

  const handleLogoutAll = () => {
    openDialog({
      kind: 'confirm',
      title: t('settingsLogoutAllBtn'),
      message: t('settingsLogoutAllConfirm'),
      confirmLabel: t('settingsLogoutAllBtn'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          try {
            disconnectActiveFusionStream();
            await logoutAllRequest();
            if (user?.id) {
              clearSensitiveUserScopedStorage(user.id);
            }
            pushToast(t('settingsLogoutAllSuccess'), 'success');
            window.location.href = '/login';
          } catch (error) {
            const message = error instanceof Error ? error.message : String(error);
            pushToast(t('settingsLogoutAllFailed', { message }), 'error');
          }
        })();
      },
    });
  };

  const authModeLabel =
    authMode === 'local'
      ? t('settingsAuthModeLocal')
      : authMode === 'oidc-placeholder'
        ? t('settingsAuthModeOidc')
        : t('settingsAuthModeDisabled');

  const initials = (user?.display_name || user?.username || 'U')
    .trim()
    .slice(0, 2)
    .toUpperCase();

  const navGroups: Array<{
    title: string;
    items: Array<{ key: TabKey; label: string; icon: typeof User }>;
  }> = [
    {
      title: t('settingsGroupAccount'),
      items: [{ key: 'profile', label: t('settingsTabProfile'), icon: User }],
    },
    {
      title: t('settingsGroupWorkspace'),
      items: [
        { key: 'personalization', label: t('settingsTabPersonalization'), icon: Palette },
        { key: 'memories', label: t('settingsMemoriesTab'), icon: Brain },
        { key: 'projects', label: t('settingsTabProjects'), icon: Folder },
      ],
    },
    {
      title: t('settingsGroupSystem'),
      items: [
        { key: 'compute', label: t('settingsTabCompute'), icon: Cpu },
        { key: 'connectors', label: t('settingsTabConnectors'), icon: Plug },
      ],
    },
  ];

  const streamingFlags = Object.entries(capabilities?.runtime?.streaming ?? {});
  const languages = capabilities?.executor?.languages ?? [];
  const profiles = capabilities?.executor?.profiles ?? [];
  const mcpServers = capabilities?.mcp_servers ?? [];

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[980px] space-y-7 px-6 py-9 sm:px-10">
        <div>
          <h1 className="font-serif text-[32px] leading-tight text-foreground">
            {t('settingsTitle')}
          </h1>
          <p className="mt-1 text-[14px] text-muted-foreground">{t('settingsSubtitle')}</p>
        </div>

        <div className="grid grid-cols-1 items-start gap-8 md:grid-cols-[200px_1fr]">
          {/* Left Settings Nav */}
          <nav className="space-y-5">
            {navGroups.map((group) => (
              <div key={group.title} className="space-y-1">
                <div className="mb-1.5 px-3 text-[11.5px] font-medium text-foreground/80">
                  {group.title}
                </div>
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = activeTab === item.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => selectTab(item.key)}
                      className={cn(
                        'flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13.5px] transition-colors',
                        active
                          ? 'bg-accent/80 font-medium text-foreground'
                          : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                      )}
                    >
                      <Icon className="h-4 w-4 shrink-0" strokeWidth={1.7} />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>

          {/* Right Settings Card */}
          <div className="biomni-box space-y-6 rounded-2xl bg-card p-6">
            {activeTab === 'profile' ? (
              <div className="space-y-5">
                <h2 className="font-serif text-[22px] text-foreground">
                  {t('settingsTabProfile')}
                </h2>

                <div className="flex items-center gap-4">
                  <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full border border-border/30 bg-sidebar-accent text-[18px] font-semibold text-foreground">
                    {initials}
                  </span>
                  <div className="min-w-0">
                    <div className="truncate text-[16px] font-semibold text-foreground">
                      {user?.display_name || user?.username || t('roleResearcher')}
                    </div>
                    <div className="truncate text-[13px] text-muted-foreground">
                      {user?.email || user?.username || '—'}
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 border-t border-border/15 pt-4 sm:grid-cols-2">
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('displayName')}
                    </div>
                    <div className="mt-0.5 truncate text-[13.5px] font-medium text-foreground">
                      {user?.display_name || '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('username')}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[13px] text-foreground">
                      {user?.username || '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('email')}
                    </div>
                    <div className="mt-0.5 truncate text-[13px] text-foreground">
                      {user?.email || t('settingsEmailUnset')}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('userId')}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-[12.5px] text-foreground">
                      {user?.id || '—'}
                    </div>
                  </div>
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('settingsAuthModeLabel')}
                    </div>
                    <div className="mt-0.5 text-[13px] text-foreground">{authModeLabel}</div>
                  </div>
                  <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                    <div className="text-[11px] font-mono uppercase text-muted-foreground">
                      {t('totalSessions')}
                    </div>
                    <div className="mt-0.5 font-mono text-[13px] text-foreground">
                      {sessions.length}
                    </div>
                  </div>
                </div>

                {authMode !== 'disabled' ? (
                  <div className="flex flex-wrap items-center gap-2.5 border-t border-border/15 pt-4">
                    <button
                      type="button"
                      onClick={handleLogout}
                      className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border/35 bg-background px-3.5 text-[13px] font-medium text-foreground transition hover:bg-sidebar-accent"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      <span>{t('settingsLogoutBtn')}</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleLogoutAll}
                      className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-destructive/40 px-3.5 text-[13px] font-medium text-destructive transition hover:bg-destructive hover:text-destructive-foreground"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      <span>{t('settingsLogoutAllBtn')}</span>
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            {activeTab === 'personalization' ? (
              <div className="space-y-6">
                <h2 className="font-serif text-[22px] text-foreground">
                  {t('settingsTabPersonalization')}
                </h2>

                {/* Theme Mode: Classic vs Modern */}
                <div className="space-y-2">
                  <div className="text-[13.5px] font-medium text-foreground">
                    {t('themeModeLabel')}
                  </div>
                  <p className="text-[12.5px] text-muted-foreground">{t('settingsThemeDesc')}</p>
                  <div className="grid grid-cols-1 gap-3 pt-1 sm:grid-cols-2">
                    {(
                      [
                        ['classic', t('settingsThemeClassicTitle'), t('themeClassicDesc')],
                        ['modern', t('settingsThemeModernTitle'), t('themeModernDesc')],
                      ] as const
                    ).map(([mode, title, desc]) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => {
                          setThemeMode(mode);
                          persistPrefsPatch({ theme_mode: mode });
                        }}
                        className={cn(
                          'rounded-xl border p-4 text-left transition-all',
                          themeMode === mode
                            ? 'border-border bg-accent/60'
                            : 'border-border/25 bg-background hover:border-border/60',
                        )}
                      >
                        <div className="text-[14px] font-semibold text-foreground">{title}</div>
                        <div className="mt-1 text-[12px] text-muted-foreground">{desc}</div>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Color Scheme: Light vs Dark */}
                <div className="space-y-2 border-t border-border/15 pt-4">
                  <div className="text-[13.5px] font-medium text-foreground">
                    {t('colorSchemeLabel')}
                  </div>
                  <p className="text-[12.5px] text-muted-foreground">
                    {t('settingsColorSchemeDesc')}
                  </p>
                  <div className="flex flex-wrap gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => {
                        setColorScheme('light');
                        persistPrefsPatch({ color_scheme: 'light' });
                      }}
                      className={cn(
                        'inline-flex h-9 items-center gap-1.5 rounded-lg border px-4 text-[13px] transition',
                        colorScheme === 'light'
                          ? 'border-border bg-primary font-medium text-primary-foreground'
                          : 'border-border/25 text-foreground hover:bg-sidebar-accent',
                      )}
                    >
                      <Sun className="h-3.5 w-3.5" />
                      <span>{t('colorSchemeLight')}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setColorScheme('dark');
                        persistPrefsPatch({ color_scheme: 'dark' });
                      }}
                      className={cn(
                        'inline-flex h-9 items-center gap-1.5 rounded-lg border px-4 text-[13px] transition',
                        colorScheme === 'dark'
                          ? 'border-border bg-primary font-medium text-primary-foreground'
                          : 'border-border/25 text-foreground hover:bg-sidebar-accent',
                      )}
                    >
                      <Moon className="h-3.5 w-3.5" />
                      <span>{t('colorSchemeDark')}</span>
                    </button>
                  </div>
                </div>

                {/* Language Selector */}
                <div className="space-y-2 border-t border-border/15 pt-4">
                  <label
                    htmlFor="settings-language-select"
                    className="block text-[13.5px] font-medium text-foreground"
                  >
                    {t('settingsLanguageLabel')}
                  </label>
                  <p className="text-[12.5px] text-muted-foreground">
                    {t('settingsLanguageDesc')}
                  </p>
                  <select
                    id="settings-language-select"
                    value={locale}
                    onChange={(event) => {
                      const nextLocale = event.target.value as Locale;
                      setLocale(nextLocale);
                      persistPrefsPatch({ ui_locale: nextLocale });
                    }}
                    className="h-9 w-full max-w-[220px] rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                  >
                    <option value="zh">{t('switchToChinese')}</option>
                    <option value="en">{t('switchToEnglish')}</option>
                  </select>
                </div>

                {/* Inspector Panel Visibility */}
                <div className="space-y-2 border-t border-border/15 pt-4">
                  <div className="text-[13.5px] font-medium text-foreground">
                    {t('settingsTabPreferences')}
                  </div>
                  <p className="text-[12.5px] text-muted-foreground">
                    {t('settingsInspectorDesc')}
                  </p>
                  <div className="flex flex-wrap gap-2 pt-1">
                    {(
                      [
                        ['todo', t('inspectorPanelTodo')],
                        ['results', t('inspectorPanelResults')],
                        ['notes', t('inspectorLayoutNotes')],
                        ['compute', t('inspectorPanelCompute')],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => toggleLayoutPanel(key)}
                        className={cn(
                          'rounded-lg border px-3.5 py-1.5 text-[12.5px] transition',
                          layoutConfig[key]
                            ? 'border-border bg-accent font-medium text-foreground'
                            : 'border-border/25 text-muted-foreground hover:text-foreground',
                        )}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Analysis Runtime Preferences */}
                <div className="grid grid-cols-1 gap-4 border-t border-border/15 pt-4 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <label
                      htmlFor="settings-pref-lang"
                      className="block text-[13.5px] font-medium text-foreground"
                    >
                      {t('settingsPreferredLangLabel')}
                    </label>
                    <select
                      id="settings-pref-lang"
                      value={prefs?.preferred_language ?? 'auto'}
                      onChange={(e) =>
                        persistPrefsPatch({
                          preferred_language: e.target.value as 'auto' | 'python' | 'r',
                        })
                      }
                      className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                    >
                      <option value="auto">{t('settingsPreferredLangAuto')}</option>
                      <option value="python">{t('settingsPreferredLangPython')}</option>
                      <option value="r">{t('settingsPreferredLangR')}</option>
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <label
                      htmlFor="settings-plot-format"
                      className="block text-[13.5px] font-medium text-foreground"
                    >
                      {t('settingsPlotFormatLabel')}
                    </label>
                    <select
                      id="settings-plot-format"
                      value={prefs?.plot_format ?? 'png'}
                      onChange={(e) =>
                        persistPrefsPatch({
                          plot_format: e.target.value as 'png' | 'svg' | 'pdf',
                        })
                      }
                      className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                    >
                      <option value="png">PNG</option>
                      <option value="svg">SVG</option>
                      <option value="pdf">PDF</option>
                    </select>
                  </div>
                </div>

                {/* Custom Instructions CRUD */}
                <div className="space-y-3 border-t border-border/15 pt-4">
                  <div>
                    <div className="text-[13.5px] font-medium text-foreground">
                      {t('settingsInstructionsTitle')}
                    </div>
                    <p className="text-[12.5px] text-muted-foreground">
                      {t('settingsInstructionsSubtitle')}
                    </p>
                  </div>

                  {instructions.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-border/25 py-4 text-center text-[12.5px] text-muted-foreground">
                      {t('settingsInstructionEmpty')}
                    </div>
                  ) : (
                    <ul className="space-y-2">
                      {instructions.map((item) => (
                        <li
                          key={item.id}
                          className="rounded-xl border border-border/20 bg-sidebar/40 p-3"
                        >
                          {editingInstId === item.id ? (
                            <div className="space-y-2">
                              <input
                                value={editInstTitle}
                                onChange={(e) => setEditInstTitle(e.target.value)}
                                className="h-8 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
                              />
                              <textarea
                                value={editInstContent}
                                onChange={(e) => setEditInstContent(e.target.value)}
                                rows={2}
                                className="w-full resize-y rounded-lg border border-border/30 bg-background px-2.5 py-1.5 text-[12.5px] text-foreground outline-none focus:border-border"
                              />
                              <div className="flex justify-end gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => setEditingInstId(null)}
                                  className="h-7 rounded-full border border-border/25 px-3 text-[11.5px] text-foreground hover:bg-sidebar-accent"
                                >
                                  {t('cancel')}
                                </button>
                                <button
                                  type="button"
                                  disabled={!editInstTitle.trim() || !editInstContent.trim() || savingInst}
                                  onClick={() => void handleSaveEditedInstruction(item.id)}
                                  className="h-7 rounded-full bg-primary px-3 text-[11.5px] font-medium text-primary-foreground hover:brightness-95 disabled:opacity-50"
                                >
                                  {t('save')}
                                </button>
                              </div>
                            </div>
                          ) : (
                            <div className="flex items-start justify-between gap-2">
                              <div className="min-w-0 flex-1">
                                <div className="text-[13px] font-semibold text-foreground">{item.title}</div>
                                <p className="mt-0.5 whitespace-pre-wrap text-[12px] text-muted-foreground">
                                  {item.content}
                                </p>
                              </div>
                              <div className="flex shrink-0 items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => void handleToggleInstruction(item)}
                                  className={cn(
                                    'rounded-full px-2.5 py-0.5 text-[11px] font-medium transition',
                                    item.enabled
                                      ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                                      : 'bg-sidebar text-muted-foreground',
                                  )}
                                >
                                  {item.enabled ? t('skillsEnabledLabel') : t('skillsDisabledLabel')}
                                </button>
                                <button
                                  type="button"
                                  aria-label={t('settingsInstructionEditBtn')}
                                  onClick={() => {
                                    setEditingInstId(item.id);
                                    setEditInstTitle(item.title);
                                    setEditInstContent(item.content);
                                  }}
                                  className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
                                >
                                  <Edit3 className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  aria-label={t('commonDelete')}
                                  onClick={() => handleDeleteInstruction(item)}
                                  className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}

                  <div className="space-y-2 rounded-xl border border-border/20 bg-background p-3">
                    <input
                      value={newInstTitle}
                      onChange={(e) => setNewInstTitle(e.target.value)}
                      placeholder={t('settingsInstructionTitleLabel')}
                      className="h-8 w-full rounded-lg border border-border/30 bg-card px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
                    />
                    <textarea
                      value={newInstContent}
                      onChange={(e) => setNewInstContent(e.target.value)}
                      rows={2}
                      placeholder={t('settingsInstructionContentLabel')}
                      className="w-full resize-y rounded-lg border border-border/30 bg-card px-2.5 py-1.5 text-[12.5px] text-foreground outline-none focus:border-border"
                    />
                    <div className="flex justify-end">
                      <button
                        type="button"
                        disabled={!newInstTitle.trim() || !newInstContent.trim() || savingInst}
                        onClick={() => void handleCreateInstruction()}
                        className="inline-flex h-8 items-center gap-1 rounded-full bg-primary px-3.5 text-[12px] font-medium text-primary-foreground transition hover:brightness-95 disabled:opacity-50"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        <span>{t('settingsInstructionAddBtn')}</span>
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            ) : null}

            {activeTab === 'memories' ? (
              <div className="space-y-4">
                {projects.length > 1 ? (
                  <div className="flex items-center gap-2">
                    <select
                      value={memoryProjectId}
                      onChange={(e) => setMemoryProjectId(e.target.value)}
                      className="h-9 rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                    >
                      {projects.map((project) => (
                        <option key={project.id} value={project.id}>
                          {project.title}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
                {projects.some((project) => project.id === memoryProjectId) ? (
                  <MemoriesPanel projectId={memoryProjectId} />
                ) : null}
              </div>
            ) : null}

            {activeTab === 'projects' ? (
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="font-serif text-[22px] text-foreground">
                      {t('settingsTabProjects')}
                    </h2>
                    <p className="mt-1 text-[13px] text-muted-foreground">
                      {t('settingsProjectsDesc')}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setCreateProjectOpen(true)}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-primary px-3 text-[12.5px] font-medium text-primary-foreground transition hover:brightness-95"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>{t('newProject')}</span>
                  </button>
                </div>

                <div className="space-y-2.5">
                  {projects.map((project) => {
                    const isActive = project.id === activeProjectId;
                    return (
                      <div
                        key={project.id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/25 bg-background p-4"
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-[14.5px] font-semibold text-foreground">
                              {project.title}
                            </span>
                            {isActive ? (
                              <span className="rounded-full border border-border/25 bg-accent px-2 py-0.5 text-[10.5px] font-medium text-foreground">
                                {t('settingsActiveBadge')}
                              </span>
                            ) : null}
                          </div>
                          {project.description ? (
                            <p className="mt-0.5 truncate text-[12.5px] text-muted-foreground">
                              {project.description}
                            </p>
                          ) : null}
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => navigate(`/app/projects/${project.id}`)}
                            className="h-8 rounded-lg border border-border/30 px-2.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent"
                          >
                            {t('settingsOpenProjectBtn')}
                          </button>
                          <button
                            type="button"
                            onClick={() => setProjectSettingsId(project.id)}
                            className="inline-flex h-8 items-center gap-1 rounded-lg border border-border/30 px-2.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent"
                          >
                            <Settings2 className="h-3.5 w-3.5" />
                            <span>{t('settingsProjectSettingsBtn')}</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              void (async () => {
                                if (!isActive) {
                                  await switchProject(project.id);
                                }
                                setPackagesModalOpen(true);
                              })();
                            }}
                            className="inline-flex h-8 items-center gap-1 rounded-lg border border-border/30 px-2.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent"
                          >
                            <Package className="h-3.5 w-3.5" />
                            <span>{t('settingsManagePackages')}</span>
                          </button>
                        </div>
                      </div>
                    );
                  })}
                  {projects.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-border/30 py-10 text-center text-[13px] text-muted-foreground">
                      {t('sidebarEmptyProjects')}
                    </div>
                  ) : null}
                </div>
              </div>
            ) : null}

            {activeTab === 'compute' ? (
              <div className="space-y-6">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="font-serif text-[22px] text-foreground">
                      {t('settingsTabCompute')}
                    </h2>
                    <p className="mt-1 text-[13px] text-muted-foreground">
                      {t('settingsComputeDesc')}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={refreshingCaps}
                    onClick={() => void refreshCapabilities()}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border/35 px-3 text-[12.5px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
                  >
                    <RefreshCw className={cn('h-3.5 w-3.5', refreshingCaps && 'animate-spin')} />
                    <span>{t('settingsRefreshStatus')}</span>
                  </button>
                </div>

                {/* Languages */}
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
                  {languages.length > 0 ? (
                    languages.map((lang) => (
                      <div
                        key={lang.id}
                        className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-3"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[12px] font-semibold uppercase text-foreground">
                            {lang.id}
                          </span>
                          <span
                            className={cn(
                              'rounded-full px-2 py-0.5 text-[10.5px] font-medium',
                              lang.available
                                ? 'bg-accent text-foreground'
                                : 'bg-sidebar-accent text-muted-foreground',
                            )}
                          >
                            {lang.available ? t('online') : t('offline')}
                          </span>
                        </div>
                        {typeof lang.timeout_max_seconds === 'number' ? (
                          <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                            {t('capabilitiesModalTimeoutLabel', {
                              seconds: lang.timeout_max_seconds,
                            })}
                          </div>
                        ) : null}
                      </div>
                    ))
                  ) : (
                    <div className="col-span-full rounded-xl border border-dashed border-border/30 py-6 text-center text-[13px] text-muted-foreground">
                      {t('capabilitiesUnreported')}
                    </div>
                  )}
                </div>

                {/* Profiles */}
                <div className="space-y-2.5">
                  <div className="text-[13px] font-semibold text-foreground">
                    {t('settingsProfilesHeading')}
                  </div>
                  {profiles.length > 0 ? (
                    <div className="space-y-2">
                      {profiles.map((profile) => (
                        <div
                          key={profile.id}
                          className="rounded-xl border border-border/20 bg-background p-3.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[13px] font-semibold text-foreground">
                                {profile.id}
                              </span>
                              <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 font-mono text-[10.5px] uppercase text-muted-foreground">
                                {profile.language}
                              </span>
                              {profile.default ? (
                                <span className="rounded-full bg-accent px-2 py-0.5 text-[10.5px] font-medium text-foreground">
                                  {t('capabilitiesModalDefaultBadge')}
                                </span>
                              ) : null}
                            </div>
                            <span
                              className={cn(
                                'text-[11.5px] font-medium',
                                profile.available
                                  ? 'text-emerald-700 dark:text-emerald-400'
                                  : 'text-muted-foreground',
                              )}
                            >
                              {profile.available
                                ? t('online')
                                : t('capabilitiesModalUnavailableBadge')}
                            </span>
                          </div>
                          {profile.description ? (
                            <p className="mt-1 text-[12px] text-muted-foreground">
                              {profile.description}
                            </p>
                          ) : null}
                          {profile.packages && profile.packages.length > 0 ? (
                            <div className="mt-2 flex flex-wrap gap-1">
                              {profile.packages.map((pkg) => (
                                <span
                                  key={pkg}
                                  className="rounded border border-border/15 bg-sidebar px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground"
                                >
                                  {pkg}
                                </span>
                              ))}
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-dashed border-border/30 py-6 text-center text-[13px] text-muted-foreground">
                      {t('capabilitiesModalNoProfiles')}
                    </div>
                  )}
                </div>

                {/* Runtime & Service Metadata */}
                <div className="space-y-2.5 border-t border-border/15 pt-4">
                  <div className="flex items-center gap-2 text-[13px] font-semibold text-foreground">
                    <Monitor className="h-4 w-4 text-primary-text" />
                    <span>{t('settingsRuntimeInfoHeading')}</span>
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                      <div className="font-mono text-[10.5px] uppercase text-muted-foreground">
                        {t('settingsModelLabel')}
                      </div>
                      <div className="mt-0.5 font-mono text-[12.5px] text-foreground">
                        {capabilities?.runtime?.model || '—'}
                      </div>
                    </div>
                    <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                      <div className="font-mono text-[10.5px] uppercase text-muted-foreground">
                        {t('settingsVersionLabel')}
                      </div>
                      <div className="mt-0.5 font-mono text-[12.5px] text-foreground">
                        {capabilities?.fusion_api?.version || '—'}
                      </div>
                    </div>
                    <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                      <div className="font-mono text-[10.5px] uppercase text-muted-foreground">
                        {t('settingsStorageLabel')}
                      </div>
                      <div className="mt-0.5 font-mono text-[12.5px] text-foreground">
                        {capabilities?.fusion_api?.storage || '—'}
                      </div>
                    </div>
                    <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                      <div className="font-mono text-[10.5px] uppercase text-muted-foreground">
                        {t('settingsMaxStepsLabel')} / {t('settingsContextWindowLabel')}
                      </div>
                      <div className="mt-0.5 font-mono text-[12.5px] text-foreground">
                        {capabilities?.runtime?.max_steps ?? '—'} /{' '}
                        {capabilities?.runtime?.context_window_tokens ?? '—'}
                      </div>
                    </div>
                  </div>
                  {streamingFlags.length > 0 ? (
                    <div className="rounded-xl border border-border/20 bg-sidebar/50 px-3.5 py-2.5">
                      <div className="font-mono text-[10.5px] uppercase text-muted-foreground">
                        {t('settingsStreamingModeLabel')}
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {streamingFlags.map(([key, value]) => (
                          <span
                            key={key}
                            className="rounded border border-border/20 bg-background px-2 py-0.5 font-mono text-[11px] text-foreground"
                          >
                            {key}: {String(value)}
                          </span>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
            ) : null}

            {activeTab === 'connectors' ? (
              <div className="space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="flex items-center gap-2 font-serif text-[22px] text-foreground">
                      <span>{t('settingsTabConnectors')}</span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-border/20 bg-sidebar px-2 py-0.5 font-sans text-[11px] font-medium text-muted-foreground">
                        <Lock className="h-3 w-3" />
                        {t('readOnlyBadge')}
                      </span>
                    </h2>
                    <p className="mt-1 text-[13px] text-muted-foreground">
                      {t('settingsConnectorsDesc')}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={refreshingCaps}
                    onClick={() => void refreshCapabilities()}
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-border/35 px-3 text-[12.5px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
                  >
                    <RefreshCw className={cn('h-3.5 w-3.5', refreshingCaps && 'animate-spin')} />
                    <span>{t('settingsRefreshStatus')}</span>
                  </button>
                </div>

                {mcpServers.length > 0 ? (
                  <div className="space-y-2.5">
                    {mcpServers.map((server) => (
                      <div
                        key={server.name}
                        className="rounded-xl border border-border/25 bg-background p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-[13.5px] font-semibold text-foreground">
                              {server.name}
                            </span>
                            {server.transport ? (
                              <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                                {server.transport}
                              </span>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-2">
                            {typeof server.tool_count === 'number' ? (
                              <span className="font-mono text-[11.5px] text-muted-foreground">
                                {t('mcpToolCount', { count: server.tool_count })}
                              </span>
                            ) : null}
                            <span className="rounded-full bg-accent px-2 py-0.5 text-[10.5px] font-medium text-foreground">
                              {server.status}
                            </span>
                          </div>
                        </div>
                        {server.description ? (
                          <p className="mt-1.5 text-[12.5px] text-muted-foreground">
                            {server.description}
                          </p>
                        ) : null}
                        {server.tools && server.tools.length > 0 ? (
                          <div className="mt-2.5 flex flex-wrap gap-1.5">
                            {server.tools.map((tool) => (
                              <span
                                key={tool}
                                className="rounded border border-border/15 bg-sidebar px-2 py-0.5 font-mono text-[11px] text-muted-foreground"
                              >
                                {tool}
                              </span>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-xl border border-dashed border-border/30 py-12 text-center text-[13px] text-muted-foreground">
                    {t('mcpServersEmpty')}
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
