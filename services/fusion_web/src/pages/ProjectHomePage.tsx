import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  Cpu,
  Database,
  FlaskConical,
  Loader2,
  Play,
  Search,
  Shuffle,
  Sparkles,
} from 'lucide-react';
import { BrandLogo } from '../components/common/BrandLogo';
import { PromptComposer } from '../components/composer/PromptComposer';
import { ProjectDrivePanel } from '../components/workspace/ProjectDrivePanel';
import { WORKFLOW_PRESETS } from '../components/modals/AllCapabilitiesModal';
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
  const capabilities = useOmicsStore((state) => state.capabilities);
  const templates = useOmicsStore((state) => state.templates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);
  const loadExampleAndRun = useOmicsStore((state) => state.loadExampleAndRun);
  const isLoadingExample = useOmicsStore((state) => state.isLoadingExample);
  const isStreaming = useOmicsStore((state) => state.isStreaming);

  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const setAllCapabilitiesOpen = useUiStore((state) => state.setAllCapabilitiesOpen);

  const [capsOpen, setCapsOpen] = useState(true);
  const [capQuery, setCapQuery] = useState('');
  const [shuffleOffset, setShuffleOffset] = useState(0);
  const [computePopOpen, setComputePopOpen] = useState(false);
  const computePopRef = useRef<HTMLDivElement | null>(null);

  const hasLoadedActiveProject = projects.some((project) => project.id === activeProjectId);

  useEffect(() => {
    if (!projectId || isLoading || projects.length === 0) return;
    if (projects.some((project) => project.id === projectId)) {
      if (projectId !== activeProjectId) {
        void switchProject(projectId);
      }
      return;
    }
    if (hasLoadedActiveProject) {
      navigate(`/app/projects/${encodeURIComponent(activeProjectId)}`, { replace: true });
    }
  }, [projectId, activeProjectId, isLoading, projects, hasLoadedActiveProject, switchProject, navigate]);

  useEffect(() => {
    if (templates.length === 0) {
      void loadTemplates();
    }
  }, [templates.length, loadTemplates]);

  useEffect(() => {
    if (!computePopOpen) return;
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
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [computePopOpen]);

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
  const mcpCount = capabilities?.mcp_servers?.length ?? 0;
  const skillCount = capabilities?.skills?.count ?? 0;
  const streamingSupported = Boolean(
    capabilities?.runtime?.streaming &&
      Object.values(capabilities.runtime.streaming).some((value) => value === true),
  );

  const handleLoadExample = () => {
    if (isLoadingExample || isStreaming) return;
    const prevSessionId = useOmicsStore.getState().activeSessionId;
    let navigated = false;
    const tryNavigate = (sid: string, pid: string) => {
      if (navigated || !sid || sid === prevSessionId) return;
      navigated = true;
      unsubscribe();
      navigate(`/app/projects/${pid || activeProjectId}/tasks/${sid}`);
    };
    const unsubscribe = useOmicsStore.subscribe((state) => {
      if (state.activeSessionId && state.activeSessionId !== prevSessionId) {
        tryNavigate(state.activeSessionId, state.activeProjectId);
      }
    });
    void loadExampleAndRun('rna_seq_mini').finally(() => {
      unsubscribe();
      const latest = useOmicsStore.getState();
      if (!navigated && latest.activeSessionId && latest.activeSessionId !== prevSessionId) {
        tryNavigate(latest.activeSessionId, latest.activeProjectId);
      }
    });
  };

  const handleSelectCapability = (item: ExploreCardItem) => {
    setComposerPrefill(item.prompt);
    prefillComposer(item.prompt);
  };

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[780px] px-6 pb-16 pt-[8vh]">
        {/* Editorial Serif Greeting */}
        <div className="mb-6">
          <div className="flex items-center gap-3">
            <BrandLogo size={36} className="text-foreground" />
            <h1 className="font-serif text-[36px] leading-tight tracking-tight text-foreground sm:text-[38px]">
              {t('homeGreetingNamed', { name: displayName })}
            </h1>
          </div>
          <p className="mt-2 text-[15px] leading-relaxed text-muted-foreground">
            {t('homeSubtitle')}
          </p>
        </div>

        {/* Centered PromptComposer */}
        <PromptComposer
          variant="home"
          autoFocus
          placeholder={t('composerPlaceholderHome')}
          onSubmitted={({ sessionId, projectId: pid }) => {
            navigate(`/app/projects/${pid}/tasks/${sessionId}`);
          }}
        />

        {/* Real Runtime Capability Summary Button & Popover */}
        <div ref={computePopRef} className="relative mt-3 flex justify-end">
          <button
            type="button"
            aria-expanded={computePopOpen}
            onClick={() => setComputePopOpen((open) => !open)}
            className="inline-flex items-center gap-1.5 text-[12.5px] text-muted-foreground transition-colors hover:text-foreground"
          >
            <Cpu className="h-3.5 w-3.5" />
            <span className="biomni-dashed-link text-foreground/85">{t('homeCapabilitiesHint')}</span>
          </button>
          {computePopOpen ? (
            <div
              role="dialog"
              aria-label={t('homeRuntimePopoverTitle')}
              className="biomni-box absolute right-0 top-full z-30 mt-2 w-80 space-y-3 rounded-xl bg-popover p-4 text-[12.5px] text-popover-foreground shadow-xl"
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
                      <div className="font-mono text-[11px] font-medium uppercase text-foreground">
                        {lang.id}
                      </div>
                      <div
                        className={cn(
                          'mt-0.5 text-[10.5px]',
                          lang.available
                            ? 'text-emerald-700 dark:text-emerald-400'
                            : 'text-muted-foreground',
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
                    {streamingSupported ? t('online') : t('offline')}
                  </strong>
                </span>
                <span>
                  {t('mcpServersHeading')}: <strong className="text-foreground">{mcpCount}</strong>
                </span>
                <span>
                  {t('skillsHeading')}: <strong className="text-foreground">{skillCount}</strong>
                </span>
              </div>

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

        {/* Featured rna_seq_mini One-Click Example Dataset Card */}
        <section className="mt-8">
          <button
            type="button"
            data-testid="onboarding-rna-seq-mini-card"
            disabled={isLoadingExample || isStreaming}
            onClick={handleLoadExample}
            className="biomni-box group flex w-full flex-col gap-4 rounded-xl bg-card p-5 text-left transition hover:bg-accent/25 disabled:cursor-wait disabled:opacity-75 sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="min-w-0 flex-1">
              <div className="mb-2 inline-flex items-center gap-1.5 rounded-full border border-border/25 bg-accent/60 px-2.5 py-0.5 text-[11px] font-medium text-foreground">
                <Database className="h-3 w-3 text-primary-text" aria-hidden="true" />
                <span className="font-mono">{t('exampleCardBadge')}</span>
              </div>
              <h2 className="font-serif text-[20px] leading-snug text-foreground">
                {t('exampleCardTitle')}
              </h2>
              <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">
                {t('exampleCardDesc')}
              </p>
              <p className="mt-1.5 text-[11.5px] text-muted-foreground/85">
                {t('homeExampleOpenHint')}
              </p>
            </div>
            <span className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border bg-primary px-4 py-2 text-[13px] font-medium text-primary-foreground transition group-hover:brightness-95">
              {isLoadingExample ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
              )}
              <span>{isLoadingExample ? t('exampleCardLoading') : t('exampleCardCta')}</span>
            </span>
          </button>
        </section>

        {/* Collapsible Explore Capabilities Grid */}
        <section className="mt-9">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setCapsOpen((open) => !open)}
              className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground transition hover:text-foreground"
            >
              {capsOpen ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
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
                    className="group flex min-h-[168px] flex-col justify-between rounded-xl border border-border/25 bg-card p-4 text-left transition-all hover:border-border hover:bg-accent/20"
                  >
                    <div>
                      <div className="font-mono text-[10px] uppercase leading-snug tracking-[0.05em] text-muted-foreground">
                        {item.category}
                      </div>
                      <div className="mt-2 text-[14.5px] font-semibold leading-snug text-foreground">
                        {item.title}
                      </div>
                      <p className="mt-1.5 line-clamp-3 text-[12.5px] leading-relaxed text-muted-foreground">
                        {item.description}
                      </p>
                    </div>
                    <div className="flex items-center justify-between gap-2 pt-3">
                      <span className="flex items-center gap-0.5 text-[12px] font-medium text-foreground transition-transform group-hover:translate-x-0.5">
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
        {activeProjectId && hasLoadedActiveProject ? (
          <section className="mx-auto mt-10 w-full max-w-[920px] pb-12">
            <ProjectDrivePanel projectId={activeProjectId} />
          </section>
        ) : null}
      </div>
    </div>
  );
}
