import React, { useEffect, useState, useMemo, useRef } from "react";
import { Sparkles, BarChart2, Filter, Search, Dna, Info, Download } from "lucide-react";
import type { EnrichedTerm } from "../../utils/enrichmentParser";
import { useOmicsStore } from "../../store/useOmicsStore";
import { downloadSvgElement } from "../../utils/exportUtils";
import { useI18n } from "../../i18n";

interface EnrichmentDotplotStudioProps {
  customTerms?: EnrichedTerm[];
  studyQuestion?: string;
}

// Explicit fixture for the dormant showcase; production callers must pass real terms.
export const DEMO_ENRICHMENT_TERMS: EnrichedTerm[] = [
  {
    term: "Extracellular matrix organization (GO:0030198)",
    database: "GO Biological Process",
    pvalue: 1.2e-14,
    padj: 2.8e-12,
    neg_log10_padj: 11.55,
    count: 24,
    geneRatio: 0.185,
    genes: ["COL1A1", "COL1A2", "COL3A1", "VCAM1", "FN1", "MMP1", "TIMP1", "LOX", "POSTN", "TNC"],
  },
  {
    term: "Collagen fibril organization (GO:0030199)",
    database: "GO Biological Process",
    pvalue: 3.4e-11,
    padj: 4.5e-9,
    neg_log10_padj: 8.35,
    count: 15,
    geneRatio: 0.115,
    genes: ["COL1A1", "COL1A2", "COL3A1", "COL5A1", "COL6A1", "PCOLCE", "LOXL2"],
  },
  {
    term: "Response to glucocorticoid (GO:0051384)",
    database: "GO Biological Process",
    pvalue: 8.1e-10,
    padj: 7.2e-8,
    neg_log10_padj: 7.14,
    count: 18,
    geneRatio: 0.138,
    genes: ["CRISPLD2", "DUSP1", "FKBP5", "TSC22D3", "PER1", "ZFP36", "KLF9", "NFKBIA"],
  },
  {
    term: "Regulation of cell adhesion (GO:0030155)",
    database: "GO Biological Process",
    pvalue: 5.6e-8,
    padj: 3.9e-6,
    neg_log10_padj: 5.41,
    count: 22,
    geneRatio: 0.169,
    genes: ["VCAM1", "ICAM1", "ITGA5", "ITGB1", "CDH2", "PECAM1", "THBS1"],
  },
  {
    term: "Smooth muscle cell proliferation (GO:0048659)",
    database: "GO Biological Process",
    pvalue: 1.4e-7,
    padj: 8.5e-6,
    neg_log10_padj: 5.07,
    count: 14,
    geneRatio: 0.108,
    genes: ["PDGFA", "FGF2", "TGFB1", "COL1A1", "EDN1", "MAPK1", "AKT1"],
  },
  {
    term: "ECM-receptor interaction (hsa04512)",
    database: "KEGG Pathway",
    pvalue: 2.1e-8,
    padj: 1.8e-6,
    neg_log10_padj: 5.74,
    count: 16,
    geneRatio: 0.123,
    genes: ["COL1A1", "COL1A2", "FN1", "THBS1", "ITGA5", "ITGB1", "LAMA2"],
  },
  {
    term: "Cell chemotaxis (GO:0060326)",
    database: "GO Biological Process",
    pvalue: 4.8e-6,
    padj: 2.1e-4,
    neg_log10_padj: 3.68,
    count: 12,
    geneRatio: 0.092,
    genes: ["CXCL8", "CCL2", "CCL5", "CXCL1", "CCR2", "CXCR4"],
  },
  {
    term: "IL-17 signaling pathway (hsa04657)",
    database: "KEGG Pathway",
    pvalue: 9.3e-6,
    padj: 3.7e-4,
    neg_log10_padj: 3.43,
    count: 11,
    geneRatio: 0.085,
    genes: ["CXCL8", "NFKBIA", "FOS", "JUN", "MMP1", "CEBPB"],
  },
  {
    term: "Negative regulation of inflammatory response (GO:0050728)",
    database: "GO Biological Process",
    pvalue: 2.5e-5,
    padj: 8.9e-4,
    neg_log10_padj: 3.05,
    count: 13,
    geneRatio: 0.100,
    genes: ["DUSP1", "CRISPLD2", "NFKBIA", "ZFP36", "TNFAIP3", "IL1R2"],
  },
  {
    term: "Focal adhesion (hsa04510)",
    database: "KEGG Pathway",
    pvalue: 4.1e-5,
    padj: 1.3e-3,
    neg_log10_padj: 2.89,
    count: 17,
    geneRatio: 0.131,
    genes: ["COL1A1", "FN1", "ITGA5", "ITGB1", "PTK2", "ACTN1", "VCL"],
  },
];

