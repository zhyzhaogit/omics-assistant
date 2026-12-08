import { useMemo, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  FileCheck2,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import type {
  ClaimState,
  CriticFindingState,
  GovernanceState,
  ValidationResultState,
} from "../../domain/agentEvents";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useI18n } from "../../i18n";

export type CaveatSeverity = "critical" | "warning";

export interface GovernanceCaveatItem {
  id: string;
  severity: CaveatSeverity;
  category: "validation" | "critic" | "claim" | "governance";
  title: string;
  detail: string;
}

export interface GovernanceCaveatSummary {
  hasCaveats: boolean;
  highestSeverity: CaveatSeverity | null;
  items: GovernanceCaveatItem[];
  verdict: string | null;
  signoffDecision: string | null;
}

type GovernanceWithWarnings = GovernanceState & {
  warnings?: string[];
};

const CRITICAL_VERDICTS = new Set([
  "REVISE_REQUIRED",
  "MANDATORY_HUMAN_CHECKPOINT",
]);

const WARNING_VERDICTS = new Set([
  "APPROVED_WITH_WARNINGS",
]);

const CRITICAL_FINDING_SEVERITIES = new Set(["CRITICAL", "HIGH"]);
const WARNING_FINDING_SEVERITIES = new Set(["MODERATE", "LOW"]);

const CAVEAT_CLAIM_STATUSES = new Set([
  "provisional",
  "unverified",
  "needs_revision",
  "needs_review",
  "rejected",
  "caveated",
]);

function getValidationResults(governance: GovernanceState): ValidationResultState[] {
  if (Array.isArray(governance.validation_results) && governance.validation_results.length > 0) {
    return governance.validation_results;
  }
  if (Array.isArray(governance.validationResults) && governance.validationResults.length > 0) {
    return governance.validationResults;
  }
  return [];
}

function humanizeCheckName(name: string): string {
  return name.replace(/_/g, " ").trim();
}

