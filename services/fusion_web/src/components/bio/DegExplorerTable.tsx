import React, { useState, useMemo } from "react";
import {
  Search,
  Download,
  Sparkles,
  ArrowUpDown,
  Filter,
  ExternalLink,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import benchmarkData from "./benchmarkData.json";
import { useBiomniStore } from "../../store/useBiomniStore";

export interface GeneRow {
  gene: string;
  log2fc: number;
  deseq2_fdr: number;
  edger_fdr: number;
  is_significant: boolean;
  category: string;
  is_landmark?: boolean;
  title?: string;
  detail?: string;
}

export function DegExplorerTable() {
  const [filterTab, setFilterTab] = useState<"all" | "up" | "down" | "landmarks">("landmarks");
  const [search, setSearch] = useState<string>("");
  const [sortKey, setSortKey] = useState<"fc_desc" | "fc_asc" | "fdr">("fc_desc");
  const [page, setPage] = useState<number>(0);
  const pageSize = 12;

  const setComposerDraft = useBiomniStore((state) => state.setComposerDraft);

  const genes: GeneRow[] = (benchmarkData.genes as GeneRow[]).filter((g) => g.is_significant);

  const filteredGenes = useMemo(() => {
    let list = genes;

    if (filterTab === "up") {
      list = list.filter((g) => g.log2fc > 0);
    } else if (filterTab === "down") {
      list = list.filter((g) => g.log2fc < 0);
    } else if (filterTab === "landmarks") {
      list = list.filter((g) => g.is_landmark);
    }

    if (search.trim()) {
      const q = search.trim().toLowerCase();
      list = list.filter(
        (g) =>
          g.gene.toLowerCase().includes(q) ||
          (g.title && g.title.toLowerCase().includes(q)) ||
          (g.detail && g.detail.toLowerCase().includes(q))
      );
    }

    // Sort
    return [...list].sort((a, b) => {
      if (sortKey === "fc_desc") return b.log2fc - a.log2fc;
      if (sortKey === "fc_asc") return a.log2fc - b.log2fc;
      return a.deseq2_fdr - b.deseq2_fdr;
    });
  }, [genes, filterTab, search, sortKey]);

  const totalPages = Math.ceil(filteredGenes.length / pageSize);
  const pagedRows = filteredGenes.slice(page * pageSize, (page + 1) * pageSize);

  const handleAskAi = (g: GeneRow) => {
    const prompt = `请深入解读差异表达基因 ${g.gene}（log2FC = ${g.log2fc > 0 ? "+" : ""}${g.log2fc}, FDR = ${g.deseq2_fdr < 1e-10 ? "< 1e-10" : g.deseq2_fdr.toExponential(2)}）：它在人原代气道平滑肌细胞（HASM）及糖皮质激素（地塞米松）抗炎治疗中的具体生物学机制和已知文献报道是什么？`;
    setComposerDraft(prompt);
  };

  const handleDownloadCsv = () => {
    const headers = ["Gene", "Mean_log2FC", "PyDESeq2_FDR", "edgeR_FDR", "Category", "Annotation"];
    const rows = filteredGenes.map((g) => [
      g.gene,
      g.log2fc,
      g.deseq2_fdr,
      g.edger_fdr,
      g.category,
      `"${g.title || ""} ${g.detail || ""}"`,
    ]);
    const csvContent = [headers.join(","), ...rows.map((r) => r.join(","))].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", `biomni_deg_results_${filterTab}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <div className="flex flex-col gap-3 text-slate-800" data-testid="deg-table-studio">
      {/* Search & Tabs Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-lg border border-slate-200 bg-slate-50/90 p-2.5">
        <div className="flex items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => {
              setFilterTab("landmarks");
              setPage(0);
            }}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              filterTab === "landmarks"
                ? "bg-purple-600 text-white shadow-xs"
                : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
            }`}
          >
            ⭐ 核心标志物 (10)
          </button>
          <button
            type="button"
            onClick={() => {
              setFilterTab("all");
              setPage(0);
            }}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              filterTab === "all"
                ? "bg-slate-900 text-white shadow-xs"
                : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-100"
            }`}
          >
            全部高置信 DEG (689)
          </button>
          <button
            type="button"
            onClick={() => {
              setFilterTab("up");
              setPage(0);
            }}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              filterTab === "up"
                ? "bg-red-600 text-white shadow-xs"
                : "bg-white text-red-700 border border-red-200 hover:bg-red-50"
            }`}
          >
            显著上调 (382)
          </button>
          <button
            type="button"
            onClick={() => {
              setFilterTab("down");
              setPage(0);
            }}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              filterTab === "down"
                ? "bg-blue-600 text-white shadow-xs"
                : "bg-white text-blue-700 border border-blue-200 hover:bg-blue-50"
            }`}
          >
            显著下调 (307)
          </button>
        </div>

        <div className="flex items-center gap-2">
          {/* Quick Search */}
          <div className="relative w-44">
            <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="搜索基因 / 功能"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(0);
              }}
              className="w-full rounded-md border border-slate-300 bg-white py-1 pl-8 pr-2 text-xs placeholder:text-slate-400 focus:border-blue-500 focus:outline-none"
            />
          </div>

          <button
            type="button"
            onClick={handleDownloadCsv}
            className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50 transition"
          >
            <Download className="h-3.5 w-3.5 text-slate-500" />
            <span>导出 CSV</span>
          </button>
        </div>
      </div>

      {/* Interactive Table */}
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-xs">
        <table className="w-full border-collapse text-left text-xs">
          <thead className="border-b border-slate-200 bg-slate-100/80 font-medium text-slate-700">
            <tr>
              <th className="px-3 py-2">基因 (Gene)</th>
              <th
                className="cursor-pointer px-3 py-2 hover:text-slate-950 select-none"
                onClick={() => setSortKey((k) => (k === "fc_desc" ? "fc_asc" : "fc_desc"))}
              >
                <div className="flex items-center gap-1">
                  <span>log₂FC</span>
                  <ArrowUpDown className="h-3 w-3 text-slate-400" />
                </div>
              </th>
              <th
                className="cursor-pointer px-3 py-2 hover:text-slate-950 select-none"
                onClick={() => setSortKey("fdr")}
              >
                <div className="flex items-center gap-1">
                  <span>FDR (PyDESeq2)</span>
                  <ArrowUpDown className="h-3 w-3 text-slate-400" />
                </div>
              </th>
              <th className="px-3 py-2">FDR (edgeR)</th>
              <th className="px-3 py-2">生物学先验与机制注解</th>
              <th className="px-3 py-2 text-right">探索</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {pagedRows.length === 0 ? (
              <tr>
                <td colSpan={6} className="py-8 text-center text-slate-400">
                  未找到符合条件的基因
                </td>
              </tr>
            ) : (
              pagedRows.map((g) => (
                <tr key={g.gene} className="hover:bg-slate-50/80 transition-colors">
                  <td className="px-3 py-2 font-mono font-bold text-slate-900">
                    <div className="flex items-center gap-1.5">
                      <span>{g.gene}</span>
                      {g.is_landmark && (
                        <span className="rounded bg-purple-100 px-1 py-0.2 text-[9px] font-semibold text-purple-800">
                          Landmark
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-3 py-2 font-mono">
                    <span
                      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-bold ${
                        g.log2fc > 0 ? "bg-red-50 text-red-700" : "bg-blue-50 text-blue-700"
                      }`}
                    >
                      {g.log2fc > 0 ? `+${g.log2fc}` : g.log2fc}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-slate-600 text-[11px]">
                    {g.deseq2_fdr < 1e-10 ? "< 1e-10" : g.deseq2_fdr.toExponential(2)}
                  </td>
                  <td className="px-3 py-2 font-mono text-slate-600 text-[11px]">
                    {g.edger_fdr < 1e-10 ? "< 1e-10" : g.edger_fdr.toExponential(2)}
                  </td>
                  <td className="px-3 py-2 text-slate-700 max-w-sm">
                    {g.title && <span className="font-semibold text-slate-900 mr-1">[{g.title}]</span>}
                    <span className="text-[11px] leading-tight text-slate-600">
                      {g.detail || "双引擎独立共识显著检出差异基因。"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => handleAskAi(g)}
                      title="在对话中向 AI 深入探讨该靶点"
                      className="inline-flex items-center gap-1 rounded bg-blue-50 px-2 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100 transition"
                    >
                      <Sparkles className="h-3 w-3" />
                      <span>追问</span>
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between text-xs text-slate-500 px-1">
          <div>
            显示第 {page * pageSize + 1} 至 {Math.min((page + 1) * pageSize, filteredGenes.length)} 条，共 {filteredGenes.length} 条
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="rounded border border-slate-200 p-1 disabled:opacity-30 hover:bg-slate-100"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <span className="font-mono">
              {page + 1} / {totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages - 1}
              onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
              className="rounded border border-slate-200 p-1 disabled:opacity-30 hover:bg-slate-100"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
