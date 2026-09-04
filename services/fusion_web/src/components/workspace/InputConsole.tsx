import { type ChangeEvent, type FormEvent, type KeyboardEvent, useRef } from "react";
import { Loader2, Paperclip, Send } from "lucide-react";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { useBiomniStore } from "../../store/useBiomniStore";
import { useI18n } from "../../i18n";
export function InputConsole() {
  const { t } = useI18n();
  const historyBrowsingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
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
          event.currentTarget.selectionEnd === 0))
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
          event.currentTarget.selectionEnd === event.currentTarget.value.length))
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
      <div className="relative w-full">
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          onChange={handleAttachmentChange}
          aria-label={t("uploadMessageAttachmentsAria")}
        />
        {pendingAttachments.length > 0 ? (
          <div className="mb-2 flex flex-wrap items-center gap-2 text-[12px] text-slate-600">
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
        <Input
          aria-label={t("inputAria")}
          value={draft}
          onChange={(event) => {
            historyBrowsingRef.current = false;
            setDraft(event.target.value);
          }}
          onKeyDown={handleComposerKeyDown}
          placeholder={t("inputPlaceholder")}
        />
        <div className="absolute bottom-2 right-2 flex items-center gap-1">
          <Button
            type="button"
            aria-label={t("attachFileAria")}
            className="h-8 w-8 px-0"
              onClick={() => fileInputRef.current?.click()}
          >
            <Paperclip className="h-4 w-4" />
          </Button>
          <Button
            type="submit"
            className="h-9 rounded-lg !border-slate-900 !bg-slate-900 px-4 !text-white hover:!bg-slate-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-500"
            >
            {isStreaming ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Send className="h-4 w-4" />
            )}
            {t("send")}
          </Button>
        </div>
      </div>
    </form>
  );
}
