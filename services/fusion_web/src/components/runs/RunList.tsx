import { PlayCircle, XCircle } from "lucide-react";
import { Button } from "../ui/button";
import { TaskStatusIcon } from "../plan/PlanList";
import { type RunSummary, useBiomniStore } from "../../store/useBiomniStore";
function RunRow({ run }: { run: RunSummary }) {
  const cancelRun = useBiomniStore((state) => state.cancelRun);
  return (
    <li className="flex items-center gap-2 rounded-md px-2 py-1.5 hover:bg-slate-100">
      {run.status === "in_progress" ? (
        <PlayCircle className="h-3.5 w-3.5 text-blue-700" />
      ) : (
        <TaskStatusIcon status={run.status} />
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-slate-700">{run.id}</p>
        <p className="font-mono text-[11px] text-slate-400">{run.status}</p>
      </div>
      {run.status === "in_progress" ? (
        <Button
          type="button"
          aria-label={`Cancel ${run.id}`}
          className="h-7 w-7 px-0"
          onClick={() => void cancelRun(run.id)}
        >
          <XCircle className="h-3.5 w-3.5" />
        </Button>
      ) : null}
    </li>
  );
}
export function RunList() {
  const runs = useBiomniStore((state) => state.runs);
  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-hidden p-3">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-medium text-slate-900">Runs</h2>
        <span className="font-mono text-[11px] text-slate-400">
          {runs.length}
        </span>
      </div>
      <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto pr-1">
        {runs.map((run) => (
          <RunRow key={run.id} run={run} />
        ))}
      </ul>
    </section>
  );
}
