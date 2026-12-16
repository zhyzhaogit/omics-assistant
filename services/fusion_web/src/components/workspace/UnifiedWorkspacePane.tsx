import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  ChevronDown,
  ChevronRight,
  FileCheck2,
  Files,
  ListChecks,
  ShieldAlert,
} from "lucide-react";
import { ArtifactTree } from "../artifacts/ArtifactTree";
import { ArtifactPreviewPane } from "../artifacts/ArtifactPreviewPane";
import { PlanList } from "../plan/PlanList";
import { RunList } from "../runs/RunList";
import {
  extractGovernanceCaveats,
  OPEN_SCIENTIFIC_REPORT_EVENT,
} from "../governance/GovernanceCaveatBanner";
import {
  hasScientificReportEvidence,
  ScientificReportPanel,
} from "../governance/ScientificReportPanel";
import { useOmicsStore } from "../../store/useOmicsStore";
import { getRunLifecycleStatus, selectLatestRun } from "../../store/storeHelpers";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";

export function UnifiedWorkspacePane() {
  const { locale } = useI18n();
  const isZh = locale === "zh";
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const clearArtifactPreview = useOmicsStore((state) => state.clearArtifactPreview);
  const cloudFilesCount = useOmicsStore((state) => state.cloudFiles.length);
  const artifactsCount = useOmicsStore((state) => state.artifacts.length);
  const planStepsCount = useOmicsStore((state) => state.planSteps.length);
  const runs = useOmicsStore((state) => state.runs);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const governance = useOmicsStore((state) => state.governance);
  const rightTab = useUiStore((state) => state.rightTab);
  const setRightTab = useUiStore((state) => state.setRightTab);
  const setRightSidebarCollapsed = useUiStore((state) => state.setRightSidebarCollapsed);
  const isScientificReportOpen = useUiStore((state) => state.isScientificReportOpen);
  const scientificReportRunId = useUiStore((state) => state.scientificReportRunId);
  const openScientificReport = useUiStore((state) => state.openScientificReport);
  const closeScientificReport = useUiStore((state) => state.closeScientificReport);

  const [runsExpandedOverride, setRunsExpandedOverride] = useState<boolean | null>(null);

  const isPreviewActive = artifactPreview.kind !== "empty";
  const totalFilesCount = cloudFilesCount + artifactsCount;
  const currentRun = useMemo(() => {
    if (isStreaming && activeRunId) {
      const activeRun = runs.find((run) => run.id === activeRunId);
      if (activeRun) return activeRun;
    }
    return selectLatestRun(runs);
  }, [runs, activeRunId, isStreaming]);
  const currentRunStatus = currentRun ? getRunLifecycleStatus(currentRun) : null;
  const hasRunningRun = isStreaming && (!activeRunId || currentRunStatus === "running" || currentRunStatus === "pending");
  const runsExpanded = runsExpandedOverride ?? hasRunningRun;

  const hasReportEntry = useMemo(
    () => hasScientificReportEvidence(governance),
    [governance],
  );
  const caveats = useMemo(() => extractGovernanceCaveats(governance), [governance]);

  // Reset report view only when actually switching sessions (never on layout remount for the same session)
  const prevSessionIdRef = useRef(activeSessionId);
  useEffect(() => {
    if (prevSessionIdRef.current !== activeSessionId) {
      prevSessionIdRef.current = activeSessionId;
      closeScientificReport();
      setRunsExpandedOverride(null);
    }
  }, [activeSessionId, closeScientificReport]);

  useEffect(() => {
    if (isPreviewActive) {
      closeScientificReport();
    }
  }, [isPreviewActive, closeScientificReport]);

  // Allow GovernanceCaveatBanner in ChatStream to smoothly open the report view
  useEffect(() => {
    const handler = (event: Event) => {
      const detail = (event as CustomEvent<{ runId?: string }>).detail;
      clearArtifactPreview();
      setRightSidebarCollapsed(false);
      openScientificReport(detail?.runId);
    };
    window.addEventListener(OPEN_SCIENTIFIC_REPORT_EVENT, handler);
    return () => window.removeEventListener(OPEN_SCIENTIFIC_REPORT_EVENT, handler);
  }, [clearArtifactPreview, setRightSidebarCollapsed, openScientificReport]);

  if (isPreviewActive) {
    return (
      <div
        data-testid="unified-workspace-pane"
        data-mode="preview"
        className="flex h-full min-h-0 flex-col bg-white text-[14px] text-slate-600"
      >
        <ArtifactPreviewPane embedded />
      </div>
    );
  }

  if (isScientificReportOpen) {
    return (
      <div
        data-testid="unified-workspace-pane"
        data-mode="report"
        className="flex h-full min-h-0 flex-col bg-white text-[14px] text-slate-600"
      >
        <ScientificReportPanel
          runId={scientificReportRunId}
          onBack={() => closeScientificReport()}
        />
      </div>
    );
  }

  const reportEntryCard = hasReportEntry ? (
    <div className="shrink-0 border-b border-[#E6E4DD] bg-[#FAF9F6]/70 px-3 py-2">
      <button
        type="button"
        data-testid="open-scientific-report-button"
        onClick={() => openScientificReport(governance?.analysis_run_id ?? undefined)}
        className={`flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition shadow-2xs cursor-pointer ${
          caveats.highestSeverity === "critical"
            ? "border-rose-200/90 bg-rose-50/75 text-rose-950 hover:bg-rose-50"
            : caveats.hasCaveats
              ? "border-amber-200/90 bg-amber-50/75 text-amber-950 hover:bg-amber-50"
              : "border-[#E6E4DD] bg-white text-slate-800 hover:bg-[#F4F3EE]"
        }`}
      >
        <div className="flex min-w-0 items-center gap-2">
          {caveats.hasCaveats ? (
            <ShieldAlert
              className={`h-4 w-4 shrink-0 ${
                caveats.highestSeverity === "critical" ? "text-rose-700" : "text-amber-700"
              }`}
            />
          ) : (
            <FileCheck2 className="h-4 w-4 shrink-0 text-emerald-700" />
          )}
          <div className="min-w-0">
            <p className="truncate text-[12.5px] font-semibold leading-tight">
              {isZh ? "分析报告与溯源" : "Analysis Report & Provenance"}
            </p>
            <p className="truncate text-[11px] opacity-80">
              {caveats.hasCaveats
                ? isZh
                  ? `含 ${caveats.items.length} 项统计边界或复核提示`
                  : `${caveats.items.length} statistical caveat(s) to review`
                : isZh
                  ? "查看数据概览、质控与文件指纹"
                  : "Review data summary, QC & file hashes"}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-1">
          {caveats.hasCaveats ? (
            <span
              className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                caveats.highestSeverity === "critical"
                  ? "bg-rose-100 text-rose-800"
                  : "bg-amber-100 text-amber-900"
              }`}
            >
              {caveats.items.length}
            </span>
          ) : null}
          <ChevronRight className="h-3.5 w-3.5 opacity-60" />
        </div>
      </button>
    </div>
  ) : null;

  return (
    <aside
      data-testid="right-pane"
      data-mode="list"
      className="flex h-full min-h-0 flex-col bg-white text-[14px] text-slate-600"
    >
      {/* Strictly 2 Segmented Tabs: Files & Artifacts (default) | Plan & Runs */}
      <div className="shrink-0 border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2">
        <div
          role="tablist"
          aria-label={isZh ? "右侧工作区切换" : "Workspace panel tabs"}
          className="grid grid-cols-2 gap-1 rounded-lg border border-[#E6E4DD] bg-[#F4F3EE] p-0.5"
        >
          <button
            type="button"
            role="tab"
            data-testid="right-tab-files"
            aria-selected={rightTab === "files"}
            onClick={() => setRightTab("files")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12px] font-medium transition ${
              rightTab === "files"
                ? "bg-white text-slate-900 shadow-2xs"
                : "text-slate-500 hover:text-slate-800"
            }`}
          >
            <Files className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {isZh ? "文件与产物" : "Files & Artifacts"}
            </span>
            {totalFilesCount > 0 ? (
              <span className="rounded-full bg-[#EFECE5] px-1.5 font-mono text-[10px] text-slate-600">
                {totalFilesCount}
              </span>
            ) : null}
          </button>
          <button
            type="button"
            role="tab"
            data-testid="right-tab-plan"
            aria-selected={rightTab === "plan"}
            onClick={() => setRightTab("plan")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12px] font-medium transition ${
              rightTab === "plan"
                ? "bg-white text-slate-900 shadow-2xs"
                : "text-slate-500 hover:text-slate-800"
            }`}
          >
            <ListChecks className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {isZh ? "计划与运行" : "Plan & Runs"}
            </span>
            {planStepsCount > 0 ? (
              <span className="rounded-full bg-[#EFECE5] px-1.5 font-mono text-[10px] text-slate-600">
                {planStepsCount}
              </span>
            ) : runs.length > 0 ? (
              <span className="rounded-full bg-[#EFECE5] px-1.5 font-mono text-[10px] text-slate-600">
                {runs.length}
              </span>
            ) : null}
          </button>
        </div>
      </div>

      <div
        data-testid="unified-workspace-pane"
        className="flex min-h-0 flex-1 flex-col overflow-hidden"
      >
        {rightTab === "files" ? (
          <>
            {reportEntryCard}
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <ArtifactTree />
            </div>
          </>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            {reportEntryCard}
            <PlanList />

            {/* Collapsible RunList mounted below PlanList */}
            <section
              data-testid="run-list-section"
              className="border-b border-[#E6E4DD] px-3.5 py-2.5"
            >
              <button
                type="button"
                data-testid="run-list-toggle"
                aria-expanded={runsExpanded}
                onClick={() => setRunsExpandedOverride(!runsExpanded)}
                className="flex w-full items-center justify-between gap-2 rounded-md py-1 text-left transition-colors hover:text-slate-950 cursor-pointer"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <Activity className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                  <span className="text-[13px] font-semibold text-slate-800">
                    {isZh ? "运行记录" : "Runs"}
                  </span>
                  <span className="rounded-full bg-[#EFECE5] px-1.5 py-0.5 font-mono text-[10.5px] text-slate-600">
                    {runs.length}
                  </span>
                  {hasRunningRun ? (
                    <span
                      className="inline-flex h-2 w-2 rounded-full bg-blue-500 animate-pulse"
                      aria-label={isZh ? "有任务正在运行" : "Active run in progress"}
                    />
                  ) : null}
                </div>
                {runsExpanded ? (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
              </button>

              {runsExpanded ? (
                <div className="mt-2">
                  <RunList embedded />
                </div>
              ) : null}
            </section>
          </div>
        )}
      </div>
    </aside>
  );
}
