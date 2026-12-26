import { useEffect, useState, useMemo, useRef } from 'react';
import { Search, Sliders, Sparkles, Download } from 'lucide-react';
import { useOmicsStore } from '../../store/useOmicsStore';
import { downloadSvgElement } from '../../utils/exportUtils';
import { useI18n } from '../../i18n';

import type { GenePoint } from '../../utils/degParser';

function meetsCutoffs(point: GenePoint, adjustedCutoff: number, effectCutoff: number) {
  return point.adjustedP < adjustedCutoff && point.effect !== 0 && Math.abs(point.effect) >= effectCutoff;
}

function formatStatistic(value: number) {
  return String(Number(value.toPrecision(5)));
}

interface VolcanoPlotStudioProps {
  customGenes?: GenePoint[];
  studyQuestion?: string;
  onSelectGene?: (gene: GenePoint) => void;
  onAskAi?: (geneName: string) => void;
}

export function VolcanoPlotStudio({ customGenes, studyQuestion, onSelectGene, onAskAi }: VolcanoPlotStudioProps) {
  const { locale, t } = useI18n();
  const [adjustedCutoff, setAdjustedCutoff] = useState<number>(0.05);
  const [effectCutoff, setEffectCutoff] = useState<number>(1.0);
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [hoveredGene, setHoveredGene] = useState<GenePoint | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const handleExportSvg = () => {
    if (svgRef.current) {
      downloadSvgElement(svgRef.current, 'Volcano_Plot.svg');
    }
  };

  const genes: GenePoint[] = useMemo(() => {
    return customGenes ?? [];
  }, [customGenes]);

  const [selectedGene, setSelectedGene] = useState<GenePoint | null>(genes[0] ?? null);
  useEffect(() => {
    setHoveredGene(null);
    setSelectedGene((current) => genes.find((point) => point.gene === current?.gene) ?? genes[0] ?? null);
  }, [genes]);
  const effectLabel = genes[0]?.effectLabel;
  const adjustedLabel = genes[0]?.adjustedPLabel;
  const setComposerDraft = useOmicsStore((state) => state.setComposerDraft);

  const width = 640;
  const height = 380;
  const margin = { top: 25, right: 25, bottom: 40, left: 50 };
  const innerWidth = width - margin.left - margin.right;
  const innerHeight = height - margin.top - margin.bottom;

  const { xMin, xMax, yMin, yMax } = useMemo(() => {
    if (genes.length === 0) return { xMin: -6.0, xMax: 6.0, yMin: 0.0, yMax: 46.0 };
    const maxAbs = Math.max(...genes.map((g) => Math.abs(g.effect)));
    const xLimit = Math.max(3.0, Math.min(15.0, Math.ceil(maxAbs * 1.15)));
    const maxY = Math.max(...genes.map((g) => g.negLog10AdjustedP));
    const yLimit = Math.max(10.0, Math.min(80.0, Math.ceil(maxY * 1.15)));
    return { xMin: -xLimit, xMax: xLimit, yMin: 0.0, yMax: yLimit };
  }, [genes]);

  const xScale = (x: number) => margin.left + ((Math.max(xMin, Math.min(xMax, x)) - xMin) / (xMax - xMin)) * innerWidth;
  const yScale = (y: number) =>
    margin.top + innerHeight - ((Math.max(yMin, Math.min(yMax, y)) - yMin) / (yMax - yMin)) * innerHeight;

  const { upGenes, downGenes, nonSigGenes } = useMemo(() => {
    const up: GenePoint[] = [];
    const down: GenePoint[] = [];
    const nonSig: GenePoint[] = [];
    for (const point of genes) {
      if (!meetsCutoffs(point, adjustedCutoff, effectCutoff)) nonSig.push(point);
      else if (point.effect > 0) up.push(point);
      else down.push(point);
    }
    return { upGenes: up, downGenes: down, nonSigGenes: nonSig };
  }, [genes, adjustedCutoff, effectCutoff]);

  const searchedGene = useMemo(() => {
    if (!searchQuery.trim()) return null;
    return genes.find((g) => g.gene.toLowerCase() === searchQuery.trim().toLowerCase()) || null;
  }, [genes, searchQuery]);

  const handleGeneClick = (g: GenePoint) => {
    setSelectedGene(g);
    if (onSelectGene) onSelectGene(g);
  };

  const handleAskAiClick = (g: GenePoint) => {
    const values = `${g.effectLabel} = ${g.effect}, ${g.adjustedPLabel} = ${g.adjustedP}`;
    const prompt =
      locale === 'en'
        ? `Interpret the reported statistics for ${g.gene} (${values}) in ${studyQuestion || 'this study'}. Explain the evidence and its limitations.`
        : `请结合${studyQuestion || '本研究'}解读 ${g.gene} 的统计结果（${values}），说明证据与局限。`;
    setComposerDraft(prompt);
    if (onAskAi) onAskAi(g.gene);
  };

  const landmarksOnPlot = useMemo(() => {
    const topThree = (points: GenePoint[]) => [...points].sort((a, b) => a.adjustedP - b.adjustedP).slice(0, 3);
    return [...topThree(upGenes), ...topThree(downGenes)];
  }, [upGenes, downGenes]);

  const selectedGeneIsSignificant = selectedGene && meetsCutoffs(selectedGene, adjustedCutoff, effectCutoff);

  if (genes.length === 0) {
    return (
      <div
        data-testid="volcano-empty-state"
        className="rounded-lg border border-dashed border-border/30 bg-muted/50 p-6 text-center text-sm text-muted-foreground"
      >
        {t('volcanoEmptyState')}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 text-foreground" data-testid="volcano-studio">
      <p className="text-xs text-muted-foreground">
        {locale === 'zh'
          ? '图中阈值仅用于筛选预览行，原表的判定以文件为准。'
          : 'Plot cutoffs filter preview rows. Refer to the file for the original calls.'}
      </p>
      {/* Top Toolbar with Interactive Cutoffs and SVG Export */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-border/20 bg-sidebar/60 p-2.5">
        <div className="flex flex-wrap items-center gap-3">
          {/* Adjusted statistic cutoff */}
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <Sliders className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="font-medium text-foreground">{adjustedLabel}</span>
            <div className="flex items-center rounded-md border border-border/25 bg-card p-0.5 text-xs font-mono">
              {[0.01, 0.05, 0.1].map((val) => (
                <button
                  key={`fdr-${val}`}
                  type="button"
                  data-testid={`volcano-fdr-${val}`}
                  aria-pressed={adjustedCutoff === val}
                  onClick={() => setAdjustedCutoff(val)}
                  className={`rounded px-2 py-0.5 transition cursor-pointer ${
                    adjustedCutoff === val
                      ? 'bg-primary text-primary-foreground font-semibold'
                      : 'text-muted-foreground hover:text-foreground hover:bg-sidebar-accent'
                  }`}
                >
                  &lt;{val}
                </button>
              ))}
            </div>
          </div>

          {/* Effect size cutoff */}
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">|{effectLabel}|</span>
            <input
              type="range"
              min="0"
              aria-label={`|${effectLabel}|`}
              max="2.5"
              step="0.005"
              data-testid="volcano-fc-slider"
              value={effectCutoff}
              onChange={(e) => setEffectCutoff(Number(e.target.value))}
              className="h-1.5 w-20 cursor-pointer accent-primary"
            />
            <span className="font-mono font-bold text-primary-text w-8">&ge;{effectCutoff}</span>
            <div className="flex items-center rounded-md border border-border/25 bg-card p-0.5 text-[11px] font-mono">
              {[0.585, 1.0, 1.5, 2.0].map((val) => (
                <button
                  key={`fc-${val}`}
                  type="button"
                  data-testid={`volcano-fc-${val}`}
                  onClick={() => setEffectCutoff(val)}
                  className={`rounded px-1.5 py-0.5 transition cursor-pointer ${
                    effectCutoff === val
                      ? 'bg-primary text-primary-foreground font-semibold'
                      : 'text-muted-foreground hover:text-foreground hover:bg-sidebar-accent'
                  }`}
                  aria-pressed={effectCutoff === val}
                >
                  {val}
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
              aria-label={t('volcanoSearchPlaceholder')}
              placeholder={t('volcanoSearchPlaceholder')}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && searchedGene) handleGeneClick(searchedGene);
              }}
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
            title={t('volcanoExportSvgTitle')}
          >
            <Download className="h-3.5 w-3.5 text-primary-text" />
            <span>{t('volcanoExportSvg')}</span>
          </button>
        </div>
      </div>

      {/* Metrics Banner */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center text-xs">
        <div className="rounded border border-border/20 bg-card p-2">
          <div className="text-[11px] text-muted-foreground">{t('volcanoTotalGenes')}</div>
          <div className="font-mono font-semibold text-foreground">{genes.length.toLocaleString()}</div>
        </div>
        <div className="rounded border border-rose-500/25 bg-rose-500/10 p-2">
          <div className="text-[11px] text-rose-700 dark:text-rose-300 font-medium">{t('volcanoUpGenes')}</div>
          <div className="font-mono font-bold text-rose-700 dark:text-rose-300">{upGenes.length}</div>
        </div>
        <div className="rounded border border-blue-500/25 bg-blue-500/10 p-2">
          <div className="text-[11px] text-blue-700 dark:text-blue-300 font-medium">{t('volcanoDownGenes')}</div>
          <div className="font-mono font-bold text-blue-700 dark:text-blue-300">{downGenes.length}</div>
        </div>
        <div className="rounded border border-emerald-500/25 bg-emerald-500/10 p-2">
          <div className="text-[11px] text-emerald-700 dark:text-emerald-300 font-medium">
            {t('volcanoThresholdTotal')}
          </div>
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
          style={{ maxHeight: '390px' }}
        >
          {/* Grid lines */}
          <g className="grid opacity-30">
            {[-4, -2, 0, 2, 4]
              .filter((x) => Math.abs(x) <= xMax)
              .map((x) => (
                <line
                  key={`grid-x-${x}`}
                  x1={xScale(x)}
                  x2={xScale(x)}
                  y1={margin.top}
                  y2={margin.top + innerHeight}
                  stroke="hsl(var(--muted-foreground))"
                  strokeDasharray={x === 0 ? 'none' : '2,2'}
                  strokeWidth={x === 0 ? 1.5 : 1}
                />
              ))}
            {[10, 20, 30, 40]
              .filter((y) => y <= yMax)
              .map((y) => (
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
            y1={yScale(-Math.log10(adjustedCutoff))}
            y2={yScale(-Math.log10(adjustedCutoff))}
            stroke="hsl(var(--muted-foreground))"
            strokeDasharray="4,4"
            strokeWidth={1.2}
          />
          <text
            x={margin.left + 5}
            y={yScale(-Math.log10(adjustedCutoff)) - 4}
            fontSize={9.5}
            fill="hsl(var(--muted-foreground))"
            fontFamily="monospace"
          >
            {adjustedLabel} = {adjustedCutoff}
          </text>

          <line
            x1={xScale(effectCutoff)}
            x2={xScale(effectCutoff)}
            y1={margin.top}
            y2={margin.top + innerHeight}
            stroke="hsl(var(--muted-foreground))"
            strokeDasharray="4,4"
            strokeWidth={1.2}
          />
          <line
            x1={xScale(-effectCutoff)}
            x2={xScale(-effectCutoff)}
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
          {[-6, -4, -2, 0, 2, 4, 6]
            .filter((x) => Math.abs(x) <= xMax)
            .map((x) => (
              <g key={`x-tick-${x}`} transform={`translate(${xScale(x)}, ${margin.top + innerHeight})`}>
                <line y2={4} stroke="hsl(var(--foreground) / 0.65)" />
                <text
                  y={15}
                  textAnchor="middle"
                  fontSize={10}
                  fill="hsl(var(--muted-foreground))"
                  fontFamily="monospace"
                >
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
            {effectLabel}
          </text>

          {/* Y-Axis Ticks */}
          {[0, 10, 20, 30, 40]
            .filter((y) => y <= yMax)
            .map((y) => (
              <g key={`y-tick-${y}`} transform={`translate(${margin.left}, ${yScale(y)})`}>
                <line x2={-4} stroke="hsl(var(--foreground) / 0.65)" />
                <text
                  x={-6}
                  y={3.5}
                  textAnchor="end"
                  fontSize={10}
                  fill="hsl(var(--muted-foreground))"
                  fontFamily="monospace"
                >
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
            −log₁₀ ({adjustedLabel})
          </text>

          {/* Background points */}
          {nonSigGenes.map((g, i) => (
            <circle
              key={`nonsig-${g.gene}-${i}`}
              cx={xScale(g.effect)}
              cy={yScale(g.negLog10AdjustedP)}
              r={1.8}
              fill="hsl(var(--muted-foreground) / 0.45)"
              opacity={0.55}
            />
          ))}

          {/* Down-regulated points */}
          {downGenes.map((g, i) => {
            const isSelected = selectedGene === g;
            return (
              <circle
                key={`down-${g.gene}-${i}`}
                cx={xScale(g.effect)}
                cy={yScale(g.negLog10AdjustedP)}
                r={isSelected ? 5.5 : 3.2}
                fill={isSelected ? '#2563eb' : '#3b82f6'}
                stroke={isSelected ? 'hsl(var(--card))' : 'none'}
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
          {upGenes.map((g, i) => {
            const isSelected = selectedGene === g;
            return (
              <circle
                key={`up-${g.gene}-${i}`}
                cx={xScale(g.effect)}
                cy={yScale(g.negLog10AdjustedP)}
                r={isSelected ? 5.5 : 3.2}
                fill={isSelected ? '#dc2626' : '#ef4444'}
                stroke={isSelected ? 'hsl(var(--card))' : 'none'}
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
                cx={xScale(searchedGene.effect)}
                cy={yScale(searchedGene.negLog10AdjustedP)}
                r={10}
                fill="none"
                stroke="#eab308"
                strokeWidth={2.5}
                className="motion-safe:animate-ping opacity-75"
              />
              <circle
                cx={xScale(searchedGene.effect)}
                cy={yScale(searchedGene.negLog10AdjustedP)}
                r={5.5}
                fill="#eab308"
                stroke="hsl(var(--card))"
                strokeWidth={1.5}
              />
            </g>
          )}

          {/* Landmark Callout Pins */}
          {landmarksOnPlot.map((g, i) => {
            const cx = xScale(g.effect);
            const cy = yScale(g.negLog10AdjustedP);
            const isUp = g.effect > 0;
            const textX = isUp ? cx + 10 : cx - 10;
            const textAnchor = isUp ? 'start' : 'end';

            return (
              <g key={`landmark-pin-${g.gene}-${i}`} className="cursor-pointer" onClick={() => handleGeneClick(g)}>
                <line x1={cx} y1={cy} x2={textX} y2={cy - 10} stroke="hsl(var(--muted-foreground))" strokeWidth={1} />
                <circle
                  cx={cx}
                  cy={cy}
                  r={4}
                  fill={isUp ? '#dc2626' : '#2563eb'}
                  stroke="hsl(var(--card))"
                  strokeWidth={1.2}
                />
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
              left: `${Math.min(Math.max(xScale(hoveredGene.effect) - 50, 10), width - 140)}px`,
              top: `${Math.max(yScale(hoveredGene.negLog10AdjustedP) - 45, 10)}px`,
            }}
          >
            <div className="flex items-center gap-1 font-bold">
              <span>{hoveredGene.gene}</span>
              <span
                className={`rounded px-1 text-[9px] text-white ${
                  hoveredGene.effect > 0 ? 'bg-rose-600' : 'bg-blue-600'
                }`}
              >
                {hoveredGene.effect > 0 ? 'Up' : 'Down'}
              </span>
            </div>
            <div className="font-mono text-[10px] text-muted-foreground">
              {effectLabel} = {formatStatistic(hoveredGene.effect)}
            </div>
            <div className="font-mono text-[10px] text-muted-foreground">
              {adjustedLabel} = {formatStatistic(hoveredGene.adjustedP)}
            </div>
          </div>
        )}
      </div>

      {/* Selected Gene Inspector */}
      {selectedGene && (
        <div className="rounded-lg border border-border/20 bg-sidebar/50 p-3">
          <div className="flex flex-wrap items-start justify-between gap-2.5">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm font-bold text-foreground">{selectedGene.gene}</span>
                <span
                  className={`inline-flex items-center rounded-full px-2 py-0.2 text-[11px] font-semibold ${
                    !selectedGeneIsSignificant
                      ? 'bg-muted text-muted-foreground border border-border/20'
                      : selectedGene.effect > 0
                        ? 'bg-rose-500/15 text-rose-700 dark:text-rose-300 border border-rose-500/25'
                        : 'bg-blue-500/15 text-blue-700 dark:text-blue-300 border border-blue-500/25'
                  }`}
                >
                  {selectedGeneIsSignificant
                    ? selectedGene.effect > 0
                      ? t('volcanoSigUp')
                      : t('volcanoSigDown')
                    : t('volcanoNotSig')}{' '}
                  ({effectLabel} = {selectedGene.effect})
                </span>
                <span className="font-mono text-[11px] text-muted-foreground">
                  {adjustedLabel} = {selectedGene.adjustedP}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-foreground/85">
                {selectedGeneIsSignificant ? t('volcanoDefaultSigDetail') : t('volcanoDefaultNotSigDetail')}
              </p>
            </div>

            <div className="shrink-0 flex items-center gap-2">
              <button
                type="button"
                onClick={() => handleAskAiClick(selectedGene)}
                className="inline-flex items-center gap-1.5 rounded-md border border-border bg-primary px-2.5 py-1.5 text-xs font-medium text-primary-foreground hover:brightness-95 transition cursor-pointer"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>{t('volcanoAskAi')}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
