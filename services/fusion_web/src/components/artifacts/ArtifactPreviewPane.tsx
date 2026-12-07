import { useEffect, useState } from "react";
import { ExternalLink, Maximize2, Minimize2, RotateCcw, X, ZoomIn, ZoomOut } from "lucide-react";
import { Button } from "../ui/button";
import { ArtifactPreviewPanel } from "./ArtifactTree";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useI18n } from "../../i18n";

export function ArtifactPreviewPane() {
  const { t } = useI18n();
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const clearArtifactPreview = useOmicsStore((state) => state.clearArtifactPreview);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [zoom, setZoom] = useState(1);

  useEffect(() => {
    setZoom(1);
  }, [artifactPreview.name, artifactPreview.contentUrl]);

  const isImage = artifactPreview.kind === "image";

  return (
    <aside
      data-testid="artifact-preview-pane"
      className={
        isFullscreen
          ? "fixed inset-0 z-50 flex flex-col bg-white text-slate-900 shadow-2xl p-6"
          : "flex h-full min-h-0 flex-col border-l border-[#E6E4DD] bg-white text-slate-900"
      }
    >
      <div className="flex items-center justify-between gap-2 border-b border-[#E6E4DD] bg-[#FAF9F6] px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-tight text-slate-900">
            {t("preview")}
          </h2>
          {artifactPreview.name ? (
            <p className="truncate font-mono text-[11.5px] text-slate-500">
              {artifactPreview.name}
            </p>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {isImage ? (
            <div className="mr-1 flex items-center gap-0.5 rounded-lg border border-[#E6E4DD] bg-white px-1 py-0.5">
              <button
                type="button"
                aria-label={t("zoomOut")}
                title={t("zoomOut")}
                onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
                className="rounded p-1 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="min-w-[38px] text-center font-mono text-[11px] text-slate-600">
                {Math.round(zoom * 100)}%
              </span>
              <button
                type="button"
                aria-label={t("zoomIn")}
                title={t("zoomIn")}
                onClick={() => setZoom((z) => Math.min(3, Number((z + 0.25).toFixed(2))))}
                className="rounded p-1 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              {zoom !== 1 ? (
                <button
                  type="button"
                  aria-label={t("zoomReset")}
                  title={t("zoomReset")}
                  onClick={() => setZoom(1)}
                  className="rounded p-1 text-slate-500 hover:bg-stone-100 hover:text-slate-900"
                >
                  <RotateCcw className="h-3 w-3" />
                </button>
              ) : null}
            </div>
          ) : null}
          {isImage && artifactPreview.contentUrl ? (
            <a
              href={artifactPreview.contentUrl}
              target="_blank"
              rel="noreferrer"
              aria-label={t("openInNewTab")}
              title={t("openInNewTab")}
              className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-500 transition hover:bg-slate-100 hover:text-slate-800"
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
      <div className="min-h-0 flex-1 overflow-auto p-4">
        <div
          className="h-full origin-top-left transition-transform duration-150"
          style={isImage && zoom !== 1 ? { transform: `scale(${zoom})`, width: `${100 / zoom}%` } : undefined}
        >
          <ArtifactPreviewPanel preview={artifactPreview} expanded />
        </div>
      </div>
    </aside>
  );
}
