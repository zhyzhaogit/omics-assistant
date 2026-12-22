import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart2,
  Code2,
  Database,
  Download as DownloadIcon,
  ExternalLink,
  Eye,
  FileText,
  Flame,
  Globe,
  Loader2,
  Maximize2,
  Search,
  ShieldCheck,
  X,
} from 'lucide-react';
import { MarkdownRenderer } from '../markdown/MarkdownRenderer';
import { useOmicsStore, type Artifact, type ArtifactPreviewState } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';
import { wrapSandboxedHtmlDoc } from '../../utils/sandboxHtml';
import { fusionClient, type ArtifactTreeNode } from '../../api/fusionClient';
import { parseArtifactSnapshotPath } from '../../store/reducers/artifactReducer';
import { isDegTable, parseDegTable } from '../../utils/degParser';
import { isEnrichmentTable, parseEnrichmentTable } from '../../utils/enrichmentParser';
import { VolcanoPlotStudio } from '../charts/VolcanoPlotStudio';
import { EnrichmentDotplotStudio } from '../charts/EnrichmentDotplotStudio';
import { NotebookPreview } from './NotebookPreview';
import { formatLanguageBadge, highlightCode } from '../../utils/codeHighlight';

const INTERMEDIATE_DIR_SEGMENTS = new Set([
  'tmp',
  'temp',
  'logs',
  'log',
  'intermediate',
  'intermediates',
  'cache',
  'scratch',
  '__pycache__',
  '.tmp',
]);

const INTERMEDIATE_EXTENSIONS = [
  '.log',
  '.tmp',
  '.bak',
  '.pyc',
  '.pyo',
  '.err',
  '.out',
  '.pid',
  '.lock',
];

export type ArtifactTier = 'deliverable' | 'intermediate';

export function classifyArtifactTier(artifact: Pick<Artifact, 'filename' | 'path'>): ArtifactTier {
  const rawPath = artifact.path || artifact.filename || '';
  const sourcePath = (parseArtifactSnapshotPath(rawPath)?.sourcePath ?? rawPath).replace(/\\/g, '/');
  const normalized = sourcePath.toLowerCase();
  const segments = normalized.split('/').filter(Boolean);
  const dirs = segments.slice(0, -1);
  const baseName = (segments[segments.length - 1] ?? artifact.filename.toLowerCase()).trim();

  if (dirs.some((seg) => INTERMEDIATE_DIR_SEGMENTS.has(seg))) {
    return 'intermediate';
  }
  if (
    baseName.startsWith('.') ||
    baseName.startsWith('tmp_') ||
    baseName.startsWith('temp_') ||
    baseName.startsWith('debug_') ||
    baseName.startsWith('intermediate_') ||
    baseName === 'stdout.txt' ||
    baseName === 'stderr.txt'
  ) {
    return 'intermediate';
  }
  if (INTERMEDIATE_EXTENSIONS.some((ext) => baseName.endsWith(ext))) {
    return 'intermediate';
  }
  return 'deliverable';
}

export interface DisplayTreeNode {
  type: 'file' | 'directory';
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
    if (node.type === 'file') {
      files.push(node);
    } else if (Array.isArray(node.children)) {
      files.push(...flattenTreeFiles(node.children));
    }
  }
  return files;
}

