import { useEffect, useRef, useState, type ChangeEvent } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  FileText,
  FolderKanban,
  Globe,
  Pencil,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { ScrollArea } from "../ui/scroll-area";
import { Separator } from "../ui/separator";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";
import { type Locale, type I18nKey, useI18n } from "../../i18n";
import { summarizeTaskTitle } from "../../utils/taskTitler";
import { UserFooter } from "./UserFooter";
interface SidebarTask {
  id: string;
  title?: string | null;
  message_count?: number;
  updated_at?: string;
}
function OmicsAssistantLogo() {
  const { locale, t } = useI18n();
  const productName = locale === "zh" ? "组学助手" : "Omics Assistant";
  return (
    <div className="flex items-center gap-2" aria-label={`${productName} logo`}>
      <div className="grid h-8 w-8 place-items-center rounded-lg border border-slate-200 bg-slate-900 text-white">
        <svg
          viewBox="0 0 24 24"
          className="h-5 w-5"
          role="img"
          aria-hidden="true"
        >
          <path
            d="M7 5c4.8 0 9 3.8 9 8.5 0 3.1-2.3 5.5-5.2 5.5-2.5 0-4.3-1.7-4.3-4 0-2 1.5-3.4 3.4-3.4h4.8"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          />
          <path
            d="M17 19c-4.8 0-9-3.8-9-8.5C8 7.4 10.3 5 13.2 5c2.5 0 4.3 1.7 4.3 4 0 2-1.5 3.4-3.4 3.4H9.3"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
          />
        </svg>
      </div>
      <div className="min-w-0">
        <h1 className="text-[16px] font-medium leading-tight text-slate-900">
          {productName}
        </h1>
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-slate-400">
          {t("logoSubtitle")}
        </p>
      </div>
    </div>
  );
}
function formatSidebarTaskTitle(task: SidebarTask): string {
  return summarizeTaskTitle(task.title, task.id);
}
function formatTaskMeta(task: SidebarTask, locale: Locale, t: (key: I18nKey, values?: Record<string, string | number>) => string): string {
  const messageCount = task.message_count ?? 0;
  const messageLabel = locale === "zh"
    ? `${messageCount} ${t(messageCount === 1 ? "message" : "messages")}`
    : `${messageCount} ${t(messageCount === 1 ? "message" : "messages")}`;
  if (!task.updated_at) return messageLabel;
  const updatedAt = new Date(task.updated_at);
  if (Number.isNaN(updatedAt.getTime())) return messageLabel;
  return `${messageLabel} · ${updatedAt.toLocaleDateString(locale === "zh" ? "zh-CN" : "en-US", { month: "short", day: "numeric" })}`;
}
export function LeftNavigation() {
  const { locale, t, toggleLocale } = useI18n();
  const projects = useOmicsStore((state) => state.projects);
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const switchProject = useOmicsStore((state) => state.switchProject);
  const createProject = useOmicsStore((state) => state.createProject);
  const renameProject = useOmicsStore((state) => state.renameProject);
  const deleteProject = useOmicsStore((state) => state.deleteProject);
  const projectTasksExpanded = useOmicsStore(
    (state) => state.projectTasksExpanded,
  );
  const toggleProjectTasksExpanded = useOmicsStore(
    (state) => state.toggleProjectTasksExpanded,
  );
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const activeSessionId = useOmicsStore((state) => state.activeSessionId);
  const sessions = useOmicsStore((state) => state.sessions);
  const switchSession = useOmicsStore((state) => state.switchSession);
  const startNewSession = useOmicsStore((state) => state.startNewSession);
  const renameSession = useOmicsStore((state) => state.renameSession);
  const deleteSession = useOmicsStore((state) => state.deleteSession);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const deleteCloudFile = useOmicsStore((state) => state.deleteCloudFile);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const sessionSearchQuery = useUiStore((state) => state.sessionSearchQuery);
  const setSessionSearchQuery = useUiStore((state) => state.setSessionSearchQuery);
  const pushToast = useUiStore((state) => state.pushToast);
  const openDialog = useUiStore((state) => state.openDialog);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const switcherRef = useRef<HTMLDivElement | null>(null);
  const [projectMenuOpen, setProjectMenuOpen] = useState(false);
  const [cloudExpanded, setCloudExpanded] = useState(true);
  const [editingSessionId, setEditingSessionId] = useState<string | null>(null);
  const [editingSessionTitle, setEditingSessionTitle] = useState("");

  useEffect(() => {
    setProjectMenuOpen(false);
  }, [activeProjectId]);

  useEffect(() => {
    if (!projectMenuOpen) return;
    function handleOutsideClick(event: MouseEvent) {
      if (switcherRef.current && !switcherRef.current.contains(event.target as Node)) {
        setProjectMenuOpen(false);
      }
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setProjectMenuOpen(false);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [projectMenuOpen]);

  function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) {
      setCloudExpanded(true);
      void uploadCloudFiles(files).then(() => {
        pushToast(t("toastUploaded", { count: files.length }), "success");
      });
    }
    event.target.value = "";
  }
  function handleRenameProject(projectId: string, currentTitle: string) {
    setProjectMenuOpen(false);
    openDialog({
      kind: "prompt",
      title: t("renameProjectPrompt"),
      defaultValue: currentTitle,
      confirmLabel: t("save"),
      onConfirm: (nextTitle) => {
        if (!nextTitle || nextTitle.trim() === currentTitle.trim()) return;
        void renameProject(projectId, nextTitle);
      },
    });
  }
  function handleDeleteProject(projectId: string, title: string) {
    setProjectMenuOpen(false);
    openDialog({
      kind: "confirm",
      title: t("deleteProjectAria", { title }),
      message: t("deleteProjectConfirm", { title }),
      destructive: true,
      onConfirm: () => {
        void deleteProject(projectId);
      },
    });
  }
  function handleDeleteSession(sessionId: string) {
    const title = formatSidebarTaskTitle(
      projectTasks.find((task) => task.id === sessionId) ?? { id: sessionId },
    );
    openDialog({
      kind: "confirm",
      title: t("deleteTaskAria", { title }),
      message: t("deleteTaskConfirm", { title }),
      destructive: true,
      onConfirm: () => {
        void deleteSession(sessionId);
      },
    });
  }
  function handleStartRenameSession(task: SidebarTask) {
    setEditingSessionId(task.id);
    setEditingSessionTitle(formatSidebarTaskTitle(task));
  }
  function handleCommitRenameSession(sessionId: string) {
    const trimmed = editingSessionTitle.trim();
    setEditingSessionId(null);
    if (!trimmed) return;
    void renameSession(sessionId, trimmed);
  }
  function handleDeleteFile(fileId: string, filename: string) {
    openDialog({
      kind: "confirm",
      title: t("deleteFileAria", { title: filename }),
      message: t("deleteFileConfirm", { title: filename }),
      destructive: true,
      onConfirm: () => {
        void deleteCloudFile(fileId).then(() => {
          pushToast(t("toastFileDeleted", { title: filename }), "info");
        });
      },
    });
  }
  const activeProject =
    projects.find((project) => project.id === activeProjectId) ?? projects[0] ?? null;
  const normalizedQuery = sessionSearchQuery.trim().toLowerCase();
  const projectTasks: SidebarTask[] = normalizedQuery
    ? sessions.filter((task) =>
        formatSidebarTaskTitle(task).toLowerCase().includes(normalizedQuery),
      )
    : sessions;
  const visibleProjectTasks = projectTasksExpanded || Boolean(normalizedQuery)
    ? projectTasks
    : projectTasks.slice(0, 8);
  const hiddenProjectTaskCount = Math.max(
    0,
    projectTasks.length - visibleProjectTasks.length,
  );
  return (
    <aside className="flex h-full flex-col bg-[#F4F3EE] text-[14px] text-slate-600">
      <div className="px-3.5 py-3">
        <div className="flex items-center justify-between gap-2">
          <OmicsAssistantLogo />
          <button
            type="button"
            aria-label={t("languageToggleAria")}
            title={locale === "zh" ? t("switchToEnglish") : t("switchToChinese")}
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-white/90 hover:text-slate-700"
            onClick={toggleLocale}
          >
            <Globe className="h-4 w-4" />
          </button>
        </div>

        {/* Workspace / Project Switcher */}
        <div ref={switcherRef} className="relative mt-3">
          <div className="mb-1 flex items-center justify-between px-0.5">
            <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              {t("projects")}
            </span>
          </div>
          <button
            type="button"
            data-testid="workspace-switcher-trigger"
            aria-expanded={projectMenuOpen}
            onClick={() => setProjectMenuOpen((open) => !open)}
            className="flex w-full items-center justify-between gap-2 rounded-xl border border-[#E6E4DD] bg-white px-2.5 py-2 text-left shadow-2xs transition hover:border-[#D6D3CB]"
          >
            <div className="flex min-w-0 items-center gap-2">
              <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-[#F4F3EE] text-slate-600">
                <FolderKanban className="h-3.5 w-3.5" />
              </div>
              <div className="min-w-0">
                <p className="truncate text-[13px] font-medium text-slate-800">
                  {activeProject?.title ?? t("projects")}
                </p>
                {activeProject?.description ? (
                  <p className="truncate text-[11px] text-slate-400">
                    {activeProject.description}
                  </p>
                ) : null}
              </div>
            </div>
            <ChevronDown
              className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
                projectMenuOpen ? "rotate-180" : ""
              }`}
            />
          </button>

          {projectMenuOpen ? (
            <div
              data-testid="workspace-switcher-menu"
              className="absolute left-0 right-0 z-30 mt-1.5 rounded-xl border border-[#E6E4DD] bg-white p-1.5 shadow-lg"
            >
              <ul className="max-h-56 space-y-0.5 overflow-auto">
                {projects.map((project) => (
                  <li key={project.id}>
                    <div
                      className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 ${
                        project.id === activeProjectId
                          ? "bg-[#F4F3EE]"
                          : "hover:bg-[#FAF9F6]"
                      }`}
                    >
                      <button
                        type="button"
                        className="flex min-w-0 flex-1 items-center gap-2 text-left"
                        onClick={() => void switchProject(project.id)}
                      >
                        <Check
                          className={`h-3.5 w-3.5 shrink-0 ${
                            project.id === activeProjectId
                              ? "text-emerald-600 opacity-100"
                              : "opacity-0"
                          }`}
                        />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[13px] font-medium text-slate-800">
                            {project.title}
                          </p>
                          {project.description ? (
                            <p className="truncate text-[11px] text-slate-400">
                              {project.description}
                            </p>
                          ) : null}
                        </div>
                      </button>
                      <Button
                        type="button"
                        aria-label={t("renameProjectAria", { title: project.title })}
                        title={t("renameProjectAria", { title: project.title })}
                        className="h-6 w-6 shrink-0 !p-0 text-slate-500 hover:text-slate-900"
                        onClick={() =>
                          handleRenameProject(project.id, project.title)
                        }
                      >
                        <Pencil className="h-3 w-3" />
                      </Button>
                      {project.id !== "biomni-general-biology" ? (
                        <Button
                          type="button"
                          aria-label={t("deleteProjectAria", { title: project.title })}
                          className="h-6 w-6 shrink-0 !p-0 opacity-0 group-hover:opacity-100"
                          onClick={() =>
                            handleDeleteProject(project.id, project.title)
                          }
                        >
                          <Trash2 className="h-3 w-3" />
                        </Button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
              <Separator className="my-1.5" />
              <Button
                type="button"
                aria-label={t("newProjectAria")}
                className="flex h-8 w-full items-center justify-center gap-1.5 text-[12px]"
                onClick={() => void createProject()}
              >
                <Plus className="h-3.5 w-3.5" />
                {t("newProject")}
              </Button>
            </div>
          ) : null}
        </div>
      </div>

      <Separator />

      {/* Primary Scrollable Body: Tasks */}
      <ScrollArea className="flex-1 px-2.5 py-2.5">
        <section>
          <div className="mb-2 flex items-center justify-between px-1">
            <div className="flex items-center gap-1.5">
              <h2 className="text-[12px] font-semibold uppercase tracking-wider text-slate-500">
                {t("tasks")}
              </h2>
              <button
                id="toggle-project-tasks"
                type="button"
                className="rounded-full bg-[#E9E7DF] px-1.5 py-0.2 font-mono text-[11px] text-slate-600 transition hover:bg-[#DFDDD3]"
                aria-expanded={projectTasksExpanded}
                onClick={toggleProjectTasksExpanded}
              >
                {projectTasksExpanded
                  ? t("lessTasks", { count: projectTasks.length })
                  : hiddenProjectTaskCount
                    ? t("moreTasks", { count: hiddenProjectTaskCount })
                    : projectTasks.length}
              </button>
            </div>
            <Button
              type="button"
              className="h-7 gap-1 px-2 text-[11px]"
              onClick={startNewSession}
            >
              <Plus className="h-3 w-3" />
              {t("newTask")}
            </Button>
          </div>
          {sessions.length > 0 ? (
            <div className="relative mb-2 px-0.5">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                data-testid="session-search-input"
                value={sessionSearchQuery}
                onChange={(event) => setSessionSearchQuery(event.target.value)}
                placeholder={t("searchSessionsPlaceholder")}
                className="w-full rounded-lg border border-[#E6E4DD] bg-white py-1.5 pl-7 pr-6 text-[12px] text-slate-800 placeholder:text-slate-400 focus:border-emerald-600/60 focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
              />
              {sessionSearchQuery ? (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => setSessionSearchQuery("")}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
                >
                  <X className="h-3 w-3" />
                </button>
              ) : null}
            </div>
          ) : null}
          <ul className="space-y-0.5">
            {visibleProjectTasks.length === 0 ? (
              <li className="rounded-lg px-2 py-2.5 text-[12px] text-slate-400">
                {normalizedQuery ? t("noMatchingTasks") : t("noPlanTasks")}
              </li>
            ) : null}
            {visibleProjectTasks.map((task) => {
              const isActive = activeSessionId === task.id;
              const isEditing = editingSessionId === task.id;
              const displayTitle = formatSidebarTaskTitle(task);
              return (
                <li
                  key={task.id}
                  className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 transition-colors ${
                    isActive
                      ? "bg-white shadow-2xs ring-1 ring-[#E6E4DD]"
                      : "hover:bg-[#EAE8E1]/70"
                  }`}
                >
                  {isEditing ? (
                    <input
                      type="text"
                      autoFocus
                      data-testid="inline-session-rename-input"
                      value={editingSessionTitle}
                      onChange={(event) => setEditingSessionTitle(event.target.value)}
                      onBlur={() => handleCommitRenameSession(task.id)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          handleCommitRenameSession(task.id);
                        } else if (event.key === "Escape") {
                          event.preventDefault();
                          setEditingSessionId(null);
                        }
                      }}
                      className="min-w-0 flex-1 rounded-md border border-emerald-600/60 bg-white px-2 py-1 text-[13px] text-slate-900 focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
                    />
                  ) : (
                    <>
                      <button
                        type="button"
                        className="min-w-0 flex-1 text-left"
                        onClick={() => void switchSession(task.id)}
                      >
                        <p
                          className={`truncate text-[13px] ${
                            isActive ? "font-medium text-slate-900" : "text-slate-700"
                          }`}
                        >
                          {displayTitle}
                        </p>
                        <p className="font-mono text-[11px] text-slate-400">
                          {formatTaskMeta(task, locale, t)}
                        </p>
                      </button>
                      {isActive ? (
                        <span
                          className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-600"
                          aria-label={t("activeSession")}
                        />
                      ) : null}
                      <Button
                        type="button"
                        aria-label={t("renameTaskAria", { title: displayTitle })}
                        title={t("renameTaskAria", { title: displayTitle })}
                        className="h-6 w-6 shrink-0 !p-0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                        onClick={() => handleStartRenameSession(task)}
                      >
                        <Pencil className="h-3 w-3" />
                      </Button>
                      <Button
                        type="button"
                        aria-label={t("deleteTaskAria", { title: displayTitle })}
                        className="h-6 w-6 shrink-0 !p-0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                        onClick={() => handleDeleteSession(task.id)}
                      >
                        <Trash2 className="h-3 w-3" />
                      </Button>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      </ScrollArea>

      {/* Collapsible Cloud Files Section */}
      <div className="border-t border-[#E6E4DD] px-2.5 py-2">
        <div className="flex items-center justify-between px-1">
          <button
            type="button"
            onClick={() => setCloudExpanded((open) => !open)}
            className="flex items-center gap-1 text-[12px] font-semibold uppercase tracking-wider text-slate-500 transition hover:text-slate-800"
          >
            {cloudExpanded ? (
              <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
            )}
            <span>{t("cloud")}</span>
            {cloudFiles.length > 0 ? (
              <span className="ml-0.5 rounded-full bg-[#E9E7DF] px-1.5 py-0 font-mono text-[10px] font-medium text-slate-600">
                {cloudFiles.length}
              </span>
            ) : null}
          </button>
          <Button
            type="button"
            className="h-7 gap-1 px-2 text-[11px]"
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload className="h-3 w-3" />
            {t("upload")}
          </Button>
          <input
            id="file-upload-input"
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={handleUpload}
          />
        </div>
        {cloudExpanded && cloudFiles.length > 0 ? (
          <ScrollArea className="mt-1.5 max-h-36">
            <ul className="space-y-0.5">
              {cloudFiles.map((file) => (
                <li
                  key={file.id}
                  className="group flex items-center gap-1 rounded-lg pr-1 transition-colors hover:bg-[#EAE8E1]/70"
                >
                  <button
                    type="button"
                    className="flex min-w-0 flex-1 items-center gap-2 px-2 py-1.5 text-left"
                    aria-label={t("previewArtifactAria", { title: file.filename })}
                    title={t("previewArtifactAria", { title: file.filename })}
                    onClick={() => void previewCloudFile(file.id)}
                  >
                    <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[12.5px] text-slate-700">{file.filename}</p>
                      <p className="font-mono text-[10.5px] text-slate-400">
                        {file.size}
                      </p>
                    </div>
                  </button>
                  <Button
                    type="button"
                    aria-label={t("deleteFileAria", { title: file.filename })}
                    title={t("deleteFileAria", { title: file.filename })}
                    className="h-6 w-6 shrink-0 !p-0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                    onClick={() => handleDeleteFile(file.id, file.filename)}
                  >
                    <Trash2 className="h-3 w-3" />
                  </Button>
                </li>
              ))}
            </ul>
          </ScrollArea>
        ) : null}
      </div>

      <UserFooter />
    </aside>
  );
}
