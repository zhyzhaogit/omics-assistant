import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Cpu, Database, FlaskConical, GitBranch, Loader2, Play, ShieldCheck } from 'lucide-react';
import { fusionClient, type ApiProjectFile, type ApiProtocolItem } from '../api/fusionClient';
import { persistActiveProjectId, persistActiveSessionId } from '../store/storeHelpers';
import { useOmicsStore } from '../store/useOmicsStore';
import { useUiStore } from '../store/uiStore';
import { useI18n } from '../i18n';
import { formatCheckName } from '../domain/qualityChecks';
import { cn } from '../lib/utils';

export function ProtocolsPage() {
  const navigate = useNavigate();
  const { t, locale } = useI18n();
  const isZh = locale === 'zh';

  const projects = useOmicsStore((state) => state.projects);
  const isLoading = useOmicsStore((state) => state.isLoading);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const switchSession = useOmicsStore((state) => state.switchSession);
  const ensureRunStreamAttached = useOmicsStore((state) => state.ensureRunStreamAttached);
  const pushToast = useUiStore((state) => state.pushToast);

  const [protocols, setProtocols] = useState<ApiProtocolItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState('');

  const [selectedProjectId, setSelectedProjectId] = useState<string>();
  const targetProjectId =
    projects.find((project) => project.id === selectedProjectId)?.id ??
    projects.find((project) => project.id === activeProjectId)?.id ??
    projects[0]?.id ??
    '';
  const [useDemoCohort, setUseDemoCohort] = useState(true);
  const [files, setFiles] = useState<ApiProjectFile[]>([]);
  const driveFiles = files.filter((file) => file.project_id === targetProjectId);
  const [matrixFileId, setMatrixFileId] = useState('');
  const [metadataFileId, setMetadataFileId] = useState('');
  const [paramEdits, setParamEdits] = useState<Record<string, string>>({});
  const [launching, setLaunching] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void fusionClient
      .listProtocols()
      .then((items) => {
        if (cancelled) return;
        setProtocols(items);
        setSelectedId(items[0]?.id ?? '');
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
  }, [pushToast]);

  const activeProtocol = protocols.find((item) => item.id === selectedId);

  const defaults = Object.fromEntries((activeProtocol?.parameters ?? []).map((param) => [param.key, param.default]));
  const paramValues = { ...defaults, ...paramEdits };

  useEffect(() => {
    setFiles([]);
    setMatrixFileId('');
    setMetadataFileId('');
    if (useDemoCohort || !targetProjectId) return;
    let cancelled = false;
    void fusionClient
      .listProjectFiles(targetProjectId)
      .then((files) => {
        if (cancelled) return;
        const tabular = files.filter(
          (file) => file.project_id === targetProjectId && file.size_bytes > 0 && /\.(csv|tsv)$/i.test(file.name),
        );
        setFiles(tabular);
      })
      .catch((err) => {
        if (!cancelled) pushToast(err instanceof Error ? err.message : String(err), 'error');
      });
    return () => {
      cancelled = true;
    };
  }, [useDemoCohort, targetProjectId, pushToast]);

  const needsMetadata = activeProtocol?.modality === 'bulk_rna_seq' || activeProtocol?.modality === 'single_cell';
  const matrix = driveFiles.find((file) => file.id === matrixFileId);
  const metadata = driveFiles.find((file) => file.id === metadataFileId);
  const missingInputs = !useDemoCohort && (!matrix || (needsMetadata && (!metadata || matrix.name === metadata.name)));
  const invalidParameter = activeProtocol?.parameters.find((param) => {
    const value = String(paramValues[param.key]).trim();
    if (!value) return param.key !== 'covariates';
    if (param.type !== 'number') return false;
    const number = Number(value);
    if (!Number.isFinite(number) || number < 0) return true;
    switch (param.key) {
      case 'fdr_threshold':
        return number === 0 || number > 1;
      case 'max_mw':
        return number === 0;
      case 'min_genes':
        return number === 0 || !Number.isInteger(number);
      case 'max_lipinski_violations':
        return number > 4 || !Number.isInteger(number);
      case 'min_qed':
        return number > 1;
      case 'max_mt_pct':
        return number > 100;
      default:
        return false;
    }
  });
  const canLaunch = !!targetProjectId && !launching && !missingInputs && !invalidParameter;
  const primaryLabel = needsMetadata
    ? isZh
      ? '计数矩阵'
      : 'Count matrix'
    : activeProtocol?.modality === 'clinical_survival'
      ? isZh
        ? '临床队列表'
        : 'Clinical cohort table'
      : isZh
        ? '输入数据表'
        : 'Input table';
  const sourceMessage = useDemoCohort
    ? t('protocolsSourceDemo')
    : missingInputs
      ? needsMetadata
        ? isZh
          ? '请选择非空的计数矩阵与独立的元数据文件。'
          : 'Select separate, nonempty matrix and metadata files.'
        : isZh
          ? '请选择一个非空数据表。'
          : 'Select a nonempty data table.'
      : t('protocolsSourceDrive');
  const handleLaunch = async () => {
    if (!activeProtocol || !canLaunch) return;
    const protocolTitle = isZh ? activeProtocol.title_zh : activeProtocol.title_en;
    setLaunching(true);
    try {
      const launched = await fusionClient.launchProtocol(activeProtocol.id, {
        project_id: targetProjectId,
        title: useDemoCohort ? `[${t('protocolsDemo')}] ${protocolTitle}` : protocolTitle,
        use_demo_cohort: useDemoCohort,
        matrix_project_file_id: useDemoCohort ? null : matrixFileId || null,
        metadata_project_file_id: useDemoCohort || !needsMetadata ? null : metadataFileId,
        parameters: Object.fromEntries(
          activeProtocol.parameters.map((param) => [
            param.key,
            param.type === 'number' ? Number(paramValues[param.key]) : String(paramValues[param.key]).trim(),
          ]),
        ),
      });

      persistActiveProjectId(launched.project_id);
      persistActiveSessionId(launched.session_id);
      await switchSession(launched.session_id);
      if (launched.status === 'failed') {
        pushToast(isZh ? '方案执行失败，请查看任务详情。' : 'Protocol failed. See task details.', 'error');
      } else if (launched.status === 'running' || launched.status === 'queued') {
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
          <h1 className="font-serif text-[28px] leading-tight text-foreground">{t('protocolsTitle')}</h1>
          <p className="max-w-3xl text-[13.5px] leading-relaxed text-muted-foreground">{t('protocolsSubtitle')}</p>
        </header>

        {loading ? (
          <div className="flex items-center gap-2 py-12 text-[13px] text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin text-primary-text" />
            <span>{t('commonLoading')}</span>
          </div>
        ) : protocols.length === 0 ? (
          <p role="status" className="text-sm text-muted-foreground">
            {isZh ? '暂无可用的研究方案。' : 'No research protocols available.'}
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left: Protocol Catalog Cards */}
            <div className="min-w-0 space-y-3 lg:col-span-5">
              {protocols.map((item) => {
                const selected = item.id === activeProtocol?.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-testid={`protocol-card-${item.id}`}
                    aria-pressed={selected}
                    onClick={() => {
                      if (selected) return;
                      setSelectedId(item.id);
                      setMatrixFileId('');
                      setMetadataFileId('');
                      setParamEdits({});
                    }}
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
                        {item.stages.length} {isZh ? '个阶段' : 'Stages'}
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
              <div className="oa-box min-w-0 space-y-5 rounded-2xl bg-card p-5 sm:p-6 lg:col-span-7">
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
                    <span>{isZh ? '执行阶段' : 'Protocol stages'}</span>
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
                    <span className="text-[11px] text-muted-foreground">{isZh ? '计划检查' : 'Planned checks'}</span>
                    {activeProtocol.qc_gates.map((gate) => (
                      <span
                        key={formatCheckName(gate, isZh)}
                        className="rounded border border-border/20 bg-card px-1.5 py-0.5 font-mono text-[10px] text-foreground"
                      >
                        {formatCheckName(gate, isZh)}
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
                      disabled={!targetProjectId}
                      onChange={(e) => setSelectedProjectId(e.target.value)}
                      className="h-9 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12.5px] text-foreground focus-visible:ring-2 focus-visible:ring-primary"
                    >
                      {!targetProjectId && (
                        <option value="">
                          {isLoading ? t('commonLoading') : isZh ? '暂无可用课题' : 'No projects available'}
                        </option>
                      )}
                      {projects.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.title}
                        </option>
                      ))}
                    </select>
                  </label>

                  <div className="space-y-1 text-[12px]">
                    <span className="block font-medium text-foreground">{isZh ? '输入数据来源' : 'Input source'}</span>
                    <div className="flex h-9 items-center gap-1 rounded-lg border border-border/25 bg-sidebar p-0.5 text-[11.5px]">
                      <button
                        type="button"
                        aria-pressed={useDemoCohort}
                        onClick={() => setUseDemoCohort(true)}
                        className={cn(
                          'flex-1 truncate rounded-md px-2 py-1 font-medium transition cursor-pointer',
                          useDemoCohort
                            ? 'bg-card text-foreground shadow-2xs'
                            : 'text-muted-foreground hover:text-foreground',
                        )}
                      >
                        {t('protocolsDemo')}
                      </button>
                      <button
                        type="button"
                        aria-pressed={!useDemoCohort}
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
                  <div
                    className={cn(
                      'grid grid-cols-1 gap-3 rounded-xl border border-border/20 bg-sidebar/35 p-3.5',
                      needsMetadata && 'sm:grid-cols-2',
                    )}
                  >
                    <label className="block space-y-1 text-[12px]">
                      <span className="font-medium text-foreground">
                        <Database className="mr-1 inline h-3.5 w-3.5 text-primary-text" />
                        {primaryLabel}
                      </span>
                      <select
                        required
                        value={matrixFileId}
                        onChange={(e) => {
                          const selected = driveFiles.find((file) => file.id === e.target.value);
                          setMatrixFileId(e.target.value);
                          if (selected && selected.name === metadata?.name) setMetadataFileId('');
                        }}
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
                    {needsMetadata && (
                      <label className="block space-y-1 text-[12px]">
                        <span className="font-medium text-foreground">
                          {isZh ? '元数据（必填）' : 'Metadata (required)'}
                        </span>
                        <select
                          required
                          value={metadataFileId}
                          onChange={(e) => setMetadataFileId(e.target.value)}
                          className="h-8 w-full rounded-md border border-border/30 bg-background px-2 text-[12px] text-foreground"
                        >
                          <option value="">{isZh ? '选择独立的 CSV/TSV…' : 'Select a separate CSV/TSV…'}</option>
                          {driveFiles.map((f) => (
                            <option key={f.id} value={f.id} disabled={f.name === matrix?.name}>
                              {f.name}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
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
                        <span className="font-medium text-foreground">{isZh ? param.label_zh : param.label_en}</span>
                        <input
                          data-testid={`protocol-param-${param.key}`}
                          type={param.type === 'number' ? 'number' : 'text'}
                          step={param.type === 'number' ? 'any' : undefined}
                          required={param.key !== 'covariates'}
                          aria-invalid={invalidParameter?.key === param.key}
                          value={paramValues[param.key]}
                          onChange={(e) => {
                            const value = e.currentTarget.value;
                            setParamEdits((prev) => ({
                              ...prev,
                              [param.key]: value,
                            }));
                          }}
                          className="h-8.5 w-full rounded-lg border border-border/30 bg-background px-2.5 font-mono text-[12px] text-foreground focus-visible:ring-2 focus-visible:ring-primary"
                        />
                      </label>
                    ))}
                  </div>
                </div>

                {/* Launch Footer */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
                  <div role="status" className="min-w-0 flex-1 basis-48 text-[11.5px] text-muted-foreground">
                    {sourceMessage}
                    {invalidParameter && (
                      <p className="text-destructive">
                        {isZh ? `请检查「${invalidParameter.label_zh}」` : `Check ${invalidParameter.label_en}`}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    data-testid="protocol-launch-button"
                    disabled={!canLaunch}
                    onClick={() => void handleLaunch()}
                    className="inline-flex h-9 items-center gap-2 rounded-xl bg-primary px-4 text-[13px] font-medium text-primary-foreground shadow-sm transition hover:brightness-95 disabled:opacity-50 cursor-pointer"
                  >
                    {launching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                    <span>
                      {launching
                        ? t('protocolsLaunching')
                        : useDemoCohort
                          ? t('protocolsLaunchDemo')
                          : t('protocolsLaunchBtn')}
                    </span>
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
