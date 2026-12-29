import { useMemo } from 'react';
import { CheckCircle2, Circle, Database, FileCheck2, Globe } from 'lucide-react';
import { useI18n } from '../../i18n';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { getRunLifecycleStatus, selectLatestRun } from '../../store/storeHelpers';
import { parseArtifactSnapshotPath, resolveArtifactReference } from '../../store/reducers/artifactReducer';
import type { Artifact } from '../../store/storeHelpers';

const PUBLIC_SOURCE_PATTERNS: { label: string; pattern: RegExp }[] = [
  { label: 'cBioPortal', pattern: /\bcbioportal\b/i },
  { label: 'TCGA', pattern: /\btcga(?:-[a-z0-9]+)?\b/i },
  { label: 'GEO', pattern: /\b(?:ncbi\s+geo|gse\d{3,})\b/i },
  { label: 'ChEMBL', pattern: /\bchembl\b/i },
  { label: 'PubMed', pattern: /\bpubmed\b/i },
  { label: 'Ensembl', pattern: /\bensembl\b/i },
  { label: 'UniProt', pattern: /\buniprot\b/i },
];

const MENTIONED_FILE_RE =
  /(?<![\w./-])((?:[\w.-]+\/)*[a-zA-Z0-9][a-zA-Z0-9._-]{0,64}\.(?:csv|tsv|png|pdf|svg|jpg|jpeg|html|json|xlsx|py|R|ipynb))\b/g;

export function detectPublicDataSources(texts: string[]): string[] {
  const combined = texts.join('\n');
  if (!combined.trim()) return [];
  const found: string[] = [];
  for (const entry of PUBLIC_SOURCE_PATTERNS) {
    if (entry.pattern.test(combined)) {
      found.push(entry.label);
    }
  }
  return found;
}

function extractMentionedFilenames(text: string, inputPaths: string[]): string[] {
  const names = new Set<string>();
  const inputs = new Set(inputPaths.flatMap((path) => [path, path.split('/').pop()!]));
  for (const match of text.matchAll(MENTIONED_FILE_RE)) {
    const name = match[1];
    if (inputs.has(name.replace(/^(\.\/)+/, ''))) continue;
    names.add(name);
    if (names.size === 6) break;
  }
  return [...names];
}

interface AnalysisOverviewCardProps {
  deliverables: Artifact[];
}

