import { type FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowUpRight, BookOpen, Edit3, Loader2, Plus, Search, Sparkles, Trash2, X } from 'lucide-react';
import { SkillMetadata } from '../components/common/SkillMetadata';
import { MarkdownRenderer } from '../components/markdown/MarkdownRenderer';
import { MAX_SELECTED_SKILLS, customSkillId, parseBuiltinGuide, provenanceIssue, searchSkills } from '../lib/skills';
import { BrandLogo } from '../components/common/BrandLogo';
import { fusionClient, type ApiSkillItem } from '../api/fusionClient';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { useEscapeKey } from '../lib/useEscapeKey';
import { cn } from '../lib/utils';

type SkillSource = 'all' | 'builtin_skill' | 'custom_skill' | 'template';

interface HubItem
  extends Pick<
    ApiSkillItem,
    | 'scope'
    | 'version'
    | 'requirements'
    | 'test_status'
    | 'aliases'
    | 'license'
    | 'author'
    | 'provenance'
    | 'provenance_status'
  > {
  id: string;
  rawId: string;
  source: Exclude<SkillSource, 'all'>;
  name: string;
  slug: string;
  category: string;
  description: string;
  content?: string;
  prompt?: string;
  enabled: boolean;
  readOnly: boolean;
  isBuiltinTemplate?: boolean;
  scriptsCount?: number;
  referencesCount?: number;
  assetsCount?: number;
  scripts?: string[];
  references?: string[];
  assets?: string[];
}

function BuiltinGuide({ item, loading }: { item: HubItem; loading: boolean }) {
  const { t } = useI18n();
  if (loading) {
    return (
      <div role="status" className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        {t('commonLoading')}
      </div>
    );
  }
  if (item.enabled && item.content === undefined) return null;

  const body = parseBuiltinGuide(item.content ?? '', item.name);
  const issue = provenanceIssue(item);
  const author = !issue && item.author;
  const license = item.license?.declaration;
  const source = !issue && (item.provenance === 'original' ? t('skillsOriginal') : item.provenance);
  const files = [...(item.scripts ?? []), ...(item.references ?? []), ...(item.assets ?? [])].filter(
    (path) => /^(scripts|references|assets)\//.test(path) && !path.split('/').includes('..'),
  );

  return (
    <>
      <div className="rounded-xl bg-sidebar/70 px-4 py-3">
        <SkillMetadata skill={item} />
        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          {author && (
            <span>
              {t('skillsAuthor')} · {author}
            </span>
          )}
          {source && (
            <span>
              {t('skillsSourceLabel')} · {source}
            </span>
          )}
          {license && (
            <span>
              {t(issue ? 'skillsDeclaredLicense' : 'skillsLicense')} · {license}
            </span>
          )}
        </div>
      </div>

      {body ? (
        <MarkdownRenderer
          content={body}
          staticGuide
          density="preview"
          className="[overflow-wrap:anywhere] [&_ul]:list-disc [&_ol]:list-decimal"
        />
      ) : null}

      {files.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-t border-border/30 pt-3 text-xs text-muted-foreground">
          <span>{t('skillsBundleHeading')}</span>
          {files.map((path) => (
            <code key={path} className="break-all rounded bg-sidebar px-2 py-1">
              {path}
            </code>
          ))}
        </div>
      )}
    </>
  );
}

export function SkillsPage() {
  const owner = useUiStore((state) => state.uiPrefsUserId);
  return <SkillsHub key={owner} />;
}

