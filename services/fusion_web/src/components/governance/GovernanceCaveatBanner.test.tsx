import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  GovernanceCaveatBanner,
  OPEN_SCIENTIFIC_REPORT_EVENT,
} from "./GovernanceCaveatBanner";
import { useOmicsStore } from "../../store/useOmicsStore";

describe("GovernanceCaveatBanner", () => {
  beforeEach(() => {
    useOmicsStore.setState({
      locale: "zh",
      governance: null,
    });
  });

  it("renders nothing (zero DOM footprint) when governance is null or clean", () => {
    const { container, rerender } = render(<GovernanceCaveatBanner />);
    expect(container.firstChild).toBeNull();

    act(() => {
      useOmicsStore.setState({
        governance: {
          analysis_run_id: "run-clean",
          contract: { primary_question: "Compare treated vs control" },
          manifest: null,
          validation_results: [
            {
              gate_type: "statistical",
              check_name: "biological_replication",
              passed: true,
              severity: "INFO",
              message: "Sufficient replicates (n=6 per group).",
            },
          ],
          claims: [
            {
              claim_id: "claim-1",
              statement: "120 DEGs detected.",
              claim_type: "differential_expression",
              status: "verified",
              confidence: "high",
              effect_summary: {},
              limitations: [],
              allowed_inference: "association",
            },
          ],
          critic_review: {
            review_id: "rev-1",
            verdict: "APPROVED",
            summary: "All statistical checks passed.",
            findings: [],
            risk_score: 0.05,
          },
        },
      });
    });

    rerender(<GovernanceCaveatBanner />);
    expect(screen.queryByTestId("governance-caveat-banner")).not.toBeInTheDocument();
  });

  it("renders warning banner for sample-size/power caveats and dispatches open report event", () => {
    useOmicsStore.setState({
      governance: {
        analysis_run_id: "run-warn-1",
        contract: { primary_question: "Bulk RNA-seq DEG" },
        manifest: null,
        validation_results: [
          {
            gate_type: "statistical",
            check_name: "biological_replication",
            passed: false,
            severity: "WARN",
            message: "Only 2 replicates per group; statistical power is degraded.",
          },
        ],
        claims: [],
      },
    });

    const listener = vi.fn();
    window.addEventListener(OPEN_SCIENTIFIC_REPORT_EVENT, listener);

    try {
      render(<GovernanceCaveatBanner />);
      const banner = screen.getByTestId("governance-caveat-banner");
      expect(banner).toHaveAttribute("data-severity", "warning");
      expect(banner).toHaveTextContent("统计边界与局限提示");
      expect(banner).toHaveTextContent("Only 2 replicates per group");

      fireEvent.click(screen.getByTestId("open-scientific-report-from-banner"));
      expect(listener).toHaveBeenCalledTimes(1);
      expect((listener.mock.calls[0][0] as CustomEvent).detail).toEqual({
        runId: "run-warn-1",
      });
    } finally {
      window.removeEventListener(OPEN_SCIENTIFIC_REPORT_EVENT, listener);
    }
  });

  it("renders critical severity banner on HARD_FAIL / REVISE_REQUIRED and expands >2 caveats", () => {
    const onOpenReport = vi.fn();
    useOmicsStore.setState({
      locale: "en",
      governance: {
        analysis_run_id: "run-crit-1",
        contract: { primary_question: "Confounded batch design" },
        manifest: null,
        validation_results: [
          {
            gate_type: "statistical",
            check_name: "design_matrix_full_rank",
            passed: false,
            severity: "HARD_FAIL",
            message: "Condition is collinear with batch.",
          },
          {
            gate_type: "statistical",
            check_name: "multiple_testing_control",
            passed: false,
            severity: "WARN",
            message: "BH-FDR procedure not verified.",
          },
        ],
        claims: [
          {
            claim_id: "claim-prov",
            statement: "Provisional DEG set.",
            claim_type: "differential_expression",
            status: "provisional",
            confidence: "low",
            effect_summary: {},
            limitations: ["No causal inference is supported."],
            allowed_inference: "association",
          },
        ],
        critic_review: {
          review_id: "rev-crit",
          verdict: "REVISE_REQUIRED",
          summary: "Batch confounding invalidates unadjusted p-values.",
          findings: [
            {
              finding_id: "f-1",
              severity: "HIGH",
              category: "confounding",
              target_gene_or_claim: "Design matrix",
              description: "Batch completely confounded with treatment.",
              recommendation: "Collect balanced replicates.",
            },
          ],
          risk_score: 0.9,
        },
      },
    });

    render(<GovernanceCaveatBanner onOpenReport={onOpenReport} />);
    const banner = screen.getByTestId("governance-caveat-banner");
    expect(banner).toHaveAttribute("data-severity", "critical");
    expect(banner).toHaveTextContent("Statistical Gate & Review Alert");
    expect(banner).toHaveTextContent("4 caveats");

    // Expand remaining items beyond the default 2 visible items
    const expandBtn = screen.getByTestId("governance-caveat-expand");
    expect(expandBtn).toHaveTextContent("Show 2 more caveats");
    fireEvent.click(expandBtn);
    expect(banner).toHaveTextContent("No causal inference is supported.");

    fireEvent.click(screen.getByTestId("open-scientific-report-from-banner"));
    expect(onOpenReport).toHaveBeenCalledTimes(1);
  });
});
