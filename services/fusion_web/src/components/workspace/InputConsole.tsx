import {
  type ChangeEvent,
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AtSign,
  Compass,
  FileOutput,
  FileSearch,
  FileText,
  FolderInput,
  Loader2,
  Minimize2,
  Paperclip,
  Play,
  Plus,
  Send,
  Slash,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { type PromptTemplate, useOmicsStore } from "../../store/useOmicsStore";
import { getEffectiveContextTokens } from "../../store/storeHelpers";
import { useI18n } from "../../i18n";

interface MentionTrigger {
  query: string;
  start: number;
  end: number;
}

interface MentionCandidate {
  id: string;
  name: string;
  path: string;
  kind?: string;
  group: "input" | "artifact";
}

function detectMentionTrigger(text: string, cursor: number): MentionTrigger | null {
  const safeCursor = Math.max(0, Math.min(cursor, text.length));
  const beforeCursor = text.slice(0, safeCursor);
  const match = /(^|\s)@([^\s@]*)$/.exec(beforeCursor);
  if (!match) return null;
  const query = match[2] ?? "";
  const start = safeCursor - query.length - 1;
  return { query, start, end: safeCursor };
}

function fuzzyScore(rawQuery: string, rawTarget: string): number {
  const query = rawQuery.trim().toLowerCase();
  if (!query) return 100;
  const target = rawTarget.toLowerCase();
  if (!target) return 0;
  const substringIndex = target.indexOf(query);
  if (substringIndex !== -1) {
    return 200 - substringIndex;
  }
  let qIndex = 0;
  let gaps = 0;
  let prevMatch = -1;
  for (let i = 0; i < target.length && qIndex < query.length; i += 1) {
    if (target[i] === query[qIndex]) {
      if (prevMatch !== -1 && i > prevMatch + 1) {
        gaps += i - prevMatch - 1;
      }
      prevMatch = i;
      qIndex += 1;
    }
  }
  if (qIndex === query.length) {
    return Math.max(1, 50 - gaps);
  }
  return 0;
}

export function InputConsole() {
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const draft = useOmicsStore((state) => state.composerDraft);
  const composerPrefill = useOmicsStore((state) => state.composerPrefill);
  const clearComposerPrefill = useOmicsStore((state) => state.clearComposerPrefill);
  const pendingAttachments = useOmicsStore((state) => state.pendingMessageFiles);
  const removePendingMessageFile = useOmicsStore((state) => state.removePendingMessageFile);
  const artifactAnchors = useOmicsStore((state) => state.artifactAnchors);
  const inputFocusNonce = useOmicsStore((state) => state.inputFocusNonce);
  const addArtifactAnchor = useOmicsStore((state) => state.addArtifactAnchor);
  const removeArtifactAnchor = useOmicsStore((state) => state.removeArtifactAnchor);
  const clearArtifactAnchors = useOmicsStore((state) => state.clearArtifactAnchors);
  const cloudFiles = useOmicsStore((state) => state.cloudFiles);
  const artifacts = useOmicsStore((state) => state.artifacts);
  const templates = useOmicsStore((state) => state.templates);
  const isLoadingTemplates = useOmicsStore((state) => state.isLoadingTemplates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const createCustomTemplate = useOmicsStore((state) => state.createCustomTemplate);
  const deleteCustomTemplate = useOmicsStore((state) => state.deleteCustomTemplate);
  const telemetry = useOmicsStore((state) => state.telemetry);
  const capabilities = useOmicsStore((state) => state.capabilities);
  const isCompactingContext = useOmicsStore((state) => state.isCompactingContext);
  const compactCurrentSession = useOmicsStore((state) => state.compactCurrentSession);
  const executionMode = useOmicsStore((state) => state.executionMode);
  const setExecutionMode = useOmicsStore((state) => state.setExecutionMode);
  const setDraft = useOmicsStore((state) => state.setComposerDraft);
  const submitMessage = useOmicsStore((state) => state.submitMessage);
  const stopStreaming = useOmicsStore((state) => state.stopStreaming);
  const uploadCloudFiles = useOmicsStore((state) => state.uploadCloudFiles);
  const recallPreviousComposerHistory = useOmicsStore(
    (state) => state.recallPreviousComposerHistory,
  );
  const recallNextComposerHistory = useOmicsStore(
    (state) => state.recallNextComposerHistory,
  );
  const composerHistory = useOmicsStore((state) => state.composerHistory);
  const isBrowsingComposerHistory = useOmicsStore(
    (state) => state.composerHistoryCursor !== null,
  );
  const isStreaming = useOmicsStore((state) => state.isStreaming);
  const statusText = useOmicsStore((state) => state.statusText);
  const isStopping = isStreaming && statusText.startsWith("正在停止");
  const messages = useOmicsStore((state) => state.messages);
  const prevFocusNonceRef = useRef(inputFocusNonce);

  const [cursorPos, setCursorPos] = useState<number>(draft.length);
  const [dismissedPopoverDraft, setDismissedPopoverDraft] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [isCreatingTemplate, setIsCreatingTemplate] = useState(false);
  const [newTemplateTitle, setNewTemplateTitle] = useState("");
  const [newTemplatePrompt, setNewTemplatePrompt] = useState("");
  const [isSavingTemplate, setIsSavingTemplate] = useState(false);
  const prevSlashOpenRef = useRef(false);

  const mentionTrigger = useMemo(() => {
    if (isStreaming || dismissedPopoverDraft === draft) return null;
    return detectMentionTrigger(draft, cursorPos);
  }, [draft, cursorPos, isStreaming, dismissedPopoverDraft]);

  const isSlashOpen = useMemo(() => {
    if (isStreaming || mentionTrigger !== null || dismissedPopoverDraft === draft) return false;
    return draft.startsWith("/") && !draft.includes("\n");
  }, [draft, isStreaming, mentionTrigger, dismissedPopoverDraft]);

  const slashQuery = isSlashOpen ? draft.slice(1).trim() : "";

  const allMentionCandidates = useMemo<MentionCandidate[]>(() => {
    const seen = new Set<string>();
    const combined: MentionCandidate[] = [];
    for (const file of cloudFiles) {
      const normalizedPath = (file.path || file.filename).trim();
      if (!normalizedPath || seen.has(normalizedPath)) continue;
      seen.add(normalizedPath);
      combined.push({
        id: file.id,
        name: file.filename,
        path: normalizedPath,
        kind: file.previewKind || file.type,
        group: "input",
      });
    }
    for (const art of artifacts) {
      const normalizedPath = (art.path || art.filename).trim();
      if (!normalizedPath || seen.has(normalizedPath)) continue;
      seen.add(normalizedPath);
      combined.push({
        id: art.id,
        name: art.filename,
        path: normalizedPath,
        kind: art.previewKind || art.type,
        group: "artifact",
      });
    }
    return combined;
  }, [cloudFiles, artifacts]);

  const filteredMentions = useMemo(() => {
    if (!mentionTrigger) return [];
    const query = mentionTrigger.query;
    return allMentionCandidates
      .map((candidate) => ({
        candidate,
        score: Math.max(
          fuzzyScore(query, candidate.name),
          fuzzyScore(query, candidate.path),
        ),
      }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score)
      .map((entry) => entry.candidate);
  }, [allMentionCandidates, mentionTrigger]);

  const builtInSlashTemplates = useMemo<PromptTemplate[]>(
    () => [
      {
        id: "builtin-review-results",
        title: t("reviewResultsAction"),
        description: t("reviewResultsPrompt").slice(0, 48),
        prompt: t("reviewResultsPrompt"),
        category: "workflow",
        isBuiltin: true,
      },
      {
        id: "builtin-organize-delivery",
        title: t("organizeDeliveryAction"),
        description: t("organizeDeliveryPrompt").slice(0, 48),
        prompt: t("organizeDeliveryPrompt"),
        category: "workflow",
        isBuiltin: true,
      },
      {
        id: "builtin-discuss-next-steps",
        title: t("discussNextStepsAction"),
        description: t("discussNextStepsPrompt").slice(0, 48),
        prompt: t("discussNextStepsPrompt"),
        category: "workflow",
        isBuiltin: true,
      },
    ],
    [t],
  );

  const mergedTemplates = useMemo<PromptTemplate[]>(() => {
    const existingKeys = new Set(
      templates.map((item) => `${item.id}::${item.title.trim().toLowerCase()}`),
    );
    const existingTitles = new Set(templates.map((item) => item.title.trim().toLowerCase()));
    const extras = builtInSlashTemplates.filter(
      (item) =>
        !existingKeys.has(`${item.id}::${item.title.trim().toLowerCase()}`) &&
        !existingTitles.has(item.title.trim().toLowerCase()),
    );
    return [...templates, ...extras];
  }, [templates, builtInSlashTemplates]);

  const filteredTemplates = useMemo(() => {
    if (!isSlashOpen) return [];
    return mergedTemplates
      .map((template) => ({
        template,
        score: Math.max(
          fuzzyScore(slashQuery, template.title),
          fuzzyScore(slashQuery, template.description),
          fuzzyScore(slashQuery, template.category),
          fuzzyScore(slashQuery, template.prompt),
        ),
      }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score)
      .map((entry) => entry.template);
  }, [mergedTemplates, isSlashOpen, slashQuery]);

  const contextWindowTokens = capabilities?.runtime?.context_window_tokens ?? null;
  const contextTokens = getEffectiveContextTokens(telemetry);
  const contextRatio =
    typeof contextWindowTokens === "number" &&
    contextWindowTokens > 0 &&
    typeof contextTokens === "number" &&
    contextTokens > 0
      ? contextTokens / contextWindowTokens
      : null;
  const showCompactionBar = contextRatio !== null && contextRatio > 0.75;
  const contextPercent = contextRatio !== null ? Math.round(contextRatio * 100) : 0;

  useEffect(() => {
    if (isSlashOpen && !prevSlashOpenRef.current) {
      void loadTemplates();
    }
    if (!isSlashOpen && prevSlashOpenRef.current) {
      setIsCreatingTemplate(false);
    }
    prevSlashOpenRef.current = isSlashOpen;
  }, [isSlashOpen, loadTemplates]);

  useEffect(() => {
    setActiveIndex(0);
  }, [mentionTrigger?.query, slashQuery, Boolean(mentionTrigger), isSlashOpen]);

  useEffect(() => {
    if (!composerPrefill) return;
    historyBrowsingRef.current = false;
    setDismissedPopoverDraft(null);
    if (useOmicsStore.getState().composerDraft !== composerPrefill.text) {
      setDraft(composerPrefill.text);
    }
    setCursorPos(composerPrefill.text.length);
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.focus();
      const len = composerPrefill.text.length;
      try {
        textarea.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors in non-interactive environments.
      }
    }
    clearComposerPrefill();
  }, [composerPrefill, clearComposerPrefill, setDraft]);

  function handleActionChipClick(prompt: string) {
    historyBrowsingRef.current = false;
    const next = draft.trim() ? `${draft}\n\n${prompt}` : prompt;
    setDraft(next);
    setCursorPos(next.length);
    textareaRef.current?.focus();
  }

  function handleSelectMention(item: MentionCandidate) {
    if (!mentionTrigger) return;
    const before = draft.slice(0, mentionTrigger.start);
    const after = draft.slice(mentionTrigger.end);
    const normalizedBefore =
      before.endsWith(" ") && after.startsWith(" ") ? before.slice(0, -1) : before;
    const nextDraft = `${normalizedBefore}${after}`;
    const nextCursor = normalizedBefore.length;
    historyBrowsingRef.current = false;
    setDraft(nextDraft);
    setCursorPos(nextCursor);
    setDismissedPopoverDraft(null);
    addArtifactAnchor({
      id: item.id,
      name: item.name,
      path: item.path,
      kind: item.kind,
    });
    window.requestAnimationFrame(() => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      try {
        textarea.setSelectionRange(nextCursor, nextCursor);
      } catch {
        // Ignore selection errors.
      }
    });
  }

  function handleSelectTemplate(template: PromptTemplate) {
    historyBrowsingRef.current = false;
    setDraft(template.prompt);
    setCursorPos(template.prompt.length);
    setDismissedPopoverDraft(null);
    setIsCreatingTemplate(false);
    window.requestAnimationFrame(() => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      const len = template.prompt.length;
      try {
        textarea.setSelectionRange(len, len);
      } catch {
        // Ignore selection errors.
      }
    });
  }

  async function handleSaveNewTemplate() {
    const title = newTemplateTitle.trim();
    const prompt = newTemplatePrompt.trim();
    if (!title || !prompt || isSavingTemplate) return;
    setIsSavingTemplate(true);
    try {
      const created = await createCustomTemplate({
        title,
        prompt,
        category: "custom",
      });
      if (created) {
        setNewTemplateTitle("");
        setNewTemplatePrompt("");
        setIsCreatingTemplate(false);
      }
    } finally {
      setIsSavingTemplate(false);
    }
  }

  useEffect(() => {
    if (inputFocusNonce > prevFocusNonceRef.current) {
      textareaRef.current?.focus();
    }
    prevFocusNonceRef.current = inputFocusNonce;
  }, [inputFocusNonce]);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    const nextHeight = Math.min(Math.max(textarea.scrollHeight, 44), 180);
    textarea.style.height = `${nextHeight}px`;
  }, [draft]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isStreaming) {
      void stopStreaming();
      return;
    }
    void submitMessage(draft);
  }

  function handleAttachmentChange(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) void uploadCloudFiles(files);
    event.target.value = "";
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (mentionTrigger) {
      if (event.key === "Escape") {
        event.preventDefault();
        setDismissedPopoverDraft(draft);
        return;
      }
      if (filteredMentions.length > 0) {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          setActiveIndex((prev) => (prev + 1) % filteredMentions.length);
          return;
        }
        if (event.key === "ArrowUp") {
          event.preventDefault();
          setActiveIndex(
            (prev) => (prev - 1 + filteredMentions.length) % filteredMentions.length,
          );
          return;
        }
        if (
          (event.key === "Enter" && !event.ctrlKey && !event.metaKey && !event.shiftKey) ||
          event.key === "Tab"
        ) {
          event.preventDefault();
          const chosen = filteredMentions[activeIndex] ?? filteredMentions[0];
          if (chosen) handleSelectMention(chosen);
          return;
        }
      }
    }

    if (isSlashOpen && !isCreatingTemplate) {
      if (event.key === "Escape") {
        event.preventDefault();
        setDismissedPopoverDraft(draft);
        return;
      }
      if (filteredTemplates.length > 0) {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          setActiveIndex((prev) => (prev + 1) % filteredTemplates.length);
          return;
        }
        if (event.key === "ArrowUp") {
          event.preventDefault();
          setActiveIndex(
            (prev) => (prev - 1 + filteredTemplates.length) % filteredTemplates.length,
          );
          return;
        }
        if (
          (event.key === "Enter" && !event.ctrlKey && !event.metaKey && !event.shiftKey) ||
          event.key === "Tab"
        ) {
          event.preventDefault();
          const chosen = filteredTemplates[activeIndex] ?? filteredTemplates[0];
          if (chosen) handleSelectTemplate(chosen);
          return;
        }
      }
    }

    if (event.key === "Escape" && isStreaming) {
      event.preventDefault();
      void stopStreaming();
      return;
    }
    if (
      event.key === "Enter" &&
      (event.ctrlKey || event.metaKey || event.shiftKey)
    ) {
      event.preventDefault();
      const target = event.currentTarget;
      const selectionStart = target.selectionStart;
      const selectionEnd = target.selectionEnd;
      const nextDraft = `${target.value.slice(0, selectionStart)}\n${target.value.slice(selectionEnd)}`;
      const nextCursor = selectionStart + 1;
      historyBrowsingRef.current = false;
      setDraft(nextDraft);
      setCursorPos(nextCursor);
      window.requestAnimationFrame(() => target.setSelectionRange(nextCursor, nextCursor));
      return;
    }
    if (
      event.key === "Enter" &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.shiftKey
    ) {
      event.preventDefault();
      if (isStreaming) return;
      void submitMessage(draft);
      return;
    }
    if (
      event.key === "ArrowUp" &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === 0 &&
          event.currentTarget.selectionEnd === 0 &&
          !event.currentTarget.value.includes("\n")))
    ) {
      event.preventDefault();
      historyBrowsingRef.current = true;
      recallPreviousComposerHistory();
      return;
    }
    if (
      event.key === "ArrowDown" &&
      (isBrowsingComposerHistory ||
        historyBrowsingRef.current ||
        composerHistory.includes(event.currentTarget.value) ||
        (event.currentTarget.selectionStart === event.currentTarget.value.length &&
          event.currentTarget.selectionEnd === event.currentTarget.value.length &&
          !event.currentTarget.value.includes("\n")))
    ) {
      event.preventDefault();
      if (
        composerHistory.length > 0 &&
        event.currentTarget.value === composerHistory[composerHistory.length - 1]
      ) {
        historyBrowsingRef.current = false;
      }
      recallNextComposerHistory();
    }
  }

  return (
    <form
      className="border-t border-slate-200 bg-white px-5 py-3"
      onSubmit={handleSubmit}
    >
      {/* Conditional >75% Context Compaction Bar (zero DOM footprint when <= 75%) */}
      {showCompactionBar ? (
        <div
          data-testid="context-compaction-bar"
          role="status"
          className="mb-2.5 flex items-center justify-between gap-3 rounded-lg border border-amber-200/90 bg-amber-50/85 px-3 py-1.5 text-[12px] text-amber-950"
        >
          <div className="flex min-w-0 items-center gap-2">
            <Minimize2 className="h-3.5 w-3.5 shrink-0 text-amber-700" aria-hidden="true" />
            <span className="truncate font-medium">
              {t("compactionBarMessage", { percent: contextPercent })}
            </span>
          </div>
          <button
            type="button"
            data-testid="compact-context-button"
            disabled={isStreaming || isCompactingContext}
            onClick={() => void compactCurrentSession()}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-amber-300 bg-white px-2.5 py-1 text-[11.5px] font-medium text-amber-900 shadow-2xs transition hover:border-amber-400 hover:bg-amber-100/70 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
          >
            {isCompactingContext ? (
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
            ) : null}
            <span>
              {isCompactingContext ? t("compactionActionBusy") : t("compactionAction")}
            </span>
          </button>
        </div>
      ) : null}

      {/* Quick Start Onboarding Chip for empty session only (hidden once conversation starts) */}
      {messages.length === 0 && !isStreaming && (
        <div className="mb-2.5 flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-slate-400 font-medium flex items-center gap-1 shrink-0 select-none text-[11px]">
            <Sparkles className="h-3 w-3 text-emerald-600" />
            {t("inputQuickStart")}
          </span>
          <button
            type="button"
            onClick={() => handleActionChipClick(t("inputCheckPrompt"))}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#E6E4DD] bg-[#FAF9F6] px-2.5 py-1 text-[11.5px] font-medium text-slate-700 hover:border-emerald-600/40 hover:bg-emerald-50/60 hover:text-emerald-900 transition cursor-pointer active:scale-95"
          >
            <FileSearch className="h-3.5 w-3.5 text-slate-500" />
            <span>{t("inputCheckAction")}</span>
          </button>
        </div>
      )}

      <div className="relative flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs focus-within:border-slate-400 focus-within:ring-1 focus-within:ring-slate-400 transition">
        {/* @ File / Artifact Fuzzy Mention Popover */}
        {mentionTrigger ? (
          <div
            data-testid="mention-popover"
            role="listbox"
            aria-label={t("mentionPopoverTitle")}
            className="absolute bottom-full left-0 right-0 z-30 mb-2 overflow-hidden rounded-xl border border-[#E6E4DD] bg-white shadow-lg"
          >
            <div className="flex items-center justify-between border-b border-slate-100 bg-[#FAF9F6] px-3 py-1.5 text-[11px]">
              <span className="flex items-center gap-1.5 font-medium text-slate-700">
                <AtSign className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                {t("mentionPopoverTitle")}
              </span>
              <span className="text-slate-400">{t("mentionHint")}</span>
            </div>
            <div className="max-h-56 overflow-y-auto py-1">
              {allMentionCandidates.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-slate-400">
                  {t("mentionEmptySession")}
                </div>
              ) : filteredMentions.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-slate-400">
                  {t("mentionNoMatch")}
                </div>
              ) : (
                filteredMentions.map((item, idx) => {
                  const isActive = idx === activeIndex;
                  const GroupIcon = item.group === "input" ? FolderInput : FileOutput;
                  return (
                    <button
                      key={item.path}
                      type="button"
                      role="option"
                      aria-selected={isActive}
                      data-testid="mention-option"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onMouseDown={(event) => {
                        event.preventDefault();
                        handleSelectMention(item);
                      }}
                      className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-[12.5px] transition cursor-pointer ${
                        isActive
                          ? "bg-emerald-50/90 text-emerald-950"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <GroupIcon
                          className={`h-3.5 w-3.5 shrink-0 ${
                            item.group === "input" ? "text-slate-500" : "text-emerald-700"
                          }`}
                          aria-hidden="true"
                        />
                        <div className="min-w-0">
                          <div className="truncate font-mono text-[12px] font-medium">
                            {item.name}
                          </div>
                          {item.path !== item.name ? (
                            <div className="truncate font-mono text-[10.5px] text-slate-400">
                              {item.path}
                            </div>
                          ) : null}
                        </div>
                      </div>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          item.group === "input"
                            ? "bg-stone-100 text-slate-600"
                            : "bg-emerald-100/80 text-emerald-800"
                        }`}
                      >
                        {item.group === "input"
                          ? t("mentionInputGroup")
                          : t("mentionArtifactGroup")}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>
        ) : null}

        {/* / Template Command Popover */}
        {isSlashOpen ? (
          <div
            data-testid="slash-template-popover"
            role="listbox"
            aria-label={t("slashPopoverTitle")}
            className="absolute bottom-full left-0 right-0 z-30 mb-2 overflow-hidden rounded-xl border border-[#E6E4DD] bg-white shadow-lg"
          >
            <div className="flex items-center justify-between border-b border-slate-100 bg-[#FAF9F6] px-3 py-1.5 text-[11px]">
              <span className="flex items-center gap-1.5 font-medium text-slate-700">
                <Slash className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                {t("slashPopoverTitle")}
              </span>
              <div className="flex items-center gap-2">
                <span className="hidden sm:inline text-slate-400">{t("slashHint")}</span>
                <button
                  type="button"
                  data-testid="template-create-toggle"
                  onClick={() => setIsCreatingTemplate((prev) => !prev)}
                  className="inline-flex items-center gap-1 rounded-md border border-[#E6E4DD] bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:border-emerald-600/40 hover:text-emerald-800 transition cursor-pointer"
                >
                  <Plus className="h-3 w-3" aria-hidden="true" />
                  <span>
                    {isCreatingTemplate ? t("slashCancelCreate") : t("slashNewTemplate")}
                  </span>
                </button>
              </div>
            </div>

            {isCreatingTemplate ? (
              <div
                data-testid="template-create-form"
                className="space-y-2 border-b border-slate-100 bg-[#FAF9F6]/60 p-3"
              >
                <input
                  type="text"
                  data-testid="template-title-input"
                  value={newTemplateTitle}
                  onChange={(event) => setNewTemplateTitle(event.target.value)}
                  placeholder={t("slashTitlePlaceholder")}
                  className="w-full rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[12px] text-slate-900 outline-none focus:border-emerald-600"
                />
                <textarea
                  data-testid="template-prompt-input"
                  rows={2}
                  value={newTemplatePrompt}
                  onChange={(event) => setNewTemplatePrompt(event.target.value)}
                  placeholder={t("slashPromptPlaceholder")}
                  className="w-full resize-none rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[12px] text-slate-900 outline-none focus:border-emerald-600"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setIsCreatingTemplate(false)}
                    className="rounded-md px-2.5 py-1 text-[11.5px] text-slate-500 hover:bg-slate-100 cursor-pointer"
                  >
                    {t("slashCancelCreate")}
                  </button>
                  <button
                    type="button"
                    data-testid="template-save-submit"
                    disabled={
                      isSavingTemplate ||
                      !newTemplateTitle.trim() ||
                      !newTemplatePrompt.trim()
                    }
                    onClick={() => void handleSaveNewTemplate()}
                    className="rounded-md bg-slate-900 px-3 py-1 text-[11.5px] font-medium text-white hover:bg-slate-800 disabled:opacity-50 cursor-pointer"
                  >
                    {t("slashSaveSubmit")}
                  </button>
                </div>
              </div>
            ) : null}

            <div className="max-h-60 overflow-y-auto py-1">
              {isLoadingTemplates && filteredTemplates.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-slate-400">
                  {t("slashLoading")}
                </div>
              ) : filteredTemplates.length === 0 ? (
                <div className="px-3 py-3 text-center text-[12px] text-slate-400">
                  {t("slashNoMatch")}
                </div>
              ) : (
                filteredTemplates.map((template, idx) => {
                  const isActive = idx === activeIndex;
                  return (
                    <div
                      key={template.id}
                      role="option"
                      aria-selected={isActive}
                      data-testid="slash-template-option"
                      onMouseEnter={() => setActiveIndex(idx)}
                      onMouseDown={(event) => {
                        if ((event.target as HTMLElement).closest("button[data-delete-template]")) {
                          return;
                        }
                        event.preventDefault();
                        handleSelectTemplate(template);
                      }}
                      className={`flex w-full items-start justify-between gap-2 px-3 py-2 text-left transition cursor-pointer ${
                        isActive
                          ? "bg-emerald-50/90 text-emerald-950"
                          : "text-slate-700 hover:bg-slate-50"
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-[12.5px] font-medium text-slate-900">
                            {template.title}
                          </span>
                          <span
                            className={`shrink-0 rounded-full px-1.5 py-0.25 text-[10px] font-medium ${
                              template.isBuiltin
                                ? "bg-stone-100 text-slate-500"
                                : "bg-emerald-100/80 text-emerald-800"
                            }`}
                          >
                            {template.isBuiltin
                              ? t("slashBuiltinBadge")
                              : t("slashCustomBadge")}
                          </span>
                        </div>
                        <p className="mt-0.5 line-clamp-1 text-[11px] text-slate-500">
                          {template.description || template.prompt}
                        </p>
                      </div>
                      {!template.isBuiltin ? (
                        <button
                          type="button"
                          data-delete-template="true"
                          data-testid="template-delete-btn"
                          aria-label={t("slashDeleteTemplateAria", { title: template.title })}
                          title={t("slashDeleteTemplateAria", { title: template.title })}
                          onClick={(event) => {
                            event.stopPropagation();
                            void deleteCustomTemplate(template.id);
                          }}
                          className="mt-0.5 shrink-0 rounded p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        ) : null}

        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={handleAttachmentChange}
          aria-label={t("uploadMessageAttachmentsAria")}
        />
        {artifactAnchors.length > 0 ? (
          <div
            data-testid="artifact-anchors-bar"
            className="flex flex-wrap items-center gap-1.5 px-3 pt-2.5 text-[11.5px]"
          >
            <span className="font-medium text-emerald-800/90 select-none">
              {t("artifactAnchorsLabel")}
            </span>
            {artifactAnchors.map((anchor) => (
              <span
                key={anchor.path}
                data-testid="artifact-anchor-chip"
                className="inline-flex max-w-[260px] items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50/80 pl-2 pr-1 py-0.5 text-[11px] font-medium text-emerald-900"
                title={anchor.path}
              >
                <FileText className="h-3 w-3 shrink-0 text-emerald-700" aria-hidden="true" />
                <span className="truncate font-mono">{anchor.name}</span>
                <button
                  type="button"
                  data-testid="remove-artifact-anchor"
                  aria-label={t("removeArtifactAnchorAria", { name: anchor.name })}
                  title={t("removeArtifactAnchorAria", { name: anchor.name })}
                  onClick={() => removeArtifactAnchor(anchor.path)}
                  className="rounded-full p-0.5 text-emerald-700/70 transition hover:bg-emerald-200/70 hover:text-emerald-950 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {artifactAnchors.length > 1 ? (
              <button
                type="button"
                data-testid="clear-artifact-anchors"
                onClick={clearArtifactAnchors}
                className="text-[11px] text-slate-400 hover:text-slate-700 underline-offset-2 hover:underline cursor-pointer"
              >
                {t("clearArtifactAnchors")}
              </button>
            ) : null}
          </div>
        ) : null}
        {pendingAttachments.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 p-3 pb-0 text-[12px] text-slate-600">
            <span className="font-medium text-slate-700">{t("pendingAttachments")}</span>
            {pendingAttachments.map((attachment) => (
              <span
                key={attachment}
                className="inline-flex max-w-[240px] items-center gap-1 rounded-md border border-[#E6E4DD] bg-[#FAF9F6] pl-2 pr-1 py-0.5 font-mono text-[11px] text-slate-600"
                title={attachment}
              >
                <span className="truncate">{attachment}</span>
                <button
                  type="button"
                  data-testid="remove-pending-attachment"
                  aria-label={t("removeAttachmentAria", { name: attachment })}
                  title={t("removeAttachmentAria", { name: attachment })}
                  onClick={() => removePendingMessageFile(attachment)}
                  className="rounded p-0.5 text-slate-400 transition hover:bg-stone-200/70 hover:text-slate-700 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        ) : null}
        <textarea
          ref={textareaRef}
          aria-label={t("inputAria")}
          value={draft}
          onChange={(event) => {
            historyBrowsingRef.current = false;
            const nextValue = event.target.value;
            setDismissedPopoverDraft(null);
            setDraft(nextValue);
            setCursorPos(event.target.selectionStart ?? nextValue.length);
          }}
          onClick={(event) => {
            setCursorPos(event.currentTarget.selectionStart ?? draft.length);
          }}
          onKeyUp={(event) => {
            if (
              event.key !== "ArrowUp" &&
              event.key !== "ArrowDown" &&
              event.key !== "Enter" &&
              event.key !== "Escape"
            ) {
              setCursorPos(event.currentTarget.selectionStart ?? draft.length);
            }
          }}
          onKeyDown={handleComposerKeyDown}
          placeholder={t("inputPlaceholder")}
          rows={1}
          className="w-full resize-none border-0 bg-transparent px-3.5 pt-3 pb-2 font-sans text-[14px] leading-relaxed text-slate-900 outline-none placeholder:text-slate-400 focus:ring-0 focus:outline-none"
          style={{ minHeight: "44px", maxHeight: "180px" }}
        />
        <div className="flex items-center justify-between border-t border-slate-100/90 px-2.5 py-1.5">
          <div className="flex items-center gap-2">
            <Button
              type="button"
              aria-label={t("attachFileAria")}
              className="h-8 w-8 px-0 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-md border-0 shadow-none bg-transparent"
              onClick={() => fileInputRef.current?.click()}
              title={t("attachFileTooltip")}
            >
              <Paperclip className="h-4 w-4" />
            </Button>
            <div
              role="group"
              aria-label={t("executionModeGroupAria")}
              data-testid="execution-mode-toggle"
              data-streaming={isStreaming ? "true" : "false"}
              className={`inline-flex items-center rounded-full border border-[#E6E4DD] bg-[#FAF9F6] p-0.5 text-[11.5px] transition-opacity ${
                isStreaming ? "opacity-50 hover:opacity-90" : ""
              }`}
            >
              <button
                type="button"
                data-testid="execution-mode-run"
                aria-pressed={executionMode === "run"}
                title={t("executionModeRunTooltip")}
                onClick={() => setExecutionMode("run")}
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-medium transition cursor-pointer ${
                  executionMode === "run"
                    ? "bg-white text-slate-900 shadow-2xs ring-1 ring-slate-200/80"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                <Play className="h-3 w-3" aria-hidden="true" />
                <span>{t("executionModeRun")}</span>
              </button>
              <button
                type="button"
                data-testid="execution-mode-plan"
                aria-pressed={executionMode === "plan"}
                title={t("executionModePlanTooltip")}
                onClick={() => setExecutionMode("plan")}
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-medium transition cursor-pointer ${
                  executionMode === "plan"
                    ? "bg-emerald-700 text-white shadow-2xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                <Compass className="h-3 w-3" aria-hidden="true" />
                <span>{t("executionModePlan")}</span>
              </button>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {isStopping ? (
              <span
                data-testid="composer-stopping-notice"
                className="text-[11px] font-medium text-amber-700"
              >
                {t("stoppingStatusNotice")}
              </span>
            ) : null}
            {isStreaming ? (
              <Button
                type="button"
                aria-label={t("cancelCurrentRunAria")}
                disabled={isStopping}
                className="h-8 rounded-lg !border-rose-600 !bg-rose-600 px-3.5 text-xs !text-white hover:!bg-rose-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-500 shadow-xs transition-colors disabled:opacity-75 disabled:cursor-wait"
                onClick={() => void stopStreaming()}
              >
                <Square className="h-3 w-3 fill-current" />
                <span className="ml-1.5 font-medium">
                  {isStopping ? t("stopping") : t("stop")}
                </span>
              </Button>
            ) : (
              <Button
                type="submit"
                className="h-8 rounded-lg !border-slate-900 !bg-slate-900 px-3.5 text-xs !text-white hover:!bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
              >
                <Send className="h-3.5 w-3.5" />
                <span className="ml-1">{t("send")}</span>
              </Button>
            )}
          </div>
        </div>
      </div>
    </form>
  );
}
