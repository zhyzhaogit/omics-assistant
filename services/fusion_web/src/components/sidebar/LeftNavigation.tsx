import { useRef, type ChangeEvent } from "react";
import { Activity, FileText, Pencil, Search, Trash2, X } from "lucide-react";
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
  const deleteSession = useOmicsStore((state) => state.deleteSession);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const previewCloudFile = useOmicsStore((state) => state.previewCloudFile);
  const sessionSearchQuery = useUiStore((state) => state.sessionSearchQuery);
  const setSessionSearchQuery = useUiStore((state) => state.setSessionSearchQuery);
  const pushToast = useUiStore((state) => state.pushToast);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) {
      void uploadCloudFiles(files).then(() => {
        pushToast(t("toastUploaded", { count: files.length }), "success");
      });
    }
    event.target.value = "";
  }
  function handleRenameProject(projectId: string, currentTitle: string) {
    const title = window.prompt(t("renameProjectPrompt"), currentTitle);
    if (title === null || title.trim() === currentTitle.trim()) return;
    void renameProject(projectId, title);
  }
  function handleDeleteProject(projectId: string, title: string) {
    if (
      !window.confirm(
        t("deleteProjectConfirm", { title }),
      )
    )
      return;
    void deleteProject(projectId);
  }
  function handleDeleteSession(sessionId: string) {
    const title = formatSidebarTaskTitle(
      projectTasks.find((task) => task.id === sessionId) ?? { id: sessionId },
    );
    if (
      !window.confirm(
        t("deleteTaskConfirm", { title }),
      )
    )
      return;
    void deleteSession(sessionId);
  }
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
      <div className="px-3.5 py-3.5">
        <div className="flex items-center justify-between gap-2">
          <OmicsAssistantLogo />
          <button
            type="button"
            aria-label={t("languageToggleAria")}
            className="shrink-0 rounded-md border border-[#E6E4DD] bg-white px-2 py-1 text-[11px] font-medium text-slate-700 shadow-2xs transition hover:border-slate-300 hover:bg-stone-50"
            onClick={toggleLocale}
          >
            {locale === "zh" ? t("switchToEnglish") : t("switchToChinese")}
          </button>
        </div>
      </div>
      <Separator />
      <ScrollArea className="flex-1 px-2 py-2">
        <section>
          <div className="mb-2 flex items-center justify-between px-1">
            <h2 className="font-medium text-slate-900">{t("projects")}</h2>
            <Button
              type="button"
              aria-label={t("newProjectAria")}
              className="h-7 px-2 text-[11px]"
              onClick={() => void createProject()}
            >
              {t("newProject")}
            </Button>
          </div>
          <ul className="space-y-0.5">
            {projects.map((project) => (
              <li key={project.id}>
                <div
                  className={`group flex items-center gap-1 rounded-md px-2 py-1.5 ${project.id === activeProjectId ? "bg-slate-100" : "hover:bg-slate-100"}`}
                >
                  <button
                    type="button"
                    className="flex min-w-0 flex-1 items-center gap-2 text-left"
                    onClick={() => void switchProject(project.id)}
                  >
                    <Activity className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-slate-800">{project.title}</p>
                      {project.description ? (
                        <p className="truncate text-[12px] text-slate-500">
                          {project.description}
                        </p>
                      ) : null}
                    </div>
                  </button>
                  <Button
                    type="button"
                    aria-label={t("renameProjectAria", { title: project.title })}
                    title={t("renameProjectAria", { title: project.title })}
                    className="h-6 w-6 px-0 text-slate-500 hover:text-slate-900"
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
                      className="h-6 w-6 px-0 opacity-0 group-hover:opacity-100"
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
        </section>
        <Separator className="my-3" />
        <section>
          <div className="mb-2 flex items-center justify-between px-1">
            <h2 className="font-medium text-slate-900">{t("tasks")}</h2>
            <div className="flex items-center gap-1">
              <button
                id="toggle-project-tasks"
                type="button"
                className="font-mono text-[12px] text-slate-500 hover:text-slate-700"
                aria-expanded={projectTasksExpanded}
                onClick={toggleProjectTasksExpanded}
              >
                {projectTasksExpanded
                  ? t("lessTasks", { count: projectTasks.length })
                  : hiddenProjectTaskCount
                    ? t("moreTasks", { count: hiddenProjectTaskCount })
                    : projectTasks.length}
              </button>
              <Button
                type="button"
                className="h-7 px-2 text-[11px]"
                onClick={startNewSession}
              >
                {t("newTask")}
              </Button>
            </div>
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
              <li className="rounded-md px-2 py-2 text-[12px] text-slate-500">
                {normalizedQuery ? t("noMatchingTasks") : t("noPlanTasks")}
              </li>
            ) : null}
            {visibleProjectTasks.map((task) => (
              <li
                key={task.id}
                className="group flex items-center gap-1 rounded-md px-2 py-1.5 hover:bg-slate-100"
              >
                <button
                  type="button"
                  className="min-w-0 flex-1 text-left"
                  onClick={() => void switchSession(task.id)}
                >
                  <p className="truncate text-slate-700">
                    {formatSidebarTaskTitle(task)}
                  </p>
                  <p className="font-mono text-[12px] text-slate-500">
                    {formatTaskMeta(task, locale, t)}
                  </p>
                </button>
                {activeSessionId === task.id ? (
                  <span
                    className="h-1.5 w-1.5 rounded-full bg-green-700"
                    aria-label={t("activeSession")}
                  />
                ) : null}
                <Button
                  type="button"
                  aria-label={t("deleteTaskAria", { title: formatSidebarTaskTitle(task) })}
                  className="h-6 w-6 px-0 opacity-0 group-hover:opacity-100"
                  onClick={() => handleDeleteSession(task.id)}
                >
                  <Trash2 className="h-3 w-3" />
                </Button>
              </li>
            ))}
          </ul>
        </section>
        <Separator className="my-3" />
        <section>
          <div className="mb-2 flex items-center justify-between px-1">
            <h2 className="font-medium text-slate-900">{t("cloud")}</h2>
            <Button
              type="button"
              className="h-7 px-2 text-[11px]"
              onClick={() => fileInputRef.current?.click()}
            >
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
          <ul className="space-y-0.5">
            {cloudFiles.map((file) => (
              <li
                key={file.id}
                className="rounded-md hover:bg-slate-100"
              >
                <button
                  type="button"
                  className="flex w-full items-center gap-2 px-2 py-1.5 text-left"
                  aria-label={t("previewArtifactAria", { title: file.filename })}
                  title={t("previewArtifactAria", { title: file.filename })}
                  onClick={() => void previewCloudFile(file.id)}
                >
                  <FileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-slate-700">{file.filename}</p>
                    <p className="font-mono text-[11px] text-slate-400">
                      {file.size}
                    </p>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </ScrollArea>
      <UserFooter />
    </aside>
  );
}
