import React, { useState, useMemo } from "react";
import {
  Layers,
  Search,
  Download,
  Star,
  ArrowUpRight,
  ArrowDownRight,
  CheckCircle2,
  SlidersHorizontal,
  FileSpreadsheet,
  Activity,
} from "lucide-react";
import benchmarkData from "./benchmarkData.json";
import { GeneExpressionSlopeCard } from "./GeneExpressionSlopeCard";
import { downloadSvgElement } from "../../utils/exportUtils";

export interface HeatmapSample {
  id: string;
  dex: "control" | "treated" | string;
  donor: string;
  geo_id: string;
}

export interface HeatmapGene {
  gene: string;
  log2fc: number;
  fdr: number;
  is_landmark?: boolean;
  title?: string;
  samples: Record<
    string,
    {
      raw: number;
      log2cpm: number;
      zscore: number;
    }
  >;
}

interface ExpressionHeatmapStudioProps {
  customGenes?: HeatmapGene[];
  customSamples?: HeatmapSample[];
  onSelectGene?: (gene: string) => void;
  selectedGene?: string;
}

const DONOR_COLORS: Record<string, string> = {
  N61311: "#8b5cf6",
  N052611: "#f59e0b",
  N080611: "#06b6d4",
  N061011: "#ec4899",
};

// Z-score color mapper: -2.5 (deep blue) -> 0 (white) -> +2.5 (deep red)
function getZScoreColor(z: number): string {
  const clamped = Math.max(-2.5, Math.min(2.5, z));
  const t = clamped / 2.5; // -1 to +1

  if (t < 0) {
    // Blue to White: from #1d4ed8 (29, 78, 216) to #ffffff (255, 255, 255)
    const factor = 1 + t; // 0 to 1
    const r = Math.round(29 + (255 - 29) * factor);
    const g = Math.round(78 + (255 - 78) * factor);
    const b = Math.round(216 + (255 - 216) * factor);
    return `rgb(${r}, ${g}, ${b})`;
  } else {
    // White to Red: from #ffffff (255, 255, 255) to #b91c1c (185, 28, 28)
    const r = Math.round(255 - (255 - 185) * t);
    const g = Math.round(255 - (255 - 28) * t);
    const b = Math.round(255 - (255 - 28) * t);
    return `rgb(${r}, ${g}, ${b})`;
  }
}

// Log2CPM color mapper: 0 (deep slate) -> 12 (bright amber)
function getCpmColor(cpm: number): string {
  const clamped = Math.max(0, Math.min(12, cpm));
  const t = clamped / 12; // 0 to 1
  // Dark slate #0f172a to amber-400 #fbbf24
  const r = Math.round(15 + (251 - 15) * t);
  const g = Math.round(23 + (191 - 23) * t);
  const b = Math.round(42 + (36 - 42) * t);
  return `rgb(${r}, ${g}, ${b})`;
}

