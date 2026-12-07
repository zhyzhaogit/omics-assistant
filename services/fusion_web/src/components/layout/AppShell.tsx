import { useEffect, useState, type ReactNode } from "react";
import {
  Group as PanelGroup,
  Panel,
  Separator as PanelResizeHandle,
} from "react-resizable-panels";
import { X } from "lucide-react";

export type ViewportMode = "desktop" | "tablet" | "mobile";

export function getViewportMode(width: number): ViewportMode {
  if (width >= 1280) return "desktop";
  if (width >= 768) return "tablet";
  return "mobile";
}

function useViewportMode(override?: ViewportMode): ViewportMode {
  const [mode, setMode] = useState<ViewportMode>(() => {
    if (override) return override;
    if (typeof window === "undefined" || window.innerWidth === 0) return "desktop";
    return getViewportMode(window.innerWidth);
  });

  useEffect(() => {
    if (override) {
      setMode(override);
      return;
    }
    if (typeof window === "undefined") return;
    const sync = () => {
      if (window.innerWidth > 0) {
        setMode(getViewportMode(window.innerWidth));
      }
    };
    sync();
    window.addEventListener("resize", sync);
    return () => window.removeEventListener("resize", sync);
  }, [override]);

  return override ?? mode;
}

export interface AppShellProps {
  left: ReactNode;
  center: ReactNode;
  right: ReactNode;
  leftCollapsed?: boolean;
  rightCollapsed?: boolean;
  previewActive?: boolean;
  focusMode?: boolean;
  mobileNavOpen?: boolean;
  onCloseMobileNav?: () => void;
  mobileWorkspaceOpen?: boolean;
  onCloseMobileWorkspace?: () => void;
  viewportMode?: ViewportMode;
}

