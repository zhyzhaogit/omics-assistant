import { useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  Check,
  Cpu,
  Loader2,
  Maximize2,
  Minimize2,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  ShieldCheck,
  X,
} from "lucide-react";
import { useOmicsStore } from "../../store/useOmicsStore";
import {
  getEffectiveContextTokens,
  getRunLifecycleStatus,
  selectLatestRun,
} from "../../store/storeHelpers";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { summarizeTaskTitle } from "../../utils/taskTitler";
import { computeDurationMs, formatDurationMs } from "../../store/reducers/traceReducer";
import { CapabilitiesPopover } from "./CapabilitiesPopover";
import { ProjectPackagesModal } from "./ProjectPackagesModal";

interface SidebarTask {
  id: string;
  title?: string | null;
}

export function deriveWorkspaceTitle(
  messages: { role: string; content: string }[],
  sessions: SidebarTask[],
  activeSessionId: string,
  fallbackTitle: string,
): string {
  const activeSession = sessions.find(
    (session) => session.id === activeSessionId,
  );
  const sessionTitle = activeSession?.title?.trim();
  if (sessionTitle) return sessionTitle;
  const firstUserMessage = messages
    .find((message) => message.role === "user")
    ?.content.trim();
  if (!firstUserMessage) return fallbackTitle;
  return summarizeTaskTitle(firstUserMessage, fallbackTitle);
}

export function formatCompactTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return "0";
  if (tokens < 1000) return String(Math.round(tokens));
  if (tokens < 1_000_000) return `${(tokens / 1000).toFixed(1)}k`;
  return `${(tokens / 1_000_000).toFixed(2)}M`;
}

type RunPillState = "running" | "awaiting_approval" | "stopped" | "failed" | "idle";

