import { Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Ban,
  Check,
  CheckCircle2,
  Clock,
  Code2,
  Copy,
  Crosshair,
  Download,
  ExternalLink,
  FileCheck2,
  FileCode2,
  FileImage,
  FileSpreadsheet,
  FileText,
  Globe,
  Loader2,
  MessageSquarePlus,
  NotebookTabs,
  ShieldCheck,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { useUiStore, type DockedTab } from '../../store/uiStore';
import { useOmicsStore } from '../../store/useOmicsStore';
import { fusionClient } from '../../api/fusionClient';
import { getArtifactRunLabels, parseArtifactSnapshotPath } from '../../store/reducers/artifactReducer';
import { formatLanguageBadge, highlightCode, isCodeFilename } from '../../utils/codeHighlight';
import { formatTraceDisplayTitle, type TraceAccordionRecord } from './TraceAccordion';
import { cn } from '../../lib/utils';
import { useI18n } from '../../i18n';

const ArtifactPreviewPanel = lazy(() =>
  import('../artifacts/ArtifactPreviewContent').then((m) => ({
    default: m.ArtifactPreviewPanel,
  })),
);
const ScientificReportPanel = lazy(() =>
  import('../governance/ScientificReportPanel').then((m) => ({
    default: m.ScientificReportPanel,
  })),
);

function TabFileIcon({ title, path, kind }: { title: string; path: string; kind: 'artifact' | 'file' }) {
  const lower = (path || title).toLowerCase();
  if (/\.(png|jpe?g|svg|gif|webp)$/.test(lower)) {
    return <FileImage className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />;
  }
  if (/\.(csv|tsv|xlsx?|parquet)$/.test(lower)) {
    return <FileSpreadsheet className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />;
  }
  if (lower.endsWith('.ipynb')) {
    return <NotebookTabs className="h-3.5 w-3.5 shrink-0 text-violet-600 dark:text-violet-400" />;
  }
  if (lower.endsWith('.html') || lower.endsWith('.htm')) {
    return <Globe className="h-3.5 w-3.5 shrink-0 text-sky-600 dark:text-sky-400" />;
  }
  if (isCodeFilename(lower)) {
    return <FileCode2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />;
  }
  return (
    <FileText
      className={cn(
        'h-3.5 w-3.5 shrink-0',
        kind === 'file' ? 'text-sky-600 dark:text-sky-400' : 'text-muted-foreground',
      )}
    />
  );
}

function DockedTabIcon({ tab }: { tab: DockedTab }) {
  if (tab.kind === 'report') {
    return <FileCheck2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />;
  }
  if (tab.kind === 'trace') {
    return <Code2 className="h-3.5 w-3.5 shrink-0 text-primary-text" />;
  }
  return <TabFileIcon title={tab.title} path={tab.path} kind={tab.kind} />;
}

function TraceCodeBlock({
  code,
  language,
  onCopy,
  copied,
}: {
  code: string;
  language?: string | null;
  onCopy: () => void;
  copied: boolean;
}) {
  const { t } = useI18n();
  const highlighted = useMemo(() => highlightCode(code, language ?? undefined), [code, language]);
  const badge = formatLanguageBadge(highlighted.language ?? language ?? undefined);

  return (
    <div className="overflow-hidden rounded-xl border border-border/25 bg-card">
      <div className="flex items-center justify-between border-b border-border/15 bg-sidebar/70 px-3 py-1.5 text-[11px]">
        <div className="flex items-center gap-2 font-mono text-muted-foreground">
          <Code2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          <span className="font-semibold uppercase text-foreground">{badge}</span>
          <span>{t('codeLines', { count: highlighted.lines.length })}</span>
        </div>
        <button
          type="button"
          onClick={onCopy}
          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] text-muted-foreground hover:bg-sidebar-accent hover:text-foreground transition-colors cursor-pointer"
        >
          {copied ? (
            <>
              <Check className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
              <span className="text-emerald-700 dark:text-emerald-300">{t('codeCopied')}</span>
            </>
          ) : (
            <>
              <Copy className="h-3 w-3" />
              <span>{t('copyCode')}</span>
            </>
          )}
        </button>
      </div>
      <div className="max-h-[460px] overflow-auto bg-card py-2 font-mono text-[12px] leading-5">
        <table className="w-full border-collapse">
          <tbody>
            {highlighted.lines.map((lineHtml, idx) => (
              <tr key={idx} className="hover:bg-muted/45">
                <td className="w-10 select-none border-r border-border/15 bg-sidebar/40 px-2.5 text-right align-top text-[11px] text-muted-foreground tabular-nums">
                  {idx + 1}
                </td>
                <td className="px-3 align-top whitespace-pre text-foreground">
                  <code className="hljs !bg-transparent !p-0" dangerouslySetInnerHTML={{ __html: lineHtml || ' ' }} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export interface DockedFileViewerProps {
  traces?: TraceAccordionRecord[];
  onLocateTrace?: (traceIdOrStepId: string) => void;
  className?: string;
}

export function DockedFileViewer({ traces = [], onLocateTrace, className }: DockedFileViewerProps) {
  const { t } = useI18n();
  const dockedTabs = useUiStore((state) => state.dockedTabs);
  const activeDockedTabId = useUiStore((state) => state.activeDockedTabId);
  const setActiveDockedTab = useUiStore((state) => state.setActiveDockedTab);
  const closeDockedTab = useUiStore((state) => state.closeDockedTab);
  const clearDockedTabs = useUiStore((state) => state.clearDockedTabs);
  const pushToast = useUiStore((state) => state.pushToast);

  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const runLabels = useMemo(() => getArtifactRunLabels(artifacts), [artifacts]);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const rawTraces = useOmicsStore((state) => state.traces);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const previewArtifactByName = useOmicsStore((state) => state.previewArtifactByName);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);
  const focusStepForArtifact = useOmicsStore((state) => state.focusStepForArtifact);

  const [copiedCode, setCopiedCode] = useState(false);
  const lastFetchedTabRef = useRef<string | null>(null);

  const activeTab = useMemo(
    () => dockedTabs.find((tab) => tab.id === activeDockedTabId) ?? dockedTabs[dockedTabs.length - 1] ?? null,
    [dockedTabs, activeDockedTabId],
  );

  // Ensure switching or opening an artifact/file tab loads its preview into store if not already active.
  useEffect(() => {
    if (!activeTab || (activeTab.kind !== 'artifact' && activeTab.kind !== 'file')) {
      lastFetchedTabRef.current = null;
      return;
    }
    if (activeTab.sessionId && activeTab.sessionId !== activeSessionId) {
      return;
    }
    const targetId = activeTab.kind === 'artifact' ? activeTab.artifactId : activeTab.fileId;
    const alreadyLoaded = artifactPreview.kind !== 'empty' && artifactPreview.artifactId === targetId;
    const requestKey = `${activeSessionId}:${activeTab.kind}:${targetId}`;
    if (alreadyLoaded) {
      lastFetchedTabRef.current = requestKey;
      return;
    }
    if (lastFetchedTabRef.current === requestKey) return;
    lastFetchedTabRef.current = requestKey;
    if (activeTab.kind === 'artifact') {
      void previewArtifact(targetId);
    } else {
      void previewCloudFile(targetId);
    }
  }, [activeTab, activeSessionId, artifactPreview.kind, artifactPreview.artifactId, previewArtifact, previewCloudFile]);

  useEffect(() => {
    setCopiedCode(false);
  }, [activeTab?.id]);

  if (!activeTab) return null;
  if (
    (activeTab.kind === 'report' || activeTab.kind === 'artifact') &&
    activeTab.sessionId &&
    activeTab.sessionId !== activeSessionId
  )
    return null;

  const matchedArtifact =
    activeTab.kind === 'artifact' ? (artifacts.find((a) => a.id === activeTab.artifactId) ?? null) : null;
  const matchedFile = activeTab.kind === 'file' ? (cloudFiles.find((f) => f.id === activeTab.fileId) ?? null) : null;
  const matchedRecord = matchedArtifact ?? matchedFile;
  const snapshot = matchedArtifact?.path ? parseArtifactSnapshotPath(matchedArtifact.path) : null;
  const activeLabel = matchedArtifact && runLabels.get(matchedArtifact.id);

  const activeTrace: TraceAccordionRecord | null = (() => {
    if (activeTab.kind !== 'trace') return null;
    const foundCompacted = traces.find(
      (tr) => tr.id === activeTab.traceId || tr.sourceTraceIds?.includes(activeTab.traceId),
    );
    if (foundCompacted) return foundCompacted;
    const foundRaw = rawTraces.find(
      (tr) => tr.id === activeTab.traceId || tr.sourceTraceIds?.includes(activeTab.traceId),
    );
    return foundRaw ? (foundRaw as TraceAccordionRecord) : null;
  })();

  const downloadHref = (() => {
    if (!activeSessionId || (activeTab.sessionId && activeTab.sessionId !== activeSessionId)) return undefined;
    if (activeTab.kind === 'artifact' && activeTab.artifactId.startsWith('artifact-')) {
      return fusionClient.artifactContentUrl(activeSessionId, activeTab.artifactId);
    }
    if (activeTab.kind === 'file') {
      return fusionClient.fileContentUrl(activeSessionId, activeTab.fileId);
    }
    if (artifactPreview.kind !== 'empty' && artifactPreview.downloadUrl) {
      return artifactPreview.downloadUrl;
    }
    return undefined;
  })();

  const openHref =
    downloadHref ??
    (artifactPreview.kind !== 'empty' ? (artifactPreview.inlineUrl ?? artifactPreview.contentUrl) : undefined);

  const isTargetPreviewLoaded =
    artifactPreview.kind !== 'empty' &&
    ((activeTab.kind === 'artifact' && artifactPreview.artifactId === activeTab.artifactId) ||
      (activeTab.kind === 'file' && artifactPreview.artifactId === activeTab.fileId));

  const handleAskAboutCurrent = () => {
    if (activeTab.kind !== 'artifact' && activeTab.kind !== 'file') return;
    const name = matchedRecord?.filename ?? activeTab.title;
    const path = matchedRecord?.path ?? activeTab.path ?? name;
    const id = activeTab.kind === 'artifact' ? activeTab.artifactId : activeTab.fileId;
    const kind =
      isTargetPreviewLoaded && artifactPreview.kind !== 'empty' ? artifactPreview.kind : matchedRecord?.previewKind;
    addArtifactAnchor({ id, name, path, kind });
    pushToast(t('viewerAnchorAdded', { name }), 'success');
  };

  const handleLocateStep = () => {
    if (activeTab.kind !== 'artifact') return;
    const matchedStep = focusStepForArtifact({
      id: activeTab.artifactId,
      filename: matchedArtifact?.filename ?? activeTab.title,
      path: matchedArtifact?.path ?? activeTab.path,
    });
    if (matchedStep) {
      onLocateTrace?.(matchedStep);
    } else {
      pushToast(t('viewerLocateStepNotFound'), 'info');
    }
  };

  const handleOpenProducedArtifact = async (filename: string) => {
    const found = await previewArtifactByName(filename, activeTrace?.runId);
    if (!found) pushToast(t('artifactReferenceUnresolved'), 'info');
  };

  const handleCopyTraceCode = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code);
      setCopiedCode(true);
      pushToast(t('codeCopied'), 'success');
      window.setTimeout(() => setCopiedCode(false), 1800);
    } catch {
      pushToast(t('toastCopyFailed'), 'error');
    }
  };

  const traceStatusMeta = (tr: TraceAccordionRecord) => {
    if (tr.terminalOutcome === 'cancelled' || tr.stopProof) {
      return {
        label: t('viewerStatusCancelled'),
        cls: 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300',
        Icon: Ban,
      };
    }
    if (tr.status === 'in_progress') {
      return {
        label: t('taskDetailTraceRunning'),
        cls: 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300',
        Icon: Loader2,
      };
    }
    if (tr.status === 'failed') {
      return {
        label: t('taskDetailTraceFailed'),
        cls: 'border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300',
        Icon: AlertCircle,
      };
    }
    if (tr.status === 'pending') {
      return {
        label: t('viewerStatusPending'),
        cls: 'border-border/25 bg-muted text-muted-foreground',
        Icon: Clock,
      };
    }
    return {
      label: t('taskDetailTraceCompleted'),
      cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
      Icon: CheckCircle2,
    };
  };

  return (
    <section
      data-testid="docked-file-viewer"
      className={cn('flex h-full min-w-[280px] flex-1 flex-col overflow-hidden bg-background oa-border-l', className)}
    >
      {/* Dynamic Multi-Tab Strip */}
      <div className="flex h-9 shrink-0 items-center gap-1 border-b border-border/25 bg-sidebar/80 px-1.5">
        <div role="tablist" className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
          {dockedTabs.map((tab) => {
            const isActive = tab.id === activeTab.id;
            const label =
              tab.kind === 'artifact' && (!tab.sessionId || tab.sessionId === activeSessionId)
                ? runLabels.get(tab.artifactId)
                : undefined;
            return (
              <div
                key={tab.id}
                className={cn(
                  'group flex h-7 shrink-0 items-center gap-1.5 rounded-md border pr-2 text-[12px] transition-colors',
                  label ? 'max-w-[250px]' : 'max-w-[190px]',
                  isActive
                    ? tab.kind === 'trace'
                      ? 'border-border/40 bg-accent font-medium text-foreground'
                      : 'border-border/35 bg-background font-medium text-foreground'
                    : 'border-transparent text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                )}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  aria-label={label?.name ?? tab.title}
                  title={label?.title ?? tab.title}
                  onClick={() => setActiveDockedTab(tab.id)}
                  className="flex h-full min-w-0 cursor-pointer items-center gap-1.5 rounded pl-2 focus-visible:outline-offset-[-2px]"
                >
                  <DockedTabIcon tab={tab} />
                  <span className="truncate">{tab.title}</span>
                  {label ? (
                    <span title={label.runId} className="shrink-0 font-mono text-[10.5px]">
                      {label.tag}
                    </span>
                  ) : null}
                </button>
                <button
                  type="button"
                  aria-label={label ? t('viewerCloseTabAria', { title: label.name }) : t('viewerCloseTab')}
                  onClick={() => closeDockedTab(tab.id)}
                  className="shrink-0 rounded p-0.5 opacity-65 transition-opacity hover:bg-sidebar-accent group-hover:opacity-100 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            );
          })}
        </div>
        {dockedTabs.length > 1 ? (
          <button
            type="button"
            title={t('viewerCloseAllTabs')}
            onClick={() => clearDockedTabs()}
            className="shrink-0 rounded px-1.5 py-1 text-[11px] font-medium text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
          >
            {t('commonClear')}
          </button>
        ) : null}
      </div>

      {/* Active Tab Body */}
      {activeTab.kind === 'report' ? (
        <div className="min-h-0 flex-1 overflow-hidden">
          <Suspense
            fallback={
              <div className="flex items-center justify-center gap-2 py-12 text-[12.5px] text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
                <span>{t('viewerLoading')}</span>
              </div>
            }
          >
            <ScientificReportPanel runId={activeTab.runId} onBack={() => closeDockedTab(activeTab.id)} />
          </Suspense>
        </div>
      ) : activeTab.kind === 'trace' ? (
        <div className="min-h-0 flex-1 overflow-y-auto p-4 space-y-4">
          {!activeTrace ? (
            <div className="rounded-xl border border-dashed border-border/30 bg-sidebar/40 p-6 text-center text-[13px] text-muted-foreground">
              {t('viewerTraceNotFound')}
            </div>
          ) : (
            (() => {
              const status = traceStatusMeta(activeTrace);
              const StatusIcon = status.Icon;
              const langBadge = activeTrace.language
                ? formatLanguageBadge(activeTrace.language)
                : (activeTrace.toolName ?? 'TOOL');
              const hasStdout = Boolean(activeTrace.stdout && activeTrace.stdout.length > 0);
              const hasStderr = Boolean(activeTrace.stderr && activeTrace.stderr.length > 0);

              return (
                <>
                  {/* Trace Header */}
                  <div className="space-y-2 border-b border-border/15 pb-3">
                    <h3 className="text-[15.5px] font-semibold leading-snug text-foreground">
                      {formatTraceDisplayTitle(activeTrace.title, t('brandName'))}
                    </h3>
                    <div className="flex flex-wrap items-center gap-2 text-[11.5px]">
                      <span className="inline-flex items-center gap-1 rounded-md border border-border/25 bg-accent/60 px-2 py-0.5 font-mono text-foreground">
                        {activeTrace.code ? <Code2 className="h-3 w-3" /> : <Wrench className="h-3 w-3" />}
                        <span>{langBadge}</span>
                      </span>
                      <span
                        className={cn(
                          'inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-medium',
                          status.cls,
                        )}
                      >
                        <StatusIcon className={cn('h-3 w-3', activeTrace.status === 'in_progress' && 'animate-spin')} />
                        <span>{status.label}</span>
                      </span>
                      {activeTrace.duration && activeTrace.duration !== '—' ? (
                        <span className="inline-flex items-center gap-1 font-mono text-muted-foreground">
                          <Clock className="h-3.5 w-3.5" />
                          <span>{activeTrace.duration}</span>
                        </span>
                      ) : null}
                    </div>
                  </div>

                  {/* Stop Proof Receipt */}
                  {activeTrace.stopProof ? (
                    <div
                      data-testid="viewer-stop-proof"
                      className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 space-y-2 text-[12.5px]"
                    >
                      <div className="flex items-center gap-2 font-semibold text-amber-900 dark:text-amber-200">
                        <ShieldCheck className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                        <span>{t('durableStopProofTitle')}</span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-medium">
                        {activeTrace.stopProof.accepted ? (
                          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/15 px-2 py-0.5 text-emerald-800 dark:text-emerald-300">
                            {t('viewerStopProofAccepted')}
                          </span>
                        ) : null}
                        <span
                          className={cn(
                            'rounded-full border px-2 py-0.5',
                            activeTrace.stopProof.terminated
                              ? 'border-emerald-500/30 bg-emerald-500/15 text-emerald-800 dark:text-emerald-300'
                              : 'border-amber-500/30 bg-amber-500/15 text-amber-800 dark:text-amber-300',
                          )}
                        >
                          {activeTrace.stopProof.terminated
                            ? t('viewerStopProofTerminated')
                            : t('viewerStopProofPending')}
                        </span>
                        {activeTrace.stopProof.namespaceReset ? (
                          <span className="rounded-full border border-sky-500/30 bg-sky-500/15 px-2 py-0.5 text-sky-800 dark:text-sky-300">
                            {t('viewerStopProofNamespaceReset')}
                          </span>
                        ) : null}
                      </div>
                      {activeTrace.stopProof.cancelledBy ? (
                        <div className="text-[11.5px] text-muted-foreground font-mono">
                          {t('durableStopCancelledBy', { by: activeTrace.stopProof.cancelledBy })}
                        </div>
                      ) : null}
                      {activeTrace.stopProof.summary ? (
                        <p className="text-[12px] leading-relaxed text-foreground/90">
                          {activeTrace.stopProof.summary}
                        </p>
                      ) : null}
                    </div>
                  ) : null}

                  {/* Highlighted Code Input */}
                  {activeTrace.code ? (
                    <div className="space-y-1.5">
                      <div className="text-[11px] font-mono uppercase tracking-wider text-muted-foreground">
                        {t('viewerTraceCommandLabel')}
                      </div>
                      <TraceCodeBlock
                        code={activeTrace.code}
                        language={activeTrace.language ?? activeTrace.toolName}
                        copied={copiedCode}
                        onCopy={() => void handleCopyTraceCode(activeTrace.code!)}
                      />
                    </div>
                  ) : activeTrace.details && !hasStdout && !hasStderr ? (
                    <div className="rounded-xl border border-border/20 bg-sidebar/40 p-3.5 text-[12.5px] leading-relaxed text-foreground whitespace-pre-wrap font-mono">
                      {activeTrace.details}
                    </div>
                  ) : null}

                  {/* Separate STDERR Stream (never short-circuited behind stdout!) */}
                  {hasStderr ? (
                    <div
                      data-testid="viewer-trace-stderr"
                      className="overflow-hidden rounded-xl border border-rose-500/30 bg-rose-500/10"
                    >
                      <div className="flex items-center justify-between border-b border-rose-500/20 bg-rose-500/15 px-3 py-1.5 text-[11px] font-semibold text-rose-800 dark:text-rose-200">
                        <span className="inline-flex items-center gap-1.5">
                          <AlertCircle className="h-3.5 w-3.5" />
                          <span>{t('viewerTraceErrorLabel')}</span>
                        </span>
                        <span className="font-mono text-[10px]">STDERR</span>
                      </div>
                      <pre className="max-h-72 overflow-auto p-3 font-mono text-[11.5px] leading-5 whitespace-pre-wrap text-rose-900 dark:text-rose-100">
                        {activeTrace.stderr}
                      </pre>
                    </div>
                  ) : null}

                  {/* Separate STDOUT Stream */}
                  {hasStdout ? (
                    <div
                      data-testid="viewer-trace-stdout"
                      className="overflow-hidden rounded-xl border border-border/25 bg-sidebar/50"
                    >
                      <div className="flex items-center justify-between border-b border-border/15 bg-muted/60 px-3 py-1.5 text-[11px] font-medium text-foreground">
                        <span className="inline-flex items-center gap-1.5">
                          <Terminal className="h-3.5 w-3.5 text-muted-foreground" />
                          <span>{t('viewerTraceOutputLabel')}</span>
                        </span>
                        <span className="font-mono text-[10px] text-muted-foreground">STDOUT</span>
                      </div>
                      <pre className="max-h-80 overflow-auto p-3 font-mono text-[11.5px] leading-5 whitespace-pre-wrap text-foreground">
                        {activeTrace.stdout}
                      </pre>
                    </div>
                  ) : null}

                  {/* Produced Artifact Chips */}
                  {activeTrace.artifactNames && activeTrace.artifactNames.length > 0 ? (
                    <div className="space-y-1.5 pt-1">
                      <div className="text-[11px] font-mono uppercase tracking-wider text-muted-foreground">
                        {t('taskDetailProducedFiles')}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeTrace.artifactNames.map((fname) => (
                          <button
                            key={fname}
                            type="button"
                            onClick={() => void handleOpenProducedArtifact(fname)}
                            className="inline-flex items-center gap-1.5 rounded-md border border-border/30 bg-card px-2.5 py-1 font-mono text-[11.5px] text-emerald-700 dark:text-emerald-300 hover:border-emerald-500/40 hover:bg-emerald-500/10 transition-colors cursor-pointer"
                          >
                            <FileText className="h-3 w-3" />
                            <span>{fname}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </>
              );
            })()
          )}
        </div>
      ) : (
        /* Artifact / File Tab Body */
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border/20 bg-sidebar/50 px-4 py-2.5">
            <div className="min-w-[160px] flex-1">
              <div
                className="flex items-center gap-1.5 text-[13.5px] font-semibold text-foreground"
                title={activeLabel?.title ?? matchedRecord?.filename ?? activeTab.title}
              >
                <span className="truncate">{matchedRecord?.filename ?? activeTab.title}</span>
                {activeLabel ? (
                  <span
                    title={activeLabel.runId}
                    className="shrink-0 font-mono text-[11px] font-normal text-muted-foreground"
                  >
                    {activeLabel.tag}
                  </span>
                ) : null}
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[11px] text-muted-foreground">
                <span className="truncate max-w-full" title={snapshot?.sourcePath ?? activeTab.path}>
                  {snapshot?.sourcePath ?? activeTab.path}
                </span>
                {matchedRecord?.size ? (
                  <>
                    <span>·</span>
                    <span>{matchedRecord.size}</span>
                  </>
                ) : null}
                {matchedArtifact?.sha256 ? (
                  <span
                    title={`${t('viewerSha256Label')}: ${matchedArtifact.sha256}`}
                    className="rounded bg-muted px-1.5 py-0.5 text-[10px]"
                  >
                    sha256:{matchedArtifact.sha256.slice(0, 8)}
                  </span>
                ) : null}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                data-testid="viewer-ask-about-button"
                aria-label={t('viewerAskAboutBtn')}
                onClick={handleAskAboutCurrent}
                className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2 text-[11.5px] font-medium text-foreground hover:bg-sidebar-accent transition-colors cursor-pointer"
              >
                <MessageSquarePlus className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                <span className="hidden sm:inline">{t('viewerAskAboutBtn')}</span>
              </button>

              {activeTab.kind === 'artifact' ? (
                <button
                  type="button"
                  data-testid="viewer-locate-step-button"
                  aria-label={t('viewerLocateStepBtn')}
                  onClick={handleLocateStep}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2 text-[11.5px] font-medium text-foreground hover:bg-sidebar-accent transition-colors cursor-pointer"
                >
                  <Crosshair className="h-3.5 w-3.5 text-muted-foreground" />
                  <span className="hidden sm:inline">{t('viewerLocateStepBtn')}</span>
                </button>
              ) : null}

              {openHref ? (
                <a
                  href={openHref}
                  target="_blank"
                  rel="noreferrer noopener"
                  title={t('viewerOpenInNewTab')}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-border/25 bg-card px-2 text-[11.5px] font-medium text-foreground hover:bg-sidebar-accent transition-colors"
                >
                  <ExternalLink className="h-3.5 w-3.5 text-muted-foreground" />
                </a>
              ) : null}

              {downloadHref ? (
                <a
                  href={downloadHref}
                  download
                  title={t('viewerDownloadFile')}
                  className="inline-flex h-7 items-center gap-1 rounded-md border border-border bg-primary px-2.5 text-[11.5px] font-medium text-primary-foreground hover:brightness-95 transition-colors"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">{t('download')}</span>
                </a>
              ) : null}
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {isTargetPreviewLoaded ? (
              <Suspense
                fallback={
                  <div className="flex items-center justify-center gap-2 py-12 text-[12.5px] text-muted-foreground">
                    <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
                    <span>{t('viewerLoading')}</span>
                  </div>
                }
              >
                <ArtifactPreviewPanel preview={artifactPreview} expanded />
              </Suspense>
            ) : (
              <div className="flex items-center justify-center gap-2 py-12 text-[12.5px] text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin text-emerald-600 dark:text-emerald-400" />
                <span>{t('viewerLoading')}</span>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
