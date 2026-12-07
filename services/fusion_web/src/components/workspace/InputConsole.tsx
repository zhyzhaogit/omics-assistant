import { type ChangeEvent, type FormEvent, type KeyboardEvent, useEffect, useRef } from "react";
import {
  Compass,
  FileSearch,
  FileText,
  MessageSquare,
  PackageCheck,
  Paperclip,
  Play,
  SearchCheck,
  Send,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useI18n } from "../../i18n";

const ACTION_CHIPS = [
  { Icon: SearchCheck, label: "reviewResultsAction", prompt: "reviewResultsPrompt" },
  { Icon: PackageCheck, label: "organizeDeliveryAction", prompt: "organizeDeliveryPrompt" },
  { Icon: MessageSquare, label: "discussNextStepsAction", prompt: "discussNextStepsPrompt" },
] as const;

export function InputConsole() {
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const draft = useOmicsStore((state) => state.composerDraft);
  const pendingAttachments = useOmicsStore((state) => state.pendingMessageFiles);
  const removePendingMessageFile = useOmicsStore((state) => state.removePendingMessageFile);
  const artifactAnchors = useOmicsStore((state) => state.artifactAnchors);
  const inputFocusNonce = useOmicsStore((state) => state.inputFocusNonce);
  const removeArtifactAnchor = useOmicsStore((state) => state.removeArtifactAnchor);
  const clearArtifactAnchors = useOmicsStore((state) => state.clearArtifactAnchors);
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

  function handleActionChipClick(prompt: string) {
    historyBrowsingRef.current = false;
    setDraft(draft.trim() ? `${draft}\n\n${prompt}` : prompt);
    textareaRef.current?.focus();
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
      {/* Quick Start Onboarding Chips for empty session */}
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

      {/* Research Next Action Chips */}
      {messages.length > 0 && !isStreaming && (
        <div className="mb-2.5 flex flex-wrap items-center gap-1.5 overflow-x-auto text-[11.5px]">
          <span className="text-slate-400 text-[11px] mr-0.5 flex items-center gap-1 shrink-0 font-medium select-none">
            <Sparkles className="h-3 w-3 text-emerald-600" />
            {t("inputContinueActions")}
          </span>
          {ACTION_CHIPS.map(({ Icon, label, prompt }) => (
            <button
              key={label}
              type="button"
              onClick={() => handleActionChipClick(t(prompt))}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[#E6E4DD] bg-[#FAF9F6] px-2.5 py-1 text-slate-700 hover:border-emerald-600/40 hover:bg-emerald-50/60 hover:text-emerald-900 transition cursor-pointer active:scale-95"
            >
              <Icon className="h-3 w-3 text-slate-500" aria-hidden="true" />
              <span className="font-medium">{t(label)}</span>
            </button>
          ))}
        </div>
      )}

      <div className="relative flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs focus-within:border-slate-400 focus-within:ring-1 focus-within:ring-slate-400 transition">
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
            setDraft(event.target.value);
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
              className="inline-flex items-center rounded-full border border-[#E6E4DD] bg-[#FAF9F6] p-0.5 text-[11.5px]"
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
