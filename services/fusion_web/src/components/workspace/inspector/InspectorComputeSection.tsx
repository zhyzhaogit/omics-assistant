import { useEffect, useRef, useState } from 'react';
import {
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  GitBranch,
  Loader2,
  Package,
  RefreshCw,
  X,
} from 'lucide-react';
import {
  fusionClient,
  type ApiComputeMetrics,
  type ApiProjectPackages,
} from '../../../api/fusionClient';
import { useOmicsStore, type RunSummary } from '../../../store/useOmicsStore';
import { getRunLifecycleStatus } from '../../../store/storeHelpers';
import { formatDurationMs } from '../../../store/reducers/traceReducer';
import { useUiStore } from '../../../store/uiStore';
import { useI18n } from '../../../i18n';
import { cn } from '../../../lib/utils';

export function InspectorComputeSection() {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const runs = useOmicsStore((state) => state.runs);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const telemetryByRun = useOmicsStore((state) => state.telemetryByRun);

  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);
  const packagesModalOpen = useUiStore((state) => state.packagesModalOpen);
  const setPackagesModalOpen = useUiStore((state) => state.setPackagesModalOpen);

  const [computeExpanded, setComputeExpanded] = useState(true);
  const [packagesExpanded, setPackagesExpanded] = useState(false);
  const [runsExpanded, setRunsExpanded] = useState(false);
  const [projectPackages, setProjectPackages] = useState<ApiProjectPackages | null>(null);
  const [loadingPackages, setLoadingPackages] = useState(false);
  const [computeMetrics, setComputeMetrics] = useState<ApiComputeMetrics | null>(null);
  const [loadingMetrics, setLoadingMetrics] = useState(false);
  const prevPackagesModalOpenRef = useRef(packagesModalOpen);

  const refreshComputeMetrics = () => {
    const fetchMetrics = fusionClient.getComputeMetrics?.bind(fusionClient);
    if (typeof fetchMetrics !== 'function') return;
    setLoadingMetrics(true);
    void fetchMetrics()
      .then((res) => {
        if (res && typeof res === 'object') setComputeMetrics(res);
      })
      .catch(() => {})
      .finally(() => setLoadingMetrics(false));
  };

  useEffect(() => {
    refreshComputeMetrics();
  }, [activeSessionId]);

  const fetchPackages = async (projectId: string) => {
    setLoadingPackages(true);
    try {
      const data = await fusionClient.getProjectPackages(projectId);
      setProjectPackages(data);
    } catch {
      setProjectPackages(null);
    } finally {
      setLoadingPackages(false);
    }
  };

  useEffect(() => {
    if (!packagesExpanded || !activeProjectId) return;
    void fetchPackages(activeProjectId);
  }, [packagesExpanded, activeProjectId]);

  useEffect(() => {
    if (
      prevPackagesModalOpenRef.current &&
      !packagesModalOpen &&
      packagesExpanded &&
      activeProjectId
    ) {
      void fetchPackages(activeProjectId);
    }
    prevPackagesModalOpenRef.current = packagesModalOpen;
  }, [packagesModalOpen, packagesExpanded, activeProjectId]);

  const executorProfiles = capabilities?.executor?.profiles ?? [];
  const runtimeStreaming = capabilities?.runtime?.streaming?.mode ?? null;
  const pyPackages = projectPackages?.python?.packages ?? [];
  const rPackages = projectPackages?.r?.packages ?? [];
  const totalCustomPackages = pyPackages.length + rPackages.length;

  const renderRunStatus = (run: RunSummary) => {
    const lifecycle = getRunLifecycleStatus(run);
    if (lifecycle === 'running' || lifecycle === 'pending') {
      return <Loader2 className="h-3 w-3 shrink-0 animate-spin text-blue-600 dark:text-blue-400" />;
    }
    if (lifecycle === 'failed') {
      return <Ban className="h-3 w-3 shrink-0 text-rose-600 dark:text-rose-400" />;
    }
    if (lifecycle === 'cancelled') {
      return <Ban className="h-3 w-3 shrink-0 text-amber-600 dark:text-amber-400" />;
    }
    return <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600 dark:text-emerald-400" />;
  };

  return (
    <section className="flex max-h-[270px] shrink-0 flex-col overflow-hidden">
      <div className="oa-section-underline flex shrink-0 items-center justify-between gap-1 px-2.5 py-2">
        <button
          type="button"
          onClick={() => setComputeExpanded((v) => !v)}
          className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
        >
          {computeExpanded ? (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          )}
          <span className="truncate">{t('inspectorPanelCompute')}</span>
        </button>
        <button
          type="button"
          title={t('inspectorHidePanel')}
          onClick={() => toggleLayoutPanel('compute')}
          className="rounded p-0.5 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
        >
          <X className="h-3 w-3" />
        </button>
      </div>

      {computeExpanded ? (
        <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2.5 text-[11.5px]">
          {computeMetrics?.available ? (
            <div
              data-testid="inspector-compute-metrics"
              className="space-y-1.5 rounded-lg border border-border/20 bg-sidebar/40 p-2 text-[10.5px]"
            >
              <div className="flex items-center justify-between gap-1 font-semibold uppercase tracking-wider text-muted-foreground">
                <span>{t('computeLiveMetricsHeading')}</span>
                <button
                  type="button"
                  onClick={refreshComputeMetrics}
                  disabled={loadingMetrics}
                  className="rounded p-0.5 text-muted-foreground hover:text-foreground cursor-pointer"
                >
                  <RefreshCw className={cn('h-3 w-3', loadingMetrics && 'animate-spin')} />
                </button>
              </div>
              <div className="grid grid-cols-2 gap-1.5 font-mono">
                <div className="rounded border border-border/15 bg-card px-2 py-1">
                  <div className="text-[9.5px] text-muted-foreground">
                    {t('computeLeasesLabel')}
                  </div>
                  <div className="font-semibold text-foreground">
                    {computeMetrics.active_leases} / {computeMetrics.max_concurrent_leases}
                  </div>
                </div>
                <div className="rounded border border-border/15 bg-card px-2 py-1">
                  <div className="text-[9.5px] text-muted-foreground">
                    {t('computeCpuLoadLabel')}
                  </div>
                  <div className="font-semibold text-foreground">
                    {computeMetrics.load_avg_1m} ({computeMetrics.cpu_count}c)
                  </div>
                </div>
                <div className="rounded border border-border/15 bg-card px-2 py-1">
                  <div className="text-[9.5px] text-muted-foreground">
                    {t('computeMemoryLabel')}
                  </div>
                  <div className="font-semibold text-foreground">
                    {computeMetrics.memory_used_pct}%
                  </div>
                </div>
                <div className="rounded border border-border/15 bg-card px-2 py-1">
                  <div className="text-[9.5px] text-muted-foreground">
                    {t('computeDiskFreeLabel')}
                  </div>
                  <div className="font-semibold text-foreground">
                    {(computeMetrics.disk_free_bytes / 1024 ** 3).toFixed(1)} GB
                  </div>
                </div>
              </div>
            </div>
          ) : null}

          <div className="space-y-1">
            <div className="flex items-center justify-between gap-1 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
              <span className="inline-flex items-center gap-1">
                <Cpu className="h-3 w-3" />
                <span>{t('inspectorComputeProfiles')}</span>
              </span>
              {runtimeStreaming ? (
                <span className="rounded bg-accent px-1.5 py-0.5 font-mono text-[9.5px] font-medium normal-case text-foreground">
                  {t('inspectorComputeStreaming')}
                </span>
              ) : null}
            </div>

            {executorProfiles.length > 0 ? (
              <ul className="space-y-1">
                {executorProfiles.map((profile) => (
                  <li
                    key={profile.id}
                    className="flex items-center justify-between gap-2 rounded-md border border-border/20 bg-sidebar/40 px-2 py-1"
                  >
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={cn(
                          'h-1.5 w-1.5 shrink-0 rounded-full',
                          profile.available ? 'bg-emerald-500' : 'bg-muted-foreground/50',
                        )}
                      />
                      <span className="truncate font-mono text-[11px] font-medium text-foreground">
                        {profile.language.toUpperCase()}
                      </span>
                      <span className="truncate font-mono text-[10px] text-muted-foreground">
                        {profile.id}
                      </span>
                    </div>
                    <span
                      className={cn(
                        'shrink-0 text-[10px]',
                        profile.available
                          ? 'text-emerald-700 dark:text-emerald-300'
                          : 'text-muted-foreground',
                      )}
                    >
                      {profile.available
                        ? t('inspectorComputeReady')
                        : t('inspectorComputeUnavailable')}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="text-[11px] text-muted-foreground">{t('inspectorComputeNoData')}</div>
            )}
          </div>

          <div className="border-t border-border/15 pt-2">
            <div className="flex items-center justify-between gap-1">
              <button
                type="button"
                onClick={() => setPackagesExpanded((v) => !v)}
                className="flex min-w-0 items-center gap-1 text-[11.5px] font-medium text-foreground hover:text-foreground/80 cursor-pointer"
              >
                {packagesExpanded ? (
                  <ChevronDown className="h-3 w-3 shrink-0 text-muted-foreground" />
                ) : (
                  <ChevronRight className="h-3 w-3 shrink-0 text-muted-foreground" />
                )}
                <Package className="h-3 w-3 shrink-0 text-muted-foreground" />
                <span className="truncate">{t('inspectorComputePackages')}</span>
                {projectPackages ? (
                  <span className="font-mono text-[10px] text-muted-foreground">
                    ({totalCustomPackages})
                  </span>
                ) : null}
              </button>
              <button
                type="button"
                onClick={() => setPackagesModalOpen(true)}
                className="shrink-0 rounded px-1.5 py-0.5 text-[10.5px] font-medium text-link hover:bg-sidebar-accent hover:underline cursor-pointer"
              >
                {t('inspectorComputeManagePkgs')}
              </button>
            </div>

            {packagesExpanded ? (
              <div className="mt-1.5 space-y-1.5 pl-4">
                {loadingPackages ? (
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    <span>{t('commonLoading')}</span>
                  </div>
                ) : totalCustomPackages === 0 ? (
                  <div className="text-[11px] text-muted-foreground">
                    {t('inspectorComputePackagesEmpty')}
                  </div>
                ) : (
                  <>
                    {pyPackages.length > 0 ? (
                      <div className="space-y-1">
                        <div className="font-mono text-[10px] text-muted-foreground">
                          Python · {t('inspectorComputePackagesCount', { count: pyPackages.length })}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {pyPackages.slice(0, 12).map((pkg) => (
                            <span
                              key={`py-${pkg.name}`}
                              className="rounded border border-border/20 bg-card px-1.5 py-0.5 font-mono text-[10px] text-foreground"
                            >
                              {pkg.name}
                              {pkg.version ? `==${pkg.version}` : ''}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}
                    {rPackages.length > 0 ? (
                      <div className="space-y-1">
                        <div className="font-mono text-[10px] text-muted-foreground">
                          R · {t('inspectorComputePackagesCount', { count: rPackages.length })}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {rPackages.slice(0, 12).map((pkg) => (
                            <span
                              key={`r-${pkg.name}`}
                              className="rounded border border-border/20 bg-card px-1.5 py-0.5 font-mono text-[10px] text-foreground"
                            >
                              {pkg.name}
                              {pkg.version ? ` ${pkg.version}` : ''}
                            </span>
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            ) : null}
          </div>

          <div className="border-t border-border/15 pt-2">
            <button
              type="button"
              onClick={() => setRunsExpanded((v) => !v)}
              className="flex w-full items-center justify-between gap-1 text-[11.5px] font-medium text-foreground hover:text-foreground/80 cursor-pointer"
            >
              <span className="flex items-center gap-1">
                {runsExpanded ? (
                  <ChevronDown className="h-3 w-3 shrink-0 text-muted-foreground" />
                ) : (
                  <ChevronRight className="h-3 w-3 shrink-0 text-muted-foreground" />
                )}
                <GitBranch className="h-3 w-3 shrink-0 text-muted-foreground" />
                <span>{t('inspectorComputeRuns')}</span>
              </span>
              <span className="font-mono text-[10px] text-muted-foreground">{runs.length}</span>
            </button>

            {runsExpanded ? (
              <div className="mt-1.5 space-y-1">
                {runs.length === 0 ? (
                  <div className="pl-4 text-[11px] text-muted-foreground">
                    {t('inspectorComputeNoRuns')}
                  </div>
                ) : (
                  runs.slice(0, 12).map((run) => {
                    const usage = telemetryByRun[run.id];
                    const dur = formatDurationMs(
                      run.startedAt && run.endedAt
                        ? Math.max(0, Date.parse(run.endedAt) - Date.parse(run.startedAt))
                        : null,
                      { running: getRunLifecycleStatus(run) === 'running' },
                    );
                    return (
                      <div
                        key={run.id}
                        className="flex items-center justify-between gap-2 rounded-md border border-border/15 bg-sidebar/35 px-2 py-1 font-mono text-[10.5px]"
                      >
                        <span className="flex min-w-0 items-center gap-1.5">
                          {renderRunStatus(run)}
                          <span className="truncate text-foreground">#{run.id.slice(-8)}</span>
                        </span>
                        <span className="shrink-0 text-muted-foreground">
                          {usage && usage.totalTokens > 0
                            ? `${(usage.totalTokens / 1000).toFixed(1)}k`
                            : dur !== '—'
                              ? dur
                              : run.status}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
