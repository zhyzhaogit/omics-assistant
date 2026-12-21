import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Circle,
  Clock,
  Cpu,
  ListChecks,
  Loader2,
  XCircle,
} from "lucide-react";
import { Button } from "../ui/button";
import {
  type PlanStep,
  type RunSummary,
  type RunUsageTelemetry,
  type TraceEvent,
  useOmicsStore,
} from "../../store/useOmicsStore";
import { computeDurationMs, formatDurationMs } from "../../store/reducers/traceReducer";
import { planStepRunId } from "../../store/reducers/planReducer";
import { useI18n } from "../../i18n";
import { getRunLifecycleStatus } from "../../store/storeHelpers";

function isCancelledRun(run: RunSummary): boolean {
  return getRunLifecycleStatus(run) === "cancelled";
}

function isRunningRun(run: RunSummary): boolean {
  return getRunLifecycleStatus(run) === "running" || getRunLifecycleStatus(run) === "awaiting_approval";
}

function formatTokenCount(tokens: number): string {
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M tok`;
  if (tokens >= 1000) return `${(tokens / 1000).toFixed(1)}k tok`;
  return `${tokens} tok`;
}

function computeRunElapsedMs(
  run: RunSummary,
  runTraces: TraceEvent[],
): number | null {
  const direct = computeDurationMs(run.startedAt, run.endedAt ?? undefined);
  if (direct !== null) return direct;

  // Prefer span from run.startedAt to latest trace completedAt/createdAt
  const startMs = run.startedAt ? Date.parse(run.startedAt) : Number.NaN;
  if (!Number.isNaN(startMs) && runTraces.length > 0) {
    let latestMs = Number.NaN;
    for (const trace of runTraces) {
      const candidateStr = trace.completedAt ?? trace.createdAt ?? trace.startedAt;
      if (!candidateStr) continue;
      const parsed = Date.parse(candidateStr);
      if (!Number.isNaN(parsed) && (Number.isNaN(latestMs) || parsed > latestMs)) {
        latestMs = parsed;
      }
    }
    if (!Number.isNaN(latestMs) && latestMs >= startMs) {
      return latestMs - startMs;
    }
  }

  // Fallback: sum trace durationMs values if present
  let sumMs = 0;
  let hasDuration = false;
  for (const trace of runTraces) {
    if (typeof trace.durationMs === "number" && Number.isFinite(trace.durationMs) && trace.durationMs >= 0) {
      sumMs += trace.durationMs;
      hasDuration = true;
    }
  }
  return hasDuration ? sumMs : null;
}

function useRunDuration(run: RunSummary, runTraces: TraceEvent[]): string {
  const running = isRunningRun(run);
  const startMs = run.startedAt ? Date.parse(run.startedAt) : Number.NaN;
  const hasValidStart = !Number.isNaN(startMs);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!running || !hasValidStart) return;
    setNowMs(Date.now());
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(timer);
  }, [running, hasValidStart]);

  if (running && hasValidStart) {
    return formatDurationMs(Math.max(0, nowMs - startMs), { running: true });
  }
  const elapsedMs = computeRunElapsedMs(run, runTraces);
  return formatDurationMs(elapsedMs, { running });
}

function RunStatusBadge({ run, isZh }: { run: RunSummary; isZh: boolean }) {
  if (isRunningRun(run)) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[10.5px] font-medium text-blue-700">
        <Loader2 className="h-3 w-3 animate-spin" />
        <span>{isZh ? "运行中" : "Running"}</span>
      </span>
    );
  }
  if (isCancelledRun(run)) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10.5px] font-medium text-amber-800">
        <Ban className="h-3 w-3" />
        <span>{isZh ? "已取消" : "Cancelled"}</span>
      </span>
    );
  }
  if (getRunLifecycleStatus(run) === "completed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-medium text-emerald-800">
        <CheckCircle2 className="h-3 w-3" />
        <span>{isZh ? "已完成" : "Completed"}</span>
      </span>
    );
  }
  if (getRunLifecycleStatus(run) === "failed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10.5px] font-medium text-rose-800">
        <AlertCircle className="h-3 w-3" />
        <span>{isZh ? "失败" : "Failed"}</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-[#E6E4DD] bg-[#F4F3EE] px-1.5 py-0.5 text-[10.5px] font-medium text-slate-600">
      <Circle className="h-3 w-3" />
      <span>{isZh ? "等待中" : "Pending"}</span>
    </span>
  );
}

function RunRow({
  run,
  isActive,
  runTraces,
  runSteps,
  usage,
  isZh,
}: {
  run: RunSummary;
  isActive: boolean;
  runTraces: TraceEvent[];
  runSteps: PlanStep[];
  usage?: RunUsageTelemetry;
  isZh: boolean;
}) {
  const cancelRun = useOmicsStore((state) => state.cancelRun);
  const [cancelling, setCancelling] = useState(false);
  const running = isRunningRun(run);
  const durationLabel = useRunDuration(run, runTraces);

  const completedSteps = runSteps.filter((step) => step.status === "completed").length;
  const hasSteps = runSteps.length > 0;
  const hasTokens = Boolean(usage && usage.totalTokens > 0);
  const executionCount = usage?.executionCount ?? runTraces.length;

  async function handleCancel() {
    if (cancelling) return;
    setCancelling(true);
    try {
      await cancelRun(run.id);
    } finally {
      setCancelling(false);
    }
  }

  return (
    <li
      data-testid={`run-row-${run.id}`}
      className={`rounded-lg border px-2.5 py-2 transition-colors ${
        isActive || running
          ? "border-blue-200/90 bg-blue-50/35"
          : run.status === "failed"
            ? "border-rose-200/80 bg-rose-50/30"
            : "border-[#EFECE5] bg-[#FAF9F6]/60 hover:bg-[#F4F3EE]/70"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <RunStatusBadge run={run} isZh={isZh} />
          <span
            title={run.id}
            className="truncate font-mono text-[11px] font-medium text-slate-700"
          >
            {run.id}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            data-testid={`run-duration-${run.id}`}
            className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-500"
          >
            <Clock className="h-3 w-3 text-slate-400" />
            <span>{durationLabel}</span>
          </span>
          {running ? (
            <Button
              type="button"
              data-testid={`cancel-run-${run.id}`}
              aria-label={`Cancel ${run.id}`}
              title={isZh ? "取消运行" : "Cancel run"}
              disabled={cancelling}
              className="h-6 px-1.5 text-[11px] text-rose-700 hover:bg-rose-50 hover:text-rose-800"
              onClick={() => void handleCancel()}
            >
              {cancelling ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <XCircle className="h-3 w-3" />
              )}
              <span className="ml-1">{isZh ? "取消" : "Cancel"}</span>
            </Button>
          ) : null}
        </div>
      </div>

      {/* Token & Step / Execution Summary */}
      {(hasTokens || hasSteps || executionCount > 0) ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[10.5px] text-slate-500">
          {hasSteps ? (
            <span className="inline-flex items-center gap-1">
              <ListChecks className="h-3 w-3 text-slate-400" />
              <span>
                {completedSteps}/{runSteps.length} {isZh ? "步" : "steps"}
              </span>
            </span>
          ) : executionCount > 0 ? (
            <span>
              {executionCount} {isZh ? "次执行" : executionCount === 1 ? "op" : "ops"}
            </span>
          ) : null}
          {hasTokens && usage ? (
            <span
              data-testid={`run-tokens-${run.id}`}
              className="inline-flex items-center gap-1"
            >
              <Cpu className="h-3 w-3 text-slate-400" />
              <span>{formatTokenCount(usage.totalTokens)}</span>
            </span>
          ) : null}
          {usage && usage.selfHealCount > 0 ? (
            <span className="rounded bg-amber-100/80 px-1 py-0 text-amber-800">
              {isZh ? `自动重试 ×${usage.selfHealCount}` : `retry ×${usage.selfHealCount}`}
            </span>
          ) : null}
        </div>
      ) : null}

      {run.errorSummary ? (
        <p
          title={run.errorSummary}
          className="mt-1 truncate text-[11px] text-rose-700"
        >
          {run.errorSummary}
        </p>
      ) : null}
    </li>
  );
}

