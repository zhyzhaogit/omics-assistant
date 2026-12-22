import React, { useEffect, useState, useMemo, useRef } from "react";
import {
  Search,
  Sliders,
  Sparkles,
  Info,
  Download,
  FlaskConical,
} from "lucide-react";
import { useOmicsStore } from "../../store/useOmicsStore";
import { downloadSvgElement } from "../../utils/exportUtils";
import { useI18n } from "../../i18n";

export interface GenePoint {
  gene: string;
  log2fc: number;
  deseq2_fdr: number;
  edger_fdr: number;
  neg_log10_fdr: number;
  is_significant: boolean;
  category: string;
  is_landmark?: boolean;
  title?: string;
  detail?: string;
}

interface VolcanoPlotStudioProps {
  customGenes?: GenePoint[];
  studyQuestion?: string;
  onSelectGene?: (gene: GenePoint) => void;
  onAskAi?: (geneName: string) => void;
  onOpenValidationStudio?: (geneName: string) => void;
}

export function VolcanoPlotStudio({
  customGenes,
  studyQuestion,
  onSelectGene,
  onAskAi,
  onOpenValidationStudio,
}: VolcanoPlotStudioProps) {
  const { locale, t } = useI18n();
  const [fdrCutoff, setFdrCutoff] = useState<number>(0.05);
  const [fcCutoff, setFcCutoff] = useState<number>(1.0);
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [hoveredGene, setHoveredGene] = useState<GenePoint | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const handleExportSvg = () => {
    if (svgRef.current) {
      downloadSvgElement(svgRef.current, "Volcano_Plot_Publication.svg");
    }
  };

  const genes: GenePoint[] = useMemo(() => {
    return customGenes ?? [];
  }, [customGenes]);

  const [selectedGene, setSelectedGene] = useState<GenePoint | null>(() => {
    const list = customGenes ?? [];
    return list.find((g) => g.gene === "CRISPLD2") || list.find((g) => g.is_landmark) || list[0] || null;
  });
  useEffect(() => {
    setSelectedGene((current) => {
      const refreshed = current && genes.find((gene) => gene.gene === current.gene);
      if (refreshed) return refreshed;
      return genes.find((gene) => gene.is_landmark) || genes[0] || null;
    });
  }, [genes]);
  const setComposerDraft = useOmicsStore((state) => state.setComposerDraft);

  const width = 640;
  const height = 380;
  const margin = { top: 25, right: 25, bottom: 40, left: 50 };
  const innerWidth = width - margin.left - margin.right;
  const innerHeight = height - margin.top - margin.bottom;

  const { xMin, xMax, yMin, yMax } = useMemo(() => {
    if (genes.length === 0) return { xMin: -6.0, xMax: 6.0, yMin: 0.0, yMax: 46.0 };
    const maxAbs = Math.max(...genes.map((g) => Math.abs(g.log2fc)));
    const xLimit = Math.max(3.0, Math.min(15.0, Math.ceil(maxAbs * 1.15)));
    const maxY = Math.max(...genes.map((g) => g.neg_log10_fdr));
    const yLimit = Math.max(10.0, Math.min(80.0, Math.ceil(maxY * 1.15)));
    return { xMin: -xLimit, xMax: xLimit, yMin: 0.0, yMax: yLimit };
  }, [genes]);

  const xScale = (x: number) =>
    margin.left + ((Math.max(xMin, Math.min(xMax, x)) - xMin) / (xMax - xMin)) * innerWidth;
  const yScale = (y: number) =>
    margin.top + innerHeight - ((Math.max(yMin, Math.min(yMax, y)) - yMin) / (yMax - yMin)) * innerHeight;

  const { upGenes, downGenes, nonSigGenes } = useMemo(() => {
    const up: GenePoint[] = [];
    const down: GenePoint[] = [];
    const nonSig: GenePoint[] = [];
    const negLogCutoff = -Math.log10(fdrCutoff);

    for (const g of genes) {
      if (g.neg_log10_fdr >= negLogCutoff) {
        if (g.log2fc >= fcCutoff) {
          up.push(g);
        } else if (g.log2fc <= -fcCutoff) {
          down.push(g);
        } else {
          nonSig.push(g);
        }
      } else {
        nonSig.push(g);
      }
    }
    return { upGenes: up, downGenes: down, nonSigGenes: nonSig };
  }, [genes, fdrCutoff, fcCutoff]);

  const searchedGene = useMemo(() => {
    if (!searchQuery.trim()) return null;
    return (
      genes.find(
        (g) => g.gene.toLowerCase() === searchQuery.trim().toLowerCase()
      ) || null
    );
  }, [genes, searchQuery]);

  const handleGeneClick = (g: GenePoint) => {
    setSelectedGene(g);
    if (onSelectGene) onSelectGene(g);
  };

  const handleAskAiClick = (g: GenePoint) => {
    const formattedFdr = g.deseq2_fdr < 1e-10 ? "< 1e-10" : g.deseq2_fdr.toExponential(2);
    const formattedFc = `${g.log2fc > 0 ? "+" : ""}${g.log2fc}`;
    const prompt =
      locale === "en"
        ? `Please interpret the differentially expressed gene ${g.gene} (log2FC = ${formattedFc}, FDR = ${formattedFdr}) in the context of ${studyQuestion ? `[${studyQuestion}]` : "the current study"}: describe its molecular mechanism, biological pathways, and key literature.`
        : `请深入解读差异表达基因 ${g.gene}（log2FC = ${formattedFc}, FDR = ${formattedFdr}）：${studyQuestion ? `结合【${studyQuestion}】` : "结合当前实验研究"}，其具体分子机制、生物学通路与关键文献报道是什么？`;
    setComposerDraft(prompt);
    if (onAskAi) onAskAi(g.gene);
  };

  const landmarksOnPlot = useMemo(() => {
    const explicit = genes.filter((g) => g.is_landmark);
    if (explicit.length > 0) return explicit;
    const sigUp = genes.filter((g) => g.is_significant && g.log2fc > 0).sort((a, b) => a.deseq2_fdr - b.deseq2_fdr);
    const sigDown = genes.filter((g) => g.is_significant && g.log2fc < 0).sort((a, b) => a.deseq2_fdr - b.deseq2_fdr);
    return [...sigUp.slice(0, 3), ...sigDown.slice(0, 3)];
  }, [genes]);

  const selectedGeneIsSignificant = selectedGene
    ? selectedGene.deseq2_fdr <= fdrCutoff && Math.abs(selectedGene.log2fc) >= fcCutoff
    : false;

  if (genes.length === 0) {
    return (
      <div
        data-testid="volcano-empty-state"
        className="rounded-lg border border-dashed border-border/30 bg-muted/50 p-6 text-center text-sm text-muted-foreground"
      >
        {t("volcanoEmptyState")}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 text-foreground" data-testid="volcano-studio">
      {/* Top Toolbar with Interactive Cutoffs and SVG Export */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-border/20 bg-sidebar/60 p-2.5">
        <div className="flex flex-wrap items-center gap-3">
          {/* FDR Cutoff Selector */}
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Sliders className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="font-medium text-foreground">FDR:</span>
            <div className="flex items-center rounded-md border border-border/25 bg-card p-0.5 text-xs font-mono">
              {[0.01, 0.05, 0.1].map((val) => (
                <button
                  key={`fdr-${val}`}
                  type="button"
                  data-testid={`volcano-fdr-${val}`}
                  onClick={() => setFdrCutoff(val)}
                  className={`rounded px-2 py-0.5 transition cursor-pointer ${
                    fdrCutoff === val
                      ? "bg-primary text-primary-foreground font-semibold"
                      : "text-muted-foreground hover:text-foreground hover:bg-sidebar-accent"
                  }`}
                >
                  &le;{val}
                </button>
              ))}
            </div>
          </div>

          {/* Log2FC Interactive Slider & Presets */}
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">|log₂FC|:</span>
            <input
              type="range"
              min="0.5"
              max="2.5"
              step="0.1"
              data-testid="volcano-fc-slider"
              value={fcCutoff}
              onChange={(e) => setFcCutoff(Number(e.target.value))}
              className="h-1.5 w-20 cursor-pointer accent-primary"
            />
            <span className="font-mono font-bold text-primary-text w-8">
              &ge;{fcCutoff.toFixed(1)}
            </span>
            <div className="flex items-center rounded-md border border-border/25 bg-card p-0.5 text-[11px] font-mono">
              {[0.585, 1.0, 1.5, 2.0].map((val) => (
                <button
                  key={`fc-${val}`}
                  type="button"
                  data-testid={`volcano-fc-${val}`}
                  onClick={() => setFcCutoff(val)}
                  className={`rounded px-1.5 py-0.5 transition cursor-pointer ${
                    Math.abs(fcCutoff - val) < 0.01
                      ? "bg-primary text-primary-foreground font-semibold"
                      : "text-muted-foreground hover:text-foreground hover:bg-sidebar-accent"
                  }`}
                  title={t("volcanoFoldChangeTitle", { fold: Math.pow(2, val).toFixed(1) })}
                >
                  {val === 0.585 ? "1.5x" : `${Math.pow(2, val).toFixed(0)}x`}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* Quick Search */}
          <div className="relative w-40">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              data-testid="volcano-search-input"
              placeholder={t("volcanoSearchPlaceholder")}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-md border border-border/25 bg-card py-1 pl-8 pr-2 text-xs text-foreground placeholder:text-muted-foreground focus:border-border focus:outline-none"
            />
          </div>

          {/* Export SVG Button */}
          <button
            type="button"
            data-testid="volcano-export-svg-btn"
            onClick={handleExportSvg}
            className="inline-flex items-center gap-1 rounded-md border border-border/25 bg-card px-2.5 py-1 text-xs font-medium text-foreground hover:bg-sidebar-accent transition cursor-pointer"
            title={t("volcanoExportSvgTitle")}
          >
            <Download className="h-3.5 w-3.5 text-primary-text" />
            <span>{t("volcanoExportSvg")}</span>
          </button>
        </div>
      </div>

      {/* Metrics Banner */}
      <div className="grid grid-cols-4 gap-2 text-center text-xs">
        <div className="rounded border border-border/20 bg-card p-2">
          <div className="text-[11px] text-muted-foreground">{t("volcanoTotalGenes")}</div>
          <div className="font-mono font-semibold text-foreground">{genes.length.toLocaleString()}</div>
        </div>
        <div className="rounded border border-rose-500/25 bg-rose-500/10 p-2">
          <div className="text-[11px] text-rose-700 dark:text-rose-300 font-medium">{t("volcanoUpGenes")}</div>
          <div className="font-mono font-bold text-rose-700 dark:text-rose-300">{upGenes.length}</div>
        </div>
        <div className="rounded border border-blue-500/25 bg-blue-500/10 p-2">
          <div className="text-[11px] text-blue-700 dark:text-blue-300 font-medium">{t("volcanoDownGenes")}</div>
          <div className="font-mono font-bold text-blue-700 dark:text-blue-300">{downGenes.length}</div>
        </div>
        <div className="rounded border border-emerald-500/25 bg-emerald-500/10 p-2">
          <div className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">{t("volcanoThresholdTotal")}</div>
          <div className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
            {upGenes.length + downGenes.length}
          </div>
        </div>
      </div>

      {/* Main SVG Volcano Plot */}
      <div className="relative overflow-hidden rounded-lg border border-border/20 bg-card p-2">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${width} ${height}`}
          className="w-full h-auto select-none"
          style={{ maxHeight: "390px" }}
        >
          {/* Grid lines */}
          <g className="grid opacity-30">
            {[-4, -2, 0, 2, 4].map((x) => (
              <line
                key={`grid-x-${x}`}
                x1={xScale(x)}
                x2={xScale(x)}
                y1={margin.top}
                y2={margin.top + innerHeight}
                stroke="hsl(var(--muted-foreground))"
                strokeDasharray={x === 0 ? "none" : "2,2"}
                strokeWidth={x === 0 ? 1.5 : 1}
              />
            ))}
            {[10, 20, 30, 40].map((y) => (
              <line
                key={`grid-y-${y}`}
                x1={margin.left}
                x2={margin.left + innerWidth}
                y1={yScale(y)}
                y2={yScale(y)}
                stroke="hsl(var(--muted-foreground))"
                strokeDasharray="2,2"
                strokeWidth={1}
              />
            ))}
          </g>

          {/* Threshold Lines */}
          <line
            x1={margin.left}
            x2={margin.left + innerWidth}
            y1={yScale(-Math.log10(fdrCutoff))}
            y2={yScale(-Math.log10(fdrCutoff))}
            stroke="hsl(var(--muted-foreground))"
            strokeDasharray="4,4"
            strokeWidth={1.2}
          />
          <text
            x={margin.left + 5}
            y={yScale(-Math.log10(fdrCutoff)) - 4}
            fontSize={9.5}
            fill="hsl(var(--muted-foreground))"
            fontFamily="monospace"
          >
            FDR = {fdrCutoff}
          </text>

          <line
            x1={xScale(fcCutoff)}
            x2={xScale(fcCutoff)}
            y1={margin.top}
            y2={margin.top + innerHeight}
            stroke="hsl(var(--muted-foreground))"
            strokeDasharray="4,4"
            strokeWidth={1.2}
          />
          <line
            x1={xScale(-fcCutoff)}
            x2={xScale(-fcCutoff)}
            y1={margin.top}
            y2={margin.top + innerHeight}
            stroke="hsl(var(--muted-foreground))"
            strokeDasharray="4,4"
            strokeWidth={1.2}
          />

          {/* Axes */}
          <line
            x1={margin.left}
            x2={margin.left + innerWidth}
            y1={margin.top + innerHeight}
            y2={margin.top + innerHeight}
            stroke="hsl(var(--foreground) / 0.65)"
            strokeWidth={1.5}
          />
          <line
            x1={margin.left}
            x2={margin.left}
            y1={margin.top}
            y2={margin.top + innerHeight}
            stroke="hsl(var(--foreground) / 0.65)"
            strokeWidth={1.5}
          />

          {/* X-Axis Ticks */}
          {[-6, -4, -2, 0, 2, 4, 6].map((x) => (
            <g key={`x-tick-${x}`} transform={`translate(${xScale(x)}, ${margin.top + innerHeight})`}>
              <line y2={4} stroke="hsl(var(--foreground) / 0.65)" />
              <text y={15} textAnchor="middle" fontSize={10} fill="hsl(var(--muted-foreground))" fontFamily="monospace">
                {x > 0 ? `+${x}` : x}
              </text>
            </g>
          ))}
          <text
            x={margin.left + innerWidth / 2}
            y={height - 6}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="hsl(var(--foreground))"
          >
            log₂ (Fold Change)
          </text>

          {/* Y-Axis Ticks */}
          {[0, 10, 20, 30, 40].map((y) => (
            <g key={`y-tick-${y}`} transform={`translate(${margin.left}, ${yScale(y)})`}>
              <line x2={-4} stroke="hsl(var(--foreground) / 0.65)" />
              <text x={-6} y={3.5} textAnchor="end" fontSize={10} fill="hsl(var(--muted-foreground))" fontFamily="monospace">
                {y}
              </text>
            </g>
          ))}
          <text
            transform={`rotate(-90, 14, ${margin.top + innerHeight / 2})`}
            x={14}
            y={margin.top + innerHeight / 2}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="hsl(var(--foreground))"
          >
            -log₁₀ (FDR)
          </text>

          {/* Background points */}
          {nonSigGenes.map((g, i) => (
            <circle
              key={`nonsig-${g.gene}-${i}`}
              cx={xScale(g.log2fc)}
              cy={yScale(g.neg_log10_fdr)}
              r={1.8}
              fill="hsl(var(--muted-foreground) / 0.45)"
              opacity={0.55}
            />
          ))}

          {/* Down-regulated points */}
          {downGenes.map((g) => {
            const isSelected = selectedGene?.gene === g.gene;
            return (
              <circle
                key={`down-${g.gene}`}
                cx={xScale(g.log2fc)}
                cy={yScale(g.neg_log10_fdr)}
                r={isSelected ? 5.5 : 3.2}
                fill={isSelected ? "#2563eb" : "#3b82f6"}
                stroke={isSelected ? "hsl(var(--card))" : "none"}
                strokeWidth={isSelected ? 2 : 0}
                opacity={0.88}
                className="cursor-pointer transition-all hover:scale-150 hover:opacity-100"
                onMouseEnter={() => setHoveredGene(g)}
                onMouseLeave={() => setHoveredGene(null)}
                onClick={() => handleGeneClick(g)}
              />
            );
          })}

          {/* Up-regulated points */}
          {upGenes.map((g) => {
            const isSelected = selectedGene?.gene === g.gene;
            return (
              <circle
                key={`up-${g.gene}`}
                cx={xScale(g.log2fc)}
                cy={yScale(g.neg_log10_fdr)}
                r={isSelected ? 5.5 : 3.2}
                fill={isSelected ? "#dc2626" : "#ef4444"}
                stroke={isSelected ? "hsl(var(--card))" : "none"}
                strokeWidth={isSelected ? 2 : 0}
                opacity={0.88}
                className="cursor-pointer transition-all hover:scale-150 hover:opacity-100"
                onMouseEnter={() => setHoveredGene(g)}
                onMouseLeave={() => setHoveredGene(null)}
                onClick={() => handleGeneClick(g)}
              />
            );
          })}

          {/* Searched Gene Halo */}
          {searchedGene && (
            <g>
              <circle
                cx={xScale(searchedGene.log2fc)}
                cy={yScale(searchedGene.neg_log10_fdr)}
                r={10}
                fill="none"
                stroke="#eab308"
                strokeWidth={2.5}
                className="animate-ping opacity-75"
              />
              <circle
                cx={xScale(searchedGene.log2fc)}
                cy={yScale(searchedGene.neg_log10_fdr)}
                r={5.5}
                fill="#eab308"
                stroke="hsl(var(--card))"
                strokeWidth={1.5}
              />
            </g>
          )}

          {/* Landmark Callout Pins */}
          {landmarksOnPlot.map((g) => {
            const cx = xScale(g.log2fc);
            const cy = yScale(g.neg_log10_fdr);
            const isUp = g.log2fc > 0;
            const textX = isUp ? cx + 10 : cx - 10;
            const textAnchor = isUp ? "start" : "end";

            return (
              <g key={`landmark-pin-${g.gene}`} className="cursor-pointer" onClick={() => handleGeneClick(g)}>
                <line x1={cx} y1={cy} x2={textX} y2={cy - 10} stroke="hsl(var(--muted-foreground))" strokeWidth={1} />
                <circle cx={cx} cy={cy} r={4} fill={isUp ? "#dc2626" : "#2563eb"} stroke="hsl(var(--card))" strokeWidth={1.2} />
                <rect
                  x={isUp ? textX - 2 : textX - 58}
                  y={cy - 21}
                  width={60}
                  height={15}
                  rx={3}
                  fill="hsl(var(--popover))"
                  stroke="hsl(var(--border) / 0.35)"
                  strokeWidth={0.8}
                  opacity={0.95}
                />
                <text
                  x={isUp ? textX + 2 : textX - 4}
                  y={cy - 10}
                  textAnchor={textAnchor}
                  fontSize={9.5}
                  fontWeight="bold"
                  fill="hsl(var(--popover-foreground))"
                  fontFamily="monospace"
                >
                  {g.gene}
                </text>
              </g>
            );
          })}
        </svg>

        {/* Tooltip */}
        {hoveredGene && (
          <div
            className="pointer-events-none absolute z-20 rounded-md border border-border/30 bg-popover px-2 py-1 text-xs text-popover-foreground shadow-lg backdrop-blur-xs"
            style={{
              left: `${Math.min(Math.max(xScale(hoveredGene.log2fc) - 50, 10), width - 140)}px`,
              top: `${Math.max(yScale(hoveredGene.neg_log10_fdr) - 45, 10)}px`,
            }}
          >
            <div className="flex items-center gap-1 font-bold">
              <span>{hoveredGene.gene}</span>
              <span
                className={`rounded px-1 text-[9px] text-white ${
                  hoveredGene.log2fc > 0 ? "bg-rose-600" : "bg-blue-600"
                }`}
              >
                {hoveredGene.log2fc > 0 ? "Up" : "Down"}
              </span>
            </div>
            <div className="font-mono text-[10px] text-muted-foreground">
              log₂FC: {hoveredGene.log2fc > 0 ? "+" : ""}{hoveredGene.log2fc}
            </div>
            <div className="font-mono text-[10px] text-muted-foreground">
              FDR: {hoveredGene.deseq2_fdr < 1e-10 ? "< 1e-10" : hoveredGene.deseq2_fdr.toExponential(2)}
            </div>
          </div>
        )}
      </div>

      {/* Selected Gene Inspector */}
      {selectedGene && (
        <div className="rounded-lg border border-border/20 bg-sidebar/50 p-3">
          <div className="flex items-start justify-between gap-2.5">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm font-bold text-foreground">
                  {selectedGene.gene}
                </span>
                {selectedGene.title && (
                  <span className="text-xs text-muted-foreground font-medium">
                    ({selectedGene.title})
                  </span>
                )}
                <span
                  className={`inline-flex items-center rounded-full px-2 py-0.2 text-[11px] font-semibold ${
                    !selectedGeneIsSignificant
                      ? "bg-muted text-muted-foreground border border-border/20"
                      : selectedGene.log2fc > 0
                      ? "bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/25"
                      : "bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-500/25"
                  }`}
                >
                  {selectedGeneIsSignificant
                    ? selectedGene.log2fc > 0 ? t("volcanoSigUp") : t("volcanoSigDown")
                    : t("volcanoNotSig")}{" "}
                  ({selectedGene.log2fc > 0 ? "+" : ""}{selectedGene.log2fc})
                </span>
                <span className="font-mono text-[11px] text-muted-foreground">
                  FDR = {selectedGene.deseq2_fdr < 1e-10 ? "< 1e-10" : selectedGene.deseq2_fdr.toExponential(2)}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-foreground/85">
                {selectedGene.detail ||
                  (selectedGeneIsSignificant
                    ? t("volcanoDefaultSigDetail")
                    : t("volcanoDefaultNotSigDetail"))}
              </p>
            </div>

            <div className="shrink-0 flex items-center gap-2">
              {onOpenValidationStudio && (
                <button
                  type="button"
                  data-testid="volcano-design-primers-btn"
                  onClick={() => onOpenValidationStudio(selectedGene.gene)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-1.5 text-xs font-medium text-emerald-800 dark:text-emerald-200 hover:bg-emerald-500/25 transition cursor-pointer"
                  title={t("volcanoDesignPrimersTitle")}
                >
                  <FlaskConical className="h-3.5 w-3.5" />
                  <span>{t("volcanoDesignPrimers")}</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => handleAskAiClick(selectedGene)}
                className="inline-flex items-center gap-1.5 rounded-md border border-border bg-primary px-2.5 py-1.5 text-xs font-medium text-primary-foreground hover:brightness-95 transition cursor-pointer"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>{t("volcanoAskAi")}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
