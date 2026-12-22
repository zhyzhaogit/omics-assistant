import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileText, Folder, MessageSquare, Search } from 'lucide-react';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn, formatShortDate, formatZhShortDate } from '../../lib/utils';

type SearchScope = 'all' | 'task' | 'file' | 'project';

interface SearchEntry {
  key: string;
  scope: Exclude<SearchScope, 'all'>;
  title: string;
  subtitle: string;
  dateLabel?: string;
  onOpen: () => void;
}

export function SearchCommandModal() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();

  const searchOpen = useUiStore((state) => state.searchOpen);
  const setSearchOpen = useUiStore((state) => state.setSearchOpen);
  const openDockedTab = useUiStore((state) => state.openDockedTab);

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const sessions = useOmicsStore((state) => state.sessions);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const artifacts = useOmicsStore((state) => state.artifacts);

  const [query, setQuery] = useState('');
  const [scope, setScope] = useState<SearchScope>('all');
  const [activeIndex, setActiveIndex] = useState(0);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setSearchOpen(!useUiStore.getState().searchOpen);
      } else if (event.key === 'Escape' && useUiStore.getState().searchOpen) {
        event.stopPropagation();
        setSearchOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [setSearchOpen]);

  useEffect(() => {
    if (searchOpen) {
      setQuery('');
      setActiveIndex(0);
    }
  }, [searchOpen]);

  const formatDate = (iso?: string) => {
    if (!iso) return '';
    return locale === 'zh' ? formatZhShortDate(iso) : formatShortDate(iso);
  };

  const results = useMemo<SearchEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const entries: SearchEntry[] = [];

    if (scope === 'all' || scope === 'task') {
      for (const session of sessions) {
        const title = session.title?.trim() || t('untitledTask');
        const subtitle = session.id;
        if (q && !title.toLowerCase().includes(q) && !subtitle.toLowerCase().includes(q)) continue;
        const pid = session.project_id || activeProjectId;
        entries.push({
          key: `task_${session.id}`,
          scope: 'task',
          title,
          subtitle: session.latest_run_status ? `${subtitle} · ${session.latest_run_status}` : subtitle,
          dateLabel: formatDate(session.updated_at || session.created_at),
          onOpen: () => {
            setSearchOpen(false);
            navigate(`/app/projects/${pid}/tasks/${session.id}`);
          },
        });
      }
    }

    if ((scope === 'all' || scope === 'file') && activeSessionId) {
      for (const file of cloudFiles) {
        const path = file.path || file.filename;
        if (q && !file.filename.toLowerCase().includes(q) && !path.toLowerCase().includes(q)) continue;
        entries.push({
          key: `file_${file.id}`,
          scope: 'file',
          title: file.filename,
          subtitle: path,
          dateLabel: t('viewerTabFile'),
          onOpen: () => {
            setSearchOpen(false);
            navigate(`/app/projects/${activeProjectId}/tasks/${activeSessionId}`);
            openDockedTab({
              id: `file:${file.id}`,
              kind: 'file',
              fileId: file.id,
              title: file.filename,
              path,
            });
          },
        });
      }
      for (const artifact of artifacts) {
        const path = artifact.path || artifact.filename;
        if (q && !artifact.filename.toLowerCase().includes(q) && !path.toLowerCase().includes(q)) continue;
        entries.push({
          key: `artifact_${artifact.id}`,
          scope: 'file',
          title: artifact.filename,
          subtitle: path,
          dateLabel: t('viewerTabArtifact'),
          onOpen: () => {
            setSearchOpen(false);
            navigate(`/app/projects/${activeProjectId}/tasks/${activeSessionId}`);
            openDockedTab({
              id: `artifact:${artifact.id}`,
              kind: 'artifact',
              artifactId: artifact.id,
              title: artifact.filename,
              path,
            });
          },
        });
      }
    }

    if (scope === 'all' || scope === 'project') {
      for (const project of projects) {
        const desc = project.description || '';
        if (q && !project.title.toLowerCase().includes(q) && !desc.toLowerCase().includes(q)) continue;
        entries.push({
          key: `project_${project.id}`,
          scope: 'project',
          title: project.title,
          subtitle: desc || project.id,
          onOpen: () => {
            setSearchOpen(false);
            navigate(`/app/projects/${project.id}`);
          },
        });
      }
    }

    return entries;
  }, [
    query,
    scope,
    sessions,
    cloudFiles,
    artifacts,
    projects,
    activeProjectId,
    activeSessionId,
    locale,
    t,
    navigate,
    openDockedTab,
    setSearchOpen,
  ]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, scope]);

  useEffect(() => {
    const node = itemRefs.current[activeIndex];
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ block: 'nearest' });
    }
  }, [activeIndex]);

  if (!searchOpen) return null;

  const scopes: Array<[SearchScope, string]> = [
    ['all', t('searchModalScopeAll')],
    ['task', t('searchModalScopeTasks')],
    ['file', t('searchModalScopeFiles')],
    ['project', t('searchModalScopeProjects')],
  ];

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center bg-black/35 px-4 pt-[12vh] backdrop-blur-[1px]"
      onClick={() => setSearchOpen(false)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('searchModalTitle')}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-[620px] overflow-hidden rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
      >
        <div className="flex items-center gap-2.5 border-b border-border/15 px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            autoFocus
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'ArrowDown') {
                event.preventDefault();
                setActiveIndex((index) => (results.length > 0 ? Math.min(results.length - 1, index + 1) : 0));
              } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                setActiveIndex((index) => Math.max(0, index - 1));
              } else if (event.key === 'Enter' && results[activeIndex]) {
                event.preventDefault();
                results[activeIndex].onOpen();
              }
            }}
            placeholder={t('searchModalPlaceholder')}
            className="flex-1 bg-transparent text-[14px] text-foreground placeholder:text-muted-foreground outline-none"
          />
          <button
            type="button"
            aria-label={t('searchModalCloseAria')}
            onClick={() => setSearchOpen(false)}
            className="rounded bg-sidebar px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
          >
            esc
          </button>
        </div>

        <div className="flex items-center gap-1.5 border-b border-border/10 px-4 py-2">
          {scopes.map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setScope(key)}
              className={cn(
                'rounded-full px-2.5 py-1 text-[12px] transition-colors',
                scope === key
                  ? 'bg-primary font-medium text-primary-foreground'
                  : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
              )}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="max-h-[340px] overflow-y-auto p-2">
          {results.map((entry, idx) => (
            <button
              key={entry.key}
              ref={(el) => {
                itemRefs.current[idx] = el;
              }}
              type="button"
              onMouseEnter={() => setActiveIndex(idx)}
              onClick={entry.onOpen}
              className={cn(
                'flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2.5 text-left transition-colors',
                idx === activeIndex ? 'bg-accent/75' : 'hover:bg-sidebar-accent/70',
              )}
            >
              <div className="flex min-w-0 items-center gap-2.5">
                {entry.scope === 'task' ? (
                  <MessageSquare className="h-4 w-4 shrink-0 text-muted-foreground" />
                ) : entry.scope === 'file' ? (
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                ) : (
                  <Folder className="h-4 w-4 shrink-0 text-muted-foreground" />
                )}
                <div className="min-w-0">
                  <div className="truncate text-[13.5px] font-medium text-foreground">{entry.title}</div>
                  <div className="truncate text-[11.5px] text-muted-foreground">{entry.subtitle}</div>
                </div>
              </div>
              {entry.dateLabel ? (
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                  {entry.dateLabel}
                </span>
              ) : null}
            </button>
          ))}
          {results.length === 0 ? (
            <div className="py-10 text-center text-[13px] text-muted-foreground">
              {t('searchModalNoResults')}
            </div>
          ) : null}
        </div>

        <div className="flex items-center justify-between border-t border-border/15 bg-sidebar/60 px-4 py-2 text-[11.5px] text-muted-foreground">
          <span>{t('searchModalHint')}</span>
          <span className="font-mono">{t('searchModalCount', { count: results.length })}</span>
        </div>
      </div>
    </div>
  );
}
