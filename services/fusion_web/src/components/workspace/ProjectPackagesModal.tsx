import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertCircle,
  CheckCircle2,
  HardDrive,
  Loader2,
  Package,
  RefreshCw,
  Trash2,
  X,
} from 'lucide-react';
import {
  type ApiProjectPackageInstallResult,
  type ApiProjectPackages,
  type ProjectEcosystemPackages,
  fusionClient,
} from '../../api/fusionClient';
import type { PackageEcosystem, PackageSource } from '../../domain/agentEvents';
import { type I18nKey, useI18n } from '../../i18n';
import { useOmicsStore } from '../../store/useOmicsStore';

export interface ProjectPackagesModalProps {
  open: boolean;
  onClose: () => void;
}

type ResetTarget = 'python' | 'r' | 'all';

const MAX_PACKAGES_PER_REQUEST = 20;
const PYTHON_SPEC_REGEX =
  /^[A-Za-z0-9][A-Za-z0-9._-]{0,100}(\[[A-Za-z0-9._,-]{1,64}\])?(([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40}(,([<>!=~]{1,2}|===)[A-Za-z0-9.*+_!-]{1,40})*)?$/;
const R_PACKAGE_REGEX = /^[A-Za-z][A-Za-z0-9.]{0,99}$/;
const URL_SCHEME_REGEX = /^(https?:|git\+|file:)|:\/\//i;

export function formatDiskBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function splitPackageSpecs(raw: string): string[] {
  const result: string[] = [];
  for (const line of raw.split(/\r?\n/)) {
    let current = '';
    let bracketDepth = 0;
    for (let i = 0; i < line.length; i += 1) {
      const ch = line[i];
      if (ch === '[') {
        bracketDepth += 1;
        current += ch;
        continue;
      }
      if (ch === ']') {
        bracketDepth = Math.max(0, bracketDepth - 1);
        current += ch;
        continue;
      }
      if (ch === ',' && bracketDepth === 0) {
        const rest = line.slice(i + 1).trimStart();
        if (/^[<>!=~]/.test(rest)) {
          current += ch;
          continue;
        }
        const trimmed = current.trim();
        if (trimmed) result.push(trimmed);
        current = '';
        continue;
      }
      current += ch;
    }
    const trimmed = current.trim();
    if (trimmed) result.push(trimmed);
  }
  return result;
}

export function validatePackageSpecs(
  raw: string,
  ecosystem: PackageEcosystem,
): { specs: string[]; error: { key: I18nKey; values?: Record<string, string | number> } | null } {
  const specs = splitPackageSpecs(raw);
  if (specs.length === 0) {
    return { specs: [], error: { key: 'pkgValidationEmpty' } };
  }
  if (specs.length > MAX_PACKAGES_PER_REQUEST) {
    return {
      specs: [],
      error: { key: 'pkgValidationTooMany', values: { count: specs.length } },
    };
  }
  const regex = ecosystem === 'r' ? R_PACKAGE_REGEX : PYTHON_SPEC_REGEX;
  const ecosystemLabel = ecosystem === 'r' ? 'R' : 'Python';
  for (const spec of specs) {
    if (spec.startsWith('-')) {
      return { specs: [], error: { key: 'pkgValidationFlag', values: { spec } } };
    }
    if (URL_SCHEME_REGEX.test(spec)) {
      return { specs: [], error: { key: 'pkgValidationUrl', values: { spec } } };
    }
    if (!regex.test(spec)) {
      return {
        specs: [],
        error: {
          key: 'pkgValidationInvalid',
          values: { ecosystem: ecosystemLabel, spec },
        },
      };
    }
  }
  return { specs, error: null };
}

function errorMessageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function EcosystemTable({
  heading,
  ecosystemLabel,
  data,
  testId,
}: {
  heading: string;
  ecosystemLabel: string;
  data: ProjectEcosystemPackages | undefined;
  testId: string;
}) {
  const { t } = useI18n();
  const packages = data?.packages ?? [];
  const requestedSet = new Set((data?.requested ?? []).map((item) => item.toLowerCase()));

  return (
    <section
      data-testid={testId}
      className="overflow-hidden rounded-xl border border-border/25 bg-card"
    >
      <div className="flex items-center justify-between gap-2 border-b border-border/20 bg-sidebar/60 px-3 py-2">
        <div className="flex min-w-0 items-center gap-2">
          <h4 className="text-[12.5px] font-semibold text-foreground">{heading}</h4>
          <span className="rounded-full bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground">
            {packages.length}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {data ? (
            <>
              <span className="rounded-full border border-border/25 bg-background px-2 py-0.5 font-mono text-[10px] text-muted-foreground">
                {t('pkgGenerationBadge', { gen: data.generation })}
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                  data.ready
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200'
                    : 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-200'
                }`}
              >
                {data.ready ? t('pkgReadyBadge') : t('pkgNotReadyBadge')}
              </span>
            </>
          ) : null}
        </div>
      </div>

      {packages.length === 0 ? (
        <p className="px-3 py-3 text-[12px] text-muted-foreground">
          {t('pkgEmptyEcosystem', { ecosystem: ecosystemLabel })}
        </p>
      ) : (
        <div className="max-h-44 overflow-y-auto">
          <table className="w-full text-left text-[12px]">
            <thead className="sticky top-0 border-b border-border/15 bg-card text-[10.5px] uppercase tracking-wide text-muted-foreground">
              <tr>
                <th className="px-3 py-1.5 font-medium">{t('pkgColName')}</th>
                <th className="px-3 py-1.5 font-medium">{t('pkgColVersion')}</th>
                <th className="px-3 py-1.5 text-right font-medium">{t('pkgColType')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/10">
              {packages.map((pkg) => {
                const isRequested =
                  pkg.requested === true || requestedSet.has(pkg.name.toLowerCase());
                return (
                  <tr key={`${ecosystemLabel}:${pkg.name}:${pkg.version}`}>
                    <td className="px-3 py-1.5 font-mono font-medium text-foreground">
                      {pkg.name}
                    </td>
                    <td className="px-3 py-1.5 font-mono text-muted-foreground">
                      {pkg.version}
                    </td>
                    <td className="px-3 py-1.5 text-right">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                          isRequested
                            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-200'
                            : 'border-transparent bg-muted text-muted-foreground'
                        }`}
                      >
                        {isRequested ? t('pkgBadgeRequested') : t('pkgBadgeTransitive')}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function ProjectPackagesModal({ open, onClose }: ProjectPackagesModalProps) {
  const { t } = useI18n();
  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const projects = useOmicsStore((state) => state.projects);
  const activeProject = projects.find((project) => project.id === activeProjectId);

  const [packagesData, setPackagesData] = useState<ApiProjectPackages | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [ecosystem, setEcosystem] = useState<PackageEcosystem>('python');
  const [source, setSource] = useState<'' | PackageSource>('');
  const [packageInput, setPackageInput] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [isInstalling, setIsInstalling] = useState(false);
  const [installResult, setInstallResult] =
    useState<ApiProjectPackageInstallResult | null>(null);
  const [installRequestError, setInstallRequestError] = useState<string | null>(null);
  const [liveLogStdout, setLiveLogStdout] = useState('');
  const [liveLogStderr, setLiveLogStderr] = useState('');
  const installAbortRef = useRef<AbortController | null>(null);
  const liveLogRef = useRef<HTMLPreElement | null>(null);

  const [pendingReset, setPendingReset] = useState<ResetTarget | null>(null);
  const [isResetting, setIsResetting] = useState(false);
  const [resetNotice, setResetNotice] = useState<{
    kind: 'success' | 'error';
    text: string;
  } | null>(null);

  const loadPackages = useCallback(async () => {
    if (!activeProjectId) {
      setPackagesData(null);
      setLoadError(null);
      return;
    }
    setIsLoading(true);
    setLoadError(null);
    try {
      const data = await fusionClient.getProjectPackages(activeProjectId);
      setPackagesData(data);
    } catch (error) {
      setLoadError(t('pkgLoadFailed', { message: errorMessageOf(error) }));
    } finally {
      setIsLoading(false);
    }
  }, [activeProjectId, t]);

  useEffect(() => {
    if (!open) {
      installAbortRef.current?.abort();
      installAbortRef.current = null;
      return;
    }
    setValidationError(null);
    setInstallResult(null);
    setInstallRequestError(null);
    setLiveLogStdout('');
    setLiveLogStderr('');
    setPendingReset(null);
    setResetNotice(null);
    void loadPackages();
    return () => {
      installAbortRef.current?.abort();
      installAbortRef.current = null;
    };
  }, [open, loadPackages]);

  useEffect(() => {
    if (liveLogRef.current) {
      liveLogRef.current.scrollTop = liveLogRef.current.scrollHeight;
    }
  }, [liveLogStdout, liveLogStderr]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleEcosystemChange = (next: PackageEcosystem) => {
    setEcosystem(next);
    setSource('');
    setValidationError(null);
  };

  const handleInstall = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!activeProjectId || isInstalling) return;
    setInstallRequestError(null);
    setInstallResult(null);
    setLiveLogStdout('');
    setLiveLogStderr('');
    setResetNotice(null);
    const { specs, error } = validatePackageSpecs(packageInput, ecosystem);
    if (error) {
      setValidationError(t(error.key, error.values));
      return;
    }
    setValidationError(null);
    setIsInstalling(true);
    const abortController = new AbortController();
    installAbortRef.current = abortController;
    let completedResult: ApiProjectPackageInstallResult | null = null;
    let streamError: string | null = null;
    try {
      await fusionClient.streamInstallProjectPackages(
        activeProjectId,
        {
          ecosystem,
          packages: specs,
          source: source || undefined,
        },
        {
          signal: abortController.signal,
          onEvent: (evt) => {
            if (evt.type === 'install_stdout' && evt.content) {
              setLiveLogStdout((prev) => prev + evt.content);
            } else if (evt.type === 'install_stderr' && evt.content) {
              setLiveLogStderr((prev) => prev + evt.content);
            } else if (evt.type === 'install_completed' && evt.metadata) {
              completedResult = evt.metadata as unknown as ApiProjectPackageInstallResult;
              setInstallResult(completedResult);
            } else if (evt.type === 'error') {
              streamError = evt.content || 'Package installation failed.';
            }
          },
        },
      );
      if (completedResult && (completedResult as ApiProjectPackageInstallResult).ok) {
        setPackageInput('');
      }
      if (streamError) {
        setInstallRequestError(streamError);
      }
      await loadPackages();
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        return;
      }
      setInstallRequestError(errorMessageOf(err));
    } finally {
      if (installAbortRef.current === abortController) {
        installAbortRef.current = null;
      }
      setIsInstalling(false);
    }
  };

  const handleConfirmReset = async () => {
    if (!activeProjectId || !pendingReset || isResetting) return;
    const target = pendingReset;
    setIsResetting(true);
    setResetNotice(null);
    setInstallResult(null);
    setInstallRequestError(null);
    try {
      const result = await fusionClient.resetProjectPackages(activeProjectId, target);
      const targetLabel =
        target === 'all' ? 'Python & R' : target === 'r' ? 'R' : 'Python';
      setResetNotice({
        kind: 'success',
        text: t('pkgResetSuccess', {
          target: targetLabel,
          workers: result.workers_recycled,
        }),
      });
      setPendingReset(null);
      await loadPackages();
    } catch (error) {
      setResetNotice({
        kind: 'error',
        text: t('pkgResetFailed', { message: errorMessageOf(error) }),
      });
      setPendingReset(null);
    } finally {
      setIsResetting(false);
    }
  };

  const diskBytes = packagesData?.disk_bytes ?? 0;
  const diskLimitBytes = packagesData?.disk_limit_bytes ?? 0;
  const diskPercent =
    diskLimitBytes > 0 ? Math.min(100, Math.round((diskBytes / diskLimitBytes) * 100)) : 0;
  const diskBarColor =
    diskPercent >= 90
      ? 'bg-destructive'
      : diskPercent >= 75
        ? 'bg-amber-500'
        : 'bg-primary';

  const resetTargetLabel =
    pendingReset === 'all' ? 'Python & R' : pendingReset === 'r' ? 'R' : 'Python';

  const modalContent = (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t('pkgModalTitle')}
      data-testid="project-packages-modal"
      className="fixed inset-0 z-50 flex items-center justify-center bg-foreground/35 p-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="biomni-box flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-background shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-border/20 bg-card px-5 py-3.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-border/30 bg-primary text-primary-foreground">
              <Package className="h-4 w-4" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h3 className="truncate font-serif text-[17px] font-medium leading-tight text-foreground">
                  {t('pkgModalTitle')}
                </h3>
                {activeProjectId ? (
                  <span className="hidden truncate rounded border border-border/20 bg-muted px-1.5 py-0.5 font-mono text-[10.5px] text-muted-foreground sm:inline">
                    {packagesData?.env_id ?? activeProjectId}
                  </span>
                ) : null}
              </div>
              <p className="truncate text-[11.5px] text-muted-foreground">
                {activeProject?.title
                  ? `${activeProject.title} · ${t('pkgModalSubtitle')}`
                  : t('pkgModalSubtitle')}
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              data-testid="pkg-refresh-btn"
              disabled={!activeProjectId || isLoading}
              aria-label={t('pkgRefresh')}
              onClick={() => void loadPackages()}
              className="inline-flex h-8 items-center justify-center gap-1.5 rounded-lg border border-border/30 bg-card px-2.5 text-[12px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:cursor-not-allowed disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isLoading ? 'animate-spin text-primary-text' : ''}`}
                aria-hidden="true"
              />
              <span>{t('pkgRefresh')}</span>
            </button>
            <button
              type="button"
              aria-label={t('close')}
              onClick={onClose}
              className="flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {!activeProjectId ? (
            <div className="rounded-xl border border-border/25 bg-card px-4 py-6 text-center text-[13px] text-muted-foreground">
              {t('pkgModalNoProject')}
            </div>
          ) : (
            <>
              {loadError ? (
                <div
                  role="alert"
                  data-testid="pkg-load-error"
                  className="flex items-start gap-2 rounded-xl border border-destructive/40 bg-destructive/10 px-3 py-2 text-[12px] text-destructive"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{loadError}</span>
                </div>
              ) : null}

              {/* Disk usage bar */}
              <section
                data-testid="pkg-disk-usage"
                className="rounded-xl border border-border/25 bg-card px-4 py-3"
              >
                <div className="mb-1.5 flex items-center justify-between gap-2 text-[12px]">
                  <div className="flex items-center gap-1.5 font-medium text-foreground">
                    <HardDrive className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>{t('pkgDiskUsageLabel')}</span>
                  </div>
                  <span className="font-mono text-[11.5px] text-muted-foreground">
                    {formatDiskBytes(diskBytes)} / {formatDiskBytes(diskLimitBytes)} ({diskPercent}%)
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                  <div
                    role="progressbar"
                    aria-valuenow={diskPercent}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    className={`h-full rounded-full transition-all duration-300 ${diskBarColor}`}
                    style={{ width: `${diskPercent}%` }}
                  />
                </div>
              </section>

              {/* Install form */}
              <form
                data-testid="pkg-install-form"
                onSubmit={(event) => void handleInstall(event)}
                className="space-y-3 rounded-xl border border-border/25 bg-card p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-[12.5px] font-semibold text-foreground">
                    {t('pkgInstallHeading')}
                  </h4>
                  <div className="flex flex-wrap items-center gap-2">
                    <div
                      role="group"
                      aria-label={t('pkgEcosystemLabel')}
                      className="inline-flex rounded-lg border border-border/25 bg-muted p-0.5"
                    >
                      {(['python', 'r'] as const).map((eco) => (
                        <button
                          key={eco}
                          type="button"
                          data-testid={`pkg-eco-${eco}`}
                          aria-pressed={ecosystem === eco}
                          onClick={() => handleEcosystemChange(eco)}
                          className={`cursor-pointer rounded-md px-2.5 py-1 text-[11.5px] font-medium transition ${
                            ecosystem === eco
                              ? 'border border-border/30 bg-primary text-primary-foreground'
                              : 'text-muted-foreground hover:text-foreground'
                          }`}
                        >
                          {eco === 'r' ? 'R' : 'Python'}
                        </button>
                      ))}
                    </div>

                    <select
                      aria-label={t('pkgSourceLabel')}
                      data-testid="pkg-source-select"
                      value={source}
                      onChange={(event) =>
                        setSource(event.target.value as '' | PackageSource)
                      }
                      className="h-7 rounded-lg border border-border/30 bg-background px-2 text-[11.5px] text-foreground focus:border-border focus:outline-none focus:ring-1 focus:ring-ring"
                    >
                      <option value="">
                        {ecosystem === 'r' ? t('pkgSourceAutoR') : t('pkgSourceAutoPython')}
                      </option>
                      {ecosystem === 'r' ? (
                        <>
                          <option value="cran">CRAN</option>
                          <option value="bioconductor">Bioconductor</option>
                        </>
                      ) : (
                        <option value="pypi">PyPI</option>
                      )}
                    </select>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor="project-packages-input"
                    className="block text-[11.5px] font-medium text-foreground"
                  >
                    {t('pkgInputLabel')}
                  </label>
                  <textarea
                    id="project-packages-input"
                    data-testid="pkg-input"
                    rows={2}
                    value={packageInput}
                    disabled={isInstalling}
                    onChange={(event) => {
                      setPackageInput(event.target.value);
                      if (validationError) setValidationError(null);
                    }}
                    placeholder={t('pkgInputPlaceholder')}
                    className="w-full rounded-lg border border-border/30 bg-muted px-3 py-2 font-mono text-[12px] text-foreground placeholder:text-muted-foreground focus:border-border focus:bg-background focus:outline-none focus:ring-1 focus:ring-ring"
                  />
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] text-muted-foreground">{t('pkgInputHint')}</span>
                    <button
                      type="submit"
                      data-testid="pkg-install-btn"
                      disabled={isInstalling}
                      className="inline-flex h-8 shrink-0 items-center justify-center rounded-lg border border-border bg-primary px-3.5 text-xs font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {isInstalling ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                      ) : (
                        <Package className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span className="ml-1">
                        {isInstalling ? t('pkgInstallingBtn') : t('pkgInstallBtn')}
                      </span>
                    </button>
                  </div>
                </div>

                {validationError ? (
                  <p
                    role="alert"
                    data-testid="pkg-validation-error"
                    className="flex items-center gap-1.5 text-[12px] text-destructive"
                  >
                    <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{validationError}</span>
                  </p>
                ) : null}

                {installRequestError ? (
                  <div
                    role="alert"
                    data-testid="pkg-install-request-error"
                    className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-[12px] text-destructive"
                  >
                    <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span>{installRequestError}</span>
                  </div>
                ) : null}

                {isInstalling && (liveLogStdout || liveLogStderr) ? (
                  <div
                    data-testid="pkg-live-log-panel"
                    className="rounded-lg border border-border/30 bg-muted px-3 py-2 text-[11.5px] text-foreground"
                  >
                    <div className="mb-1.5 flex items-center justify-between gap-2 text-[11px]">
                      <span className="font-medium text-primary-text">{t('pkgLiveLogTitle')}</span>
                      <span className="flex items-center gap-1.5 text-muted-foreground">
                        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                        {t('pkgLiveLogStreaming')}
                      </span>
                    </div>
                    <pre
                      ref={liveLogRef}
                      data-testid="pkg-live-log-output"
                      className="max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed"
                    >
                      {liveLogStdout}
                      {liveLogStderr ? (
                        <span className="text-destructive">{liveLogStderr}</span>
                      ) : null}
                    </pre>
                  </div>
                ) : null}

                {installResult ? (
                  <div
                    data-testid="pkg-install-result"
                    className={`rounded-lg border px-3 py-2.5 text-[12px] ${
                      installResult.ok
                        ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200'
                        : 'border-destructive/40 bg-destructive/10 text-destructive'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-medium">
                        {installResult.ok ? (
                          <CheckCircle2
                            className="h-4 w-4 text-emerald-700 dark:text-emerald-300"
                            aria-hidden="true"
                          />
                        ) : (
                          <AlertCircle className="h-4 w-4" aria-hidden="true" />
                        )}
                        <span>
                          {installResult.ok
                            ? t('pkgInstallOk')
                            : installResult.timed_out
                              ? t('pkgInstallTimedOut')
                              : t('pkgInstallFailed')}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] opacity-80">
                        {t('pkgInstallMeta', {
                          duration: installResult.duration_seconds.toFixed(1),
                          workers: installResult.workers_recycled,
                        })}
                      </span>
                    </div>
                    {installResult.error ? (
                      <p className="mt-1 font-mono text-[11.5px]">{installResult.error}</p>
                    ) : null}
                    {installResult.stdout || installResult.stderr ? (
                      <details
                        open={!installResult.ok}
                        data-testid="pkg-install-logs"
                        className="mt-2 rounded-md border border-border/20 bg-card text-foreground"
                      >
                        <summary className="cursor-pointer select-none px-2.5 py-1.5 text-[11.5px] font-medium text-foreground">
                          {t('pkgLogOutput')}
                        </summary>
                        <div className="space-y-2 border-t border-border/15 px-2.5 py-2">
                          {installResult.stdout ? (
                            <div>
                              <div className="mb-0.5 text-[10.5px] font-semibold uppercase text-muted-foreground">
                                {t('pkgStdoutLabel')}
                              </div>
                              <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 font-mono text-[11px] text-foreground">
                                {installResult.stdout}
                              </pre>
                            </div>
                          ) : null}
                          {installResult.stderr ? (
                            <div>
                              <div className="mb-0.5 text-[10.5px] font-semibold uppercase text-destructive">
                                {t('pkgStderrLabel')}
                              </div>
                              <pre className="max-h-36 overflow-auto whitespace-pre-wrap break-words rounded bg-destructive/10 p-2 font-mono text-[11px] text-destructive">
                                {installResult.stderr}
                              </pre>
                            </div>
                          ) : null}
                        </div>
                      </details>
                    ) : null}
                  </div>
                ) : null}
              </form>

              {/* Installed packages tables */}
              {isLoading && !packagesData ? (
                <div className="flex items-center justify-center gap-2 rounded-xl border border-border/25 bg-card py-8 text-[12.5px] text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin text-primary-text" aria-hidden="true" />
                  <span>{t('pkgLoading')}</span>
                </div>
              ) : (
                <div className="space-y-3">
                  <EcosystemTable
                    heading={t('pkgPythonHeading')}
                    ecosystemLabel="Python"
                    data={packagesData?.python}
                    testId="pkg-python-section"
                  />
                  <EcosystemTable
                    heading={t('pkgRHeading')}
                    ecosystemLabel="R"
                    data={packagesData?.r}
                    testId="pkg-r-section"
                  />
                </div>
              )}

              {/* Reset overlay controls */}
              <section
                data-testid="pkg-reset-section"
                className="space-y-2.5 rounded-xl border border-border/25 bg-card px-4 py-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[12px] font-semibold text-foreground">
                    {t('pkgResetHeading')}
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      data-testid="pkg-reset-python-btn"
                      disabled={isResetting || isInstalling}
                      onClick={() => setPendingReset('python')}
                      className="inline-flex h-7 items-center gap-1 rounded-lg border border-border/30 bg-card px-2.5 text-[11.5px] font-medium text-foreground transition hover:border-destructive/40 hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      <span>{t('pkgResetPython')}</span>
                    </button>
                    <button
                      type="button"
                      data-testid="pkg-reset-r-btn"
                      disabled={isResetting || isInstalling}
                      onClick={() => setPendingReset('r')}
                      className="inline-flex h-7 items-center gap-1 rounded-lg border border-border/30 bg-card px-2.5 text-[11.5px] font-medium text-foreground transition hover:border-destructive/40 hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      <span>{t('pkgResetR')}</span>
                    </button>
                    <button
                      type="button"
                      data-testid="pkg-reset-all-btn"
                      disabled={isResetting || isInstalling}
                      onClick={() => setPendingReset('all')}
                      className="inline-flex h-7 items-center gap-1 rounded-lg border border-destructive/40 bg-card px-2.5 text-[11.5px] font-medium text-destructive transition hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      <span>{t('pkgResetAll')}</span>
                    </button>
                  </div>
                </div>

                {pendingReset ? (
                  <div
                    data-testid="pkg-reset-confirm"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-[12px] text-foreground"
                  >
                    <span>{t('pkgResetConfirmMessage', { target: resetTargetLabel })}</span>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        data-testid="pkg-reset-cancel-btn"
                        disabled={isResetting}
                        onClick={() => setPendingReset(null)}
                        className="inline-flex h-7 items-center rounded-lg border border-border/30 bg-card px-2.5 text-[11.5px] font-medium text-foreground transition hover:bg-sidebar-accent disabled:opacity-50"
                      >
                        {t('cancel')}
                      </button>
                      <button
                        type="button"
                        data-testid="pkg-reset-confirm-btn"
                        disabled={isResetting}
                        onClick={() => void handleConfirmReset()}
                        className="inline-flex h-7 items-center rounded-lg border border-destructive bg-destructive px-2.5 text-[11.5px] font-medium text-destructive-foreground transition hover:brightness-95 disabled:opacity-50"
                      >
                        {isResetting ? t('pkgResetting') : t('pkgResetConfirmBtn')}
                      </button>
                    </div>
                  </div>
                ) : null}

                {resetNotice ? (
                  <p
                    role={resetNotice.kind === 'error' ? 'alert' : 'status'}
                    data-testid="pkg-reset-notice"
                    className={`text-[12px] ${
                      resetNotice.kind === 'error'
                        ? 'text-destructive'
                        : 'text-emerald-700 dark:text-emerald-300'
                    }`}
                  >
                    {resetNotice.text}
                  </p>
                ) : null}
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );

  if (typeof document === 'undefined') {
    return modalContent;
  }
  return createPortal(modalContent, document.body);
}