export function extractGovernanceCaveats(
  governance: GovernanceState | null | undefined,
): GovernanceCaveatSummary {
  if (!governance) {
    return {
      hasCaveats: false,
      highestSeverity: null,
      items: [],
      verdict: null,
      signoffDecision: null,
    };
  }

  const items: GovernanceCaveatItem[] = [];
  const seen = new Set<string>();
  const pushUnique = (item: GovernanceCaveatItem) => {
    const key = `${item.category}:${item.title}:${item.detail}`;
    if (seen.has(key)) return;
    seen.add(key);
    items.push(item);
  };

  // 1. Validation gate failures / warnings (statistical degradation, sample size/power, confounding)
  const validations = getValidationResults(governance);
  for (let i = 0; i < validations.length; i += 1) {
    const check = validations[i];
    const sev = String(check.severity ?? "").toUpperCase();
    const isHardFail = sev === "HARD_FAIL" || (!check.passed && sev !== "WARN" && sev !== "INFO");
    const isWarn = sev === "WARN" || (!check.passed && sev === "WARN");
    if (!isHardFail && !isWarn) continue;
    pushUnique({
      id: `val-${i}-${check.check_name}`,
      severity: isHardFail ? "critical" : "warning",
      category: "validation",
      title: humanizeCheckName(check.check_name || check.gate_type || "validation"),
      detail: check.message || `${check.gate_type} check flagged`,
    });
  }

  // 2. Critic review verdict & findings
  const critic = governance.critic_review;
  const verdict = critic?.verdict ? String(critic.verdict).toUpperCase() : null;
  if (critic) {
    const findings: CriticFindingState[] = Array.isArray(critic.findings) ? critic.findings : [];
    let addedFinding = false;
    for (let i = 0; i < findings.length; i += 1) {
      const finding = findings[i];
      const fSev = String(finding.severity ?? "").toUpperCase();
      if (CRITICAL_FINDING_SEVERITIES.has(fSev)) {
        addedFinding = true;
        pushUnique({
          id: `critic-${finding.finding_id || i}`,
          severity: "critical",
          category: "critic",
          title: finding.target_gene_or_claim || finding.category || "Critic finding",
          detail: finding.description || finding.recommendation || critic.summary || "",
        });
      } else if (WARNING_FINDING_SEVERITIES.has(fSev)) {
        addedFinding = true;
        pushUnique({
          id: `critic-${finding.finding_id || i}`,
          severity: "warning",
          category: "critic",
          title: finding.target_gene_or_claim || finding.category || "Critic warning",
          detail: finding.description || finding.recommendation || critic.summary || "",
        });
      }
    }
    if (!addedFinding && verdict && (CRITICAL_VERDICTS.has(verdict) || WARNING_VERDICTS.has(verdict))) {
      pushUnique({
        id: `critic-verdict-${critic.review_id || verdict}`,
        severity: CRITICAL_VERDICTS.has(verdict) ? "critical" : "warning",
        category: "critic",
        title: verdict.replace(/_/g, " "),
        detail: critic.summary || "",
      });
    }
  }

  // 3. Provisional / unverified claims or explicit statistical limitations
  const claims: ClaimState[] = Array.isArray(governance.claims) ? governance.claims : [];
  for (let i = 0; i < claims.length; i += 1) {
    const claim = claims[i];
    const status = String(claim.status ?? "").toLowerCase();
    const confidence = String(claim.confidence ?? "").toLowerCase();
    const limitations = Array.isArray(claim.limitations)
      ? claim.limitations.filter((entry) => typeof entry === "string" && entry.trim().length > 0)
      : [];

    if (CAVEAT_CLAIM_STATUSES.has(status) || confidence === "low") {
      const detail =
        limitations[0] ||
        claim.statement ||
        `Claim status: ${claim.status || claim.confidence}`;
      pushUnique({
        id: `claim-${claim.claim_id || i}`,
        severity: status === "rejected" ? "critical" : "warning",
        category: "claim",
        title: claim.claim_type ? humanizeCheckName(claim.claim_type) : "Claim caveat",
        detail,
      });
    } else if (limitations.length > 0) {
      pushUnique({
        id: `claim-lim-${claim.claim_id || i}`,
        severity: "warning",
        category: "claim",
        title: claim.claim_type ? humanizeCheckName(claim.claim_type) : "Inference limitation",
        detail: limitations[0],
      });
    }
  }

  // 4. Projection-level governance warnings
  const rawWarnings = (governance as GovernanceWithWarnings).warnings;
  if (Array.isArray(rawWarnings)) {
    for (let i = 0; i < rawWarnings.length; i += 1) {
      const text = typeof rawWarnings[i] === "string" ? rawWarnings[i].trim() : "";
      if (!text) continue;
      pushUnique({
        id: `warn-${i}`,
        severity: "warning",
        category: "governance",
        title: "Governance warning",
        detail: text,
      });
    }
  }

  const highestSeverity: CaveatSeverity | null = items.some((item) => item.severity === "critical")
    ? "critical"
    : items.length > 0
      ? "warning"
      : null;

  return {
    hasCaveats: items.length > 0,
    highestSeverity,
    items,
    verdict,
    signoffDecision: governance.signoff?.decision ?? null,
  };
}

export const OPEN_SCIENTIFIC_REPORT_EVENT = "omics:open-scientific-report";

export function requestOpenScientificReport(runId?: string) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent(OPEN_SCIENTIFIC_REPORT_EVENT, {
        detail: { runId },
      }),
    );
  }
}

