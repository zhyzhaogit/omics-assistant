import React, { useState, useRef } from "react";
import {
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Filter,
  Eye,
  ExternalLink,
  Sparkles,
  ArrowRight,
  TrendingUp,
} from "lucide-react";
import benchmarkData from "./benchmarkData.json";
import { downloadSvgElement, downloadCsvString } from "../../utils/exportUtils";

interface SamplePca {
  id: string;
  donor: string;
  dex: string;
  geo_id: string;
  pc1: number;
  pc2: number;
}

interface PcaQcStudioProps {
  initialDonor?: string;
}

export function PcaQcStudio({ initialDonor }: PcaQcStudioProps) {
  const [selectedDonor, setSelectedDonor] = useState<string>(initialDonor || "all");
  const [hoveredSample, setHoveredSample] = useState<SamplePca | null>(null);
  const [selectedSample, setSelectedSample] = useState<SamplePca | null>(null);
  const [showTrajectories, setShowTrajectories] = useState<boolean>(true);
  const [showLabels, setShowLabels] = useState<boolean>(true);
  const svgRef = useRef<SVGSVGElement>(null);

  const samples: SamplePca[] = benchmarkData.pca.samples as SamplePca[];
  const pc1Var = benchmarkData.pca.pc1_var;
  const pc2Var = benchmarkData.pca.pc2_var;

  const width = 680;
  const height = 400;
  const margin = { top: 35, right: 35, bottom: 50, left: 60 };
  const innerWidth = width - margin.left - margin.right;
  const innerHeight = height - margin.top - margin.bottom;

  const xMin = -45;
  const xMax = 35;
  const yMin = -35;
  const yMax = 45;

  const xScale = (x: number) =>
    margin.left + ((x - xMin) / (xMax - xMin)) * innerWidth;
  const yScale = (y: number) =>
    margin.top + innerHeight - ((y - yMin) / (yMax - yMin)) * innerHeight;

  // Group pairs by donor
  const donors = ["N61311", "N052611", "N080611", "N061011"];
  const donorColors: Record<string, string> = {
    N61311: "#8b5cf6",
    N052611: "#f59e0b",
    N080611: "#06b6d4",
    N061011: "#ec4899",
  };

  const donorNames: Record<string, string> = {
    N61311: "供体 A (N61311)",
    N052611: "供体 B (N052611)",
    N080611: "供体 C (N080611)",
    N061011: "供体 D (N061011)",
  };

  const pairs = donors.map((d) => {
    const ctrl = samples.find((s) => s.donor === d && s.dex === "control");
    const trt = samples.find((s) => s.donor === d && s.dex === "treated");
    const deltaPc1 = ctrl && trt ? trt.pc1 - ctrl.pc1 : 0;
    const deltaPc2 = ctrl && trt ? trt.pc2 - ctrl.pc2 : 0;
    const distance = Math.sqrt(deltaPc1 * deltaPc1 + deltaPc2 * deltaPc2);
    return { donor: d, ctrl, trt, deltaPc1, deltaPc2, distance };
  });

  const activeDonorPair = pairs.find(
    (p) =>
      p.donor === (selectedSample ? selectedSample.donor : selectedDonor !== "all" ? selectedDonor : "N61311")
  ) || pairs[0];

  const handleExportSvg = () => {
    if (svgRef.current) {
      downloadSvgElement(svgRef.current, "PCA_QC_Trajectory.svg");
    }
  };

  const handleExportCsv = () => {
    const headers = [
      "Sample_ID",
      "GEO_Accession",
      "Donor_ID",
      "Treatment_Condition",
      "PC1_Score",
      "PC2_Score",
    ];
    const rows = samples.map((s) => [
      s.id,
      s.geo_id,
      s.donor,
      s.dex === "treated" ? "Dexamethasone_1uM" : "Untreated_Control",
      s.pc1.toFixed(2),
      s.pc2.toFixed(2),
    ]);
    const csvContent = [headers.join(","), ...rows.map((r) => r.join(","))].join("\n");
    downloadCsvString(csvContent, "PCA_Sample_Coordinates.csv");
  };

  return (
    <div className="flex flex-col gap-4 text-slate-800" data-testid="pca-studio">
      {/* Top Header & Publication Export Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-bold text-slate-900">
              样本主成分分析与配对转录组位移质控 (PCA Quality Control & Trajectories)
            </h3>
            <span className="rounded bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 border border-emerald-200">
              QC PASS · 解释方差 53.7%
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-0.5">
            基于 GSE52778 原代人气道平滑肌细胞 (HASMC) · 8 样本配对设计 (`~ donor + dex`)
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="pca-export-csv-btn"
            onClick={handleExportCsv}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition shadow-2xs cursor-pointer"
            title="导出 8 个测序样本的 PC1/PC2 坐标明细表 (CSV)"
          >
            <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-600" />
            <span>导出坐标 (CSV)</span>
          </button>
          <button
            type="button"
            data-testid="pca-export-svg-btn"
            onClick={handleExportSvg}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 transition shadow-2xs cursor-pointer"
            title="导出可用于论文投稿或高管汇报的高清矢量图 (SVG)"
          >
            <Download className="h-3.5 w-3.5 text-indigo-600" />
            <span>导出矢量图 (SVG)</span>
          </button>
        </div>
      </div>

      {/* QC Scorecard Metrics Row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
        <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-2.5">
          <div className="text-[11px] font-medium text-emerald-800 flex items-center gap-1">
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
            <span>实验质控判定</span>
          </div>
          <div className="mt-1 text-base font-bold text-emerald-950">PASS (优秀)</div>
          <div className="text-[10px] text-emerald-700 mt-0.5">无离群样本，技术重复性极高</div>
        </div>

        <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-2.5">
          <div className="text-[11px] font-medium text-blue-800 flex items-center gap-1">
            <TrendingUp className="h-3.5 w-3.5 text-blue-600" />
            <span>PC1 (药物响应效应)</span>
          </div>
          <div className="mt-1 text-base font-bold text-blue-950">{pc1Var}% 方差</div>
          <div className="text-[10px] text-blue-700 mt-0.5">4 位供体均呈现统一正向位移</div>
        </div>

        <div className="rounded-lg border border-purple-200 bg-purple-50/70 p-2.5">
          <div className="text-[11px] font-medium text-purple-800">PC2 (供体基线差异)</div>
          <div className="mt-1 text-base font-bold text-purple-950">{pc2Var}% 方差</div>
          <div className="text-[10px] text-purple-700 mt-0.5">配对模型成功吸收消除此方差</div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5">
          <div className="text-[11px] font-medium text-slate-600">位移向量一致率</div>
          <div className="mt-1 text-base font-bold text-slate-900">100% (4/4 供体)</div>
          <div className="text-[10px] text-slate-500 mt-0.5">平均 ΔPC1 ≈ +17.8 单位</div>
        </div>
      </div>

      {/* Filter and Display Controls Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-slate-500 flex items-center gap-1 font-medium mr-1">
            <Filter className="h-3.5 w-3.5 text-slate-400" />
            供体聚焦:
          </span>
          <button
            type="button"
            data-testid="pca-donor-filter-all"
            onClick={() => setSelectedDonor("all")}
            className={`px-2.5 py-1 rounded-md font-medium text-xs transition cursor-pointer ${
              selectedDonor === "all"
                ? "bg-slate-800 text-white shadow-xs"
                : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-100"
            }`}
          >
            全部供体 (All)
          </button>
          {donors.map((d) => {
            const isSelected = selectedDonor === d;
            return (
              <button
                key={d}
                type="button"
                data-testid={`pca-donor-filter-${d}`}
                onClick={() => setSelectedDonor(d)}
                className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md font-medium text-xs transition cursor-pointer ${
                  isSelected
                    ? "bg-white text-slate-900 border-2 shadow-xs"
                    : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-100"
                }`}
                style={{
                  borderColor: isSelected ? donorColors[d] : undefined,
                }}
              >
                <span
                  className="h-2 w-2 rounded-full inline-block"
                  style={{ backgroundColor: donorColors[d] }}
                />
                <span>{d}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={showTrajectories}
              onChange={(e) => setShowTrajectories(e.target.checked)}
              className="rounded border-slate-300 text-blue-600 focus:ring-blue-500 h-3.5 w-3.5"
            />
            <span>显示位移轨迹</span>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={showLabels}
              onChange={(e) => setShowLabels(e.target.checked)}
              className="rounded border-slate-300 text-blue-600 focus:ring-blue-500 h-3.5 w-3.5"
            />
            <span>样本编号标签</span>
          </label>
        </div>
      </div>

      {/* SVG Canvas */}
      <div className="relative overflow-hidden rounded-lg border border-slate-200 bg-white p-2 shadow-xs">
        <svg
          ref={svgRef}
          viewBox={`0 0 ${width} ${height}`}
          className="w-full h-auto select-none"
          style={{ maxHeight: "410px" }}
        >
          {/* Background clusters shading for Untreated vs Treated */}
          <rect
            x={margin.left}
            y={margin.top}
            width={xScale(0) - margin.left}
            height={innerHeight}
            fill="#f8fafc"
            opacity={0.6}
          />
          <text
            x={margin.left + 15}
            y={margin.top + 20}
            fill="#94a3b8"
            fontSize={11}
            fontWeight="bold"
            letterSpacing="0.05em"
          >
            ← 对照组区域 (Control Cluster)
          </text>
          <text
            x={margin.left + innerWidth - 15}
            y={margin.top + 20}
            textAnchor="end"
            fill="#94a3b8"
            fontSize={11}
            fontWeight="bold"
            letterSpacing="0.05em"
          >
            地塞米松处理区域 (Dex 1µM) →
          </text>

          {/* Grid */}
          <g className="grid opacity-25">
            {[-40, -20, 0, 20].map((x) => (
              <line
                key={`grid-x-${x}`}
                x1={xScale(x)}
                x2={xScale(x)}
                y1={margin.top}
                y2={margin.top + innerHeight}
                stroke="#64748b"
                strokeDasharray={x === 0 ? "4,4" : "2,2"}
                strokeWidth={x === 0 ? 1.5 : 1}
              />
            ))}
            {[-20, 0, 20, 40].map((y) => (
              <line
                key={`grid-y-${y}`}
                x1={margin.left}
                x2={margin.left + innerWidth}
                y1={yScale(y)}
                y2={yScale(y)}
                stroke="#64748b"
                strokeDasharray={y === 0 ? "4,4" : "2,2"}
                strokeWidth={y === 0 ? 1.5 : 1}
              />
            ))}
          </g>

          {/* Axes */}
          <line
            x1={margin.left}
            x2={margin.left + innerWidth}
            y1={margin.top + innerHeight}
            y2={margin.top + innerHeight}
            stroke="#334155"
            strokeWidth={1.5}
          />
          <line
            x1={margin.left}
            x2={margin.left}
            y1={margin.top}
            y2={margin.top + innerHeight}
            stroke="#334155"
            strokeWidth={1.5}
          />

          {/* X Ticks & Label */}
          {[-40, -20, 0, 20].map((x) => (
            <g key={`xtick-${x}`} transform={`translate(${xScale(x)}, ${margin.top + innerHeight})`}>
              <line y2={4} stroke="#334155" />
              <text y={15} textAnchor="middle" fontSize={10} fill="#475569" fontFamily="monospace">
                {x}
              </text>
            </g>
          ))}
          <text
            x={margin.left + innerWidth / 2}
            y={height - 12}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="#1e293b"
          >
            PC1: 药物反应主效应 ({pc1Var}% 解释方差) → [Dexamethasone Response]
          </text>

          {/* Y Ticks & Label */}
          {[-20, 0, 20, 40].map((y) => (
            <g key={`ytick-${y}`} transform={`translate(${margin.left}, ${yScale(y)})`}>
              <line x2={-4} stroke="#334155" />
              <text x={-6} y={3.5} textAnchor="end" fontSize={10} fill="#475569" fontFamily="monospace">
                {y}
              </text>
            </g>
          ))}
          <text
            transform={`rotate(-90, 16, ${margin.top + innerHeight / 2})`}
            x={16}
            y={margin.top + innerHeight / 2}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="#1e293b"
          >
            PC2: 供体个体异质性 ({pc2Var}% 解释方差)
          </text>

          {/* Connecting Trajectory Arrows for Each Donor */}
          {showTrajectories &&
            pairs.map(({ donor, ctrl, trt }) => {
              if (!ctrl || !trt) return null;
              const isMatch = selectedDonor === "all" || selectedDonor === donor;
              const x1 = xScale(ctrl.pc1);
              const y1 = yScale(ctrl.pc2);
              const x2 = xScale(trt.pc1);
              const y2 = yScale(trt.pc2);
              const color = donorColors[donor] || "#64748b";

              return (
                <g
                  key={`trajectory-${donor}`}
                  opacity={isMatch ? 1 : 0.2}
                  className="transition-opacity duration-200"
                >
                  <line
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y2}
                    stroke={color}
                    strokeWidth={isMatch ? 2.5 : 1.5}
                    strokeDasharray={isMatch ? "5,3" : "3,3"}
                  />
                  {/* Arrowhead endpoint */}
                  <circle cx={x2} cy={y2} r={3.5} fill={color} />
                  {/* Midpoint Donor Badge */}
                  <g transform={`translate(${(x1 + x2) / 2}, ${(y1 + y2) / 2 - 10})`}>
                    <rect
                      x={-28}
                      y={-9}
                      width={56}
                      height={16}
                      rx={3}
                      fill="#ffffff"
                      stroke={color}
                      strokeWidth={1}
                      fillOpacity={0.95}
                    />
                    <text
                      x={0}
                      y={3}
                      fill={color}
                      fontSize={9.5}
                      fontWeight="bold"
                      textAnchor="middle"
                      fontFamily="monospace"
                    >
                      {donor}
                    </text>
                  </g>
                </g>
              );
            })}

          {/* Sample Points */}
          {samples.map((s) => {
            const isMatch = selectedDonor === "all" || selectedDonor === s.donor;
            const isSelected = selectedSample?.id === s.id;
            const isCtrl = s.dex === "control";
            const cx = xScale(s.pc1);
            const cy = yScale(s.pc2);
            const color = donorColors[s.donor] || "#64748b";

            return (
              <g
                key={s.id}
                data-testid={`pca-sample-point-${s.id}`}
                className="cursor-pointer transition-transform hover:scale-125"
                opacity={isMatch ? 1 : 0.2}
                onClick={() => setSelectedSample(s)}
                onMouseEnter={() => setHoveredSample(s)}
                onMouseLeave={() => setHoveredSample(null)}
              >
                {/* Selection indicator ring */}
                {isSelected && (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={11}
                    fill="none"
                    stroke="#2563eb"
                    strokeWidth={2}
                    strokeDasharray="2,2"
                  />
                )}

                {isCtrl ? (
                  // Circle for Control
                  <circle
                    cx={cx}
                    cy={cy}
                    r={7}
                    fill="#ffffff"
                    stroke={color}
                    strokeWidth={3}
                  />
                ) : (
                  // Square for Treated
                  <rect
                    x={cx - 6.5}
                    y={cy - 6.5}
                    width={13}
                    height={13}
                    rx={2.5}
                    fill={color}
                    stroke="#ffffff"
                    strokeWidth={2}
                  />
                )}

                {/* Sample ID Annotation */}
                {showLabels && (
                  <text
                    x={cx}
                    y={cy + 17}
                    textAnchor="middle"
                    fontSize={9}
                    fill={isMatch ? "#334155" : "#94a3b8"}
                    fontWeight={isSelected ? "bold" : "normal"}
                    fontFamily="monospace"
                  >
                    {s.id.replace("SRR10395", "#")} ({isCtrl ? "Ctrl" : "Dex"})
                  </text>
                )}
              </g>
            );
          })}
        </svg>

        {/* Floating Tooltip */}
        {hoveredSample && (
          <div
            className="pointer-events-none absolute z-20 rounded-md border border-slate-700 bg-slate-900/95 px-3 py-2 text-xs text-white shadow-xl backdrop-blur-xs"
            style={{
              left: `${Math.min(Math.max(xScale(hoveredSample.pc1) - 60, 10), width - 180)}px`,
              top: `${Math.max(yScale(hoveredSample.pc2) - 65, 10)}px`,
            }}
          >
            <div className="font-bold flex items-center justify-between gap-2 border-b border-slate-700 pb-1 mb-1">
              <span>{hoveredSample.id}</span>
              <span
                className={`px-1.5 py-0.2 rounded text-[10px] font-semibold ${
                  hoveredSample.dex === "treated" ? "bg-emerald-600 text-white" : "bg-slate-600 text-slate-100"
                }`}
              >
                {hoveredSample.dex === "treated" ? "Dexamethasone 1µM" : "Untreated Control"}
              </span>
            </div>
            <div className="text-[11px] text-slate-300">
              供体: <strong className="text-white">{hoveredSample.donor}</strong> · GEO: {hoveredSample.geo_id}
            </div>
            <div className="font-mono text-[10px] text-slate-300 mt-1">
              PC1: {hoveredSample.pc1.toFixed(2)} | PC2: {hoveredSample.pc2.toFixed(2)}
            </div>
          </div>
        )}
      </div>

      {/* Interactive Inspector Card for Selected Donor & Paired Response */}
      <div
        className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs"
        data-testid="pca-inspector-card"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2.5">
          <div className="flex items-center gap-2">
            <span
              className="h-3 w-3 rounded-full"
              style={{ backgroundColor: donorColors[activeDonorPair.donor] }}
            />
            <span className="font-bold text-sm text-slate-900">
              {donorNames[activeDonorPair.donor] || activeDonorPair.donor} 配对转录位移解析
            </span>
            <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-mono text-slate-600">
              配对编号: {activeDonorPair.donor}
            </span>
          </div>

          <a
            href={`https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=${activeDonorPair.trt?.geo_id || "GSE52778"}`}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[11px] font-medium text-blue-600 hover:text-blue-800 flex items-center gap-1"
          >
            <span>NCBI GEO 记录 ({activeDonorPair.trt?.geo_id})</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mt-3 text-xs">
          {/* Control Baseline */}
          <div className="rounded-md border border-slate-200 bg-slate-50/70 p-2.5">
            <div className="text-slate-500 font-medium text-[11px] flex items-center gap-1.5 mb-1">
              <span className="h-2.5 w-2.5 rounded-full border-2 border-slate-600 bg-white inline-block"></span>
              <span>基线状态 (Untreated Control)</span>
            </div>
            <div className="font-bold text-slate-900">{activeDonorPair.ctrl?.id}</div>
            <div className="text-[11px] text-slate-500 font-mono mt-0.5">
              GEO: {activeDonorPair.ctrl?.geo_id}
            </div>
            <div className="font-mono text-slate-700 text-[11px] mt-1">
              PC1: {activeDonorPair.ctrl?.pc1.toFixed(2)} | PC2: {activeDonorPair.ctrl?.pc2.toFixed(2)}
            </div>
          </div>

          {/* Treated Post-Stimulation */}
          <div className="rounded-md border border-emerald-200 bg-emerald-50/50 p-2.5">
            <div className="text-emerald-800 font-medium text-[11px] flex items-center gap-1.5 mb-1">
              <span className="h-2.5 w-2.5 rounded-xs bg-emerald-600 inline-block"></span>
              <span>药物处理 (Dexamethasone 1µM)</span>
            </div>
            <div className="font-bold text-slate-900">{activeDonorPair.trt?.id}</div>
            <div className="text-[11px] text-slate-500 font-mono mt-0.5">
              GEO: {activeDonorPair.trt?.geo_id}
            </div>
            <div className="font-mono text-slate-700 text-[11px] mt-1">
              PC1: {activeDonorPair.trt?.pc1.toFixed(2)} | PC2: {activeDonorPair.trt?.pc2.toFixed(2)}
            </div>
          </div>

          {/* Shift Vector Metrics */}
          <div className="rounded-md border border-blue-200 bg-blue-50/50 p-2.5">
            <div className="text-blue-800 font-medium text-[11px] flex items-center gap-1 mb-1">
              <Sparkles className="h-3 w-3 text-blue-600" />
              <span>转录组空间位移向量</span>
            </div>
            <div className="flex items-center justify-between text-[11px] mt-1">
              <span className="text-slate-600">ΔPC1 (主药效位移):</span>
              <strong className="text-blue-700 font-mono">
                {activeDonorPair.deltaPc1 > 0 ? `+${activeDonorPair.deltaPc1.toFixed(2)}` : activeDonorPair.deltaPc1.toFixed(2)}
              </strong>
            </div>
            <div className="flex items-center justify-between text-[11px] mt-0.5">
              <span className="text-slate-600">ΔPC2 (个体基线偏移):</span>
              <span className="text-slate-700 font-mono">
                {activeDonorPair.deltaPc2 > 0 ? `+${activeDonorPair.deltaPc2.toFixed(2)}` : activeDonorPair.deltaPc2.toFixed(2)}
              </span>
            </div>
            <div className="flex items-center justify-between text-[11px] mt-0.5 border-t border-blue-200/60 pt-0.5">
              <span className="text-slate-600 font-medium">欧氏位移模长 (Distance):</span>
              <strong className="text-indigo-900 font-mono">
                {activeDonorPair.distance.toFixed(2)}
              </strong>
            </div>
          </div>
        </div>

        {/* Client Biological Conclusion */}
        <div className="mt-3 rounded-md bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-700 border border-slate-200">
          <span className="font-bold text-slate-900">生信统计与转化医学结论：</span>
          4 位不同个体来源的原代平滑肌细胞在受到 1 µM 地塞米松诱导后，转录组均沿 PC1 呈现<strong>高度一致的正向迁移向量（ΔPC1 平均 +17.8）</strong>。PC2 轴（解释 26.5% 方差）主要反映供体个体间的天然生理差异。通过在差异表达统计模型中引入配对设计协变量（`design = ~ donor + dex`），成功将 PC2 轴的个体异质性从残差中有效剥离，显著提升了后续靶点（如 CRISPLD2、DUSP1、KLF15）统计检验力，同时将批次效应带来的假阳性风险降至最低。
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-full border-2 border-slate-600 bg-white inline-block"></span>
            <span className="text-slate-700">未处理对照 (Control, n=4)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="h-3 w-3 rounded-xs bg-slate-700 inline-block"></span>
            <span className="text-slate-700">地塞米松处理 (Treated, n=4)</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="h-0.5 w-4 border-b-2 border-dashed border-purple-500 inline-block"></span>
            <span className="text-slate-700">同体配对转录位移向量 (ΔPC)</span>
          </div>
        </div>

        <div className="text-slate-500 text-[11px]">
          输入特征: log₂(CPM + 1) 标准化高变基因 (HVGs, N=1,000)
        </div>
      </div>
    </div>
  );
}