export function AnalysisOverviewCard({ deliverables }: AnalysisOverviewCardProps) {
  const { locale } = useI18n();
  const isZh = locale === 'zh';
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const runs = useOmicsStore((state) => state.runs);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const traces = useOmicsStore((state) => state.traces);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const openDockedTab = useUiStore((state) => state.openDockedTab);

  const currentRun = isStreaming ? runs.find((run) => run.id === activeRunId) : selectLatestRun(runs);
  const runId = isStreaming ? activeRunId : currentRun?.id;
  const userText = useOmicsStore(({ messages }) => {
    if (!runId) return '';
    for (let i = messages.length - 1; i >= 0; i--) {
      const message = messages[i];
      if (message.role !== 'user') continue;
      if (message.runId === runId) return message.content;
      if (!message.runId && runs.length === 1 && runs[0].id === runId) return message.content;
    }
    return '';
  });

  const publicSources = useMemo(() => {
    if (!runId) return [];
    const traceTexts = traces
      .filter((trace) => trace.runId === runId)
      .slice(0, 20)
      .map((trace) => `${trace.title} ${trace.code ?? ''}`);
    return detectPublicDataSources([userText, ...traceTexts]);
  }, [runId, userText, traces]);

  // A later upload or deletion must not change the inputs shown for a completed run.
  const boundPaths = currentRun?.inputPaths;
  const paths = useMemo(
    () => boundPaths ?? cloudFiles.map((file) => file.path || file.filename),
    [boundPaths, cloudFiles],
  );
  const mentionedFiles = useMemo(() => extractMentionedFilenames(userText, paths), [userText, paths]);

  const runStatus = currentRun ? getRunLifecycleStatus(currentRun) : isStreaming ? 'running' : null;

  const runDeliverables = useMemo(() => {
    if (!runId) return [];
    return deliverables.filter((item) => {
      if (item.sizeBytes === 0) return false;
      const snapshot = parseArtifactSnapshotPath(item.path ?? '');
      return snapshot ? snapshot.runId === runId : runs.length === 1 && runs[0].id === runId;
    });
  }, [deliverables, runId, runs]);

  const fileMentions = mentionedFiles.map((filename) => {
    const artifact = resolveArtifactReference(runDeliverables, filename);
    const ambiguous = !artifact && runDeliverables.some((item) => resolveArtifactReference([item], filename));
    return { filename, artifact, ambiguous };
  });

  const hasContent =
    currentRun?.useDemoCohort !== undefined ||
    publicSources.length > 0 ||
    mentionedFiles.length > 0 ||
    runDeliverables.length > 0 ||
    (paths.length > 0 && !!runId);

  if (!hasContent) return null;

  function sourceLabel() {
    if (currentRun?.useDemoCohort === true) return isZh ? '模拟数据 · 演示运行' : 'Synthetic demo';
    if (currentRun?.useDemoCohort === false) return isZh ? '课题文件' : 'Project files';
    if (boundPaths?.length)
      return isZh ? `本次输入 · ${boundPaths.length} 个文件` : `Run inputs · ${boundPaths.length}`;
    if (paths.length) return isZh ? `会话文件 · ${paths.length} 个` : `Session files · ${paths.length}`;
    if (publicSources.length) return `${isZh ? '提及' : 'Mentioned'} · ${publicSources.join(' / ')}`;
    return isZh ? '来源未确认' : 'Unconfirmed';
  }

  const statusMeta = (() => {
    switch (runStatus) {
      case 'pending':
        return {
          label: isZh ? '排队中' : 'Queued',
          dot: 'bg-muted-foreground',
          text: 'text-muted-foreground',
        };
      case 'running':
        return {
          label: isZh ? '运行中' : 'Running',
          dot: 'bg-blue-500 animate-pulse',
          text: 'text-blue-700 dark:text-blue-300',
        };
      case 'completed':
        return {
          label: isZh ? '已完成' : 'Completed',
          dot: 'bg-emerald-500',
          text: 'text-emerald-700 dark:text-emerald-300',
        };
      case 'failed':
        return {
          label: isZh ? '执行失败' : 'Failed',
          dot: 'bg-rose-500',
          text: 'text-rose-700 dark:text-rose-300',
        };
      case 'cancelled':
        return {
          label: isZh ? '已终止' : 'Stopped',
          dot: 'bg-amber-500',
          text: 'text-amber-700 dark:text-amber-300',
        };
      case 'awaiting_approval':
        return {
          label: isZh ? '待确认计划' : 'Awaiting Plan',
          dot: 'bg-amber-500',
          text: 'text-amber-700 dark:text-amber-300',
        };
      default:
        return null;
    }
  })();

  return (
    <div
      data-testid="analysis-overview-card"
      className="rounded-lg border border-border/20 bg-card px-3 py-2.5 text-[12px]"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-foreground">{isZh ? '分析概览' : 'Analysis Overview'}</span>
        {statusMeta ? (
          <span className={`inline-flex items-center gap-1.5 text-[11px] font-medium ${statusMeta.text}`}>
            <span className={`h-1.5 w-1.5 rounded-full ${statusMeta.dot}`} />
            <span>{statusMeta.label}</span>
          </span>
        ) : null}
      </div>

      <dl className="mt-2 space-y-1.5 text-[11.5px]">
        <div className="flex items-start justify-between gap-2">
          <dt className="flex shrink-0 items-center gap-1 text-muted-foreground">
            {paths.length > 0 ? (
              <Database className="h-3 w-3 text-muted-foreground" />
            ) : (
              <Globe className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
            )}
            <span>{isZh ? '数据来源' : 'Source'}</span>
          </dt>
          <dd className="min-w-0 text-right font-medium text-foreground">{sourceLabel()}</dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="flex shrink-0 items-center gap-1 text-muted-foreground">
            <FileCheck2 className="h-3 w-3 text-muted-foreground" />
            <span>{isZh ? '已产出成果' : 'Deliverables'}</span>
          </dt>
          <dd className="font-mono text-[11px] font-medium text-foreground">{runDeliverables.length}</dd>
        </div>
      </dl>

      {fileMentions.length > 0 ? (
        <div data-testid="overview-deliverables-checklist" className="mt-2.5 border-t border-border/15 pt-2">
          <p className="mb-1 text-[11px] font-medium text-muted-foreground">
            {isZh ? '提及的文件' : 'Mentioned files'}
          </p>
          <ul className="space-y-1">
            {fileMentions.map(({ filename, artifact, ambiguous }) => (
              <li key={filename} className="flex items-center justify-between gap-2" title={filename}>
                {artifact ? (
                  <button
                    type="button"
                    onClick={() => {
                      void previewArtifact(artifact.id);
                      openDockedTab({
                        id: `artifact:${artifact.id}`,
                        kind: 'artifact',
                        artifactId: artifact.id,
                        title: artifact.filename,
                        path: artifact.path || artifact.filename,
                      });
                    }}
                    className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-foreground transition hover:text-emerald-700 dark:hover:text-emerald-300 cursor-pointer"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
                    <span className="truncate font-mono text-[11px] font-medium">{filename}</span>
                  </button>
                ) : (
                  <div className="flex min-w-0 flex-1 items-center gap-1.5 text-muted-foreground">
                    <Circle className="h-3.5 w-3.5 shrink-0 text-muted-foreground/50" />
                    <span className="truncate font-mono text-[11px]">{filename}</span>
                  </div>
                )}
                <span
                  className={`max-w-[48%] shrink-0 text-right text-[10.5px] font-medium ${
                    artifact ? 'text-emerald-700 dark:text-emerald-300' : 'text-muted-foreground'
                  }`}
                >
                  {artifact
                    ? isZh
                      ? '有文件'
                      : 'File present'
                    : ambiguous
                      ? isZh
                        ? '同名文件'
                        : 'Multiple matches'
                      : isZh
                        ? '本次结果中未找到'
                        : 'Not found in this run'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
