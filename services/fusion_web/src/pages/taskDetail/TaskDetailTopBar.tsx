import { type RefObject } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Ban,
  Check,
  Copy,
  GitFork,
  Loader2,
  Package,
  PanelRight,
  Pencil,
  Share2,
  SlidersHorizontal,
} from 'lucide-react';
import type { SessionTelemetry } from '../../store/useOmicsStore';
import type { LayoutConfig } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';
import { formatCompactTokens } from './turnUtils';

export interface TaskDetailTopBarProps {
  resolvedProjectId: string;
  activeProjectId: string;
  activeProjectTitle?: string;
  activeSessionId: string;
  sessionTitle: string;
  editingTitle: boolean;
  setEditingTitle: (editing: boolean) => void;
  titleDraft: string;
  setTitleDraft: (draft: string) => void;
  titleInputRef: RefObject<HTMLInputElement | null>;
  onCommitTitleEdit: () => void;
  parentSessionId: string | null;
  forkedFromMessageIndex: number | null;
  duplicating: boolean;
  onDuplicateTask: () => void;
  onShareSession: (sessionId: string) => void;
  layoutMenuRef: RefObject<HTMLDivElement | null>;
  layoutMenuOpen: boolean;
  setLayoutMenuOpen: (updater: boolean | ((prev: boolean) => boolean)) => void;
  layoutConfig: LayoutConfig;
  onToggleLayoutPanel: (key: keyof LayoutConfig) => void;
  runPillState: 'running' | 'awaiting_approval' | 'stopped' | 'failed' | 'idle';
  elapsedLabel: string | null;
  modelName: string;
  liveStepCount: number;
  telemetry: SessionTelemetry;
  contextPercent: number | null;
  onOpenPackages: () => void;
  isMobileWorkspaceOpen: boolean;
  onToggleMobileWorkspace: () => void;
}