function SkillsHub() {
  const { t } = useI18n();
  const navigate = useNavigate();

  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const templates = useOmicsStore((state) => state.templates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const createCustomTemplate = useOmicsStore((state) => state.createCustomTemplate);
  const deleteCustomTemplate = useOmicsStore((state) => state.deleteCustomTemplate);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);

  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const [builtinSkills, setBuiltinSkills] = useState<ApiSkillItem[]>([]);
  const [userSkills, setUserSkills] = useState<ApiSkillItem[]>([]);
  const [loadingSkills, setLoadingSkills] = useState(true);
  const [catalogError, setCatalogError] = useState('');
  const [loadFailed, setLoadFailed] = useState(false);

  const scrollRef = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState('');
  const [source, setSource] = useState<SkillSource>('all');
  const [category, setCategory] = useState('__all__');
  const [selectedItem, setSelectedItem] = useState<HubItem | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [createKind, setCreateKind] = useState<'skill' | 'template'>('skill');
  const [editingSkillId, setEditingSkillId] = useState<string | null>(null);

  const [newName, setNewName] = useState('');
  const [newSlug, setNewSlug] = useState('');
  const [newCategory, setNewCategory] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newBody, setNewBody] = useState('');
  const [saving, setSaving] = useState(false);

  useEscapeKey(Boolean(selectedItem), () => setSelectedItem(null));
  useEscapeKey(createOpen, () => setCreateOpen(false));

  useEffect(() => {
    let active = true;
    void fusionClient
      .listSkills()
      .then((res) => {
        if (!active) return;
        setBuiltinSkills(res.builtin_skills);
        setUserSkills(res.user_skills);
        setCatalogError(res.catalog_error ?? '');
      })
      .catch(() => {
        if (active) setLoadFailed(true);
      })
      .finally(() => {
        if (active) setLoadingSkills(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (templates.length === 0) void loadTemplates();
  }, [templates.length, loadTemplates]);

  const hubItems = useMemo<HubItem[]>(() => {
    const builtins: HubItem[] = builtinSkills.map((skill) => ({
      ...skill,
      id: `builtin:${skill.id}`,
      rawId: skill.id,
      source: 'builtin_skill',
      category: skill.category || t('skillsTabBuiltin'),
      description: skill.description || skill.name,
      readOnly: true,
      scriptsCount: skill.scripts_count ?? 0,
      referencesCount: skill.references_count ?? 0,
      assetsCount: skill.assets_count ?? 0,
      scripts: skill.scripts,
      references: skill.references,
      assets: skill.assets,
    }));

    const customs: HubItem[] = userSkills.map((skill) => ({
      id: `custom:${skill.id}`,
      rawId: skill.id,
      source: 'custom_skill',
      name: skill.name,
      slug: skill.slug,
      category: skill.category || t('skillsCustomBadge'),
      description: skill.description || skill.name,
      content: skill.content,
      enabled: skill.enabled,
      readOnly: false,
    }));

    const templateItems: HubItem[] = templates.map((tpl) => ({
      id: `tpl:${tpl.id}`,
      slug: '',
      rawId: tpl.id,
      source: 'template',
      name: tpl.title,
      category: tpl.category || t('skillsCategoryGeneral'),
      description: tpl.description || tpl.prompt,
      prompt: tpl.prompt,
      enabled: true,
      readOnly: tpl.isBuiltin,
      isBuiltinTemplate: tpl.isBuiltin,
    }));

    return [...customs, ...builtins, ...templateItems];
  }, [builtinSkills, userSkills, templates, t]);

  const counts = useMemo(
    () => ({
      all: hubItems.length,
      builtin_skill: hubItems.filter((item) => item.source === 'builtin_skill').length,
      custom_skill: hubItems.filter((item) => item.source === 'custom_skill').length,
      template: hubItems.filter((item) => item.source === 'template').length,
    }),
    [hubItems],
  );

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const item of hubItems) {
      if (item.category && (source === 'all' || item.source === source)) set.add(item.category);
    }
    return [...set];
  }, [hubItems, source]);

  const filtered = useMemo(() => {
    return searchSkills(
      hubItems.filter(
        (item) =>
          (source === 'all' || item.source === source) && (category === '__all__' || item.category === category),
      ),
      query,
    );
  }, [hubItems, source, category, query]);

  const handleOpenDetail = async (item: HubItem) => {
    setSelectedItem(item);
    if (item.source === 'builtin_skill' && item.enabled && !item.content) {
      setLoadingDetail(true);
      try {
        const full = await fusionClient.getBuiltinSkill(item.rawId);
        setSelectedItem((prev) =>
          prev && prev.id === item.id
            ? {
                ...prev,
                content: full.content,
                license: full.license,
                author: full.author,
                provenance: full.provenance,
                provenance_status: full.provenance_status,
                version: full.version,
                scope: full.scope ?? prev.scope,
                requirements: full.requirements ?? prev.requirements,
                test_status: full.test_status,
                scripts: full.scripts ?? prev.scripts,
                references: full.references ?? prev.references,
                assets: full.assets ?? prev.assets,
                scriptsCount: full.scripts_count ?? prev.scriptsCount,
                referencesCount: full.references_count ?? prev.referencesCount,
                assetsCount: full.assets_count ?? prev.assetsCount,
              }
            : prev,
        );
      } catch (err) {
        pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
      } finally {
        setLoadingDetail(false);
      }
    }
  };

  const warnIfSelected = (id: string, reason: 'skillsUnavailable' | 'skillsDisabledLabel') => {
    if (useUiStore.getState().selectedSkills.includes(id)) {
      pushToast(t('skillsPendingIssue', { id, reason: t(reason) }));
    }
  };

  const handleToggleEnabled = async (item: HubItem) => {
    const nextEnabled = !item.enabled;
    try {
      if (item.source === 'builtin_skill') {
        await fusionClient.toggleBuiltinSkill(item.rawId, nextEnabled);
        setBuiltinSkills((prev) =>
          prev.map((entry) => (entry.id === item.rawId ? { ...entry, enabled: nextEnabled } : entry)),
        );
      } else if (item.source === 'custom_skill') {
        const updated = await fusionClient.updateSkill(item.rawId, { enabled: nextEnabled });
        setUserSkills((prev) => prev.map((entry) => (entry.id === item.rawId ? updated : entry)));
      }
      setSelectedItem((prev) => (prev && prev.id === item.id ? { ...prev, enabled: nextEnabled } : prev));
      pushToast(t('skillsToggleSaved'), 'success');
      if (!nextEnabled) {
        warnIfSelected(item.source === 'custom_skill' ? customSkillId(item.slug) : item.rawId, 'skillsDisabledLabel');
      }
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    }
  };

  const handleTryItem = (item: HubItem) => {
    if (!item.enabled) return;
    if (item.source !== 'template') {
      const custom = item.source === 'custom_skill';
      const id = custom ? customSkillId(item.slug) : item.rawId;
      if (!useUiStore.getState().addSelectedSkill(id, custom ? item.rawId : undefined)) {
        pushToast(t('skillsLimit', { count: MAX_SELECTED_SKILLS }), 'error');
        return;
      }
    }
    const prompt = item.prompt?.trim() || `${item.name}: ${item.description}`;
    startNewSession();
    setComposerPrefill(prompt);
    prefillComposer(prompt);
    setSelectedItem(null);
    pushToast(
      t(item.source === 'template' ? 'skillsPrefillToast' : 'skillsSelectedToast', { title: item.name }),
      'success',
    );
    navigate(`/app/projects/${activeProjectId}`);
  };

  const openCreateSkillModal = () => {
    setCreateKind('skill');
    setEditingSkillId(null);
    setNewName('');
    setNewSlug('');
    setNewCategory('');
    setNewDesc('');
    setNewBody('# Skill Title\n\nDescribe the analysis protocol, QC checks, and expected outputs.\n');
    setCreateOpen(true);
  };

  const openEditSkillModal = (item: HubItem) => {
    setSelectedItem(null);
    setCreateKind('skill');
    setEditingSkillId(item.rawId);
    setNewName(item.name);
    setNewSlug(item.slug);
    setNewCategory(item.category);
    setNewDesc(item.description);
    setNewBody(item.content ?? '');
    setCreateOpen(true);
  };

  const openCreateTemplateModal = () => {
    setCreateKind('template');
    setEditingSkillId(null);
    setNewName('');
    setNewSlug('');
    setNewCategory('');
    setNewDesc('');
    setNewBody('');
    setCreateOpen(true);
  };

  const handleDeleteItem = (item: HubItem) => {
    const isSkill = item.source === 'custom_skill';
    openDialog({
      kind: 'confirm',
      title: isSkill ? t('commonDelete') : t('skillsDeleteTemplateBtn'),
      message: isSkill
        ? t('skillsDeleteSkillConfirm', { name: item.name })
        : t('skillsDeleteTemplateConfirm', { title: item.name }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          try {
            if (isSkill) {
              await fusionClient.deleteSkill(item.rawId);
              setUserSkills((prev) => prev.filter((entry) => entry.id !== item.rawId));
              pushToast(t('skillsSkillDeleted'), 'success');
              warnIfSelected(customSkillId(item.slug), 'skillsUnavailable');
            } else {
              await deleteCustomTemplate(item.rawId);
            }
            if (selectedItem?.id === item.id) setSelectedItem(null);
          } catch (err) {
            pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
          }
        })();
      },
    });
  };

  const handleSubmitModal = async (event: FormEvent) => {
    event.preventDefault();
    if (!newName.trim() || !newBody.trim() || saving) return;
    setSaving(true);
    try {
      if (createKind === 'skill') {
        if (editingSkillId) {
          const updated = await fusionClient.updateSkill(editingSkillId, {
            ...(newSlug.trim() ? { slug: newSlug.trim() } : {}),
            name: newName.trim(),
            category: newCategory.trim() || 'Custom',
            description: newDesc.trim(),
            content: newBody.trim(),
          });
          const previous = userSkills.find((entry) => entry.id === editingSkillId);
          if (previous && previous.slug !== updated.slug) {
            warnIfSelected(customSkillId(previous.slug), 'skillsUnavailable');
          }
          setUserSkills((prev) => prev.map((entry) => (entry.id === editingSkillId ? updated : entry)));
        } else {
          const created = await fusionClient.createSkill({
            ...(newSlug.trim() ? { slug: newSlug.trim() } : {}),
            name: newName.trim(),
            category: newCategory.trim() || 'Custom',
            description: newDesc.trim(),
            content: newBody.trim(),
            enabled: true,
          });
          setUserSkills((prev) => [created, ...prev]);
        }
        pushToast(t('skillsSkillSaved'), 'success');
        setCreateOpen(false);
      } else {
        const created = await createCustomTemplate({
          title: newName.trim(),
          description: newDesc.trim(),
          category: newCategory.trim() || undefined,
          prompt: newBody.trim(),
        });
        if (created) setCreateOpen(false);
      }
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    } finally {
      setSaving(false);
    }
  };

  const sourcePills: Array<[SkillSource, string, number]> = [
    ['all', t('skillsSourceAll'), counts.all],
    ['builtin_skill', t('skillsTabBuiltin'), counts.builtin_skill],
    ['custom_skill', t('skillsTabCustomSkills'), counts.custom_skill],
    ['template', t('skillsTabTemplates'), counts.template],
  ];

  return (
    <div ref={scrollRef} className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1240px] space-y-6 px-6 py-7 sm:px-8">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
              {t('skillsTabBuiltin')} · {t('skillsTabCustomSkills')} · {t('skillsTabTemplates')}
            </div>
            <h1 className="mt-0.5 font-serif text-[32px] leading-tight text-foreground">{t('skillsTitle')}</h1>
            <p className="mt-1 max-w-2xl text-[13.5px] leading-relaxed text-muted-foreground">
              {t('skillsSubtitle')}{' '}
              <a
                href="https://github.com/zhyzhaogit/omics-assistant/blob/main/docs/skill-coverage.tsv"
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary underline underline-offset-2"
              >
                {t('skillsCoverageLink')}
              </a>
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={openCreateTemplateModal}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border border-border/35 bg-card px-4 text-[13px] font-medium text-foreground transition hover:border-border"
            >
              <Plus className="h-4 w-4" />
              <span>{t('skillsNewTemplateBtn')}</span>
            </button>
            <button
              type="button"
              onClick={openCreateSkillModal}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full border border-border bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95"
            >
              <Plus className="h-4 w-4" />
              <span>{t('skillsNewSkillBtn')}</span>
            </button>
          </div>
        </div>

        {/* Search */}
        <div className="sticky top-0 z-10 bg-background py-2">
          <Search className="absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <input
            value={query}
            aria-label={t('skillsSearchPlaceholder')}
            onChange={(event) => {
              setQuery(event.target.value);
              if (scrollRef.current) scrollRef.current.scrollTop = 0;
            }}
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
                aria-pressed={source === key}
                onClick={() => {
                  setSource(key);
                  setCategory('__all__');
                }}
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
            aria-label={t('skillsModalCategoryLabel')}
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
          {loadingSkills ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" /> : null}
        </div>

        {catalogError && <p role="alert">{t('skillsCatalogError', { message: catalogError })}</p>}
        {loadFailed && <p role="alert">{t('skillsLoadFailed')}</p>}

        {/* 3-Column Card Grid */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((item) => (
            <div
              key={item.id}
              onClick={() => void handleOpenDetail(item)}
              className={cn(
                'group flex min-h-[208px] cursor-pointer flex-col justify-between gap-4 rounded-2xl border bg-card p-5 transition-all hover:border-border',
                item.enabled ? 'border-border/20' : 'border-dashed border-border/30 opacity-70',
              )}
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate font-serif text-[19px] leading-snug text-foreground">{item.name}</h3>
                    <div className="mt-1 font-mono text-[10px] uppercase tracking-[0.06em] text-muted-foreground">
                      {item.category}
                    </div>
                  </div>
                  {item.source === 'builtin_skill' || item.source === 'custom_skill' ? (
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        void handleToggleEnabled(item);
                      }}
                      className={cn(
                        'shrink-0 rounded-full px-2.5 py-0.5 text-[10.5px] font-medium transition',
                        item.enabled
                          ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
                          : 'bg-sidebar text-muted-foreground',
                      )}
                    >
                      {item.enabled ? t('skillsEnabledLabel') : t('skillsDisabledLabel')}
                    </button>
                  ) : (
                    <span className="shrink-0 rounded-full bg-accent px-2 py-0.5 text-[10.5px] font-medium text-foreground">
                      {item.isBuiltinTemplate ? t('skillsBuiltinBadge') : t('skillsCustomBadge')}
                    </span>
                  )}
                </div>
                <p className="mt-3 line-clamp-3 text-[13px] leading-relaxed text-foreground/80">{item.description}</p>
                {item.source === 'builtin_skill' && <SkillMetadata skill={item} />}
                {(item.scriptsCount ?? 0) > 0 || (item.referencesCount ?? 0) > 0 || (item.assetsCount ?? 0) > 0 ? (
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 font-mono text-[10.5px] text-muted-foreground">
                    {(item.scriptsCount ?? 0) > 0 ? (
                      <span className="rounded bg-sidebar px-1.5 py-0.5">
                        {t('skillsBundleScripts', { count: item.scriptsCount ?? 0 })}
                      </span>
                    ) : null}
                    {(item.referencesCount ?? 0) > 0 ? (
                      <span className="rounded bg-sidebar px-1.5 py-0.5">
                        {t('skillsBundleReferences', { count: item.referencesCount ?? 0 })}
                      </span>
                    ) : null}
                    {(item.assetsCount ?? 0) > 0 ? (
                      <span className="rounded bg-sidebar px-1.5 py-0.5">
                        {t('skillsBundleAssets', { count: item.assetsCount ?? 0 })}
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </div>

              <div className="flex items-center justify-between gap-2 pt-1">
                <span className="inline-flex items-center gap-1.5 text-[12px] text-muted-foreground">
                  {item.source === 'builtin_skill' ? (
                    <BookOpen className="h-3.5 w-3.5" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span>
                    {item.source === 'builtin_skill'
                      ? t('skillsTabBuiltin')
                      : item.source === 'custom_skill'
                        ? t('skillsTabCustomSkills')
                        : t('skillsTabTemplates')}
                  </span>
                </span>
                <button
                  type="button"
                  onClick={(event) => {
                    event.stopPropagation();
                    handleTryItem(item);
                  }}
                  disabled={!item.enabled}
                  title={item.enabled ? undefined : t('skillsEnableFirst')}
                  className="inline-flex h-7 items-center gap-1 rounded-full border border-border/25 bg-background px-3 text-[12px] font-medium text-foreground transition hover:border-border hover:bg-primary hover:text-primary-foreground"
                >
                  <span>{t(item.enabled ? 'skillsUseTemplateBtn' : 'skillsEnableFirst')}</span>
                  <ArrowUpRight className="h-3 w-3" />
                </button>
              </div>
            </div>
          ))}
        </div>

        {!loadingSkills && !loadFailed && filtered.length === 0 ? (
          <div className="rounded-xl border border-dashed border-border/30 py-14 text-center text-[13.5px] text-muted-foreground">
            {t('skillsNoMatches')}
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
            className="flex max-h-[90vh] w-full max-w-[760px] flex-col rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
          >
            <div className="flex items-start justify-between gap-3 px-5 pt-5 sm:px-6">
              <div className="min-w-0 break-words">
                <div className="flex flex-wrap items-center gap-x-2 font-mono text-[10.5px] tracking-wider text-muted-foreground">
                  <span>{selectedItem.category}</span>
                  {selectedItem.slug ? <span>· {selectedItem.slug}</span> : null}
                </div>
                <h2 id="skill-detail-title" className="mt-1 font-serif text-[24px] leading-snug text-foreground">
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

            <div className="min-h-0 space-y-4 overflow-y-auto overscroll-contain px-5 py-4 sm:px-6">
              <p className="break-words text-[13.5px] leading-relaxed text-foreground/85">{selectedItem.description}</p>
              {selectedItem.source === 'builtin_skill' ? (
                <BuiltinGuide item={selectedItem} loading={loadingDetail} />
              ) : selectedItem.content || selectedItem.prompt ? (
                <pre className="whitespace-pre-wrap break-words rounded-xl border border-border/20 bg-sidebar p-4 font-mono text-[12px] text-foreground">
                  {selectedItem.content || selectedItem.prompt}
                </pre>
              ) : null}
            </div>

            <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-border/30 px-5 py-4 sm:px-6">
              <div className="flex items-center gap-2">
                {selectedItem.source === 'custom_skill' ? (
                  <>
                    <button
                      type="button"
                      onClick={() => openEditSkillModal(selectedItem)}
                      className="inline-flex h-9 items-center gap-1.5 rounded-full border border-border/35 px-3.5 text-[12.5px] font-medium text-foreground hover:bg-sidebar-accent"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                      <span>{t('skillsEditSkillBtn')}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteItem(selectedItem)}
                      className="inline-flex h-9 items-center gap-1.5 rounded-full border border-destructive/35 px-3.5 text-[12.5px] font-medium text-destructive transition hover:bg-destructive hover:text-destructive-foreground"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      <span>{t('commonDelete')}</span>
                    </button>
                  </>
                ) : selectedItem.source === 'template' && !selectedItem.readOnly ? (
                  <button
                    type="button"
                    onClick={() => handleDeleteItem(selectedItem)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full border border-destructive/35 px-3.5 text-[12.5px] font-medium text-destructive transition hover:bg-destructive hover:text-destructive-foreground"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>{t('skillsDeleteTemplateBtn')}</span>
                  </button>
                ) : null}
              </div>
              <div className="flex items-center gap-2">
                {selectedItem.source === 'builtin_skill' || selectedItem.source === 'custom_skill' ? (
                  <button
                    type="button"
                    onClick={() => void handleToggleEnabled(selectedItem)}
                    className="h-9 rounded-full border border-border/30 px-4 text-[13px] text-foreground transition hover:bg-sidebar-accent"
                  >
                    {t(selectedItem.enabled ? 'skillsDisableAction' : 'skillsEnableAction')}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => handleTryItem(selectedItem)}
                  disabled={!selectedItem.enabled}
                  title={selectedItem.enabled ? undefined : t('skillsEnableFirst')}
                  className="inline-flex h-9 items-center gap-1.5 rounded-full border border-border bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>{t(selectedItem.enabled ? 'skillsTryInNewTask' : 'skillsEnableFirst')}</span>
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {/* Create / Edit Modal */}
      {createOpen ? (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
          onClick={() => setCreateOpen(false)}
        >
          <form
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-skill-title"
            onSubmit={(event) => void handleSubmitModal(event)}
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-[580px] space-y-4 rounded-2xl border border-border bg-popover p-6 text-popover-foreground shadow-2xl"
          >
            <div className="flex items-center justify-between gap-2">
              <h2 id="create-skill-title" className="font-serif text-[22px] text-foreground">
                {createKind === 'skill'
                  ? editingSkillId
                    ? t('skillsEditSkillBtn')
                    : t('skillsNewSkillBtn')
                  : t('skillsModalTitle')}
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
                <label htmlFor="hub-name" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {t('skillsModalNameLabel')}
                </label>
                <input
                  id="hub-name"
                  autoFocus
                  value={newName}
                  onChange={(event) => setNewName(event.target.value)}
                  className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13.5px] text-foreground outline-none focus:border-border"
                />
              </div>
              {createKind === 'skill' ? (
                <div>
                  <label htmlFor="hub-slug" className="mb-1 block text-[12.5px] font-medium text-foreground">
                    {t('skillsSkillSlugLabel')}
                  </label>
                  <input
                    id="hub-slug"
                    value={newSlug}
                    onChange={(event) => setNewSlug(event.target.value)}
                    placeholder="my-custom-skill"
                    className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 font-mono text-[12.5px] text-foreground outline-none focus:border-border"
                  />
                </div>
              ) : null}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="hub-cat" className="mb-1 block text-[12.5px] font-medium text-foreground">
                    {t('skillsModalCategoryLabel')}
                  </label>
                  <input
                    id="hub-cat"
                    value={newCategory}
                    onChange={(event) => setNewCategory(event.target.value)}
                    placeholder={t('skillsCategoryGeneral')}
                    className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                  />
                </div>
                <div>
                  <label htmlFor="hub-desc" className="mb-1 block text-[12.5px] font-medium text-foreground">
                    {t('skillsModalDescLabel')}
                  </label>
                  <input
                    id="hub-desc"
                    value={newDesc}
                    onChange={(event) => setNewDesc(event.target.value)}
                    className="h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13px] text-foreground outline-none focus:border-border"
                  />
                </div>
              </div>
              <div>
                <label htmlFor="hub-body" className="mb-1 block text-[12.5px] font-medium text-foreground">
                  {createKind === 'skill' ? t('skillsSkillContentLabel') : t('skillsModalPromptLabel')}
                </label>
                <textarea
                  id="hub-body"
                  value={newBody}
                  onChange={(event) => setNewBody(event.target.value)}
                  rows={8}
                  className="w-full resize-y rounded-lg border border-border/35 bg-background p-2.5 font-mono text-[12.5px] text-foreground outline-none focus:border-border"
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
                disabled={!newName.trim() || !newBody.trim() || saving}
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
