import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { VolcanoPlotStudio } from "./VolcanoPlotStudio";
import { EnrichmentDotplotStudio } from "./EnrichmentDotplotStudio";
import { DegExplorerTable } from "./DegExplorerTable";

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

  it("keeps volcano statistics without requesting a hidden raw-expression endpoint", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const legacySessionProps = { sessionId: "session-1" } as unknown as React.ComponentProps<
      typeof VolcanoPlotStudio
    >;

    render(
      <VolcanoPlotStudio
        {...legacySessionProps}
        customGenes={[{
          gene: "GENE1",
          log2fc: 1.75,
          deseq2_fdr: 0.004,
          edger_fdr: 0.006,
          neg_log10_fdr: 2.4,
          is_significant: true,
          category: "显著上调",
          detail: "来自当前差异分析结果。",
        }]}
      />,
    );

    expect(screen.getByText(/FDR = 4\.00e-3/)).toBeInTheDocument();
    expect(screen.getByText("来自当前差异分析结果。")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps DEG result statistics without requesting a hidden raw-expression endpoint", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const legacySessionProps = { sessionId: "session-1" } as unknown as React.ComponentProps<
      typeof DegExplorerTable
    >;

    render(
      <DegExplorerTable
        {...legacySessionProps}
        initialSelectedGene="GENE2"
        customGenes={[{
          gene: "GENE2",
          log2fc: -2.25,
          deseq2_fdr: 0.003,
          edger_fdr: 0.007,
          is_significant: true,
          category: "显著下调",
          detail: "双方法结果方向一致。",
        }]}
      />,
    );

    expect(screen.getByText(/PyDESeq2 FDR = 3\.00e-3/)).toBeInTheDocument();
    expect(screen.getByText(/edgeR FDR = 7\.00e-3/)).toBeInTheDocument();
    expect(screen.getAllByText("双方法结果方向一致。")).toHaveLength(2);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
