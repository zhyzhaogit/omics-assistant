import { type FormEvent, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowUpRight,
  BookOpen,
  Lock,
  Plus,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { BrandLogo } from '../components/common/BrandLogo';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { useEscapeKey } from '../lib/useEscapeKey';
import { cn } from '../lib/utils';

type SkillSource = 'all' | 'loaded' | 'builtin' | 'custom';

interface HubItem {
  id: string;
  rawId: string;
  source: Exclude<SkillSource, 'all'>;
  name: string;
  category: string;
  description: string;
  prompt?: string;
  readOnly: boolean;
}

export function SkillsPage() {
  const { t } = useI18n();
  const navigate = useNavigate();

  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const templates = useOmicsStore((state) => state.templates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const createCustomTemplate = useOmicsStore((state) => state.createCustomTemplate);
  const deleteCustomTemplate = useOmicsStore((state) => state.deleteCustomTemplate);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);

  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const [query, setQuery] = useState('');
  const [source, setSource] = useState<SkillSource>('all');
  const [category, setCategory] = useState('__all__');
  const [selectedItem, setSelectedItem] = useState<HubItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const [newName, setNewName] = useState('');
  const [newCategory, setNewCategory] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newPrompt, setNewPrompt] = useState('');
  const [savingTemplate, setSavingTemplate] = useState(false);

  useEscapeKey(Boolean(selectedItem), () => setSelectedItem(null));
  useEscapeKey(createOpen, () => setCreateOpen(false));

  useEffect(() => {
    if (templates.length === 0) {
      void loadTemplates();
    }
  }, [templates.length, loadTemplates]);

  const hubItems = useMemo<HubItem[]>(() => {
    const loadedSkills: HubItem[] = (capabilities?.skills?.items ?? []).map((skill) => ({
      id: `skill:${skill.name}`,
      rawId: skill.name,
      source: 'loaded',
      name: skill.name,
      category: t('skillsTabLoaded'),
      description: skill.description?.trim() || skill.name,
      readOnly: true,
    }));

    const templateItems: HubItem[] = templates.map((tpl) => ({
      id: `tpl:${tpl.id}`,
      rawId: tpl.id,
      source: tpl.isBuiltin ? 'builtin' : 'custom',
      name: tpl.title,
      category: tpl.category || t('skillsCategoryGeneral'),
      description: tpl.description || tpl.prompt,
      prompt: tpl.prompt,
      readOnly: tpl.isBuiltin,
    }));

    return [...loadedSkills, ...templateItems];
  }, [capabilities?.skills?.items, templates, t]);

  const counts = useMemo(
    () => ({
      all: hubItems.length,
      loaded: hubItems.filter((item) => item.source === 'loaded').length,
      builtin: hubItems.filter((item) => item.source === 'builtin').length,
      custom: hubItems.filter((item) => item.source === 'custom').length,
    }),
    [hubItems],
  );

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const item of hubItems) {
      if (item.category) set.add(item.category);
    }
    return [...set];
  }, [hubItems]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return hubItems.filter((item) => {
      if (source !== 'all' && item.source !== source) return false;
      if (category !== '__all__' && item.category !== category) return false;
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q) ||
        (item.prompt ?? '').toLowerCase().includes(q)
      );
    });
  }, [hubItems, source, category, query]);

  const handleTryItem = (item: HubItem) => {
    const prompt = item.prompt?.trim() || `${item.name}: ${item.description}`;
    startNewSession();
    setComposerPrefill(prompt);
    prefillComposer(prompt);
    setSelectedItem(null);
    pushToast(t('skillsPrefillToast', { title: item.name }), 'success');
    navigate(`/app/projects/${activeProjectId}`);
  };

  const handleDeleteTemplate = (item: HubItem) => {
    openDialog({
      kind: 'confirm',
      title: t('skillsDeleteTemplateBtn'),
      message: t('skillsDeleteTemplateConfirm', { title: item.name }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          const ok = await deleteCustomTemplate(item.rawId);
          if (ok && selectedItem?.id === item.id) {
            setSelectedItem(null);
          }
        })();
      },
    });
  };

  const handleCreateTemplate = async (event: FormEvent) => {
    event.preventDefault();
    if (!newName.trim() || !newPrompt.trim() || savingTemplate) return;
    setSavingTemplate(true);
    try {
      const created = await createCustomTemplate({
        title: newName.trim(),
        description: newDesc.trim(),
        category: newCategory.trim() || undefined,
        prompt: newPrompt.trim(),
      });
      if (created) {
        setNewName('');
        setNewCategory('');
        setNewDesc('');
        setNewPrompt('');
        setCreateOpen(false);
      }
    } finally {
      setSavingTemplate(false);
    }
  };

  const sourcePills: Array<[SkillSource, string, number]> = [
    ['all', t('skillsSourceAll'), counts.all],
    ['loaded', t('skillsTabLoaded'), counts.loaded],
    ['builtin', t('skillsBuiltinBadge'), counts.builtin],
    ['custom', t('skillsCustomBadge'), counts.custom],
  ];

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1240px] space-y-6 px-6 py-7 sm:px-8">
        {/* Header */}
        <div className="flex items-start justify-between gap-4">
          <div>
            <div className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
              {t('skillsTabLoaded')} · {t('skillsTabTemplates')}
            </div>
            <h1 className="mt-0.5 font-serif text-[32px] leading-tight text-foreground">
              {t('skillsTitle')}
            </h1>
            <p className="mt-1 text-[13.5px] text-muted-foreground">{t('skillsSubtitle')}</p>
          </div>
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border border-border bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95"
          >
            <Plus className="h-4 w-4" />
            <span>{t('skillsNewTemplateBtn')}</span>
          </button>
        </div>

        {/* Search */}
        <div className="relative">
          <Search className="absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t('skillsSearchPlaceholder')}
            className="h-11 w-full rounded-full border border-border/25 bg-card pl-11 pr-4 text-[14px] text-foreground placeholder:text-muted-foreground outline-none transition-colors focus:border-border"
          />
        </div>

        {/* Source Pills & Category */}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-1 font-mono text-[11px] uppercase tracking-[0.08em] text-muted-foreground">
              {t('skillsSourceLabel')}
            </span>
            {sourcePills.map(([key, label, count]) => (
              <button
                key={key}
                type="button"
                onClick={() => setSource(key)}
                className={cn(
                  'inline-flex h-8 items-center gap-1.5 rounded-full border px-3.5 text-[13px] transition-colors',
                  source === key
                    ? 'border-border/40 bg-accent font-medium text-foreground'
                    : 'border-border/20 bg-background text-foreground/75 hover:border-border/50',
                )}
              >
                <span>{label}</span>
                <span className="font-mono text-[11.5px] text-muted-foreground">{count}</span>
              </button>
            ))}
          </div>

          <select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
            className="h-9 rounded-full border border-border/25 bg-card px-3 text-[13px] text-foreground outline-none focus:border-border"
          >
            <option value="__all__">{t('skillsCategoryAll')}</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
        </div>

        {/* Section Heading */}
        <div className="flex items-center gap-2.5 pt-1">
          <BrandLogo size={20} className="text-foreground" />
          <h2 className="font-serif text-[20px] text-foreground">{t('skillsTitle')}</h2>
          <span className="font-mono text-[12px] text-muted-foreground">
            {t('skillsCountSummary', { count: filtered.length })}
          </span>
        </div>

        {/* 3-Column Card Grid */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((item) => (
            <div
              key={item.id}
              onClick={() => setSelectedItem(item)}
              className="group flex min-h-[208px] cursor-pointer flex-col justify-between gap-4 rounded-2xl border border-border/20 bg-card p-5 transition-all hover:border-border"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate font-serif text-[19px] leading-snug text-foreground">
                      {item.name}
                    </h3>
                    <div className="mt-1 font-mono text-[10px] uppercase tracking-[0.06em] text-muted-foreground">
                      {item.category}
                    </div>
                  </div>
                  {item.readOnly ? (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10.5px] font-medium text-muted-foreground">
                      <Lock className="h-2.5 w-2.5" />
                      {t('readOnlyBadge')}
                    </span>
                  ) : (
                    <span className="shrink-0 rounded-full bg-accent px-2 py-0.5 text-[10.5px] font-medium text-foreground">
                      {t('skillsCustomBadge')}
                    </span>
                  )}
                </div>
                <p className="mt-3 line-clamp-3 text-[13px] leading-relaxed text-foreground/80">
                  {item.description}
                </p>
              </div>

              <div className="flex items-center justify-between gap-2 pt-1">
                <span className="inline-flex items-center gap-1.5 text-[12px] text-muted-foreground">
                  {item.source === 'loaded' ? (
                    <BookOpen className="h-3.5 w-3.5" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span>
                    {item.source === 'loaded'
                      ? t('skillsTabLoaded')
                      : item.source === 'builtin'
                        ? t('skillsBuiltinBadge')
                        : t('skillsCustomBadge')}
                  </span>
                </span>
                <button
                  type="button"
                  onClick={(event) => {
                    event.stopPropagation();
                    handleTryItem(item);
                  }}
                  className="inline-flex h-7 items-center gap-1 rounded-full border border-border/25 bg-background px-3 text-[12px] font-medium text-foreground transition hover:border-border hover:bg-primary hover:text-primary-foreground"
                >
                  <span>{t('skillsUseTemplateBtn')}</span>
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              </div>
            </div>
          ))}
        </div>

        {filtered.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/30 py-14 text-center text-[13.5px] text-muted-foreground">
            {source === 'loaded' ? t('skillsEmptySkills') : t('skillsEmptyTemplates')}
          </div>
        ) : null}
      </div>

      {/* Detail Modal */}
      {selectedItem ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
          onClick={() => setSelectedItem(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="skill-detail-title"
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-[600px] space-y-4 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-wider text-muted-foreground">
                  <span>{selectedItem.category}</span>
                  {selectedItem.readOnly ? (
                    <span className="inline-flex items-center gap-1 rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10px] normal-case">
                      <Lock className="h-2.5 w-2.5" />
                      {t('readOnlyBadge')}
                    </span>
                  ) : null}
                </div>
                <h2
                  id="skill-detail-title"
                  className="mt-1 font-serif text-[24px] leading-snug text-foreground"
                >
                  {selectedItem.name}
                </h2>
              </div>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setSelectedItem(null)}
                className="rounded-lg p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-[13.5px] leading-relaxed text-foreground/85">
              {selectedItem.description}
            </p>

            {selectedItem.source === 'loaded' ? (
              <div className="rounded-xl border border-border/20 bg-sidebar/70 px-3.5 py-2.5 text-[12.5px] text-muted-foreground">
                {t('skillsReadOnlyNote')}
              </div>
            ) : null}

            {selectedItem.prompt ? (
              <div>
                <div className="mb-1.5 font-mono text-[11px] uppercase tracking-wider text-muted-foreground">
                  {t('skillsPromptHeading')}
                </div>
                <pre className="max-h-[240px] overflow-y-auto whitespace-pre-wrap rounded-xl border border-border/20 bg-sidebar p-4 font-mono text-[12.5px] text-foreground">
                  {selectedItem.prompt}
                </pre>
              </div>
            ) : null}

            <div className="flex items-center justify-between gap-2 pt-2">
              <div>
                {!selectedItem.readOnly ? (
                  <button
                    type="button"
                    onClick={() => handleDeleteTemplate(selectedItem)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full border border-destructive/35 px-3.5 text-[12.5px] font-medium text-destructive transition hover:bg-destructive hover:text-destructive-foreground"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>{t('skillsDeleteTemplateBtn')}</span>
                  </button>
                ) : null}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setSelectedItem(null)}
                  className="h-9 rounded-full border border-border/30 px-4 text-[13px] text-foreground transition hover:bg-sidebar-accent"
                >
                  {t('close')}
                </button>
                <button
                  type="button"
                  onClick={() => handleTryItem(selectedItem)}
                  className="inline-flex h-9 items-center gap-1.5 rounded-full border border-border bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>{t('skillsTryInNewTask')}</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* Create Prompt Template Modal */}
      {createOpen ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
          onClick={() => setCreateOpen(false)}
        >
          <form
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-template-title"
            onSubmit={(event) => void handleCreateTemplate(event)}
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-[520px] space-y-4 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 id="create-template-title" className="font-serif text-[22px] text-foreground">
                {t('skillsModalTitle')}
              </h2>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setCreateOpen(false)}
                className="rounded-md p-1 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label htmlFor="tpl-name" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {t('skillsModalNameLabel')}
                </label>
                <input
                  id="tpl-name"
                  autoFocus
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13.5px] text-foreground outline-none focus:border-border"
                />
              </div>
              <div>
                <label htmlFor="tpl-cat" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {t('skillsModalCategoryLabel')}
                </label>
                <input
                  id="tpl-cat"
                  value={newCategory}
                  onChange={(event) => setNewCategory(event.target.value)}
                  placeholder={t('skillsCategoryGeneral')}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
                />
              </div>
              <div>
                <label htmlFor="tpl-desc" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {t('skillsModalDescLabel')}
                </label>
                <input
                  id="tpl-desc"
                  value={newDesc}
                  onChange={(event) => setNewDesc(event.target.value)}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                />
              </div>
              <div>
                <label htmlFor="tpl-prompt" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {t('skillsModalPromptLabel')}
                </label>
                <textarea
                  id="tpl-prompt"
                  value={newPrompt}
                  onChange={(event) => setNewPrompt(event.target.value)}
                  rows={5}
                  className="w-full resize-none rounded-lg border border-border/35 bg-background p-2.5 font-mono text-[12.5px] text-foreground outline-none focus:border-border"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="rounded-lg border border-border/30 px-4 py-1.5 text-[13px] text-foreground transition hover:bg-sidebar-accent"
              >
                {t('cancel')}
              </button>
              <button
                type="submit"
                disabled={!newName.trim() || !newPrompt.trim() || savingTemplate}
                className="rounded-lg border border-border bg-primary px-4 py-1.5 text-[13px] font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {t('skillsModalSaveBtn')}
              </button>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}
