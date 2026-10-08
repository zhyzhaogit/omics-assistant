import React, { useState, useEffect, useMemo } from "react";
import { Activity, ArrowUpRight, ArrowDownRight } from "lucide-react";

export interface SampleExpressionPoint {
  sampleId: string;
  donor: string;
  condition: "control" | "treated" | string;
  rawCount: number;
  log2Cpm: number;
  geoId?: string;
}

interface GeneExpressionSlopeCardProps {
  gene: string;
  log2fc?: number;
  fdr?: number;
  sessionId?: string;
  customSamples?: SampleExpressionPoint[];
}

const DEFAULT_COLOR = "#64748b";

const DONOR_PALETTE = ["#059669", "#d97706", "#0284c7", "#8b5cf6", "#db2777", "#0891b2"];

function classifyCondition(condition: string): "control" | "treated" | null {
  const normalized = condition.trim().toLowerCase();
  if (["control", "ctrl", "vehicle", "untreated"].includes(normalized)) return "control";
  if (["treated", "treatment", "case"].includes(normalized)) return "treated";
  return null;
}

export function GeneExpressionSlopeCard({
  gene,
  log2fc = 0,
  sessionId,
  customSamples,
}: GeneExpressionSlopeCardProps) {
  const [metricMode, setMetricMode] = useState<"log2cpm" | "rawCount">("log2cpm");
  const [hoveredPoint, setHoveredPoint] = useState<SampleExpressionPoint | null>(null);
  const [activeDonor, setActiveDonor] = useState<string | null>(null);
  const [fetchedSamples, setFetchedSamples] = useState<SampleExpressionPoint[] | null>(null);
  const [fetchedFor, setFetchedFor] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const requestKey = sessionId ? `${sessionId}:${gene}` : null;

  // Fetch real count from API if sessionId is provided
  useEffect(() => {
    if (!sessionId || customSamples) {
      setIsLoading(false);
      return;
    }
    let cancelled = false;
    setFetchedSamples(null);
    setFetchedFor(null);
    setIsLoading(true);
    async function fetchExpression() {
      try {
        const res = await fetch(`/chat/sessions/${sessionId}/bio/gene-expression?gene=${encodeURIComponent(gene)}`);
        if (res.ok) {
          const data = await res.json();
          if (!cancelled) {
            setFetchedSamples(Array.isArray(data.samples) ? data.samples : []);
            setFetchedFor(`${sessionId}:${gene}`);
          }
        }
      } catch {
        if (!cancelled) {
          setFetchedSamples([]);
          setFetchedFor(`${sessionId}:${gene}`);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }
    void fetchExpression();
    return () => {
      cancelled = true;
    };
  }, [sessionId, gene, customSamples]);

  const samples: SampleExpressionPoint[] = useMemo(() => {
    if (customSamples) return customSamples;
    if (fetchedFor === requestKey && fetchedSamples) return fetchedSamples;
    return [];
  }, [customSamples, fetchedFor, fetchedSamples, requestKey]);

  // Group pairs by donor
  const donorPairs = useMemo(() => {
    const pairs: Record<string, { control?: SampleExpressionPoint; treated?: SampleExpressionPoint }> = {};
    for (const s of samples) {
      if (!pairs[s.donor]) pairs[s.donor] = {};
      const condition = classifyCondition(s.condition);
      if (condition === "control") {
        pairs[s.donor].control = s;
      } else if (condition === "treated") {
        pairs[s.donor].treated = s;
      }
    }
    return pairs;
  }, [samples]);

  // Compute paired statistics
  const { concordanceText, meanDelta, isAllConcordant, validPairs } = useMemo(() => {
    const donors = Object.keys(donorPairs);
    if (donors.length === 0) {
      return { concordanceText: "无配对信息", meanDelta: 0, isAllConcordant: false, validPairs: 0 };
    }
    let concordantCount = 0;
    let totalDelta = 0;
    let validPairs = 0;

    for (const d of donors) {
      const pair = donorPairs[d];
      if (pair.control && pair.treated) {
        const delta = pair.treated.log2Cpm - pair.control.log2Cpm;
        totalDelta += delta;
        validPairs++;
        if (log2fc >= 0 && delta >= 0) concordantCount++;
        else if (log2fc < 0 && delta <= 0) concordantCount++;
      }
    }

    const avg = validPairs > 0 ? totalDelta / validPairs : 0;
    const allConcordant = concordantCount === validPairs && validPairs > 0;
    return {
      concordanceText: `${concordantCount}/${validPairs} 供体变化一致 (${Math.round((concordantCount / (validPairs || 1)) * 100)}%)`,
      meanDelta: Math.round(avg * 100) / 100,
      isAllConcordant: allConcordant,
      validPairs,
    };
  }, [donorPairs, log2fc]);

  // Layout scales for SVG slope plot
  const svgWidth = 280;
  const svgHeight = 110;
  const padding = { top: 12, bottom: 20, left: 35, right: 35 };
  const innerW = svgWidth - padding.left - padding.right;
  const innerH = svgHeight - padding.top - padding.bottom;

  const xControl = padding.left;
  const xTreated = padding.left + innerW;

  const { minVal, maxVal } = useMemo(() => {
    const vals = samples.map((s) => (metricMode === "log2cpm" ? s.log2Cpm : s.rawCount));
    if (vals.length === 0) return { minVal: 0, maxVal: 10 };
    const mn = Math.min(...vals);
    const mx = Math.max(...vals);
    const range = mx - mn || 1;
    return {
      minVal: Math.max(0, mn - range * 0.15),
      maxVal: mx + range * 0.15,
    };
  }, [samples, metricMode]);

  const getY = (val: number) => {
    if (maxVal === minVal) return padding.top + innerH / 2;
    return padding.top + innerH - ((val - minVal) / (maxVal - minVal)) * innerH;
  };

  const donorColors = useMemo(() => {
    return Object.keys(donorPairs).reduce<Record<string, string>>((colors, donor, index) => {
      colors[donor] = DONOR_PALETTE[index % DONOR_PALETTE.length];
      return colors;
    }, {});
  }, [donorPairs]);

  if (isLoading && samples.length === 0) {
    return (
      <div data-testid="expression-loading-state" className="mt-2 rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-500">
        正在加载 {gene} 的样本表达数据…
      </div>
    );
  }

  if (validPairs === 0) {
    return (
      <div data-testid="expression-unpaired-state" className="mt-2 rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-500">
        当前没有可确认的 control/treated 配对表达数据，未生成表达趋势图。
      </div>
    );
  }

  return (
    <div className="mt-2 rounded-lg border border-slate-200/90 bg-white p-2.5 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-100 pb-1.5">
        <div className="flex items-center gap-1.5">
          <Activity className="h-3.5 w-3.5 text-blue-600" />
          <span className="text-xs font-semibold text-slate-800">
            {gene} 供体自身配对表达谱
          </span>
          <span
            className={`rounded-full px-2 py-0.2 text-[10px] font-bold ${
              isAllConcordant
                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                : "bg-amber-50 text-amber-700 border border-amber-200"
            }`}
          >
            {concordanceText}
          </span>
        </div>

        <div className="flex items-center gap-1 rounded bg-slate-100 p-0.5 text-[10px]">
          <button
            type="button"
            onClick={() => setMetricMode("log2cpm")}
            className={`rounded px-1.5 py-0.5 font-medium transition ${
              metricMode === "log2cpm"
                ? "bg-white text-slate-800 shadow-2xs"
                : "text-slate-500 hover:text-slate-700"
            }`}
          >
            log₂CPM
          </button>
          <button
            type="button"
            onClick={() => setMetricMode("rawCount")}
            className={`rounded px-1.5 py-0.5 font-medium transition ${
              metricMode === "rawCount"
                ? "bg-white text-slate-800 shadow-2xs"
                : "text-slate-500 hover:text-slate-700"
            }`}
          >
            原始读段 (Counts)
          </button>
        </div>
      </div>

      <div className="relative mt-2 flex flex-col items-center">
        <svg
          viewBox={`0 0 ${svgWidth} ${svgHeight}`}
          className="w-full max-w-[320px] overflow-visible"
        >
          {/* Axis Labels */}
          <text
            x={xControl}
            y={svgHeight - 4}
            textAnchor="middle"
            fontSize="9"
            fontWeight="bold"
            fill="#475569"
          >
            对照 (Control)
          </text>
          <text
            x={xTreated}
            y={svgHeight - 4}
            textAnchor="middle"
            fontSize="9"
            fontWeight="bold"
            fill="#475569"
          >
            处理组 (Treated)
          </text>

          {/* Vertical Guides */}
          <line
            x1={xControl}
            y1={padding.top}
            x2={xControl}
            y2={padding.top + innerH}
            stroke="#e2e8f0"
            strokeDasharray="2 2"
          />
          <line
            x1={xTreated}
            y1={padding.top}
            x2={xTreated}
            y2={padding.top + innerH}
            stroke="#e2e8f0"
            strokeDasharray="2 2"
          />

          {/* Pairing lines */}
          {Object.entries(donorPairs).map(([donor, pair]) => {
            if (!pair.control || !pair.treated) return null;
            const y1 = getY(metricMode === "log2cpm" ? pair.control.log2Cpm : pair.control.rawCount);
            const y2 = getY(metricMode === "log2cpm" ? pair.treated.log2Cpm : pair.treated.rawCount);
            const color = donorColors[donor] || DEFAULT_COLOR;
            const isHighlighted = activeDonor === null || activeDonor === donor;

            return (
              <g
                key={`line-${donor}`}
                className="cursor-pointer"
                onMouseEnter={() => setActiveDonor(donor)}
                onMouseLeave={() => setActiveDonor(null)}
              >
                <line
                  x1={xControl}
                  y1={y1}
                  x2={xTreated}
                  y2={y2}
                  stroke={color}
                  strokeWidth={isHighlighted ? (activeDonor === donor ? 2.5 : 1.8) : 0.8}
                  opacity={isHighlighted ? 0.95 : 0.25}
                />
              </g>
            );
          })}

          {/* Sample Dots */}
          {samples.map((s) => {
            const condition = classifyCondition(s.condition);
            if (!condition) return null;
            const isControl = condition === "control";
            const cx = isControl ? xControl : xTreated;
            const val = metricMode === "log2cpm" ? s.log2Cpm : s.rawCount;
            const cy = getY(val);
            const color = donorColors[s.donor] || DEFAULT_COLOR;
            const isHovered = hoveredPoint?.sampleId === s.sampleId;
            const isDonorActive = activeDonor === null || activeDonor === s.donor;

            return (
              <g
                key={`dot-${s.sampleId}`}
                data-testid={`expression-sample-${s.sampleId}`}
                className="cursor-pointer"
                onMouseEnter={() => {
                  setHoveredPoint(s);
                  setActiveDonor(s.donor);
                }}
                onMouseLeave={() => {
                  setHoveredPoint(null);
                  setActiveDonor(null);
                }}
              >
                <circle
                  cx={cx}
                  cy={cy}
                  r={isHovered ? 5.5 : 3.8}
                  fill={color}
                  stroke="#ffffff"
                  strokeWidth={1.2}
                  opacity={isDonorActive ? 1 : 0.25}
                />
              </g>
            );
          })}
        </svg>

        {/* Tooltip */}
        {hoveredPoint && (
          <div className="pointer-events-none absolute -top-8 z-30 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[10px] text-white shadow-md">
            <div className="font-semibold text-slate-100">
              {hoveredPoint.sampleId} ({hoveredPoint.donor})
            </div>
            <div className="font-mono text-slate-300">
              {hoveredPoint.condition}: {hoveredPoint.rawCount.toLocaleString()} 读段 (log₂CPM:{" "}
              {hoveredPoint.log2Cpm})
            </div>
          </div>
        )}
      </div>

      {/* Donor Legend & Delta summary */}
      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1.5 border-t border-slate-100 pt-1 text-[10px] text-slate-500">
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-600">{validPairs} 位供体配对:</span>
          {Object.entries(donorPairs).filter(([, pair]) => pair.control && pair.treated).map(([donor]) => (
            <button
              key={donor}
              type="button"
              onMouseEnter={() => setActiveDonor(donor)}
              onMouseLeave={() => setActiveDonor(null)}
              className={`inline-flex items-center gap-1 font-mono transition ${
                activeDonor === donor ? "font-bold text-slate-900" : "text-slate-600"
              }`}
            >
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: donorColors[donor] }} />
              {donor}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1 font-mono text-slate-700">
          <span>平均配对 Δlog₂CPM:</span>
          <span
            className={`font-bold inline-flex items-center ${
              meanDelta >= 0 ? "text-red-600" : "text-blue-600"
            }`}
          >
            {meanDelta >= 0 ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
            {meanDelta >= 0 ? `+${meanDelta}` : meanDelta}
          </span>
        </div>
      </div>
    </div>
  );
}
