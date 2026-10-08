import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { VolcanoPlotStudio } from "./VolcanoPlotStudio";
import { EnrichmentDotplotStudio } from "./EnrichmentDotplotStudio";
import { GeneExpressionSlopeCard } from "./GeneExpressionSlopeCard";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("scientific result components", () => {
  it("renders an honest empty state instead of benchmark volcano data", () => {
    render(<VolcanoPlotStudio customGenes={[]} />);
    expect(screen.getByTestId("volcano-empty-state")).toBeInTheDocument();
    expect(screen.queryByText("CRISPLD2")).not.toBeInTheDocument();
  });

  it("does not label a gene significant when it misses the active thresholds", async () => {
    render(<VolcanoPlotStudio customGenes={[{
      gene: "GENE1",
      log2fc: 0.2,
      deseq2_fdr: 0.8,
      edger_fdr: 0.8,
      neg_log10_fdr: 0.1,
      is_significant: false,
      category: "无显著变化",
    }]} />);
    expect(await screen.findByText(/未达当前阈值/)).toBeInTheDocument();
    expect(screen.queryByText(/该基因在当前实验组间表现出统计学显著/)).not.toBeInTheDocument();
  });

  it("renders an honest empty state instead of benchmark enrichment data", () => {
    render(<EnrichmentDotplotStudio customTerms={[]} />);
    expect(screen.getByTestId("enrichment-empty-state")).toBeInTheDocument();
    expect(screen.queryByText(/Extracellular matrix organization/i)).not.toBeInTheDocument();
  });

  it("refreshes selected gene statistics when a new artifact contains the same gene", async () => {
    const gene = {
      gene: "GENE1", log2fc: 2, deseq2_fdr: 0.001, edger_fdr: 0.001,
      neg_log10_fdr: 3, is_significant: true, category: "显著上调",
    };
    const { rerender } = render(<VolcanoPlotStudio customGenes={[gene]} />);
    rerender(<VolcanoPlotStudio customGenes={[{ ...gene, log2fc: 0.2, deseq2_fdr: 0.2, neg_log10_fdr: 0.7 }]} />);
    await waitFor(() => expect(screen.getByText(/FDR = 2\.00e-1/)).toBeInTheDocument());
    expect(screen.queryByText(/FDR = 1\.00e-3/)).not.toBeInTheDocument();
  });

  it("refreshes selected pathway statistics when a new artifact contains the same term", async () => {
    const term = { term: "PATHWAY1", pvalue: 0.001, padj: 0.001, neg_log10_padj: 3, count: 2, genes: ["OLD"] };
    const { rerender } = render(<EnrichmentDotplotStudio customTerms={[term]} />);
    rerender(<EnrichmentDotplotStudio customTerms={[{ ...term, padj: 0.2, genes: ["NEW"] }]} />);
    await waitFor(() => expect(screen.getByText(/FDR = 2\.00e-1/)).toBeInTheDocument());
    expect(screen.queryByText("OLD")).not.toBeInTheDocument();
    expect(screen.getByText("NEW")).toBeInTheDocument();
  });

  it("does not synthesize expression points or classify unknown conditions as treated", () => {
    render(
      <GeneExpressionSlopeCard
        gene="UNKNOWN"
        customSamples={[
          { sampleId: "sample-a", donor: "donor-a", condition: "baseline", rawCount: 5, log2Cpm: 1 },
          { sampleId: "sample-b", donor: "donor-a", condition: "mystery", rawCount: 9, log2Cpm: 2 },
        ]}
      />,
    );
    expect(screen.getByTestId("expression-unpaired-state")).toBeInTheDocument();
    expect(screen.queryByText("地塞米松 (Dex)")).not.toBeInTheDocument();
    expect(screen.queryByText("4位供体配对:")).not.toBeInTheDocument();
  });

  it("clears fetched expression when gene changes instead of showing stale samples", async () => {
    const secondResponse = new Promise<Response>(() => undefined);
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => ({ samples: [
        { sampleId: "old-control", donor: "d1", condition: "control", rawCount: 5, log2Cpm: 1 },
        { sampleId: "old-treated", donor: "d1", condition: "treated", rawCount: 10, log2Cpm: 2 },
      ] }) } as Response)
      .mockReturnValueOnce(secondResponse);
    vi.stubGlobal("fetch", fetchMock);

    const { rerender } = render(<GeneExpressionSlopeCard gene="OLD" sessionId="session-1" />);
    await waitFor(() => expect(screen.getByTestId("expression-sample-old-control")).toBeInTheDocument());

    rerender(<GeneExpressionSlopeCard gene="NEW" sessionId="session-1" />);
    expect(screen.queryByTestId("expression-sample-old-control")).not.toBeInTheDocument();
    expect(screen.getByTestId("expression-loading-state")).toBeInTheDocument();
  });
});
