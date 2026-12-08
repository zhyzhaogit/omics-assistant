import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { hasScientificReportEvidence, ScientificReportPanel } from "./ScientificReportPanel";
import { useOmicsStore } from "../../store/useOmicsStore";
import { useUiStore } from "../../store/uiStore";

describe("ScientificReportPanel", () => {
  const originalLoadReport = useOmicsStore.getState().loadScientificReport;
  const originalPreviewByName = useOmicsStore.getState().previewArtifactByName;

  beforeEach(() => {
    useUiStore.setState({ toasts: [], isScientificReportOpen: false, scientificReportRunId: undefined });
    useOmicsStore.setState({
      locale: "zh",
      activeSessionId: "session-gov-1",
      scientificReport: {
        report_id: "rep-1",
        run_id: "run-gov-1",
        session_id: "session-gov-1",
        title: "RNA-seq Differential Expression Report",
        abstract: "DESeq2 identified 42 significant DEGs with sample-size caveats.",
        markdown_content: "## Methods\n\nPyDESeq2 Wald test with BH-FDR control.",
        signoff: null,
        generated_at: "2026-12-08T10:00:00Z",
      },
      isLoadingScientificReport: false,
      governance: {
        analysis_run_id: "run-gov-1",
        contract: {
          primary_question: "│ Identify DEGs between treated and control samples",
          modality: "bulk_rna_seq",
          comparison: "treated_vs_control",
          inference_level: "exploratory",
        },
        manifest: {
          sample_count: 6,
          feature_count: 20,
          groups: { control: 3, treated: 3 },
          file_hashes: {
            "de_results.csv": "56acc59d6358ea9dccefbbdcea588223",
            "volcano_plot.png": "02ccfbc024424e69daf700e9bfde2bcb",
          },
        },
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
          {
            gate_type: "statistical",
            check_name: "dual_engine_consensus_concordance",
            passed: false,
            severity: "INFO",
            message: "Dual-engine consensus was not run.",
            details: { status: "NOT_RUN" },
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
      previewArtifactByName: originalPreviewByName,
      scientificReport: null,
      governance: null,
    });
  });

  it("renders clean dataset overview, executed quality checks, provenance ledger, collapsible raw markdown, and no signoff approval form", () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    const previewArtifactByName = vi.fn().mockResolvedValue(true);
    const onBack = vi.fn();

    useOmicsStore.setState({ loadScientificReport, previewArtifactByName });

    render(<ScientificReportPanel onBack={onBack} />);

    expect(loadScientificReport).toHaveBeenCalledWith("run-gov-1");

    // Cleaned question & formatted dataset overview (no raw Python dict string)
    const methodsCard = screen.getByTestId("report-methods-card");
    expect(methodsCard).toHaveTextContent("Identify DEGs between treated and control samples");
    expect(methodsCard).toHaveTextContent("Bulk RNA-seq 转录组");
    expect(screen.getByTestId("report-dataset-summary")).toHaveTextContent("control (3)");
    expect(screen.getByTestId("report-dataset-summary")).toHaveTextContent("treated (3)");

    // Executed checks displayed cleanly; NOT_RUN collapsed into toggle
    const gatesCard = screen.getByTestId("report-quality-gates");
    expect(gatesCard).toHaveTextContent("1/2 通过");
    expect(gatesCard).toHaveTextContent("生物学重复数核查");
    expect(gatesCard).not.toHaveTextContent("Dual-engine consensus was not run.");

    fireEvent.click(screen.getByTestId("toggle-not-run-checks"));
    expect(gatesCard).toHaveTextContent("双引擎一致性核验");

    // Caveats & provenance files
    expect(screen.getByTestId("report-caveats-section")).toHaveTextContent("APPROVED_WITH_WARNINGS");
    expect(screen.getByTestId("report-provenance-section")).toHaveTextContent("sha256:56acc59d63");

    // Raw markdown is collapsed by default when structured cards exist, and expands on demand
    const docSection = screen.getByTestId("report-document-section");
    expect(docSection).not.toHaveTextContent("PyDESeq2 Wald test with BH-FDR control.");
    fireEvent.click(screen.getByTestId("toggle-raw-report-markdown"));
    expect(docSection).toHaveTextContent("PyDESeq2 Wald test with BH-FDR control.");

    // Signoff approval workflow form has been removed
    expect(screen.queryByTestId("scientist-signoff-section")).not.toBeInTheDocument();
    expect(screen.queryByTestId("scientist-signoff-form")).not.toBeInTheDocument();

    // Clicking artifact button previews the artifact
    fireEvent.click(screen.getAllByRole("button", { name: "de_results.csv" })[0]);
    expect(previewArtifactByName).toHaveBeenCalledWith("de_results.csv");

    // Back button returns to right pane list
    fireEvent.click(screen.getByTestId("scientific-report-back-button"));
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("hides report entry when governance only contains empty unspecified contract and NOT_RUN checks", () => {
    expect(
      hasScientificReportEvidence({
        analysis_run_id: "run-empty",
        contract: {
          primary_question: "hello",
          modality: "unspecified",
        },
        manifest: null,
        validation_results: [
          {
            gate_type: "computational",
            check_name: "modality_specific_input_validation",
            passed: false,
            severity: "INFO",
            message: "Not run",
            details: { status: "NOT_RUN" },
          },
        ],
        claims: [],
      }),
    ).toBe(false);
  });

  it("hides empty dataset dimensions row when manifest has 0 samples/features/groups (public API analysis)", () => {
    const loadScientificReport = vi.fn().mockResolvedValue(useOmicsStore.getState().scientificReport);
    useOmicsStore.setState({
      loadScientificReport,
      governance: {
        analysis_run_id: "run-api-only",
        contract: {
          primary_question: "Fetch TCGA-LUAD driver mutations from cBioPortal",
          modality: "unspecified",
          inference_level: "exploratory",
        },
        manifest: {
          sample_count: 0,
          feature_count: 0,
          groups: {},
          file_hashes: { "km_tp53.png": "b563320e0b123456" },
        },
        validation_results: [],
        claims: [],
      },
    });

    render(<ScientificReportPanel onBack={vi.fn()} />);

    expect(screen.queryByTestId("report-dataset-summary")).not.toBeInTheDocument();
    expect(screen.getByTestId("report-provenance-section")).toHaveTextContent("km_tp53.png");
  });
});
