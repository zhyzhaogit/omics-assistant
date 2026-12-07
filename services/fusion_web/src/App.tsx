import { useEffect, useRef, useState, type DragEvent } from "react";
import { UploadCloud } from "lucide-react";
import { AuthGate, AuthProvider, useAuth } from "./components/auth/AuthProvider";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import { ToastContainer } from "./components/ui/ToastContainer";
import { ActionDialog } from "./components/ui/ActionDialog";
import { AppShell } from "./components/layout/AppShell";
import { LeftNavigation } from "./components/sidebar/LeftNavigation";
import { WorkspaceHeader } from "./components/workspace/WorkspaceHeader";
import { ChatStream } from "./components/workspace/ChatStream";
import { InputConsole } from "./components/workspace/InputConsole";
import { PlanList } from "./components/plan/PlanList";
import { ArtifactTree } from "./components/artifacts/ArtifactTree";
import { ArtifactPreviewPane } from "./components/artifacts/ArtifactPreviewPane";
import { PlanApprovalCard } from "./components/approval/PlanApprovalCard";
import { useOmicsStore } from "./store/useOmicsStore";
import { useUiStore } from "./store/uiStore";
import { useI18n } from "./i18n";

function CenterPane() {
  const { t } = useI18n();
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const pushToast = useUiStore((state) => state.pushToast);
  const [isDraggingFiles, setIsDraggingFiles] = useState(false);
  const dragDepthRef = useRef(0);

  function hasFiles(event: DragEvent<HTMLElement>): boolean {
    return Array.from(event.dataTransfer?.types ?? []).includes("Files");
  }

  function handleDragEnter(event: DragEvent<HTMLElement>) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepthRef.current += 1;
    setIsDraggingFiles(true);
  }

  function handleDragOver(event: DragEvent<HTMLElement>) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }

  function handleDragLeave(event: DragEvent<HTMLElement>) {
    if (!hasFiles(event)) return;
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setIsDraggingFiles(false);
  }

  function handleDrop(event: DragEvent<HTMLElement>) {
    if (!hasFiles(event)) return;
    event.preventDefault();
    dragDepthRef.current = 0;
    setIsDraggingFiles(false);
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length === 0) return;
    void uploadCloudFiles(files).then(() => {
      pushToast(t("toastUploaded", { count: files.length }), "success");
    });
  }

  return (
    <ErrorBoundary>
      <section
        className="relative flex h-full min-w-0 flex-1 flex-col bg-[#F8F7F4]"
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <WorkspaceHeader />
        <PlanApprovalCard />
        <ChatStream />
        <InputConsole />
        {isDraggingFiles ? (
          <div
            data-testid="workspace-dropzone-overlay"
            className="pointer-events-none absolute inset-3 z-40 flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-emerald-600/70 bg-white/90 backdrop-blur-xs shadow-xl"
          >
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700 ring-1 ring-emerald-700/15">
              <UploadCloud className="h-6 w-6" />
            </div>
            <p className="mt-3 text-[15px] font-semibold text-slate-900">
              {t("dropFilesTitle")}
            </p>
            <p className="mt-1 text-[12px] text-slate-500">
              {t("dropFilesSubtitle")}
            </p>
          </div>
        ) : null}
      </section>
    </ErrorBoundary>
  );
}

function RightPane() {
  return (
    <ErrorBoundary>
      <aside
        data-testid="right-pane"
        className="flex h-full min-h-0 flex-col overflow-y-auto bg-white text-[14px] text-slate-600"
      >
        <PlanList />
        <ArtifactTree />
      </aside>
    </ErrorBoundary>
  );
}

function Dashboard() {
  const hydrateFromApi = useOmicsStore((state) => state.hydrateFromApi);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const leftSidebarCollapsed = useUiStore((state) => state.leftSidebarCollapsed);
  const setLeftSidebarCollapsed = useUiStore((state) => state.setLeftSidebarCollapsed);
  const rightSidebarCollapsed = useUiStore((state) => state.rightSidebarCollapsed);
  const { user } = useAuth();
  const prevPreviewOpenRef = useRef(false);
  const autoCollapsedByPreviewRef = useRef(false);

  useEffect(() => {
    if (user) void hydrateFromApi();
  }, [hydrateFromApi, user?.id]);

  // Auto-collapse left navigation when the 4th preview pane opens so chat & preview stay spacious.
  const isPreviewOpen = artifactPreview.kind !== 'empty';
  useEffect(() => {
    if (isPreviewOpen && !prevPreviewOpenRef.current) {
      if (!useUiStore.getState().leftSidebarCollapsed) {
        autoCollapsedByPreviewRef.current = true;
        setLeftSidebarCollapsed(true);
      }
    } else if (!isPreviewOpen && prevPreviewOpenRef.current) {
      if (autoCollapsedByPreviewRef.current) {
        autoCollapsedByPreviewRef.current = false;
        setLeftSidebarCollapsed(false);
      }
    }
    prevPreviewOpenRef.current = isPreviewOpen;
  }, [isPreviewOpen, setLeftSidebarCollapsed]);

  return (
    <>
      <AppShell
        left={<LeftNavigation />}
        center={<CenterPane />}
        right={<RightPane />}
        leftCollapsed={leftSidebarCollapsed}
        rightCollapsed={rightSidebarCollapsed}
        preview={artifactPreview.kind !== 'empty' ? <ArtifactPreviewPane /> : undefined}
      />
      <ActionDialog />
      <ToastContainer />
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AuthGate>
        <Dashboard />
      </AuthGate>
    </AuthProvider>
  );
}
