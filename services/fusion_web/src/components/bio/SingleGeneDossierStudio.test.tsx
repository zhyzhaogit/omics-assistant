import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { SingleGeneDossierStudio } from "./SingleGeneDossierStudio";

describe("SingleGeneDossierStudio", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders CRISPLD2 dossier by default with full profile metadata", () => {
    render(<SingleGeneDossierStudio />);

    expect(screen.getByTestId("single-gene-dossier-studio")).toBeInTheDocument();
    expect(screen.getByTestId("dossier-gene-title")).toHaveTextContent("CRISPLD2");
    expect(screen.getByText(/Cysteine Rich Secretory Protein LCCL Domain Containing 2/i)).toBeInTheDocument();
    expect(screen.getByText(/Chr 16p13.3/i)).toBeInTheDocument();
    expect(screen.getByText(/ENSG00000103196/i)).toBeInTheDocument();
    expect(screen.getByText(/Q9H0B8/i)).toBeInTheDocument();
    expect(screen.getByText(/成药转化潜能: High/i)).toBeInTheDocument();
    expect(screen.getByText(/DESeq2 ∩ edgeR/i)).toBeInTheDocument();

    // Default tab is Profile
    expect(screen.getByTestId("dossier-view-profile")).toBeInTheDocument();
    expect(screen.getByText(/分泌型保护性糖蛋白/i)).toBeInTheDocument();
    expect(screen.getByText(/重组生物制品/i)).toBeInTheDocument();
  });

  it("switches target gene when clicking landmark gene chip", () => {
    render(<SingleGeneDossierStudio />);

    const dusp1Chip = screen.getByTestId("dossier-chip-DUSP1");
    fireEvent.click(dusp1Chip);

    expect(screen.getByTestId("dossier-gene-title")).toHaveTextContent("DUSP1");
    expect(screen.getByText(/Dual Specificity Phosphatase 1/i)).toBeInTheDocument();
    expect(screen.getAllByText(/MKP-1/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/成药转化潜能: High/i)).toBeInTheDocument();
  });

  it("switches between all 4 tabs smoothly", () => {
    render(<SingleGeneDossierStudio />);

    // 1. Check Paired Boxplot tab
    const pairedTabBtn = screen.getByTestId("dossier-tab-paired-btn");
    fireEvent.click(pairedTabBtn);
    expect(screen.getByTestId("dossier-view-paired")).toBeInTheDocument();
    expect(screen.getByText(/4 位供体配对表达位移箱线图/i)).toBeInTheDocument();
    expect(screen.getAllByText(/N61311/i)[0]).toBeInTheDocument();
    expect(screen.getAllByText(/100% 同向响应/i).length).toBeGreaterThan(0);

    // 2. Check PPI Network tab
    const networkTabBtn = screen.getByTestId("dossier-tab-network-btn");
    fireEvent.click(networkTabBtn);
    expect(screen.getByTestId("dossier-view-network")).toBeInTheDocument();
    expect(screen.getByText(/STRING \/ BioGRID 蛋白质相互作用子网/i)).toBeInTheDocument();
    expect(screen.getAllByText("IL6")[0]).toBeInTheDocument();

    // 3. Check Traits tab
    const traitsTabBtn = screen.getByTestId("dossier-tab-traits-btn");
    fireEvent.click(traitsTabBtn);
    expect(screen.getByTestId("dossier-view-traits")).toBeInTheDocument();
    expect(screen.getByText(/GWAS \/ ClinVar \/ 临床表型关联证据/i)).toBeInTheDocument();
    expect(screen.getByText(/哮喘易感性与支气管舒张剂反应性/i)).toBeInTheDocument();
    expect(screen.getByText(/24926665/i)).toBeInTheDocument();

    // 4. Back to Profile tab
    const profileTabBtn = screen.getByTestId("dossier-tab-profile-btn");
    fireEvent.click(profileTabBtn);
    expect(screen.getByTestId("dossier-view-profile")).toBeInTheDocument();
  });

  it("switches gene when clicking an interactor in the PPI network table", () => {
    render(<SingleGeneDossierStudio initialGene="CRISPLD2" />);

    // Go to PPI Network
    fireEvent.click(screen.getByTestId("dossier-tab-network-btn"));

    // Find "切换档案 →" buttons in the interactor table
    const switchBtns = screen.getAllByRole("button", { name: /切换档案 →/i });
    expect(switchBtns.length).toBeGreaterThan(0);

    // Click the first one (IL6)
    fireEvent.click(switchBtns[0]);

    // Title should now be IL6
    expect(screen.getByTestId("dossier-gene-title")).toHaveTextContent("IL6");
  });

  it("copies dossier summary to clipboard", async () => {
    const writeTextSpy = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, {
      clipboard: {
        writeText: writeTextSpy,
      },
    });

    render(<SingleGeneDossierStudio />);

    const copyBtn = screen.getByTestId("copy-dossier-summary-btn");
    fireEvent.click(copyBtn);

    expect(writeTextSpy).toHaveBeenCalled();
    expect(writeTextSpy.mock.calls[0][0]).toContain("CRISPLD2 单基因立项评估档案");
    expect(await screen.findByText(/已复制立项摘要/i)).toBeInTheDocument();
  });

  it("triggers onOpenValidation when clicking validation wizard button", () => {
    const onOpenValidation = vi.fn();
    render(<SingleGeneDossierStudio onOpenValidation={onOpenValidation} />);

    const jumpBtn = screen.getByTestId("dossier-jump-validation-btn");
    fireEvent.click(jumpBtn);

    expect(onOpenValidation).toHaveBeenCalledWith("CRISPLD2");
  });

  it("filters genes through the search input", () => {
    render(<SingleGeneDossierStudio />);

    const searchInput = screen.getByTestId("dossier-gene-search-input");
    fireEvent.change(searchInput, { target: { value: "VCAM1" } });

    // VCAM1 chip should be visible and clicked
    const vcam1Chip = screen.getByTestId("dossier-chip-VCAM1");
    fireEvent.click(vcam1Chip);

    expect(screen.getByTestId("dossier-gene-title")).toHaveTextContent("VCAM1");
    expect(screen.getByText(/Vascular Cell Adhesion Molecule 1/i)).toBeInTheDocument();
  });
});
