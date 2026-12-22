import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Circle,
  Clock,
  Pencil,
  Plus,
  Search,
  Share2,
  Square,
  Trash2,
} from 'lucide-react';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { cn, formatShortDate, formatZhShortDate } from '../lib/utils';

type TaskFilter = 'all' | 'running' | 'awaiting_approval' | 'completed' | 'failed' | 'stopped';

function normalizeTaskStatus(raw?: string | null): Exclude<TaskFilter, 'all'> {
  const s = (raw ?? '').trim().toLowerCase();
  if (s === 'running' || s === 'in_progress' || s === 'queued' || s === 'pending') return 'running';
  if (s === 'awaiting_approval' || s === 'pending_approval') return 'awaiting_approval';
  if (s === 'failed' || s === 'error') return 'failed';
  if (s === 'cancelled' || s === 'canceled' || s === 'stopped') return 'stopped';
  return 'completed';
}

export function AllTasksPage() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();
  const { projectId } = useParams<{ projectId: string }>();

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const sessions = useOmicsStore((state) => state.sessions);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const switchProject = useOmicsStore((state) => state.switchProject);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const renameSession = useOmicsStore((state) => state.renameSession);
  const deleteSession = useOmicsStore((state) => state.deleteSession);

  const openDialog = useUiStore((state) => state.openDialog);
  const setShareSessionId = useUiStore((state) => state.setShareSessionId);

  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<TaskFilter>('all');

  const hasLoadedActiveProject = projects.some((project) => project.id === activeProjectId);

  useEffect(() => {
    if (!projectId || isLoading || projects.length === 0) return;
    if (projects.some((project) => project.id === projectId)) {
      if (projectId !== activeProjectId) {
        void switchProject(projectId);
      }
      return;
    }
    const fallbackId = hasLoadedActiveProject ? activeProjectId : projects[0]?.id;
    if (fallbackId) {
      navigate(`/app/projects/${encodeURIComponent(fallbackId)}/tasks`, { replace: true });
    }
  }, [projectId, activeProjectId, isLoading, projects, hasLoadedActiveProject, switchProject, navigate]);

  const currentProject =
    projects.find((p) => p.id === projectId) ??
    projects.find((p) => p.id === activeProjectId) ??
    projects[0];
  const resolvedProjectId = currentProject?.id || activeProjectId;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return sessions.filter((session) => {
      const normalized = normalizeTaskStatus(session.latest_run_status);
      if (statusFilter !== 'all' && normalized !== statusFilter) return false;
      if (!q) return true;
      const title = (session.title ?? '').toLowerCase();
      return title.includes(q) || session.id.toLowerCase().includes(q);
    });
  }, [sessions, query, statusFilter]);

  const filterTabs: Array<[TaskFilter, string]> = [
    ['all', t('allTasksFilterAll')],
    ['running', t('allTasksFilterRunning')],
    ['awaiting_approval', t('allTasksFilterAwaiting')],
    ['completed', t('allTasksFilterCompleted')],
    ['failed', t('allTasksFilterFailed')],
    ['stopped', t('allTasksFilterStopped')],
  ];

  const renderStatus = (raw?: string | null) => {
    const status = normalizeTaskStatus(raw);
    if (status === 'running') {
      return (
        <span className="inline-flex items-center gap-1.5 text-foreground">
          <span className="h-2.5 w-2.5 animate-spin rounded-full border-2 border-foreground border-t-transparent" />
          <span>{t('allTasksFilterRunning')}</span>
        </span>
      );
    }
    if (status === 'awaiting_approval') {
      return (
        <span className="inline-flex items-center gap-1.5 text-amber-700 dark:text-amber-400">
          <Clock className="h-3.5 w-3.5" />
          <span>{t('allTasksFilterAwaiting')}</span>
        </span>
      );
    }
    if (status === 'failed') {
      return (
        <span className="inline-flex items-center gap-1.5 text-destructive">
          <AlertCircle className="h-3.5 w-3.5" />
          <span>{t('allTasksFilterFailed')}</span>
        </span>
      );
    }
    if (status === 'stopped') {
      return (
        <span className="inline-flex items-center gap-1.5 text-muted-foreground">
          <Square className="h-3 w-3" />
          <span>{t('allTasksFilterStopped')}</span>
        </span>
      );
    }
    if (!raw) {
      return (
        <span className="inline-flex items-center gap-1.5 text-muted-foreground">
          <Circle className="h-3 w-3" />
          <span>{t('statusIdle')}</span>
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
        <CheckCircle2 className="h-3.5 w-3.5" />
        <span>{t('allTasksFilterCompleted')}</span>
      </span>
    );
  };

  const formatDate = (iso?: string) => {
    if (!iso) return '—';
    return locale === 'zh' ? formatZhShortDate(iso) : formatShortDate(iso);
  };

  const handleRename = (sessionId: string, currentTitle: string) => {
    openDialog({
      kind: 'prompt',
      title: t('allTasksRenameTooltip'),
      defaultValue: currentTitle,
      confirmLabel: t('save'),
      onConfirm: (nextTitle) => {
        if (nextTitle?.trim()) {
          void renameSession(sessionId, nextTitle.trim());
        }
      },
    });
  };

  const handleDelete = (sessionId: string, title: string) => {
    openDialog({
      kind: 'confirm',
      title: t('allTasksDeleteTooltip'),
      message: t('deleteTaskConfirm', { title }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void deleteSession(sessionId);
      },
    });
  };

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto max-w-[1040px] space-y-6 px-6 py-8 sm:px-8">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
              {currentProject?.title || t('projects')}
            </div>
            <h1 className="mt-0.5 font-serif text-[30px] leading-tight text-foreground">
              {t('allTasksTitle')}
            </h1>
            <p className="mt-1 text-[13.5px] text-muted-foreground">{t('allTasksSubtitle')}</p>
          </div>
          <button
            type="button"
            onClick={() => {
              startNewSession();
              navigate(`/app/projects/${resolvedProjectId}`);
            }}
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-primary px-4 text-[13px] font-medium text-primary-foreground transition hover:brightness-95"
          >
            <Plus className="h-4 w-4" />
            <span>{t('allTasksNewTask')}</span>
          </button>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative min-w-[220px] max-w-md flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('allTasksSearchPlaceholder')}
              className="h-9 w-full rounded-lg border border-border/30 bg-card pl-9 pr-3 text-[13.5px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
            />
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {filterTabs.map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setStatusFilter(key)}
                className={cn(
                  'rounded-full border px-3 py-1 text-[12.5px] transition-colors',
                  statusFilter === key
                    ? 'border-border bg-accent font-medium text-foreground'
                    : 'border-border/20 text-muted-foreground hover:text-foreground',
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center justify-between text-[12px] text-muted-foreground">
          <span className="font-mono">{t('allTasksCountSummary', { count: filtered.length })}</span>
          {query || statusFilter !== 'all' ? (
            <button
              type="button"
              onClick={() => {
                setQuery('');
                setStatusFilter('all');
              }}
              className="underline underline-offset-4 hover:text-foreground"
            >
              {t('allTasksClearFilters')}
            </button>
          ) : null}
        </div>

        <div className="oa-box overflow-x-auto rounded-xl bg-card">
          <table className="w-full min-w-[700px] text-[13.5px]">
            <thead className="border-b border-border/25 bg-sidebar">
              <tr>
                <th className="px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColTitle')}
                </th>
                <th className="w-32 px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColStatus')}
                </th>
                <th className="w-20 px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColMessages')}
                </th>
                <th className="w-20 px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColFiles')}
                </th>
                <th className="w-20 px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColArtifacts')}
                </th>
                <th className="w-24 px-4 py-2.5 text-left font-medium text-muted-foreground">
                  {t('allTasksColUpdated')}
                </th>
                <th className="w-36 px-4 py-2.5 text-right font-medium text-muted-foreground">
                  {t('allTasksColActions')}
                </th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((session) => {
                const title = session.title?.trim() || t('untitledTask');
                const pid = session.project_id || resolvedProjectId;
                return (
                  <tr
                    key={session.id}
                    onClick={() => navigate(`/app/projects/${pid}/tasks/${session.id}`)}
                    className="cursor-pointer border-b border-border/10 transition-colors last:border-b-0 hover:bg-accent/25"
                  >
                    <td className="max-w-[300px] truncate px-4 py-3 font-medium text-foreground">
                      {title}
                    </td>
                    <td className="px-4 py-3 text-[12.5px]">
                      {renderStatus(session.latest_run_status)}
                    </td>
                    <td className="px-4 py-3 font-mono text-[12.5px] text-muted-foreground">
                      {session.message_count ?? 0}
                    </td>
                    <td className="px-4 py-3 font-mono text-[12.5px] text-muted-foreground">
                      {session.file_count ?? 0}
                    </td>
                    <td className="px-4 py-3 font-mono text-[12.5px] text-muted-foreground">
                      {session.artifact_count ?? 0}
                    </td>
                    <td className="px-4 py-3 text-[12.5px] text-muted-foreground">
                      {formatDate(session.updated_at || session.created_at)}
                    </td>
                    <td
                      className="px-4 py-3 text-right"
                      onClick={(event) => event.stopPropagation()}
                    >
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          title={t('allTasksShareTooltip')}
                          aria-label={t('allTasksShareTooltip')}
                          onClick={() => setShareSessionId(session.id)}
                          className="rounded p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                        >
                          <Share2 className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title={t('allTasksRenameTooltip')}
                          aria-label={t('renameTaskAria', { title })}
                          onClick={() => handleRename(session.id, title)}
                          className="rounded p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title={t('allTasksDeleteTooltip')}
                          aria-label={t('deleteTaskAria', { title })}
                          onClick={() => handleDelete(session.id, title)}
                          className="rounded p-1.5 text-muted-foreground transition hover:bg-destructive/10 hover:text-destructive"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          title={t('allTasksOpenTooltip')}
                          aria-label={t('allTasksOpenTooltip')}
                          onClick={() => navigate(`/app/projects/${pid}/tasks/${session.id}`)}
                          className="rounded p-1.5 text-foreground transition hover:bg-sidebar-accent"
                        >
                          <ArrowRight className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center">
                    <div className="text-[13.5px] font-medium text-foreground">
                      {t('allTasksEmpty')}
                    </div>
                    {query || statusFilter !== 'all' ? (
                      <div className="mt-1.5 text-[12.5px] text-muted-foreground">
                        {t('allTasksEmptyFilterHint')}
                      </div>
                    ) : null}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
