import { type FormEvent, useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { useUiStore } from "../../store/uiStore";
import { useI18n } from "../../i18n";

export function ActionDialog() {
  const { t } = useI18n();
  const dialog = useUiStore((state) => state.dialog);
  const closeDialog = useUiStore((state) => state.closeDialog);
  const [inputValue, setInputValue] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!dialog) return;
    setInputValue(dialog.defaultValue ?? "");
    if (dialog.kind === "prompt") {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      });
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        closeDialog();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [dialog, closeDialog]);

  if (!dialog) return null;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!dialog) return;
    const active = dialog;
    closeDialog();
    active.onConfirm(active.kind === "prompt" ? inputValue : undefined);
  }

  return (
    <div
      data-testid="action-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="action-dialog-title"
      onClick={closeDialog}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-4 backdrop-blur-xs"
    >
      <form
        onSubmit={handleSubmit}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-sm rounded-2xl border border-[#E6E4DD] bg-white p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <h3 id="action-dialog-title" className="text-[15px] font-semibold text-slate-900">
            {dialog.title}
          </h3>
          <button
            type="button"
            aria-label={t("close")}
            onClick={closeDialog}
            className="rounded-md p-1 text-slate-400 transition hover:bg-[#F4F3EE] hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {dialog.message ? (
          <p className="mt-2 text-[13px] leading-relaxed text-slate-600">{dialog.message}</p>
        ) : null}
        {dialog.kind === "prompt" ? (
          <input
            ref={inputRef}
            type="text"
            data-testid="action-dialog-input"
            value={inputValue}
            onChange={(event) => setInputValue(event.target.value)}
            placeholder={dialog.placeholder}
            className="mt-3 w-full rounded-xl border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-[13.5px] text-slate-900 focus:border-emerald-600/60 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-600/15"
          />
        ) : null}
        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={closeDialog}
            className="rounded-lg border border-[#E6E4DD] bg-white px-3.5 py-1.5 text-[13px] font-medium text-slate-700 transition hover:bg-[#FAF9F6]"
          >
            {t("cancel")}
          </button>
          <button
            type="submit"
            data-testid="action-dialog-confirm"
            className={`rounded-lg px-3.5 py-1.5 text-[13px] font-medium text-white shadow-2xs transition ${
              dialog.destructive
                ? "bg-rose-600 hover:bg-rose-700"
                : "bg-slate-900 hover:bg-slate-800"
            }`}
          >
            {dialog.confirmLabel ?? t("confirm")}
          </button>
        </div>
      </form>
    </div>
  );
}