function formatNodeBytes(sizeBytes: number | undefined): string | undefined {
  if (typeof sizeBytes !== 'number' || !Number.isFinite(sizeBytes)) return undefined;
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
  const root = new Map<
    string,
    DisplayTreeNode & {
      _childrenMap?: Map<string, DisplayTreeNode & { _childrenMap?: Map<string, unknown> }>;
    }
  >();

  const insertFile = (
    displayPath: string,
    info: { artifactId?: string; name: string; sha256?: string | null; sizeLabel?: string },
  ) => {
    const cleanPath = displayPath.replace(/^\/+/, '');
    const parts = cleanPath.split('/').filter(Boolean);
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
          type: 'directory',
          name: segment,
          path: prefix.join('/'),
          _childrenMap: new Map(),
        };
        currentMap.set(dirKey, dirNode);
      }
      currentMap = dirNode._childrenMap as typeof root;
    }

    const fileName = parts[parts.length - 1];
    const fileKey = `file:${info.artifactId ?? cleanPath}`;
    currentMap.set(fileKey, {
      type: 'file',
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
    const snapshot = parseArtifactSnapshotPath(fileNode.path || '');
    const logicalPath = snapshot ? snapshot.sourcePath : fileNode.path || fileNode.name;
    insertFile(logicalPath, {
      artifactId: fileNode.id,
      name: fileNode.name,
      sha256: fileNode.sha256 ?? matched?.sha256 ?? null,
      sizeLabel: matched?.size ?? formatNodeBytes(fileNode.size_bytes),
    });
  }

  const finalize = (map: typeof root): DisplayTreeNode[] => {
    const items = Array.from(map.values()).map((entry) => {
      if (entry.type === 'directory' && entry._childrenMap) {
        return {
          type: 'directory' as const,
          name: entry.name,
          path: entry.path,
          children: finalize(entry._childrenMap as typeof root),
        };
      }
      return {
        type: 'file' as const,
        name: entry.name,
        path: entry.path,
        artifactId: entry.artifactId,
        sha256: entry.sha256,
        sizeLabel: entry.sizeLabel,
      };
    });
    return items.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'directory' ? -1 : 1;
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
  if (abs === 0) return '0';
  if (abs < 0.001 || abs >= 1e6) {
    return num.toExponential(2);
  }
  if (abs >= 100) {
    return num.toFixed(2);
  }
  return num.toFixed(3);
}

export function TableArtifactPreview({
  name,
  artifactId,
  columns = [],
  rows = [],
  truncated,
  expanded,
}: {
  name?: string;
  artifactId?: string;
  columns?: string[];
  rows?: string[][];
  truncated?: boolean;
  expanded?: boolean;
}) {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const targetKind: 'artifact' | 'file' = useMemo(
    () => (artifactId && cloudFiles.some((f) => f.id === artifactId) ? 'file' : 'artifact'),
    [artifactId, cloudFiles],
  );

  const [filterQuery, setFilterQuery] = useState('');
  const [sortCol, setSortCol] = useState<number | null>(null);
  const [sortAsc, setSortAsc] = useState(true);

  const [serverColumns, setServerColumns] = useState<string[] | null>(null);
  const [serverRows, setServerRows] = useState<string[][] | null>(null);
  const [serverTotalRows, setServerTotalRows] = useState<number | null>(null);
  const [serverFilteredRows, setServerFilteredRows] = useState<number | null>(null);
  const [loadingServerTable, setLoadingServerTable] = useState(false);

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const queryGenerationRef = useRef(0);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(480);

  const canUseServerPagination = Boolean(expanded && truncated && activeSessionId && artifactId);
  const activeColumns = serverColumns ?? columns;

  useEffect(() => {
    const gen = ++queryGenerationRef.current;
    if (!canUseServerPagination || !activeSessionId || !artifactId) {
      setServerColumns(null);
      setServerRows(null);
      setServerTotalRows(null);
      setServerFilteredRows(null);
      setLoadingServerTable(false);
      return;
    }
    let cancelled = false;
    setLoadingServerTable(true);
    const sortBy = sortCol !== null ? activeColumns[sortCol] ?? '' : '';
    const timer = window.setTimeout(() => {
      void fusionClient
        .queryTabularData(activeSessionId, artifactId, targetKind, {
          offset: 0,
          limit: 500,
          sort_by: sortBy || undefined,
          sort_dir: sortAsc ? 'asc' : 'desc',
          q: filterQuery.trim() || undefined,
        })
        .then((res) => {
          if (cancelled || queryGenerationRef.current !== gen) return;
          setServerColumns(res.columns);
          setServerRows(res.rows);
          setServerTotalRows(res.total_rows);
          setServerFilteredRows(res.filtered_rows);
          setScrollTop(0);
          if (scrollRef.current) scrollRef.current.scrollTop = 0;
        })
        .catch(() => {})
        .finally(() => {
          if (!cancelled && queryGenerationRef.current === gen) setLoadingServerTable(false);
        });
    }, filterQuery.trim() ? 150 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canUseServerPagination, activeSessionId, artifactId, targetKind, sortCol, sortAsc, filterQuery]);

  const loadMoreServerRows = () => {
    if (
      !canUseServerPagination ||
      !activeSessionId ||
      !artifactId ||
      loadingServerTable ||
      !serverRows ||
      serverFilteredRows === null ||
      serverRows.length >= serverFilteredRows
    ) {
      return;
    }
    const gen = queryGenerationRef.current;
    setLoadingServerTable(true);
    const sortBy = sortCol !== null ? activeColumns[sortCol] ?? '' : '';
    void fusionClient
      .queryTabularData(activeSessionId, artifactId, targetKind, {
        offset: serverRows.length,
        limit: 500,
        sort_by: sortBy || undefined,
        sort_dir: sortAsc ? 'asc' : 'desc',
        q: filterQuery.trim() || undefined,
      })
      .then((res) => {
        if (queryGenerationRef.current !== gen) return;
        setServerRows((prev) => (prev ? [...prev, ...res.rows] : res.rows));
        setServerTotalRows(res.total_rows);
        setServerFilteredRows(res.filtered_rows);
      })
      .catch(() => {})
      .finally(() => {
        if (queryGenerationRef.current === gen) setLoadingServerTable(false);
      });
  };

  const baseRows = serverRows ?? rows;
  const isDeg = useMemo(() => isDegTable(activeColumns), [activeColumns]);
  const parsedGenes = useMemo(
    () => (isDeg ? parseDegTable(activeColumns, baseRows) : []),
    [isDeg, activeColumns, baseRows],
  );
  const isEnrichment = useMemo(() => isEnrichmentTable(activeColumns), [activeColumns]);
  const parsedTerms = useMemo(
    () => (isEnrichment ? parseEnrichmentTable(activeColumns, baseRows) : []),
    [isEnrichment, activeColumns, baseRows],
  );
  const [viewMode, setViewMode] = useState<'table' | 'volcano' | 'dotplot'>('table');

  const filteredRows = useMemo(() => {
    if (serverRows !== null) return serverRows;
    let result = rows;
    if (filterQuery.trim()) {
      const q = filterQuery.toLowerCase();
      result = result.filter((row) => row.some((cell) => cell.toLowerCase().includes(q)));
    }
    if (sortCol !== null) {
      result = [...result].sort((a, b) => {
        const valA = a[sortCol] ?? '';
        const valB = b[sortCol] ?? '';
        const numA = Number(valA);
        const numB = Number(valB);
        if (!Number.isNaN(numA) && !Number.isNaN(numB)) {
          return sortAsc ? numA - numB : numB - numA;
        }
        return sortAsc ? valA.localeCompare(valB) : valB.localeCompare(valA);
      });
    }
    return result;
  }, [serverRows, rows, filterQuery, sortCol, sortAsc]);

  const VIRTUAL_ROW_HEIGHT = 30;
  const VIRTUAL_OVERSCAN = 15;
  const isVirtualized = filteredRows.length > 80;
  const effectiveViewport = viewportHeight > 0 ? viewportHeight : 480;
  const startIdx = isVirtualized
    ? Math.max(0, Math.floor(scrollTop / VIRTUAL_ROW_HEIGHT) - VIRTUAL_OVERSCAN)
    : 0;
  const endIdx = isVirtualized
    ? Math.min(
        filteredRows.length,
        Math.ceil((scrollTop + effectiveViewport) / VIRTUAL_ROW_HEIGHT) + VIRTUAL_OVERSCAN,
      )
    : filteredRows.length;
  const visibleRows = isVirtualized ? filteredRows.slice(startIdx, endIdx) : filteredRows;
  const topPaddingPx = isVirtualized ? startIdx * VIRTUAL_ROW_HEIGHT : 0;
  const bottomPaddingPx = isVirtualized ? (filteredRows.length - endIdx) * VIRTUAL_ROW_HEIGHT : 0;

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

  if (isDeg && viewMode === 'volcano') {
    return (
      <div className={`flex flex-col gap-2 ${expanded ? 'h-full' : ''}`}>
        <div className="flex items-center justify-between border-b border-border/20 pb-2 px-1">
          <div className="flex items-center gap-1 rounded-md bg-muted p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-muted-foreground hover:text-foreground transition"
            >
              <Database className="h-3.5 w-3.5" />
              <span>{t('tablePreviewTabTable')}</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('volcano')}
              className="inline-flex items-center gap-1 rounded bg-card px-2.5 py-1 font-semibold text-foreground shadow-sm transition"
            >
              <Flame className="h-3.5 w-3.5 text-primary-text" />
              <span>{t('tablePreviewTabVolcano')}</span>
            </button>
          </div>
          <span className="text-[11px] text-muted-foreground font-mono">
            {t('tablePreviewGenesRendered', { count: parsedGenes.length })}
          </span>
        </div>
        <p data-testid="chart-preview-source" className="px-1 text-xs text-muted-foreground break-all">
          {t('tablePreviewChartSource', { name: name ?? t('tablePreviewCurrentFileFallback') })}
        </p>
        {truncated ? (
          <p
            data-testid="chart-preview-truncated-warning"
            className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-800 dark:text-amber-300"
          >
            {t('tablePreviewChartTruncated')}
          </p>
        ) : null}
        <div className="flex-1 overflow-auto">
          <VolcanoPlotStudio customGenes={parsedGenes} />
        </div>
      </div>
    );
  }

  if (isEnrichment && viewMode === 'dotplot') {
    return (
      <div className={`flex flex-col gap-2 ${expanded ? 'h-full' : ''}`}>
        <div className="flex items-center justify-between border-b border-border/20 pb-2 px-1">
          <div className="flex items-center gap-1 rounded-md bg-muted p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-muted-foreground hover:text-foreground transition"
            >
              <Database className="h-3.5 w-3.5" />
              <span>{t('tablePreviewTabTable')}</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('dotplot')}
              className="inline-flex items-center gap-1 rounded bg-card px-2.5 py-1 font-semibold text-foreground shadow-sm transition"
            >
              <BarChart2 className="h-3.5 w-3.5 text-primary-text" />
              <span>{t('tablePreviewTabDotplot')}</span>
            </button>
          </div>
          <span className="text-[11px] text-muted-foreground font-mono">
            {t('tablePreviewPathwaysRendered', { count: parsedTerms.length })}
          </span>
        </div>
        <p data-testid="chart-preview-source" className="px-1 text-xs text-muted-foreground break-all">
          {t('tablePreviewChartSource', { name: name ?? t('tablePreviewCurrentFileFallback') })}
        </p>
        {truncated ? (
          <p
            data-testid="chart-preview-truncated-warning"
            className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-800 dark:text-amber-300"
          >
            {t('tablePreviewChartTruncated')}
          </p>
        ) : null}
        <div className="flex-1 overflow-auto">
          <EnrichmentDotplotStudio customTerms={parsedTerms} />
        </div>
      </div>
    );
  }

  return (
    <div className={`flex flex-col gap-2 ${expanded ? 'h-full' : ''}`}>
      {!expanded && name ? (
        <p className="px-1 text-xs text-muted-foreground break-all">
          {t('tablePreviewCurrentFileLabel', { name })}
        </p>
      ) : null}
      <div className="flex items-center justify-between gap-2 px-1">
        {isDeg && (
          <div className="flex items-center gap-1 rounded-md bg-muted p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className="inline-flex items-center gap-1 rounded bg-card px-2.5 py-1 font-semibold text-foreground shadow-sm transition"
            >
              <Database className="h-3.5 w-3.5 text-muted-foreground" />
              <span>{t('tablePreviewTabTable')}</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('volcano')}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-muted-foreground hover:text-foreground transition"
            >
              <Flame className="h-3.5 w-3.5 text-primary-text" />
              <span>{t('tablePreviewTabVolcano')}</span>
            </button>
          </div>
        )}
        {isEnrichment && (
          <div className="flex items-center gap-1 rounded-md bg-muted p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode('table')}
              className="inline-flex items-center gap-1 rounded bg-card px-2.5 py-1 font-semibold text-foreground shadow-sm transition"
            >
              <Database className="h-3.5 w-3.5 text-muted-foreground" />
              <span>{t('tablePreviewTabTable')}</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode('dotplot')}
              className="inline-flex items-center gap-1 rounded px-2.5 py-1 font-medium text-muted-foreground hover:text-foreground transition"
            >
              <BarChart2 className="h-3.5 w-3.5 text-primary-text" />
              <span>{t('tablePreviewTabDotplot')}</span>
            </button>
          </div>
        )}
        {expanded ? (
          <div className="relative flex-1">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              value={filterQuery}
              onChange={(e) => setFilterQuery(e.target.value)}
              placeholder={t('filterPlaceholder')}
              className="w-full rounded-md border border-border/25 bg-card py-1.5 pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground/70 focus:border-border/60 focus:outline-none"
            />
          </div>
        ) : null}
        <span
          data-testid="virtual-table-row-counter"
          className="inline-flex shrink-0 items-center gap-1.5 text-[11px] text-muted-foreground"
        >
          {loadingServerTable ? <Loader2 className="h-3 w-3 animate-spin text-primary-text" /> : null}
          <span>
            {serverFilteredRows !== null && serverTotalRows !== null
              ? `${serverFilteredRows} / ${serverTotalRows} ${t('rowsCount')}`
              : `${filteredRows.length} / ${rows.length} ${t('rowsCount')}`}
          </span>
        </span>
      </div>
      <div
        ref={scrollRef}
        onScroll={(e) => {
          const el = e.currentTarget;
          setScrollTop(el.scrollTop);
          if (el.clientHeight > 0 && el.clientHeight !== viewportHeight) {
            setViewportHeight(el.clientHeight);
          }
          if (el.scrollTop + el.clientHeight >= el.scrollHeight - 240) {
            loadMoreServerRows();
          }
        }}
        className={`artifact-preview-table overflow-auto rounded-md border border-border/20 bg-card ${
          expanded ? 'flex-1' : 'max-h-40'
        }`}
      >
        <table className="w-full border-collapse font-mono text-[12px] text-foreground">
          <thead className="sticky top-0 z-10 bg-sidebar text-foreground">
            <tr>
              {activeColumns.map((column, colIdx) => (
                <th
                  key={column}
                  onClick={() => handleSort(colIdx)}
                  className="cursor-pointer select-none border-b border-border/25 px-2.5 py-1.5 text-left font-medium hover:bg-sidebar-accent transition"
                  title={t('clickToSort')}
                >
                  <div className="flex items-center gap-1">
                    <span>{column}</span>
                    {sortCol === colIdx ? (
                      sortAsc ? (
                        <ArrowUp className="h-3 w-3 text-foreground" />
                      ) : (
                        <ArrowDown className="h-3 w-3 text-foreground" />
                      )
                    ) : (
                      <ArrowUpDown className="h-2.5 w-2.5 text-muted-foreground opacity-45 hover:opacity-100" />
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {topPaddingPx > 0 ? (
              <tr aria-hidden="true" style={{ height: `${topPaddingPx}px` }}>
                <td colSpan={Math.max(1, activeColumns.length)} />
              </tr>
            ) : null}
            {visibleRows.map((row, localIdx) => {
              const rowIndex = startIdx + localIdx;
              return (
                <tr
                  key={`${rowIndex}-${row[0] ?? ''}`}
                  className="odd:bg-card even:bg-muted/35 hover:bg-accent/45 transition-colors"
                >
                  {row.map((cell, cellIndex) => {
                    const displayCell = formatTableCell(cell);
                    const isFormatted = displayCell !== cell;
                    return (
                      <td
                        key={`${cellIndex}-${cell}`}
                        title={isFormatted ? cell : undefined}
                        className="border-b border-border/10 px-2.5 py-1.5 whitespace-nowrap tabular-nums"
                      >
                        {filterQuery.trim() && cell.toLowerCase().includes(filterQuery.toLowerCase()) ? (
                          <mark className="rounded-sm bg-primary/45 px-0.5 text-foreground">
                            {displayCell}
                          </mark>
                        ) : (
                          displayCell
                        )}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
            {bottomPaddingPx > 0 ? (
              <tr aria-hidden="true" style={{ height: `${bottomPaddingPx}px` }}>
                <td colSpan={Math.max(1, activeColumns.length)} />
              </tr>
            ) : null}
          </tbody>
        </table>
        {truncated && serverRows === null ? (
          <p className="px-2 py-1 font-mono text-[10px] text-muted-foreground">
            {t('previewTruncated')}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function ImageArtifactPreview({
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

  useEffect(() => {
    if (!lightboxOpen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setLightboxOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [lightboxOpen]);

  return (
    <>
      <div
        className={`group relative rounded-xl border border-border/20 bg-muted/50 p-3 ${
          expanded ? 'flex h-full flex-col items-center justify-center overflow-auto' : ''
        }`}
      >
        <img
          className={`artifact-preview-image w-full rounded-lg bg-card object-contain cursor-zoom-in transition hover:opacity-95 ${
            expanded ? 'max-h-full' : 'max-h-40'
          }`}
          src={contentUrl}
          alt={name ?? t('artifactPreviewAlt')}
          onClick={() => setLightboxOpen(true)}
        />
        {expanded ? (
          <button
            type="button"
            onClick={() => setLightboxOpen(true)}
            className="absolute bottom-3 right-3 inline-flex items-center gap-1 rounded-full border border-border/25 bg-popover/90 px-2.5 py-1 text-[11px] font-medium text-popover-foreground shadow-sm backdrop-blur-sm opacity-0 transition group-hover:opacity-100 group-focus-within:opacity-100 hover:bg-accent"
          >
            <Maximize2 className="h-3 w-3" />
            <span>{t('zoomImage')}</span>
          </button>
        ) : null}
      </div>

      {lightboxOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={name ?? t('artifactPreviewAlt')}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-6"
          onClick={() => setLightboxOpen(false)}
        >
          <div
            className="relative max-h-full max-w-full overflow-auto rounded-lg border border-border/30 bg-popover p-2 text-popover-foreground shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-2 flex items-center justify-between border-b border-border/15 px-2 pb-1.5">
              <span className="text-xs font-medium text-foreground">{name ?? t('artifactPreviewAlt')}</span>
              <button
                type="button"
                aria-label={t('close')}
                onClick={() => setLightboxOpen(false)}
                className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground transition"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <img
              src={contentUrl}
              alt={name ?? t('artifactPreviewAlt')}
              className="max-h-[80vh] max-w-[85vw] rounded object-contain bg-card"
            />
          </div>
        </div>
      ) : null}
    </>
  );
}

export function CodeArtifactPreview({
  content,
  name,
  language,
  truncated,
  expanded,
}: {
  content: string;
  name?: string;
  language?: string;
  truncated?: boolean;
  expanded?: boolean;
}) {
  const { locale, t } = useI18n();
  const highlighted = useMemo(
    () => highlightCode(content, language, name),
    [content, language, name],
  );
  const badge = formatLanguageBadge(highlighted.language ?? language, name);

  return (
    <div
      data-testid="code-artifact-preview"
      className={`artifact-preview-text flex flex-col overflow-hidden rounded-xl border border-border/20 bg-card ${
        expanded ? 'h-full' : 'max-h-72'
      }`}
    >
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/20 bg-sidebar px-3 py-1.5 text-[11px] text-muted-foreground">
        <div className="flex items-center gap-2 font-mono">
          <Code2 className="h-3.5 w-3.5 text-primary-text" />
          <span
            data-testid="code-preview-language"
            className="rounded bg-secondary px-1.5 py-0.5 text-[10px] font-semibold uppercase text-secondary-foreground"
          >
            {badge}
          </span>
          {name ? <span className="truncate text-foreground/80">{name}</span> : null}
        </div>
        <span className="shrink-0 font-mono text-[10.5px] text-muted-foreground">
          {locale === 'zh' ? `${highlighted.lines.length} 行` : `${highlighted.lines.length} lines`}
        </span>
      </div>

      <div className="min-h-0 flex-1 overflow-auto bg-card py-2 font-mono text-[12px] leading-5">
        <table className="w-full border-collapse">
          <tbody>
            {highlighted.lines.map((lineHtml, idx) => (
              <tr key={idx} className="hover:bg-muted/50">
                <td
                  data-testid="code-line-number"
                  className="w-11 select-none border-r border-border/15 bg-muted/40 px-2.5 text-right align-top text-[11px] text-muted-foreground tabular-nums"
                >
                  {idx + 1}
                </td>
                <td className="px-3 align-top whitespace-pre text-foreground">
                  <code
                    className="hljs !bg-transparent !p-0"
                    dangerouslySetInnerHTML={{ __html: lineHtml || ' ' }}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {truncated ? (
        <p className="shrink-0 border-t border-border/20 bg-amber-500/10 px-3 py-1 font-mono text-[10.5px] text-amber-800 dark:text-amber-300">
          {t('previewTruncated')}
        </p>
      ) : null}
    </div>
  );
}

export function PdfArtifactPreview({
  inlineUrl,
  downloadUrl,
  name,
  expanded,
}: {
  inlineUrl?: string;
  downloadUrl?: string;
  name?: string;
  expanded?: boolean;
}) {
  const { locale } = useI18n();
  const embedSrc = inlineUrl ?? downloadUrl;
  const fallbackDownload = downloadUrl ?? inlineUrl;

  if (!embedSrc) {
    return (
      <div
        data-testid="pdf-preview-unavailable"
        className="flex flex-col items-center justify-center gap-2 rounded-xl border border-border/20 bg-muted/50 p-6 text-center text-[13px] text-muted-foreground"
      >
        <FileText className="h-6 w-6 text-muted-foreground" />
        <p>{locale === 'zh' ? '当前 PDF 链接不可用。' : 'PDF preview URL is unavailable.'}</p>
      </div>
    );
  }

  return (
    <div
      data-testid="pdf-artifact-preview"
      className={`flex flex-col overflow-hidden rounded-xl border border-border/20 bg-card ${
        expanded ? 'h-full min-h-[420px]' : 'h-80'
      }`}
    >
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/20 bg-sidebar px-3 py-1.5 text-[11.5px] text-muted-foreground">
        <div className="flex min-w-0 items-center gap-1.5">
          <FileText className="h-3.5 w-3.5 shrink-0 text-primary-text" />
          <span className="truncate font-mono text-foreground">{name ?? 'document.pdf'}</span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <a
            data-testid="pdf-open-new-tab"
            href={embedSrc}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-md border border-border/25 bg-card px-2 py-0.5 text-[11px] font-medium text-foreground transition hover:bg-accent"
          >
            <ExternalLink className="h-3 w-3" />
            <span>{locale === 'zh' ? '新标签页打开' : 'Open'}</span>
          </a>
          {fallbackDownload ? (
            <a
              data-testid="pdf-fallback-download"
              href={fallbackDownload}
              download
              className="inline-flex items-center gap-1 rounded-md border border-border/25 bg-card px-2 py-0.5 text-[11px] font-medium text-foreground transition hover:bg-accent"
            >
              <DownloadIcon className="h-3 w-3" />
              <span>{locale === 'zh' ? '下载 PDF' : 'Download PDF'}</span>
            </a>
          ) : null}
        </div>
      </div>

      <iframe
        data-testid="pdf-preview-frame"
        title={name ?? 'PDF Preview'}
        src={embedSrc}
        className="min-h-0 w-full flex-1 border-0 bg-muted"
      />
    </div>
  );
}

export function HtmlArtifactPreview({
  htmlContent,
  contentUrl,
  name,
  truncated,
  expanded,
}: {
  htmlContent?: string;
  contentUrl?: string;
  name?: string;
  truncated?: boolean;
  expanded?: boolean;
}) {
  const { locale } = useI18n();
  const [viewMode, setViewMode] = useState<'preview' | 'source'>('preview');
  const hasHtml = typeof htmlContent === 'string' && htmlContent.length > 0;

  return (
    <div
      data-testid="html-artifact-preview"
      className={`flex flex-col overflow-hidden rounded-xl border border-border/20 bg-card ${
        expanded ? 'h-full min-h-[420px]' : 'h-80'
      }`}
    >
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-border/20 bg-sidebar px-3 py-1.5 text-[11.5px]">
        <div className="flex items-center gap-1 rounded-md border border-border/20 bg-muted p-0.5">
          <button
            type="button"
            data-testid="html-toggle-preview"
            aria-pressed={viewMode === 'preview'}
            onClick={() => setViewMode('preview')}
            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium transition ${
              viewMode === 'preview'
                ? 'bg-card text-foreground shadow-sm'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <Eye className="h-3 w-3" />
            <span>{locale === 'zh' ? '交互预览' : 'Preview'}</span>
          </button>
          <button
            type="button"
            data-testid="html-toggle-source"
            aria-pressed={viewMode === 'source'}
            onClick={() => setViewMode('source')}
            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-medium transition ${
              viewMode === 'source'
                ? 'bg-card text-foreground shadow-sm'
                : 'text-muted-foreground hover:text-foreground'
            }`}
          >
            <Code2 className="h-3 w-3" />
            <span>{locale === 'zh' ? '源码' : 'Source'}</span>
          </button>
        </div>

        <div className="flex items-center gap-2 text-[10.5px] text-muted-foreground">
          <span
            data-testid="html-sandbox-badge"
            className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-medium text-emerald-800 dark:text-emerald-300"
          >
            <ShieldCheck className="h-3 w-3" />
            <span>{locale === 'zh' ? '沙箱隔离渲染' : 'Sandboxed'}</span>
          </span>
          {contentUrl ? (
            <a
              href={contentUrl}
              download
              className="inline-flex items-center gap-1 rounded border border-border/25 bg-card px-2 py-0.5 font-medium text-foreground transition hover:bg-accent"
            >
              <DownloadIcon className="h-3 w-3" />
              <span>{locale === 'zh' ? '下载' : 'Download'}</span>
            </a>
          ) : null}
        </div>
      </div>

      {truncated ? (
        <div className="shrink-0 border-b border-amber-500/30 bg-amber-500/10 px-3 py-1 text-[11px] text-amber-800 dark:text-amber-300">
          {locale === 'zh'
            ? 'HTML 报告体积较大，当前为截断预览；如需完整交互报告请下载原文件。'
            : 'HTML report preview is truncated due to size; download the file for the complete report.'}
        </div>
      ) : null}

      {!hasHtml ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center text-[12.5px] text-muted-foreground">
          <Globe className="h-6 w-6 text-muted-foreground" />
          <p>
            {locale === 'zh'
              ? '未能加载 HTML 报告正文，请下载查看完整文件。'
              : 'HTML content unavailable for sandboxed preview; please download the file.'}
          </p>
        </div>
      ) : viewMode === 'preview' ? (
        <iframe
          data-testid="html-preview-iframe"
          title={name ?? 'HTML Report Preview'}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          srcDoc={wrapSandboxedHtmlDoc(htmlContent)}
          className="min-h-0 w-full flex-1 border-0 bg-card"
        />
      ) : (
        <div className="min-h-0 flex-1 overflow-hidden p-2">
          <CodeArtifactPreview content={htmlContent} name={name} language="html" expanded />
        </div>
      )}
    </div>
  );
}

export function MarkdownArtifactPreview({
  content,
  name,
  truncated,
  expanded,
}: {
  content: string;
  name?: string;
  truncated?: boolean;
  expanded?: boolean;
}) {
  const { locale, t } = useI18n();
  const [viewMode, setViewMode] = useState<'rendered' | 'source'>('rendered');

  return (
    <div
      className={`artifact-preview-text flex flex-col overflow-hidden rounded-xl border border-border/20 bg-card ${
        expanded ? 'h-full' : 'max-h-60'
      }`}
    >
      {expanded ? (
        <div className="flex shrink-0 items-center justify-between border-b border-border/20 bg-sidebar px-3 py-1.5 text-[11px]">
          <div className="flex items-center gap-1 rounded-md border border-border/20 bg-muted p-0.5">
            <button
              type="button"
              data-testid="markdown-toggle-preview"
              aria-pressed={viewMode === 'rendered'}
              onClick={() => setViewMode('rendered')}
              className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium transition ${
                viewMode === 'rendered'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Eye className="h-3 w-3" />
              <span>{locale === 'zh' ? '排版视图' : 'Rendered'}</span>
            </button>
            <button
              type="button"
              data-testid="markdown-toggle-source"
              aria-pressed={viewMode === 'source'}
              onClick={() => setViewMode('source')}
              className={`inline-flex items-center gap-1 rounded px-2 py-0.5 font-medium transition ${
                viewMode === 'source'
                  ? 'bg-card text-foreground shadow-sm'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Code2 className="h-3 w-3" />
              <span>{locale === 'zh' ? '源码' : 'Source'}</span>
            </button>
          </div>
          <span className="font-mono text-[10px] uppercase text-muted-foreground">MARKDOWN</span>
        </div>
      ) : null}

      {viewMode === 'source' ? (
        <div className="min-h-0 flex-1 overflow-hidden p-2">
          <CodeArtifactPreview
            content={content}
            name={name}
            language="markdown"
            truncated={truncated}
            expanded
          />
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-auto p-3">
          <MarkdownRenderer content={content} density="preview" />
          {truncated ? (
            <p className="mt-2 font-mono text-[10px] text-muted-foreground">
              {t('previewTruncated')}
            </p>
          ) : null}
        </div>
      )}
    </div>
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
  if (preview.kind === 'table') {
    return (
      <TableArtifactPreview
        key={preview.artifactId ?? preview.name}
        name={preview.name}
        artifactId={preview.artifactId}
        columns={preview.columns}
        rows={preview.rows}
        truncated={preview.truncated}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'image' && preview.contentUrl) {
    return (
      <ImageArtifactPreview
        key={preview.contentUrl}
        contentUrl={preview.contentUrl}
        name={preview.name}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'pdf') {
    return (
      <PdfArtifactPreview
        key={preview.inlineUrl ?? preview.contentUrl ?? preview.name}
        inlineUrl={preview.inlineUrl}
        downloadUrl={preview.downloadUrl ?? preview.contentUrl}
        name={preview.name}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'html') {
    return (
      <HtmlArtifactPreview
        key={preview.artifactId ?? preview.name}
        htmlContent={preview.content}
        contentUrl={preview.contentUrl}
        name={preview.name}
        truncated={preview.truncated}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'notebook') {
    return (
      <NotebookPreview
        key={preview.artifactId ?? preview.name}
        name={preview.name}
        cells={preview.cells}
        content={preview.content}
        language={preview.language}
        totalCells={preview.totalCells}
        truncated={preview.truncated}
        parseError={preview.parseError}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'code' || preview.kind === 'json') {
    return (
      <CodeArtifactPreview
        key={`${preview.artifactId ?? preview.name}-${preview.language ?? preview.kind}`}
        content={preview.content ?? ''}
        name={preview.name}
        language={preview.kind === 'json' ? 'json' : preview.language}
        truncated={preview.truncated}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'markdown') {
    return (
      <MarkdownArtifactPreview
        key={preview.artifactId ?? preview.name}
        content={preview.content ?? ''}
        name={preview.name}
        truncated={preview.truncated}
        expanded={expanded}
      />
    );
  }
  if (preview.kind === 'link' && preview.contentUrl) {
    return (
      <a
        className="artifact-preview-text block truncate rounded-md bg-muted p-2 font-mono text-[11px] text-link hover:text-link-hover underline"
        href={preview.contentUrl}
      >
        {preview.contentUrl}
      </a>
    );
  }
  return (
    <pre
      className={`artifact-preview-text overflow-auto rounded-md border border-border/20 bg-muted p-3 font-mono text-[12px] leading-5 text-foreground ${
        expanded ? 'h-full' : 'max-h-40'
      }`}
    >
      {preview.content ?? t('selectArtifactPreview')}
    </pre>
  );
}
