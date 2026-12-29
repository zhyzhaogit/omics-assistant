import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { useLocation, useMatch, useNavigate } from 'react-router-dom';
import {
  AtSign,
  Check,
  ChevronDown,
  ChevronRight,
  Circle,
  Copy,
  FileImage,
  FileSpreadsheet,
  FileText,
  LayoutGrid,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Search,
  Settings,
  SlidersHorizontal,
  Trash2,
  Upload,
} from 'lucide-react';
import { isTaskRouteReady } from '../../store/slices/runtimeContext';
import { useOmicsStore, type Artifact } from '../../store/useOmicsStore';
import { getArtifactRunLabels } from '../../store/reducers/artifactReducer';
import { fusionClient } from '../../api/fusionClient';
import { useUiStore } from '../../store/uiStore';
import { type I18nKey, type Locale, useI18n } from '../../i18n';
import { cn, truncateMiddle } from '../../lib/utils';

export const OMICS_CHIP_MIME = 'application/omics-chip';

export interface DraggedOmicsChip {
  kind: 'task' | 'file' | 'artifact';
  id: string;
  name: string;
  path: string;
  previewKind?: string;
}

interface SidebarTask {
  id: string;
  project_id?: string | null;
  title?: string | null;
  message_count?: number;
  updated_at?: string;
  latest_run_status?: string | null;
}

type SessionIndicatorStatus = 'running' | 'awaiting_approval' | 'completed' | 'failed' | 'stopped' | 'idle';
type TaskSortBy = 'newest' | 'oldest' | 'alpha';
type TaskFilterBy = 'all' | 'running' | 'awaiting_approval' | 'completed' | 'failed';

export interface ProjectSidebarProps {
  inDrawer?: boolean;
  onNavigate?: () => void;
}

function resolveSessionIndicatorStatus(
  task: SidebarTask,
  options: {
    isActive: boolean;
    isStreaming: boolean;
    planApprovalStatus: string;
  },
): SessionIndicatorStatus {
  if (options.isActive && options.planApprovalStatus === 'pending') {
    return 'awaiting_approval';
  }
  if (options.isActive && options.isStreaming) {
    return 'running';
  }
  const raw = (task.latest_run_status ?? '').trim().toLowerCase();
  if (raw === 'running' || raw === 'queued' || raw === 'in_progress') {
    return 'running';
  }
  if (raw === 'awaiting_approval' || raw === 'pending_approval') {
    return 'awaiting_approval';
  }
  if (raw === 'failed' || raw === 'error') {
    return 'failed';
  }
  if (raw === 'cancelled' || raw === 'canceled') {
    return 'stopped';
  }
  if (raw === 'completed' || raw === 'succeeded' || raw === 'success') {
    return 'completed';
  }
  return 'idle';
}

function formatSidebarTaskTitle(task: SidebarTask, fallback: string): string {
  const saved = task.title?.trim();
  return saved || fallback;
}

function formatTaskDate(updatedAt: string | undefined, locale: Locale): string {
  if (!updatedAt) return '';
  const date = new Date(updatedAt);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', {
    month: 'short',
    day: 'numeric',
  });
}

function formatTaskMeta(
  task: SidebarTask,
  locale: Locale,
  t: (key: I18nKey, values?: Record<string, string | number>) => string,
  liveMessageCount?: number,
): string {
  const messageCount =
    typeof liveMessageCount === 'number'
      ? Math.max(task.message_count ?? 0, liveMessageCount)
      : (task.message_count ?? 0);
  const messageLabel = `${messageCount} ${t(messageCount === 1 ? 'message' : 'messages')}`;
  const dateLabel = formatTaskDate(task.updated_at, locale);
  return dateLabel ? `${messageLabel} · ${dateLabel}` : messageLabel;
}

function DriveFileIcon({ artifact }: { artifact: Artifact }) {
  const lower = (artifact.filename || artifact.path || '').toLowerCase();
  const kind = (artifact.previewKind || '').toLowerCase();
  if (artifact.type === 'image' || kind === 'image') {
    return <FileImage className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />;
  }
  if (kind === 'table' || lower.endsWith('.csv') || lower.endsWith('.tsv') || lower.endsWith('.xlsx')) {
    return <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />;
  }
  return <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />;
}

