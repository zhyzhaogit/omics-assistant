import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowUpRight,
  Brain,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Cpu,
  Database,
  FileCheck2,
  FlaskConical,
  HardDrive,
  Loader2,
  MessageSquareText,
  Package,
  Play,
  Search,
  Shuffle,
  Sparkles,
} from 'lucide-react';
import { fusionClient, type ApiCapabilities, type ApiProjectOverview } from '../api/fusionClient';
import { BrandLogo } from '../components/common/BrandLogo';
import { PromptComposer } from '../components/composer/PromptComposer';
import { GuidedStudyLaunchpad } from '../components/study/GuidedStudyLaunchpad';
import { ProjectDrivePanel } from '../components/workspace/ProjectDrivePanel';
import { WORKFLOW_PRESETS } from '../domain/workflowPresets';
import { useAuth } from '../components/auth/AuthProvider';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { cn } from '../lib/utils';

interface ExploreCardItem {
  id: string;
  category: string;
  title: string;
  description: string;
  prompt: string;
  badge: string;
}

export function ProjectHomePage() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();
  const { projectId } = useParams<{ projectId: string }>();
  const { user } = useAuth();

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const switchProject = useOmicsStore((state) => state.switchProject);
  const [snapshot, setSnapshot] = useState<{ userId?: string; data: ApiCapabilities } | null>(null);
  const capabilities = snapshot?.userId === user?.id ? snapshot?.data : undefined;
  const templates = useOmicsStore((state) => state.templates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);
  const openDialog = useUiStore((state) => state.openDialog);
  const isLoadingExample = useOmicsStore((state) => state.isLoadingExample);
  const isStreaming = useOmicsStore((state) => state.isStreaming);

  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const setAllCapabilitiesOpen = useUiStore((state) => state.setAllCapabilitiesOpen);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);
  const packagesModalOpen = useUiStore((state) => state.packagesModalOpen);

  const [hubMode, setHubMode] = useState<'explore' | 'guided'>('explore');
  const [overview, setOverview] = useState<ApiProjectOverview | null>(null);
  const overviewRequest = useRef(0);
  const [driveReloadKey, setDriveReloadKey] = useState(0);
  const [capsOpen, setCapsOpen] = useState(true);
  const [capQuery, setCapQuery] = useState('');
  const [shuffleOffset, setShuffleOffset] = useState(0);
  const [computePopOpen, setComputePopOpen] = useState(false);
  const computePopRef = useRef<HTMLDivElement | null>(null);
  const driveSectionRef = useRef<HTMLElement | null>(null);

  const hasLoadedActiveProject = projects.some((project) => project.id === activeProjectId);
  const projectReady = hasLoadedActiveProject && activeProjectId === projectId;
  const currentProject = projects.find((project) => project.id === activeProjectId) ?? null;

  useEffect(() => {
    if (!projectId || projects.length === 0) return;
    if (projects.some((project) => project.id === projectId)) {
      if (projectId !== activeProjectId) {
        void switchProject(projectId);
      }
      return;
    }
    if (hasLoadedActiveProject) {
      navigate(`/app/projects/${encodeURIComponent(activeProjectId)}`, { replace: true });
    }
  }, [projectId, activeProjectId, projects, hasLoadedActiveProject, switchProject, navigate]);

  const refreshOverview = useCallback(async () => {
    if (!activeProjectId || !hasLoadedActiveProject) return;
    const requestId = ++overviewRequest.current;
    try {
      const next = await fusionClient.getProjectOverview(activeProjectId);
      if (requestId === overviewRequest.current) setOverview(next);
    } catch {
      if (requestId === overviewRequest.current) setOverview(null);
    }
  }, [activeProjectId, hasLoadedActiveProject]);

  useEffect(() => {
    void refreshOverview();
  }, [refreshOverview, packagesModalOpen]);

  useEffect(() => {
    if (templates.length === 0) {
      void loadTemplates();
    }
  }, [templates.length, loadTemplates]);

  useEffect(() => {
    if (!computePopOpen) return;
    let active = true;
    void fusionClient.getCapabilities().then(
      (data) => {
        if (active) setSnapshot({ userId: user?.id, data });
      },
      () => {
        if (active) setSnapshot(null);
      },
    );
    const onPointerDown = (event: MouseEvent) => {
      if (computePopRef.current && !computePopRef.current.contains(event.target as Node)) {
        setComputePopOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setComputePopOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      active = false;
      setSnapshot(null);
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [computePopOpen, user?.id]);

  const displayName = user?.display_name?.trim() || user?.username?.trim() || t('roleResearcher');

  const exploreItems = useMemo<ExploreCardItem[]>(() => {
    const presetItems: ExploreCardItem[] = WORKFLOW_PRESETS.map((preset) => ({
      id: `preset:${preset.id}`,
      category: preset.category,
      title: t(preset.titleKey),
      description: t(preset.descKey),
      prompt: locale === 'en' ? preset.promptEn : preset.promptZh,
      badge: t('skillsBuiltinBadge'),
    }));
    const templateItems: ExploreCardItem[] = templates.map((tpl) => ({
      id: `tpl:${tpl.id}`,
      category: tpl.category || t('skillsCategoryGeneral'),
      title: tpl.title,
      description: tpl.description || tpl.prompt,
      prompt: tpl.prompt,
      badge: tpl.isBuiltin ? t('skillsBuiltinBadge') : t('skillsCustomBadge'),
    }));
    return [...presetItems, ...templateItems];
  }, [templates, t, locale]);

  const visibleCaps = useMemo(() => {
    const q = capQuery.trim().toLowerCase();
    const filtered = q
      ? exploreItems.filter(
          (item) =>
            item.title.toLowerCase().includes(q) ||
            item.category.toLowerCase().includes(q) ||
            item.description.toLowerCase().includes(q),
        )
      : exploreItems;
    if (filtered.length <= 3) return filtered;
    const offset = shuffleOffset % filtered.length;
    return [...filtered.slice(offset), ...filtered.slice(0, offset)].slice(0, 3);
  }, [exploreItems, capQuery, shuffleOffset]);

  const executorLanguages = capabilities?.executor?.languages ?? [];
  const mcpCount = capabilities?.mcp_servers?.length ?? '—';
  const skillCount = capabilities?.skills?.count ?? '—';
  const streamingMode = capabilities?.runtime?.streaming?.mode;

  const formatCount = (count?: number) =>
    overview?.project_id === activeProjectId && count !== undefined ? t('studyHubAssetsUnitItems', { count }) : '—';

  const exampleDisabled = !projectReady || isLoadingExample || isStreaming || isLoading;
  const startExample = (autoRun: boolean) => {
    const current = useOmicsStore.getState();
    if (current.activeProjectId !== projectId || current.isLoadingExample || current.isStreaming || current.isLoading)
      return;
    const unsubscribe = useOmicsStore.subscribe((state, previous) => {
      if (state.activeProjectId !== projectId || (previous.isLoadingExample && !state.isLoadingExample)) {
        unsubscribe();
        return;
      }
      if (state.isLoadingExample && !previous.activeSessionId && state.activeSessionId) {
        unsubscribe();
        navigate(`/app/projects/${projectId}/tasks/${state.activeSessionId}`);
      }
    });
    if (autoRun) {
      void current.loadExampleAndRun('rna_seq_mini').finally(unsubscribe);
    } else {
      current.startNewSession();
      void current.loadExampleIntoSession('rna_seq_mini', { autoRun: false }).finally(unsubscribe);
    }
  };

  const handleLoadExample = (autoRun: boolean) => {
    const { composerDraft, pendingMessageFiles } = useOmicsStore.getState();
    if (!composerDraft.trim() && !pendingMessageFiles.length) {
      startExample(autoRun);
      return;
    }
    openDialog({
      kind: 'confirm',
      title: t('exampleLeaveTitle'),
      message: t('exampleLeaveMessage'),
      confirmLabel: t(autoRun ? 'exampleCardCta' : 'exampleEdit'),
      onConfirm: () => startExample(autoRun),
    });
  };

  const handleSelectCapability = (item: ExploreCardItem) => {
    setHubMode('explore');
    setComposerPrefill(item.prompt);
    prefillComposer(item.prompt);
  };

  const firstTask =
    projectReady &&
    overview?.project_id === projectId &&
    overview.tasks_count === 0 &&
    overview.shared_files_count === 0 &&
    overview.locked_packages_count === 0 &&
    overview.approved_memories_count === 0;
  const assetBar = hasLoadedActiveProject ? (
    <div data-testid="study-hub-asset-bar" className="mb-5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
      <button
        type="button"
        onClick={() => driveSectionRef.current?.scrollIntoView({ behavior: 'smooth' })}
        className="oa-box flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-left transition hover:bg-accent/35"
      >
        <HardDrive className="h-4 w-4 shrink-0 text-primary-text" />
        <div className="min-w-0">
          <div className="truncate text-[11px] text-muted-foreground">{t('studyHubAssetsSharedFiles')}</div>
          <div className="font-mono text-[13px] font-semibold text-foreground">
            {formatCount(overview?.shared_files_count)}
          </div>
        </div>
      </button>

      <button
        type="button"
        onClick={() => setPackagesModalOpen(true)}
        className="oa-box flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-left transition hover:bg-accent/35"
      >
        <Package className="h-4 w-4 shrink-0 text-primary-text" />
        <div className="min-w-0">
          <div className="truncate text-[11px] text-muted-foreground">{t('studyHubAssetsLockedPackages')}</div>
          <div className="font-mono text-[13px] font-semibold text-foreground">
            {formatCount(overview?.locked_packages_count)}
          </div>
        </div>
      </button>

      <button
        type="button"
        onClick={() => navigate(`/app/projects/${encodeURIComponent(activeProjectId)}/tasks`)}
        className="oa-box flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-left transition hover:bg-accent/35"
      >
        <FileCheck2 className="h-4 w-4 shrink-0 text-seal" />
        <div className="min-w-0">
          <div className="truncate text-[11px] text-muted-foreground">{t('studyHubAssetsSignedReports')}</div>
          <div className="font-mono text-[13px] font-semibold text-foreground">
            {formatCount(overview?.signed_reports_count)}
          </div>
        </div>
      </button>

      <button
        type="button"
        onClick={() => navigate('/app/settings?tab=memories')}
        className="oa-box flex items-center gap-2.5 rounded-xl px-3.5 py-2.5 text-left transition hover:bg-accent/35"
      >
        <Brain className="h-4 w-4 shrink-0 text-primary-text" />
        <div className="min-w-0">
          <div className="truncate text-[11px] text-muted-foreground">{t('studyHubAssetsApprovedMemories')}</div>
          <div className="font-mono text-[13px] font-semibold text-foreground">
            {formatCount(overview?.approved_memories_count)}
          </div>
        </div>
      </button>
    </div>
  ) : null;

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[780px] px-4 pb-16 pt-5 sm:px-6 sm:pt-[5.5vh]">
        {/* Study Hub Header */}
        <div className="mb-3 sm:mb-5">
          <div className="mb-2 hidden flex-wrap items-center gap-2 sm:flex">
            <span className="oa-seal-badge inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[10.5px] font-semibold">
              <span className="h-1.5 w-1.5 rounded-full bg-seal" />
              <span>{t('studyHubBadge')}</span>
            </span>
            {currentProject ? (
              <span className="rounded-full border border-hairline bg-sidebar px-2.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                {currentProject.title}
              </span>
            ) : null}
          </div>

          <div className="flex items-center gap-3">
            <BrandLogo size={38} className="text-foreground" />
            <h1 className="min-w-0 break-words font-serif text-[26px] leading-tight tracking-tight text-foreground sm:text-[38px]">
              {firstTask ? t('homeGreeting') : t('homeGreetingNamed', { name: displayName })}
            </h1>
          </div>
          <p className="mt-2 text-[14.5px] leading-relaxed text-muted-foreground">{t('homeSubtitle')}</p>
        </div>

        {!firstTask && assetBar}

        {/* Dual-Entry Launchpad Mode Switcher */}
        <div
          role="tablist"
          aria-label={t('studyHubBadge')}
          className="mb-3 inline-flex max-w-full rounded-xl sm:mb-4 border border-hairline bg-sidebar p-1"
        >
          <button
            type="button"
            role="tab"
            data-testid="study-hub-tab-explore"
            aria-selected={hubMode === 'explore'}
            onClick={() => setHubMode('explore')}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[13px] transition-colors',
              hubMode === 'explore'
                ? 'bg-primary font-medium text-primary-foreground shadow-xs'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <MessageSquareText className="h-3.5 w-3.5" />
            <span>{t('studyHubTabExplore')}</span>
          </button>

          <button
            type="button"
            role="tab"
            data-testid="study-hub-tab-guided"
            aria-selected={hubMode === 'guided'}
            onClick={() => setHubMode('guided')}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[13px] transition-colors',
              hubMode === 'guided'
                ? 'bg-primary font-medium text-primary-foreground shadow-xs'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <ClipboardCheck className="h-3.5 w-3.5" />
            <span>{t('studyHubTabGuided')}</span>
          </button>
        </div>

        {hubMode === 'explore' ? (
          <>
            {/* Natural-Language Exploration PromptComposer */}
            {projectReady && (
              <PromptComposer
                key={projectId}
                variant="home"
                autoFocus={window.matchMedia?.('(pointer: fine)').matches}
                placeholder={t('composerPlaceholderHome')}
                onSubmitted={({ sessionId, projectId: pid }) => {
                  navigate(`/app/projects/${pid}/tasks/${sessionId}`);
                }}
              />
            )}

            {/* Real Runtime Capability Summary Button & Popover */}
            <div ref={computePopRef} className="relative mt-3 flex justify-end">
              <button
                type="button"
                aria-expanded={computePopOpen}
                onClick={() => setComputePopOpen((open) => !open)}
                className="inline-flex items-center gap-1.5 text-[12.5px] text-muted-foreground transition-colors hover:text-foreground"
              >
                <Cpu className="h-3.5 w-3.5" />
                <span className="oa-dashed-link text-foreground/85">{t('homeCapabilitiesHint')}</span>
              </button>
              {computePopOpen ? (
                <div
                  role="dialog"
                  aria-label={t('homeRuntimePopoverTitle')}
                  className="oa-box absolute right-0 top-full z-30 mt-2 w-80 space-y-3 rounded-xl bg-popover p-4 text-[12.5px] text-popover-foreground shadow-xl"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-medium text-foreground">
                      <Cpu className="h-4 w-4 text-primary-text" />
                      <span>{t('homeRuntimePopoverTitle')}</span>
                    </div>
                    <span className="rounded-full border border-border/25 bg-sidebar px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                      {capabilities?.runtime?.model || '—'}
                    </span>
                  </div>

                  {executorLanguages.length > 0 ? (
                    <div className="grid grid-cols-3 gap-1.5">
                      {executorLanguages.map((lang) => (
                        <div
                          key={lang.id}
                          className="rounded-lg border border-border/20 bg-sidebar/70 px-2.5 py-1.5 text-center"
                        >
                          <div className="font-mono text-[11px] font-medium uppercase text-foreground">{lang.id}</div>
                          <div
                            className={cn(
                              'mt-0.5 text-[10.5px]',
                              lang.available ? 'text-emerald-700 dark:text-emerald-400' : 'text-muted-foreground',
                            )}
                          >
                            {lang.available ? t('homeRuntimeAvailable') : t('homeRuntimeUnavailable')}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-[12px] text-muted-foreground">{t('capabilitiesUnreported')}</p>
                  )}

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border/15 pt-2.5 text-[11.5px] text-muted-foreground">
                    <span>
                      {t('homeRuntimeStreamingLabel')}:{' '}
                      <strong className="text-foreground">
                        {typeof streamingMode === 'string' && streamingMode.trim() ? streamingMode : '—'}
                      </strong>
                    </span>
                    <span>
                      {t('mcpServersHeading')}: <strong className="text-foreground">{mcpCount}</strong>
                    </span>
                    <span>
                      {t('skillsHeading')}: <strong className="text-foreground">{skillCount}</strong>
                    </span>
                  </div>

                  {capabilities?.skills?.items.length ? (
                    <ul className="max-h-32 space-y-1 overflow-y-auto break-words text-muted-foreground">
                      {capabilities.skills.items.map((skill, index) => (
                        <li key={`${index}:${skill.name}`} title={skill.description}>
                          {skill.name}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => {
                        setComputePopOpen(false);
                        navigate('/app/settings?tab=compute');
                      }}
                      className="text-[12px] font-medium text-link underline underline-offset-4 hover:text-link-hover"
                    >
                      {t('settingsTabCompute')} →
                    </button>
                  </div>
                </div>
              ) : null}
            </div>

            <section className="oa-box mt-4 flex flex-col gap-3 rounded-xl bg-card p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
              <div className="min-w-0">
                <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-primary-text">
                  <Database className="h-3.5 w-3.5" aria-hidden="true" />
                  {t('exampleCardBadge')}
                </div>
                <h2 className="font-serif text-[20px] leading-snug text-foreground">{t('exampleCardTitle')}</h2>
                <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">{t('exampleCardDesc')}</p>
              </div>
              <div className="flex shrink-0 items-center gap-2 sm:flex-col sm:items-stretch">
                <button
                  type="button"
                  data-testid="onboarding-rna-seq-mini-card"
                  disabled={exampleDisabled}
                  onClick={() => handleLoadExample(true)}
                  className="inline-flex min-h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:brightness-95 disabled:opacity-60"
                >
                  {isLoadingExample ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                  )}
                  {isLoadingExample ? t('exampleCardLoading') : t('exampleCardCta')}
                </button>
                <button
                  type="button"
                  data-testid="example-edit"
                  disabled={exampleDisabled}
                  onClick={() => handleLoadExample(false)}
                  className="min-h-10 flex-1 rounded-lg border border-hairline px-3 text-[13px] font-medium text-foreground hover:bg-accent disabled:opacity-60"
                >
                  {t('exampleEdit')}
                </button>
              </div>
            </section>
          </>
        ) : projectReady ? (
          <GuidedStudyLaunchpad
            key={activeProjectId}
            projectId={activeProjectId}
            onLaunched={({ sessionId, projectId: pid }) => {
              navigate(`/app/projects/${encodeURIComponent(pid)}/tasks/${encodeURIComponent(sessionId)}`);
            }}
            onAssetsChanged={() => {
              setDriveReloadKey((k) => k + 1);
              void refreshOverview();
            }}
          />
        ) : null}

        {firstTask && <div className="mt-6">{assetBar}</div>}

        {/* Collapsible Explore Capabilities Grid */}
        <section className="mt-9">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setCapsOpen((open) => !open)}
              className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground transition hover:text-foreground"
            >
              {capsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              <Sparkles className="h-3.5 w-3.5" />
              <span>{t('homeCapabilitiesLabel')}</span>
            </button>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                <input
                  value={capQuery}
                  onChange={(event) => setCapQuery(event.target.value)}
                  placeholder={t('commonSearch')}
                  className="h-8 w-44 rounded-full border border-border/20 bg-sidebar/70 pl-8 pr-3 text-[12.5px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border focus:bg-background"
                />
              </div>
              <button
                type="button"
                aria-label={t('homeShuffleAria')}
                title={t('homeShuffleAria')}
                onClick={() => setShuffleOffset((offset) => offset + 3)}
                className="flex h-8 w-8 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-foreground"
              >
                <Shuffle className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          {capsOpen ? (
            <>
              <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
                {visibleCaps.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSelectCapability(item)}
                    className="oa-box group flex min-h-[168px] flex-col justify-between rounded-xl p-4 text-left transition-all hover:border-border/50 hover:bg-accent/20"
                  >
                    <div>
                      <div className="font-mono text-[10px] uppercase leading-snug tracking-[0.05em] text-muted-foreground">
                        {item.category}
                      </div>
                      <div className="mt-2 text-[14.5px] font-semibold leading-snug text-foreground">{item.title}</div>
                      <p className="mt-1.5 line-clamp-3 text-[12.5px] leading-relaxed text-muted-foreground">
                        {item.description}
                      </p>
                    </div>
                    <div className="flex items-center justify-between gap-2 pt-3">
                      <span className="flex items-center gap-0.5 text-[12px] font-medium text-primary-text transition-transform group-hover:translate-x-0.5">
                        {t('homeStartTemplate')}
                        <ArrowUpRight className="h-3.5 w-3.5" />
                      </span>
                      <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border/25 bg-background px-2 py-0.5 text-[10.5px] text-foreground/85">
                        <FlaskConical className="h-3 w-3" />
                        {item.badge}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
              {visibleCaps.length === 0 ? (
                <div className="rounded-xl border border-dashed border-border/30 py-8 text-center text-[13px] text-muted-foreground">
                  {t('searchModalNoResults')}
                </div>
              ) : null}
              <div className="mt-4 flex justify-center">
                <button
                  type="button"
                  onClick={() => setAllCapabilitiesOpen(true)}
                  className="text-[13px] font-medium text-muted-foreground transition-colors hover:text-foreground"
                >
                  {t('homeBrowseAllCaps')}
                </button>
              </div>
            </>
          ) : null}
        </section>

        {/* Project-Scoped Shared Drive */}
        {projectReady ? (
          <section ref={driveSectionRef} className="mx-auto mt-10 w-full max-w-[920px] pb-12">
            <ProjectDrivePanel key={driveReloadKey} projectId={activeProjectId} />
          </section>
        ) : null}
      </div>
    </div>
  );
}
