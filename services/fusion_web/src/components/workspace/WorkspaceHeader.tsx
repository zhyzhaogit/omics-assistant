import {
  Activity,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  X,
} from "lucide-react";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";
import { summarizeTaskTitle } from "../../utils/taskTitler";

interface SidebarTask {
  id: string;
  title?: string | null;
}

export function deriveWorkspaceTitle(
  messages: { role: string; content: string }[],
  sessions: SidebarTask[],
  activeSessionId: string,
  fallbackTitle: string,
): string {
  const activeSession = sessions.find(
    (session) => session.id === activeSessionId,
  );
  const sessionTitle = activeSession?.title?.trim();
  if (sessionTitle) return summarizeTaskTitle(sessionTitle, fallbackTitle);
  const firstUserMessage = messages
    .find((message) => message.role === "user")
    ?.content.trim();
  if (!firstUserMessage) return fallbackTitle;
  return summarizeTaskTitle(firstUserMessage, fallbackTitle);
}

export function WorkspaceHeader() {
  const { t } = useI18n();
  const errorMessage = useOmicsStore((state) => state.errorMessage);
  const clearErrorMessage = useOmicsStore((state) => state.clearErrorMessage);
  const messages = useOmicsStore((state) => state.messages);
  const sessions = useOmicsStore((state) => state.sessions);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const leftSidebarCollapsed = useUiStore((state) => state.leftSidebarCollapsed);
  const toggleLeftSidebar = useUiStore((state) => state.toggleLeftSidebar);
  const rightSidebarCollapsed = useUiStore((state) => state.rightSidebarCollapsed);
  const toggleRightSidebar = useUiStore((state) => state.toggleRightSidebar);
  const title = deriveWorkspaceTitle(messages, sessions, activeSessionId, t("untitledTask"));

  return (
    <header className="border-b border-[#E6E4DD] bg-white/90 backdrop-blur-xs px-5 py-3 transition-colors">
      <div className="flex w-full items-center justify-between gap-4">
        <div className="flex items-center gap-2.5 min-w-0">
          <button
            type="button"
            data-testid="toggle-sidebar-button"
            aria-label={t("toggleSidebar")}
            title={t("toggleSidebar")}
            onClick={toggleLeftSidebar}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition hover:bg-stone-100 hover:text-slate-900"
          >
            {leftSidebarCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" />
            ) : (
              <PanelLeftClose className="h-4 w-4" />
            )}
          </button>
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 ring-1 ring-emerald-700/15">
            <Activity className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <h2
              className="truncate text-[15px] font-semibold text-slate-900 tracking-tight"
              title={title}
            >
              {title}
            </h2>
            {errorMessage ? (
              <div className="mt-0.5 flex items-center gap-1.5">
                <p className="truncate font-mono text-[11px] text-rose-700" title={errorMessage}>
                  {errorMessage}
                </p>
                <button
                  type="button"
                  aria-label={t("dismissError")}
                  onClick={clearErrorMessage}
                  className="shrink-0 rounded p-0.5 text-rose-500 hover:bg-rose-50 hover:text-rose-700"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            ) : null}
          </div>
        </div>
        <button
          type="button"
          data-testid="toggle-right-sidebar-button"
          aria-label={t("toggleRightSidebar")}
          title={t("toggleRightSidebar")}
          onClick={toggleRightSidebar}
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-500 transition hover:bg-stone-100 hover:text-slate-900"
        >
          {rightSidebarCollapsed ? (
            <PanelRightOpen className="h-4 w-4" />
          ) : (
            <PanelRightClose className="h-4 w-4" />
          )}
        </button>
      </div>
    </header>
  );
}
