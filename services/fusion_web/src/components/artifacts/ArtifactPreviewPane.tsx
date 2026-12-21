import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Check,
  Copy,
  Crosshair,
  Download as DownloadIcon,
  ExternalLink,
  Maximize2,
  MessageSquarePlus,
  Minimize2,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Button } from "../ui/button";
import { ArtifactPreviewPanel } from "./ArtifactTree";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { fusionClient } from "../../api/fusionClient";
import { parseArtifactSnapshotPath } from "../../store/reducers/artifactReducer";

interface ArtifactPreviewPaneProps {
  embedded?: boolean;
}

export function ArtifactPreviewPane({ embedded = false }: ArtifactPreviewPaneProps) {
  const { locale, t } = useI18n();
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const traces = useOmicsStore((state) => state.traces);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const clearArtifactPreview = useOmicsStore((state) => state.clearArtifactPreview);
  const previewArtifact = useOmicsStore((state) => state.previewArtifact);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);
  const setRightTab = useUiStore((state) => state.setRightTab);
  const setMobileWorkspaceOpen = useUiStore((state) => state.setMobileWorkspaceOpen);
  const pushToast = useUiStore((state) => state.pushToast);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setZoom(1);
    setCopied(false);
  }, [artifactPreview.name, artifactPreview.contentUrl, artifactPreview.artifactId]);

  useEffect(() => {
    if (!isFullscreen) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsFullscreen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isFullscreen]);

  const matchedArtifact = useMemo(
    () =>
      artifacts.find(
        (item) =>
          (artifactPreview.artifactId && item.id === artifactPreview.artifactId) ||
          (!artifactPreview.artifactId && artifactPreview.name && item.filename === artifactPreview.name),
      ) ?? null,
    [artifacts, artifactPreview.artifactId, artifactPreview.name],
  );

  const matchedCloudFile = useMemo(
    () =>
      matchedArtifact
        ? null
        : cloudFiles.find(
            (item) =>
              (artifactPreview.artifactId && item.id === artifactPreview.artifactId) ||
              (!artifactPreview.artifactId && artifactPreview.name && item.filename === artifactPreview.name),
          ) ?? null,
    [matchedArtifact, cloudFiles, artifactPreview.artifactId, artifactPreview.name],
  );

  const snapshot = useMemo(
    () => (matchedArtifact?.path ? parseArtifactSnapshotPath(matchedArtifact.path) : null),
    [matchedArtifact?.path],
  );

  const hasLinkedTrace = useMemo(() => {
    if (!matchedArtifact) return false;
    if (snapshot?.runId) {
      return traces.some((trace) => trace.runId === snapshot.runId || Boolean(trace.stepId));
    }
    return traces.some(
      (trace) =>
        Boolean(trace.stepId) ||
        (matchedArtifact.filename &&
          (trace.details?.includes(matchedArtifact.filename) ||
            trace.stdout?.includes(matchedArtifact.filename) ||
            trace.rawContent?.includes(matchedArtifact.filename))),
    );
  }, [matchedArtifact, snapshot?.runId, traces]);

  const currentSelectValue = matchedArtifact
    ? `artifact:${matchedArtifact.id}`
    : matchedCloudFile
      ? `file:${matchedCloudFile.id}`
      : "";

  const downloadHref = useMemo(() => {
    if (artifactPreview.downloadUrl) return artifactPreview.downloadUrl;
    if (activeSessionId) {
      if (matchedArtifact && matchedArtifact.id.startsWith("artifact-")) {
        return fusionClient.artifactContentUrl(activeSessionId, matchedArtifact.id);
      }
      if (matchedCloudFile) {
        return fusionClient.fileContentUrl(activeSessionId, matchedCloudFile.id);
      }
    }
    return artifactPreview.contentUrl;
  }, [activeSessionId, matchedArtifact, matchedCloudFile, artifactPreview.downloadUrl, artifactPreview.contentUrl]);

  const isImage = artifactPreview.kind === "image";
  const isPdf = artifactPreview.kind === "pdf";

  const copyPayload = useMemo(() => {
    if (artifactPreview.kind === "table" && Array.isArray(artifactPreview.columns)) {
      const header = artifactPreview.columns.join(",");
      const body = (artifactPreview.rows ?? []).map((row) => row.join(","));
      return [header, ...body].join("\n");
    }
    if (typeof artifactPreview.content === "string" && artifactPreview.content.length > 0) {
      return artifactPreview.content;
    }
    if (artifactPreview.kind === "notebook" && Array.isArray(artifactPreview.cells) && artifactPreview.cells.length > 0) {
      return artifactPreview.cells.map((cell) => cell.source).join("\n\n");
    }
    return (
      snapshot?.sourcePath
      ?? matchedArtifact?.path
      ?? matchedCloudFile?.path
      ?? artifactPreview.name
      ?? artifactPreview.contentUrl
      ?? ""
    );
  }, [artifactPreview, snapshot?.sourcePath, matchedArtifact?.path, matchedCloudFile?.path]);

  const copyTargetIsPath =
    artifactPreview.kind === "image"
    || artifactPreview.kind === "pdf"
    || artifactPreview.kind === "link"
    || (!artifactPreview.content && artifactPreview.kind !== "table" && artifactPreview.kind !== "notebook");

  async function handleCopyContent() {
    if (!copyPayload) return;
    try {
      await navigator.clipboard.writeText(copyPayload);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
      pushToast(
        copyTargetIsPath
          ? (locale === "zh" ? "已复制产物路径" : "Copied artifact path")
          : (locale === "zh" ? "已复制预览内容" : "Copied preview content"),
        "success",
      );
    } catch {
      pushToast(
        locale === "zh" ? "复制失败，请检查剪贴板权限" : "Copy failed — check clipboard permissions",
        "error",
      );
    }
  }

  function handleAskAboutArtifact() {
    const displayName =
      artifactPreview.name
      ?? matchedArtifact?.filename
      ?? matchedCloudFile?.filename
      ?? (locale === "zh" ? "当前产物" : "Artifact");
    const anchorPath =
      snapshot?.sourcePath
      ?? matchedArtifact?.path
      ?? matchedCloudFile?.path
      ?? displayName;
    const anchorId =
      matchedArtifact?.id
      ?? matchedCloudFile?.id
      ?? artifactPreview.artifactId
      ?? anchorPath;
    const anchorKind =
      artifactPreview.kind !== "empty"
        ? artifactPreview.kind
        : (matchedArtifact?.previewKind ?? matchedCloudFile?.previewKind);

    addArtifactAnchor({
      id: anchorId,
      name: displayName,
      path: anchorPath,
      kind: anchorKind,
    });
    setIsFullscreen(false);
    setMobileWorkspaceOpen(false);
    pushToast(
      locale === "zh"
        ? `已挂载「${displayName}」到追问输入框`
        : `Attached "${displayName}" to follow-up composer`,
      "success",
    );
  }

  function handleBackToList() {
    setIsFullscreen(false);
    clearArtifactPreview();
    setRightTab("files");
  }

  function handleSwitcherChange(value: string) {
    if (value.startsWith("artifact:")) {
      void previewArtifact(value.slice("artifact:".length));
    } else if (value.startsWith("file:")) {
      void previewCloudFile(value.slice("file:".length));
    }
  }

  function handleLocateStep() {
    const store = useOmicsStore.getState() as ReturnType<typeof useOmicsStore.getState> & {
      focusStepForArtifact?: (
        artifact: { id?: string; filename?: string; path?: string } | string,
      ) => string | null;
      setFocusedStepId?: (stepId: string | null) => void;
    };

    let locatedId: string | null = null;
    if (typeof store.focusStepForArtifact === "function") {
      locatedId = store.focusStepForArtifact({
        id: artifactPreview.artifactId ?? matchedArtifact?.id,
        filename: artifactPreview.name ?? matchedArtifact?.filename,
        path: matchedArtifact?.path,
      });
    } else {
      const targetFilename = artifactPreview.name ?? matchedArtifact?.filename ?? "";
      const targetRunId = snapshot?.runId;
      const byFilename = targetFilename
        ? [...store.traces]
            .reverse()
            .find(
              (trace) =>
                (trace.stepId || trace.id) &&
                (trace.details?.includes(targetFilename) ||
                  trace.stdout?.includes(targetFilename) ||
                  trace.rawContent?.includes(targetFilename) ||
                  (trace.metadata && JSON.stringify(trace.metadata).includes(targetFilename))),
            )
        : undefined;
      const byRun =
        !byFilename && targetRunId
          ? [...store.traces]
              .reverse()
              .find((trace) => trace.runId === targetRunId && (trace.stepId || trace.id))
          : undefined;
      const matchedTrace = byFilename ?? byRun;
      if (matchedTrace) {
        locatedId = matchedTrace.stepId ?? matchedTrace.id;
        if (typeof store.setFocusedStepId === "function") {
          store.setFocusedStepId(locatedId);
        } else {
          store.focusPlanStep(locatedId);
        }
      }
    }

    if (locatedId) {
      setMobileWorkspaceOpen(false);
    } else {
      pushToast(
        locale === "zh" ? "未找到关联的生成步骤轨迹" : "No linked generating step found in traces",
        "info",
      );
    }
  }

  return (
    <aside
      data-testid="artifact-preview-pane"
      role={isFullscreen ? "dialog" : undefined}
      aria-modal={isFullscreen ? true : undefined}
      aria-label={isFullscreen ? (artifactPreview.name ?? t("artifactPreviewAlt")) : undefined}
      className={
        isFullscreen
          ? "fixed inset-0 z-50 flex flex-col bg-white text-slate-900 shadow-2xl p-6"
          : `flex h-full min-h-0 flex-col bg-white text-slate-900 ${embedded ? "" : "border-l border-[#E6E4DD]"}`
      }
    >
      {/* Top Preview Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2">
        <div className="flex min-w-0 flex-1 items-center gap-1.5">
          <button
            type="button"
            data-testid="preview-back-button"
            onClick={handleBackToList}
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 text-[12px] font-medium text-slate-700 transition hover:bg-stone-100 hover:text-slate-950"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>{locale === "zh" ? "返回列表" : "Back"}</span>
          </button>

          {artifacts.length + cloudFiles.length > 0 ? (
            <select
              data-testid="preview-file-switcher"
              aria-label={locale === "zh" ? "快速切换会话文件与产物" : "Quick switch session file or artifact"}
              value={currentSelectValue}
              onChange={(event) => handleSwitcherChange(event.target.value)}
              className="h-7 min-w-0 max-w-[240px] flex-1 truncate rounded-md border border-[#E6E4DD] bg-white px-2 font-mono text-[11.5px] text-slate-700 focus:border-emerald-600/60 focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
            >
              {!currentSelectValue && artifactPreview.name ? (
                <option value="">{artifactPreview.name}</option>
              ) : null}
              {artifacts.length > 0 ? (
                <optgroup label={locale === "zh" ? "输出产物" : "Artifacts"}>
                  {artifacts.map((item) => (
                    <option key={item.id} value={`artifact:${item.id}`}>
                      {item.filename}
                    </option>
                  ))}
                </optgroup>
              ) : null}
              {cloudFiles.length > 0 ? (
                <optgroup label={locale === "zh" ? "输入数据" : "Inputs"}>
                  {cloudFiles.map((file) => (
                    <option key={file.id} value={`file:${file.id}`}>
                      {file.filename}
                    </option>
                  ))}
                </optgroup>
              ) : null}
            </select>
          ) : artifactPreview.name ? (
            <span className="truncate font-mono text-[12px] font-medium text-slate-700">
              {artifactPreview.name}
            </span>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            data-testid="ask-about-artifact-button"
            onClick={handleAskAboutArtifact}
            title={
              locale === "zh"
                ? "将该产物作为锚点挂载到输入框并发起追问"
                : "Attach this artifact to the composer and ask a follow-up question"
            }
            className="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-600/30 bg-emerald-50/75 px-2 text-[11.5px] font-medium text-emerald-800 transition hover:border-emerald-600/60 hover:bg-emerald-100/80 hover:text-emerald-950"
          >
            <MessageSquarePlus className="h-3.5 w-3.5 shrink-0" />
            <span>{locale === "zh" ? "针对此产物追问" : "Ask about this"}</span>
          </button>

          {matchedArtifact && (hasLinkedTrace || snapshot?.runId) ? (
            <button
              type="button"
              data-testid="locate-generating-step-button"
              onClick={handleLocateStep}
              title={locale === "zh" ? "定位生成该产物的执行步骤" : "Locate generating step in trace timeline"}
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 text-[11.5px] font-medium text-slate-700 transition hover:border-emerald-500/50 hover:bg-emerald-50/60 hover:text-emerald-800"
            >
              <Crosshair className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">
                {locale === "zh" ? "定位生成步骤" : "Locate step"}
              </span>
            </button>
          ) : null}

          {copyPayload ? (
            <button
              type="button"
              data-testid="preview-copy-button"
              onClick={() => void handleCopyContent()}
              aria-label={
                copyTargetIsPath
                  ? (locale === "zh" ? "复制产物路径" : "Copy artifact path")
                  : (locale === "zh" ? "复制内容" : "Copy content")
              }
              title={
                copyTargetIsPath
                  ? (locale === "zh" ? "复制产物路径" : "Copy artifact path")
                  : (locale === "zh" ? "复制内容" : "Copy content")
              }
              className="inline-flex h-7 items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 text-[11.5px] font-medium text-slate-600 transition hover:bg-stone-100 hover:text-slate-900"
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <Copy className="h-3.5 w-3.5" />
              )}
              <span className="hidden md:inline">
                {copied
                  ? (locale === "zh" ? "已复制" : "Copied")
                  : (locale === "zh" ? "复制" : "Copy")}
              </span>
            </button>
          ) : null}

          {isImage ? (
            <div className="flex items-center gap-0.5 rounded-md border border-[#E6E4DD] bg-white px-1 py-0.5">
              <button
                type="button"
                aria-label={t("zoomOut")}
                title={t("zoomOut")}
                onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
                className="rounded p-0.5 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="min-w-[34px] text-center font-mono text-[11px] text-slate-600">
                {Math.round(zoom * 100)}%
              </span>
              <button
                type="button"
                aria-label={t("zoomIn")}
                title={t("zoomIn")}
                onClick={() => setZoom((z) => Math.min(3, Number((z + 0.25).toFixed(2))))}
                className="rounded p-0.5 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              {zoom !== 1 ? (
                <button
                  type="button"
                  aria-label={t("zoomReset")}
                  title={t("zoomReset")}
                  onClick={() => setZoom(1)}
                  className="rounded p-0.5 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
                >
                  <RotateCcw className="h-3 w-3" />
                </button>
              ) : null}
            </div>
          ) : null}

          {downloadHref ? (
            <a
              data-testid="preview-download-link"
              href={downloadHref}
              download
              aria-label={t("downloadArtifactAria", { title: artifactPreview.name ?? t("preview") })}
              title={t("download")}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-[#E6E4DD] bg-white text-slate-500 transition hover:bg-stone-100 hover:text-slate-800"
            >
              <DownloadIcon className="h-3.5 w-3.5" />
            </a>
          ) : null}

          {(isImage && artifactPreview.contentUrl) || (isPdf && (artifactPreview.inlineUrl ?? artifactPreview.contentUrl)) ? (
            <a
              href={isPdf ? (artifactPreview.inlineUrl ?? artifactPreview.contentUrl) : artifactPreview.contentUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t("openInNewTab")}
              title={t("openInNewTab")}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-[#E6E4DD] bg-white text-slate-500 transition hover:bg-stone-100 hover:text-slate-800"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          ) : null}

          <Button
            type="button"
            aria-label={isFullscreen ? t("exitFullscreen") : t("fullscreen")}
            title={isFullscreen ? t("exitFullscreen") : t("fullscreen")}
            className="h-7 w-7 !p-0 text-slate-500 hover:text-slate-800"
            onClick={() => setIsFullscreen((v) => !v)}
          >
            {isFullscreen ? (
              <Minimize2 className="h-3.5 w-3.5" />
            ) : (
              <Maximize2 className="h-3.5 w-3.5" />
            )}
          </Button>
          <Button
            type="button"
            aria-label={t("closePreviewAria")}
            title={t("closePreviewAria")}
            className="h-7 w-7 !p-0 text-slate-500 hover:text-slate-800"
            onClick={() => {
              setIsFullscreen(false);
              clearArtifactPreview();
            }}
          >
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {/* Preview Body */}
      <div className="min-h-0 flex-1 overflow-auto p-4">
        <div
          className="h-full origin-top-left transition-transform duration-150"
          style={isImage && zoom !== 1 ? { transform: `scale(${zoom})`, width: `${100 / zoom}%` } : undefined}
        >
          <ArtifactPreviewPanel preview={artifactPreview} expanded />
        </div>
      </div>

      {/* Provenance Footer */}
      {matchedArtifact?.sha256 || snapshot?.runId || artifactPreview.truncated ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#E6E4DD] bg-[#FAF9F6] px-3.5 py-1.5 font-mono text-[10.5px] text-slate-500">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            {matchedArtifact?.sha256 ? (
              <span title={`SHA-256: ${matchedArtifact.sha256}`}>
                sha256:{matchedArtifact.sha256.slice(0, 8)}
              </span>
            ) : null}
            {snapshot?.runId ? (
              <span title={snapshot.runId}>
                run:{snapshot.runId.slice(0, 12)}
              </span>
            ) : null}
          </div>
          {artifactPreview.truncated ? (
            <span className="text-amber-700">{t("previewTruncated")}</span>
          ) : null}
        </div>
      ) : null}
    </aside>
  );
}
