import { describe, it, expect } from "vitest";
import { isEnrichmentTable, parseEnrichmentTable } from "./enrichmentParser";

describe("enrichmentParser", () => {
  it("correctly identifies enrichment tables and ignores DEG or count tables", () => {
    expect(isEnrichmentTable(["Term", "Overlap", "P-value", "Adjusted P-value", "Genes"])).toBe(true);
    expect(isEnrichmentTable(["ID", "Description", "GeneRatio", "pvalue", "p.adjust", "geneID"])).toBe(true);
    expect(isEnrichmentTable(["Pathway", "Count", "padj", "genes"])).toBe(true);

    // Should NOT match DEG tables
    expect(isEnrichmentTable(["gene", "baseMean", "log2FoldChange", "lfcSE", "stat", "pvalue", "padj"])).toBe(false);
    // Should NOT match count tables
    expect(isEnrichmentTable(["gene_id", "sample_1", "sample_2", "sample_3"])).toBe(false);
  });

  it("parses Enrichr / gseapy format tables", () => {
    const columns = [
      "Gene_set",
      "Term",
      "Overlap",
      "P-value",
      "Adjusted P-value",
      "Genes",
    ];
    const rows = [
      [
        "GO_Biological_Process_2023",
        "Extracellular Matrix Organization (GO:0030198)",
        "18/250",
        "1.2e-12",
        "3.4e-10",
        "COL1A1;COL1A2;COL3A1;VCAM1;FN1",
      ],
      [
        "GO_Biological_Process_2023",
        "Response To Glucocorticoid (GO:0051384)",
        "12/110",
        "2.5e-8",
        "1.8e-6",
        "CRISPLD2;DUSP1;FKBP5;TSC22D3",
      ],
    ];

    const terms = parseEnrichmentTable(columns, rows);
    expect(terms.length).toBe(2);

    expect(terms[0].term).toContain("Extracellular Matrix Organization");
    expect(terms[0].database).toBe("GO_Biological_Process_2023");
    expect(terms[0].padj).toBe(3.4e-10);
    expect(terms[0].count).toBe(18);
    expect(terms[0].geneRatio).toBeCloseTo(18 / 250, 3);
    expect(terms[0].genes).toEqual(["COL1A1", "COL1A2", "COL3A1", "VCAM1", "FN1"]);

    expect(terms[1].term).toContain("Response To Glucocorticoid");
    expect(terms[1].count).toBe(12);
    expect(terms[1].genes).toEqual(["CRISPLD2", "DUSP1", "FKBP5", "TSC22D3"]);
  });

  it("parses clusterProfiler R format tables", () => {
    const columns = ["ID", "Description", "GeneRatio", "pvalue", "p.adjust", "Count", "geneID"];
    const rows = [
      ["hsa04512", "ECM-receptor interaction", "15/120", "1.1e-7", "2.3e-5", "15", "COL1A1/COL1A2/FN1"],
    ];

    const terms = parseEnrichmentTable(columns, rows);
    expect(terms.length).toBe(1);
    expect(terms[0].term).toBe("ECM-receptor interaction");
    expect(terms[0].count).toBe(15);
    expect(terms[0].geneRatio).toBeCloseTo(15 / 120, 3);
    expect(terms[0].genes).toEqual(["COL1A1", "COL1A2", "FN1"]);
  });

  it("does not invent adjusted significance when FDR is absent or invalid", () => {
    expect(isEnrichmentTable(["Term", "P-value", "Genes"])).toBe(false);
    expect(parseEnrichmentTable(["Term", "P-value", "Genes"], [["Pathway A", "0.001", "A;B"]])).toEqual([]);

    const columns = ["Term", "padj", "Genes"];
    const terms = parseEnrichmentTable(columns, [
      ["Valid", "0.02", "A;B"],
      ["Missing", "", "A;B"],
      ["NaN", "NaN", "A;B"],
      ["Infinity", "Infinity", "A;B"],
      ["Negative", "-0.1", "A;B"],
      ["Too high", "1.1", "A;B"],
    ]);
    expect(terms.map((term) => term.term)).toEqual(["Valid"]);
    expect(terms[0].count).toBe(2);
  });
});
