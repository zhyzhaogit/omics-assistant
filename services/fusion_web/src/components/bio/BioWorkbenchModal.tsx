import React, { useState } from "react";
import {
  Archive,
  X,
  Maximize2,
  Minimize2,
  Flame,
  Layers,
  TableProperties,
  BookOpen,
  BarChart2,
  Sparkles,
  ExternalLink,
  ShieldCheck,
  CheckCircle2,
  FlaskConical,
  LayoutGrid,
  Dna,
} from "lucide-react";
import { VolcanoPlotStudio, type GenePoint } from "./VolcanoPlotStudio";
import { ExpressionHeatmapStudio } from "./ExpressionHeatmapStudio";
import { PcaQcStudio } from "./PcaQcStudio";
import { DegExplorerTable } from "./DegExplorerTable";
import { DEMO_ENRICHMENT_TERMS, EnrichmentDotplotStudio } from "./EnrichmentDotplotStudio";
import { MolecularValidationStudio } from "./MolecularValidationStudio";
import { AcademicInsightsStudio } from "./AcademicInsightsStudio";
import { MultiPanelFigureStudio } from "./MultiPanelFigureStudio";
import { SingleGeneDossierStudio } from "./SingleGeneDossierStudio";
import type { EnrichedTerm } from "../../utils/enrichmentParser";
import benchmarkData from "./benchmarkData.json";
import { useBiomniStore } from "../../store/useBiomniStore";

interface BioWorkbenchModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialTab?: "figures" | "dossier" | "volcano" | "heatmap" | "pca" | "enrichment" | "table" | "validation" | "insights";
  customGenes?: GenePoint[];
  customTerms?: EnrichedTerm[];
  studyQuestion?: string;
}

