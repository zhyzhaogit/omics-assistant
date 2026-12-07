import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react';
import { useUiStore, type ToastVariant } from '../../store/uiStore';

const VARIANT_STYLES: Record<ToastVariant, string> = {
  success: 'border-emerald-200/90 bg-white/95 text-emerald-950 shadow-emerald-950/5',
  error: 'border-rose-200/90 bg-white/95 text-rose-950 shadow-rose-950/5',
  info: 'border-stone-200/90 bg-white/95 text-slate-900 shadow-slate-900/5',
};

function ToastIcon({ variant }: { variant: ToastVariant }) {
  if (variant === 'success') return <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />;
  if (variant === 'error') return <AlertCircle className="h-4 w-4 shrink-0 text-rose-600" />;
  return <Info className="h-4 w-4 shrink-0 text-slate-500" />;
}

export function ToastContainer() {
  const toasts = useUiStore((state) => state.toasts);
  const dismissToast = useUiStore((state) => state.dismissToast);

  if (toasts.length === 0) return null;

  return (
    <div
      data-testid="toast-container"
      aria-live="polite"
      className="pointer-events-none fixed bottom-5 right-5 z-50 flex max-w-sm flex-col gap-2"
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          role="status"
          className={`pointer-events-auto flex items-center gap-2.5 rounded-xl border px-3.5 py-2.5 text-[13px] font-medium shadow-lg backdrop-blur-sm transition-all ${VARIANT_STYLES[toast.variant]}`}
        >
          <ToastIcon variant={toast.variant} />
          <span className="min-w-0 flex-1 leading-snug">{toast.message}</span>
          <button
            type="button"
            aria-label="Close notification"
            onClick={() => dismissToast(toast.id)}
            className="rounded-md p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
