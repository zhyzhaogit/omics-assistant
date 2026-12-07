import { useEffect, useRef } from "react";
import { BookOpen, Lock, Plug, X } from "lucide-react";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useI18n } from "../../i18n";
import { RuntimeCapabilities } from "../capabilities/RuntimeCapabilities";
import { ExecutorCapabilities } from "../capabilities/ExecutorCapabilities";

interface NormalizedMcpServer {
  name: string;
  status: string;
  transport: string | null;
  toolCount: number;
  tools: string[];
  description: string;
}

interface NormalizedSkillItem {
  name: string;
  description: string;
}

function normalizeMcpServers(raw: unknown): NormalizedMcpServer[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    .map((item) => {
      const toolsRaw = Array.isArray(item.tools)
        ? item.tools
        : Array.isArray(item.allowed_tools)
          ? item.allowed_tools
          : [];
      const tools = toolsRaw.filter((tool): tool is string => typeof tool === "string" && tool.trim().length > 0);
      const toolCount =
        typeof item.tool_count === "number" && Number.isFinite(item.tool_count)
          ? Math.max(0, Math.floor(item.tool_count))
          : tools.length;
      const status =
        typeof item.status === "string" && item.status.trim()
          ? item.status.trim()
          : item.available === false
            ? "unavailable"
            : "configured";
      return {
        name: typeof item.name === "string" ? item.name : "unknown",
        status,
        transport: typeof item.transport === "string" && item.transport.trim() ? item.transport.trim() : null,
        toolCount,
        tools,
        description: typeof item.description === "string" ? item.description : "",
      };
    });
}

function normalizeSkills(raw: unknown): { count: number; items: NormalizedSkillItem[] } {
  if (!raw) return { count: 0, items: [] };
  const rawItems = Array.isArray(raw)
    ? raw
    : typeof raw === "object"
      ? (Array.isArray((raw as Record<string, unknown>).items)
          ? ((raw as Record<string, unknown>).items as unknown[])
          : Array.isArray((raw as Record<string, unknown>).documents)
            ? ((raw as Record<string, unknown>).documents as unknown[])
            : [])
      : [];

  const items: NormalizedSkillItem[] = rawItems
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"))
    .map((item) => ({
      name: String(item.name ?? item.title ?? item.id ?? "skill"),
      description: String(item.description ?? item.path ?? ""),
    }));

  const declaredCount =
    !Array.isArray(raw) && typeof raw === "object" && typeof (raw as Record<string, unknown>).count === "number"
      ? Math.max(0, Math.floor((raw as Record<string, unknown>).count as number))
      : items.length;

  return { count: Math.max(declaredCount, items.length), items };
}

function mcpStatusTone(status: string): string {
  const lower = status.toLowerCase();
  if (lower === "connected" || lower === "ready" || lower === "available" || lower === "configured") {
    return "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-600/20";
  }
  if (lower === "degraded" || lower === "pending") {
    return "bg-amber-50 text-amber-700 ring-1 ring-amber-600/20";
  }
  return "bg-slate-100 text-slate-500 ring-1 ring-slate-300/60";
}

