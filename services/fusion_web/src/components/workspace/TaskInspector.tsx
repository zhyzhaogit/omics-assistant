import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Archive,
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Columns2,
  Download,
  FileText,
  Folder,
  FolderOpen,
  FolderUp,
  HardDrive,
  List,
  Loader2,
  Lock,
  MessageSquarePlus,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { useOmicsStore, type Artifact } from '../../store/useOmicsStore';
import { clampInspectorWidth, useUiStore } from '../../store/uiStore';
import { ApiStatusError, fusionClient, type ArtifactTreeNode } from '../../api/fusionClient';
import { ProjectDrivePanel } from './ProjectDrivePanel';
import { authenticatedFetch } from '../../auth/authClient';
import {
  getArtifactRunLabels,
  getArtifactZipTargets,
  parseArtifactSnapshotPath,
} from '../../store/reducers/artifactReducer';
import { downloadContent } from '../../lib/download';
import { fetchAndDownloadArtifactsZip } from '../../lib/zip';
import { cn, formatBytes } from '../../lib/utils';
import { buildLogicalDisplayTree, classifyArtifactTier, type DisplayTreeNode } from '../../utils/artifactTree';
import type { TraceAccordionRecord } from './TraceAccordion';
import { useI18n } from '../../i18n';
import { ArtifactKindIcon, buildExecutionTraceMarkdown } from './inspector/inspectorUtils';
import { InspectorTodoSection } from './inspector/InspectorTodoSection';
import { InspectorNotesSection } from './inspector/InspectorNotesSection';
import { InspectorComputeSection } from './inspector/InspectorComputeSection';

export interface TaskInspectorProps {
  sessionTitle: string;
  traces: TraceAccordionRecord[];
  onLocateTrace?: (traceIdOrStepId: string) => void;
  onAfterSelect?: () => void;
  isMobileDrawer?: boolean;
  className?: string;
}

