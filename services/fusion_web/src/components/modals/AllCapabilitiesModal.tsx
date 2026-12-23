import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowUpRight,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { useOmicsStore, type PromptTemplate } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { useEscapeKey } from '../../lib/useEscapeKey';
import { cn } from '../../lib/utils';
import { WORKFLOW_PRESETS, type WorkflowPreset } from '../../domain/workflowPresets';

export { WORKFLOW_PRESETS, type WorkflowPreset };

export function AllCapabilitiesModal() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();

  const open = useUiStore((state) => state.allCapabilitiesOpen);
  const setOpen = useUiStore((state) => state.setAllCapabilitiesOpen);
  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const pushToast = useUiStore((state) => state.pushToast);

  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const templates = useOmicsStore((state) => state.templates);
  const isLoadingTemplates = useOmicsStore((state) => state.isLoadingTemplates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);

  const [query, setQuery] = useState('');

  useEscapeKey(open, () => setOpen(false));

  useEffect(() => {
    if (open) {
      setQuery('');
      if (templates.length === 0) {
        void loadTemplates();
      }
    }
  }, [open, templates.length, loadTemplates]);

  const normalizedQuery = query.trim().toLowerCase();

  const filteredPresets = useMemo(() => {
    if (!normalizedQuery) return WORKFLOW_PRESETS;
    return WORKFLOW_PRESETS.filter((preset) => {
      const title = t(preset.titleKey).toLowerCase();
      const desc = t(preset.descKey).toLowerCase();
      const prompt = (locale === 'en' ? preset.promptEn : preset.promptZh).toLowerCase();
      return (
        title.includes(normalizedQuery) ||
        desc.includes(normalizedQuery) ||
        preset.category.toLowerCase().includes(normalizedQuery) ||
        prompt.includes(normalizedQuery)
      );
    });
  }, [normalizedQuery, t, locale]);

  const filteredTemplates = useMemo<PromptTemplate[]>(() => {
    if (!normalizedQuery) return templates;
    return templates.filter(
      (item) =>
        item.title.toLowerCase().includes(normalizedQuery) ||
        item.description.toLowerCase().includes(normalizedQuery) ||
        item.category.toLowerCase().includes(normalizedQuery) ||
        item.prompt.toLowerCase().includes(normalizedQuery),
    );
  }, [normalizedQuery, templates]);

  if (!open) return null;

  const insertPrompt = (title: string, prompt: string) => {
    setComposerPrefill(prompt);
    prefillComposer(prompt);
    setOpen(false);
    pushToast(t('skillsPrefillToast', { title }), 'success');
    if (!location.pathname.startsWith('/app/projects/')) {
      navigate(`/app/projects/${activeProjectId}`);
    }
  };

  const totalCount = filteredPresets.length + filteredTemplates.length;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
      onClick={() => setOpen(false)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="all-capabilities-modal-title"
        onClick={(event) => event.stopPropagation()}
        className="flex max-h-[82vh] w-full max-w-[820px] flex-col overflow-hidden rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-border/15 px-6 py-4">
          <div className="min-w-0">
            <h2
              id="all-capabilities-modal-title"
              className="font-serif text-[22px] leading-tight text-foreground"
            >
              {t('allCapsModalTitle')}
            </h2>
            <p className="mt-1 text-[12.5px] text-muted-foreground">
              {t('allCapsModalSubtitle')}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              disabled={isLoadingTemplates}
              onClick={() => void loadTemplates()}
              aria-label={t('capabilitiesModalRefreshBtn')}
              title={t('capabilitiesModalRefreshBtn')}
              className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground disabled:opacity-50"
            >
              <RefreshCw className={cn('h-4 w-4', isLoadingTemplates && 'animate-spin')} />
            </button>
            <button
              type="button"
              aria-label={t('close')}
              onClick={() => setOpen(false)}
              className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 border-b border-border/10 px-6 py-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('allCapsModalSearchPlaceholder')}
              className="h-9 w-full rounded-full border border-border/25 bg-card pl-9 pr-3 text-[13px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
            />
          </div>
          <span className="shrink-0 font-mono text-[11.5px] text-muted-foreground">
            {t('allCapsModalCount', { count: totalCount })}
          </span>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {filteredPresets.length > 0 ? (
            <section>
              <div className="mb-3 font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
                {t('allCapsModalBuiltinGroup')}
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {filteredPresets.map((preset) => {
                  const Icon = preset.icon;
                  const title = t(preset.titleKey);
                  const prompt = locale === 'en' ? preset.promptEn : preset.promptZh;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => insertPrompt(title, prompt)}
                      className="group flex flex-col justify-between rounded-xl border border-border/25 bg-card p-4 text-left transition hover:border-border hover:bg-accent/20"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-sidebar text-foreground/80 transition group-hover:bg-primary group-hover:text-primary-foreground">
                            <Icon className="h-3.5 w-3.5" />
                          </span>
                          <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                            {preset.category}
                          </span>
                        </div>
                        <div className="mt-2.5 text-[14px] font-semibold text-foreground">{title}</div>
                        <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
                          {t(preset.descKey)}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between text-[12px]">
                        <span className="inline-flex items-center gap-0.5 font-medium text-foreground">
                          {t('allCapsModalInsert')}
                          <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                        </span>
                        <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10.5px] text-muted-foreground">
                          {t('skillsBuiltinBadge')}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : null}

          <section>
            <div className="mb-3 flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
              <span>{t('allCapsModalTemplatesGroup')}</span>
              {isLoadingTemplates ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
            </div>
            {filteredTemplates.length > 0 ? (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {filteredTemplates.map((tpl) => (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => insertPrompt(tpl.title, tpl.prompt)}
                    className="group flex flex-col justify-between rounded-xl border border-border/25 bg-card p-4 text-left transition hover:border-border hover:bg-accent/20"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-sidebar text-foreground/80 transition group-hover:bg-primary group-hover:text-primary-foreground">
                          <Sparkles className="h-3.5 w-3.5" />
                        </span>
                        <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                          {tpl.category || t('skillsCategoryGeneral')}
                        </span>
                      </div>
                      <div className="mt-2.5 text-[14px] font-semibold text-foreground">{tpl.title}</div>
                      <p className="mt-1 line-clamp-2 text-[12px] leading-relaxed text-muted-foreground">
                        {tpl.description || tpl.prompt}
                      </p>
                    </div>
                    <div className="mt-3 flex items-center justify-between text-[12px]">
                      <span className="inline-flex items-center gap-0.5 font-medium text-foreground">
                        {t('allCapsModalInsert')}
                        <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                      </span>
                      <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10.5px] text-muted-foreground">
                        {tpl.isBuiltin ? t('skillsBuiltinBadge') : t('skillsCustomBadge')}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            ) : !isLoadingTemplates && filteredPresets.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border/30 py-10 text-center text-[13px] text-muted-foreground">
                {t('searchModalNoResults')}
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </div>
  );
}
