import { type ChangeEvent, type FormEvent, type KeyboardEvent, useEffect, useRef } from "react";
import { Loader2, Paperclip, Send } from "lucide-react";
import { Button } from "../ui/button";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";

export function InputConsole() {
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const draft = useBiomniStore((state) => state.composerDraft);
  const pendingAttachments = useBiomniStore((state) => state.pendingMessageFiles);
  const setDraft = useBiomniStore((state) => state.setComposerDraft);
  const submitMessage = useBiomniStore((state) => state.submitMessage);
  const uploadCloudFiles = useBiomniStore((state) => state.uploadCloudFiles);
  const recallPreviousComposerHistory = useBiomniStore(
    (state) => state.recallPreviousComposerHistory,
  );
  const recallNextComposerHistory = useBiomniStore(
    (state) => state.recallNextComposerHistory,
  );
  const composerHistory = useBiomniStore((state) => state.composerHistory);
  const isBrowsingComposerHistory = useBiomniStore(
    (state) => state.composerHistoryCursor !== null,
  );
  const isStreaming = useBiomniStore((state) => state.isStreaming);

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    const nextHeight = Math.min(Math.max(textarea.scrollHeight, 44), 180);
    textarea.style.height = `${nextHeight}px`;
  }, [draft]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitMessage(draft);
  }

  function handleAttachmentChange(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) void uploadCloudFiles(files);
    event.target.value = "";
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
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
      <div className="relative flex flex-col rounded-xl border border-slate-200 bg-white shadow-xs focus-within:border-slate-400 focus-within:ring-1 focus-within:ring-slate-400 transition">
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={handleAttachmentChange}
          aria-label={t("uploadMessageAttachmentsAria")}
        />
        {pendingAttachments.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2 p-3 pb-0 text-[12px] text-slate-600">
            <span className="font-medium text-slate-700">{t("pendingAttachments")}</span>
            {pendingAttachments.map((attachment) => (
              <span
                key={attachment}
                className="max-w-[220px] truncate rounded border border-slate-200 bg-slate-50 px-2 py-1 font-mono text-[11px] text-slate-600"
                title={attachment}
              >
                {attachment}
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
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              aria-label={t("attachFileAria")}
              className="h-8 w-8 px-0 text-slate-500 hover:text-slate-800 hover:bg-slate-100 rounded-md border-0 shadow-none bg-transparent"
              onClick={() => fileInputRef.current?.click()}
            >
              <Paperclip className="h-4 w-4" />
            </Button>
          </div>
          <Button
            type="submit"
            className="h-8 rounded-lg !border-slate-900 !bg-slate-900 px-3.5 text-xs !text-white hover:!bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
          >
            {isStreaming ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Send className="h-3.5 w-3.5" />
            )}
            <span className="ml-1">{t("send")}</span>
          </Button>
        </div>
      </div>
    </form>
  );
}
