import React, { useState } from "react";
import { CheckCircle2, Circle, Loader2, Trash2, ChevronDown, ChevronUp } from "lucide-react";
import { Button } from "../ui/button";
import {
  type PlanStep,
  type TaskStatus,
  useBiomniStore,
} from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";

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
  const archivePlanStep = useBiomniStore((state) => state.archivePlanStep);
  const focusPlanStep = useBiomniStore((state) => state.focusPlanStep);
  function handleArchivePlanStep() {
    if (!window.confirm(t("archiveTaskConfirm", { title: step.description }))) return;
    void archivePlanStep(step.id);
  }
  return (
    <li className="group flex items-start gap-2 rounded-md px-2 py-1.5 hover:bg-slate-100">
      <span className="mt-0.5 flex h-4 w-4 items-center justify-center rounded-[4px] border border-slate-300 bg-white">
        <TaskStatusIcon status={step.status} />
      </span>
      <button
        type="button"
        aria-label={t("focusTaskAria", { title: step.description })}
        className={`min-w-0 flex-1 text-left leading-5 ${completed ? "text-slate-400 line-through" : "text-slate-700"}`}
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
export function PlanList() {
  const { t } = useI18n();
  const planSteps = useBiomniStore((state) => state.planSteps);
  const totalCount = planSteps.length;
  const completedCount = planSteps.filter((s) => s.status === "completed").length;
  const allCompleted = totalCount > 0 && completedCount === totalCount;
  const [collapsed, setCollapsed] = useState(allCompleted);

  return (
    <section className="shrink-0 border-b border-slate-200 p-3.5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-[13px] font-semibold text-slate-800">{t("todo")}</h2>
          {totalCount > 0 && (
            <span
              className={`text-[11px] font-medium px-1.5 py-0.5 rounded ${
                allCompleted ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"
              }`}
            >
              {completedCount}/{totalCount} {allCompleted ? "完成" : ""}
            </span>
          )}
        </div>
        {totalCount > 0 && (
          <button
            type="button"
            aria-label="Toggle plan tasks"
            onClick={() => setCollapsed(!collapsed)}
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            {collapsed ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
          </button>
        )}
      </div>
      {!collapsed && (
        <div className="mt-2">
          {planSteps.length > 0 ? (
            <ol className="space-y-0.5">
              {planSteps.map((step) => (
                <PlanRow key={step.id} step={step} />
              ))}
            </ol>
          ) : (
            <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-[12px] leading-relaxed text-slate-500">
              {t("noPlanTasks")}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