export function WorkspaceHeader() {
  const { t } = useI18n();
  const errorMessage = useOmicsStore((state) => state.errorMessage);
  const clearErrorMessage = useOmicsStore((state) => state.clearErrorMessage);
  const firstUserMessageContent = useOmicsStore((state) =>
    state.messages.find((message) => message.role === "user")?.content.trim() ?? "",
  );
  const sessions = useOmicsStore((state) => state.sessions);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const renameSession = useOmicsStore((state) => state.renameSession);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const runs = useOmicsStore((state) => state.runs);
  const traces = useOmicsStore((state) => state.traces);
  const planApproval = useOmicsStore((state) => state.planApproval);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const telemetry = useOmicsStore((state) => state.telemetry);
  const latestStopProof = useOmicsStore((state) => state.latestStopProof);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);

  const leftSidebarCollapsed = useUiStore((state) => state.leftSidebarCollapsed);
  const toggleLeftSidebar = useUiStore((state) => state.toggleLeftSidebar);
  const rightSidebarCollapsed = useUiStore((state) => state.rightSidebarCollapsed);
  const toggleRightSidebar = useUiStore((state) => state.toggleRightSidebar);
  const isFocusMode = useUiStore((state) => state.isFocusMode);
  const toggleFocusMode = useUiStore((state) => state.toggleFocusMode);
  const isMobileNavOpen = useUiStore((state) => state.isMobileNavOpen);
  const setMobileNavOpen = useUiStore((state) => state.setMobileNavOpen);
  const isMobileWorkspaceOpen = useUiStore((state) => state.isMobileWorkspaceOpen);
  const setMobileWorkspaceOpen = useUiStore((state) => state.setMobileWorkspaceOpen);
  const pushToast = useUiStore((state) => state.pushToast);

  const [capabilitiesOpen, setCapabilitiesOpen] = useState(false);
  const [packagesOpen, setPackagesOpen] = useState(false);
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");
  const titleInputRef = useRef<HTMLInputElement | null>(null);

  const activeSessionTitle = sessions.find(
    (session) => session.id === activeSessionId,
  )?.title?.trim();
  const title = activeSessionTitle
    || (firstUserMessageContent
      ? summarizeTaskTitle(firstUserMessageContent, t("untitledTask"))
      : t("untitledTask"));

  useEffect(() => {
    setIsEditingTitle(false);
  }, [activeSessionId]);

  useEffect(() => {
    if (isEditingTitle) {
      titleInputRef.current?.focus();
      titleInputRef.current?.select();
    }
  }, [isEditingTitle]);

  const startEditingTitle = () => {
    if (!activeSessionId) return;
    setTitleDraft(title);
    setIsEditingTitle(true);
  };

  const commitTitleEdit = async () => {
    setIsEditingTitle(false);
    const trimmed = titleDraft.trim();
    if (!activeSessionId || !trimmed || trimmed === title) return;
    await renameSession(activeSessionId, trimmed);
  };

  const latestRun = useMemo(() => selectLatestRun(runs), [runs]);
  const activeRun = isStreaming && activeRunId
    ? runs.find((run) => run.id === activeRunId)
    : undefined;
  const currentRun = isStreaming ? activeRun : latestRun;
  const activeStopProof = useMemo(() => {
    if (!latestStopProof) return null;
    if (currentRun && latestStopProof.runId !== currentRun.id) {
      return null;
    }
    return latestStopProof;
  }, [latestStopProof, currentRun]);

  const currentRunStatus = currentRun ? getRunLifecycleStatus(currentRun) : null;

  const runPillState: RunPillState = useMemo(() => {
    if (currentRunStatus === "cancelled" || activeStopProof) return "stopped";
    if (currentRunStatus === "failed" || (!currentRunStatus && errorMessage)) return "failed";
    if (planApproval.status === "pending" || currentRunStatus === "awaiting_approval") return "awaiting_approval";
    if (isStreaming && (!activeRun || currentRunStatus === "running" || currentRunStatus === "pending")) {
      return "running";
    }
    return "idle";
  }, [planApproval.status, isStreaming, activeStopProof, currentRunStatus, activeRun, errorMessage]);
  const currentRunStartedAt = currentRun?.startedAt;
  const currentRunEndedAt = currentRun?.endedAt;
  const currentRunElapsed = currentRunStartedAt
    ? (() => {
        const elapsed = computeDurationMs(currentRunStartedAt, currentRunEndedAt ?? undefined);
        return elapsed === null && runPillState !== "running" ? null : formatDurationMs(elapsed, {
          running: runPillState === "running",
        });
      })()
    : null;

  const modelName = useMemo(() => {
    const configured = capabilities?.runtime?.model?.trim();
    if (configured) return configured;
    const family = capabilities?.runtime?.streaming?.model_family;
    if (typeof family === "string" && family.trim() && family !== "unknown") return family.trim();
    return "—";
  }, [capabilities]);

  const contextWindowTokens = capabilities?.runtime?.context_window_tokens ?? null;

  const liveStepCount = useMemo(() => {
    if (runPillState === "running") {
      const targetTraces = activeRunId
        ? traces.filter((tr) => tr.runId === activeRunId)
        : traces;
      const execStarts = targetTraces.filter(
        (tr) => tr.eventType === "tool_call_started" || tr.eventType === "execution_started",
      );
      if (execStarts.length > 0) return execStarts.length;
    }
    if (telemetry.lastRunUsage?.generateCalls) return telemetry.lastRunUsage.generateCalls;
    if (telemetry.generateCalls > 0) return telemetry.generateCalls;
    return 0;
  }, [runPillState, activeRunId, traces, telemetry.lastRunUsage?.generateCalls, telemetry.generateCalls]);

  const stepDisplayText = useMemo(() => {
    if (runPillState === "running" && liveStepCount > 0) {
      return t("telemetryStepRunning", { count: liveStepCount });
    }
    return t("telemetryStepCount", { count: liveStepCount });
  }, [runPillState, liveStepCount, t]);

  const totalTokens = telemetry.totalTokens;
  const contextTokens = getEffectiveContextTokens(telemetry);
  const contextPercent =
    contextWindowTokens && contextWindowTokens > 0 && contextTokens > 0
      ? Math.min(100, Math.round((contextTokens / contextWindowTokens) * 100))
      : null;

  const telemetryTooltip = useMemo(() => {
    const lines = [
      `${t("telemetryModelLabel")}: ${modelName}`,
      `${t("telemetryStepLabel")}: ${liveStepCount}`,
      t("telemetryTooltipBreakdown", {
        input: formatCompactTokens(telemetry.inputTokens),
        output: formatCompactTokens(telemetry.outputTokens),
        total: formatCompactTokens(telemetry.totalTokens),
      }),
      t("telemetryTooltipExecutions", {
        calls: telemetry.generateCalls,
        executions: telemetry.executionCount,
        heals: telemetry.selfHealCount,
      }),
    ];
    if (contextPercent !== null && contextWindowTokens) {
      lines.push(
        t("telemetryTooltipContext", {
          percent: contextPercent,
          used: formatCompactTokens(contextTokens),
          limit: formatCompactTokens(contextWindowTokens),
        }),
      );
    }
    return lines.join("\n");
  }, [
    t,
    modelName,
    liveStepCount,
    telemetry.inputTokens,
    telemetry.outputTokens,
    telemetry.totalTokens,
    telemetry.generateCalls,
    telemetry.executionCount,
    telemetry.selfHealCount,
    contextPercent,
    contextTokens,
    contextWindowTokens,
  ]);

  const envHealthDot = useMemo(() => {
    const langs = capabilities?.executor?.languages;
    if (!langs || langs.length === 0) return "bg-slate-300";
    const py = langs.find((l) => l.id === "python");
    const r = langs.find((l) => l.id === "r");
    if (py?.available && r?.available) return "bg-emerald-500";
    if (py?.available) return "bg-amber-400";
    return "bg-rose-400";
  }, [capabilities]);

  const handleExportDossier = async () => {
    if (!activeSessionId || isExportingDossier) return;
    const ok = await exportDossier();
    if (ok) {
      pushToast(t("toastDossierExported"), "success");
    } else {
      pushToast(t("toastDossierExportFailed"), "error");
    }
  };

  const handleLeftToggle = () => {
    if (typeof window !== "undefined" && window.innerWidth < 1280) {
      setMobileNavOpen(!isMobileNavOpen);
      return;
    }
    toggleLeftSidebar();
  };

  const handleRightToggle = () => {
    if (typeof window !== "undefined" && window.innerWidth < 768) {
      setMobileWorkspaceOpen(!isMobileWorkspaceOpen);
      return;
    }
    toggleRightSidebar();
  };

  const showHeaderExportDossier =
    (rightSidebarCollapsed || isFocusMode) && Boolean(activeSessionId) && artifacts.length > 0;

  return (
    <header className="relative z-20 shrink-0 border-b border-[#E6E4DD] bg-white/95 backdrop-blur-xs">
      {/* Main Compact Telemetry Strip (<= 44px) */}
      <div className="flex h-11 w-full items-center justify-between gap-2 px-3 sm:px-4">
        {/* Left: Sidebar toggle + Editable title + Live status pill */}
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <button
            type="button"
            data-testid="toggle-sidebar-button"
            aria-label={t("toggleSidebar")}
            title={t("toggleSidebar")}
            onClick={handleLeftToggle}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-slate-500 transition hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
          >
            {leftSidebarCollapsed || isFocusMode ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>

          {/* Editable Session Title */}
          <div className="min-w-0 max-w-[260px] sm:max-w-[340px]">
            {isEditingTitle ? (
              <div className="flex items-center gap-1">
                <input
                  ref={titleInputRef}
                  type="text"
                  data-testid="session-title-input"
                  value={titleDraft}
                  onChange={(event) => setTitleDraft(event.target.value)}
                  onBlur={() => void commitTitleEdit()}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void commitTitleEdit();
                    } else if (event.key === "Escape") {
                      event.preventDefault();
                      setIsEditingTitle(false);
                    }
                  }}
                  className="h-7 w-full min-w-[120px] rounded-md border border-emerald-600/50 bg-white px-2 text-[13.5px] font-semibold text-slate-900 outline-none ring-2 ring-emerald-500/15"
                />
                <button
                  type="button"
                  aria-label={t("save")}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => void commitTitleEdit()}
                  className="flex h-6 w-6 shrink-0 items-center justify-center rounded text-emerald-700 hover:bg-emerald-50 cursor-pointer"
                >
                  <Check className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <div className="group flex items-center gap-1 min-w-0">
                <h2
                  onClick={activeSessionId ? startEditingTitle : undefined}
                  className={`truncate text-[13.5px] font-semibold tracking-tight text-slate-900 ${
                    activeSessionId ? "cursor-pointer rounded px-1 -mx-1 hover:bg-[#F4F3EE]" : ""
                  }`}
                  title={activeSessionId ? `${title} · ${t("renameSessionHint")}` : title}
                >
                  {title}
                </h2>
                {activeSessionId ? (
                  <button
                    type="button"
                    data-testid="edit-session-title-button"
                    aria-label={t("renameSessionHint")}
                    title={t("renameSessionHint")}
                    onClick={startEditingTitle}
                    className="hidden h-5 w-5 shrink-0 items-center justify-center rounded text-slate-400 opacity-0 transition hover:bg-[#F4F3EE] hover:text-slate-700 group-hover:opacity-100 sm:inline-flex cursor-pointer"
                  >
                    <Pencil className="h-3 w-3" />
                  </button>
                ) : null}
              </div>
            )}
          </div>

          {/* Live Run Status Pill */}
          <span
            data-testid="workspace-run-status-pill"
            data-status={runPillState}
            title={
              runPillState === "stopped" && activeStopProof
                ? `${t("durableStopProofTitle")} · ${t("durableStopTerminated")}${
                    activeStopProof.namespaceReset ? ` · ${t("durableStopNamespaceReset")}` : ""
                  }`
                : undefined
            }
            className={`hidden shrink-0 items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium sm:inline-flex ${
              runPillState === "running"
                ? "bg-blue-50 text-blue-700 ring-1 ring-blue-600/20"
                : runPillState === "awaiting_approval"
                  ? "bg-amber-50 text-amber-800 ring-1 ring-amber-600/25"
                  : runPillState === "stopped"
                    ? "bg-amber-50/80 text-amber-900 ring-1 ring-amber-600/25"
                    : runPillState === "failed"
                      ? "bg-rose-50 text-rose-700 ring-1 ring-rose-600/20"
                      : "bg-[#F4F3EE] text-slate-600 ring-1 ring-[#E6E4DD]"
            }`}
          >
            {runPillState === "running" ? (
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-blue-600" />
              </span>
            ) : runPillState === "stopped" ? (
              <ShieldCheck className="h-3 w-3 text-amber-700" />
            ) : (
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  runPillState === "awaiting_approval"
                    ? "bg-amber-500"
                    : runPillState === "failed"
                      ? "bg-rose-500"
                      : "bg-emerald-500"
                }`}
              />
            )}
            <span>
              {runPillState === "running"
                ? t("statusRunning")
                : runPillState === "awaiting_approval"
                  ? t("statusAwaitingApproval")
                  : runPillState === "stopped"
                    ? t("statusStopped")
                    : runPillState === "failed"
                      ? t("statusFailed")
                      : t("statusIdle")}
            </span>
          {currentRunElapsed ? (
              <span data-testid="workspace-run-duration" className="font-mono text-[10px] text-current/75">
                {currentRunElapsed}
              </span>
            ) : null}
          </span>
        </div>

        {/* Right: Strictly max 4 high-density controls */}
        <div className="relative flex shrink-0 items-center gap-1.5">
          {/* 1. Compact Read-Only Telemetry Capsule: Model | Step x/N | Token count */}
          <div
            data-testid="telemetry-capsule"
            title={telemetryTooltip}
            aria-label={telemetryTooltip}
            className="hidden items-center gap-1.5 rounded-full border border-[#E6E4DD] bg-[#FAF9F6] px-2.5 py-1 font-mono text-[11px] text-slate-700 lg:inline-flex"
          >
            <span className="max-w-[130px] truncate font-medium text-slate-800" data-testid="telemetry-model">
              {modelName}
            </span>
            <span className="text-[#D4D1C7]" aria-hidden="true">|</span>
            <span className="whitespace-nowrap text-slate-600" data-testid="telemetry-steps">
              {stepDisplayText}
            </span>
            {totalTokens > 0 ? (
              <>
                <span className="text-[#D4D1C7]" aria-hidden="true">|</span>
                <span
                  className={`whitespace-nowrap ${
                    contextPercent !== null && contextPercent >= 75
                      ? "font-semibold text-amber-700"
                      : "text-slate-600"
                  }`}
                  data-testid="telemetry-tokens"
                >
                  {formatCompactTokens(totalTokens)}
                  {contextPercent !== null ? ` (${contextPercent}%)` : ""}
                </span>
              </>
            ) : null}
          </div>

          {/* 2. Read-Only Env & MCP Popover Trigger */}
          <div className="relative">
            <button
              type="button"
              data-testid="capabilities-popover-trigger"
              aria-expanded={capabilitiesOpen}
              aria-haspopup="dialog"
              aria-label={t("envAndTools")}
              title={t("envAndToolsTitle")}
              onClick={() => setCapabilitiesOpen((open) => !open)}
              className={`inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[11.5px] font-medium transition cursor-pointer ${
                capabilitiesOpen
                  ? "border-emerald-600/40 bg-emerald-50/70 text-emerald-900"
                  : "border-[#E6E4DD] bg-white text-slate-700 hover:bg-[#FAF9F6] hover:text-slate-950"
              }`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${envHealthDot}`} aria-hidden="true" />
              <Cpu className="h-3.5 w-3.5 text-slate-500" />
              <span className="hidden lg:inline">{t("envAndTools")}</span>
            </button>
            <CapabilitiesPopover
              open={capabilitiesOpen}
              onClose={() => setCapabilitiesOpen(false)}
            />
          </div>

          {/* 2b. Project Dependencies Modal Trigger */}
          <button
            type="button"
            data-testid="project-packages-button"
            aria-expanded={packagesOpen}
            aria-haspopup="dialog"
            aria-label={t("projectDependencies")}
            title={t("projectDependenciesTitle")}
            onClick={() => {
              setCapabilitiesOpen(false);
              setPackagesOpen(true);
            }}
            className={`inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-[11.5px] font-medium transition cursor-pointer ${
              packagesOpen
                ? "border-emerald-600/40 bg-emerald-50/70 text-emerald-900"
                : "border-[#E6E4DD] bg-white text-slate-700 hover:bg-[#FAF9F6] hover:text-slate-950"
            }`}
          >
            <Package className="h-3.5 w-3.5 text-slate-500" />
            <span className="hidden xl:inline">{t("projectDependencies")}</span>
          </button>

          {/* 3. Contextual Export Dossier Button (shown only when right pane is hidden and artifacts exist) */}
          {showHeaderExportDossier ? (
            <button
              type="button"
              data-testid="header-export-dossier-button"
              disabled={!activeSessionId || isExportingDossier}
              aria-label={t("exportDossierAria")}
              title={t("exportDossierTooltip")}
              onClick={() => void handleExportDossier()}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 text-[11.5px] font-medium text-slate-700 transition hover:bg-[#FAF9F6] hover:text-slate-950 disabled:cursor-not-allowed disabled:opacity-45 cursor-pointer"
            >
              {isExportingDossier ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-700" />
              ) : (
                <Archive className="h-3.5 w-3.5 text-slate-500" />
              )}
              <span className="hidden xl:inline">
                {isExportingDossier ? t("exportingDossier") : t("exportDossier")}
              </span>
            </button>
          ) : null}

          {/* 4. Focus Mode & Right Workspace Toggle Cluster */}
          <div className="inline-flex items-center rounded-md border border-[#E6E4DD] bg-white p-0.5">
            <button
              type="button"
              data-testid="toggle-focus-mode-button"
              aria-pressed={isFocusMode}
              aria-label={isFocusMode ? t("focusModeExit") : t("focusModeEnter")}
              title={`${isFocusMode ? t("focusModeExit") : t("focusModeEnter")} (⌘/Ctrl+.)`}
              onClick={toggleFocusMode}
              className={`flex h-6 w-6 items-center justify-center rounded transition cursor-pointer ${
                isFocusMode
                  ? "bg-emerald-50 text-emerald-700"
                  : "text-slate-500 hover:bg-[#F4F3EE] hover:text-slate-900"
              }`}
            >
              {isFocusMode ? (
                <Minimize2 className="h-3.5 w-3.5" />
              ) : (
                <Maximize2 className="h-3.5 w-3.5" />
              )}
            </button>
            <button
              type="button"
              data-testid="toggle-right-sidebar-button"
              aria-label={t("toggleRightSidebar")}
              title={t("toggleRightSidebar")}
              onClick={handleRightToggle}
              className="flex h-6 w-6 items-center justify-center rounded text-slate-500 transition hover:bg-[#F4F3EE] hover:text-slate-900 cursor-pointer"
            >
              {rightSidebarCollapsed || isFocusMode ? (
                <PanelRightOpen className="h-3.5 w-3.5" />
              ) : (
                <PanelRightClose className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Slim dismissible error strip below the 44px bar only when an error exists */}
      {errorMessage ? (
        <div
          data-testid="workspace-error-banner"
          className="flex items-center justify-between gap-2 border-t border-rose-200/80 bg-rose-50/90 px-4 py-1 text-[11.5px] text-rose-800"
        >
          <p className="truncate font-mono" title={errorMessage}>
            {errorMessage}
          </p>
          <button
            type="button"
            aria-label={t("dismissError")}
            onClick={clearErrorMessage}
            className="shrink-0 rounded p-0.5 text-rose-500 hover:bg-rose-100 hover:text-rose-700 cursor-pointer"
          >
            <X className="h-3 w-3" />
          </button>
        </div>
      ) : null}
      <ProjectPackagesModal open={packagesOpen} onClose={() => setPackagesOpen(false)} />
    </header>
  );
}