export function CapabilitiesPopover({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const capabilities = useOmicsStore((state) => state.capabilities);
  const popoverRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    const handleMouseDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (!target || !popoverRef.current) return;
      if (popoverRef.current.contains(target)) return;
      // Ignore clicks on the trigger button itself so toggle handles it cleanly
      const triggerEl = (target as HTMLElement).closest?.('[data-testid="capabilities-popover-trigger"]');
      if (triggerEl) return;
      onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handleMouseDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handleMouseDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  const mcpServers = normalizeMcpServers(capabilities?.mcp_servers);
  const skills = normalizeSkills(capabilities?.skills);

  return (
    <div
      ref={popoverRef}
      role="dialog"
      aria-label={t("envAndToolsTitle")}
      data-testid="capabilities-popover"
      className="absolute right-0 top-full z-40 mt-1.5 w-[360px] max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-xl border border-[#E6E4DD] bg-white shadow-lg ring-1 ring-slate-900/5"
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="truncate text-[12.5px] font-semibold text-slate-900">
            {t("envAndToolsTitle")}
          </span>
          <span className="inline-flex items-center gap-1 rounded-full border border-[#E6E4DD] bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
            <Lock className="h-2.5 w-2.5" />
            {t("readOnlyBadge")}
          </span>
        </div>
        <button
          type="button"
          aria-label={t("close")}
          onClick={onClose}
          className="flex h-6 w-6 items-center justify-center rounded-md text-slate-400 transition hover:bg-[#EFECE5] hover:text-slate-700 cursor-pointer"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Scrollable body */}
      <div className="max-h-[70vh] overflow-y-auto">
        <RuntimeCapabilities />
        <ExecutorCapabilities />

        {/* Read-only MCP Servers */}
        <section
          data-testid="capabilities-mcp-section"
          className="border-b border-[#E6E4DD] p-3"
          aria-label={t("mcpServersHeading")}
        >
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <Plug className="h-3.5 w-3.5 text-slate-500" />
              <h2 className="text-[12px] font-semibold text-slate-900">
                {t("mcpServersHeading")}
              </h2>
            </div>
            <span className="rounded-full bg-[#F4F3EE] px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
              {mcpServers.length}
            </span>
          </div>
          {mcpServers.length === 0 ? (
            <p className="rounded-md bg-[#FAF9F6] px-2.5 py-2 text-[11.5px] text-slate-500">
              {t("mcpServersEmpty")}
            </p>
          ) : (
            <ul className="space-y-2">
              {mcpServers.map((server) => (
                <li
                  key={server.name}
                  className="rounded-lg border border-[#E6E4DD] bg-[#FAF9F6]/70 px-2.5 py-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="truncate font-mono text-[11.5px] font-medium text-slate-800">
                        {server.name}
                      </span>
                      {server.transport ? (
                        <span className="rounded bg-white px-1 py-0.5 font-mono text-[9.5px] uppercase text-slate-500 border border-[#E6E4DD]">
                          {server.transport}
                        </span>
                      ) : null}
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-1.5 py-0.5 font-mono text-[10px] ${mcpStatusTone(server.status)}`}
                    >
                      {server.status}
                    </span>
                  </div>
                  {server.description ? (
                    <p className="mt-1 text-[11px] leading-snug text-slate-500">
                      {server.description}
                    </p>
                  ) : null}
                  <div className="mt-1.5 flex flex-wrap items-center gap-1">
                    <span className="font-mono text-[10px] text-slate-500">
                      {t("mcpToolCount", { count: server.toolCount })}
                    </span>
                    {server.tools.slice(0, 6).map((tool) => (
                      <span
                        key={tool}
                        className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-600 border border-[#E6E4DD]"
                      >
                        {tool}
                      </span>
                    ))}
                    {server.tools.length > 6 ? (
                      <span className="font-mono text-[10px] text-slate-400">
                        +{server.tools.length - 6}
                      </span>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Read-only Skills */}
        <section
          data-testid="capabilities-skills-section"
          className="p-3"
          aria-label={t("skillsHeading")}
        >
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <BookOpen className="h-3.5 w-3.5 text-slate-500" />
              <h2 className="text-[12px] font-semibold text-slate-900">
                {t("skillsHeading")}
              </h2>
            </div>
            <span className="rounded-full bg-[#F4F3EE] px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
              {skills.count}
            </span>
          </div>
          {skills.items.length === 0 ? (
            <p className="rounded-md bg-[#FAF9F6] px-2.5 py-2 text-[11.5px] text-slate-500">
              {t("skillsEmpty")}
            </p>
          ) : (
            <ul className="space-y-1.5 max-h-40 overflow-y-auto pr-0.5">
              {skills.items.map((skill) => (
                <li
                  key={skill.name}
                  className="rounded-md border border-[#F1EFE9] bg-[#FAF9F6]/60 px-2.5 py-1.5"
                >
                  <div className="truncate font-mono text-[11px] font-medium text-slate-800">
                    {skill.name}
                  </div>
                  {skill.description ? (
                    <div className="mt-0.5 line-clamp-2 text-[11px] text-slate-500">
                      {skill.description}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
