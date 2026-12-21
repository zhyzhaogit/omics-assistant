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
import { Button } from '../ui/button';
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
        className="border-b border-emerald-200/80 bg-emerald-50/60 px-4 py-2 text-[13px] text-emerald-800"
        aria-label={isEdited ? t('planEditedAndResumed') : t('planApproved')}
      >
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-700" />
          <span className="font-medium">
            {isEdited ? t('planEditedAndResumed') : t('planApproved')}
          </span>
          <span className="font-mono text-[11px] text-slate-500">
            {planApproval.runId}
          </span>
        </div>
        {planApproval.feedback ? (
          <p className="mt-1 pl-6 text-[12px] text-slate-700">
            <span className="font-medium text-emerald-900">{t('planApprovalFeedbackApplied')}</span>{' '}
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
        className="border-b border-rose-200/80 bg-rose-50/50 px-4 py-2 text-[13px] text-rose-800"
        aria-label={t('planRejected')}
      >
        <div className="flex items-center gap-2">
          <XCircle className="h-4 w-4 shrink-0 text-rose-600" />
          <span className="font-medium">{t('planRejected')}</span>
          <span className="font-mono text-[11px] text-slate-500">
            {planApproval.runId}
          </span>
        </div>
        {note ? <p className="mt-1 pl-6 text-[12px] text-slate-600">{note}</p> : null}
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
        className="border-b border-slate-200 bg-slate-50 px-4 py-2 text-[13px] text-slate-700"
        aria-label={label}
      >
        <div className="flex items-center gap-2">
          <Clock className="h-4 w-4 shrink-0 text-slate-500" />
          <span className="font-medium">{label}</span>
          <span className="font-mono text-[11px] text-slate-500">
            {planApproval.runId}
          </span>
        </div>
        {planApproval.reason ? (
          <p className="mt-1 pl-6 text-[12px] text-slate-600">{planApproval.reason}</p>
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
        className="mx-5 mt-3 rounded-xl border border-amber-300/80 bg-white shadow-xs text-[13px] text-slate-700 overflow-hidden"
        aria-label={t('pkgInstallApprovalPendingAria')}
      >
        <div className="flex items-start justify-between gap-3 border-b border-amber-200/70 bg-amber-50/60 px-4 py-2.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse shrink-0" />
              <PackagePlus className="h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              <h3 className="font-semibold text-slate-900">{t('pkgInstallApprovalTitle')}</h3>
              <span
                data-testid="pkg-install-ecosystem-badge"
                className={`rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${
                  pkgReq?.ecosystem === 'r'
                    ? 'border-sky-200 bg-sky-50 text-sky-800'
                    : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                }`}
              >
                {ecosystemLabel}
              </span>
              {sourceLabel ? (
                <span
                  data-testid="pkg-install-source-badge"
                  className="rounded-full border border-[#E6E4DD] bg-[#FAF9F6] px-2 py-0.5 text-[10.5px] font-medium text-slate-700"
                >
                  {sourceLabel}
                </span>
              ) : null}
            </div>
            <p className="mt-0.5 text-[12px] text-slate-600">{t('pkgInstallApprovalSubtitle')}</p>
          </div>
          <span className="font-mono text-[11px] text-slate-400 shrink-0">
            {planApproval.runId}
          </span>
        </div>

        <div className="space-y-3 px-4 py-3">
          {requestedPackages.length > 0 ? (
            <div>
              <div className="mb-1.5 text-[11.5px] font-medium text-slate-700">
                {t('pkgInstallRequestedPackages')}
              </div>
              <div data-testid="pkg-install-packages-list" className="flex flex-wrap gap-1.5">
                {requestedPackages.map((pkg) => (
                  <span
                    key={pkg}
                    className="rounded-md border border-[#E6E4DD] bg-[#FAF9F6] px-2 py-1 font-mono text-[12px] font-medium text-slate-900"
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
              className="rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-[12px] text-slate-700"
            >
              <div className="mb-0.5 font-medium text-slate-800">{t('pkgInstallReasonLabel')}</div>
              <p className="whitespace-pre-wrap leading-relaxed text-slate-600">{reasonText}</p>
            </div>
          ) : null}

          <div className="flex items-start gap-2 rounded-lg border border-emerald-200/70 bg-emerald-50/40 px-3 py-2 text-[12px] text-emerald-900">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
            <span>{t('pkgInstallScopeNotice')}</span>
          </div>

          <input
            type="text"
            data-testid="pkg-install-reject-reason-input"
            value={feedback}
            onChange={(event) => setFeedback(event.target.value)}
            placeholder={t('pkgInstallRejectReasonPlaceholder')}
            disabled={isSubmitting}
            className="h-8 w-full rounded-lg border border-[#E6E4DD] bg-white px-2.5 text-[12px] text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
          />

          <div className="flex flex-wrap items-center gap-2 pt-0.5">
            <Button
              type="button"
              data-testid="pkg-install-approve-btn"
              disabled={isSubmitting}
              className="h-8 rounded-lg !border-emerald-700 !bg-emerald-700 px-3.5 text-xs !text-white hover:!bg-emerald-800"
              onClick={() => void handleApprove()}
            >
              <PackagePlus className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="ml-1.5">
                {isSubmitting ? t('pkgInstallApproving') : t('pkgInstallApproveBtn')}
              </span>
            </Button>
            <Button
              type="button"
              data-testid="pkg-install-reject-btn"
              disabled={isSubmitting}
              className="h-8 rounded-lg border border-rose-200 bg-white px-3 text-xs text-rose-700 hover:bg-rose-50"
              onClick={() => void handleReject()}
            >
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="ml-1.5">{t('reject')}</span>
            </Button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section
      data-testid="plan-approval-card"
      className="mx-5 mt-3 rounded-xl border border-amber-300/80 bg-white shadow-xs text-[13px] text-slate-700 overflow-hidden"
      aria-label={t('planApprovalPendingAria')}
    >
      <div className="flex items-start justify-between gap-3 border-b border-amber-200/70 bg-amber-50/60 px-4 py-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse shrink-0" />
            <h3 className="font-semibold text-slate-900">{t('planApproval')}</h3>
            {planApproval.executionMode === 'plan' ? (
              <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-medium text-emerald-800">
                {t('executionModePlan')}
              </span>
            ) : null}
          </div>
          <p className="mt-0.5 text-[12px] text-slate-600">{t('planApprovalSubtitle')}</p>
        </div>
        <span className="font-mono text-[11px] text-slate-400 shrink-0">
          {planApproval.runId}
        </span>
      </div>

      <div className="space-y-3 px-4 py-3">
        {planApproval.inspectionSummary ? (
          <div
            data-testid="plan-approval-inspected-context"
            className="rounded-lg border border-[#E6E4DD] bg-[#FAF9F6] px-3 py-2 text-[12px] text-slate-700"
          >
            <div className="mb-1 flex items-center gap-1.5 font-medium text-slate-800">
              <FileSearch className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
              <span>{t('planApprovalInspectedContext')}</span>
            </div>
            <p className="whitespace-pre-wrap leading-relaxed text-slate-600">
              {planApproval.inspectionSummary}
            </p>
          </div>
        ) : null}

        <p className="whitespace-pre-wrap leading-relaxed text-slate-800">
          {planApproval.summary}
        </p>

        {planApproval.steps.length > 0 ? (
          <div
            data-testid="plan-approval-steps"
            className="rounded-lg border border-slate-200/80 bg-slate-50/60 px-3 py-2"
          >
            <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-medium text-slate-700">
              <ListChecks className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
              <span>{t('planApprovalStepsHeading')}</span>
            </div>
            <ol className="list-decimal space-y-1 pl-4 text-[12px] text-slate-700">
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
            className="space-y-2 rounded-lg border border-emerald-200/80 bg-emerald-50/30 p-3"
          >
            <label
              htmlFor="plan-approval-feedback"
              className="block text-[12px] font-medium text-slate-800"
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
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-[13px] leading-relaxed text-slate-900 placeholder:text-slate-400 focus:border-emerald-600 focus:outline-none focus:ring-1 focus:ring-emerald-600"
            />
            {validationError ? (
              <p
                role="alert"
                className="flex items-center gap-1 text-[12px] text-rose-600"
              >
                <AlertCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{validationError}</span>
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                data-testid="plan-approval-submit-edit-btn"
                disabled={isSubmitting}
                className="h-8 rounded-lg !border-emerald-700 !bg-emerald-700 px-3.5 text-xs !text-white hover:!bg-emerald-800"
                onClick={() => void handleSubmitEdit()}
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span className="ml-1.5">
                  {isSubmitting ? t('planApprovalSubmitting') : t('planApprovalSubmitEdit')}
                </span>
              </Button>
              <Button
                type="button"
                data-testid="plan-approval-cancel-edit-btn"
                disabled={isSubmitting}
                className="h-8 rounded-lg px-3 text-xs"
                onClick={() => {
                  setIsEditing(false);
                  setValidationError(null);
                }}
              >
                {t('cancel')}
              </Button>
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          <Button
            type="button"
            data-testid="plan-approval-approve-btn"
            disabled={isSubmitting}
            className="h-8 rounded-lg !border-emerald-700 !bg-emerald-700 px-3.5 text-xs !text-white hover:!bg-emerald-800"
            onClick={() => void handleApprove()}
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">
              {isSubmitting ? t('planApprovalSubmitting') : t('planApprovalApproveResume')}
            </span>
          </Button>
          <Button
            type="button"
            data-testid="plan-approval-edit-toggle-btn"
            disabled={isSubmitting}
            className="h-8 rounded-lg border border-slate-300 bg-white px-3 text-xs text-slate-800 hover:bg-slate-50"
            onClick={() => {
              setIsEditing((prev) => !prev);
              setValidationError(null);
            }}
          >
            <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">{t('planApprovalEditResume')}</span>
          </Button>
          <Button
            type="button"
            data-testid="plan-approval-reject-btn"
            disabled={isSubmitting}
            className="h-8 rounded-lg border border-rose-200 bg-white px-3 text-xs text-rose-700 hover:bg-rose-50"
            onClick={() => void handleReject()}
          >
            <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="ml-1.5">{t('reject')}</span>
          </Button>
        </div>
      </div>
    </section>
  );
}