export function GovernanceCaveatBanner({
  governance: governanceProp,
  onOpenReport,
}: {
  governance?: GovernanceState | null;
  onOpenReport?: () => void;
}) {
  const { locale } = useI18n();
  const storeGovernance = useOmicsStore((state) => state.governance);
  const governance = governanceProp !== undefined ? governanceProp : storeGovernance;
  const [expanded, setExpanded] = useState(false);

  const summary = useMemo(() => extractGovernanceCaveats(governance), [governance]);

  // Zero idle DOM footprint when session has no governance caveats
  if (!summary.hasCaveats) {
    return null;
  }

  const isCritical = summary.highestSeverity === "critical";
  const isZh = locale === "zh";
  const visibleItems = expanded ? summary.items : summary.items.slice(0, 2);
  const hiddenCount = Math.max(0, summary.items.length - 2);

  const containerClasses = isCritical
    ? "border-rose-200/90 bg-rose-50/80 text-rose-950"
    : "border-amber-200/90 bg-amber-50/80 text-amber-950";

  const badgeClasses = isCritical
    ? "bg-rose-100/90 text-rose-800 border-rose-200/80"
    : "bg-amber-100/90 text-amber-900 border-amber-200/80";

  const buttonClasses = isCritical
    ? "border-rose-300/80 bg-white text-rose-900 hover:bg-rose-100/60"
    : "border-amber-300/80 bg-white text-amber-950 hover:bg-amber-100/60";

  const handleOpen = () => {
    if (onOpenReport) {
      onOpenReport();
    } else {
      requestOpenScientificReport(governance?.analysis_run_id ?? undefined);
    }
  };

  return (
    <aside
      role="status"
      data-testid="governance-caveat-banner"
      data-severity={summary.highestSeverity ?? "warning"}
      className={`rounded-xl border px-3.5 py-2.5 shadow-2xs transition-colors ${containerClasses}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          {isCritical ? (
            <ShieldAlert className="h-4 w-4 shrink-0 text-rose-700" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" />
          )}
          <span className="text-[12.5px] font-semibold tracking-tight">
            {isCritical
              ? isZh
                ? "统计门禁与科研复核警示"
                : "Statistical Gate & Review Alert"
              : isZh
                ? "统计边界与局限提示"
                : "Statistical Boundaries & Caveats"}
          </span>
          <span
            className={`inline-flex items-center rounded-full border px-1.5 py-0.5 font-mono text-[10.5px] font-medium ${badgeClasses}`}
          >
            {isZh ? `${summary.items.length} 项提示` : `${summary.items.length} caveats`}
          </span>
          {summary.signoffDecision ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10.5px] font-medium text-emerald-800">
              <ShieldCheck className="h-3 w-3" />
              {isZh ? "已签审" : "Signed off"}
            </span>
          ) : null}
        </div>

        <button
          type="button"
          data-testid="open-scientific-report-from-banner"
          onClick={handleOpen}
          className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11.5px] font-medium shadow-2xs transition cursor-pointer ${buttonClasses}`}
        >
          <FileCheck2 className="h-3.5 w-3.5" />
          <span>{isZh ? "科研报告与签审" : "Scientific Report & Signoff"}</span>
        </button>
      </div>

      <ul className="mt-2 space-y-1 text-[12px] leading-relaxed">
        {visibleItems.map((item) => (
          <li key={item.id} className="flex items-start gap-2">
            <span
              className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                item.severity === "critical" ? "bg-rose-600" : "bg-amber-600"
              }`}
              aria-hidden="true"
            />
            <span className="min-w-0">
              <span className="font-medium">{item.title}: </span>
              <span className={isCritical ? "text-rose-900/90" : "text-amber-900/90"}>
                {item.detail}
              </span>
            </span>
          </li>
        ))}
      </ul>

      {hiddenCount > 0 ? (
        <button
          type="button"
          data-testid="governance-caveat-expand"
          onClick={() => setExpanded((prev) => !prev)}
          className={`mt-1.5 inline-flex items-center gap-1 text-[11.5px] font-medium underline-offset-2 hover:underline cursor-pointer ${
            isCritical ? "text-rose-800" : "text-amber-900"
          }`}
        >
          {expanded ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" />
              <span>{isZh ? "收起其余提示" : "Show fewer caveats"}</span>
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              <span>
                {isZh
                  ? `展开其余 ${hiddenCount} 项提示`
                  : `Show ${hiddenCount} more caveats`}
              </span>
            </>
          )}
        </button>
      ) : null}
    </aside>
  );
}
