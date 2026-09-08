import { Activity } from "lucide-react";
import { useBiomniStore } from "../../store/useBiomniStore";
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
  const { t, displayStatusText } = useI18n();
  const statusText = useBiomniStore((state) => state.statusText);
  const errorMessage = useBiomniStore((state) => state.errorMessage);
  const messages = useBiomniStore((state) => state.messages);
  const sessions = useBiomniStore((state) => state.sessions);
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const title = deriveWorkspaceTitle(messages, sessions, activeSessionId, t("untitledTask"));

  const isStreaming = statusText === "Streaming" || statusText === "流式生成中";

  return (
    <header className="border-b border-slate-200/80 bg-white/90 backdrop-blur-xs px-6 py-3 transition-colors">
      <div className="flex w-full items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/15">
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
              <p className="mt-0.5 truncate font-mono text-[11px] text-red-600">
                {errorMessage}
              </p>
            ) : null}
          </div>
        </div>

        {/* Minimal status indicator in header for active state */}
        <div className="flex items-center gap-2 shrink-0">
          {isStreaming ? (
            <span className="flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 ring-1 ring-blue-600/20">
              <span className="h-1.5 w-1.5 rounded-full bg-blue-600 animate-ping" />
              <span>{displayStatusText(statusText)}</span>
            </span>
          ) : null}
        </div>
      </div>
    </header>
  );
}
