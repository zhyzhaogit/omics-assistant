import {
  Group as PanelGroup,
  Panel,
  Separator as PanelResizeHandle,
} from "react-resizable-panels";
import type { ReactNode } from "react";

interface AppShellProps {
  left: ReactNode;
  center: ReactNode;
  right: ReactNode;
  preview?: ReactNode;
  leftCollapsed?: boolean;
  rightCollapsed?: boolean;
}

export function AppShell({
  left,
  center,
  right,
  preview,
  leftCollapsed = false,
  rightCollapsed = false,
}: AppShellProps) {
  return (
    <main className="h-screen w-full flex bg-[#F8F7F4] text-[14px] text-slate-900">
      <PanelGroup
        orientation="horizontal"
        data-direction="horizontal"
        id="omics-assistant-panels"
        resizeTargetMinimumSize={{ fine: 6, coarse: 24 }}
        className="h-screen w-full"
      >
        {!leftCollapsed ? (
          <>
            <Panel
              id="left-pane"
              defaultSize="248px"
              minSize="204px"
              maxSize="340px"
              groupResizeBehavior="preserve-pixel-size"
            >
              {left}
            </Panel>
            <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
          </>
        ) : null}
        <Panel id="center-pane" minSize="360px" className="min-w-0">
          {center}
        </Panel>
        {!rightCollapsed ? (
          <>
            <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
            <Panel
              id="right-pane"
              defaultSize="304px"
              minSize="280px"
              maxSize="420px"
              groupResizeBehavior="preserve-pixel-size"
            >
              {right}
            </Panel>
          </>
        ) : null}
        {preview ? (
          <>
            <PanelResizeHandle className="resize-handle w-1 border-l border-[#E6E4DD] bg-transparent transition-colors hover:border-emerald-500/60 active:border-emerald-600" />
            <Panel
              id="preview-pane"
              defaultSize="460px"
              minSize="340px"
              maxSize="800px"
              groupResizeBehavior="preserve-pixel-size"
              className="min-w-0"
            >
              {preview}
            </Panel>
          </>
        ) : null}
      </PanelGroup>
    </main>
  );
}
