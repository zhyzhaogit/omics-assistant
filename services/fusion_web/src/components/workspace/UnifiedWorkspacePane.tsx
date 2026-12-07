import { Files, ListChecks } from "lucide-react";
import { ArtifactTree } from "../artifacts/ArtifactTree";
import { ArtifactPreviewPane } from "../artifacts/ArtifactPreviewPane";
import { PlanList } from "../plan/PlanList";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";

export function UnifiedWorkspacePane() {
  const { locale } = useI18n();
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const cloudFilesCount = useOmicsStore((state) => state.cloudFiles.length);
  const artifactsCount = useOmicsStore((state) => state.artifacts.length);
  const planStepsCount = useOmicsStore((state) => state.planSteps.length);
  const rightTab = useUiStore((state) => state.rightTab);
  const setRightTab = useUiStore((state) => state.setRightTab);

  const isPreviewActive = artifactPreview.kind !== "empty";
  const totalFilesCount = cloudFilesCount + artifactsCount;

  if (isPreviewActive) {
    return (
      <div
        data-testid="unified-workspace-pane"
        data-mode="preview"
        className="flex h-full min-h-0 flex-col bg-white text-[14px] text-slate-600"
      >
        <ArtifactPreviewPane embedded />
      </div>
    );
  }

  return (
    <aside
      data-testid="right-pane"
      data-mode="list"
      className="flex h-full min-h-0 flex-col bg-white text-[14px] text-slate-600"
    >
      {/* Strictly 2 Segmented Tabs: Files & Artifacts (default) | Plan & Runs */}
      <div className="shrink-0 border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2">
        <div
          role="tablist"
          aria-label={locale === "zh" ? "右侧工作区切换" : "Workspace panel tabs"}
          className="grid grid-cols-2 gap-1 rounded-lg border border-[#E6E4DD] bg-[#F4F3EE] p-0.5"
        >
          <button
            type="button"
            role="tab"
            data-testid="right-tab-files"
            aria-selected={rightTab === "files"}
            onClick={() => setRightTab("files")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12px] font-medium transition ${
              rightTab === "files"
                ? "bg-white text-slate-900 shadow-2xs"
                : "text-slate-500 hover:text-slate-800"
            }`}
          >
            <Files className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {locale === "zh" ? "文件与产物" : "Files & Artifacts"}
            </span>
            {totalFilesCount > 0 ? (
              <span className="rounded-full bg-[#EFECE5] px-1.5 font-mono text-[10px] text-slate-600">
                {totalFilesCount}
              </span>
            ) : null}
          </button>
          <button
            type="button"
            role="tab"
            data-testid="right-tab-plan"
            aria-selected={rightTab === "plan"}
            onClick={() => setRightTab("plan")}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[12px] font-medium transition ${
              rightTab === "plan"
                ? "bg-white text-slate-900 shadow-2xs"
                : "text-slate-500 hover:text-slate-800"
            }`}
          >
            <ListChecks className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {locale === "zh" ? "计划与运行" : "Plan & Runs"}
            </span>
            {planStepsCount > 0 ? (
              <span className="rounded-full bg-[#EFECE5] px-1.5 font-mono text-[10px] text-slate-600">
                {planStepsCount}
              </span>
            ) : null}
          </button>
        </div>
      </div>

      <div
        data-testid="unified-workspace-pane"
        className="flex min-h-0 flex-1 flex-col overflow-hidden"
      >
        {rightTab === "files" ? (
          <ArtifactTree />
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <PlanList />
          </div>
        )}
      </div>
    </aside>
  );
}
