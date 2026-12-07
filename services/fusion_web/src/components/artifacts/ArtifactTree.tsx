import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import {
  Archive,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart2,
  ChevronDown,
  ChevronRight,
  Database,
  Download as DownloadIcon,
  ExternalLink,
  Eye,
  FileText,
  Flame,
  Folder,
  FolderOpen,
  FolderTree,
  Image,
  List,
  Maximize2,
  NotebookTabs,
  Search,
  Share2,
  Copy,
  Check,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { MarkdownRenderer } from "../markdown/MarkdownRenderer";
import { ScrollArea } from "../ui/scroll-area";
import {
  type Artifact,
  type ArtifactPreviewState,
  useOmicsStore,
} from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { fusionClient, type ArtifactTreeNode } from "../../api/fusionClient";
import { parseArtifactSnapshotPath } from "../../store/reducers/artifactReducer";
import { isDegTable, parseDegTable } from "../../utils/degParser";
import { isEnrichmentTable, parseEnrichmentTable } from "../../utils/enrichmentParser";
import { VolcanoPlotStudio } from "../charts/VolcanoPlotStudio";
import { EnrichmentDotplotStudio } from "../charts/EnrichmentDotplotStudio";

const INTERMEDIATE_DIR_SEGMENTS = new Set([
  "tmp",
  "temp",
  "logs",
  "log",
  "intermediate",
  "intermediates",
  "cache",
  "scratch",
  "__pycache__",
  ".tmp",
]);

const INTERMEDIATE_EXTENSIONS = [
  ".log",
  ".tmp",
  ".bak",
  ".pyc",
  ".pyo",
  ".err",
  ".out",
  ".pid",
  ".lock",
];

export function classifyArtifactTier(artifact: Pick<Artifact, "filename" | "path">): "deliverable" | "intermediate" {
  const rawPath = artifact.path || artifact.filename || "";
  const sourcePath = (parseArtifactSnapshotPath(rawPath)?.sourcePath ?? rawPath).replace(/\\/g, "/");
  const normalized = sourcePath.toLowerCase();
  const segments = normalized.split("/").filter(Boolean);
  const dirs = segments.slice(0, -1);
  const baseName = (segments[segments.length - 1] ?? artifact.filename.toLowerCase()).trim();

  if (dirs.some((seg) => INTERMEDIATE_DIR_SEGMENTS.has(seg))) {
    return "intermediate";
  }
  if (
    baseName.startsWith(".") ||
    baseName.startsWith("tmp_") ||
    baseName.startsWith("temp_") ||
    baseName.startsWith("debug_") ||
    baseName.startsWith("intermediate_") ||
    baseName === "stdout.txt" ||
    baseName === "stderr.txt"
  ) {
    return "intermediate";
  }
  if (INTERMEDIATE_EXTENSIONS.some((ext) => baseName.endsWith(ext))) {
    return "intermediate";
  }
  return "deliverable";
}

interface DisplayTreeNode {
  type: "file" | "directory";
  name: string;
  path: string;
  children?: DisplayTreeNode[];
  artifactId?: string;
  sha256?: string | null;
  sizeLabel?: string;
}

function flattenTreeFiles(nodes: ArtifactTreeNode[]): ArtifactTreeNode[] {
  const files: ArtifactTreeNode[] = [];
  for (const node of nodes) {
    if (node.type === "file") {
      files.push(node);
    } else if (Array.isArray(node.children)) {
      files.push(...flattenTreeFiles(node.children));
    }
  }
  return files;
}

function formatNodeBytes(sizeBytes: number | undefined): string | undefined {
  if (typeof sizeBytes !== "number" || !Number.isFinite(sizeBytes)) return undefined;
  if (sizeBytes >= 1024 * 1024) return `${(sizeBytes / (1024 * 1024)).toFixed(1)} MB`;
  if (sizeBytes >= 1024) return `${Math.round(sizeBytes / 1024)} KB`;
  return `${sizeBytes} B`;
}

export function buildLogicalDisplayTree(
  rawNodes: ArtifactTreeNode[],
  artifacts: Artifact[],
  filterIds?: Set<string>,
): DisplayTreeNode[] {
  const artifactsById = new Map(artifacts.map((a) => [a.id, a]));
  const flatFiles = flattenTreeFiles(rawNodes);
  const root = new Map<string, DisplayTreeNode & { _childrenMap?: Map<string, DisplayTreeNode & { _childrenMap?: Map<string, unknown> }> }>();

  const insertFile = (
    displayPath: string,
    info: { artifactId?: string; name: string; sha256?: string | null; sizeLabel?: string },
  ) => {
    const cleanPath = displayPath.replace(/^\/+/, "");
    const parts = cleanPath.split("/").filter(Boolean);
    if (parts.length === 0) return;

    let currentMap = root;
    const prefix: string[] = [];
    for (let i = 0; i < parts.length - 1; i += 1) {
      const segment = parts[i];
      prefix.push(segment);
      const dirKey = `dir:${segment}`;
      let dirNode = currentMap.get(dirKey);
      if (!dirNode) {
        dirNode = {
          type: "directory",
          name: segment,
          path: prefix.join("/"),
          _childrenMap: new Map(),
        };
        currentMap.set(dirKey, dirNode);
      }
      currentMap = dirNode._childrenMap as typeof root;
    }

    const fileName = parts[parts.length - 1];
    const fileKey = `file:${info.artifactId ?? cleanPath}`;
    currentMap.set(fileKey, {
      type: "file",
      name: info.name || fileName,
      path: cleanPath,
      artifactId: info.artifactId,
      sha256: info.sha256,
      sizeLabel: info.sizeLabel,
    });
  };

  for (const fileNode of flatFiles) {
    if (filterIds && fileNode.id && !filterIds.has(fileNode.id)) continue;
    const matched = fileNode.id ? artifactsById.get(fileNode.id) : undefined;
    const snapshot = parseArtifactSnapshotPath(fileNode.path || "");
    const logicalPath = snapshot ? snapshot.sourcePath : (fileNode.path || fileNode.name);
    insertFile(logicalPath, {
      artifactId: fileNode.id,
      name: fileNode.name,
      sha256: fileNode.sha256 ?? matched?.sha256 ?? null,
      sizeLabel: matched?.size ?? formatNodeBytes(fileNode.size_bytes),
    });
  }

  const finalize = (map: typeof root): DisplayTreeNode[] => {
    const items = Array.from(map.values()).map((entry) => {
      if (entry.type === "directory" && entry._childrenMap) {
        return {
          type: "directory" as const,
          name: entry.name,
          path: entry.path,
          children: finalize(entry._childrenMap as typeof root),
        };
      }
      return {
        type: "file" as const,
        name: entry.name,
        path: entry.path,
        artifactId: entry.artifactId,
        sha256: entry.sha256,
        sizeLabel: entry.sizeLabel,
      };
    });
    return items.sort((a, b) => {
      if (a.type !== b.type) return a.type === "directory" ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
  };

  return finalize(root);
}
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
              className="inline-flex shrink-0 items-center whitespace-nowrap rounded bg-[#F4F3EE] px-1 py-0.2 font-mono text-[10px] text-slate-500"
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
function InputFileRow({ file }: { file: Artifact }) {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const deleteCloudFile = useOmicsStore((state) => state.deleteCloudFile);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const isSelected =
    artifactPreview.kind !== "empty" &&
    (artifactPreview.artifactId
      ? artifactPreview.artifactId === file.id
      : artifactPreview.name === file.filename);

  const downloadHref = activeSessionId
    ? fusionClient.fileContentUrl(activeSessionId, file.id)
    : undefined;

  function handleDelete() {
    openDialog({
      kind: "confirm",
      title: t("deleteFileAria", { title: file.filename }),
      message: t("deleteFileConfirm", { title: file.filename }),
      destructive: true,
      onConfirm: () => {
        void deleteCloudFile(file.id).then(() => {
          pushToast(t("toastFileDeleted", { title: file.filename }), "info");
        });
      },
    });
  }

  return (
    <li
      data-testid="input-file-row"
      data-active={isSelected ? "true" : undefined}
      onClick={() => void previewCloudFile(file.id)}
      className={`group flex items-center gap-2 rounded-lg px-2 py-1.5 transition-colors cursor-pointer ${
        isSelected
          ? "bg-emerald-50/75 ring-1 ring-emerald-500/30"
          : "hover:bg-stone-100/80"
      }`}
    >
      <div
        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md border ${
          isSelected
            ? "border-emerald-200 bg-white text-emerald-700"
            : "border-[#E6E4DD] bg-[#FAF9F6] text-slate-500"
        }`}
      >
        <FileText className="h-3.5 w-3.5" />
      </div>
      <div className="min-w-0 flex-1">
        <p
          className={`truncate text-[13px] font-medium ${
            isSelected ? "text-emerald-950" : "text-slate-800"
          }`}
        >
          {file.filename}
        </p>
        <p className="font-mono text-[11px] text-slate-400">{file.size}</p>
      </div>
      <div
        className="flex shrink-0 items-center gap-0.5 opacity-60 transition group-hover:opacity-100 group-focus-within:opacity-100"
        onClick={(event) => event.stopPropagation()}
      >
        <Button
          type="button"
          aria-label={t("previewArtifactAria", { title: file.filename })}
          title={t("preview")}
          className="h-7 w-7 px-0"
          onClick={() => void previewCloudFile(file.id)}
        >
          <Eye className="h-3.5 w-3.5" />
        </Button>
        {downloadHref ? (
          <a
            href={downloadHref}
            download
            aria-label={t("downloadArtifactAria", { title: file.filename })}
            title={t("download")}
            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white px-0 text-slate-700 transition hover:bg-slate-100"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </a>
        ) : (
          <Button
            type="button"
            disabled
            aria-label={t("downloadArtifactAria", { title: file.filename })}
            title={t("downloadUnavailable")}
            className="h-7 w-7 px-0"
          >
            <DownloadIcon className="h-3.5 w-3.5" />
          </Button>
        )}
        <Button
          type="button"
          aria-label={t("deleteFileAria", { title: file.filename })}
          title={t("deleteFileAria", { title: file.filename })}
          className="h-7 w-7 px-0 text-slate-500 hover:text-rose-700"
          onClick={handleDelete}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </Button>
      </div>
    </li>
  );
}

function DirectoryTreeBranch({
  nodes,
  depth = 0,
}: {
  nodes: DisplayTreeNode[];
  depth?: number;
}) {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});

  return (
    <ul className="space-y-0.5 pl-0">
      {nodes.map((node) => {
        if (node.type === "directory") {
          const isCollapsed = collapsedDirs[node.path] === true;
          return (
            <li key={`dir-${node.path}`}>
              <button
                type="button"
                data-testid="artifact-tree-dir"
                style={{ paddingLeft: `${depth * 14 + 6}px` }}
                onClick={() =>
                  setCollapsedDirs((prev) => ({
                    ...prev,
                    [node.path]: !prev[node.path],
                  }))
                }
                className="flex w-full items-center gap-1.5 rounded-md py-1 pr-2 text-left text-[12.5px] font-medium text-slate-700 hover:bg-stone-100/80"
              >
                {isCollapsed ? (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
                {isCollapsed ? (
                  <Folder className="h-3.5 w-3.5 shrink-0 text-amber-600/80" />
                ) : (
                  <FolderOpen className="h-3.5 w-3.5 shrink-0 text-amber-600/80" />
                )}
                <span className="truncate">{node.name}</span>
              </button>
              {!isCollapsed && node.children && node.children.length > 0 ? (
                <DirectoryTreeBranch nodes={node.children} depth={depth + 1} />
              ) : null}
            </li>
          );
        }

        const isSelected =
          artifactPreview.kind !== "empty" &&
          Boolean(node.artifactId) &&
          artifactPreview.artifactId === node.artifactId;
        const downloadHref =
          node.artifactId && node.artifactId.startsWith("artifact-") && activeSessionId
            ? fusionClient.artifactContentUrl(activeSessionId, node.artifactId)
            : undefined;

        return (
          <li
            key={`file-${node.artifactId ?? node.path}`}
            data-testid="artifact-tree-file"
            style={{ paddingLeft: `${depth * 14 + 22}px` }}
            onClick={() => {
              if (node.artifactId) void previewArtifact(node.artifactId);
            }}
            className={`group flex items-center gap-1.5 rounded-md py-1 pr-1.5 text-[12.5px] transition-colors cursor-pointer ${
              isSelected
                ? "bg-emerald-50/75 text-emerald-950 ring-1 ring-emerald-500/30"
                : "text-slate-700 hover:bg-stone-100/80"
            }`}
          >
            <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            <div className="min-w-0 flex-1">
              <p className="truncate font-medium">{node.name}</p>
              {(node.sizeLabel || node.sha256) ? (
                <div className="flex items-center gap-1.5 font-mono text-[10px] text-slate-400">
                  {node.sizeLabel ? <span>{node.sizeLabel}</span> : null}
                  {node.sha256 ? (
                    <span
                      title={`SHA-256: ${node.sha256}`}
                      className="rounded bg-[#F4F3EE] px-1 text-slate-500"
                    >
                      sha256:{node.sha256.slice(0, 7)}
                    </span>
                  ) : null}
                </div>
              ) : null}
            </div>
            <div
              className="flex shrink-0 items-center gap-0.5 opacity-60 transition group-hover:opacity-100"
              onClick={(e) => e.stopPropagation()}
            >
              {node.artifactId ? (
                <Button
                  type="button"
                  aria-label={t("previewArtifactAria", { title: node.name })}
                  title={t("preview")}
                  className="h-6 w-6 px-0"
                  onClick={() => {
                    if (node.artifactId) void previewArtifact(node.artifactId);
                  }}
                >
                  <Eye className="h-3 w-3" />
                </Button>
              ) : null}
              {downloadHref ? (
                <a
                  href={downloadHref}
                  download
                  aria-label={t("downloadArtifactAria", { title: node.name })}
                  title={t("download")}
                  className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700 transition hover:bg-slate-100"
                >
                  <DownloadIcon className="h-3 w-3" />
                </a>
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function ArtifactTree() {
  const { locale, t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const replayUrl = useOmicsStore((state) => state.replayUrl);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const createReplayLink = useOmicsStore((state) => state.createReplayLink);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const pushToast = useUiStore((state) => state.pushToast);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [copied, setCopied] = useState(false);
  const [inputsExpanded, setInputsExpanded] = useState(true);
  const [deliverablesExpanded, setDeliverablesExpanded] = useState(true);
  const [intermediatesExpanded, setIntermediatesExpanded] = useState(false);
  const [viewMode, setViewMode] = useState<"list" | "tree">("list");
  const [treeNodes, setTreeNodes] = useState<ArtifactTreeNode[]>([]);
  const [treeLoading, setTreeLoading] = useState(false);

  const { deliverables, intermediates } = useMemo(() => {
    const del: Artifact[] = [];
    const inter: Artifact[] = [];
    for (const item of artifacts) {
      if (classifyArtifactTier(item) === "intermediate") {
        inter.push(item);
      } else {
        del.push(item);
      }
    }
    return { deliverables: del, intermediates: inter };
  }, [artifacts]);

  const deliverableIds = useMemo(() => new Set(deliverables.map((a) => a.id)), [deliverables]);

  useEffect(() => {
    if (viewMode !== "tree" || !activeSessionId) return;
    let cancelled = false;
    setTreeLoading(true);
    void fusionClient
      .getArtifactTree(activeSessionId)
      .then((nodes) => {
        if (!cancelled) {
          setTreeNodes(nodes);
          setTreeLoading(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setTreeNodes([]);
          setTreeLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [viewMode, activeSessionId, artifacts.length]);

  const displayTreeNodes = useMemo(() => {
    if (treeNodes.length > 0) {
      return buildLogicalDisplayTree(treeNodes, deliverables, deliverableIds);
    }
    if (deliverables.length > 0) {
      const fallbackRaw: ArtifactTreeNode[] = deliverables.map((a) => ({
        type: "file",
        id: a.id,
        name: a.filename,
        path: a.path || a.filename,
        size_bytes: a.sizeBytes,
        sha256: a.sha256 ?? null,
      }));
      return buildLogicalDisplayTree(fallbackRaw, deliverables, deliverableIds);
    }
    return [];
  }, [treeNodes, deliverables, deliverableIds]);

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

  function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) {
      setInputsExpanded(true);
      void uploadCloudFiles(files).then(() => {
        pushToast(t("toastUploaded", { count: files.length }), "success");
      });
    }
    event.target.value = "";
  }

  const canExportDossier = Boolean(activeSessionId) && artifacts.length > 0 && !isExportingDossier;

  const renderArtifactList = (items: Artifact[]) => {
    const counts = new Map<string, number>();
    for (const item of items) {
      counts.set(item.filename, (counts.get(item.filename) ?? 0) + 1);
    }
    return (
      <ul className="space-y-0.5 pl-0 pr-0.5">
        {items.map((artifact) => (
          <ArtifactRow
            key={artifact.id}
            artifact={artifact}
            disambiguate={(counts.get(artifact.filename) ?? 0) > 1}
          />
        ))}
      </ul>
    );
  };

  return (
    <section id="artifact-tree" className="flex min-h-0 flex-1 flex-col p-3.5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-semibold text-slate-900">{t("results")}</h2>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            data-testid="export-dossier-button"
            aria-label={t("exportDossierAria")}
            title={t("exportDossierTooltip")}
            disabled={!canExportDossier}
            className="inline-flex h-7 items-center gap-1.5 px-2 text-[11.5px] font-medium text-slate-700 hover:text-slate-900 border border-slate-200 bg-white hover:bg-slate-50 shadow-xs disabled:opacity-50"
            onClick={() => void handleExportDossier()}
          >
            <Archive className="h-3.5 w-3.5 text-slate-500" />
            <span>{isExportingDossier ? t("exportingDossier") : t("exportDossier")}</span>
          </Button>
          <Button
            type="button"
            aria-label="复现"
            title={t("replayTooltip")}
            className="inline-flex h-7 items-center gap-1.5 px-2 text-[11.5px] font-medium text-slate-700 hover:text-slate-900 border border-slate-200 bg-white hover:bg-slate-50 shadow-xs"
            onClick={() => void createReplayLink()}
          >
            <Share2 className="h-3.5 w-3.5 text-slate-500" />
            <span>{t("replay")}</span>
          </Button>
        </div>
      </div>

      <ScrollArea className="min-h-0 flex-1">
        <div className="space-y-3.5 pb-2">
          {/* Tier 1: Inputs (Uploaded Session Files) */}
          <div data-testid="tier-inputs" className="rounded-xl border border-[#E6E4DD] bg-[#FAF9F6]/60 p-2.5">
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                aria-expanded={inputsExpanded}
                onClick={() => setInputsExpanded((v) => !v)}
                className="flex min-w-0 items-center gap-1.5 text-left text-[12px] font-semibold text-slate-700 hover:text-slate-950"
              >
                {inputsExpanded ? (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
                <span className="truncate">
                  {locale === "zh" ? "输入数据" : "Inputs"}
                </span>
                <span className="sr-only">{t("cloud")}</span>
                <span className="rounded-full bg-[#EAE8E1] px-1.5 py-0 font-mono text-[10px] font-medium text-slate-600">
                  {cloudFiles.length}
                </span>
              </button>
              <Button
                type="button"
                data-testid="inputs-upload-button"
                className="h-6 gap-1 px-2 text-[11px]"
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload className="h-3 w-3" />
                {t("upload")}
              </Button>
              <input
                id="file-upload-input"
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={handleUpload}
              />
            </div>
            {inputsExpanded ? (
              cloudFiles.length > 0 ? (
                <ul className="mt-2 space-y-0.5 pl-0">
                  {cloudFiles.map((file) => (
                    <InputFileRow key={file.id} file={file} />
                  ))}
                </ul>
              ) : (
                <p className="mt-2 rounded-md border border-dashed border-[#E6E4DD] bg-white/80 px-2.5 py-2 text-[11.5px] text-slate-400">
                  {locale === "zh"
                    ? "暂无上传数据，可点击上传或拖拽文件到中央区域"
                    : "No input files yet. Upload or drop files into the workspace."}
                </p>
              )
            ) : null}
          </div>

          {/* Tier 2: Verified Deliverables */}
          <div data-testid="tier-deliverables" className="rounded-xl border border-[#E6E4DD] bg-white p-2.5">
            <div className="flex items-center justify-between gap-2">
              <button
                type="button"
                aria-expanded={deliverablesExpanded}
                onClick={() => setDeliverablesExpanded((v) => !v)}
                className="flex min-w-0 items-center gap-1.5 text-left text-[12px] font-semibold text-slate-800 hover:text-slate-950"
              >
                {deliverablesExpanded ? (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                )}
                <span className="truncate">
                  {locale === "zh" ? "校验交付物" : "Verified Deliverables"}
                </span>
                <span className="rounded-full bg-emerald-50 px-1.5 py-0 font-mono text-[10px] font-medium text-emerald-700">
                  {deliverables.length}
                </span>
              </button>
              <div
                role="group"
                aria-label={locale === "zh" ? "交付物视图切换" : "Deliverables view mode"}
                className="flex items-center rounded-md border border-[#E6E4DD] bg-[#F4F3EE] p-0.5"
              >
                <button
                  type="button"
                  data-testid="artifact-view-list"
                  aria-pressed={viewMode === "list"}
                  title={locale === "zh" ? "列表视图" : "List view"}
                  onClick={() => setViewMode("list")}
                  className={`inline-flex h-5 w-5 items-center justify-center rounded transition ${
                    viewMode === "list"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  <List className="h-3 w-3" />
                </button>
                <button
                  type="button"
                  data-testid="artifact-view-tree"
                  aria-pressed={viewMode === "tree"}
                  title={locale === "zh" ? "目录树视图" : "Directory tree view"}
                  onClick={() => setViewMode("tree")}
                  className={`inline-flex h-5 w-5 items-center justify-center rounded transition ${
                    viewMode === "tree"
                      ? "bg-white text-slate-900 shadow-2xs"
                      : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  <FolderTree className="h-3 w-3" />
                </button>
              </div>
            </div>

            {deliverablesExpanded ? (
              <div className="mt-2">
                {artifacts.length === 0 ? (
                  <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-3 py-3 text-[12.5px] leading-5 text-slate-500">
                    {t("resultsEmpty")}
                  </p>
                ) : deliverables.length === 0 ? (
                  <p className="rounded-md border border-dashed border-slate-200 bg-slate-50 px-2.5 py-2 text-[11.5px] text-slate-400">
                    {locale === "zh"
                      ? "暂无主要交付物，请查看下方过程文件"
                      : "No primary deliverables yet; check intermediates below."}
                  </p>
                ) : viewMode === "tree" ? (
                  treeLoading ? (
                    <p className="px-2 py-2 text-[12px] text-slate-400">
                      {locale === "zh" ? "正在加载目录树…" : "Loading directory tree…"}
                    </p>
                  ) : (
                    <DirectoryTreeBranch nodes={displayTreeNodes} />
                  )
                ) : (
                  renderArtifactList(deliverables)
                )}
              </div>
            ) : null}
          </div>

          {/* Tier 3: Intermediates (Collapsed by default) */}
          <div data-testid="tier-intermediates" className="rounded-xl border border-[#E6E4DD] bg-[#FAF9F6]/40 p-2.5">
            <button
              type="button"
              data-testid="intermediates-toggle"
              aria-expanded={intermediatesExpanded}
              onClick={() => setIntermediatesExpanded((v) => !v)}
              className="flex w-full items-center gap-1.5 text-left text-[12px] font-semibold text-slate-600 hover:text-slate-900"
            >
              {intermediatesExpanded ? (
                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              )}
              <span className="truncate">
                {locale === "zh" ? "过程文件" : "Intermediates"}
              </span>
              <span className="rounded-full bg-[#EAE8E1] px-1.5 py-0 font-mono text-[10px] font-medium text-slate-500">
                {intermediates.length}
              </span>
            </button>
            {intermediatesExpanded ? (
              <div className="mt-2">
                {intermediates.length === 0 ? (
                  <p className="px-2 py-1 text-[11.5px] text-slate-400">
                    {locale === "zh" ? "暂无临时或日志过程文件" : "No intermediate or log files."}
                  </p>
                ) : (
                  renderArtifactList(intermediates)
                )}
              </div>
            ) : null}
          </div>

          {replayUrl ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50/90 p-2.5 text-xs text-slate-600 shadow-sm">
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
        </div>
      </ScrollArea>
    </section>
  );
}
