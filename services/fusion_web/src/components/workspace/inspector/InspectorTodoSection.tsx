import { useMemo, useState } from 'react';
import { Ban, CheckCircle2, ChevronDown, ChevronRight, Circle, Loader2, X } from 'lucide-react';
import { useOmicsStore, type PlanStep } from '../../../store/useOmicsStore';
import { useUiStore } from '../../../store/uiStore';
import { planStepRunId } from '../../../store/reducers/planReducer';
import { useI18n } from '../../../i18n';
import { cn } from '../../../lib/utils';

export interface InspectorTodoSectionProps {
  onLocateTrace?: (traceIdOrStepId: string) => void;
  onAfterSelect?: () => void;
}

export function InspectorTodoSection({
  onLocateTrace,
  onAfterSelect,
}: InspectorTodoSectionProps) {
  const { t } = useI18n();
  const planSteps = useOmicsStore((state) => state.planSteps);
  const runs = useOmicsStore((state) => state.runs);
  const setFocusedStepId = useOmicsStore((state) => state.setFocusedStepId);
  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);

  const [todoExpanded, setTodoExpanded] = useState(true);
  const [historyTodosExpanded, setHistoryTodosExpanded] = useState(false);

  const { currentPlanSteps, historyPlanSteps } = useMemo(() => {
    if (planSteps.length === 0) {
      return { currentPlanSteps: [] as PlanStep[], historyPlanSteps: [] as PlanStep[] };
    }
    const stepRunIds = planSteps.map((s) => planStepRunId(s.id));
    const latestRunWithSteps = [...runs].reverse().find((r) => stepRunIds.includes(r.id))?.id;
    const lastScoped = [...stepRunIds].reverse().find((rid) => rid !== null) ?? null;
    const currentRunId = latestRunWithSteps ?? lastScoped;
    if (!currentRunId || stepRunIds.every((rid) => rid === null || rid === currentRunId)) {
      return { currentPlanSteps: planSteps, historyPlanSteps: [] as PlanStep[] };
    }
    const current = planSteps.filter((s) => planStepRunId(s.id) === currentRunId);
    const history = planSteps.filter((s) => planStepRunId(s.id) !== currentRunId);
    return current.length > 0
      ? { currentPlanSteps: current, historyPlanSteps: history }
      : { currentPlanSteps: planSteps, historyPlanSteps: [] as PlanStep[] };
  }, [planSteps, runs]);

  const completedTodoCount = currentPlanSteps.filter((s) => s.status === 'completed').length;
  const todoProgressPct =
    currentPlanSteps.length > 0
      ? Math.round((completedTodoCount / currentPlanSteps.length) * 100)
      : 0;
  const activeInProgressStepId =
    currentPlanSteps.find((s) => s.status === 'in_progress')?.id ?? null;

  return (
    <section id="plan-list" className="shrink-0 border-b border-border/30">
      <div className="oa-section-underline flex items-center justify-between gap-1 px-2.5 py-2">
        <button
          type="button"
          onClick={() => setTodoExpanded((v) => !v)}
          className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
        >
          {todoExpanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          )}
          <span className="truncate">{t('inspectorPanelTodo')}</span>
        </button>
        <div className="flex shrink-0 items-center gap-1">
          {currentPlanSteps.length > 0 ? (
            <span className="font-mono text-[10.5px] text-muted-foreground">
              {completedTodoCount}/{currentPlanSteps.length}
            </span>
          ) : null}
          <button
            type="button"
            title={t('inspectorHidePanel')}
            onClick={() => toggleLayoutPanel('todo')}
            className="rounded p-0.5 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      </div>

      {todoExpanded ? (
        <div className="max-h-48 space-y-2 overflow-y-auto px-2.5 py-2">
          {currentPlanSteps.length > 0 ? (
            <>
              <div className="h-1 w-full overflow-hidden rounded-full bg-muted">
                <div
                  className="h-full bg-primary transition-all"
                  style={{ width: `${todoProgressPct}%` }}
                />
              </div>
              <ul className="space-y-1">
                {currentPlanSteps.map((step) => {
                  const isCurrentActive = activeInProgressStepId === step.id;
                  return (
                    <li key={step.id}>
                      <button
                        type="button"
                        onClick={() => {
                          setFocusedStepId(step.id);
                          onLocateTrace?.(step.id);
                          onAfterSelect?.();
                        }}
                        className={cn(
                          'flex w-full items-start gap-2 rounded-md px-1.5 py-1 text-left text-[12px] transition-colors cursor-pointer',
                          isCurrentActive
                            ? 'bg-accent/60 font-medium text-foreground ring-1 ring-primary/60'
                            : 'hover:bg-sidebar text-foreground/90',
                        )}
                      >
                        {step.status === 'completed' ? (
                          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                        ) : isCurrentActive ? (
                          <Loader2 className="mt-0.5 h-3.5 w-3.5 shrink-0 animate-spin text-blue-600 dark:text-blue-400" />
                        ) : step.status === 'failed' ? (
                          <Ban className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600 dark:text-rose-400" />
                        ) : (
                          <Circle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground/60" />
                        )}
                        <span
                          className={cn(
                            'min-w-0 flex-1 break-words leading-snug',
                            step.status === 'completed' && 'text-muted-foreground',
                          )}
                        >
                          {step.description}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : (
            <div className="py-2 text-center text-[11.5px] text-muted-foreground">
              {t('inspectorTodoEmpty')}
            </div>
          )}

          {historyPlanSteps.length > 0 ? (
            <div className="border-t border-border/15 pt-1.5">
              <button
                type="button"
                onClick={() => setHistoryTodosExpanded((v) => !v)}
                className="flex w-full items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground cursor-pointer"
              >
                {historyTodosExpanded ? (
                  <ChevronDown className="h-3 w-3" />
                ) : (
                  <ChevronRight className="h-3 w-3" />
                )}
                <span>
                  {t('inspectorTodoHistory')} ({historyPlanSteps.length})
                </span>
              </button>
              {historyTodosExpanded ? (
                <ul className="mt-1 space-y-1 pl-3 text-[11px] text-muted-foreground">
                  {historyPlanSteps.map((step) => (
                    <li key={step.id} className="truncate" title={step.description}>
                      • {step.description}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
