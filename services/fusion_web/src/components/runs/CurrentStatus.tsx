import { AlertCircle, CheckCircle2, Loader2, PlayCircle, Radio, XCircle } from "lucide-react";
import { Button } from "../ui/button";
import { type RunSummary, useBiomniStore } from "../../store/useBiomniStore";
import { type I18nKey, useI18n } from "../../i18n";

type AgentStatus = {
  labelKey: "planning" | "executing" | "answering" | "completed" | "error";
  detailKey?: I18nKey;
  detail?: string;
  tone: string;
};

function latestRun(runs: RunSummary[]): RunSummary | null {
  return runs[0] ?? null;
}

export function deriveAgentStatus({
  isStreaming,
  statusText,
  errorMessage,
  latestRun,
}: {
  isStreaming: boolean;
  statusText: string;
  errorMessage: string | null;
  latestRun: RunSummary | null;
}): AgentStatus {
  if (errorMessage || latestRun?.status === "failed") {
    return {
      labelKey: "error",
      detail: errorMessage ?? latestRun?.errorSummary ?? undefined,
      detailKey: errorMessage || latestRun?.errorSummary ? undefined : "errorDetail",
      tone: "border-red-200 bg-red-50 text-red-800",
    };
  }
  if (latestRun?.status === "in_progress") {
    return {
      labelKey: "executing",
      detailKey: "executingDetail",
      tone: "border-amber-200 bg-amber-50 text-amber-800",
    };
  }
  if (isStreaming) {
    return {
      labelKey: statusText === "Streaming" ? "answering" : "planning",
      detailKey: statusText === "Streaming" ? "answeringDetail" : "planningDetail",
      tone: "border-blue-200 bg-blue-50 text-blue-800",
    };
  }
  return {
    labelKey: "completed",
    detailKey: "completedDetail",
    tone: "border-green-200 bg-green-50 text-green-800",
  };
}

function StatusIcon({ status }: { status: AgentStatus["labelKey"] }) {
  if (status === "error") return <AlertCircle className="h-4 w-4" />;
  if (status === "executing") return <Loader2 className="h-4 w-4 animate-spin" />;
  if (status === "answering") return <Radio className="h-4 w-4 animate-pulse" />;
  if (status === "planning") return <PlayCircle className="h-4 w-4" />;
  return <CheckCircle2 className="h-4 w-4" />;
}

export function CurrentStatus() {
  const { t } = useI18n();
  const runs = useBiomniStore((state) => state.runs);
  const isStreaming = useBiomniStore((state) => state.isStreaming);
  const statusText = useBiomniStore((state) => state.statusText);
  const errorMessage = useBiomniStore((state) => state.errorMessage);
  const cancelRun = useBiomniStore((state) => state.cancelRun);
  const run = latestRun(runs);
  const status = deriveAgentStatus({
    isStreaming,
    statusText,
    errorMessage,
    latestRun: run,
  });
  return (
    <section className="border-b border-slate-200 p-4" aria-label={t("currentStatusAria")}>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-[16px] font-semibold text-slate-900">{t("currentStatus")}</h2>
      </div>
      <div className={`rounded-md border px-3 py-2 ${status.tone}`}>
        <div className="flex items-center gap-2">
          <StatusIcon status={status.labelKey} />
          <span className="font-medium">{t(status.labelKey)}</span>
        </div>
        <p className="mt-1 text-[13px] leading-5 opacity-90">
          {status.detail ?? (status.detailKey ? t(status.detailKey) : "")}
        </p>
      </div>
      {run?.status === "in_progress" ? (
        <Button
          type="button"
          aria-label={t("cancelCurrentRunAria")}
          className="mt-2 h-8 w-full justify-center px-3 text-[13px]"
          onClick={() => void cancelRun(run.id)}
        >
          <XCircle className="h-3.5 w-3.5" />
          {t("stop")}
        </Button>
      ) : null}
    </section>
  );
}