export function RunList({ embedded = false }: { embedded?: boolean }) {
  const { locale } = useI18n();
  const isZh = locale === "zh";
  const runs = useOmicsStore((state) => state.runs);
  const traces = useOmicsStore((state) => state.traces);
  const planSteps = useOmicsStore((state) => state.planSteps);
  const telemetryByRun = useOmicsStore((state) => state.telemetryByRun);
  const activeRunId = useOmicsStore((state) => state.activeRunId);

  const tracesByRun = useMemo(() => {
    const map = new Map<string, TraceEvent[]>();
    for (const trace of traces) {
      if (!trace.runId) continue;
      const list = map.get(trace.runId) ?? [];
      list.push(trace);
      map.set(trace.runId, list);
    }
    return map;
  }, [traces]);

  const stepsByRun = useMemo(() => {
    const map = new Map<string, PlanStep[]>();
    for (const step of planSteps) {
      const runId = planStepRunId(step.id);
      if (!runId) continue;
      const list = map.get(runId) ?? [];
      list.push(step);
      map.set(runId, list);
    }
    return map;
  }, [planSteps]);

  // Display newest runs first
  const orderedRuns = useMemo(() => [...runs].reverse(), [runs]);

  const listContent =
    orderedRuns.length === 0 ? (
      <p className="rounded-md border border-dashed border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2.5 text-[12px] text-slate-500">
        {isZh ? "当前会话尚无运行记录。" : "No runs recorded in this session yet."}
      </p>
    ) : (
      <ul data-testid="run-list-items" className="space-y-1.5">
        {orderedRuns.map((run) => (
          <RunRow
            key={run.id}
            run={run}
            isActive={activeRunId === run.id}
            runTraces={tracesByRun.get(run.id) ?? []}
            runSteps={stepsByRun.get(run.id) ?? []}
            usage={telemetryByRun[run.id]}
            isZh={isZh}
          />
        ))}
      </ul>
    );

  if (embedded) {
    return (
      <div data-testid="run-list" className="space-y-1.5">
        {listContent}
      </div>
    );
  }

  return (
    <section
      data-testid="run-list"
      className="flex min-h-0 flex-1 flex-col overflow-hidden p-3"
    >
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[13px] font-semibold text-slate-800">
          {isZh ? "运行记录" : "Runs"}
        </h2>
        <span className="rounded-full bg-[#EFECE5] px-1.5 py-0.5 font-mono text-[10.5px] text-slate-600">
          {runs.length}
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto pr-0.5">{listContent}</div>
    </section>
  );
}