export function TaskDetailTopBar({
  resolvedProjectId,
  activeProjectId,
  activeProjectTitle,
  activeSessionId,
  sessionTitle,
  editingTitle,
  setEditingTitle,
  titleDraft,
  setTitleDraft,
  titleInputRef,
  onCommitTitleEdit,
  parentSessionId,
  forkedFromMessageIndex,
  duplicating,
  onDuplicateTask,
  onShareSession,
  layoutMenuRef,
  layoutMenuOpen,
  setLayoutMenuOpen,
  layoutConfig,
  onToggleLayoutPanel,
  runPillState,
  elapsedLabel,
  modelName,
  liveStepCount,
  telemetry,
  contextPercent,
  onOpenPackages,
  onToggleMobileWorkspace,
}: TaskDetailTopBarProps) {
  const navigate = useNavigate();
  const { t } = useI18n();

  return (
    <header className="oa-border-b flex h-[46px] shrink-0 items-center justify-between gap-2 bg-background px-3 sm:px-4">
      {/* Left: Project Breadcrumb + Editable Title + Share + Layout */}
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <button
          type="button"
          onClick={() => navigate(`/app/projects/${resolvedProjectId}`)}
          className="shrink-0 truncate max-w-[140px] text-[13px] text-muted-foreground hover:text-foreground cursor-pointer"
        >
          {activeProjectTitle ?? t('sidebarTitle')}
        </button>
        <span className="shrink-0 text-muted-foreground/60">/</span>

        {editingTitle ? (
          <div className="flex min-w-0 items-center gap-1">
            <input
              ref={titleInputRef}
              value={titleDraft}
              onChange={(e) => setTitleDraft(e.target.value)}
              onBlur={onCommitTitleEdit}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  onCommitTitleEdit();
                } else if (e.key === 'Escape') {
                  e.preventDefault();
                  setEditingTitle(false);
                }
              }}
              className="h-7 min-w-[140px] max-w-[280px] rounded border border-border bg-card px-2 text-[13px] font-medium text-foreground outline-none"
            />
            <button
              type="button"
              onMouseDown={(e) => e.preventDefault()}
              onClick={onCommitTitleEdit}
              className="rounded p-1 text-emerald-600 hover:bg-sidebar-accent cursor-pointer"
            >
              <Check className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : (
          <button
            type="button"
            title={t('taskDetailEditTitleHint')}
            onClick={() => {
              if (!activeSessionId) return;
              setTitleDraft(sessionTitle);
              setEditingTitle(true);
            }}
            className="group flex min-w-0 items-center gap-1 text-[13px] font-medium text-foreground hover:underline underline-offset-4 cursor-pointer"
          >
            <span className="truncate max-w-[240px] lg:max-w-[320px]">{sessionTitle}</span>
            <Pencil className="h-3 w-3 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
          </button>
        )}

        <div className="ml-1 hidden shrink-0 items-center gap-0.5 sm:flex">
          {parentSessionId ? (
            <button
              type="button"
              onClick={() => navigate(`/app/projects/${activeProjectId}/tasks/${parentSessionId}`)}
              className="inline-flex h-6 items-center gap-1 rounded-full border border-border/25 bg-sidebar px-2 font-mono text-[10.5px] text-muted-foreground hover:text-foreground cursor-pointer"
              title={parentSessionId}
            >
              {forkedFromMessageIndex !== null ? (
                <GitFork className="h-3 w-3" />
              ) : (
                <Copy className="h-3 w-3" />
              )}
              <span>
                {forkedFromMessageIndex !== null
                  ? t('taskForkedFromBadge')
                  : t('taskCopiedFromBadge')}
              </span>
            </button>
          ) : null}

          <button
            type="button"
            disabled={!activeSessionId || duplicating}
            title={t('taskDuplicate')}
            onClick={onDuplicateTask}
            className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
          >
            {duplicating ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Copy className="h-3.5 w-3.5" />
            )}
          </button>

          <button
            type="button"
            disabled={!activeSessionId}
            title={t('taskDetailShareReplay')}
            onClick={() => activeSessionId && onShareSession(activeSessionId)}
            className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
          >
            <Share2 className="h-3.5 w-3.5" />
            <span className="hidden md:inline">{t('taskDetailShare')}</span>
          </button>

          <div ref={layoutMenuRef} className="relative">
            <button
              type="button"
              aria-expanded={layoutMenuOpen}
              onClick={() => setLayoutMenuOpen((v) => !v)}
              className="inline-flex h-7 items-center gap-1 rounded-md px-2 text-[12px] text-foreground/85 hover:bg-sidebar-accent cursor-pointer"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              <span className="hidden md:inline">{t('taskDetailLayout')}</span>
            </button>
            {layoutMenuOpen ? (
              <div className="absolute left-0 top-full z-50 mt-1 w-44 rounded-xl border border-border bg-popover p-1.5 text-[12px] text-popover-foreground shadow-xl">
                <div className="px-2 py-1 font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                  {t('inspectorCustomizeLayout')}
                </div>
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
                    onClick={() => onToggleLayoutPanel(key)}
                    className="flex w-full items-center justify-between rounded-md px-2 py-1.5 hover:bg-sidebar-accent cursor-pointer"
                  >
                    <span>{label}</span>
                    {layoutConfig[key] ? <Check className="h-3.5 w-3.5 text-foreground" /> : null}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {/* Right: Status Pill + Elapsed + Telemetry + Packages + Mobile Inspector Toggle */}
      <div className="flex shrink-0 items-center gap-1.5">
        <span
          data-testid="workspace-run-status-pill"
          data-status={runPillState}
          className={cn(
            'inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium',
            runPillState === 'running'
              ? 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300'
              : runPillState === 'awaiting_approval'
                ? 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                : runPillState === 'stopped'
                  ? 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                  : runPillState === 'failed'
                    ? 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300'
                    : 'border-border/25 bg-sidebar text-muted-foreground',
          )}
        >
          {runPillState === 'running' ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : runPillState === 'stopped' ? (
            <Ban className="h-3 w-3" />
          ) : (
            <span
              className={cn(
                'h-1.5 w-1.5 rounded-full',
                runPillState === 'awaiting_approval'
                  ? 'bg-amber-500'
                  : runPillState === 'failed'
                    ? 'bg-rose-500'
                    : 'bg-emerald-500',
              )}
            />
          )}
          <span className="hidden sm:inline">
            {runPillState === 'running'
              ? t('statusRunning')
              : runPillState === 'awaiting_approval'
                ? t('statusAwaitingApproval')
                : runPillState === 'stopped'
                  ? t('statusStopped')
                  : runPillState === 'failed'
                    ? t('statusFailed')
                    : t('statusIdle')}
          </span>
          {elapsedLabel ? (
            <span className="font-mono text-[10px] opacity-80">{elapsedLabel}</span>
          ) : null}
        </span>

        {/* Compact Telemetry Capsule */}
        <div
          data-testid="telemetry-capsule"
          className="hidden items-center gap-1.5 rounded-full border border-border/25 bg-sidebar/70 px-2.5 py-0.5 font-mono text-[10.5px] text-muted-foreground xl:inline-flex"
        >
          <span className="max-w-[120px] truncate text-foreground">{modelName}</span>
          <span aria-hidden="true">·</span>
          <span>{t('telemetryStepCount', { count: liveStepCount })}</span>
          {telemetry.totalTokens > 0 ? (
            <>
              <span aria-hidden="true">·</span>
              <span
                className={cn(
                  contextPercent !== null &&
                    contextPercent >= 75 &&
                    'font-semibold text-amber-700 dark:text-amber-300',
                )}
              >
                {formatCompactTokens(telemetry.totalTokens)}
                {contextPercent !== null ? ` (${contextPercent}%)` : ''}
              </span>
            </>
          ) : null}
        </div>

        <button
          type="button"
          title={t('taskDetailDependencies')}
          onClick={onOpenPackages}
          className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2 text-[11.5px] font-medium text-foreground hover:bg-sidebar-accent cursor-pointer"
        >
          <Package className="h-3.5 w-3.5 text-muted-foreground" />
          <span className="hidden lg:inline">{t('taskDetailDependencies')}</span>
        </button>

        <button
          type="button"
          aria-label={t('taskDetailToggleInspector')}
          onClick={onToggleMobileWorkspace}
          className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-border/25 bg-card text-foreground hover:bg-sidebar-accent md:hidden cursor-pointer"
        >
          <PanelRight className="h-4 w-4" />
        </button>
      </div>
    </header>
  );
}
