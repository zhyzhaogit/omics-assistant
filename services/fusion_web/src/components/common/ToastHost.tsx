import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';
import { useUiStore, type ToastVariant } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { cn } from '../../lib/utils';

const VARIANT_ACCENT: Record<ToastVariant, string> = {
  success: 'border-l-[3px] border-l-emerald-600 dark:border-l-emerald-400',
  error: 'border-l-[3px] border-l-destructive',
  info: 'border-l-[3px] border-l-primary',
};

function ToastIcon({ variant }: { variant: ToastVariant }) {
  if (variant === 'success') {
    return <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700 dark:text-emerald-400" />;
  }
  if (variant === 'error') {
    return <AlertCircle className="h-4 w-4 shrink-0 text-destructive" />;
  }
  return <Info className="h-4 w-4 shrink-0 text-muted-foreground" />;
}

export function ToastHost() {
  const { t } = useI18n();
  const toasts = useUiStore((state) => state.toasts);
  const dismissToast = useUiStore((state) => state.dismissToast);

  if (toasts.length === 0) return null;

  return (
    <div
      data-testid="toast-container"
      aria-live="polite"
      className="pointer-events-none fixed bottom-4 right-4 z-[120] flex max-w-sm flex-col gap-2"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          role="status"
          className={cn(
            'biomni-box pointer-events-auto flex items-center gap-2.5 rounded-lg bg-popover px-3.5 py-2.5 text-[13px] text-popover-foreground shadow-lg transition-all',
            VARIANT_ACCENT[toast.variant],
          )}
        >
          <ToastIcon variant={toast.variant} />
          <span className="min-w-0 flex-1 leading-snug">{toast.message}</span>
          <button
            type="button"
            aria-label={t('dismissNotificationAria')}
            onClick={() => dismissToast(toast.id)}
            className="rounded p-0.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