export function BioWorkbenchModal({
  isOpen,
  onClose,
  initialTab = "volcano",
  customGenes,
  customTerms,
  studyQuestion,
}: BioWorkbenchModalProps) {
  const [activeTab, setActiveTab] = useState<"figures" | "dossier" | "volcano" | "heatmap" | "pca" | "enrichment" | "table" | "validation" | "insights">(initialTab);
  const [validationTargetGene, setValidationTargetGene] = useState<string>("CRISPLD2");
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const activeSessionId = useBiomniStore((state) => state.activeSessionId);
  const exportDossier = useBiomniStore((state) => state.exportDossier);
  const isExportingDossier = useBiomniStore((state) => state.isExportingDossier);

  const handleOpenValidation = (geneName: string) => {
    setValidationTargetGene(geneName);
    setActiveTab("validation");
  };

  if (!isOpen) return null;

  const summary = benchmarkData.summary;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4"
      data-testid="bio-workbench-modal"
    >
      <div
        className={`flex flex-col rounded-xl bg-white text-slate-900 shadow-2xl border border-slate-200 transition-all ${
          isFullscreen
            ? "fixed inset-2 w-[calc(100%-16px)] h-[calc(100%-16px)]"
            : "w-full max-w-5xl max-h-[92vh]"
        }`}
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5 bg-slate-50/80 rounded-t-xl">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs">
              <Flame className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-bold text-slate-900">
                  生信科研探索与结果看板 (Bioinformatics Studio)
                </h2>
                <span className="rounded bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 border border-emerald-200">
                  双引擎共识 · 689 DEGs
                </span>
              </div>
              <p className="text-[11px] text-slate-500">
                {summary.title} · {summary.dataset}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              data-testid="workbench-export-dossier-btn"
              onClick={() => void exportDossier()}
              disabled={isExportingDossier}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md border border-indigo-200 bg-indigo-50 text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition-colors shadow-2xs"
              title="一键打包导出包含离线 HTML 研报、数据表格与 SHA-256 校验清单的科研成果卷宗 (ZIP)"
            >
              <Archive className="h-3.5 w-3.5 text-indigo-600" />
              <span>{isExportingDossier ? "正在打包卷宗…" : "打包导出科研卷宗 (ZIP)"}</span>
            </button>
            <button
              type="button"
              onClick={() => setIsFullscreen(!isFullscreen)}
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 transition"
              title={isFullscreen ? "还原窗口" : "最大化全屏"}
            >
              {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700 transition"
              title="关闭"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Tab Navigation */}
        <div className="flex items-center gap-1 border-b border-slate-200 bg-white px-5 pt-2">
          <button
            type="button"
            data-testid="tab-volcano-btn"
            onClick={() => setActiveTab("volcano")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "volcano"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <Flame className="h-3.5 w-3.5" />
            <span>交互式火山图 (Volcano Plot)</span>
          </button>

          <button
            type="button"
            data-testid="tab-heatmap-btn"
            onClick={() => setActiveTab("heatmap")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "heatmap"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            <span>差异表达热图 (Expression Heatmap)</span>
          </button>

          <button
            type="button"
            data-testid="tab-pca-btn"
            onClick={() => setActiveTab("pca")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "pca"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <Layers className="h-3.5 w-3.5" />
            <span>样本 PCA 质控 (PCA QC)</span>
          </button>

          <button
            type="button"
            data-testid="tab-enrichment-btn"
            onClick={() => setActiveTab("enrichment")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "enrichment"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <BarChart2 className="h-3.5 w-3.5" />
            <span>功能通路富集 (Pathway Dotplot)</span>
          </button>

          <button
            type="button"
            data-testid="tab-table-btn"
            onClick={() => setActiveTab("table")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "table"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <TableProperties className="h-3.5 w-3.5" />
            <span>差异基因数据表 (DEG Table)</span>
          </button>

          <button
            type="button"
            data-testid="tab-validation-btn"
            onClick={() => setActiveTab("validation")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "validation"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <FlaskConical className="h-3.5 w-3.5" />
            <span>分子验证向导 (qPCR Studio)</span>
          </button>

          <button
            type="button"
            data-testid="tab-insights-btn"
            onClick={() => setActiveTab("insights")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "insights"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" />
            <span>生物学机制与文献 (Insights)</span>
          </button>

          <button
            type="button"
            data-testid="tab-dossier-btn"
            onClick={() => setActiveTab("dossier")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "dossier"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <Dna className="h-3.5 w-3.5" />
            <span>单基因档案 (Gene Dossier)</span>
          </button>

          <button
            type="button"
            data-testid="tab-figures-btn"
            onClick={() => setActiveTab("figures")}
            className={`flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition ${
              activeTab === "figures"
                ? "border-blue-600 text-blue-600"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            <span>出版级图版 (Figures & PDF)</span>
          </button>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-5" data-testid="workbench-modal-body">
          {activeTab === "dossier" && (
            <SingleGeneDossierStudio
              initialGene={validationTargetGene}
              studyQuestion={studyQuestion}
              customGenes={customGenes}
              onOpenValidation={handleOpenValidation}
            />
          )}
          {activeTab === "figures" && (
            <MultiPanelFigureStudio
              studyQuestion={studyQuestion}
              customGenes={customGenes}
              onOpenValidation={handleOpenValidation}
            />
          )}
          {activeTab === "volcano" && (
            <VolcanoPlotStudio
              customGenes={customGenes ?? (benchmarkData.genes as GenePoint[])}
              studyQuestion={studyQuestion}
              sessionId={activeSessionId}
              onOpenValidationStudio={handleOpenValidation}
            />
          )}
          {activeTab === "heatmap" && (
            <ExpressionHeatmapStudio
              selectedGene={validationTargetGene}
              onSelectGene={(gene) => setValidationTargetGene(gene)}
            />
          )}
          {activeTab === "pca" && <PcaQcStudio />}
          {activeTab === "enrichment" && (
            <EnrichmentDotplotStudio
              customTerms={customTerms ?? DEMO_ENRICHMENT_TERMS}
              studyQuestion={studyQuestion}
            />
          )}
          {activeTab === "table" && (
            <DegExplorerTable
              customGenes={customGenes}
              studyQuestion={studyQuestion}
              sessionId={activeSessionId}
              onOpenValidationStudio={handleOpenValidation}
            />
          )}
          {activeTab === "validation" && (
            <MolecularValidationStudio
              sessionId={activeSessionId}
              initialTargetGene={validationTargetGene}
            />
          )}
          {activeTab === "insights" && (
            <AcademicInsightsStudio
              studyQuestion={studyQuestion}
              onOpenValidation={handleOpenValidation}
            />
          )}
        </div>
      </div>
    </div>
  );
}
