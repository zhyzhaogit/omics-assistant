import React, { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, Circle, Loader2, Trash2 } from "lucide-react";
import { Button } from "../ui/button";
import {
  type PlanStep,
  type RunSummary,
  type TaskStatus,
  useOmicsStore,
} from "../../store/useOmicsStore";
import { planStepRunId } from "../../store/reducers/planReducer";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";

interface PlanGroup {
  key: string;
  runId: string | null;
  run?: RunSummary;
  steps: PlanStep[];
}

export function TaskStatusIcon({ status }: { status: TaskStatus }) {
  if (status === "completed")
    return <CheckCircle2 className="h-3.5 w-3.5 text-green-700" />;
  if (status === "in_progress")
    return <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-700" />;
  if (status === "failed")
    return <Circle className="h-3.5 w-3.5 fill-red-700 text-red-700" />;
  return <Circle className="h-3.5 w-3.5 text-slate-400" />;
}

function PlanRow({ step }: { step: PlanStep }) {
  const { t } = useI18n();
  const completed = step.status === "completed";
  const archivePlanStep = useOmicsStore((state) => state.archivePlanStep);
  const focusPlanStep = useOmicsStore((state) => state.focusPlanStep);
  const openDialog = useUiStore((state) => state.openDialog);
  function handleArchivePlanStep() {
    openDialog({
      kind: "confirm",
      title: t("archiveTaskAria", { title: step.description }),
      message: t("archiveTaskConfirm", { title: step.description }),
      destructive: true,
      onConfirm: () => {
        void archivePlanStep(step.id);
      },
    });
  }
  return (
    <li className="group flex items-start gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-stone-100/70">
      <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
        <TaskStatusIcon status={step.status} />
      </span>
      <button
        type="button"
        aria-label={t("focusTaskAria", { title: step.description })}
        className={`min-w-0 flex-1 text-left text-[13px] leading-5 ${completed ? "text-slate-400" : "text-slate-700 font-medium"}`}
        title={step.error ?? undefined}
        onClick={() => focusPlanStep(step.id)}
      >
        {step.description}
      </button>
      <Button
        type="button"
        aria-label={t("archiveTaskAria", { title: step.description })}
        className="h-6 w-6 px-0 opacity-0 group-hover:opacity-100"
        onClick={handleArchivePlanStep}
      >
        <Trash2 className="h-3 w-3" />
      </Button>
    </li>
  );
}

function buildPlanGroups(planSteps: PlanStep[], runs: RunSummary[], activeRunId: string | null) {
  const groups = new Map<string, PlanGroup>();
  const runsById = new Map(runs.map((run) => [run.id, run]));
  for (const step of planSteps) {
    const runId = planStepRunId(step.id);
    const key = runId ?? "legacy";
    const group = groups.get(key) ?? { key, runId, run: runId ? runsById.get(runId) : undefined, steps: [] };
    group.steps.push(step);
    groups.set(key, group);
  }

  const latestRunWithPlan = [...runs].reverse().find((run) => groups.has(run.id));
  const latestScopedGroup = [...groups.values()].reverse().find((group) => group.runId !== null);
  const currentKey = activeRunId && groups.has(activeRunId)
    ? activeRunId
    : latestRunWithPlan?.id ?? latestScopedGroup?.key ?? (groups.has("legacy") ? "legacy" : null);
  const current = currentKey ? groups.get(currentKey) : undefined;
  const runOrder = new Map(runs.map((run, index) => [run.id, index]));
  const history = [...groups.values()]
    .filter((group) => group.key !== currentKey)
    .sort((left, right) => (runOrder.get(right.runId ?? "") ?? -1) - (runOrder.get(left.runId ?? "") ?? -1));
  return { current, history };
}

function runStatusLabel(run: RunSummary | undefined, t: ReturnType<typeof useI18n>["t"]): string {
  const status = run?.rawStatus ?? run?.status;
  if (status === "cancelled" || status === "canceled") return t("planStatusStopped");
  if (status === "completed") return t("planStatusCompleted");
  if (status === "failed") return t("planStatusFailed");
  if (status === "running" || status === "in_progress") return t("planStatusRunning");
  return t("planStatusIncomplete");
}

function HistoryGroup({ group }: { group: PlanGroup }) {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState(false);
  const name = group.runId ?? t("planUngroupedName");
  return (
    <div className="border-t border-slate-100 pt-1.5">
      <button
        type="button"
        aria-label={t("planHistoryRunAria", {
          action: expanded ? t("planHistoryCollapse") : t("planHistoryExpand"),
          name,
        })}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
        className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-[11px] text-slate-500 hover:bg-slate-50"
      >
        {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        <span className="min-w-0 flex-1 truncate">
          {group.runId ? t("planHistoryRunLabel", { runId: group.runId }) : t("planHistoryUngrouped")}
        </span>
        <span>{runStatusLabel(group.run, t)}</span>
      </button>
      {expanded && (
        <ol className="mt-0.5 space-y-0.5">
          {group.steps.map((step) => <PlanRow key={step.id} step={step} />)}
        </ol>
      )}
    </div>
  );
}

export function PlanList() {
  const { t } = useI18n();
  const planSteps = useOmicsStore((state) => state.planSteps);
  const runs = useOmicsStore((state) => state.runs);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const { current, history } = buildPlanGroups(planSteps, runs, activeRunId);
  const currentSteps = current?.steps ?? [];
  const completedCount = currentSteps.filter((step) => step.status === "completed").length;
  const allCompleted = currentSteps.length > 0 && completedCount === currentSteps.length;

  return (
    <section className="shrink-0 border-b border-slate-200 p-3.5">
      <div className="flex items-center gap-2">
        <h2 className="text-[13px] font-semibold text-slate-800">{t("todo")}</h2>
        {currentSteps.length > 0 && (
          <span className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${allCompleted ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"}`}>
            {completedCount}/{currentSteps.length}{allCompleted ? t("planAllCompletedSuffix") : ""}
          </span>
        )}
      </div>
      {current ? (
        <div className="mt-2">
          <p className="px-2 pb-1 text-[11px] font-medium text-slate-500">
            {current.runId
              ? `${activeRunId === current.runId ? t("planCurrentRun") : t("planLatestRun")} · ${runStatusLabel(current.run, t)}`
              : t("planUngroupedTasks")}
          </p>
          <ol className="space-y-0.5">
            {current.steps.map((step) => <PlanRow key={step.id} step={step} />)}
          </ol>
          {history.length > 0 && (
            <div className="mt-2 space-y-1" aria-label={t("planHistoryAria")}>
              {history.map((group) => <HistoryGroup key={group.key} group={group} />)}
            </div>
          )}
        </div>
      ) : (
        <p className="mt-2 rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-[12px] leading-relaxed text-slate-500">
          {t("noPlanTasks")}
        </p>
      )}
    </section>
  );
}
