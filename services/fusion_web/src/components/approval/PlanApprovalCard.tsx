import { CheckCircle2, XCircle } from 'lucide-react';
import { Button } from '../ui/button';
import { useBiomniStore } from '../../store/useBiomniStore';
import { useI18n } from '../../i18n';

export function PlanApprovalCard() {
  const { t } = useI18n();
  const planApproval = useBiomniStore((state) => state.planApproval);
  const approvePlan = useBiomniStore((state) => state.approvePlan);
  const rejectPlan = useBiomniStore((state) => state.rejectPlan);

  if (planApproval.status === 'approved') {
    return (
      <section
        className="border-b border-slate-200 bg-white px-4 py-2 text-[13px] text-green-700"
        aria-label={t("planApproved")}
      >
        <div className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" />
          <span className="font-medium">{t("planApproved")}</span>
          <span className="font-mono text-[11px] text-slate-500">
            {planApproval.runId}
          </span>
        </div>
      </section>
    );
  }

  if (planApproval.status === 'rejected') {
    return (
      <section
        className="border-b border-slate-200 bg-white px-4 py-2 text-[13px] text-red-700"
        aria-label={t("planRejected")}
      >
        <div className="flex items-center gap-2">
          <XCircle className="h-4 w-4" />
          <span className="font-medium">{t("planRejected")}</span>
          <span className="font-mono text-[11px] text-slate-500">
            {planApproval.runId}
          </span>
        </div>
        {planApproval.reason ? (
          <p className="mt-1 text-slate-600">{planApproval.reason}</p>
        ) : null}
      </section>
    );
  }

  if (planApproval.status !== 'pending') return null;
  return (
    <section
      className="rounded-md border border-slate-200 bg-white p-3 text-[13px] text-slate-700"
      aria-label={t("planApprovalPendingAria")}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="font-medium text-slate-900">{t("planApproval")}</h3>
        <span className="font-mono text-[11px] text-slate-400">
          {planApproval.runId}
        </span>
      </div>
      <p className="mb-2 leading-5">{planApproval.summary}</p>
      <p className="mb-2 border-l-2 border-slate-300 pl-2 text-[12px] leading-4 text-slate-500">
        {t("planApprovalAuditNote")}
      </p>
      <div className="flex gap-2">
        <Button
          type="button"
          className="h-7 !bg-slate-700 px-3 !text-white hover:!bg-slate-800"
          onClick={() => void approvePlan()}
        >
          {t("approve")}
        </Button>
        <Button
          type="button"
          className="h-7 px-3"
          onClick={() => void rejectPlan()}
        >
          {t("reject")}
        </Button>
      </div>
    </section>
  );
}