export function AppShell({
  left,
  center,
  right,
  leftCollapsed = false,
  rightCollapsed = false,
  previewActive = false,
  focusMode = false,
  mobileNavOpen = false,
  onCloseMobileNav,
  mobileWorkspaceOpen = false,
  onCloseMobileWorkspace,
  viewportMode,
}: AppShellProps) {
  const mode = useViewportMode(viewportMode);

  useEffect(() => {
    if (!mobileNavOpen && !mobileWorkspaceOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (mobileWorkspaceOpen) onCloseMobileWorkspace?.();
        else if (mobileNavOpen) onCloseMobileNav?.();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileNavOpen, mobileWorkspaceOpen, onCloseMobileNav, onCloseMobileWorkspace]);

  // Focus / Zen Reading Mode: hide both sidebars and center the conversation column
  if (focusMode) {
    return (
      <main
        data-testid="app-shell"
        data-layout-mode="focus"
        data-viewport-mode={mode}
        className="h-screen w-full flex justify-center overflow-hidden bg-[#F8F7F4] text-[14px] text-slate-900"
      >
        <div
          id="center-pane"
          data-testid="center-pane"
          className="flex h-full w-full max-w-3xl min-w-0 flex-1 flex-col"
        >
          {center}
        </div>
      </main>
    );
  }

  // Mobile (<768px): Single-column conversation + slide-over nav drawer + bottom workspace sheet
  if (mode === "mobile") {
    return (
      <main
        data-testid="app-shell"
        data-layout-mode="mobile"
        data-viewport-mode="mobile"
        className="relative h-screen w-full flex overflow-hidden bg-[#F8F7F4] text-[14px] text-slate-900"
      >
        <div id="center-pane" data-testid="center-pane" className="flex h-full w-full min-w-0 flex-1 flex-col">
          {center}
        </div>

        {mobileNavOpen ? (
          <div
            data-testid="mobile-nav-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Navigation drawer"
            className="fixed inset-0 z-40 flex"
          >
            <div
              data-testid="mobile-nav-backdrop"
              className="fixed inset-0 bg-slate-900/35 backdrop-blur-xs"
              onClick={onCloseMobileNav}
            />
            <div className="relative z-10 flex h-full w-[280px] max-w-[85vw] flex-col bg-[#F4F3EE] shadow-xl">
              <button
                type="button"
                aria-label="Close navigation"
                onClick={onCloseMobileNav}
                className="absolute right-2.5 top-2.5 z-20 inline-flex h-7 w-7 items-center justify-center rounded-lg bg-white/80 text-slate-500 hover:bg-white hover:text-slate-900"
              >
                <X className="h-4 w-4" />
              </button>
              <div id="left-pane" className="flex h-full min-h-0 flex-1 flex-col">
                {left}
              </div>
            </div>
          </div>
        ) : null}

        {mobileWorkspaceOpen ? (
          <div
            data-testid="mobile-workspace-sheet"
            role="dialog"
            aria-modal="true"
            aria-label="Workspace sheet"
            className="fixed inset-0 z-40 flex flex-col justify-end"
          >
            <div
              data-testid="mobile-workspace-backdrop"
              className="fixed inset-0 bg-slate-900/35 backdrop-blur-xs"
              onClick={onCloseMobileWorkspace}
            />
            <div className="relative z-10 flex h-[88vh] w-full flex-col overflow-hidden rounded-t-2xl border-t border-[#E6E4DD] bg-white shadow-2xl">
              <div className="flex shrink-0 items-center justify-between border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-1.5">
                <span className="mx-auto h-1 w-10 rounded-full bg-slate-300" />
                <button
                  type="button"
                  aria-label="Close workspace sheet"
                  onClick={onCloseMobileWorkspace}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-slate-500 hover:bg-stone-100 hover:text-slate-900"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div id="right-pane" className="flex min-h-0 flex-1 flex-col overflow-hidden">
                {right}
              </div>
            </div>
          </div>
        ) : null}
      </main>
    );
  }

  // Tablet (768px-1279px): Slide-over drawer for Left Nav + 2-col Center & Right Workspace
  if (mode === "tablet") {
    const layoutMode = previewActive ? "golden-split" : "tablet-two-col";
    return (
      <main
        data-testid="app-shell"
        data-layout-mode={layoutMode}
        data-viewport-mode="tablet"
        className="relative h-screen w-full flex overflow-hidden bg-[#F8F7F4] text-[14px] text-slate-900"
      >
        <PanelGroup
          key={previewActive ? "tablet-golden" : "tablet-standard"}
          orientation="horizontal"
          data-direction="horizontal"
          id="omics-assistant-panels"
          resizeTargetMinimumSize={{ fine: 6, coarse: 24 }}
          className="h-screen w-full min-w-0"
        >
          <Panel
            id="center-pane"
            defaultSize={previewActive && !rightCollapsed ? "46%" : undefined}
            minSize={previewActive && !rightCollapsed ? "35%" : "320px"}
            className="min-w-0"
          >
            {center}
          </Panel>
          {!rightCollapsed ? (
            <>
              <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
              <Panel
                id="right-pane"
                defaultSize={previewActive ? "54%" : "300px"}
                minSize={previewActive ? "40%" : "260px"}
                maxSize={previewActive ? "65%" : "420px"}
                groupResizeBehavior={previewActive ? undefined : "preserve-pixel-size"}
                className="min-w-0"
              >
                {right}
              </Panel>
            </>
          ) : null}
        </PanelGroup>

        {mobileNavOpen ? (
          <div
            data-testid="mobile-nav-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Navigation drawer"
            className="fixed inset-0 z-40 flex"
          >
            <div
              data-testid="mobile-nav-backdrop"
              className="fixed inset-0 bg-slate-900/30 backdrop-blur-xs"
              onClick={onCloseMobileNav}
            />
            <div className="relative z-10 flex h-full w-[260px] flex-col border-r border-[#E6E4DD] bg-[#F4F3EE] shadow-xl">
              <button
                type="button"
                aria-label="Close navigation"
                onClick={onCloseMobileNav}
                className="absolute right-2.5 top-2.5 z-20 inline-flex h-7 w-7 items-center justify-center rounded-lg bg-white/80 text-slate-500 hover:bg-white hover:text-slate-900"
              >
                <X className="h-4 w-4" />
              </button>
              <div id="left-pane" className="flex h-full min-h-0 flex-1 flex-col">
                {left}
              </div>
            </div>
          </div>
        ) : null}
      </main>
    );
  }

  // Desktop (>=1280px): Strictly at most 3 columns; Golden 2-col split when previewActive
  const layoutMode = previewActive ? "golden-split" : "three-col";
  return (
    <main
      data-testid="app-shell"
      data-layout-mode={layoutMode}
      data-viewport-mode="desktop"
      className="h-screen w-full flex overflow-hidden bg-[#F8F7F4] text-[14px] text-slate-900"
    >
      <PanelGroup
        key={previewActive ? "desktop-golden" : "desktop-standard"}
        orientation="horizontal"
        data-direction="horizontal"
        id="omics-assistant-panels"
        resizeTargetMinimumSize={{ fine: 6, coarse: 24 }}
        className="h-screen w-full min-w-0"
      >
        {!leftCollapsed ? (
          <>
            <Panel
              id="left-pane"
              defaultSize="240px"
              minSize="204px"
              maxSize="320px"
              groupResizeBehavior="preserve-pixel-size"
            >
              {left}
            </Panel>
            <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
          </>
        ) : null}
        <Panel
          id="center-pane"
          defaultSize={previewActive && !rightCollapsed ? (leftCollapsed ? "47%" : "36%") : undefined}
          minSize={previewActive && !rightCollapsed ? "32%" : "380px"}
          className="min-w-0"
        >
          {center}
        </Panel>
        {!rightCollapsed ? (
          <>
            <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
            <Panel
              id="right-pane"
              defaultSize={previewActive ? (leftCollapsed ? "53%" : "46%") : "340px"}
              minSize={previewActive ? "38%" : "280px"}
              maxSize={previewActive ? "65%" : "460px"}
              groupResizeBehavior={previewActive ? undefined : "preserve-pixel-size"}
              className="min-w-0"
            >
              {right}
            </Panel>
          </>
        ) : null}
      </PanelGroup>
    </main>
  );
}
