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
}

export function AppShell({ left, center, right, preview }: AppShellProps) {
  return (
    <main className="h-screen w-full flex bg-slate-50 text-[14px] text-slate-900">
      <PanelGroup
        orientation="horizontal"
        data-direction="horizontal"
        id="omics-assistant-panels"
        resizeTargetMinimumSize={{ fine: 6, coarse: 24 }}
        className="h-screen w-full"
      >
        <Panel
          id="left-pane"
          defaultSize="240px"
          minSize="200px"
          maxSize="360px"
          groupResizeBehavior="preserve-pixel-size"
        >
          {left}
        </Panel>
        <PanelResizeHandle className="resize-handle w-1 border-l border-slate-200 bg-transparent transition-colors hover:border-slate-400 active:border-slate-500" />
        <Panel id="center-pane" minSize="360px" className="min-w-0">
          {center}
        </Panel>
        <PanelResizeHandle className="resize-handle w-1 border-l border-slate-200 bg-transparent transition-colors hover:border-slate-400 active:border-slate-500" />
        <Panel
          id="right-pane"
          defaultSize="300px"
          minSize="280px"
          maxSize="420px"
          groupResizeBehavior="preserve-pixel-size"
        >
          {right}
        </Panel>
        {preview ? (
          <>
            <PanelResizeHandle className="resize-handle w-1 border-l border-slate-200 bg-transparent transition-colors hover:border-slate-400 active:border-slate-500" />
            <Panel
              id="preview-pane"
              defaultSize="420px"
              minSize="320px"
              maxSize="720px"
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
