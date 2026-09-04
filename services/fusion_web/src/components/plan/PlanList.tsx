import { CheckCircle2, Circle, Loader2, Trash2 } from "lucide-react";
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
  return (
    <section className="min-h-0 flex-1 border-b border-slate-200 p-4">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[16px] font-semibold text-slate-900">{t("todo")}</h2>
      </div>
      {planSteps.length > 0 ? (
        <ol className="space-y-0.5">
          {planSteps.map((step) => (
            <PlanRow key={step.id} step={step} />
          ))}
        </ol>
      ) : (
        <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-[14px] leading-6 text-slate-500">
          {t("noPlanTasks")}
        </p>
      )}
    </section>
  );
}