export function EnrichmentDotplotStudio({
  customTerms,
  studyQuestion,
}: EnrichmentDotplotStudioProps) {
  const { locale, t } = useI18n();
  const terms = customTerms ?? [];
  const [activeTerm, setActiveTerm] = useState<EnrichedTerm | null>(null);
  const setComposerDraft = useOmicsStore((state) => state.setComposerDraft);
  const svgRef = useRef<SVGSVGElement>(null);

  const handleExportSvg = () => {
    if (svgRef.current) {
      downloadSvgElement(svgRef.current, "Pathway_Enrichment_Dotplot.svg");
    }
  };

  const [topN, setTopN] = useState<number>(10);
  const [selectedDb, setSelectedDb] = useState<string>("all");
  const [searchFilter, setSearchFilter] = useState<string>("");
  const [selectedTerm, setSelectedTerm] = useState<EnrichedTerm | null>(terms[0] || null);
  const [hoveredTerm, setHoveredTerm] = useState<EnrichedTerm | null>(null);
  useEffect(() => {
    setSelectedTerm((current) => {
      const refreshed = current && terms.find((term) => term.term === current.term && term.database === current.database);
      if (refreshed) return refreshed;
      return terms[0] || null;
    });
  }, [terms]);

  // Available databases
  const databases = useMemo(() => {
    const dbs = new Set<string>();
    terms.forEach((t) => {
      if (t.database) dbs.add(t.database);
    });
    return Array.from(dbs);
  }, [terms]);

  // Filtered and sliced terms
  const displayTerms = useMemo(() => {
    let filtered = terms;
    if (selectedDb !== "all") {
      filtered = filtered.filter((t) => t.database === selectedDb);
    }
    if (searchFilter.trim()) {
      const q = searchFilter.toLowerCase().trim();
      filtered = filtered.filter(
        (t) =>
          t.term.toLowerCase().includes(q) ||
          t.genes.some((g) => g.toLowerCase().includes(q))
      );
    }
    return filtered.slice(0, topN);
  }, [terms, selectedDb, searchFilter, topN]);

  // Max and min values for scales
  const maxNegLogP = useMemo(
    () => Math.max(...displayTerms.map((t) => t.neg_log10_padj), 5),
    [displayTerms]
  );
  const minCount = useMemo(
    () => Math.min(...displayTerms.map((t) => t.count), 1),
    [displayTerms]
  );
  const maxCount = useMemo(
    () => Math.max(...displayTerms.map((t) => t.count), 20),
    [displayTerms]
  );

  // SVG Layout dimensions
  const width = 640;
  const rowHeight = 32;
  const marginTop = 30;
  const marginBottom = 45;
  const marginLeft = 230;
  const marginRight = 50;
  const plotWidth = width - marginLeft - marginRight;
  const height = marginTop + marginBottom + displayTerms.length * rowHeight;

  // Scale helpers
  function getX(negLogP: number): number {
    return marginLeft + (negLogP / maxNegLogP) * plotWidth;
  }

  function getRadius(count: number): number {
    if (maxCount === minCount) return 7;
    const ratio = (count - minCount) / (maxCount - minCount);
    return 4.5 + ratio * 8.5; // radius between 4.5 and 13
  }

  function getColor(negLogP: number): string {
    const ratio = Math.min(Math.max(negLogP / maxNegLogP, 0), 1);
    if (ratio > 0.7) return "#dc2626"; // Crimson red
    if (ratio > 0.4) return "#ea580c"; // Orange
    if (ratio > 0.2) return "#8b5cf6"; // Purple
    return "#3b82f6"; // Blue
  }

  function handleAskAi(term: EnrichedTerm) {
    const formattedPadj = term.padj < 1e-10 ? "< 1e-10" : term.padj.toExponential(2);
    const prompt =
      locale === "en"
        ? `Please interpret the enriched pathway [${term.term}] (adjusted P = ${formattedPadj}${term.genes.length > 0 ? `, key genes: ${term.genes.slice(0, 8).join(", ")}` : ""}): ${studyQuestion ? `in the context of "${studyQuestion}", ` : ""}how does this pathway regulate the phenotype given the current study design and expression data, and what downstream validation strategies are recommended?`
        : `请解读富集分析条目【${term.term}】（校正后 P 值 = ${formattedPadj}${term.genes.length > 0 ? `，包含关键基因（${term.genes.slice(0, 8).join("、")}等）` : ""}）：${studyQuestion ? `围绕课题“${studyQuestion}”，` : ""}结合当前的实验设计与转录组数据，该通路如何参与生物学表型调节？有哪些关键下游验证策略？`;
    setComposerDraft(prompt);

    const textarea = document.querySelector("textarea");
    if (textarea) {
      textarea.focus();
      textarea.scrollIntoView({ behavior: "smooth" });
    }
  }

  if (terms.length === 0) {
    return (
      <div
        data-testid="enrichment-empty-state"
        className="rounded-lg border border-dashed border-border/30 bg-muted/50 p-6 text-center text-sm text-muted-foreground"
      >
        {t("enrichmentEmptyState")}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 text-foreground" data-testid="enrichment-dotplot-studio">
      {/* Top Filter Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border/20 bg-sidebar/60 p-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Filter className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="font-semibold text-foreground">{t("enrichmentTopLabel")}</span>
            <select
              value={topN}
              onChange={(e) => setTopN(parseInt(e.target.value, 10))}
              className="rounded border border-border/25 bg-card px-2 py-1 text-xs font-medium text-foreground focus:outline-none"
            >
              <option value={10}>{t("enrichmentTopOption", { count: 10 })}</option>
              <option value={15}>{t("enrichmentTopOption", { count: 15 })}</option>
              <option value={20}>{t("enrichmentTopOption", { count: 20 })}</option>
            </select>
          </div>

          {databases.length > 1 && (
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span className="font-semibold text-foreground">{t("enrichmentDatabaseLabel")}</span>
              <select
                value={selectedDb}
                onChange={(e) => setSelectedDb(e.target.value)}
                className="rounded border border-border/25 bg-card px-2 py-1 text-xs font-medium text-foreground focus:outline-none"
              >
                <option value="all">{t("enrichmentDatabaseAll", { count: terms.length })}</option>
                {databases.map((db) => (
                  <option key={db} value={db}>
                    {db}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative w-44">
            <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              value={searchFilter}
              onChange={(e) => setSearchFilter(e.target.value)}
              placeholder={t("enrichmentSearchPlaceholder")}
              className="w-full rounded border border-border/25 bg-card py-1 pl-7 pr-2 text-xs text-foreground placeholder:text-muted-foreground focus:border-border focus:outline-none"
            />
          </div>

          <button
            type="button"
            data-testid="dotplot-export-svg-btn"
            onClick={handleExportSvg}
            className="inline-flex items-center gap-1 rounded-md border border-border/25 bg-card px-2.5 py-1 text-xs font-medium text-foreground hover:bg-sidebar-accent transition cursor-pointer"
            title={t("enrichmentExportSvgTitle")}
          >
            <Download className="h-3.5 w-3.5 text-primary-text" />
            <span>{t("enrichmentExportSvg")}</span>
          </button>
        </div>
      </div>

      {/* Main SVG Dotplot */}
      <div className="relative overflow-hidden rounded-lg border border-border/20 bg-card p-3">
        <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className="w-full h-auto select-none">
          {/* Background Grid */}
          <g className="opacity-30">
            {[0, 2, 4, 6, 8, 10, 12, 14].map((val) => {
              if (val > maxNegLogP) return null;
              const x = getX(val);
              return (
                <line
                  key={`grid-${val}`}
                  x1={x}
                  y1={marginTop}
                  x2={x}
                  y2={height - marginBottom}
                  stroke="hsl(var(--muted-foreground))"
                  strokeDasharray="2,2"
                />
              );
            })}
          </g>

          {/* X Axis */}
          <line
            x1={marginLeft}
            y1={height - marginBottom}
            x2={marginLeft + plotWidth}
            y2={height - marginBottom}
            stroke="hsl(var(--foreground) / 0.5)"
            strokeWidth={1.2}
          />
          <text
            x={marginLeft + plotWidth / 2}
            y={height - 10}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="hsl(var(--foreground))"
          >
            -log₁₀ (FDR / Adjusted P-value)
          </text>

          {[0, 2, 4, 6, 8, 10, 12, 14].map((val) => {
            if (val > maxNegLogP) return null;
            const x = getX(val);
            return (
              <g key={`x-tick-${val}`}>
                <line x1={x} y1={height - marginBottom} x2={x} y2={height - marginBottom + 4} stroke="hsl(var(--foreground) / 0.5)" />
                <text x={x} y={height - marginBottom + 16} textAnchor="middle" fontSize={9.5} fill="hsl(var(--muted-foreground))" fontFamily="monospace">
                  {val}
                </text>
              </g>
            );
          })}

          {/* Rows */}
          {displayTerms.map((term, idx) => {
            const y = marginTop + idx * rowHeight + rowHeight / 2;
            const x = getX(term.neg_log10_padj);
            const radius = getRadius(term.count);
            const color = getColor(term.neg_log10_padj);
            const isSelected = selectedTerm?.term === term.term;

            return (
              <g
                key={`term-row-${term.term}`}
                className="cursor-pointer group"
                onClick={() => setSelectedTerm(term)}
                onMouseEnter={() => setHoveredTerm(term)}
                onMouseLeave={() => setHoveredTerm(null)}
              >
                {/* Row Hover / Selection highlight */}
                <rect
                  x={10}
                  y={marginTop + idx * rowHeight}
                  width={width - 20}
                  height={rowHeight - 2}
                  rx={4}
                  fill={isSelected ? "hsl(var(--accent))" : "transparent"}
                />

                {/* Y Axis Label (Term Name) */}
                <text
                  x={marginLeft - 12}
                  y={y + 3.5}
                  textAnchor="end"
                  fontSize={10.5}
                  fontWeight={isSelected ? "bold" : "normal"}
                  fill={isSelected ? "hsl(var(--foreground))" : "hsl(var(--foreground) / 0.85)"}
                  className="transition-colors select-none"
                >
                  {term.term.length > 34 ? `${term.term.slice(0, 32)}…` : term.term}
                </text>

                {/* Horizontal Guide line */}
                <line
                  x1={marginLeft}
                  y1={y}
                  x2={x}
                  y2={y}
                  stroke={isSelected ? "hsl(var(--primary-text))" : "hsl(var(--border) / 0.25)"}
                  strokeWidth={isSelected ? 1.5 : 1}
                />

                {/* Bubble */}
                <circle
                  cx={x}
                  cy={y}
                  r={isSelected ? radius + 2 : radius}
                  fill={color}
                  stroke={isSelected ? "hsl(var(--foreground))" : "hsl(var(--card))"}
                  strokeWidth={isSelected ? 2 : 1}
                  opacity={0.9}
                  className="transition-all group-hover:scale-125"
                />
              </g>
            );
          })}
        </svg>

        {/* Hover Tooltip */}
        {hoveredTerm && (
          <div
            className="pointer-events-none absolute z-20 rounded-md border border-border/30 bg-popover p-2 text-xs text-popover-foreground shadow-lg backdrop-blur-xs max-w-xs"
            style={{
              left: `${Math.min(Math.max(getX(hoveredTerm.neg_log10_padj) - 40, 10), width - 220)}px`,
              top: `${Math.max(marginTop + displayTerms.indexOf(hoveredTerm) * rowHeight - 45, 10)}px`,
            }}
          >
            <div className="font-bold text-popover-foreground mb-1 leading-tight">{hoveredTerm.term}</div>
            <div className="flex items-center gap-2 font-mono text-[10px] text-muted-foreground">
              <span>FDR: {hoveredTerm.padj < 1e-10 ? "< 1e-10" : hoveredTerm.padj.toExponential(2)}</span>
              <span>•</span>
              <span>{t("enrichmentGeneCountLabel", { count: hoveredTerm.count })}</span>
            </div>
            {hoveredTerm.genes.length > 0 && (
              <div className="mt-1 text-[10px] text-muted-foreground line-clamp-2">
                {t("enrichmentGenesPrefix")} {hoveredTerm.genes.slice(0, 6).join(", ")}
                {hoveredTerm.genes.length > 6 ? "..." : ""}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Selected Pathway Deep Dive Inspector */}
      {selectedTerm && (
        <div className="rounded-lg border border-border/20 bg-sidebar/50 p-4">
          <div className="flex flex-col sm:flex-row items-start justify-between gap-3">
            <div className="space-y-2 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm font-bold text-foreground">
                  {selectedTerm.term}
                </span>
                {selectedTerm.database && (
                  <span className="rounded bg-muted px-2 py-0.5 text-[10px] font-semibold text-foreground">
                    {selectedTerm.database}
                  </span>
                )}
                <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300 border border-emerald-500/25">
                  {t("enrichmentGeneCountBadge", { count: selectedTerm.count })}
                </span>
                <span className="font-mono text-[11px] text-muted-foreground">
                  FDR = {selectedTerm.padj < 1e-10 ? "< 1e-10" : selectedTerm.padj.toExponential(2)}
                </span>
              </div>

              {/* Gene Badges */}
              {selectedTerm.genes.length > 0 && (
                <div>
                  <div className="text-[11px] font-semibold text-muted-foreground mb-1 flex items-center gap-1">
                    <Dna className="h-3 w-3 text-primary-text" />
                    <span>{t("enrichmentKeyGenesHeading")}</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto pr-1">
                    {selectedTerm.genes.map((gene) => (
                      <span
                        key={gene}
                        className="font-mono text-[11px] rounded bg-card px-2 py-0.5 font-medium text-foreground border border-border/20 hover:border-border/50 cursor-default transition"
                      >
                        {gene}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={() => handleAskAi(selectedTerm)}
              className="shrink-0 inline-flex items-center gap-1.5 rounded-md border border-border bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground hover:brightness-95 transition cursor-pointer"
            >
              <Sparkles className="h-3.5 w-3.5" />
              <span>{t("enrichmentAskAi")}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