export function TaskInspector({
  sessionTitle,
  traces,
  onLocateTrace,
  onAfterSelect,
  isMobileDrawer = false,
  className,
}: TaskInspectorProps) {
  const { t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const projects = useOmicsStore((state) => state.projects);
  const hasLoadedActiveProject = projects.some((project) => project.id === activeProjectId);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const runLabels = useMemo(() => getArtifactRunLabels(artifacts), [artifacts]);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const governance = useOmicsStore((state) => state.governance);
  const isExportingDossier = useOmicsStore((state) => state.isExportingDossier);
  const exportDossier = useOmicsStore((state) => state.exportDossier);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);
  const focusStepForArtifact = useOmicsStore((state) => state.focusStepForArtifact);

  const layoutConfig = useUiStore((state) => state.layoutConfig);
  const toggleLayoutPanel = useUiStore((state) => state.toggleLayoutPanel);
  const rightInspectorWidth = useUiStore((state) => state.rightInspectorWidth);
  const setRightInspectorWidth = useUiStore((state) => state.setRightInspectorWidth);
  const activeDockedTabId = useUiStore((state) => state.activeDockedTabId);
  const openDockedTab = useUiStore((state) => state.openDockedTab);
  const closeDockedTab = useUiStore((state) => state.closeDockedTab);
  const openDialog = useUiStore((state) => state.openDialog);
  const pushToast = useUiStore((state) => state.pushToast);

  const [resultsExpanded, setResultsExpanded] = useState(true);
  const [intermediatesExpanded, setIntermediatesExpanded] = useState(false);
  const [inputsExpanded, setInputsExpanded] = useState(false);
  const [driveExpanded, setDriveExpanded] = useState(false);
  const [driveRefreshKey, setDriveRefreshKey] = useState(0);

  const handleSaveItemToProject = async (itemId: string, name: string, sourceKind: 'file' | 'artifact') => {
    if (!activeSessionId || !activeProjectId) return;
    try {
      await fusionClient.saveSessionItemToProject(activeProjectId, {
        session_id: activeSessionId,
        item_id: itemId,
        source_kind: sourceKind,
        category: sourceKind === 'file' ? 'uploads' : 'results',
        overwrite: false,
      });
      if (useOmicsStore.getState().activeProjectId !== activeProjectId) return;
      setDriveRefreshKey((k) => k + 1);
      pushToast(t('inspectorSaveToProjectSuccess', { name }), 'success');
    } catch (err) {
      if (useOmicsStore.getState().activeProjectId !== activeProjectId) return;
      pushToast(
        err instanceof ApiStatusError && err.status === 409
          ? t('driveFileConflict', { name })
          : t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }),
        'error',
      );
    }
  };

  const handleDeleteArtifact = (artifact: Artifact) => {
    if (!activeSessionId) return;
    const targetSession = activeSessionId;
    openDialog({
      kind: 'confirm',
      title: t('inspectorDeleteArtifact'),
      message: t('inspectorDeleteArtifactConfirm', { name: runLabels.get(artifact.id)?.name ?? artifact.filename }),
      confirmLabel: t('commonDelete'),
      destructive: true,
      onConfirm: () => {
        void (async () => {
          try {
            await fusionClient.deleteArtifact(targetSession, artifact.id);
            closeDockedTab(`artifact:${artifact.id}`);
            useOmicsStore.setState((state) => {
              const nextPreview =
                state.artifactPreview.kind !== 'empty' && state.artifactPreview.artifactId === artifact.id
                  ? ({ kind: 'empty' } as const)
                  : state.artifactPreview;
              return {
                artifacts: state.artifacts.filter((item) => item.id !== artifact.id),
                artifactPreview: nextPreview,
              };
            });
            pushToast(t('inspectorArtifactDeleted', { name: artifact.filename }), 'success');
          } catch (err) {
            if (err instanceof ApiStatusError && err.status === 409) {
              pushToast(
                err.message.includes('ScientistSignoff') ? t('inspectorArtifactProtected') : err.message,
                'error',
              );
            } else {
              pushToast(t('toastActionFailed', { message: err instanceof Error ? err.message : String(err) }), 'error');
            }
          }
        })();
      },
    });
  };

  const [resultView, setResultView] = useState<'list' | 'column'>('list');
  const [resultSort, setResultSort] = useState<'time' | 'size' | 'name'>('size');
  const [sortMenuOpen, setSortMenuOpen] = useState(false);
  const [downloadMenuOpen, setDownloadMenuOpen] = useState(false);
  const [resultFilter, setResultFilter] = useState('');
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [collapsedDirs, setCollapsedDirs] = useState<Record<string, boolean>>({});
  const [treeNodes, setTreeNodes] = useState<ArtifactTreeNode[]>([]);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [zipBusyLabel, setZipBusyLabel] = useState<string | null>(null);

  const sortMenuRef = useRef<HTMLDivElement>(null);
  const downloadMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setSelectedIds([]);
    setCollapsedDirs({});
    setTreeNodes([]);
  }, [activeSessionId]);

  useEffect(() => {
    const onMouseDown = (e: MouseEvent) => {
      if (sortMenuRef.current && !sortMenuRef.current.contains(e.target as Node)) {
        setSortMenuOpen(false);
      }
      if (downloadMenuRef.current && !downloadMenuRef.current.contains(e.target as Node)) {
        setDownloadMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onMouseDown);
    return () => document.removeEventListener('mousedown', onMouseDown);
  }, []);

  const sortedFilteredArtifacts = useMemo(() => {
    const q = resultFilter.trim().toLowerCase();
    const list = artifacts.filter((a) => {
      if (!q) return true;
      const sourcePath = parseArtifactSnapshotPath(a.path || '')?.sourcePath ?? a.path ?? '';
      return a.filename.toLowerCase().includes(q) || sourcePath.toLowerCase().includes(q);
    });
    return [...list].sort((a, b) => {
      if (resultSort === 'size') return (b.sizeBytes ?? 0) - (a.sizeBytes ?? 0);
      if (resultSort === 'time') return (b.generatedAt ?? '').localeCompare(a.generatedAt ?? '');
      return a.filename.localeCompare(b.filename);
    });
  }, [artifacts, resultFilter, resultSort]);

  const { deliverables, intermediates } = useMemo(() => {
    const del: Artifact[] = [];
    const inter: Artifact[] = [];
    for (const item of sortedFilteredArtifacts) {
      if (classifyArtifactTier(item) === 'intermediate') inter.push(item);
      else del.push(item);
    }
    return { deliverables: del, intermediates: inter };
  }, [sortedFilteredArtifacts]);

  const deliverableIds = useMemo(() => new Set(deliverables.map((a) => a.id)), [deliverables]);

  const logicalDeliverableTree = useMemo(() => {
    if (treeNodes.length > 0) {
      return buildLogicalDisplayTree(treeNodes, deliverables, deliverableIds);
    }
    if (deliverables.length === 0) return [] as DisplayTreeNode[];
    const fallbackRaw: ArtifactTreeNode[] = deliverables.map((a) => ({
      type: 'file',
      id: a.id,
      name: a.filename,
      path: a.path || a.filename,
      size_bytes: a.sizeBytes,
      sha256: a.sha256 ?? null,
    }));
    return buildLogicalDisplayTree(fallbackRaw, deliverables, deliverableIds);
  }, [treeNodes, deliverables, deliverableIds]);

  const hasNestedDirs = useMemo(
    () => logicalDeliverableTree.some((node) => node.type === 'directory'),
    [logicalDeliverableTree],
  );

  const openArtifact = (artifact: Artifact) => {
    void previewArtifact(artifact.id);
    openDockedTab({
      id: `artifact:${artifact.id}`,
      kind: 'artifact',
      sessionId: activeSessionId ?? undefined,
      artifactId: artifact.id,
      title: artifact.filename,
      path: artifact.path || artifact.filename,
    });
    onAfterSelect?.();
  };

  const openInputFile = (file: Artifact) => {
    void previewCloudFile(file.id);
    openDockedTab({
      id: `file:${file.id}`,
      kind: 'file',
      fileId: file.id,
      title: file.filename,
      path: file.path || file.filename,
    });
    onAfterSelect?.();
  };

  const handleRefreshResults = async () => {
    if (!activeSessionId || isRefreshing) return;
    setIsRefreshing(true);
    try {
      const nodes = await fusionClient.getArtifactTree(activeSessionId);
      setTreeNodes(nodes);
      pushToast(t('inspectorResultsRefreshed'), 'info');
    } catch (error) {
      pushToast(t('toastActionFailed', { message: error instanceof Error ? error.message : String(error) }), 'error');
    } finally {
      setIsRefreshing(false);
    }
  };

  const handleZipDownload = async (targets: Artifact[], zipFilename: string) => {
    if (!activeSessionId || targets.length === 0 || zipBusyLabel) return;
    const zipTargets = getArtifactZipTargets(targets);
    setZipBusyLabel(t('inspectorZipPreparing', { done: 0, total: zipTargets.length }));
    try {
      const result = await fetchAndDownloadArtifactsZip(
        activeSessionId,
        zipTargets,
        async (sessionId, artifact) => {
          const url = fusionClient.artifactContentUrl(sessionId, artifact.id);
          const response = await authenticatedFetch(url);
          if (!response.ok) {
            throw new Error(`HTTP ${response.status} for ${artifact.name}`);
          }
          return await response.arrayBuffer();
        },
        {
          zipFilename,
          onProgress: (done, total) => setZipBusyLabel(t('inspectorZipPreparing', { done, total })),
        },
      );
      pushToast(t('inspectorZipSuccess', { count: result.fileCount, size: formatBytes(result.totalBytes) }), 'success');
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (/50 MB|limit/i.test(message)) {
        pushToast(t('inspectorZipLimitExceeded'), 'error');
      } else {
        pushToast(t('inspectorZipFailed', { message }), 'error');
      }
    } finally {
      setZipBusyLabel(null);
    }
  };

  const handleViewSourceInTrace = (artifact: Artifact) => {
    const matched = focusStepForArtifact({
      id: artifact.id,
      filename: artifact.filename,
      path: artifact.path,
    });
    if (matched) {
      onLocateTrace?.(matched);
      onAfterSelect?.();
    } else {
      pushToast(t('inspectorTraceNotLinked'), 'info');
    }
  };

  const handleResizeStart = (e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = rightInspectorWidth;
    const onMove = (ev: MouseEvent) => {
      setRightInspectorWidth(clampInspectorWidth(startW + (startX - ev.clientX)));
    };
    const onUp = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));
  };

  const anyVisible = layoutConfig.todo || layoutConfig.results || layoutConfig.notes || layoutConfig.compute;
  const sortLabel =
    resultSort === 'size'
      ? t('inspectorSortSize')
      : resultSort === 'time'
        ? t('inspectorSortTime')
        : t('inspectorSortName');

  const renderArtifactName = (artifact: Artifact) => {
    const label = runLabels.get(artifact.id);
    return (
      <span className="min-w-0 font-medium">
        <span className="block truncate">{artifact.filename}</span>
        {label ? (
          <span title={label.runId} className="block font-mono text-[10.5px] font-normal text-muted-foreground">
            {label.tag}
          </span>
        ) : null}
      </span>
    );
  };

  const renderArtifactRow = (artifact: Artifact, indent = 0) => {
    const checked = selectedIds.includes(artifact.id);
    const isActive = activeDockedTabId === `artifact:${artifact.id}`;
    const downloadHref =
      activeSessionId && artifact.id.startsWith('artifact-')
        ? fusionClient.artifactContentUrl(activeSessionId, artifact.id)
        : undefined;
    const label = runLabels.get(artifact.id);
    const displayName = label?.name ?? artifact.filename;
    const sourcePath = parseArtifactSnapshotPath(artifact.path || '')?.sourcePath ?? artifact.path;

    return (
      <li
        key={artifact.id}
        data-testid="artifact-row"
        data-active={isActive ? 'true' : undefined}
        style={indent > 0 ? { paddingLeft: `${indent * 12 + 6}px` } : undefined}
        onClick={() => openArtifact(artifact)}
        className={cn(
          'group flex items-center gap-1.5 rounded-md px-1.5 py-1.5 text-[12px] cursor-pointer transition-colors min-w-0',
          label && 'flex-wrap',
          isActive ? 'bg-accent/65 text-foreground' : 'hover:bg-sidebar text-foreground',
        )}
      >
        <button
          type="button"
          role="checkbox"
          aria-checked={checked}
          aria-label={t('inspectorSelectFileAria', { name: displayName })}
          onClick={(e) => {
            e.stopPropagation();
            toggleSelect(artifact.id);
          }}
          className={cn(
            'flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px] border transition-colors cursor-pointer',
            checked
              ? 'border-border bg-primary text-primary-foreground'
              : 'border-border/35 bg-background hover:border-border',
          )}
        >
          {checked ? <Check className="h-2.5 w-2.5" strokeWidth={3} /> : null}
        </button>

        <button
          type="button"
          data-testid="artifact-preview-button"
          aria-label={t('previewArtifactAria', { title: displayName })}
          onClick={(e) => {
            e.stopPropagation();
            openArtifact(artifact);
          }}
          className={cn(
            'flex flex-1 items-center gap-1.5 text-left cursor-pointer',
            label ? 'min-w-[86px]' : 'min-w-0',
          )}
          title={label?.title ?? (sourcePath || artifact.filename)}
        >
          <ArtifactKindIcon artifact={artifact} active={isActive} />
          {renderArtifactName(artifact)}
        </button>

        <span className="shrink-0 font-mono text-[10px] text-muted-foreground group-focus-within:hidden group-hover:hidden [@media(hover:none)]:hidden">
          {artifact.size}
        </span>

        <div
          className="ml-auto hidden shrink-0 items-center gap-0.5 group-focus-within:flex group-hover:flex [@media(hover:none)]:flex"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            title={t('inspectorViewSourceTrace')}
            onClick={() => handleViewSourceInTrace(artifact)}
            className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground cursor-pointer"
          >
            <Code2 className="h-3 w-3" />
          </button>
          <button
            type="button"
            title={t('viewerAskAboutBtn')}
            onClick={() => {
              addArtifactAnchor({
                id: artifact.id,
                name: artifact.filename,
                path: artifact.path || artifact.filename,
                kind: artifact.previewKind,
              });
              pushToast(t('viewerAnchorAdded', { name: artifact.filename }), 'success');
            }}
            className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground cursor-pointer"
          >
            <MessageSquarePlus className="h-3 w-3" />
          </button>
          {downloadHref ? (
            <a
              href={downloadHref}
              download
              title={t('download')}
              className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground"
            >
              <Download className="h-3 w-3" />
            </a>
          ) : null}
          {activeSessionId && artifact.id.startsWith('artifact-') ? (
            <>
              <button
                type="button"
                title={t('inspectorSaveToProject')}
                onClick={() => void handleSaveItemToProject(artifact.id, artifact.filename, 'artifact')}
                className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground cursor-pointer"
              >
                <FolderUp className="h-3 w-3" />
              </button>
              <button
                type="button"
                title={t('inspectorDeleteArtifact')}
                onClick={() => handleDeleteArtifact(artifact)}
                className="rounded p-0.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive cursor-pointer"
              >
                <Trash2 className="h-3 w-3" />
              </button>
            </>
          ) : null}
        </div>
      </li>
    );
  };

  const renderTreeNodes = (nodes: DisplayTreeNode[], depth = 0) => (
    <ul className="space-y-0.5">
      {nodes.map((node) => {
        if (node.type === 'directory') {
          const isCollapsed = collapsedDirs[node.path] === true;
          return (
            <li key={`dir-${node.path}`}>
              <button
                type="button"
                style={{ paddingLeft: `${depth * 12 + 4}px` }}
                onClick={() =>
                  setCollapsedDirs((prev) => ({
                    ...prev,
                    [node.path]: !prev[node.path],
                  }))
                }
                className="flex w-full items-center gap-1.5 rounded px-1 py-1 text-left text-[11.5px] font-medium text-muted-foreground hover:bg-sidebar hover:text-foreground cursor-pointer"
              >
                {isCollapsed ? (
                  <ChevronRight className="h-3 w-3 shrink-0" />
                ) : (
                  <ChevronDown className="h-3 w-3 shrink-0" />
                )}
                {isCollapsed ? (
                  <Folder className="h-3.5 w-3.5 shrink-0 text-amber-600/80 dark:text-amber-400/80" />
                ) : (
                  <FolderOpen className="h-3.5 w-3.5 shrink-0 text-amber-600/80 dark:text-amber-400/80" />
                )}
                <span className="truncate">{node.name}</span>
              </button>
              {!isCollapsed && node.children ? renderTreeNodes(node.children, depth + 1) : null}
            </li>
          );
        }
        const matched = node.artifactId ? deliverables.find((a) => a.id === node.artifactId) : undefined;
        if (!matched) return null;
        return renderArtifactRow(matched, depth);
      })}
    </ul>
  );

  return (
    <div className={cn('flex h-full shrink-0 overflow-hidden', className)}>
      {!isMobileDrawer ? (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label={t('taskDetailResizeInspectorAria')}
          onMouseDown={handleResizeStart}
          className="group relative w-[1px] shrink-0 cursor-col-resize bg-border/60"
        >
          <div className="absolute inset-y-0 -left-1 -right-1 transition-colors group-hover:bg-primary/45" />
        </div>
      ) : null}

      <aside
        id="right-pane"
        aria-label={t('taskDetailInspectorAria')}
        style={isMobileDrawer ? undefined : { width: rightInspectorWidth }}
        className={cn(
          'flex h-full min-w-0 flex-col overflow-y-auto overflow-x-hidden bg-background',
          isMobileDrawer ? 'w-full' : 'shrink-0',
        )}
      >
        {!anyVisible ? (
          <div className="flex flex-1 items-center justify-center p-4 text-center text-[12px] text-muted-foreground">
            {t('inspectorAllPanelsHidden')}
          </div>
        ) : (
          <>
            {/* 1. Todo Section */}
            {layoutConfig.todo ? (
              <InspectorTodoSection onLocateTrace={onLocateTrace} onAfterSelect={onAfterSelect} />
            ) : null}

            {/* 2. Results Section */}
            {layoutConfig.results ? (
              <section
                id="artifact-tree"
                className={cn(
                  'border-b border-border/30',
                  resultsExpanded ? 'flex min-h-[260px] flex-1 flex-col' : 'shrink-0',
                )}
              >
                <div className="oa-section-underline flex shrink-0 items-center justify-between gap-1 px-2.5 py-2">
                  <button
                    type="button"
                    onClick={() => setResultsExpanded((v) => !v)}
                    className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
                  >
                    {resultsExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    )}
                    <span className="truncate">{t('inspectorPanelResults')}</span>
                  </button>

                  <div className="flex shrink-0 items-center gap-0.5">
                    <button
                      type="button"
                      title={t('inspectorRefreshResults')}
                      onClick={() => void handleRefreshResults()}
                      className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                    >
                      <RefreshCw className={cn('h-3 w-3', isRefreshing && 'animate-spin')} />
                    </button>
                    <button
                      type="button"
                      title={t('inspectorListView')}
                      onClick={() => setResultView('list')}
                      className={cn(
                        'rounded p-1 cursor-pointer',
                        resultView === 'list'
                          ? 'bg-primary text-primary-foreground'
                          : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                      )}
                    >
                      <List className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      title={t('inspectorColumnView')}
                      onClick={() => setResultView('column')}
                      className={cn(
                        'rounded p-1 cursor-pointer',
                        resultView === 'column'
                          ? 'bg-primary text-primary-foreground'
                          : 'text-muted-foreground hover:bg-sidebar-accent hover:text-foreground',
                      )}
                    >
                      <Columns2 className="h-3 w-3" />
                    </button>

                    <div ref={sortMenuRef} className="relative">
                      <button
                        type="button"
                        aria-label={t('inspectorSortMenuAria')}
                        onClick={() => setSortMenuOpen((v) => !v)}
                        className="h-6 rounded px-1 text-[10.5px] font-medium text-foreground/85 hover:bg-sidebar-accent cursor-pointer"
                      >
                        {sortLabel}
                      </button>
                      {sortMenuOpen ? (
                        <div className="absolute right-0 top-full z-50 mt-1 w-28 rounded-lg border border-border bg-popover p-1 text-[11.5px] text-popover-foreground shadow-lg">
                          {(
                            [
                              ['time', t('inspectorSortTime')],
                              ['size', t('inspectorSortSize')],
                              ['name', t('inspectorSortName')],
                            ] as const
                          ).map(([key, label]) => (
                            <button
                              key={key}
                              type="button"
                              onClick={() => {
                                setResultSort(key);
                                setSortMenuOpen(false);
                              }}
                              className="flex w-full items-center justify-between rounded px-2 py-1 hover:bg-sidebar-accent cursor-pointer"
                            >
                              <span>{label}</span>
                              {resultSort === key ? <Check className="h-3 w-3" /> : null}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>

                    <div ref={downloadMenuRef} className="relative">
                      <button
                        type="button"
                        aria-label={t('inspectorDownloadMenuAria')}
                        title={t('download')}
                        onClick={() => setDownloadMenuOpen((v) => !v)}
                        className="rounded p-1 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                      >
                        <Download className="h-3 w-3" />
                      </button>
                      {downloadMenuOpen ? (
                        <div className="absolute right-0 top-full z-50 mt-1 w-48 rounded-lg border border-border bg-popover p-1 text-[11.5px] text-popover-foreground shadow-lg">
                          <button
                            type="button"
                            disabled={artifacts.length === 0 || Boolean(zipBusyLabel)}
                            onClick={() => {
                              setDownloadMenuOpen(false);
                              const safe = sessionTitle.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 32) || 'omics';
                              void handleZipDownload(artifacts, `${safe}_results.zip`);
                            }}
                            className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
                          >
                            <Archive className="h-3.5 w-3.5 text-muted-foreground" />
                            <span>{t('inspectorDownloadAllZip')}</span>
                          </button>
                          <button
                            type="button"
                            disabled={!activeSessionId || isExportingDossier}
                            onClick={() => {
                              setDownloadMenuOpen(false);
                              void exportDossier().then((ok) => {
                                pushToast(
                                  ok ? t('toastDossierExported') : t('toastDossierExportFailed'),
                                  ok ? 'success' : 'error',
                                );
                              });
                            }}
                            className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
                          >
                            <Download className="h-3.5 w-3.5 text-muted-foreground" />
                            <span>{t('inspectorDownloadDossier')}</span>
                          </button>
                          <button
                            type="button"
                            disabled={!activeSessionId || traces.length === 0}
                            onClick={() => {
                              setDownloadMenuOpen(false);
                              const safe = sessionTitle.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 32) || 'omics';
                              downloadContent(
                                `${safe}_trace.md`,
                                buildExecutionTraceMarkdown(sessionTitle, activeSessionId, traces),
                                'text/markdown;charset=utf-8',
                              );
                              pushToast(t('inspectorTraceExported'), 'success');
                            }}
                            className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left hover:bg-sidebar-accent disabled:opacity-45 cursor-pointer"
                          >
                            <Code2 className="h-3.5 w-3.5 text-muted-foreground" />
                            <span>{t('inspectorDownloadTraceMd')}</span>
                          </button>
                        </div>
                      ) : null}
                    </div>

                    <button
                      type="button"
                      title={t('inspectorHidePanel')}
                      onClick={() => toggleLayoutPanel('results')}
                      className="rounded p-0.5 text-muted-foreground hover:bg-sidebar-accent hover:text-foreground cursor-pointer"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                </div>

                {resultsExpanded ? (
                  <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden p-2">
                    {governance?.signoff ? (
                      <div
                        data-testid="inspector-signoff-lock-badge"
                        title={t('inspectorArtifactProtected')}
                        className="oa-seal-badge flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11px] font-medium"
                      >
                        <Lock className="h-3 w-3 shrink-0" />
                        <span className="truncate">{t('inspectorSignoffLockedBadge')}</span>
                      </div>
                    ) : null}
                    <div className="relative shrink-0">
                      <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                      <input
                        value={resultFilter}
                        onChange={(e) => setResultFilter(e.target.value)}
                        placeholder={t('inspectorFilterPlaceholder')}
                        className="h-7 w-full rounded-md border border-border/30 bg-card pl-7 pr-2 text-[12px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
                      />
                    </div>

                    {zipBusyLabel ? (
                      <div className="flex shrink-0 items-center gap-1.5 rounded-md border border-border/25 bg-muted px-2 py-1 text-[11px] font-mono text-muted-foreground">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        <span>{zipBusyLabel}</span>
                      </div>
                    ) : null}

                    {selectedIds.length > 0 ? (
                      <div className="flex shrink-0 items-center justify-between gap-1 rounded-lg border border-primary bg-accent/65 px-2 py-1 text-[11.5px]">
                        <span className="truncate font-medium text-foreground">
                          {t('inspectorSelectedCount', { count: selectedIds.length })}
                        </span>
                        <div className="flex shrink-0 items-center gap-1">
                          <button
                            type="button"
                            disabled={Boolean(zipBusyLabel)}
                            title={t('inspectorDownloadSelectedZip')}
                            onClick={() => {
                              const targets = artifacts.filter((a) => selectedIds.includes(a.id));
                              const safe = sessionTitle.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 24) || 'omics';
                              void handleZipDownload(targets, `${safe}_selected.zip`);
                            }}
                            className="inline-flex h-6 items-center gap-1 rounded bg-primary px-2 text-[10.5px] font-medium text-primary-foreground hover:brightness-95 cursor-pointer"
                          >
                            <Archive className="h-3 w-3" />
                            <span>ZIP</span>
                          </button>
                          <button
                            type="button"
                            title={t('inspectorClearSelection')}
                            onClick={() => setSelectedIds([])}
                            className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground cursor-pointer"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex shrink-0 items-center justify-between px-0.5 text-[11px] text-muted-foreground">
                        <span>{t('inspectorDeliverablesHeading')}</span>
                        <span className="font-mono">{t('inspectorFileCount', { count: artifacts.length })}</span>
                      </div>
                    )}

                    <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pr-0.5">
                      {/* Deliverables */}
                      {deliverables.length === 0 ? (
                        <div className="py-6 text-center text-[11.5px] text-muted-foreground">
                          {t('inspectorNoDeliverables')}
                        </div>
                      ) : resultView === 'column' ? (
                        <div className="grid grid-cols-2 gap-1.5">
                          {deliverables.map((artifact) => {
                            const checked = selectedIds.includes(artifact.id);
                            const isActive = activeDockedTabId === `artifact:${artifact.id}`;
                            const label = runLabels.get(artifact.id);
                            const displayName = label?.name ?? artifact.filename;
                            return (
                              <div
                                key={artifact.id}
                                data-testid="artifact-row"
                                onClick={() => openArtifact(artifact)}
                                className={cn(
                                  'flex min-w-0 cursor-pointer flex-col gap-1 rounded-lg border p-2 transition-colors',
                                  isActive ? 'border-border bg-accent/55' : 'border-border/20 bg-card hover:bg-sidebar',
                                )}
                              >
                                <div className="flex items-center justify-between gap-1">
                                  <ArtifactKindIcon artifact={artifact} active={isActive} />
                                  <button
                                    type="button"
                                    role="checkbox"
                                    aria-checked={checked}
                                    aria-label={t('inspectorSelectFileAria', { name: displayName })}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      toggleSelect(artifact.id);
                                    }}
                                    className={cn(
                                      'flex h-3.5 w-3.5 items-center justify-center rounded-[3px] border cursor-pointer',
                                      checked
                                        ? 'border-border bg-primary text-primary-foreground'
                                        : 'border-border/35 bg-background',
                                    )}
                                  >
                                    {checked ? <Check className="h-2.5 w-2.5" strokeWidth={3} /> : null}
                                  </button>
                                </div>
                                <button
                                  type="button"
                                  data-testid="artifact-preview-button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    openArtifact(artifact);
                                  }}
                                  className="flex min-w-0 text-left text-[11.5px] text-foreground cursor-pointer"
                                  aria-label={t('previewArtifactAria', { title: displayName })}
                                  title={label?.title ?? artifact.filename}
                                >
                                  {renderArtifactName(artifact)}
                                </button>
                                <div className="flex items-center justify-between gap-1">
                                  <span className="font-mono text-[10px] text-muted-foreground">{artifact.size}</span>
                                  {activeSessionId && artifact.id.startsWith('artifact-') ? (
                                    <div className="flex items-center gap-0.5" onClick={(e) => e.stopPropagation()}>
                                      <button
                                        type="button"
                                        title={t('inspectorSaveToProject')}
                                        onClick={() =>
                                          void handleSaveItemToProject(artifact.id, artifact.filename, 'artifact')
                                        }
                                        className="rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground cursor-pointer"
                                      >
                                        <FolderUp className="h-3 w-3" />
                                      </button>
                                      <button
                                        type="button"
                                        title={t('inspectorDeleteArtifact')}
                                        onClick={() => handleDeleteArtifact(artifact)}
                                        className="rounded p-0.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive cursor-pointer"
                                      >
                                        <Trash2 className="h-3 w-3" />
                                      </button>
                                    </div>
                                  ) : null}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ) : hasNestedDirs ? (
                        renderTreeNodes(logicalDeliverableTree)
                      ) : (
                        <ul className="space-y-0.5">{deliverables.map((a) => renderArtifactRow(a))}</ul>
                      )}

                      {/* Intermediates */}
                      {intermediates.length > 0 ? (
                        <div className="border-t border-border/15 pt-1.5">
                          <button
                            type="button"
                            onClick={() => setIntermediatesExpanded((v) => !v)}
                            className="flex w-full items-center justify-between px-1 py-0.5 text-[11px] font-medium text-muted-foreground hover:text-foreground cursor-pointer"
                          >
                            <span className="flex items-center gap-1">
                              {intermediatesExpanded ? (
                                <ChevronDown className="h-3 w-3" />
                              ) : (
                                <ChevronRight className="h-3 w-3" />
                              )}
                              <span>{t('inspectorIntermediatesHeading')}</span>
                            </span>
                            <span className="font-mono">{intermediates.length}</span>
                          </button>
                          {intermediatesExpanded ? (
                            <ul className="mt-1 space-y-0.5">{intermediates.map((a) => renderArtifactRow(a))}</ul>
                          ) : null}
                        </div>
                      ) : null}

                      {/* Uploaded Input Files */}
                      {cloudFiles.length > 0 ? (
                        <div className="border-t border-border/15 pt-1.5">
                          <button
                            type="button"
                            onClick={() => setInputsExpanded((v) => !v)}
                            className="flex w-full items-center justify-between px-1 py-0.5 text-[11px] font-medium text-muted-foreground hover:text-foreground cursor-pointer"
                          >
                            <span className="flex items-center gap-1">
                              {inputsExpanded ? (
                                <ChevronDown className="h-3 w-3" />
                              ) : (
                                <ChevronRight className="h-3 w-3" />
                              )}
                              <span>{t('inspectorInputsHeading')}</span>
                            </span>
                            <span className="font-mono">{cloudFiles.length}</span>
                          </button>
                          {inputsExpanded ? (
                            <ul className="mt-1 space-y-0.5">
                              {cloudFiles.map((file) => (
                                <li
                                  key={file.id}
                                  className="group flex items-center gap-1 rounded-md px-1.5 py-1 hover:bg-sidebar"
                                >
                                  <button
                                    type="button"
                                    onClick={() => openInputFile(file)}
                                    className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-[11.5px] text-foreground cursor-pointer"
                                  >
                                    <FileText className="h-3.5 w-3.5 shrink-0 text-sky-600 dark:text-sky-400" />
                                    <span className="min-w-0 flex-1 truncate">{file.filename}</span>
                                    <span className="shrink-0 font-mono text-[10px] text-muted-foreground group-focus-within:hidden group-hover:hidden [@media(hover:none)]:hidden">
                                      {file.size}
                                    </span>
                                  </button>
                                  <button
                                    type="button"
                                    title={t('inspectorSaveToProject')}
                                    onClick={() => void handleSaveItemToProject(file.id, file.filename, 'file')}
                                    className="hidden shrink-0 rounded p-0.5 text-muted-foreground hover:bg-background hover:text-foreground group-focus-within:inline-flex group-hover:inline-flex [@media(hover:none)]:inline-flex cursor-pointer"
                                  >
                                    <FolderUp className="h-3 w-3" />
                                  </button>
                                </li>
                              ))}
                            </ul>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* 2.4 Project Shared Drive (Attach into current task) */}
            {activeSessionId && activeProjectId && hasLoadedActiveProject ? (
              <section className="flex shrink-0 flex-col border-b border-border/15">
                <div className="oa-section-underline flex items-center justify-between gap-1 px-2.5 py-2">
                  <button
                    type="button"
                    onClick={() => setDriveExpanded((v) => !v)}
                    className="flex min-w-0 items-center gap-1 text-[12.5px] font-medium text-foreground cursor-pointer"
                  >
                    {driveExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    )}
                    <HardDrive className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    <span className="truncate">{t('inspectorAttachFromProject')}</span>
                  </button>
                </div>
                {driveExpanded ? (
                  <div className="max-h-[240px] overflow-y-auto p-2.5">
                    <ProjectDrivePanel
                      key={driveRefreshKey}
                      projectId={activeProjectId}
                      activeSessionId={activeSessionId}
                      compact
                    />
                  </div>
                ) : null}
              </section>
            ) : null}

            {/* 2.5 Session Notes & Scientific Memories */}
            <InspectorNotesSection />

            {/* 3. Compute Section */}
            {layoutConfig.compute ? <InspectorComputeSection /> : null}
          </>
        )}
      </aside>
    </div>
  );
}
