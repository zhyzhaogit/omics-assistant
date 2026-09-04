import { LogOut, RotateCcw } from "lucide-react";
import { useAuth } from "../auth/AuthProvider";
import { Button } from "../ui/button";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
interface SidebarTask {
  id: string;
  title?: string | null;
}
function deriveWorkspaceTitle(
  messages: { role: string; content: string }[],
  sessions: SidebarTask[],
  activeSessionId: string,
  fallbackTitle: string,
): string {
  const activeSession = sessions.find(
    (session) => session.id === activeSessionId,
  );
  const sessionTitle = activeSession?.title?.trim();
  if (sessionTitle) return sessionTitle;
  const firstUserMessage = messages
    .find((message) => message.role === "user")
    ?.content.trim();
  if (!firstUserMessage) return fallbackTitle;
  const singleLine = firstUserMessage.replace(/\s+/g, " ");
  return singleLine.length > 72 ? `${singleLine.slice(0, 69)}...` : singleLine;
}
export function WorkspaceHeader() {
  const { t, displayStatusText } = useI18n();
  const { authMode, logout, user } = useAuth();
  const statusText = useBiomniStore((state) => state.statusText);
  const errorMessage = useBiomniStore((state) => state.errorMessage);
  const hydrateFromApi = useBiomniStore((state) => state.hydrateFromApi);
  const messages = useBiomniStore((state) => state.messages);
  const sessions = useBiomniStore((state) => state.sessions);
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const title = deriveWorkspaceTitle(messages, sessions, activeSessionId, t("untitledTask"));
  return (
    <div className="border-b border-slate-200 bg-white px-5 py-3">
      <div className="flex w-full items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="truncate text-[15px] font-medium text-slate-900">
            {title}
          </h2>
          {errorMessage ? (
            <p className="mt-0.5 truncate font-mono text-[11px] text-red-700">
              {errorMessage}
            </p>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          {user ? (
            <span className="hidden max-w-32 truncate rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-500 md:inline">
              {user.display_name || user.username || user.email || user.id}
            </span>
          ) : null}
          <span className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-500">
            {displayStatusText(statusText)}
          </span>
          <Button
            type="button"
            aria-label={t("refreshStateAria")}
            className="h-7 w-7 px-0"
            onClick={() => void hydrateFromApi()}
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </Button>
          {authMode !== "disabled" ? (
            <Button
              type="button"
              aria-label="Logout"
              className="h-7 w-7 px-0"
              onClick={() => void logout()}
            >
              <LogOut className="h-3.5 w-3.5" />
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
