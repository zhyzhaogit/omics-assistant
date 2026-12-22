import { useMemo } from "react";
import { CheckCircle2, Circle, Database, FileCheck2, Globe, Loader2 } from "lucide-react";
import { useI18n } from "../../i18n";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { getRunLifecycleStatus, selectLatestRun } from "../../store/storeHelpers";
import type { Artifact } from "../../store/storeHelpers";

const PUBLIC_SOURCE_PATTERNS: { label: string; pattern: RegExp }[] = [
  { label: "cBioPortal", pattern: /\bcbioportal\b/i },
  { label: "TCGA", pattern: /\btcga(?:-[a-z0-9]+)?\b/i },
  { label: "GEO", pattern: /\b(?:ncbi\s+geo|gse\d{3,})\b/i },
  { label: "ChEMBL", pattern: /\bchembl\b/i },
  { label: "PubMed", pattern: /\bpubmed\b/i },
  { label: "Ensembl", pattern: /\bensembl\b/i },
  { label: "UniProt", pattern: /\buniprot\b/i },
];

const REQUESTED_FILE_RE = /\b([a-zA-Z0-9][a-zA-Z0-9._-]{1,64}\.(?:csv|tsv|png|pdf|svg|jpg|jpeg|html|json|xlsx|py|R|ipynb))\b/g;

export function detectPublicDataSources(texts: string[]): string[] {
  const combined = texts.join("\n");
  if (!combined.trim()) return [];
  const found: string[] = [];
  for (const entry of PUBLIC_SOURCE_PATTERNS) {
    if (entry.pattern.test(combined)) {
      found.push(entry.label);
    }
  }
  return found;
}

export function extractRequestedFilenames(userMessages: string[], excludeNames?: Set<string>): string[] {
  const seen = new Set<string>();
  const ordered: string[] = [];
  for (const text of userMessages) {
    for (const match of text.matchAll(REQUESTED_FILE_RE)) {
      const name = match[1];
      const key = name.toLowerCase();
      if (excludeNames?.has(key)) continue;
      if (!seen.has(key)) {
        seen.add(key);
        ordered.push(name);
      }
    }
  }
  return ordered.slice(0, 6);
}

interface AnalysisOverviewCardProps {
  deliverables: Artifact[];
}

