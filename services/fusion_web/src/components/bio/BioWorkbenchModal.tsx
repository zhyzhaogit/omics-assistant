import React, { useState } from "react";
import {
  X,
  Maximize2,
  Minimize2,
  Flame,
  Layers,
  TableProperties,
  BookOpen,
  Sparkles,
  ExternalLink,
  ShieldCheck,
  CheckCircle2,
} from "lucide-react";
import { VolcanoPlotStudio } from "./VolcanoPlotStudio";
import { PcaQcStudio } from "./PcaQcStudio";
import { DegExplorerTable } from "./DegExplorerTable";
import benchmarkData from "./benchmarkData.json";

interface BioWorkbenchModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialTab?: "volcano" | "pca" | "table" | "insights";
}

export function BioWorkbenchModal({
  isOpen,
  onClose,
  initialTab = "volcano",
}: BioWorkbenchModalProps) {
  const [activeTab, setActiveTab] = useState<"volcano" | "pca" | "table" | "insights">(initialTab);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);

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
            : "w-full max-w-4xl max-h-[90vh]"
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

          <div className="flex items-center gap-1.5">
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
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-5">
          {activeTab === "volcano" && <VolcanoPlotStudio />}
          {activeTab === "pca" && <PcaQcStudio />}
          {activeTab === "table" && <DegExplorerTable />}
          {activeTab === "insights" && (
            <div className="space-y-4 text-xs leading-relaxed text-slate-700">
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
                <h3 className="text-sm font-bold text-slate-900 mb-2 flex items-center gap-2">
                  <BookOpen className="h-4 w-4 text-blue-600" />
                  <span>核心文献基准 (Literature Benchmark)</span>
                </h3>
                <p className="text-slate-700">
                  <strong>论文标题</strong>：RNA-Seq transcriptome profiling identifies CRISPLD2 as a glucocorticoid responsive gene that modulates cytokine function in airway smooth muscle cells.
                  <br />
                  <strong>作者与期刊</strong>：Himes BE, Jiang X, Wagner P, et al. <em>PLoS ONE</em>, 2014, 9(6): e99625.
                  <br />
                  <strong>数据库索引</strong>：PMID: 24926665 · GEO: GSE52778
                </p>
                <div className="mt-2.5">
                  <a
                    href="https://europepmc.org/article/MED/24926665"
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-blue-600 hover:underline font-medium"
                  >
                    <span>在 Europe PMC 查阅文献全文</span>
                    <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-white p-3.5 space-y-2.5">
                <h3 className="text-sm font-bold text-slate-900">核心生物标志物分子生物学机制</h3>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div className="rounded-md border border-red-200 bg-red-50/50 p-2.5">
                    <div className="font-mono font-bold text-red-800 text-sm">CRISPLD2</div>
                    <div className="text-[11px] text-red-600 font-medium">log₂FC = +2.62 · 上调</div>
                    <p className="mt-1 text-slate-600 text-[11px]">
                      受地塞米松显著诱导，作用于平滑肌细胞负调控 IL-6/IL-8 等促炎因子分泌，是治疗气道高反应性的保护性内源分子。
                    </p>
                  </div>

                  <div className="rounded-md border border-red-200 bg-red-50/50 p-2.5">
                    <div className="font-mono font-bold text-red-800 text-sm">DUSP1 (MKP-1)</div>
                    <div className="text-[11px] text-red-600 font-medium">log₂FC = +2.96 · 上调</div>
                    <p className="mt-1 text-slate-600 text-[11px]">
                      双特异性磷酸酶，糖皮质激素受体激活的早期直接靶点，去磷酸化阻断 p38 MAPK 炎症信号传导。
                    </p>
                  </div>

                  <div className="rounded-md border border-blue-200 bg-blue-50/50 p-2.5">
                    <div className="font-mono font-bold text-blue-800 text-sm">VCAM1</div>
                    <div className="text-[11px] text-blue-600 font-medium">log₂FC = -3.53 · 下调</div>
                    <p className="mt-1 text-slate-600 text-[11px]">
                      白细胞黏附分子，地塞米松下调其表达阻断嗜酸性粒细胞与 T 细胞向哮喘气道平滑肌层的黏附与浸润。
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
