import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  Database,
  FlaskConical,
  GitBranch,
  Loader2,
  Play,
  ShieldCheck,
} from 'lucide-react';
import {
  fusionClient,
  type ApiProjectFile,
  type ApiProtocolItem,
} from '../api/fusionClient';
import { persistActiveProjectId, persistActiveSessionId } from '../store/storeHelpers';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { cn } from '../lib/utils';

export function ProtocolsPage() {
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const isZh = locale === 'zh';

  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const switchSession = useOmicsStore((state) => state.switchSession);
  const ensureRunStreamAttached = useOmicsStore((state) => state.ensureRunStreamAttached);
  const pushToast = useUiStore((state) => state.pushToast);

  const [protocols, setProtocols] = useState<ApiProtocolItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string>('dual_engine_consensus_deg');

  const [targetProjectId, setTargetProjectId] = useState<string>(
    activeProjectId || projects[0]?.id || 'default',
  );
  const [useDemoCohort, setUseDemoCohort] = useState(true);
  const [driveFiles, setDriveFiles] = useState<ApiProjectFile[]>([]);
  const [matrixFileId, setMatrixFileId] = useState('');
  const [metadataFileId, setMetadataFileId] = useState('');
  const [paramValues, setParamValues] = useState<Record<string, string | number>>({});
  const [launching, setLaunching] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void fusionClient
      .listProtocols()
      .then((items) => {
        if (cancelled) return;
        setProtocols(items);
        if (items.length > 0 && !items.some((p) => p.id === selectedId)) {
          setSelectedId(items[0].id);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          pushToast(err instanceof Error ? err.message : String(err), 'error');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!targetProjectId && projects.length > 0) {
      setTargetProjectId(activeProjectId || projects[0].id);
    }
  }, [activeProjectId, projects, targetProjectId]);

  const activeProtocol = useMemo(
    () => protocols.find((p) => p.id === selectedId) ?? protocols[0] ?? null,
    [protocols, selectedId],
  );

  useEffect(() => {
    if (!activeProtocol) return;
    const defaults: Record<string, string | number> = {};
    for (const param of activeProtocol.parameters) {
      defaults[param.key] = param.default;
    }
    setParamValues(defaults);
  }, [activeProtocol]);

  useEffect(() => {
    if (useDemoCohort || !targetProjectId) return;
    void fusionClient
      .listProjectFiles(targetProjectId)
      .then((files) => {
        const tabular = files.filter((f) => /\.(csv|tsv)$/i.test(f.name));
        setDriveFiles(tabular);
        if (tabular.length >= 1) setMatrixFileId(tabular[0].id);
        if (tabular.length >= 2) setMetadataFileId(tabular[1].id);
      })
      .catch(() => setDriveFiles([]));
  }, [useDemoCohort, targetProjectId]);

  const handleLaunch = async () => {
    if (!activeProtocol || launching) return;
    setLaunching(true);
    try {
      const launched = await fusionClient.launchProtocol(activeProtocol.id, {
        project_id: targetProjectId || undefined,
        title: isZh ? activeProtocol.title_zh : activeProtocol.title_en,
        use_demo_cohort: useDemoCohort,
        matrix_project_file_id: useDemoCohort ? null : matrixFileId || null,
        metadata_project_file_id: useDemoCohort ? null : metadataFileId || null,
        parameters: paramValues,
      });

      persistActiveProjectId(launched.project_id);
      persistActiveSessionId(launched.session_id);
      await switchSession(launched.session_id);
      if (launched.status === 'running' || launched.status === 'queued') {
        ensureRunStreamAttached(launched.session_id, launched.run_id);
      }
      navigate(
        `/app/projects/${encodeURIComponent(launched.project_id)}/tasks/${encodeURIComponent(launched.session_id)}`,
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : String(err), 'error');
    } finally {
      setLaunching(false);
    }
  };

  return (
    <div
      data-testid="protocols-hub-page"
      className="flex h-full min-h-0 flex-1 flex-col overflow-y-auto bg-background px-6 py-7 text-foreground"
    >
      <div className="mx-auto w-full max-w-5xl space-y-6">
        {/* Header */}
        <header className="space-y-2 border-b border-hairline pb-5">
          <div className="oa-seal-badge inline-flex items-center gap-1.5 rounded-full px-3 py-0.5 font-mono text-[11px] font-semibold">
            <FlaskConical className="h-3.5 w-3.5" />
            <span>{t('protocolsBadge')}</span>
          </div>
          <h1 className="font-serif text-[28px] leading-tight text-foreground">
            {t('protocolsTitle')}
          </h1>
          <p className="max-w-3xl text-[13.5px] leading-relaxed text-muted-foreground">
            {t('protocolsSubtitle')}
          </p>
        </header>

        {loading ? (
          <div className="flex items-center gap-2 py-12 text-[13px] text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin text-primary-text" />
            <span>{t('commonLoading')}</span>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left: Protocol Catalog Cards */}
            <div className="space-y-3 lg:col-span-5">
              {protocols.map((item) => {
                const selected = item.id === activeProtocol?.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-testid={`protocol-card-${item.id}`}
                    onClick={() => setSelectedId(item.id)}
                    className={cn(
                      'w-full rounded-2xl border p-4 text-left transition-all cursor-pointer',
                      selected
                        ? 'border-primary bg-card shadow-md ring-1 ring-primary/40'
                        : 'border-border/25 bg-sidebar/55 hover:border-border/60 hover:bg-card',
                    )}
                  >
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        {item.runtimes.map((rt) => (
                          <span
                            key={rt}
                            className="rounded bg-secondary px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-secondary-foreground"
                          >
                            {rt}
                          </span>
                        ))}
                      </div>
                      <span className="font-mono text-[10.5px] text-muted-foreground">
                        {item.stages.length} {isZh ? '阶段 DAG' : 'Stages'}
                      </span>
                    </div>
                    <h2 className="text-[14.5px] font-semibold leading-snug text-foreground">
                      {isZh ? item.title_zh : item.title_en}
                    </h2>
                    <p className="mt-1.5 line-clamp-2 text-[12px] leading-relaxed text-muted-foreground">
                      {isZh ? item.summary_zh : item.summary_en}
                    </p>
                  </button>
                );
              })}
            </div>

            {/* Right: Stage DAG & Parameterized Launchpad */}
            {activeProtocol ? (
              <div className="oa-box space-y-5 rounded-2xl bg-card p-5 sm:p-6 lg:col-span-7">
                <div>
                  <h2 className="font-serif text-[20px] font-semibold text-foreground">
                    {isZh ? activeProtocol.title_zh : activeProtocol.title_en}
                  </h2>
                  <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">
                    {isZh ? activeProtocol.summary_zh : activeProtocol.summary_en}
                  </p>
                </div>

                {/* Stage DAG Pipeline Visualization */}
                <div className="space-y-2 rounded-xl border border-border/20 bg-sidebar/45 p-4">
                  <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-primary-text">
                    <GitBranch className="h-3.5 w-3.5" />
                    <span>{isZh ? '可复现流水线阶段拓扑 (Stage DAG)' : 'Reproducible Stage DAG'}</span>
                  </div>
                  <ol className="space-y-2 pt-1">
                    {activeProtocol.stages.map((st, idx) => (
                      <li
                        key={st.id}
                        className="flex items-center gap-3 rounded-lg border border-border/20 bg-card px-3 py-2 text-[12.5px]"
                      >
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-primary font-mono text-[11px] font-semibold text-primary-foreground">
                          {idx + 1}
                        </span>
                        <span className="min-w-0 flex-1 font-medium text-foreground">
                          {isZh ? st.title_zh : st.title_en}
                        </span>
                        <span className="shrink-0 rounded bg-muted px-2 py-0.5 font-mono text-[10.5px] uppercase text-muted-foreground">
                          {st.language}
                        </span>
                      </li>
                    ))}
                  </ol>

                  <div className="flex flex-wrap items-center gap-1.5 border-t border-border/15 pt-2.5">
                    <ShieldCheck className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
                    <span className="text-[11px] text-muted-foreground">
                      {isZh ? '确定性质控门禁：' : 'Deterministic QC Gates:'}
                    </span>
                    {activeProtocol.qc_gates.map((gate) => (
                      <span
                        key={gate}
                        className="rounded border border-border/20 bg-card px-1.5 py-0.5 font-mono text-[10px] text-foreground"
                      >
                        {gate}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Target Project & Cohort Input Source */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="block space-y-1 text-[12px]">
                    <span className="font-medium text-foreground">
                      {isZh ? '归属研究课题' : 'Target Study Project'}
                    </span>
                    <select
                      data-testid="protocol-project-select"
                      value={targetProjectId}
                      onChange={(e) => setTargetProjectId(e.target.value)}
                      className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground outline-none focus:border-border"
                    >
                      {projects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.title}
                        </option>
                      ))}
                    </select>
                  </label>

                  <div className="space-y-1 text-[12px]">
                    <span className="block font-medium text-foreground">
                      {isZh ? '输入数据来源' : 'Input Cohort Source'}
                    </span>
                    <div className="flex h-9 items-center gap-1 rounded-lg border border-border/25 bg-sidebar p-0.5 text-[11.5px]">
                      <button
                        type="button"
                        onClick={() => setUseDemoCohort(true)}
                        className={cn(
                          'flex-1 truncate rounded-md px-2 py-1 font-medium transition cursor-pointer',
                          useDemoCohort
                            ? 'bg-card text-foreground shadow-2xs'
                            : 'text-muted-foreground hover:text-foreground',
                        )}
                      >
                        {isZh ? '基准验证队列' : 'Benchmark Cohort'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setUseDemoCohort(false)}
                        className={cn(
                          'flex-1 truncate rounded-md px-2 py-1 font-medium transition cursor-pointer',
                          !useDemoCohort
                            ? 'bg-card text-foreground shadow-2xs'
                            : 'text-muted-foreground hover:text-foreground',
                        )}
                      >
                        {isZh ? '课题共享资料库' : 'Shared Drive'}
                      </button>
                    </div>
                  </div>
                </div>

                {!useDemoCohort ? (
                  <div className="grid grid-cols-1 gap-3 rounded-xl border border-border/20 bg-sidebar/35 p-3.5 sm:grid-cols-2">
                    <label className="block space-y-1 text-[12px]">
                      <span className="font-medium text-foreground">
                        <Database className="mr-1 inline h-3.5 w-3.5 text-primary-text" />
                        {isZh ? '主数据矩阵 / 分子表' : 'Primary Matrix / Table'}
                      </span>
                      <select
                        value={matrixFileId}
                        onChange={(e) => setMatrixFileId(e.target.value)}
                        className="h-8 w-full rounded-md border border-border/30 bg-background px-2 text-[12px] text-foreground"
                      >
                        <option value="">{isZh ? '选择 CSV/TSV…' : 'Select CSV/TSV…'}</option>
                        {driveFiles.map((f) => (
                          <option key={f.id} value={f.id}>
                            {f.name}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="block space-y-1 text-[12px]">
                      <span className="font-medium text-foreground">
                        {isZh ? '样本元数据（可选）' : 'Sample Metadata (optional)'}
                      </span>
                      <select
                        value={metadataFileId}
                        onChange={(e) => setMetadataFileId(e.target.value)}
                        className="h-8 w-full rounded-md border border-border/30 bg-background px-2 text-[12px] text-foreground"
                      >
                        <option value="">{isZh ? '同主表 / 无独立元数据' : 'Same / None'}</option>
                        {driveFiles.map((f) => (
                          <option key={f.id} value={f.id}>
                            {f.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                ) : null}

                {/* Parameter Inputs */}
                <div className="space-y-2.5">
                  <div className="flex items-center gap-1.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                    <Cpu className="h-3.5 w-3.5" />
                    <span>{isZh ? '协议统计与筛选参数' : 'Protocol Parameters'}</span>
                  </div>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {activeProtocol.parameters.map((param) => (
                      <label key={param.key} className="block space-y-1 text-[12px]">
                        <span className="font-medium text-foreground">
                          {isZh ? param.label_zh : param.label_en}
                        </span>
                        <input
                          data-testid={`protocol-param-${param.key}`}
                          type={param.type === 'number' ? 'number' : 'text'}
                          step={param.type === 'number' ? 'any' : undefined}
                          value={paramValues[param.key] ?? param.default}
                          onChange={(e) =>
                            setParamValues((prev) => ({
                              ...prev,
                              [param.key]:
                                param.type === 'number' ? Number(e.target.value) : e.target.value,
                            }))
                          }
                          className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2.5 font-mono text-[12px] text-foreground outline-none focus:border-border"
                        />
                      </label>
                    ))}
                  </div>
                </div>

                {/* Launch Footer */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
                  <div className="flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                    <span>
                      {useDemoCohort ? t('protocolsSourceDemo') : t('protocolsSourceDrive')}
                    </span>
                  </div>
                  <button
                    type="button"
                    data-testid="protocol-launch-button"
                    disabled={launching || (!useDemoCohort && !matrixFileId)}
                    onClick={() => void handleLaunch()}
                    className="inline-flex h-9 items-center gap-2 rounded-xl bg-primary px-4 text-[13px] font-medium text-primary-foreground shadow-sm transition hover:brightness-95 disabled:opacity-50 cursor-pointer"
                  >
                    {launching ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Play className="h-4 w-4" />
                    )}
                    <span>{launching ? t('protocolsLaunching') : t('protocolsLaunchBtn')}</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