export function AnalysisOverviewCard({ deliverables }: AnalysisOverviewCardProps) {
  const { locale } = useI18n();
  const isZh = locale === "zh";
  const userTextsKey = useOmicsStore((state) => {
    const parts: string[] = [];
    for (const msg of state.messages) {
      if (msg.role === "user") parts.push(msg.content);
    }
    return parts.join("\u0000");
  });
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const runs = useOmicsStore((state) => state.runs);
  const activeRunId = useOmicsStore((state) => state.activeRunId);
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const traces = useOmicsStore((state) => state.traces);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const openDockedTab = useUiStore((state) => state.openDockedTab);

  const userTexts = useMemo(
    () => (userTextsKey ? userTextsKey.split("\u0000") : []),
    [userTextsKey],
  );

  const publicSources = useMemo(() => {
    const traceTexts = traces
      .slice(0, 20)
      .map((tr) => `${tr.title} ${tr.code ?? ""}`);
    return detectPublicDataSources([...userTexts, ...traceTexts]);
  }, [userTexts, traces]);

  const requestedFiles = useMemo(() => {
    const inputNames = new Set(cloudFiles.map((file) => file.filename.toLowerCase()));
    return extractRequestedFilenames(userTexts, inputNames);
  }, [userTexts, cloudFiles]);

  const currentRun = useMemo(() => {
    if (isStreaming && activeRunId) {
      const active = runs.find((run) => run.id === activeRunId);
      if (active) return active;
    }
    return selectLatestRun(runs);
  }, [runs, activeRunId, isStreaming]);

  const runStatus = currentRun ? getRunLifecycleStatus(currentRun) : isStreaming ? "running" : null;

  const matchedDeliverables = useMemo(() => {
    const byName = new Map<string, Artifact>();
    for (const item of deliverables) {
      byName.set(item.filename.toLowerCase(), item);
    }
    return requestedFiles.map((filename) => ({
      filename,
      artifact: byName.get(filename.toLowerCase()) ?? null,
    }));
  }, [requestedFiles, deliverables]);

  const hasContent =
    publicSources.length > 0 ||
    requestedFiles.length > 0 ||
    (cloudFiles.length > 0 && (runs.length > 0 || deliverables.length > 0));

  if (!hasContent) return null;

  const completedRequested = matchedDeliverables.filter((item) => item.artifact !== null).length;

  const statusMeta = (() => {
    switch (runStatus) {
      case "running":
      case "pending":
        return {
          label: isZh ? "运行中" : "Running",
          dot: "bg-blue-500 animate-pulse",
          text: "text-blue-700 dark:text-blue-300",
        };
      case "completed":
        return {
          label: isZh ? "已完成" : "Completed",
          dot: "bg-emerald-500",
          text: "text-emerald-700 dark:text-emerald-300",
        };
      case "failed":
        return {
          label: isZh ? "执行失败" : "Failed",
          dot: "bg-rose-500",
          text: "text-rose-700 dark:text-rose-300",
        };
      case "cancelled":
        return {
          label: isZh ? "已终止" : "Stopped",
          dot: "bg-amber-500",
          text: "text-amber-700 dark:text-amber-300",
        };
      case "awaiting_approval":
        return {
          label: isZh ? "待确认计划" : "Awaiting Plan",
          dot: "bg-amber-500",
          text: "text-amber-700 dark:text-amber-300",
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
        <span className="font-semibold text-foreground">
          {isZh ? "分析概览" : "Analysis Overview"}
        </span>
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
            {cloudFiles.length > 0 ? (
              <Database className="h-3 w-3 text-muted-foreground" />
            ) : (
              <Globe className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
            )}
            <span>{isZh ? "数据来源" : "Source"}</span>
          </dt>
          <dd className="min-w-0 truncate text-right font-medium text-foreground">
            {cloudFiles.length > 0 && publicSources.length > 0
              ? isZh
                ? `本地 (${cloudFiles.length}) + ${publicSources.slice(0, 2).join(" / ")}`
                : `Uploads (${cloudFiles.length}) + ${publicSources.slice(0, 2).join(" / ")}`
              : cloudFiles.length > 0
                ? isZh
                  ? `本地上传 · ${cloudFiles.length} 个文件`
                  : `Uploaded · ${cloudFiles.length} file(s)`
                : publicSources.length > 0
                  ? isZh
                    ? `公开 API · ${publicSources.slice(0, 3).join(" / ")}`
                    : `Public API · ${publicSources.slice(0, 3).join(" / ")}`
                  : isZh
                    ? "在线分析"
                    : "Live analysis"}
          </dd>
        </div>

        <div className="flex items-center justify-between gap-2">
          <dt className="flex shrink-0 items-center gap-1 text-muted-foreground">
            <FileCheck2 className="h-3 w-3 text-muted-foreground" />
            <span>{isZh ? "已产出成果" : "Deliverables"}</span>
          </dt>
          <dd className="font-mono text-[11px] font-medium text-foreground">
            {requestedFiles.length > 0
              ? `${completedRequested}/${requestedFiles.length}`
              : String(deliverables.length)}
          </dd>
        </div>
      </dl>

      {matchedDeliverables.length > 0 ? (
        <div
          data-testid="overview-deliverables-checklist"
          className="mt-2.5 border-t border-border/15 pt-2"
        >
          <p className="mb-1 text-[11px] font-medium text-muted-foreground">
            {isZh ? "目标交付清单" : "Expected Deliverables"}
          </p>
          <ul className="space-y-1">
            {matchedDeliverables.map(({ filename, artifact }) => (
              <li key={filename} className="flex items-center justify-between gap-2">
                {artifact ? (
                  <button
                    type="button"
                    onClick={() => {
                      void previewArtifact(artifact.id);
                      openDockedTab({
                        id: `artifact:${artifact.id}`,
                        kind: "artifact",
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
                    {isStreaming ? (
                      <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-blue-500" />
                    ) : (
                      <Circle className="h-3.5 w-3.5 shrink-0 text-muted-foreground/50" />
                    )}
                    <span className="truncate font-mono text-[11px]">{filename}</span>
                  </div>
                )}
                <span
                  className={`shrink-0 text-[10.5px] font-medium ${
                    artifact
                      ? "text-emerald-700 dark:text-emerald-300"
                      : isStreaming
                        ? "text-blue-600 dark:text-blue-300"
                        : "text-muted-foreground"
                  }`}
                >
                  {artifact
                    ? isZh
                      ? "已生成"
                      : "Ready"
                    : isStreaming
                      ? isZh
                        ? "待生成"
                        : "Pending"
                      : isZh
                        ? "未生成"
                        : "Missing"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
