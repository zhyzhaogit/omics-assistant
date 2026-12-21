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
import { UnifiedWorkspacePane } from "./components/workspace/UnifiedWorkspacePane";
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
    void uploadCloudFiles(files).then((ok) => {
      if (ok) {
        pushToast(t("toastUploaded", { count: files.length }), "success");
      } else {
        pushToast(t("toastUploadFailed"), "error");
      }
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

function Dashboard() {
  const hydrateFromApi = useOmicsStore((state) => state.hydrateFromApi);
  const artifactPreview = useOmicsStore((state) => state.artifactPreview);
  const leftSidebarCollapsed = useUiStore((state) => state.leftSidebarCollapsed);
  const setLeftSidebarCollapsed = useUiStore((state) => state.setLeftSidebarCollapsed);
  const rightSidebarCollapsed = useUiStore((state) => state.rightSidebarCollapsed);
  const setRightSidebarCollapsed = useUiStore((state) => state.setRightSidebarCollapsed);
  const isFocusMode = useUiStore((state) => state.isFocusMode);
  const isScientificReportOpen = useUiStore((state) => state.isScientificReportOpen);
  const setFocusMode = useUiStore((state) => state.setFocusMode);
  const toggleFocusMode = useUiStore((state) => state.toggleFocusMode);
  const isMobileNavOpen = useUiStore((state) => state.isMobileNavOpen);
  const setMobileNavOpen = useUiStore((state) => state.setMobileNavOpen);
  const isMobileWorkspaceOpen = useUiStore((state) => state.isMobileWorkspaceOpen);
  const setMobileWorkspaceOpen = useUiStore((state) => state.setMobileWorkspaceOpen);
  const { user } = useAuth();
  const prevPreviewOpenRef = useRef(false);
  const autoCollapsedByPreviewRef = useRef(false);

  useEffect(() => {
    if (user) void hydrateFromApi();
  }, [hydrateFromApi, user?.id]);

  // Global Cmd/Ctrl+. shortcut toggles Focus / Zen Reading Mode.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key === ".") {
        event.preventDefault();
        toggleFocusMode();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [toggleFocusMode]);

  // Auto-collapse left navigation and expand unified right workspace in-place for Golden 2-col split.
  const isPreviewOpen = artifactPreview.kind !== "empty" || isScientificReportOpen;
  useEffect(() => {
    if (isPreviewOpen && !prevPreviewOpenRef.current) {
      const ui = useUiStore.getState();
      if (ui.isFocusMode) {
        setFocusMode(false);
      }
      if (ui.rightSidebarCollapsed) {
        setRightSidebarCollapsed(false);
      }
      if (!ui.leftSidebarCollapsed) {
        autoCollapsedByPreviewRef.current = true;
        setLeftSidebarCollapsed(true);
      }
      if (typeof window !== "undefined" && window.innerWidth > 0 && window.innerWidth < 768) {
        setMobileWorkspaceOpen(true);
      }
    } else if (!isPreviewOpen && prevPreviewOpenRef.current) {
      if (autoCollapsedByPreviewRef.current) {
        autoCollapsedByPreviewRef.current = false;
        setLeftSidebarCollapsed(false);
      }
    }
    prevPreviewOpenRef.current = isPreviewOpen;
  }, [
    isPreviewOpen,
    setFocusMode,
    setLeftSidebarCollapsed,
    setMobileWorkspaceOpen,
    setRightSidebarCollapsed,
  ]);

  return (
    <>
      <AppShell
        left={<LeftNavigation />}
        center={<CenterPane />}
        right={
          <ErrorBoundary>
            <UnifiedWorkspacePane />
          </ErrorBoundary>
        }
        leftCollapsed={leftSidebarCollapsed}
        rightCollapsed={rightSidebarCollapsed}
        previewActive={isPreviewOpen}
        focusMode={isFocusMode}
        mobileNavOpen={isMobileNavOpen}
        onCloseMobileNav={() => setMobileNavOpen(false)}
        mobileWorkspaceOpen={isMobileWorkspaceOpen}
        onCloseMobileWorkspace={() => setMobileWorkspaceOpen(false)}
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