export function ProjectSidebar({ inDrawer = false, onNavigate }: ProjectSidebarProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const taskRoute = useMatch('/app/projects/:projectId/tasks/:taskId');
  const driveReady = useOmicsStore((state) =>
    isTaskRouteReady(state, taskRoute?.params.projectId, taskRoute?.params.taskId),
  );
  const { locale, t } = useI18n();

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const switchProject = useOmicsStore((state) => state.switchProject);
  const sessions = useOmicsStore((state) => state.sessions);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const liveActiveMessageCount = useOmicsStore((state) => {
    let count = 0;
    for (const msg of state.messages) {
      if (!msg.isPending || msg.content.trim().length > 0) count += 1;
    }
    return count;
  });
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const planApproval = useOmicsStore((state) => state.planApproval);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const renameSession = useOmicsStore((state) => state.renameSession);
  const deleteSession = useOmicsStore((state) => state.deleteSession);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const deleteCloudFile = useOmicsStore((state) => state.deleteCloudFile);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);

  const sidebarCollapsed = useUiStore((state) => state.sidebarCollapsed);
  const setSidebarCollapsed = useUiStore((state) => state.setSidebarCollapsed);
  const setSearchOpen = useUiStore((state) => state.setSearchOpen);
  const setCreateProjectOpen = useUiStore((state) => state.setCreateProjectOpen);
  const setProjectSettingsId = useUiStore((state) => state.setProjectSettingsId);
  const openDockedTab = useUiStore((state) => state.openDockedTab);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const [projMenuOpen, setProjMenuOpen] = useState(false);
  const [tasksOpen, setTasksOpen] = useState(true);
  const [driveOpen, setDriveOpen] = useState(true);
  const [driveTab, setDriveTab] = useState<'uploads' | 'results'>('uploads');
  const [driveSearchOpen, setDriveSearchOpen] = useState(false);
  const [driveQuery, setDriveQuery] = useState('');
  const [propsOpen, setPropsOpen] = useState(false);
  const [sortBy, setSortBy] = useState<TaskSortBy>('newest');
  const [filterBy, setFilterBy] = useState<TaskFilterBy>('all');
  const [taskMenuId, setTaskMenuId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState('');

  const fileInputRef = useRef<HTMLInputElement>(null);
  const projMenuRef = useRef<HTMLDivElement>(null);
  const propsRef = useRef<HTMLDivElement>(null);
  const taskMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setProjMenuOpen(false);
    setTaskMenuId(null);
  }, [activeProjectId]);

  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (projMenuRef.current && !projMenuRef.current.contains(target)) {
        setProjMenuOpen(false);
      }
      if (propsRef.current && !propsRef.current.contains(target)) {
        setPropsOpen(false);
      }
      if (taskMenuRef.current && !taskMenuRef.current.contains(target)) {
        setTaskMenuId(null);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setProjMenuOpen(false);
        setPropsOpen(false);
        setTaskMenuId(null);
      }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, []);

  const currentProject = projects.find((project) => project.id === activeProjectId) ?? projects[0] ?? null;
  const effectiveProjectId = currentProject?.id || activeProjectId;
  const activeTaskId = location.pathname.match(/\/tasks\/([^/]+)/)?.[1] ?? activeSessionId;

  const visibleSessions = useMemo(() => {
    const items = (sessions as SidebarTask[]).map((task) => ({
      task,
      status: resolveSessionIndicatorStatus(task, {
        isActive: activeSessionId === task.id,
        isStreaming,
        planApprovalStatus: planApproval.status,
      }),
    }));
    const filtered = filterBy === 'all' ? items : items.filter((item) => item.status === filterBy);
    filtered.sort((a, b) => {
      if (sortBy === 'oldest') {
        return (a.task.updated_at ?? '').localeCompare(b.task.updated_at ?? '');
      }
      if (sortBy === 'alpha') {
        const titleA = formatSidebarTaskTitle(a.task, t('untitledTask'));
        const titleB = formatSidebarTaskTitle(b.task, t('untitledTask'));
        return titleA.localeCompare(titleB);
      }
      return (b.task.updated_at ?? '').localeCompare(a.task.updated_at ?? '');
    });
    return filtered;
  }, [sessions, activeSessionId, isStreaming, planApproval.status, filterBy, sortBy, t]);

  const runLabels = useMemo(() => getArtifactRunLabels(artifacts), [artifacts]);
  const visibleDriveFiles = useMemo(() => {
    const source = driveTab === 'uploads' ? cloudFiles : artifacts;
    const query = driveQuery.trim().toLowerCase();
    if (!query) return source;
    return source.filter((item) => item.filename.toLowerCase().includes(query));
  }, [cloudFiles, artifacts, driveTab, driveQuery]);

  if (sidebarCollapsed && !inDrawer) {
    return (
      <div className="flex h-full w-10 shrink-0 flex-col items-center bg-sidebar pt-3 oa-border-r">
        <button
          type="button"
          aria-label={t('sidebarExpandAria')}
          title={t('railExpandSidebar')}
          onClick={() => setSidebarCollapsed(false)}
          className="rounded-md p-1.5 text-foreground/75 transition-colors hover:bg-sidebar-accent hover:text-foreground"
        >
          <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    );
  }

  const handleRenameSubmit = async (task: SidebarTask) => {
    const nextTitle = renameText.trim();
    setRenamingId(null);
    const currentTitle = formatSidebarTaskTitle(task, t('untitledTask'));
    if (nextTitle && nextTitle !== currentTitle) {
      await renameSession(task.id, nextTitle);
    }
  };

  const handleDuplicateTask = async (task: SidebarTask) => {
    setTaskMenuId(null);
    try {
      const copy = await fusionClient.duplicateSession(task.id);
      const targetProj = copy.project_id || effectiveProjectId;
      useOmicsStore.setState((state) => ({
        sessions: [
          {
            id: copy.id,
            title: copy.title || copy.id,
            project_id: targetProj,
            updated_at: copy.updated_at,
            created_at: copy.created_at,
          },
          ...state.sessions.filter((item) => item.id !== copy.id),
        ],
      }));
      pushToast(t('taskDuplicateSuccess'), 'success');
      navigate(`/app/projects/${targetProj}/tasks/${copy.id}`);
      onNavigate?.();
    } catch (err) {
      pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
    }
  };

  const handleDeleteTask = (task: SidebarTask) => {
    const title = formatSidebarTaskTitle(task, t('untitledTask'));
    setTaskMenuId(null);
    openDialog({
      kind: 'confirm',
      title: t('deleteTaskAria', { title }),
      message: t('deleteTaskConfirm', { title }),
      destructive: true,
      onConfirm: () => {
        void deleteSession(task.id).then(() => {
          const current = useOmicsStore.getState();
          if (
            taskRoute?.params.taskId === task.id &&
            effectiveProjectId === current.activeProjectId &&
            !current.activeSessionId &&
            !current.sessions.some((session) => session.id === task.id)
          ) {
            navigate(`/app/projects/${effectiveProjectId}`);
            onNavigate?.();
          }
        });
      },
    });
  };

  const handleUploadChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    const ok = await uploadCloudFiles(files);
    if (ok) {
      pushToast(t('toastUploaded', { count: files.length }), 'success');
    } else {
      pushToast(t('toastUploadFailed'), 'error');
    }
  };

  const handleDeleteDriveFile = (file: Artifact) => {
    openDialog({
      kind: 'confirm',
      title: t('deleteFileAria', { title: file.filename }),
      message: t('deleteFileConfirm', { title: file.filename }),
      destructive: true,
      onConfirm: () => {
        if (useOmicsStore.getState().activeSessionId !== activeSessionId) return;
        void deleteCloudFile(file.id).then((ok) => {
          if (ok) {
            pushToast(t('toastFileDeleted', { title: file.filename }), 'success');
          } else {
            pushToast(t('toastFileDeleteFailed', { title: file.filename }), 'error');
          }
        });
      },
    });
  };

  const handleOpenDriveItem = (item: Artifact) => {
    const path = item.path || item.filename;
    if (driveTab === 'uploads') {
      openDockedTab({
        id: `file:${item.id}`,
        kind: 'file',
        fileId: item.id,
        title: item.filename,
        path,
      });
    } else {
      openDockedTab({
        id: `artifact:${item.id}`,
        kind: 'artifact',
        sessionId: activeSessionId ?? undefined,
        artifactId: item.id,
        title: item.filename,
        path,
      });
    }
    const taskRouteId = location.pathname.match(/\/tasks\/([^/]+)/)?.[1];
    if (activeSessionId && effectiveProjectId && taskRouteId !== activeSessionId) {
      navigate(`/app/projects/${effectiveProjectId}/tasks/${activeSessionId}`);
    }
    onNavigate?.();
  };

  const statusLabelFor = (status: SessionIndicatorStatus): string => {
    if (status === 'running') return t('statusRunning');
    if (status === 'awaiting_approval') return t('statusAwaitingApproval');
    if (status === 'failed') return t('statusFailed');
    if (status === 'stopped') return t('statusStopped');
    if (status === 'completed') return t('allTasksFilterCompleted');
    return '';
  };

  return (
    <aside className="flex h-full w-[261px] shrink-0 select-none flex-col bg-sidebar text-[14px] text-sidebar-foreground oa-border-r">
      {/* Project Header */}
      <div className="flex items-center justify-between gap-1 px-3 pb-2.5 pt-3">
        <div ref={projMenuRef} className="relative min-w-0 flex-1">
          <button
            type="button"
            data-testid="workspace-switcher-trigger"
            aria-label={t('sidebarSelectProjectAria')}
            aria-expanded={projMenuOpen}
            onClick={() => setProjMenuOpen((prev) => !prev)}
            className="flex w-full items-center justify-between gap-2 rounded-md px-1 py-0.5 text-left transition-colors hover:bg-sidebar-accent/70"
          >
            <div className="min-w-0">
              <div className="font-mono text-[10px] uppercase leading-tight tracking-[0.06em] text-muted-foreground">
                {t('sidebarProjectBadge')}
              </div>
              <div className="truncate font-serif text-[19px] leading-[1.25] text-foreground">
                {currentProject?.title || t('projects')}
              </div>
            </div>
            <ChevronDown className="mt-3 h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>

          {projMenuOpen ? (
            <div
              data-testid="workspace-switcher-menu"
              className="oa-box absolute left-0 top-full z-50 mt-1 w-60 rounded-lg bg-popover py-1.5 text-[13px] text-popover-foreground shadow-lg"
            >
              {projects.length === 0 ? (
                <div className="px-3 py-2 text-[12px] text-muted-foreground">{t('sidebarEmptyProjects')}</div>
              ) : (
                <div className="max-h-56 overflow-y-auto">
                  {projects.map((project) => {
                    const isDefault =
                      project.id === 'biomni-general-biology' ||
                      /^biomni-general-biology-[0-9a-f]{12}$/.test(project.id);
                    const isCurrent = project.id === effectiveProjectId;
                    return (
                      <button
                        key={project.id}
                        type="button"
                        onClick={async () => {
                          setProjMenuOpen(false);
                          await switchProject(project.id);
                          navigate(`/app/projects/${project.id}`);
                          onNavigate?.();
                        }}
                        className={cn(
                          'flex w-full items-center justify-between px-3 py-2 text-left transition-colors hover:bg-sidebar-accent',
                          isCurrent && 'bg-accent/70 font-medium text-accent-foreground',
                        )}
                      >
                        <span className="truncate">
                          {project.title}
                          {isDefault ? (
                            <span className="ml-1 font-normal text-muted-foreground">({t('sidebarDefaultBadge')})</span>
                          ) : null}
                        </span>
                        {isCurrent ? <Check className="h-3.5 w-3.5 shrink-0" aria-hidden="true" /> : null}
                      </button>
                    );
                  })}
                </div>
              )}

              <div className="my-1 border-t border-border/15" />

              {effectiveProjectId ? (
                <button
                  type="button"
                  onClick={() => {
                    setProjMenuOpen(false);
                    navigate(`/app/projects/${effectiveProjectId}/tasks`);
                    onNavigate?.();
                  }}
                  className="flex w-full items-center gap-2 px-3 py-2 text-left transition-colors hover:bg-sidebar-accent"
                >
                  <LayoutGrid className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                  <span>{t('sidebarAllTasks')}</span>
                </button>
              ) : null}

              <button
                type="button"
                aria-label={t('newProjectAria')}
                onClick={() => {
                  setProjMenuOpen(false);
                  setCreateProjectOpen(true);
                  onNavigate?.();
                }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left font-medium transition-colors hover:bg-sidebar-accent"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t('sidebarNewProject')}</span>
              </button>
            </div>
          ) : null}
        </div>

        <button
          type="button"
          aria-label={t('sidebarProjectSettings')}
          title={t('sidebarProjectSettings')}
          disabled={!effectiveProjectId}
          onClick={() => {
            if (!effectiveProjectId) return;
            setProjectSettingsId(effectiveProjectId);
            onNavigate?.();
          }}
          className="rounded-md p-1.5 text-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-foreground disabled:opacity-40"
        >
          <Settings className="h-[15px] w-[15px]" strokeWidth={1.7} aria-hidden="true" />
        </button>

        {!inDrawer ? (
          <button
            type="button"
            aria-label={t('sidebarCollapseAria')}
            title={t('railCollapseSidebar')}
            onClick={() => setSidebarCollapsed(true)}
            className="rounded-md p-1.5 text-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-foreground"
          >
            <PanelLeftClose className="h-[15px] w-[15px]" strokeWidth={1.7} aria-hidden="true" />
          </button>
        ) : null}
      </div>

      {/* Search trigger */}
      <div className="px-3 pb-3">
        <button
          type="button"
          onClick={() => {
            setSearchOpen(true);
            onNavigate?.();
          }}
          className="flex h-9 w-full items-center justify-between rounded-lg border border-transparent bg-sidebar-accent/70 px-3 text-[13px] text-muted-foreground transition-colors hover:border-border/20 hover:bg-sidebar-accent hover:text-foreground"
        >
          <span className="flex items-center gap-2">
            <Search className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t('commonSearch')}</span>
          </span>
          <kbd className="font-mono text-[10.5px] text-muted-foreground/75">Ctrl+K</kbd>
        </button>
      </div>

      {/* Tasks Section */}
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center justify-between px-3 py-1.5 oa-section-underline">
          <button
            type="button"
            onClick={() => setTasksOpen((prev) => !prev)}
            className="flex items-center gap-1.5 text-[13px] font-medium text-foreground"
          >
            {tasksOpen ? (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{t('tasks')}</span>
          </button>

          <div className="flex items-center gap-1">
            <div ref={propsRef} className="relative">
              <button
                type="button"
                aria-label={t('sidebarTaskPropsAria')}
                title={t('sidebarTaskPropsAria')}
                aria-expanded={propsOpen}
                onClick={() => setPropsOpen((prev) => !prev)}
                className="rounded p-1 text-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-foreground"
              >
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              {propsOpen ? (
                <div className="oa-box absolute right-0 top-full z-50 mt-1 w-44 rounded-lg bg-popover p-1.5 text-[12px] text-popover-foreground shadow-lg">
                  <div className="px-2 py-1 font-mono text-[10px] uppercase text-muted-foreground">
                    {t('sidebarSortLabel')}
                  </div>
                  {(
                    [
                      ['newest', 'sidebarSortNewest'],
                      ['oldest', 'sidebarSortOldest'],
                      ['alpha', 'sidebarSortAlpha'],
                    ] as const
                  ).map(([val, labelKey]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setSortBy(val)}
                      className="flex w-full items-center justify-between rounded px-2 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
                    >
                      <span>{t(labelKey)}</span>
                      {sortBy === val ? <Check className="h-3 w-3 shrink-0" aria-hidden="true" /> : null}
                    </button>
                  ))}

                  <div className="my-1 border-t border-border/15" />

                  <div className="px-2 py-1 font-mono text-[10px] uppercase text-muted-foreground">
                    {t('sidebarFilterLabel')}
                  </div>
                  {(
                    [
                      ['all', 'allTasksFilterAll'],
                      ['running', 'allTasksFilterRunning'],
                      ['awaiting_approval', 'allTasksFilterAwaiting'],
                      ['completed', 'allTasksFilterCompleted'],
                      ['failed', 'allTasksFilterFailed'],
                    ] as const
                  ).map(([val, labelKey]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setFilterBy(val)}
                      className="flex w-full items-center justify-between rounded px-2 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
                    >
                      <span>{t(labelKey)}</span>
                      {filterBy === val ? <Check className="h-3 w-3 shrink-0" aria-hidden="true" /> : null}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            <button
              type="button"
              aria-label={t('allTasksNewTask')}
              onClick={() => {
                startNewSession();
                if (effectiveProjectId) {
                  navigate(`/app/projects/${effectiveProjectId}`);
                }
                onNavigate?.();
              }}
              className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[12.5px] font-medium text-foreground transition-colors hover:bg-sidebar-accent"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t('newTask')}</span>
            </button>

            <button
              type="button"
              aria-label={t('sidebarAllTasks')}
              title={t('sidebarAllTasks')}
              onClick={() => {
                if (effectiveProjectId) {
                  navigate(`/app/projects/${effectiveProjectId}/tasks`);
                  onNavigate?.();
                }
              }}
              className="rounded p-1 text-foreground/70 transition-colors hover:bg-sidebar-accent hover:text-foreground"
            >
              <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </div>
        </div>

        {tasksOpen ? (
          <ul id="session-list" className="flex-1 space-y-0.5 overflow-y-auto px-1.5 py-1.5">
            {visibleSessions.map(({ task, status }) => {
              const displayTitle = formatSidebarTaskTitle(task, t('untitledTask'));
              const isActive = task.id === activeTaskId;
              const targetProjectId = task.project_id || effectiveProjectId;
              const metaText = formatTaskMeta(
                task,
                locale,
                t,
                activeSessionId === task.id ? liveActiveMessageCount : undefined,
              );
              const dateLabel = formatTaskDate(task.updated_at, locale);
              const statusTitle = statusLabelFor(status);

              return (
                <li
                  key={task.id}
                  draggable={renamingId !== task.id}
                  onDragStart={(event) => {
                    const chip: DraggedOmicsChip = {
                      kind: 'task',
                      id: task.id,
                      name: displayTitle,
                      path: `task://${task.id}`,
                      previewKind: 'task',
                    };
                    event.dataTransfer.setData(OMICS_CHIP_MIME, JSON.stringify(chip));
                    event.dataTransfer.effectAllowed = 'copy';
                  }}
                  onClick={() => {
                    if (renamingId === task.id) return;
                    if (targetProjectId) {
                      navigate(`/app/projects/${targetProjectId}/tasks/${task.id}`);
                      onNavigate?.();
                    }
                  }}
                  title={`${displayTitle}\n${metaText}`}
                  className={cn(
                    'group relative flex cursor-pointer items-center gap-2 rounded-md px-2 py-[7px] text-[13px] transition-colors',
                    isActive
                      ? 'bg-accent font-medium text-foreground'
                      : 'text-foreground/85 hover:bg-sidebar-accent/80',
                  )}
                >
                  {status === 'running' ? (
                    <span
                      data-testid="session-status-dot"
                      data-status="running"
                      title={statusTitle}
                      aria-label={statusTitle}
                      className="h-2.5 w-2.5 shrink-0 animate-spin rounded-full border-2 border-foreground border-t-transparent"
                    />
                  ) : status === 'awaiting_approval' ? (
                    <span
                      data-testid="session-status-dot"
                      data-status="awaiting_approval"
                      title={statusTitle}
                      aria-label={statusTitle}
                      className="mx-[1px] h-2 w-2 shrink-0 rounded-full bg-amber-500"
                    />
                  ) : status === 'failed' ? (
                    <span
                      data-testid="session-status-dot"
                      data-status="failed"
                      title={statusTitle}
                      aria-label={statusTitle}
                      className="mx-[1px] h-2 w-2 shrink-0 rounded-full bg-destructive"
                    />
                  ) : status === 'stopped' ? (
                    <span
                      data-testid="session-status-dot"
                      data-status="stopped"
                      title={statusTitle}
                      aria-label={statusTitle}
                      className="mx-[1px] h-2 w-2 shrink-0 rounded-full bg-amber-500/80"
                    />
                  ) : (
                    <Circle
                      className="h-2.5 w-2.5 shrink-0 text-muted-foreground/60"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                  )}

                  {renamingId === task.id ? (
                    <input
                      autoFocus
                      data-testid="inline-session-rename-input"
                      value={renameText}
                      onChange={(event) => setRenameText(event.target.value)}
                      onBlur={() => void handleRenameSubmit(task)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') {
                          event.preventDefault();
                          void handleRenameSubmit(task);
                        } else if (event.key === 'Escape') {
                          event.preventDefault();
                          setRenamingId(null);
                        }
                      }}
                      onClick={(event) => event.stopPropagation()}
                      className="min-w-0 flex-1 rounded border border-border bg-background px-1.5 py-0.5 text-[12.5px] text-foreground outline-none focus:ring-1 focus:ring-ring"
                    />
                  ) : (
                    <span className="min-w-0 flex-1 truncate">{truncateMiddle(displayTitle, 22)}</span>
                  )}

                  {renamingId !== task.id ? (
                    <span className="shrink-0 font-mono text-[10.5px] text-muted-foreground group-focus-within:hidden group-hover:hidden [@media(hover:none)]:hidden">
                      {dateLabel}
                    </span>
                  ) : null}

                  {renamingId !== task.id ? (
                    <button
                      type="button"
                      aria-label={t('sidebarTaskMenuAria')}
                      onClick={(event) => {
                        event.stopPropagation();
                        setTaskMenuId((prev) => (prev === task.id ? null : task.id));
                      }}
                      className="hidden shrink-0 rounded p-0.5 text-foreground/75 hover:bg-background/70 group-focus-within:flex group-hover:flex [@media(hover:none)]:flex"
                    >
                      <MoreHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  ) : null}

                  {taskMenuId === task.id ? (
                    <div
                      ref={taskMenuRef}
                      onClick={(event) => event.stopPropagation()}
                      className="oa-box absolute right-1 top-full z-50 mt-0.5 w-40 rounded-lg bg-popover py-1 text-[12px] text-popover-foreground shadow-lg"
                    >
                      <button
                        type="button"
                        aria-label={t('renameTaskAria', { title: displayTitle })}
                        onClick={() => {
                          setTaskMenuId(null);
                          setRenamingId(task.id);
                          setRenameText(displayTitle);
                        }}
                        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
                      >
                        <Pencil className="h-3 w-3" aria-hidden="true" />
                        <span>{t('commonRename')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setTaskMenuId(null);
                          addArtifactAnchor({
                            id: `task:${task.id}`,
                            name: displayTitle,
                            path: `task://${task.id}`,
                            kind: 'task',
                          });
                          pushToast(t('sidebarReferencedToast', { title: displayTitle }), 'info');
                        }}
                        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
                      >
                        <AtSign className="h-3 w-3" aria-hidden="true" />
                        <span>{t('sidebarReferenceAt')}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDuplicateTask(task)}
                        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left transition-colors hover:bg-sidebar-accent"
                      >
                        <Copy className="h-3 w-3" aria-hidden="true" />
                        <span>{t('taskDuplicate')}</span>
                      </button>
                      <button
                        type="button"
                        aria-label={t('deleteTaskAria', { title: displayTitle })}
                        onClick={() => handleDeleteTask(task)}
                        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-destructive transition-colors hover:bg-destructive/10"
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                        <span>{t('commonDelete')}</span>
                      </button>
                    </div>
                  ) : null}
                </li>
              );
            })}

            {visibleSessions.length === 0 ? (
              <li className="px-3 py-6 text-center text-[12px] text-muted-foreground">
                {filterBy !== 'all' ? t('noMatchingTasks') : t('sidebarNoTasks')}
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>

      {/* Drive Section */}
      <div
        className={cn('flex flex-col border-t border-border/20', driveOpen ? 'max-h-[38%] min-h-[180px]' : 'shrink-0')}
      >
        <div className="flex items-center justify-between px-3 py-2 oa-section-underline">
          <button
            type="button"
            onClick={() => setDriveOpen((prev) => !prev)}
            className="flex items-center gap-1.5 text-[13px] font-medium text-foreground"
          >
            {driveOpen ? (
              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{t('sidebarDriveLabel')}</span>
          </button>

          <div className="flex items-center gap-1">
            <button
              type="button"
              aria-label={t('sidebarDriveSearchAria')}
              title={t('sidebarDriveSearchAria')}
              onClick={() => setDriveSearchOpen((prev) => !prev)}
              className="rounded p-1 text-foreground/75 transition-colors hover:bg-sidebar-accent hover:text-foreground"
            >
              <Search className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
            <input
              disabled={!driveReady}
              id="file-upload-input"
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={(event) => void handleUploadChange(event)}
            />
            <button
              type="button"
              aria-label={t('upload')}
              disabled={!driveReady}
              onClick={() => fileInputRef.current?.click()}
              className="flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[12.5px] font-medium text-foreground transition-colors hover:bg-sidebar-accent"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t('upload')}</span>
            </button>
          </div>
        </div>

        {driveOpen && driveReady ? (
          <div className="flex min-h-0 flex-1 flex-col">
            {driveSearchOpen ? (
              <div className="px-2.5 pt-2">
                <input
                  autoFocus
                  value={driveQuery}
                  onChange={(event) => setDriveQuery(event.target.value)}
                  placeholder={t('sidebarDriveFilterPlaceholder')}
                  className="h-7 w-full rounded border border-border/30 bg-background px-2 text-[12px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
                />
              </div>
            ) : null}

            <div className="flex items-center gap-1 px-2.5 pb-1 pt-2">
              <button
                type="button"
                onClick={() => setDriveTab('uploads')}
                className={cn(
                  'rounded px-2 py-1 text-[11.5px] transition-colors',
                  driveTab === 'uploads'
                    ? 'bg-sidebar-accent font-medium text-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {t('sidebarDriveUploads')}
                {cloudFiles.length > 0 ? (
                  <span className="ml-1 font-mono text-[10px] opacity-75">{cloudFiles.length}</span>
                ) : null}
              </button>
              <button
                type="button"
                onClick={() => setDriveTab('results')}
                className={cn(
                  'rounded px-2 py-1 text-[11.5px] transition-colors',
                  driveTab === 'results'
                    ? 'bg-sidebar-accent font-medium text-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {t('sidebarDriveResults')}
                {artifacts.length > 0 ? (
                  <span className="ml-1 font-mono text-[10px] opacity-75">{artifacts.length}</span>
                ) : null}
              </button>
            </div>

            <div className="flex-1 space-y-0.5 overflow-y-auto px-1.5 pb-2">
              {visibleDriveFiles.map((item) => {
                const path = item.path || item.filename;
                const label = driveTab === 'results' ? runLabels.get(item.id) : undefined;
                return (
                  <div
                    key={item.id}
                    draggable
                    onDragStart={(event) => {
                      const chip: DraggedOmicsChip = {
                        kind: driveTab === 'uploads' ? 'file' : 'artifact',
                        id: item.id,
                        name: item.filename,
                        path,
                        previewKind: item.previewKind || item.type,
                      };
                      event.dataTransfer.setData(OMICS_CHIP_MIME, JSON.stringify(chip));
                      event.dataTransfer.effectAllowed = 'copy';
                    }}
                    className="group flex items-center gap-2 rounded-md pr-2 text-[12.5px] transition-colors hover:bg-sidebar-accent"
                  >
                    <button
                      type="button"
                      onClick={() => handleOpenDriveItem(item)}
                      title={label?.title ?? path}
                      aria-label={t('previewArtifactAria', { title: label?.name ?? item.filename })}
                      className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-md py-1.5 pl-2 text-left"
                    >
                      <DriveFileIcon artifact={item} />
                      <span className="min-w-0 flex-1 text-foreground/85">
                        <span className="block truncate">{truncateMiddle(item.filename, 19)}</span>
                        {label ? (
                          <span title={label.runId} className="block font-mono text-[10.5px] text-muted-foreground">
                            {label.tag}
                          </span>
                        ) : null}
                      </span>
                      <span className="shrink-0 font-mono text-[10.5px] text-muted-foreground group-hover:hidden">
                        {item.size}
                      </span>
                    </button>
                    {driveTab === 'uploads' ? (
                      <button
                        type="button"
                        aria-label={t('deleteFileAria', { title: item.filename })}
                        onClick={(event) => {
                          event.stopPropagation();
                          handleDeleteDriveFile(item);
                        }}
                        className="hidden shrink-0 rounded p-0.5 text-destructive hover:bg-destructive/10 group-focus-within:flex group-hover:flex"
                      >
                        <Trash2 className="h-3 w-3" aria-hidden="true" />
                      </button>
                    ) : null}
                  </div>
                );
              })}

              {visibleDriveFiles.length === 0 ? (
                <div className="flex flex-col items-center gap-1 px-3 py-4 text-center text-[11.5px] text-muted-foreground">
                  <Upload className="h-4 w-4 opacity-50" aria-hidden="true" />
                  <span>{t('sidebarDriveEmpty')}</span>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    </aside>
  );
}
