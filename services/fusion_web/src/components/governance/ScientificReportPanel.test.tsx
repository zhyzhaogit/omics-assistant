import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ScientificReportPanel } from "./ScientificReportPanel";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";

describe("ScientificReportPanel", () => {
  const originalLoadReport = useOmicsStore.getState().loadScientificReport;
  const originalSubmitSignoff = useOmicsStore.getState().submitScientistSignoff;
  const originalPreviewByName = useOmicsStore.getState().previewArtifactByName;

  beforeEach(() => {
    useUiStore.setState({ toasts: [] });
    useOmicsStore.setState({
      locale: "zh",
      activeSessionId: "session-gov-1",
      scientificReport: {
        report_id: "rep-1",
        run_id: "run-gov-1",
        session_id: "session-gov-1",
        title: "RNA-seq Differential Expression Governance Report",
        abstract: "DESeq2 identified 42 significant DEGs with sample-size caveats.",
        markdown_content: "## Methods\n\nPyDESeq2 Wald test with BH-FDR control.",
        signoff: null,
        generated_at: "2026-12-08T10:00:00Z",
      },
      isLoadingScientificReport: false,
      governance: {
        analysis_run_id: "run-gov-1",
        contract: {
          primary_question: "Identify DEGs between treated and control samples",
          modality: "bulk_rna_seq",
          comparison: "treated_vs_control",
          inference_level: "exploratory",
        },
        manifest: null,
        validation_results: [
          {
            gate_type: "statistical",
            check_name: "biological_replication",
            passed: false,
            severity: "WARN",
            message: "Minimum 3 replicates recommended; observed 2.",
          },
          {
            gate_type: "computational",
            check_name: "count_matrix_integrity",
            passed: true,
            severity: "INFO",
            message: "Non-negative integer counts verified.",
          },
        ],
        claims: [
          {
            claim_id: "claim-1",
            statement: "42 DEGs passed padj < 0.05.",
            claim_type: "differential_expression",
            status: "provisional",
            confidence: "moderate",
            supporting_artifacts: ["de_results.csv"],
            effect_summary: { total_degs: 42 },
            limitations: ["Small sample size (n=2 per group)."],
            allowed_inference: "association",
          },
        ],
        critic_review: {
          review_id: "rev-1",
          verdict: "APPROVED_WITH_WARNINGS",
          summary: "Results are consistent but underpowered.",
          findings: [
            {
              finding_id: "f-1",
              severity: "MODERATE",
              category: "power",
              target_gene_or_claim: "Replicate count",
              description: "Low replicate count reduces sensitivity.",
              recommendation: "Validate top hits by qPCR.",
            },
          ],
          risk_score: 0.4,
        },
        signoff: null,
      },
    });
  });

  afterEach(() => {
    useOmicsStore.setState({
      loadScientificReport: originalLoadReport,
      submitScientistSignoff: originalSubmitSignoff,
      previewArtifactByName: originalPreviewByName,
      scientificReport: null,
      governance: null,
    });
  });

  it("loads scientific report on mount and displays methods, gates, caveats, claims, and markdown", () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    const previewArtifactByName = vi.fn().mockResolvedValue(true);
    const onBack = vi.fn();

    useOmicsStore.setState({ loadScientificReport, previewArtifactByName });

    render(<ScientificReportPanel onBack={onBack} />);

    expect(loadScientificReport).toHaveBeenCalledWith("run-gov-1");
    expect(screen.getByTestId("report-methods-card")).toHaveTextContent("bulk_rna_seq");
    expect(screen.getByTestId("report-quality-gates")).toHaveTextContent("1/2 通过");
    expect(screen.getByTestId("report-caveats-section")).toHaveTextContent("APPROVED_WITH_WARNINGS");
    expect(screen.getByTestId("report-document-section")).toHaveTextContent(
      "PyDESeq2 Wald test with BH-FDR control.",
    );

    // Clicking supporting artifact pill previews the artifact
    fireEvent.click(screen.getByRole("button", { name: "de_results.csv" }));
    expect(previewArtifactByName).toHaveBeenCalledWith("de_results.csv");

    // Back button returns to right pane list
    fireEvent.click(screen.getByTestId("scientific-report-back-button"));
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("submits interactive scientist signoff and renders the sealed signoff certificate", async () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    const signoffRecord = {
      signoff_id: "sign-1234",
      run_id: "run-gov-1",
      session_id: "session-gov-1",
      signer_name: "Dr. Lin",
      signer_role: "Lead Bioinformatician",
      decision: "REVISE_REQUIRED",
      review_notes: "Please rerun with n>=3 replicates.",
      signature_hash: "abcdef1234567890abcdef",
      signed_at: "2026-12-08T10:30:00Z",
    };
    const submitScientistSignoff = vi.fn().mockResolvedValue({
      status: "ok",
      signoff: signoffRecord,
      report: {
        ...useOmicsStore.getState().scientificReport!,
        signoff: signoffRecord,
      },
      warnings: [],
    });

    useOmicsStore.setState({ loadScientificReport, submitScientistSignoff });

    render(<ScientificReportPanel onBack={vi.fn()} />);

    fireEvent.click(screen.getByTestId("signoff-decision-REVISE_REQUIRED"));
    fireEvent.change(screen.getByTestId("signoff-signer-name"), {
      target: { value: "Dr. Lin" },
    });
    fireEvent.change(screen.getByTestId("signoff-signer-role"), {
      target: { value: "Lead Bioinformatician" },
    });
    fireEvent.change(screen.getByTestId("signoff-review-notes"), {
      target: { value: "Please rerun with n>=3 replicates." },
    });

    fireEvent.submit(screen.getByTestId("scientist-signoff-form"));

    await waitFor(() => {
      expect(submitScientistSignoff).toHaveBeenCalledWith({
        run_id: "run-gov-1",
        signer_name: "Dr. Lin",
        signer_role: "Lead Bioinformatician",
        decision: "REVISE_REQUIRED",
        review_notes: "Please rerun with n>=3 replicates.",
      });
    });

    expect(screen.getByTestId("scientist-signoff-history")).toHaveTextContent("Dr. Lin");
    expect(screen.getByTestId("scientist-signoff-history")).toHaveTextContent("abcdef123456");
    expect(screen.queryByTestId("scientist-signoff-form")).not.toBeInTheDocument();
  });
});
