import { useMemo, useState } from "react";
import {
  Archive,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart2,
  Database,
  Download as DownloadIcon,
  ExternalLink,
  Eye,
  Flame,
  Image,
  Maximize2,
  NotebookTabs,
  Search,
  Share2,
  Copy,
  Check,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import { Separator } from "../ui/separator";
import {
  type Artifact,
  type ArtifactPreviewState,
  useOmicsStore,
} from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { parseArtifactSnapshotPath } from "../../store/reducers/artifactReducer";
import { isDegTable, parseDegTable } from "../../utils/degParser";
import { isEnrichmentTable, parseEnrichmentTable } from "../../utils/enrichmentParser";
import { VolcanoPlotStudio } from "../charts/VolcanoPlotStudio";
import { EnrichmentDotplotStudio } from "../charts/EnrichmentDotplotStudio";
function formatTableCell(cell: string): string {
  const trimmed = cell.trim();
  if (!trimmed || !/^-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(trimmed)) {
    return cell;
  }
  const hasLongDecimal = /\.\d{5,}/.test(trimmed);
  const hasLongExp = /[eE]/.test(trimmed) && /\.\d{4,}[eE]/.test(trimmed);
  if (!hasLongDecimal && !hasLongExp) {
    return cell;
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return cell;
  const abs = Math.abs(num);
  if (abs === 0) return "0";
  if (abs < 0.001 || abs >= 1e6) {
    return num.toExponential(2);
  }
  if (abs >= 100) {
    return num.toFixed(2);
  }
  return num.toFixed(3);
}

function ArtifactIcon({ artifact, active }: { artifact: Artifact; active?: boolean }) {
  const tone = active ? "text-emerald-700" : "text-slate-500";
  if (artifact.type === "image")
    return <Image className={`h-3.5 w-3.5 ${tone}`} />;
  if (artifact.type === "notebook")
    return <NotebookTabs className={`h-3.5 w-3.5 ${tone}`} />;
  return <Database className={`h-3.5 w-3.5 ${tone}`} />;
}
function ArtifactRow({
  artifact,
  disambiguate,
}: {
  artifact: Artifact;
  disambiguate: boolean;
}) {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const isSelected =
    artifactPreview.kind !== "empty" &&
    (artifactPreview.artifactId
      ? artifactPreview.artifactId === artifact.id
      : artifactPreview.name === artifact.filename);
  const snapshot = parseArtifactSnapshotPath(artifact.path || "");
  const sourcePath = snapshot?.sourcePath ?? artifact.path;
  const href =
    artifact.id.startsWith("artifact-") && activeSessionId
      ? `/api/v1/sessions/${activeSessionId}/artifacts/${artifact.id}/content`
      : undefined;
  const provenanceTooltip = [
    sourcePath ? `Path: ${sourcePath}` : null,
    snapshot ? `Run: ${snapshot.runId}` : null,
    artifact.sha256 ? `SHA-256: ${artifact.sha256}` : null,
  ]
    .filter(Boolean)
    .join("\n");
  return (
    <li
      data-testid="artifact-row"
      data-active={isSelected ? "true" : undefined}
      title={provenanceTooltip || undefined}
      onClick={() => void previewArtifact(artifact.id)}
      className={`group flex items-center gap-2.5 rounded-lg px-2.5 py-2 transition-colors cursor-pointer ${
        isSelected
          ? "bg-emerald-50/75 ring-1 ring-emerald-500/30"
          : "hover:bg-stone-100/80"
      }`}
    >
      <div
        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md border ${
          isSelected
            ? "border-emerald-200 bg-white"
            : "border-[#E6E4DD] bg-[#FAF9F6]"
        }`}
      >
        <ArtifactIcon artifact={artifact} active={isSelected} />
      </div>
      <div className="min-w-0 flex-1">
        <p
          className={`truncate text-[13px] font-medium ${
            isSelected ? "text-emerald-950" : "text-slate-800"
          }`}
        >
          {artifact.filename}
        </p>
        {disambiguate && sourcePath ? (
          <p className="truncate font-mono text-[11px] text-slate-500" title={sourcePath}>
            {sourcePath}
          </p>
        ) : null}
        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 font-mono text-[11px] text-slate-400">
          <span>{artifact.size}</span>
          <span>·</span>
          <span>{artifact.generatedAt}</span>
          {disambiguate && snapshot ? (
            <span
              title={snapshot.runId}
              className="rounded bg-[#F4F3EE] px-1 py-0.2 font-mono text-[10px] text-slate-500"
            >
              {snapshot.runId.slice(0, 12)}
            </span>
          ) : null}
          {artifact.sha256 && (
            <span
              title={`SHA-256: ${artifact.sha256}`}
              data-testid="artifact-sha256"
              className="inline-flex shrink-0 items-center whitespace-nowrap rounded bg-[#F4F3EE] px-1 py-0.2 font-mono text-[10px] text-slate-500 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100"
            >
              sha256:{artifact.sha256.slice(0, 7)}
            </span>
          )}
        </div>
      </div>
      <div
        className="flex shrink-0 items-center gap-0.5 opacity-60 transition group-hover:opacity-100 group-focus-within:opacity-100"
        onClick={(event) => event.stopPropagation()}
      >
        <Button
          type="button"
          data-testid="artifact-preview-button"
          aria-label={t("previewArtifactAria", { title: artifact.filename })}
          title={t("preview")}
          className="h-7 w-7 px-0"
          onClick={() => void previewArtifact(artifact.id)}
        >
          <Eye className="h-3.5 w-3.5" />
        </Button>
        {href ? (
          <a
            href={href}
            download
            aria-label={t("downloadArtifactAria", { title: artifact.filename })}
            title={t("download")}
            className="ml-1 inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white px-0 text-slate-700 transition hover:bg-slate-100"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </a>
        ) : (
          <Button
            type="button"
            disabled
            aria-label={t("downloadArtifactAria", { title: artifact.filename })}
            title={t("downloadUnavailable")}
            className="ml-1 h-7 w-7 px-0"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>
    </li>
  );
}
function TableArtifactPreview({
  name,
  columns = [],
  rows = [],
  truncated,
  expanded,
}: {
  name?: string;
  columns?: string[];
  rows?: string[][];
  truncated?: boolean;
  expanded?: boolean;
}) {
  const { t } = useI18n();
  const [filterQuery, setFilterQuery] = useState("");
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortAsc, setSortAsc] = useState(true);
  const isDeg = useMemo(() => isDegTable(columns), [columns]);
  const parsedGenes = useMemo(() => (isDeg ? parseDegTable(columns, rows) : []), [isDeg, columns, rows]);
  const isEnrichment = useMemo(() => isEnrichmentTable(columns), [columns]);
  const parsedTerms = useMemo(
    () => (isEnrichment ? parseEnrichmentTable(columns, rows) : []),
    [isEnrichment, columns, rows],
  );
  const [viewMode, setViewMode] = useState<"table" | "volcano" | "dotplot">("table");

  const filteredRows = useMemo(() => {
    let result = rows;
    if (filterQuery.trim()) {
      const q = filterQuery.toLowerCase();
      result = result.filter((row) =>
        row.some((cell) => cell.toLowerCase().includes(q)),
      );
    }
    if (sortCol !== null) {
      result = [...result].sort((a, b) => {
        const valA = a[sortCol] ?? "";
        const valB = b[sortCol] ?? "";
        const numA = Number(valA);
        const numB = Number(valB);
        if (!isNaN(numA) && !isNaN(numB)) {
          return sortAsc ? numA - numB : numB - numA;
        }
        return sortAsc ? valA.localeCompare(valB) : valB.localeCompare(valA);
      });
    }
    return result;
  }, [rows, filterQuery, sortCol, sortAsc]);

  const handleSort = (idx: number) => {
    if (sortCol === idx) {
      if (sortAsc) {
        setSortAsc(false);
      } else {
        setSortCol(null);
        setSortAsc(true);
      }
    } else {
      setSortCol(idx);
      setSortAsc(true);
    }
  };

  if (isDeg && viewMode === "volcano") {
    return (
      <div className={`flex flex-col gap-2 ${expanded ? "h-full" : ""}`}>
        <div className="flex items-center justify-between border-b border-slate-200 pb-2 px-1">
          <div className="flex items-center gap-1 rounded-md bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-slate-500 hover:text-slate-700 transition"
            >
              <Database className="h-3.5 w-3.5" />
              <span>数据表格</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("volcano")}
              className="inline-flex items-center gap-1 rounded bg-white px-2.5 py-1 font-semibold text-blue-700 shadow-xs transition"
            >
              <Flame className="h-3.5 w-3.5 text-blue-600" />
              <span>交互火山图</span>
            </button>
          </div>
          <span className="text-[11px] text-slate-500 font-mono">
            {parsedGenes.length} 个基因动态渲染
          </span>
        </div>
        <p data-testid="chart-preview-source" className="px-1 text-xs text-slate-600 break-all">
          来源：{name ?? "当前文件"} · 仅基于当前文件预览行绘制，非重新分析或智能体原始图。
        </p>
        {truncated ? (
          <p
            data-testid="chart-preview-truncated-warning"
            className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800"
          >
            该图仅基于当前预览行生成，文件其余行未载入，不能代表完整结果。
          </p>
        ) : null}
        <div className="flex-1 overflow-auto">
          <VolcanoPlotStudio customGenes={parsedGenes} />
        </div>
      </div>
    );
  }

  if (isEnrichment && viewMode === "dotplot") {
    return (
      <div className={`flex flex-col gap-2 ${expanded ? "h-full" : ""}`}>
        <div className="flex items-center justify-between border-b border-slate-200 pb-2 px-1">
          <div className="flex items-center gap-1 rounded-md bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-slate-500 hover:text-slate-700 transition"
            >
              <Database className="h-3.5 w-3.5" />
              <span>数据表格</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("dotplot")}
              className="inline-flex items-center gap-1 rounded bg-white px-2.5 py-1 font-semibold text-purple-700 shadow-xs transition"
            >
              <BarChart2 className="h-3.5 w-3.5 text-purple-600" />
              <span>富集气泡图</span>
            </button>
          </div>
          <span className="text-[11px] text-slate-500 font-mono">
            {parsedTerms.length} 条通路动态渲染
          </span>
        </div>
        <p data-testid="chart-preview-source" className="px-1 text-xs text-slate-600 break-all">
          来源：{name ?? "当前文件"} · 仅基于当前文件预览行绘制，非重新分析或智能体原始图。
        </p>
        {truncated ? (
          <p
            data-testid="chart-preview-truncated-warning"
            className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800"
          >
            该图仅基于当前预览行生成，文件其余行未载入，不能代表完整结果。
          </p>
        ) : null}
        <div className="flex-1 overflow-auto">
          <EnrichmentDotplotStudio customTerms={parsedTerms} />
        </div>
      </div>
    );
  }

  return (
    <div className={`flex flex-col gap-2 ${expanded ? "h-full" : ""}`}>
      {!expanded && name ? (
        <p className="px-1 text-xs text-slate-600 break-all">当前文件：{name}</p>
      ) : null}
      <div className="flex items-center justify-between gap-2 px-1">
        {isDeg && (
          <div className="flex items-center gap-1 rounded-md bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className="inline-flex items-center gap-1 rounded bg-white px-2.5 py-1 font-semibold text-slate-800 shadow-xs transition"
            >
              <Database className="h-3.5 w-3.5 text-slate-600" />
              <span>数据表格</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("volcano")}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-slate-500 hover:text-slate-700 transition"
            >
              <Flame className="h-3.5 w-3.5 text-blue-600" />
              <span>交互火山图</span>
            </button>
          </div>
        )}
        {isEnrichment && (
          <div className="flex items-center gap-1 rounded-md bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className="inline-flex items-center gap-1 rounded bg-white px-2.5 py-1 font-semibold text-slate-800 shadow-xs transition"
            >
              <Database className="h-3.5 w-3.5 text-slate-600" />
              <span>数据表格</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("dotplot")}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-slate-500 hover:text-slate-700 transition"
            >
              <BarChart2 className="h-3.5 w-3.5 text-purple-600" />
              <span>富集气泡图</span>
            </button>
          </div>
        )}
        {expanded ? (
          <div className="relative flex-1">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={filterQuery}
              onChange={(e) => setFilterQuery(e.target.value)}
              placeholder={t("filterPlaceholder")}
              className="w-full rounded-md border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none"
            />
          </div>
        ) : null}
        <span className="shrink-0 text-[11px] text-slate-500">
          {filteredRows.length} / {rows.length} {t("rowsCount")}
        </span>
      </div>
      <div
        className={`artifact-preview-table overflow-auto rounded-md border border-slate-200 bg-slate-50 ${
          expanded ? "flex-1" : "max-h-40"
        }`}
      >
        <table className="w-full border-collapse font-mono text-[12px] text-slate-700">
          <thead className="sticky top-0 bg-slate-100 text-slate-900 z-10">
            <tr>
              {columns.map((column, colIdx) => (
                <th
                  key={column}
                  onClick={() => handleSort(colIdx)}
                  className="cursor-pointer select-none border-b border-slate-200 px-2.5 py-1.5 text-left font-medium hover:bg-slate-200/80 transition"
                  title={t("clickToSort")}
                >
                  <div className="flex items-center gap-1">
                    <span>{column}</span>
                    {sortCol === colIdx ? (
                      sortAsc ? (
                        <ArrowUp className="h-3 w-3 text-slate-600" />
                      ) : (
                        <ArrowDown className="h-3 w-3 text-slate-600" />
                      )
                    ) : (
                      <ArrowUpDown className="h-2.5 w-2.5 text-slate-300 opacity-40 hover:opacity-100" />
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filteredRows.map((row, rowIndex) => (
              <tr key={`${rowIndex}-${row.join("|")}`} className="odd:bg-white hover:bg-[#FAF9F6]">
                {row.map((cell, cellIndex) => {
                  const displayCell = formatTableCell(cell);
                  const isFormatted = displayCell !== cell;
                  return (
                    <td
                      key={`${cellIndex}-${cell}`}
                      title={isFormatted ? cell : undefined}
                      className="border-b border-[#F1EFE9] px-2.5 py-1.5 whitespace-nowrap tabular-nums"
                    >
                      {filterQuery.trim() && cell.toLowerCase().includes(filterQuery.toLowerCase()) ? (
                        <mark className="bg-amber-100 text-amber-900 rounded-xs px-0.5">{displayCell}</mark>
                      ) : (
                        displayCell
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {truncated ? (
          <p className="px-2 py-1 font-mono text-[10px] text-slate-400">
            {t("previewTruncated")}
          </p>
        ) : null}
      </div>
    </div>
  );
}

function ImageArtifactPreview({
  contentUrl,
  name,
  expanded,
}: {
  contentUrl: string;
  name?: string;
  expanded?: boolean;
}) {
  const { t } = useI18n();
  const [lightboxOpen, setLightboxOpen] = useState(false);

  return (
    <>
      <div
        className={`group relative rounded-xl border border-[#E6E4DD] bg-[#FAF9F6] p-3 ${
          expanded ? "flex h-full flex-col items-center justify-center overflow-auto" : ""
        }`}
      >
        <img
          className={`artifact-preview-image w-full rounded-lg bg-white object-contain cursor-zoom-in transition hover:opacity-95 ${
            expanded ? "max-h-full" : "max-h-40"
          }`}
          src={contentUrl}
          alt={name ?? t("artifactPreviewAlt")}
          onClick={() => setLightboxOpen(true)}
        />
        {expanded ? (
          <button
            type="button"
            onClick={() => setLightboxOpen(true)}
            className="absolute bottom-3 right-3 inline-flex items-center gap-1 rounded-full border border-[#E6E4DD] bg-white/90 px-2.5 py-1 text-[11px] font-medium text-slate-700 shadow-sm backdrop-blur-xs opacity-0 transition group-hover:opacity-100 group-focus-within:opacity-100 hover:bg-white hover:text-slate-950"
          >
            <Maximize2 className="h-3 w-3" />
            <span>{t("zoomImage")}</span>
          </button>
        ) : null}
      </div>

      {lightboxOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 backdrop-blur-xs p-6"
          onClick={() => setLightboxOpen(false)}
        >
          <div
            className="relative max-h-full max-w-full overflow-auto rounded-lg bg-white p-2 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-2 flex items-center justify-between border-b border-slate-100 px-2 pb-1.5">
              <span className="text-xs font-medium text-slate-700">{name ?? t("artifactPreviewAlt")}</span>
              <button
                type="button"
                onClick={() => setLightboxOpen(false)}
                className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <img
              src={contentUrl}
              alt={name ?? t("artifactPreviewAlt")}
              className="max-h-[80vh] max-w-[85vw] object-contain rounded"
            />
          </div>
        </div>
      ) : null}
    </>
  );
}

export function ArtifactPreviewPanel({
  preview,
  expanded = false,
}: {
  preview: ArtifactPreviewState;
  expanded?: boolean;
}) {
  const { t } = useI18n();
  if (preview.kind === "table") {
    return (
      <TableArtifactPreview
        key={preview.name}
        name={preview.name}
        columns={preview.columns}
        rows={preview.rows}
        truncated={preview.truncated}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === "image" && preview.contentUrl) {
    return (
      <ImageArtifactPreview
        key={preview.contentUrl}
        contentUrl={preview.contentUrl}
        name={preview.name}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === "markdown") {
    return (
      <div className={`artifact-preview-text overflow-auto rounded-md border border-slate-200 bg-white p-3 ${expanded ? "h-full" : "max-h-40"}`}>
        <MarkdownRenderer content={preview.content ?? ""} density="preview" />
        {preview.truncated ? (
          <p className="mt-2 font-mono text-[10px] text-slate-400">
            {t("previewTruncated")}
          </p>
        ) : null}
      </div>
    );
  }
  if (preview.kind === "link" && preview.contentUrl) {
    return (
      <a
        className="artifact-preview-text block truncate rounded-md bg-slate-100 p-2 font-mono text-[11px] text-blue-700"
        href={preview.contentUrl}
      >
        {preview.contentUrl}
      </a>
    );
  }
  return (
    <pre className={`artifact-preview-text overflow-auto rounded-md bg-slate-100 p-3 font-mono text-[12px] leading-5 text-slate-700 ${expanded ? "h-full" : "max-h-40"}`}>
      {preview.content ?? t("selectArtifactPreview")}
    </pre>
  );
}
export function ArtifactTree() {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const replayUrl = useOmicsStore((state) => state.replayUrl);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const createReplayLink = useOmicsStore((state) => state.createReplayLink);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const pushToast = useUiStore((state) => state.pushToast);
  const [copied, setCopied] = useState(false);

  const handleCopy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      pushToast(t("toastReplayCopied"), "success");
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // ignore
    }
  };

  const handleExportDossier = async () => {
    await exportDossier();
    pushToast(t("toastDossierExported"), "success");
  };

  const canExportDossier = Boolean(activeSessionId) && artifacts.length > 0 && !isExportingDossier;

  return (
    <section id="artifact-tree" className="shrink-0 p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[16px] font-semibold text-slate-900">{t("results")}</h2>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            data-testid="export-dossier-button"
            aria-label={t("exportDossierAria")}
            title={t("exportDossierTooltip")}
            disabled={!canExportDossier}
            className="inline-flex h-7 items-center gap-1.5 px-2.5 text-[12px] font-medium text-slate-700 hover:text-slate-900 border border-slate-200 bg-white hover:bg-slate-50 shadow-xs disabled:opacity-50"
            onClick={() => void handleExportDossier()}
          >
            <Archive className="h-3.5 w-3.5 text-slate-500" />
            <span>{isExportingDossier ? t("exportingDossier") : t("exportDossier")}</span>
          </Button>
          <Button
            type="button"
            aria-label="复现"
            title={t("replayTooltip")}
            className="inline-flex h-7 items-center gap-1.5 px-2.5 text-[12px] font-medium text-slate-700 hover:text-slate-900 border border-slate-200 bg-white hover:bg-slate-50 shadow-xs"
            onClick={() => void createReplayLink()}
          >
            <Share2 className="h-3.5 w-3.5 text-slate-500" />
            <span>{t("replay")}</span>
          </Button>
        </div>
      </div>
      <ScrollArea className="h-full">
        {artifacts.length === 0 ? (
          <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-4 text-[14px] leading-6 text-slate-500">
            {t("resultsEmpty")}
          </p>
        ) : (
          <ul className="space-y-0.5 pl-0 pr-1">
            {(() => {
              const counts = new Map<string, number>();
              for (const item of artifacts) {
                counts.set(item.filename, (counts.get(item.filename) ?? 0) + 1);
              }
              return artifacts.map((artifact) => (
                <ArtifactRow
                  key={artifact.id}
                  artifact={artifact}
                  disambiguate={(counts.get(artifact.filename) ?? 0) > 1}
                />
              ));
            })()}
          </ul>
        )}
        {replayUrl ? (
          <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50/90 p-2.5 text-xs text-slate-600 shadow-sm">
            <div className="flex items-center justify-between gap-1.5 font-medium text-slate-800">
              <span className="flex items-center gap-1.5">
                <Share2 className="h-3.5 w-3.5 text-blue-600" />
                {t("replayReadyTitle")}
              </span>
              <button
                type="button"
                className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-100 hover:text-slate-900 transition-colors"
                onClick={() => void handleCopy(replayUrl)}
                title={t("copyLink")}
              >
                {copied ? (
                  <>
                    <Check className="h-3 w-3 text-emerald-600" />
                    <span className="text-emerald-600">{t("copied")}</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3 text-slate-500" />
                    <span>{t("copyLink")}</span>
                  </>
                )}
              </button>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
              {t("replayDescription")}
            </p>
            <div className="mt-2 flex items-center gap-1.5 rounded border border-slate-200/80 bg-white px-2 py-1 font-mono text-[11px] text-slate-700">
              <span className="truncate flex-1 select-all">{replayUrl}</span>
              <a
                href={replayUrl}
                target="_blank"
                rel="noreferrer"
                className="shrink-0 text-slate-400 hover:text-blue-600"
                title={t("openInNewTab")}
              >
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>
          </div>
        ) : null}
      </ScrollArea>
    </section>
  );
}