export function ExpressionHeatmapStudio({
  customGenes,
  customSamples,
  onSelectGene,
  selectedGene: controlledGene,
}: ExpressionHeatmapStudioProps) {
  const rawHeatmap = (benchmarkData as any).heatmap || { samples: [], genes: [] };
  const samples: HeatmapSample[] = customSamples || rawHeatmap.samples;
  const allGenes: HeatmapGene[] = customGenes || rawHeatmap.genes;

  const [searchTerm, setSearchTerm] = useState("");
  const [filterMode, setFilterMode] = useState<"all" | "landmark" | "up" | "down">("all");
  const [metricMode, setMetricMode] = useState<"zscore" | "log2cpm">("zscore");
  const [activeGene, setActiveGene] = useState<string>(controlledGene || "CRISPLD2");
  const [hoveredCell, setHoveredCell] = useState<{
    gene: string;
    sampleId: string;
    val: number;
    raw: number;
    log2cpm: number;
    zscore: number;
  } | null>(null);

  // Filter and sort genes
  const filteredGenes = useMemo(() => {
    return allGenes.filter((g) => {
      const matchSearch =
        !searchTerm.trim() ||
        g.gene.toLowerCase().includes(searchTerm.toLowerCase().trim()) ||
        (g.title && g.title.toLowerCase().includes(searchTerm.toLowerCase().trim()));

      if (!matchSearch) return false;

      if (filterMode === "landmark") return Boolean(g.is_landmark);
      if (filterMode === "up") return g.log2fc > 0;
      if (filterMode === "down") return g.log2fc < 0;
      return true;
    });
  }, [allGenes, searchTerm, filterMode]);

  const handleGeneClick = (geneName: string) => {
    setActiveGene(geneName);
    if (onSelectGene) {
      onSelectGene(geneName);
    }
  };

  // Export CSV
  const handleExportCsv = () => {
    const headers = ["Gene", "Title", "Log2FC", "FDR", ...samples.map((s) => `${s.id}_${s.dex}`)];
    const rows = filteredGenes.map((g) => {
      const row = [
        g.gene,
        `"${g.title || ""}"`,
        g.log2fc.toFixed(3),
        g.fdr.toExponential(3),
      ];
      samples.forEach((s) => {
        const sampleData = g.samples[s.id];
        const val = metricMode === "zscore" ? sampleData?.zscore ?? 0 : sampleData?.log2cpm ?? 0;
        row.push(val.toString());
      });
      return row.join(",");
    });
    const csvContent = [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", `DEG_Expression_Heatmap_${metricMode}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  // Export standalone publication SVG
  const handleExportSvg = () => {
    const svgWidth = 680;
    const rowHeight = 16;
    const colWidth = 42;
    const startX = 130;
    const startY = 70;
    const svgHeight = startY + filteredGenes.length * rowHeight + 40;

    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("width", svgWidth.toString());
    svg.setAttribute("height", svgHeight.toString());
    svg.setAttribute("viewBox", `0 0 ${svgWidth} ${svgHeight}`);

    const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    bg.setAttribute("width", "100%");
    bg.setAttribute("height", "100%");
    bg.setAttribute("fill", "#ffffff");
    svg.appendChild(bg);

    const title = document.createElementNS("http://www.w3.org/2000/svg", "text");
    title.setAttribute("x", "20");
    title.setAttribute("y", "28");
    title.setAttribute("font-family", "sans-serif");
    title.setAttribute("font-size", "13");
    title.setAttribute("font-weight", "bold");
    title.setAttribute("fill", "#0f172a");
    title.textContent = `DEG Expression Heatmap (${metricMode.toUpperCase()})`;
    svg.appendChild(title);

    // Annotation tracks
    samples.forEach((s, colIdx) => {
      const x = startX + colIdx * colWidth;
      const cBox = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      cBox.setAttribute("x", x.toString());
      cBox.setAttribute("y", (startY - 32).toString());
      cBox.setAttribute("width", (colWidth - 2).toString());
      cBox.setAttribute("height", "12");
      cBox.setAttribute("fill", s.dex === "treated" ? "#f43f5e" : "#64748b");
      svg.appendChild(cBox);

      const dBox = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      dBox.setAttribute("x", x.toString());
      dBox.setAttribute("y", (startY - 16).toString());
      dBox.setAttribute("width", (colWidth - 2).toString());
      dBox.setAttribute("height", "12");
      dBox.setAttribute("fill", DONOR_COLORS[s.donor] || "#64748b");
      svg.appendChild(dBox);

      const sText = document.createElementNS("http://www.w3.org/2000/svg", "text");
      sText.setAttribute("x", (x + colWidth / 2 - 1).toString());
      sText.setAttribute("y", (startY - 36).toString());
      sText.setAttribute("text-anchor", "middle");
      sText.setAttribute("font-family", "monospace");
      sText.setAttribute("font-size", "7.5");
      sText.setAttribute("fill", "#475569");
      sText.textContent = s.id.slice(-4);
      svg.appendChild(sText);
    });

    // Rows
    filteredGenes.forEach((g, rowIdx) => {
      const y = startY + rowIdx * rowHeight;
      const gText = document.createElementNS("http://www.w3.org/2000/svg", "text");
      gText.setAttribute("x", (startX - 8).toString());
      gText.setAttribute("y", (y + 11).toString());
      gText.setAttribute("text-anchor", "end");
      gText.setAttribute("font-family", "monospace");
      gText.setAttribute("font-size", "9.5");
      gText.setAttribute("font-weight", "bold");
      gText.setAttribute("fill", "#1e293b");
      gText.textContent = g.gene;
      svg.appendChild(gText);

      samples.forEach((s, colIdx) => {
        const x = startX + colIdx * colWidth;
        const sData = g.samples[s.id] || { raw: 0, log2cpm: 0, zscore: 0 };
        const cell = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        cell.setAttribute("x", x.toString());
        cell.setAttribute("y", y.toString());
        cell.setAttribute("width", (colWidth - 2).toString());
        cell.setAttribute("height", (rowHeight - 2).toString());
        cell.setAttribute("fill", metricMode === "zscore" ? getZScoreColor(sData.zscore) : getCpmColor(sData.log2cpm));
        svg.appendChild(cell);
      });
    });

    downloadSvgElement(svg, `DEG_Heatmap_${metricMode}.svg`);
  };

  return (
    <div className="flex flex-col gap-4 text-slate-800" data-testid="expression-heatmap-studio">
      {/* Executive Finding Callout */}
      <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 p-3.5 text-xs leading-relaxed text-indigo-950 shadow-2xs">
        <div className="flex items-center gap-2 font-bold text-indigo-900 mb-1">
          <CheckCircle2 className="h-4 w-4 text-indigo-600" />
          <span>核心生物学发现：给药处理呈现高度一致的转录组重塑 (Transcriptomic Remodeling)</span>
        </div>
        <p className="text-indigo-900/90">
          基于 4 位人类原代气道平滑肌供体的全转录组测序，<strong>Top 40 高置信差异基因在红蓝 Z-score 热图中展现出整齐划一的聚类特征</strong>。处理组（Treated）样本中，糖皮质激素经典应答靶标（如 <span className="font-semibold text-rose-700">CRISPLD2</span>、<span className="font-semibold text-rose-700">FKBP5</span>、<span className="font-semibold text-rose-700">DUSP1</span>）在所有供体中均高度上调（深红）；而促炎黏附分子 <span className="font-semibold text-blue-700">VCAM1</span> 与趋化因子 <span className="font-semibold text-blue-700">CXCL12</span> 则在全供体中协同下调（深蓝），证明药物表型效应完全跨越了个体基线异质性。
        </p>
      </div>

      {/* Interactive Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-slate-200 bg-slate-50/80 px-3.5 py-2.5 shadow-2xs">
        <div className="flex flex-wrap items-center gap-2">
          {/* Search */}
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              data-testid="heatmap-search-input"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="搜索基因 / 描述 (如 CRISPLD2)..."
              className="h-7 w-48 rounded-md border border-slate-300 bg-white pl-8 pr-2.5 text-xs text-slate-800 placeholder-slate-400 focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
            />
          </div>

          {/* Filter Pills */}
          <div className="flex items-center rounded-md border border-slate-200 bg-white p-0.5 text-xs font-medium text-slate-600 shadow-2xs">
            <button
              type="button"
              data-testid="heatmap-filter-all"
              onClick={() => setFilterMode("all")}
              className={`rounded px-2 py-0.5 transition ${
                filterMode === "all" ? "bg-indigo-600 text-white font-semibold shadow-2xs" : "hover:text-slate-900"
              }`}
            >
              全部 ({allGenes.length})
            </button>
            <button
              type="button"
              data-testid="heatmap-filter-landmark"
              onClick={() => setFilterMode("landmark")}
              className={`flex items-center gap-1 rounded px-2 py-0.5 transition ${
                filterMode === "landmark" ? "bg-indigo-600 text-white font-semibold shadow-2xs" : "hover:text-slate-900"
              }`}
            >
              <Star className="h-3 w-3 fill-amber-300 text-amber-300" />
              <span>标志靶标</span>
            </button>
            <button
              type="button"
              data-testid="heatmap-filter-up"
              onClick={() => setFilterMode("up")}
              className={`flex items-center gap-0.5 rounded px-2 py-0.5 transition ${
                filterMode === "up" ? "bg-rose-600 text-white font-semibold shadow-2xs" : "hover:text-slate-900"
              }`}
            >
              <ArrowUpRight className="h-3 w-3" />
              <span>上调</span>
            </button>
            <button
              type="button"
              data-testid="heatmap-filter-down"
              onClick={() => setFilterMode("down")}
              className={`flex items-center gap-0.5 rounded px-2 py-0.5 transition ${
                filterMode === "down" ? "bg-blue-600 text-white font-semibold shadow-2xs" : "hover:text-slate-900"
              }`}
            >
              <ArrowDownRight className="h-3 w-3" />
              <span>下调</span>
            </button>
          </div>

          {/* Metric Selector */}
          <div className="flex items-center gap-1 text-xs text-slate-500 pl-1">
            <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
            <span className="text-[11px] text-slate-500">标度:</span>
            <select
              data-testid="heatmap-metric-select"
              value={metricMode}
              onChange={(e) => setMetricMode(e.target.value as any)}
              className="h-7 rounded-md border border-slate-300 bg-white px-2 text-xs font-medium text-slate-700 focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500"
            >
              <option value="zscore">Z-score (行标准化红蓝)</option>
              <option value="log2cpm">log2(CPM+1) (绝对丰度)</option>
            </select>
          </div>
        </div>

        {/* Export Buttons */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="heatmap-export-svg-btn"
            onClick={handleExportSvg}
            className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50 hover:text-slate-900 transition"
            title="导出高分辨率出版级 SVG 矢量热图"
          >
            <Download className="h-3.5 w-3.5 text-indigo-600" />
            <span>导出矢量图 (SVG)</span>
          </button>
          <button
            type="button"
            data-testid="heatmap-export-csv-btn"
            onClick={handleExportCsv}
            className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50 hover:text-slate-900 transition"
            title="导出当前筛选表达矩阵 CSV"
          >
            <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
            <span>导出矩阵 (CSV)</span>
          </button>
        </div>
      </div>

      {/* Main Heatmap Visual Area */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* Left: Heatmap Canvas / Table */}
        <div className="lg:col-span-7 flex flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          {/* Top Annotation Tracks (Condition & Donor) */}
          <div className="flex items-start mb-2">
            {/* Left Placeholder for Gene Labels */}
            <div className="w-32 shrink-0 text-right pr-3 pb-1 text-[11px] font-semibold text-slate-400 flex flex-col justify-end">
              <span className="h-5 flex items-center justify-end text-[10px] text-slate-500">
                处理分组 (Dex)
              </span>
              <span className="h-5 flex items-center justify-end text-[10px] text-slate-500">
                供体批次 (Donor)
              </span>
            </div>

            {/* Columns for Samples */}
            <div className="flex-1 grid grid-cols-8 gap-1">
              {/* Condition Row */}
              {samples.map((s) => {
                const isTreated = s.dex === "treated";
                return (
                  <div
                    key={`ann-cond-${s.id}`}
                    className={`h-5 rounded-xs flex items-center justify-center text-[10px] font-bold text-white shadow-2xs select-none ${
                      isTreated ? "bg-rose-500" : "bg-slate-500"
                    }`}
                    title={`${s.id}: ${isTreated ? "Treated (+Dex)" : "Control (Vehicle)"}`}
                  >
                    {isTreated ? "Trt" : "Ctrl"}
                  </div>
                );
              })}

              {/* Donor Row */}
              {samples.map((s) => {
                const color = DONOR_COLORS[s.donor] || "#64748b";
                return (
                  <div
                    key={`ann-donor-${s.id}`}
                    style={{ backgroundColor: color }}
                    className="h-5 rounded-xs flex items-center justify-center text-[10px] font-semibold text-white shadow-2xs select-none"
                    title={`Donor: ${s.donor} (${s.id})`}
                  >
                    {s.donor.slice(1, 4)}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Heatmap Rows Container */}
          <div
            className="flex flex-col gap-1 max-h-[440px] overflow-y-auto pr-1 select-none"
            data-testid="heatmap-matrix-container"
          >
            {filteredGenes.map((g) => {
              const isSelected = activeGene === g.gene;
              return (
                <div
                  key={`heatmap-row-${g.gene}`}
                  onClick={() => handleGeneClick(g.gene)}
                  className={`flex items-center group cursor-pointer rounded transition ${
                    isSelected ? "bg-indigo-50/90 ring-1 ring-indigo-400" : "hover:bg-slate-50"
                  }`}
                  data-testid={`heatmap-row-${g.gene}`}
                >
                  {/* Row Label (Gene Symbol + Landmark Pin) */}
                  <div className="w-32 shrink-0 pr-3 flex items-center justify-end gap-1 text-right">
                    {g.is_landmark && (
                      <Star className="h-3 w-3 fill-amber-400 text-amber-500 shrink-0" />
                    )}
                    <span
                      className={`text-xs font-mono font-medium truncate ${
                        isSelected
                          ? "text-indigo-700 font-bold"
                          : g.log2fc > 0
                          ? "text-slate-800"
                          : "text-slate-600"
                      }`}
                      title={`${g.gene} (log2FC: ${g.log2fc.toFixed(2)}, FDR: ${g.fdr.toExponential(2)})`}
                    >
                      {g.gene}
                    </span>
                    <span
                      className={`text-[9px] px-1 py-0.2 rounded font-mono ${
                        g.log2fc > 0 ? "text-rose-600 bg-rose-50" : "text-blue-600 bg-blue-50"
                      }`}
                    >
                      {g.log2fc > 0 ? "+" : ""}
                      {g.log2fc.toFixed(1)}
                    </span>
                  </div>

                  {/* Sample Expression Cells */}
                  <div className="flex-1 grid grid-cols-8 gap-1 py-0.5">
                    {samples.map((s) => {
                      const sampleData = g.samples[s.id] || { raw: 0, log2cpm: 0, zscore: 0 };
                      const color =
                        metricMode === "zscore"
                          ? getZScoreColor(sampleData.zscore)
                          : getCpmColor(sampleData.log2cpm);
                      const isHovered =
                        hoveredCell?.gene === g.gene && hoveredCell?.sampleId === s.id;

                      return (
                        <div
                          key={`cell-${g.gene}-${s.id}`}
                          style={{ backgroundColor: color }}
                          onMouseEnter={() =>
                            setHoveredCell({
                              gene: g.gene,
                              sampleId: s.id,
                              val:
                                metricMode === "zscore" ? sampleData.zscore : sampleData.log2cpm,
                              raw: sampleData.raw,
                              log2cpm: sampleData.log2cpm,
                              zscore: sampleData.zscore,
                            })
                          }
                          onMouseLeave={() => setHoveredCell(null)}
                          className={`h-5 rounded-2xs transition-transform ${
                            isHovered
                              ? "scale-110 shadow-md ring-2 ring-slate-900 z-10"
                              : "hover:scale-105"
                          }`}
                        />
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Color Scale Legend */}
          <div className="mt-4 pt-3 border-t border-slate-200 flex items-center justify-between text-xs text-slate-500">
            <div className="flex items-center gap-3">
              <span className="font-semibold text-slate-700">图例 (Color Scale):</span>
              {metricMode === "zscore" ? (
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-[11px] text-blue-700 font-bold">-2.5</span>
                  <div
                    className="h-3 w-28 rounded-sm shadow-2xs"
                    style={{
                      background: "linear-gradient(to right, #1d4ed8, #ffffff, #b91c1c)",
                    }}
                  />
                  <span className="font-mono text-[11px] text-rose-700 font-bold">+2.5</span>
                  <span className="text-[10px] text-slate-400 pl-1">(Z-score 相对表达)</span>
                </div>
              ) : (
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-[11px] text-slate-800">0</span>
                  <div
                    className="h-3 w-28 rounded-sm shadow-2xs"
                    style={{
                      background: "linear-gradient(to right, #0f172a, #fbbf24)",
                    }}
                  />
                  <span className="font-mono text-[11px] text-amber-700 font-bold">12+</span>
                  <span className="text-[10px] text-slate-400 pl-1">(log2(CPM+1) 绝对计数)</span>
                </div>
              )}
            </div>

            <div className="flex items-center gap-3 text-[11px]">
              <div className="flex items-center gap-1">
                <div className="h-2.5 w-2.5 rounded-xs bg-slate-500" />
                <span>Control (对照)</span>
              </div>
              <div className="flex items-center gap-1">
                <div className="h-2.5 w-2.5 rounded-xs bg-rose-500" />
                <span>Treated (+Dex)</span>
              </div>
            </div>
          </div>

          {/* Active Cell Tooltip Footer */}
          <div className="mt-2 text-[11px] h-6 flex items-center text-slate-600 bg-slate-50 px-2.5 rounded border border-slate-200/80">
            {hoveredCell ? (
              <span>
                <strong>{hoveredCell.gene}</strong> · 样本 <strong>{hoveredCell.sampleId}</strong> (
                {samples.find((s) => s.id === hoveredCell.sampleId)?.dex === "treated"
                  ? "Treated"
                  : "Control"}
                ) · 原始计数: <strong>{hoveredCell.raw.toLocaleString()}</strong> · log2CPM:{" "}
                <strong>{hoveredCell.log2cpm}</strong> · Z-Score:{" "}
                <strong
                  className={
                    hoveredCell.zscore > 0
                      ? "text-rose-600"
                      : hoveredCell.zscore < 0
                      ? "text-blue-600"
                      : "text-slate-700"
                  }
                >
                  {hoveredCell.zscore > 0 ? "+" : ""}
                  {hoveredCell.zscore}
                </strong>
              </span>
            ) : (
              <span className="text-slate-400">鼠标悬停单元格查看样本具体表达数值；点击基因行在右侧检视配对表达谱。</span>
            )}
          </div>
        </div>

        {/* Right: Selected Gene Inspector (Slope Profile) */}
        <div className="lg:col-span-5 flex flex-col gap-3">
          <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-indigo-600" />
                <h3 className="text-xs font-bold text-slate-900">
                  当前聚焦靶点表达谱：<span className="font-mono text-indigo-600">{activeGene}</span>
                </h3>
              </div>
              <span className="text-[10px] bg-indigo-50 text-indigo-700 font-semibold px-2 py-0.5 rounded border border-indigo-100">
                4 对配对轨迹
              </span>
            </div>

            {/* Embedded Gene Expression Slope Card */}
            <div className="border-t border-slate-100 pt-2">
              <GeneExpressionSlopeCard
                gene={activeGene}
                log2fc={filteredGenes.find((g) => g.gene === activeGene)?.log2fc}
                fdr={filteredGenes.find((g) => g.gene === activeGene)?.fdr}
              />
            </div>
          </div>

          {/* Quick Annotation / Gene Summary Card */}
          {(() => {
            const geneObj = allGenes.find((g) => g.gene === activeGene);
            if (!geneObj) return null;
            return (
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5 text-xs text-slate-700 leading-relaxed shadow-2xs">
                <div className="font-semibold text-slate-900 mb-1 flex items-center gap-1.5">
                  <Star className="h-3.5 w-3.5 text-amber-500 fill-amber-400" />
                  <span>{geneObj.gene} 功能与生物学定位</span>
                </div>
                <p className="text-slate-600">
                  {geneObj.title || "经典转录组应答基因，在气道平滑肌组织或免疫应答中具备关键调控功能。"}
                </p>
                <div className="mt-2 grid grid-cols-2 gap-2 text-[11px] font-mono bg-white p-2 rounded border border-slate-200">
                  <div>
                    <span className="text-slate-400">效应量 (Log2FC): </span>
                    <span className={geneObj.log2fc > 0 ? "text-rose-600 font-bold" : "text-blue-600 font-bold"}>
                      {geneObj.log2fc > 0 ? "+" : ""}{geneObj.log2fc.toFixed(3)}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400">显著性 (FDR): </span>
                    <span className="text-slate-900 font-bold">{geneObj.fdr.toExponential(2)}</span>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      </div>
    </div>
  );
}
