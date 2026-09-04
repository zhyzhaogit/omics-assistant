import { X } from "lucide-react";
import { Button } from "../ui/button";
import { ArtifactPreviewPanel } from "./ArtifactTree";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";

export function ArtifactPreviewPane() {
  const { t } = useI18n();
  const artifactPreview = useBiomniStore((state) => state.artifactPreview);
  const clearArtifactPreview = useBiomniStore((state) => state.clearArtifactPreview);

  return (
    <aside className="flex h-full min-h-0 flex-col border-l border-slate-200 bg-white text-slate-900">
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-[16px] font-semibold text-slate-900">
            {t("preview")}
          </h2>
          {artifactPreview.name ? (
            <p className="truncate font-mono text-[12px] text-slate-500">
              {artifactPreview.name}
            </p>
          ) : null}
        </div>
        <Button
          type="button"
          aria-label={t("closePreviewAria")}
          className="h-7 w-7 px-0"
          onClick={clearArtifactPreview}
        >
          <X className="h-3.5 w-3.5" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-hidden p-4">
        <ArtifactPreviewPanel preview={artifactPreview} expanded />
      </div>
    </aside>
  );
}
