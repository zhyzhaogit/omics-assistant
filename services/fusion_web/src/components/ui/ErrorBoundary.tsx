import { Component, type ErrorInfo, type ReactNode } from 'react';
import { translate } from '../../i18n';
import { useOmicsStore } from '../../store/useOmicsStore';

interface ErrorBoundaryProps {
  children: ReactNode;
  fallback?: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('[ErrorBoundary]', error, info.componentStack);
  }

  private handleReset = (): void => {
    this.setState({ hasError: false, error: null });
  };

  private handleReload = (): void => {
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) return this.props.fallback;
      const locale = useOmicsStore.getState().locale;
      const t = (key: Parameters<typeof translate>[1]) => translate(locale, key);
      return (
        <div className="flex h-screen w-full flex-col items-center justify-center bg-slate-50 p-8 text-center">
          <div className="max-w-md space-y-4">
            <h1 className="text-lg font-semibold text-slate-900">{t('errorBoundaryTitle')}</h1>
            <p className="text-sm text-slate-600">
              {t('errorBoundaryDesc')}
            </p>
            {this.state.error && (
              <pre className="mx-auto max-h-32 max-w-full overflow-auto rounded border border-slate-200 bg-white p-3 text-left text-xs font-mono text-red-800">
                {this.state.error.message}
              </pre>
            )}
            <div className="flex justify-center gap-3">
              <button
                onClick={this.handleReset}
                className="rounded border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50"
              >
                {t('errorBoundaryReset')}
              </button>
              <button
                onClick={this.handleReload}
                className="rounded bg-slate-700 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-800"
              >
                {t('errorBoundaryReload')}
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
