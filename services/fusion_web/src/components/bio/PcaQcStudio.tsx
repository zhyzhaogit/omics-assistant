import React, { useState } from "react";
import { Info, CheckCircle2, Layers, Sparkles } from "lucide-react";
import benchmarkData from "./benchmarkData.json";

interface SamplePca {
  id: string;
  donor: string;
  dex: string;
  geo_id: string;
  pc1: number;
  pc2: number;
}

export function PcaQcStudio() {
  const [hoveredSample, setHoveredSample] = useState<SamplePca | null>(null);

  const samples: SamplePca[] = benchmarkData.pca.samples as SamplePca[];
  const pc1Var = benchmarkData.pca.pc1_var;
  const pc2Var = benchmarkData.pca.pc2_var;

  const width = 640;
  const height = 380;
  const margin = { top: 30, right: 30, bottom: 45, left: 55 };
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
  const pairs = donors.map((d) => {
    const ctrl = samples.find((s) => s.donor === d && s.dex === "control");
    const trt = samples.find((s) => s.donor === d && s.dex === "treated");
    return { donor: d, ctrl, trt };
  });

  const donorColors: Record<string, string> = {
    N61311: "#8b5cf6",
    N052611: "#f59e0b",
    N080611: "#06b6d4",
    N061011: "#ec4899",
  };

  return (
    <div className="flex flex-col gap-3 text-slate-800" data-testid="pca-studio">
      {/* Overview QC Card */}
      <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 text-xs leading-relaxed text-emerald-900">
        <div className="flex items-center gap-1.5 font-bold text-emerald-950 mb-1">
          <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          <span>样本质控与配对转录组位移解析 (PCA QC & Paired Trajectory)</span>
        </div>
        <p>
          在主成分分析（PCA）中，每个供体的未经处理对照细胞（圆点）与 1 µM 地塞米松处理细胞（方块）均沿着 <strong>PC1 轴发生一致的正向位移</strong>（平均位移 ΔPC1 ≈ +17.8）。这在几何上直观证明：<strong>糖皮质激素的药物反应效应高度稳健，而配对模型设计（`~ donor + dex`）成功消除了供体间的天然基线异质性</strong>。
        </p>
      </div>

      {/* SVG Canvas */}
      <div className="relative overflow-hidden rounded-lg border border-slate-200 bg-white p-2 shadow-xs">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="w-full h-auto select-none"
          style={{ maxHeight: "390px" }}
        >
          {/* Grid */}
          <g className="grid opacity-20">
            {[-40, -20, 0, 20].map((x) => (
              <line
                key={`grid-x-${x}`}
                x1={xScale(x)}
                x2={xScale(x)}
                y1={margin.top}
                y2={margin.top + innerHeight}
                stroke="#64748b"
                strokeDasharray="2,2"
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
                strokeDasharray="2,2"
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

          {/* X Ticks */}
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
            y={height - 6}
            textAnchor="middle"
            fontSize={11}
            fontWeight="bold"
            fill="#1e293b"
          >
            PC1: 药物反应主效应 ({pc1Var}% 解释方差) → [Dexamethasone Response]
          </text>

          {/* Y Ticks */}
          {[-20, 0, 20, 40].map((y) => (
            <g key={`ytick-${y}`} transform={`translate(${margin.left}, ${yScale(y)})`}>
              <line x2={-4} stroke="#334155" />
              <text x={-6} y={3.5} textAnchor="end" fontSize={10} fill="#475569" fontFamily="monospace">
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
            fill="#1e293b"
          >
            PC2: 供体个体异质性 ({pc2Var}% 解释方差)
          </text>

          {/* Connecting Trajectory Arrows for Each Donor */}
          {pairs.map(({ donor, ctrl, trt }) => {
            if (!ctrl || !trt) return null;
            const x1 = xScale(ctrl.pc1);
            const y1 = yScale(ctrl.pc2);
            const x2 = xScale(trt.pc1);
            const y2 = yScale(trt.pc2);
            const color = donorColors[donor] || "#64748b";

            return (
              <g key={`trajectory-${donor}`}>
                <line
                  x1={x1}
                  y1={y1}
                  x2={x2}
                  y2={y2}
                  stroke={color}
                  strokeWidth={2}
                  strokeDasharray="4,3"
                  opacity={0.75}
                />
                {/* Arrowhead marker */}
                <circle cx={x2} cy={y2} r={3} fill={color} />
                {/* Donor label midway */}
                <text
                  x={(x1 + x2) / 2}
                  y={(y1 + y2) / 2 - 8}
                  fill={color}
                  fontSize={10}
                  fontWeight="bold"
                  textAnchor="middle"
                  fontFamily="monospace"
                >
                  Donor {donor}
                </text>
              </g>
            );
          })}

          {/* Sample Points */}
          {samples.map((s) => {
            const isCtrl = s.dex === "control";
            const cx = xScale(s.pc1);
            const cy = yScale(s.pc2);
            const color = donorColors[s.donor] || "#64748b";

            return (
              <g
                key={s.id}
                className="cursor-pointer transition-transform hover:scale-125"
                onMouseEnter={() => setHoveredSample(s)}
                onMouseLeave={() => setHoveredSample(null)}
              >
                {isCtrl ? (
                  // Circle for Control
                  <circle
                    cx={cx}
                    cy={cy}
                    r={6.5}
                    fill="#ffffff"
                    stroke={color}
                    strokeWidth={3}
                  />
                ) : (
                  // Square for Treated
                  <rect
                    x={cx - 6}
                    y={cy - 6}
                    width={12}
                    height={12}
                    rx={2}
                    fill={color}
                    stroke="#ffffff"
                    strokeWidth={1.5}
                  />
                )}
                {/* Sample ID Annotation */}
                <text
                  x={cx}
                  y={cy + 16}
                  textAnchor="middle"
                  fontSize={9}
                  fill="#475569"
                  fontFamily="monospace"
                >
                  {s.id.replace("SRR10395", "#")} ({isCtrl ? "Ctrl" : "Dex"})
                </text>
              </g>
            );
          })}
        </svg>

        {/* Floating Tooltip */}
        {hoveredSample && (
          <div
            className="pointer-events-none absolute z-20 rounded-md border border-slate-300 bg-slate-900/90 px-2.5 py-1.5 text-xs text-white shadow-lg backdrop-blur-xs"
            style={{
              left: `${Math.min(Math.max(xScale(hoveredSample.pc1) - 40, 10), width - 150)}px`,
              top: `${Math.max(yScale(hoveredSample.pc2) - 45, 10)}px`,
            }}
          >
            <div className="font-bold flex items-center gap-1.5">
              <span>{hoveredSample.id}</span>
              <span className={`px-1 py-0.2 rounded text-[10px] ${hoveredSample.dex === "treated" ? "bg-emerald-500" : "bg-slate-500"}`}>
                {hoveredSample.dex === "treated" ? "Dexamethasone 1µM" : "Untreated Control"}
              </span>
            </div>
            <div className="text-[11px] text-slate-300">
              供体: {hoveredSample.donor} ({hoveredSample.geo_id})
            </div>
            <div className="font-mono text-[10px] text-slate-400">
              PC1: {hoveredSample.pc1}, PC2: {hoveredSample.pc2}
            </div>
          </div>
        )}
      </div>

      {/* Legend & Parameters */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs">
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
            <span className="text-slate-700">同体配对转录位移向量</span>
          </div>
        </div>

        <div className="text-slate-500 text-[11px]">
          归一化方法: log₂(CPM + 1) · 高变基因 N=1,000
        </div>
      </div>
    </div>
  );
}
