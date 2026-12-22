import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { FileText, Folder, Loader2, MessageSquare, Search } from 'lucide-react';
import { fusionClient, type ApiSearchResult } from '../../api/fusionClient';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn, formatShortDate, formatZhShortDate } from '../../lib/utils';

type SearchScope = 'all' | 'task' | 'file' | 'project';

export function SearchCommandModal() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();

  const searchOpen = useUiStore((state) => state.searchOpen);
  const setSearchOpen = useUiStore((state) => state.setSearchOpen);
  const openDockedTab = useUiStore((state) => state.openDockedTab);

  const [query, setQuery] = useState('');
  const [scope, setScope] = useState<SearchScope>('all');
  const [results, setResults] = useState<ApiSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const itemRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const requestSeqRef = useRef(0);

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
      setError(null);
    }
  }, [searchOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    const seq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    const timer = window.setTimeout(() => {
      void fusionClient
        .search(query, scope, 40)
        .then((rows) => {
          if (requestSeqRef.current !== seq) return;
          setResults(rows);
          setActiveIndex(0);
        })
        .catch((err) => {
          if (requestSeqRef.current !== seq) return;
          setResults([]);
          setError(err instanceof Error ? err.message : String(err));
        })
        .finally(() => {
          if (requestSeqRef.current === seq) setLoading(false);
        });
    }, query.trim() ? 160 : 0);
    return () => window.clearTimeout(timer);
  }, [searchOpen, query, scope]);

  useEffect(() => {
    const node = itemRefs.current[activeIndex];
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ block: 'nearest' });
    }
  }, [activeIndex]);

  if (!searchOpen) return null;

  const formatDate = (iso?: string | null) => {
    if (!iso) return '';
    return locale === 'zh' ? formatZhShortDate(iso) : formatShortDate(iso);
  };

  const openResult = (entry: ApiSearchResult) => {
    setSearchOpen(false);
    const encodedProject = encodeURIComponent(entry.project_id);
    if (entry.scope === 'project') {
      navigate(`/app/projects/${encodedProject}`);
      return;
    }
    if (entry.scope === 'task' && entry.session_id) {
      navigate(`/app/projects/${encodedProject}/tasks/${encodeURIComponent(entry.session_id)}`);
      return;
    }
    if (entry.scope === 'file') {
      if (entry.file_kind === 'project_file' || !entry.session_id) {
        navigate(`/app/projects/${encodedProject}`);
        return;
      }
      if (entry.file_kind === 'artifact' && entry.file_id) {
        openDockedTab({
          id: `artifact:${entry.file_id}`,
          kind: 'artifact',
          artifactId: entry.file_id,
          sessionId: entry.session_id,
          title: entry.title,
          path: entry.path || entry.title,
        });
      } else if (entry.file_id) {
        openDockedTab({
          id: `file:${entry.file_id}`,
          kind: 'file',
          fileId: entry.file_id,
          sessionId: entry.session_id,
          title: entry.title,
          path: entry.path || entry.title,
        });
      }
      navigate(`/app/projects/${encodedProject}/tasks/${encodeURIComponent(entry.session_id)}`);
    }
  };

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
          {loading ? (
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
          ) : (
            <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          )}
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
                openResult(results[activeIndex]);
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
          {error ? (
            <div className="py-8 text-center text-[13px] text-destructive">
              {t('searchModalError', { message: error })}
            </div>
          ) : loading && results.length === 0 ? (
            <div className="py-10 text-center text-[13px] text-muted-foreground">
              {t('searchModalLoading')}
            </div>
          ) : (
            results.map((entry, idx) => (
              <button
                key={entry.key}
                ref={(el) => {
                  itemRefs.current[idx] = el;
                }}
                type="button"
                onMouseEnter={() => setActiveIndex(idx)}
                onClick={() => openResult(entry)}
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
                    <div className="truncate text-[11.5px] text-muted-foreground">
                      {entry.match_snippet ||
                        (entry.scope === 'file'
                          ? `${
                              entry.file_kind === 'project_file'
                                ? t('searchFileScopeProjectPrefix')
                                : t('searchFileScopeTaskPrefix')
                            }${entry.context_title ? ` · ${entry.context_title}` : ''} · ${entry.subtitle}`
                          : entry.subtitle)}
                    </div>
                  </div>
                </div>
                <span className="shrink-0 rounded-full border border-border/15 bg-sidebar px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground">
                  {entry.file_kind === 'project_file'
                    ? t('searchFileBadgeProjectDrive')
                    : entry.file_kind === 'artifact'
                      ? t('viewerTabArtifact')
                      : entry.file_kind === 'file'
                        ? t('viewerTabFile')
                        : formatDate(entry.updated_at)}
                </span>
              </button>
            ))
          )}
          {!loading && !error && results.length === 0 ? (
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
