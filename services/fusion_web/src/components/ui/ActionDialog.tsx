import { type FormEvent, useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

export function ActionDialog() {
  const { t } = useI18n();
  const dialog = useUiStore((state) => state.dialog);
  const closeDialog = useUiStore((state) => state.closeDialog);
  const [inputValue, setInputValue] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!dialog) return;
    setInputValue(dialog.defaultValue ?? '');
    if (dialog.kind === 'prompt') {
      window.requestAnimationFrame(() => {
        inputRef.current?.focus();
        inputRef.current?.select();
      });
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.stopPropagation();
        closeDialog();
      }
    }
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [dialog, closeDialog]);

  if (!dialog) return null;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!dialog) return;
    const active = dialog;
    closeDialog();
    active.onConfirm(active.kind === 'prompt' ? inputValue : undefined);
  }

  return (
    <div
      data-testid="action-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="action-dialog-title"
      onClick={closeDialog}
      className="fixed inset-0 z-[130] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
    >
      <form
        onSubmit={handleSubmit}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-sm rounded-2xl border border-border bg-popover p-5 text-popover-foreground shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <h3
            id="action-dialog-title"
            className="font-serif text-[19px] leading-snug text-foreground"
          >
            {dialog.title}
          </h3>
          <button
            type="button"
            aria-label={t('close')}
            onClick={closeDialog}
            className="rounded-md p-1 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {dialog.message ? (
          <p className="mt-2 text-[13px] leading-relaxed text-muted-foreground">{dialog.message}</p>
        ) : null}
        {dialog.kind === 'prompt' ? (
          <input
            ref={inputRef}
            type="text"
            data-testid="action-dialog-input"
            value={inputValue}
            onChange={(event) => setInputValue(event.target.value)}
            placeholder={dialog.placeholder}
            className="mt-3 h-9 w-full rounded-lg border border-border/35 bg-background px-3 text-[13.5px] text-foreground placeholder:text-muted-foreground focus:border-border focus:outline-none focus:ring-2 focus:ring-ring/35"
          />
        ) : null}
        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={closeDialog}
            className="rounded-lg border border-border/30 bg-card px-3.5 py-1.5 text-[13px] font-medium text-foreground transition hover:bg-sidebar-accent"
          >
            {t('cancel')}
          </button>
          <button
            type="submit"
            data-testid="action-dialog-confirm"
            className={cn(
              'rounded-lg border px-3.5 py-1.5 text-[13px] font-medium transition',
              dialog.destructive
                ? 'border-destructive bg-destructive text-destructive-foreground hover:brightness-95'
                : 'border-border bg-primary text-primary-foreground hover:brightness-95',
            )}
          >
            {dialog.confirmLabel ?? t('confirm')}
          </button>
        </div>
      </form>
    </div>
  );
}
