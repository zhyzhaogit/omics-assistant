import { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Edit3,
  FileSearch,
  ListChecks,
  PackagePlus,
  Play,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';

export function PlanApprovalCard() {
  const { t } = useI18n();
  const planApproval = useOmicsStore((state) => state.planApproval);
  const approvePlan = useOmicsStore((state) => state.approvePlan);
  const editAndResumePlan = useOmicsStore((state) => state.editAndResumePlan);
  const rejectPlan = useOmicsStore((state) => state.rejectPlan);

  const [isEditing, setIsEditing] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const approvalKey =
    planApproval.status === 'pending'
      ? `${planApproval.approvalId}:${planApproval.runId}`
      : planApproval.status;

  useEffect(() => {
    setIsEditing(false);
    setFeedback('');
    setValidationError(null);
    setIsSubmitting(false);
  }, [approvalKey]);

  if (planApproval.status === 'approved') {
    const isEdited = planApproval.action === 'edit_and_resume';
    return (
      <section
        data-testid="plan-approval-approved-banner"
        className="border-b border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-[13px] text-emerald-900 dark:text-emerald-200"
        aria-label={isEdited ? t('planEditedAndResumed') : t('planApproved')}
      >
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700 dark:text-emerald-300" />
          <span className="font-medium">
            {isEdited ? t('planEditedAndResumed') : t('planApproved')}
          </span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {planApproval.runId}
          </span>
        </div>
        {planApproval.feedback ? (
          <p className="mt-1 pl-6 text-[12px] text-foreground/85">
            <span className="font-medium">{t('planApprovalFeedbackApplied')}</span>{' '}
            {planApproval.feedback}
          </p>
        ) : null}
      </section>
    );
  }

  if (planApproval.status === 'rejected') {
    const note = planApproval.feedback ?? planApproval.reason;
    return (
      <section
        data-testid="plan-approval-rejected-banner"
        className="border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-[13px] text-destructive"
        aria-label={t('planRejected')}
      >
        <div className="flex items-center gap-2">
          <XCircle className="h-4 w-4 shrink-0" />
          <span className="font-medium">{t('planRejected')}</span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {planApproval.runId}
          </span>
        </div>
        {note ? <p className="mt-1 pl-6 text-[12px] text-foreground/80">{note}</p> : null}
      </section>
    );
  }

  if (planApproval.status === 'cancelled' || planApproval.status === 'expired') {
    const label =
      planApproval.status === 'expired'
        ? t('planApprovalExpired')
        : t('planApprovalCancelled');
    return (
      <section
        data-testid={`plan-approval-${planApproval.status}-banner`}
        className="border-b border-border/20 bg-muted px-4 py-2 text-[13px] text-foreground"
        aria-label={label}
      >
        <div className="flex items-center gap-2">
          <Clock className="h-4 w-4 shrink-0 text-muted-foreground" />
          <span className="font-medium">{label}</span>
          <span className="font-mono text-[11px] text-muted-foreground">
            {planApproval.runId}
          </span>
        </div>
        {planApproval.reason ? (
          <p className="mt-1 pl-6 text-[12px] text-muted-foreground">{planApproval.reason}</p>
        ) : null}
      </section>
    );
  }

  if (planApproval.status !== 'pending') return null;

  async function handleApprove() {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      await approvePlan();
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSubmitEdit() {
    if (isSubmitting) return;
    const trimmed = feedback.trim();
    if (!trimmed) {
      setValidationError(t('planApprovalFeedbackRequired'));
      return;
    }
    setValidationError(null);
    setIsSubmitting(true);
    try {
      await editAndResumePlan(trimmed);
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleReject() {
    if (isSubmitting) return;
    setIsSubmitting(true);
    try {
      await rejectPlan(feedback.trim() || undefined);
    } finally {
      setIsSubmitting(false);
    }
  }

  if (planApproval.approvalKind === 'package_install') {
    const pkgReq = planApproval.packageRequest;
    const ecosystemLabel = pkgReq?.ecosystem === 'r' ? 'R' : 'Python';
    const sourceLabel =
      pkgReq?.source === 'pypi'
        ? 'PyPI'
        : pkgReq?.source === 'cran'
          ? 'CRAN'
          : pkgReq?.source === 'bioconductor'
            ? 'Bioconductor'
            : null;
    const requestedPackages = pkgReq?.packages ?? [];
    const reasonText = pkgReq?.reason ?? planApproval.summary;

    return (
      <section
        data-testid="package-install-approval-card"
        className="biomni-box mx-5 mt-3 overflow-hidden rounded-xl text-[13px] text-foreground shadow-xs"
        aria-label={t('pkgInstallApprovalPendingAria')}
      >
        <div className="flex items-start justify-between gap-3 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-amber-500" />
              <PackagePlus
                className="h-4 w-4 shrink-0 text-amber-700 dark:text-amber-300"
                aria-hidden="true"
              />
              <h3 className="font-semibold text-foreground">{t('pkgInstallApprovalTitle')}</h3>
              <span
                data-testid="pkg-install-ecosystem-badge"
                className={`rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${
                  pkgReq?.ecosystem === 'r'
                    ? 'border-sky-500/35 bg-sky-500/10 text-sky-900 dark:text-sky-200'
                    : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200'
                }`}
              >
                {ecosystemLabel}
              </span>
              {sourceLabel ? (
                <span
                  data-testid="pkg-install-source-badge"
                  className="rounded-full border border-border/25 bg-card px-2 py-0.5 text-[10.5px] font-medium text-foreground"
                >
                  {sourceLabel}
                </span>
              ) : null}
            </div>
            <p className="mt-0.5 text-[12px] text-muted-foreground">
              {t('pkgInstallApprovalSubtitle')}
            </p>
          </div>
          <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
            {planApproval.runId}
          </span>
        </div>

        <div className="space-y-3 px-4 py-3">
          {requestedPackages.length > 0 ? (
            <div>
              <div className="mb-1.5 text-[11.5px] font-medium text-foreground">
                {t('pkgInstallRequestedPackages')}
              </div>
              <div data-testid="pkg-install-packages-list" className="flex flex-wrap gap-1.5">
                {requestedPackages.map((pkg) => (
                  <span
                    key={pkg}
                    className="rounded-md border border-border/25 bg-muted px-2 py-1 font-mono text-[12px] font-medium text-foreground"
                  >
                    {pkg}
                  </span>
                ))}
              </div>
            </div>
          ) : null}

          {reasonText ? (
            <div
              data-testid="pkg-install-reason"
              className="rounded-lg border border-border/20 bg-muted px-3 py-2 text-[12px] text-foreground"
            >
              <div className="mb-0.5 font-medium text-foreground">
                {t('pkgInstallReasonLabel')}
              </div>
              <p className="whitespace-pre-wrap leading-relaxed text-muted-foreground">
                {reasonText}
              </p>
            </div>
          ) : null}

          <div className="flex items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-[12px] text-emerald-900 dark:text-emerald-200">
            <ShieldCheck
              className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700 dark:text-emerald-300"
              aria-hidden="true"
            />
            <span>{t('pkgInstallScopeNotice')}</span>
          </div>

          <input
            type="text"
            data-testid="pkg-install-reject-reason-input"
            value={feedback}
            onChange={(event) => setFeedback(event.target.value)}
            placeholder={t('pkgInstallRejectReasonPlaceholder')}
            disabled={isSubmitting}
            className="h-8 w-full rounded-lg border border-border/30 bg-background px-2.5 text-[12px] text-foreground placeholder:text-muted-foreground focus:border-border focus:outline-none focus:ring-1 focus:ring-ring"
          />

          <div className="flex flex-wrap items-center gap-2 pt-0.5">
            <button
              type="button"
              data-testid="pkg-install-approve-btn"
              disabled={isSubmitting}
              className="inline-flex h-8 items-center justify-center rounded-lg border border-border bg-primary px-3.5 text-xs font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
              onClick={() => void handleApprove()}
            >
              <PackagePlus className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="ml-1.5">
                {isSubmitting ? t('pkgInstallApproving') : t('pkgInstallApproveBtn')}
              </span>
            </button>
            <button
              type="button"
              data-testid="pkg-install-reject-btn"
              disabled={isSubmitting}
              className="inline-flex h-8 items-center justify-center rounded-lg border border-destructive/40 bg-card px-3 text-xs font-medium text-destructive transition hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-50"
              onClick={() => void handleReject()}
            >
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="ml-1.5">{t('reject')}</span>
            </button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section
      data-testid="plan-approval-card"
      className="biomni-box mx-5 mt-3 overflow-hidden rounded-xl text-[13px] text-foreground shadow-xs"
      aria-label={t('planApprovalPendingAria')}
    >
      <div className="flex items-start justify-between gap-3 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-amber-500" />
            <h3 className="font-semibold text-foreground">{t('planApproval')}</h3>
            {planApproval.executionMode === 'plan' ? (
              <span className="rounded-full border border-border/25 bg-accent px-2 py-0.5 text-[10.5px] font-medium text-accent-foreground">
                {t('executionModePlan')}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[12px] text-muted-foreground">{t('planApprovalSubtitle')}</p>
        </div>
        <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
          {planApproval.runId}
        </span>
      </div>

      <div className="space-y-3 px-4 py-3">
        {planApproval.inspectionSummary ? (
          <div
            data-testid="plan-approval-inspected-context"
            className="rounded-lg border border-border/20 bg-muted px-3 py-2 text-[12px] text-foreground"
          >
            <div className="mb-1 flex items-center gap-1.5 font-medium text-foreground">
              <FileSearch className="h-3.5 w-3.5 text-primary-text" aria-hidden="true" />
              <span>{t('planApprovalInspectedContext')}</span>
            </div>
            <p className="whitespace-pre-wrap leading-relaxed text-muted-foreground">
              {planApproval.inspectionSummary}
            </p>
          </div>
        ) : null}

        <p className="whitespace-pre-wrap leading-relaxed text-foreground">
          {planApproval.summary}
        </p>

        {planApproval.steps.length > 0 ? (
          <div
            data-testid="plan-approval-steps"
            className="rounded-lg border border-border/20 bg-sidebar/50 px-3 py-2"
          >
            <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-medium text-foreground">
              <ListChecks className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
              <span>{t('planApprovalStepsHeading')}</span>
            </div>
            <ol className="list-decimal space-y-1 pl-4 text-[12px] text-foreground/90">
              {planApproval.steps.map((step) => (
                <li key={step.id} className="leading-snug">
                  {step.description}
                </li>
              ))}
            </ol>
          </div>
        ) : null}

        {isEditing ? (
          <div
            data-testid="plan-approval-edit-panel"
            className="space-y-2 rounded-lg border border-border/25 bg-accent/40 p-3"
          >
            <label
              htmlFor="plan-approval-feedback"
              className="block text-[12px] font-medium text-foreground"
            >
              {t('planApprovalFeedbackLabel')}
            </label>
            <textarea
              id="plan-approval-feedback"
              data-testid="plan-approval-feedback-input"
              value={feedback}
              onChange={(event) => {
                setFeedback(event.target.value);
                if (validationError) setValidationError(null);
              }}
              placeholder={t('planApprovalFeedbackPlaceholder')}
              rows={3}
              disabled={isSubmitting}
              className="w-full rounded-lg border border-border/30 bg-background px-3 py-2 text-[13px] leading-relaxed text-foreground placeholder:text-muted-foreground focus:border-border focus:outline-none focus:ring-1 focus:ring-ring"
            />
            {validationError ? (
              <p role="alert" className="flex items-center gap-1 text-[12px] text-destructive">
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{validationError}</span>
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                data-testid="plan-approval-submit-edit-btn"
                disabled={isSubmitting}
                className="inline-flex h-8 items-center justify-center rounded-lg border border-border bg-primary px-3.5 text-xs font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => void handleSubmitEdit()}
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="ml-1.5">
                  {isSubmitting ? t('planApprovalSubmitting') : t('planApprovalSubmitEdit')}
                </span>
              </button>
              <button
                type="button"
                data-testid="plan-approval-cancel-edit-btn"
                disabled={isSubmitting}
                className="inline-flex h-8 items-center justify-center rounded-lg border border-border/30 bg-card px-3 text-xs font-medium text-foreground transition hover:bg-sidebar-accent disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => {
                  setIsEditing(false);
                  setValidationError(null);
                }}
              >
                {t('cancel')}
              </button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          <button
            type="button"
            data-testid="plan-approval-approve-btn"
            disabled={isSubmitting}
            className="inline-flex h-8 items-center justify-center rounded-lg border border-border bg-primary px-3.5 text-xs font-medium text-primary-foreground transition hover:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
            onClick={() => void handleApprove()}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">
              {isSubmitting ? t('planApprovalSubmitting') : t('planApprovalApproveResume')}
            </span>
          </button>
          <button
            type="button"
            data-testid="plan-approval-edit-toggle-btn"
            disabled={isSubmitting}
            className="inline-flex h-8 items-center justify-center rounded-lg border border-border/30 bg-card px-3 text-xs font-medium text-foreground transition hover:bg-sidebar-accent disabled:cursor-not-allowed disabled:opacity-50"
            onClick={() => {
              setIsEditing((prev) => !prev);
              setValidationError(null);
            }}
          >
            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">{t('planApprovalEditResume')}</span>
          </button>
          <button
            type="button"
            data-testid="plan-approval-reject-btn"
            disabled={isSubmitting}
            className="inline-flex h-8 items-center justify-center rounded-lg border border-destructive/40 bg-card px-3 text-xs font-medium text-destructive transition hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-50"
            onClick={() => void handleReject()}
          >
            <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">{t('reject')}</span>
          </button>
        </div>
      </div>
    </section>
  );
}
