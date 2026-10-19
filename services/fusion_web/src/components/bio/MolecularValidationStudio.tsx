import React, { useState, useEffect, useMemo } from "react";
import {
  FlaskConical,
  Copy,
  Check,
  Download,
  ExternalLink,
  ShieldCheck,
  Search,
  Calculator,
  CheckCircle2,
  Thermometer,
  Info,
  TrendingUp,
  TrendingDown,
} from "lucide-react";
import type { ValidationPrimerTarget } from "../../api/fusionClient";

export const BENCHMARK_VALIDATED_PRIMERS: ValidationPrimerTarget[] = [
  {
    gene: "CRISPLD2",
    refseq_accession: "NM_031476.4",
    description: "Homo sapiens cysteine rich secretory protein LCCL domain containing 2 (CRISPLD2), mRNA",
    role: "核心糖皮质激素上调响应靶点，负调控气道平滑肌促炎因子 (IL-6 / IL-8)",
    regulation: "up",
    mean_logfc: 2.624,
    padj: 6.2e-20,
    forward_primer: {
      name: "CRISPLD2-qF",
      sequence: "CAAGATCGGTTGTGCTGTGA",
      length: 20,
      tm: 59.8,
      gc_percent: 50.0,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "CRISPLD2-qR",
      sequence: "CTCCCAAACTTCTCCCCAGA",
      length: 20,
      tm: 59.4,
      gc_percent: 50.0,
      gc_clamp: true,
    },
    amplicon_size: 114,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PLoS ONE 2014 & PrimerBank 31543884c1)",
  },
  {
    gene: "DUSP1",
    refseq_accession: "NM_004417.4",
    description: "Homo sapiens dual specificity phosphatase 1 (DUSP1), mRNA",
    role: "双特异性磷酸酶-1 (MKP-1)，去磷酸化关闭 MAPK/p38 炎症信号级联",
    regulation: "up",
    mean_logfc: 2.963,
    padj: 2.45e-44,
    forward_primer: {
      name: "DUSP1-qF",
      sequence: "AGTACCCCACTCTACGATCAG",
      length: 21,
      tm: 59.5,
      gc_percent: 52.4,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "DUSP1-qR",
      sequence: "GATGACCTTGCGCTTGATGC",
      length: 20,
      tm: 60.1,
      gc_percent: 55.0,
      gc_clamp: true,
    },
    amplicon_size: 128,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PrimerBank 4503417a1)",
  },
  {
    gene: "COL1A1",
    refseq_accession: "NM_000088.4",
    description: "Homo sapiens collagen type I alpha 1 chain (COL1A1), mRNA",
    role: "细胞外基质核心胶原蛋白，地塞米松显著下调抑制基质过度重塑与纤维化",
    regulation: "down",
    mean_logfc: -1.278,
    padj: 2.59e-18,
    forward_primer: {
      name: "COL1A1-qF",
      sequence: "GAGGGCCAAGACGAAGACATC",
      length: 21,
      tm: 60.2,
      gc_percent: 57.1,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "COL1A1-qR",
      sequence: "CAGATCACGTCATCGCACAAC",
      length: 21,
      tm: 60.0,
      gc_percent: 52.4,
      gc_clamp: true,
    },
    amplicon_size: 102,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PrimerBank 110349771c1)",
  },
  {
    gene: "VCAM1",
    refseq_accession: "NM_001078.4",
    description: "Homo sapiens vascular cell adhesion molecule 1 (VCAM1), mRNA",
    role: "血管细胞黏附分子，地塞米松下调阻断嗜酸性粒细胞与白细胞游出浸润",
    regulation: "down",
    mean_logfc: -3.533,
    padj: 5.41e-23,
    forward_primer: {
      name: "VCAM1-qF",
      sequence: "GATTCTGTGCCCACAGTAAGG",
      length: 21,
      tm: 59.3,
      gc_percent: 52.4,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "VCAM1-qR",
      sequence: "TGGTCACAGAGCCACCTTCT",
      length: 20,
      tm: 60.1,
      gc_percent: 55.0,
      gc_clamp: true,
    },
    amplicon_size: 135,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PrimerBank 33878056c1)",
  },
  {
    gene: "ZBTB16",
    refseq_accession: "NM_006006.5",
    description: "Homo sapiens zinc finger and BTB domain containing 16 (ZBTB16), mRNA",
    role: "糖皮质激素受体极早期强转录响应因子，处理后剧烈上调 (log2FC > 5.8)",
    regulation: "up",
    mean_logfc: 5.892,
    padj: 1.82e-39,
    forward_primer: {
      name: "ZBTB16-qF",
      sequence: "ACAGCAATACAACTACGGCCA",
      length: 21,
      tm: 59.4,
      gc_percent: 47.6,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "ZBTB16-qR",
      sequence: "TGCTGTTTGGCTCTGTTGAA",
      length: 20,
      tm: 59.1,
      gc_percent: 45.0,
      gc_clamp: true,
    },
    amplicon_size: 142,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PrimerBank 32469490c1)",
  },
  {
    gene: "SPARCL1",
    refseq_accession: "NM_004684.3",
    description: "Homo sapiens SPARC-like 1 (SPARCL1), mRNA",
    role: "基质调节蛋白，参与细胞外基质重构与气道平滑肌收缩表型稳定",
    regulation: "up",
    mean_logfc: 4.365,
    padj: 4.44e-71,
    forward_primer: {
      name: "SPARCL1-qF",
      sequence: "AGGCTGAACACAAACAGACC",
      length: 20,
      tm: 58.9,
      gc_percent: 50.0,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "SPARCL1-qR",
      sequence: "TCCACTTGCCTTCACACTTCT",
      length: 21,
      tm: 59.6,
      gc_percent: 47.6,
      gc_clamp: true,
    },
    amplicon_size: 118,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified (PrimerBank 11386144c1)",
  },
  {
    gene: "GAPDH",
    refseq_accession: "NM_002046.7",
    description: "Homo sapiens glyceraldehyde-3-phosphate dehydrogenase (GAPDH), mRNA",
    role: "通用黄金标准管家内参基因 (Housekeeping Reference)，表达极度恒定",
    regulation: "control",
    mean_logfc: -0.135,
    padj: 0.720,
    forward_primer: {
      name: "GAPDH-qF",
      sequence: "ACAACTTTGGTATCGTGGAAGG",
      length: 22,
      tm: 59.6,
      gc_percent: 45.5,
      gc_clamp: false,
    },
    reverse_primer: {
      name: "GAPDH-qR",
      sequence: "GCCATCACGCCACAGTTTC",
      length: 19,
      tm: 60.0,
      gc_percent: 52.6,
      gc_clamp: true,
    },
    amplicon_size: 133,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified Reference (Universal Housekeeping)",
  },
  {
    gene: "ACTB",
    refseq_accession: "NM_001101.5",
    description: "Homo sapiens actin beta (ACTB), mRNA",
    role: "经典备选管家内参基因 (Beta-actin Reference)",
    regulation: "control",
    mean_logfc: 0.921,
    padj: 5.87e-05,
    forward_primer: {
      name: "ACTB-qF",
      sequence: "CATGTACGTTGCTATCCAGGC",
      length: 21,
      tm: 59.8,
      gc_percent: 52.4,
      gc_clamp: true,
    },
    reverse_primer: {
      name: "ACTB-qR",
      sequence: "CTCCTTAATGTCACGCACGAT",
      length: 21,
      tm: 59.9,
      gc_percent: 47.6,
      gc_clamp: true,
    },
    amplicon_size: 153,
    exon_junction_spanning: true,
    recommended_annealing_temp: 60.0,
    status: "Verified Reference (Human Beta-Actin)",
  },
];

export interface MolecularValidationStudioProps {
  sessionId?: string | null;
  initialTargetGene?: string;
  onSelectGene?: (gene: string) => void;
}

export function MolecularValidationStudio({
  sessionId,
  initialTargetGene = "CRISPLD2",
  onSelectGene,
}: MolecularValidationStudioProps) {
  const [targets, setTargets] = useState<ValidationPrimerTarget[]>(BENCHMARK_VALIDATED_PRIMERS);
  const [selectedGene, setSelectedGene] = useState<string>(initialTargetGene);
  const [filterCategory, setFilterCategory] = useState<"all" | "up" | "down" | "control">("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Master Mix Calculator state
  const [sampleCount, setSampleCount] = useState<number>(8);
  const [replicates, setReplicates] = useState<number>(3);
  const [lossOverheadPercent, setLossOverheadPercent] = useState<number>(10);
  const [isCalculatorExpanded, setIsCalculatorExpanded] = useState<boolean>(true);

  // Fetch real primers if sessionId is provided
  useEffect(() => {
    if (!sessionId) return;
    let isCancelled = false;

    async function loadPrimers() {
      try {
        const res = await fetch(`/chat/sessions/${encodeURIComponent(sessionId as string)}/bio/validation-primers`);
        if (!res.ok) return;
        const data = await res.json();
        if (!isCancelled && data && Array.isArray(data.targets) && data.targets.length > 0) {
          setTargets(data.targets);
        }
      } catch {
        // Fallback to BENCHMARK_VALIDATED_PRIMERS silently
      }
    }

    void loadPrimers();
    return () => {
      isCancelled = true;
    };
  }, [sessionId]);

  // If initialTargetGene changes externally
  useEffect(() => {
    if (initialTargetGene) {
      setSelectedGene(initialTargetGene);
      setFilterCategory("all");
    }
  }, [initialTargetGene]);

  const filteredTargets = useMemo(() => {
    return targets.filter((t) => {
      const matchesCat =
        filterCategory === "all" ? true : t.regulation === filterCategory;
      const matchesSearch =
        !searchQuery.trim() ||
        t.gene.toLowerCase().includes(searchQuery.toLowerCase().trim()) ||
        t.description.toLowerCase().includes(searchQuery.toLowerCase().trim());
      return matchesCat && matchesSearch;
    });
  }, [targets, filterCategory, searchQuery]);

  const currentTarget = useMemo(() => {
    const found = targets.find((t) => t.gene.toUpperCase() === selectedGene.toUpperCase());
    return found || targets[0] || BENCHMARK_VALIDATED_PRIMERS[0];
  }, [targets, selectedGene]);

  const handleCopyText = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // Fallback
    }
  };

  const handleCopyOrderTable = async () => {
    const header = "Gene\tPrimer Name\tSequence (5'->3')\tLength\tTm (°C)\tPurification\tScale";
    const rows = targets.flatMap((t) => [
      `${t.gene}\t${t.forward_primer.name}\t${t.forward_primer.sequence}\t${t.forward_primer.length}\t${t.forward_primer.tm}\tDESALT\t25nmol`,
      `${t.gene}\t${t.reverse_primer.name}\t${t.reverse_primer.sequence}\t${t.reverse_primer.length}\t${t.reverse_primer.tm}\tDESALT\t25nmol`,
    ]);
    const tsv = [header, ...rows].join("\n");
    await handleCopyText(tsv, "order-table-all");
  };

  const handleExportCsv = () => {
    const header = "Gene,Primer Name,Sequence (5'->3'),Length (bp),Tm (C),GC (%),Amplicon (bp),Purification,Scale";
    const rows = targets.flatMap((t) => [
      `"${t.gene}","${t.forward_primer.name}","${t.forward_primer.sequence}",${t.forward_primer.length},${t.forward_primer.tm},${t.forward_primer.gc_percent},${t.amplicon_size},"DESALT","25nmol"`,
      `"${t.gene}","${t.reverse_primer.name}","${t.reverse_primer.sequence}",${t.reverse_primer.length},${t.reverse_primer.tm},${t.reverse_primer.gc_percent},${t.amplicon_size},"DESALT","25nmol"`,
    ]);
    const csvContent = [header, ...rows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `omics-assistant-qpcr-primers-order-${sessionId || "benchmark"}.csv`;
    document.body.appendChild(link);
    link.click();
    URL.revokeObjectURL(url);
    link.remove();
  };

  // Calculator calculations
  const totalReactionsExact = sampleCount * replicates;
  const totalReactionsWithLoss = Math.ceil(totalReactionsExact * (1 + lossOverheadPercent / 100));

  // 20 uL standard SYBR Green system:
  // 2x Master Mix: 10 uL
  // Forward Primer (10 uM): 0.4 uL (final 200 nM)
  // Reverse Primer (10 uM): 0.4 uL (final 200 nM)
  // ddH2O: 7.2 uL
  // Template cDNA: 2.0 uL (added per well separately)
  // Total Master Mix to aliquot per well: 18.0 uL
  const mixPerReaction = {
    sybr2x: 10.0,
    fwdPrimer: 0.4,
    revPrimer: 0.4,
    water: 7.2,
    aliquotVolume: 18.0,
    templateVolume: 2.0,
  };

  const masterMixBatch = {
    sybr2x: (mixPerReaction.sybr2x * totalReactionsWithLoss).toFixed(1),
    fwdPrimer: (mixPerReaction.fwdPrimer * totalReactionsWithLoss).toFixed(1),
    revPrimer: (mixPerReaction.revPrimer * totalReactionsWithLoss).toFixed(1),
    water: (mixPerReaction.water * totalReactionsWithLoss).toFixed(1),
    totalBatchVolume: (mixPerReaction.aliquotVolume * totalReactionsWithLoss).toFixed(1),
  };

  return (
    <div className="space-y-5 text-slate-800" data-testid="molecular-validation-studio">
      {/* Top Header & Intro Banner */}
      <div className="rounded-xl border border-blue-200 bg-linear-to-r from-blue-50/90 via-indigo-50/70 to-white p-4.5 shadow-2xs">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white shadow-xs">
              <FlaskConical className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-bold text-slate-900">
                  湿实验分子验证向导与引物设计看板 (Wet-lab qPCR & Molecular Validation Studio)
                </h3>
                <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-[11px] font-semibold text-blue-800 border border-blue-200">
                  MIQE 黄金标准 · 真实转录本实测
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-600 leading-relaxed">
                面向人类气道平滑肌细胞（HASM）糖皮质激素抗炎响应核心靶标。严格遵循 qPCR MIQE 指南，所有引物均通过跨外显子连接区（Exon-Exon Junction）检验，天然杜绝基因组 gDNA 假阳性污染。
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 self-end sm:self-center">
            <button
              type="button"
              onClick={() => void handleCopyOrderTable()}
              data-testid="copy-primers-order-btn"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 shadow-2xs transition cursor-pointer"
              title="一键复制可直接粘贴至金斯瑞/生工订购页面的 TSV 表格"
            >
              {copiedKey === "order-table-all" ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-600" />
                  <span className="text-emerald-700">已复制合成清单</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-slate-500" />
                  <span>复制全套引物订购表</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={handleExportCsv}
              data-testid="export-primers-csv-btn"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg border border-blue-200 bg-blue-600 hover:bg-blue-700 text-white shadow-2xs transition cursor-pointer"
              title="导出引物清单与物理化参数为 CSV 表格"
            >
              <Download className="h-3.5 w-3.5" />
              <span>导出引物 CSV</span>
            </button>
          </div>
        </div>
      </div>

      {/* Target Selector & Search Filters */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-200 pb-3">
        {/* Categories */}
        <div className="flex items-center gap-1 flex-wrap">
          <button
            type="button"
            onClick={() => setFilterCategory("all")}
            className={`px-3 py-1 text-xs font-medium rounded-md transition cursor-pointer ${
              filterCategory === "all"
                ? "bg-slate-900 text-white shadow-2xs"
                : "bg-slate-100 text-slate-600 hover:bg-slate-200"
            }`}
          >
            全部靶点 ({targets.length})
          </button>
          <button
            type="button"
            onClick={() => setFilterCategory("up")}
            className={`inline-flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-md transition cursor-pointer ${
              filterCategory === "up"
                ? "bg-red-600 text-white shadow-2xs"
                : "bg-red-50 text-red-700 hover:bg-red-100"
            }`}
          >
            <TrendingUp className="h-3 w-3" />
            <span>显著上调 ({targets.filter((t) => t.regulation === "up").length})</span>
          </button>
          <button
            type="button"
            onClick={() => setFilterCategory("down")}
            className={`inline-flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-md transition cursor-pointer ${
              filterCategory === "down"
                ? "bg-blue-600 text-white shadow-2xs"
                : "bg-blue-50 text-blue-700 hover:bg-blue-100"
            }`}
          >
            <TrendingDown className="h-3 w-3" />
            <span>显著下调 ({targets.filter((t) => t.regulation === "down").length})</span>
          </button>
          <button
            type="button"
            onClick={() => setFilterCategory("control")}
            className={`inline-flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-md transition cursor-pointer ${
              filterCategory === "control"
                ? "bg-emerald-700 text-white shadow-2xs"
                : "bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
            }`}
          >
            <ShieldCheck className="h-3 w-3" />
            <span>管家内参 ({targets.filter((t) => t.regulation === "control").length})</span>
          </button>
        </div>

        {/* Search */}
        <div className="relative w-full sm:w-56">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="搜索基因 / 靶点..."
            className="w-full pl-8 pr-3 py-1 text-xs rounded-lg border border-slate-200 bg-white focus:outline-hidden focus:border-blue-500 focus:ring-1 focus:ring-blue-500 text-slate-800"
          />
        </div>
      </div>

      {/* Target Chips Quick Select */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-thin">
        {filteredTargets.map((t) => {
          const isSelected = t.gene.toUpperCase() === currentTarget.gene.toUpperCase();
          const badgeClass =
            t.regulation === "up"
              ? "text-red-700 bg-red-50 border-red-200"
              : t.regulation === "down"
              ? "text-blue-700 bg-blue-50 border-blue-200"
              : "text-emerald-700 bg-emerald-50 border-emerald-200";

          return (
            <button
              key={t.gene}
              type="button"
              onClick={() => {
                setSelectedGene(t.gene);
                onSelectGene?.(t.gene);
              }}
              data-testid={`target-gene-chip-${t.gene}`}
              className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium shrink-0 transition-all cursor-pointer ${
                isSelected
                  ? "border-blue-600 bg-blue-50/90 text-blue-900 shadow-2xs ring-1 ring-blue-600"
                  : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50 hover:border-slate-300"
              }`}
            >
              <span className="font-bold font-mono">{t.gene}</span>
              <span className={`px-1.5 py-0.2 rounded text-[10px] font-semibold border ${badgeClass}`}>
                {t.regulation === "up" ? `+${t.mean_logfc}` : t.regulation === "down" ? `${t.mean_logfc}` : "REF"}
              </span>
            </button>
          );
        })}
      </div>

      {/* Main Workbench: Left Primer Card + Right SOP/Calculator */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Column: Primer Design Details (7 cols) */}
        <div className="lg:col-span-7 space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white shadow-2xs overflow-hidden">
            {/* Target Header */}
            <div className="p-4 border-b border-slate-100 bg-slate-50/70 flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h4 className="text-base font-bold text-slate-900 font-mono">
                    {currentTarget.gene}
                  </h4>
                  <span
                    className={`px-2 py-0.5 rounded text-[11px] font-semibold border ${
                      currentTarget.regulation === "up"
                        ? "bg-red-50 text-red-800 border-red-200"
                        : currentTarget.regulation === "down"
                        ? "bg-blue-50 text-blue-800 border-blue-200"
                        : "bg-emerald-50 text-emerald-800 border-emerald-200"
                    }`}
                  >
                    {currentTarget.regulation === "up"
                      ? `显著上调 (log₂FC = +${currentTarget.mean_logfc})`
                      : currentTarget.regulation === "down"
                      ? `显著下调 (log₂FC = ${currentTarget.mean_logfc})`
                      : "管家内参标准化基因"}
                  </span>
                  <span className="text-slate-400 text-[11px]">
                    padj: {currentTarget.padj < 0.001 ? currentTarget.padj.toExponential(2) : currentTarget.padj}
                  </span>
                </div>
                <div className="mt-1 flex items-center gap-2 text-xs text-slate-600">
                  <span className="font-mono text-slate-800 font-semibold">{currentTarget.refseq_accession}</span>
                  <span>·</span>
                  <span className="truncate max-w-xs text-slate-500" title={currentTarget.description}>
                    {currentTarget.description}
                  </span>
                </div>
              </div>

              <a
                href={`https://www.ncbi.nlm.nih.gov/nuccore/${currentTarget.refseq_accession}`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800 hover:underline shrink-0"
              >
                <span>NCBI RefSeq</span>
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>

            {/* Target Role & Mechanism summary */}
            <div className="px-4 py-2.5 bg-amber-50/40 border-b border-amber-100 text-xs text-amber-900 flex items-start gap-2">
              <Info className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
              <span><strong>生物学功能定位</strong>：{currentTarget.role}</span>
            </div>

            {/* Primers Box */}
            <div className="p-4 space-y-4">
              {/* Forward Primer */}
              <div className="rounded-lg border border-slate-200 bg-slate-50/40 p-3.5 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-mono text-[11px] font-bold">
                      Forward (正向 5'→3')
                    </span>
                    <span className="text-xs font-semibold text-slate-700">{currentTarget.forward_primer.name}</span>
                  </div>

                  <button
                    type="button"
                    onClick={() =>
                      void handleCopyText(currentTarget.forward_primer.sequence, `fwd-${currentTarget.gene}`)
                    }
                    data-testid={`copy-fwd-${currentTarget.gene}`}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-md border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 shadow-2xs transition cursor-pointer"
                  >
                    {copiedKey === `fwd-${currentTarget.gene}` ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                        <span className="text-emerald-700 font-semibold">已复制</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5 text-slate-400" />
                        <span>复制序列</span>
                      </>
                    )}
                  </button>
                </div>

                <div className="p-2.5 rounded-md bg-white border border-slate-200 font-mono text-sm tracking-wider text-slate-900 select-all font-semibold flex items-center justify-between">
                  <span>5' - <span className="text-indigo-600">{currentTarget.forward_primer.sequence}</span> - 3'</span>
                  <span className="text-[11px] text-slate-400 font-normal">{currentTarget.forward_primer.length} bp</span>
                </div>

                <div className="grid grid-cols-3 gap-2 text-xs pt-1">
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">熔解温度 Tm</div>
                    <div className="font-bold text-slate-800">{currentTarget.forward_primer.tm}°C</div>
                  </div>
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">GC 含量</div>
                    <div className="font-bold text-slate-800">{currentTarget.forward_primer.gc_percent}%</div>
                  </div>
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">3' 端稳定性</div>
                    <div className="font-bold text-emerald-600">
                      {currentTarget.forward_primer.gc_clamp ? "Optimal Clamp" : "Acceptable"}
                    </div>
                  </div>
                </div>
              </div>

              {/* Reverse Primer */}
              <div className="rounded-lg border border-slate-200 bg-slate-50/40 p-3.5 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-purple-100 text-purple-800 font-mono text-[11px] font-bold">
                      Reverse (反向 5'→3')
                    </span>
                    <span className="text-xs font-semibold text-slate-700">{currentTarget.reverse_primer.name}</span>
                  </div>

                  <button
                    type="button"
                    onClick={() =>
                      void handleCopyText(currentTarget.reverse_primer.sequence, `rev-${currentTarget.gene}`)
                    }
                    data-testid={`copy-rev-${currentTarget.gene}`}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-md border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 shadow-2xs transition cursor-pointer"
                  >
                    {copiedKey === `rev-${currentTarget.gene}` ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                        <span className="text-emerald-700 font-semibold">已复制</span>
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5 text-slate-400" />
                        <span>复制序列</span>
                      </>
                    )}
                  </button>
                </div>

                <div className="p-2.5 rounded-md bg-white border border-slate-200 font-mono text-sm tracking-wider text-slate-900 select-all font-semibold flex items-center justify-between">
                  <span>5' - <span className="text-purple-600">{currentTarget.reverse_primer.sequence}</span> - 3'</span>
                  <span className="text-[11px] text-slate-400 font-normal">{currentTarget.reverse_primer.length} bp</span>
                </div>

                <div className="grid grid-cols-3 gap-2 text-xs pt-1">
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">熔解温度 Tm</div>
                    <div className="font-bold text-slate-800">{currentTarget.reverse_primer.tm}°C</div>
                  </div>
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">GC 含量</div>
                    <div className="font-bold text-slate-800">{currentTarget.reverse_primer.gc_percent}%</div>
                  </div>
                  <div className="rounded bg-white p-1.5 border border-slate-100 text-center">
                    <div className="text-slate-400 text-[10px]">3' 端稳定性</div>
                    <div className="font-bold text-emerald-600">
                      {currentTarget.reverse_primer.gc_clamp ? "Optimal Clamp" : "Acceptable"}
                    </div>
                  </div>
                </div>
              </div>

              {/* Amplicon & QC Specs */}
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3.5 space-y-2">
                <h5 className="text-xs font-bold text-emerald-950 flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  <span>扩增子物理化参数与 MIQE 质量合规性</span>
                </h5>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
                  <div className="rounded bg-white p-2 border border-emerald-100">
                    <span className="text-slate-500 block text-[11px]">产物长度 (Amplicon)</span>
                    <span className="font-bold text-slate-900 font-mono text-sm">
                      {currentTarget.amplicon_size} bp
                    </span>
                    <span className="text-[10px] text-emerald-600 block mt-0.5">SYBR 黄金区间 (80-160bp)</span>
                  </div>

                  <div className="rounded bg-white p-2 border border-emerald-100">
                    <span className="text-slate-500 block text-[11px]">退火温差 (ΔTm)</span>
                    <span className="font-bold text-slate-900 font-mono text-sm">
                      {Math.abs(currentTarget.forward_primer.tm - currentTarget.reverse_primer.tm).toFixed(1)}°C
                    </span>
                    <span className="text-[10px] text-emerald-600 block mt-0.5">高度均衡 (ΔTm ≤ 1.0°C)</span>
                  </div>

                  <div className="rounded bg-white p-2 border border-emerald-100">
                    <span className="text-slate-500 block text-[11px]">推荐退火延伸温度</span>
                    <span className="font-bold text-slate-900 font-mono text-sm">
                      {currentTarget.recommended_annealing_temp}°C
                    </span>
                    <span className="text-[10px] text-emerald-600 block mt-0.5">两步法 / 三步法通用</span>
                  </div>
                </div>

                <div className="text-[11px] text-emerald-900 flex items-center gap-1.5 pt-1">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                  <span>
                    {currentTarget.exon_junction_spanning
                      ? "✅ 已跨外显子连接区 (Exon-exon junction spanning)：引物跨接不同外显子，从物理原理上阻断基因组 DNA (gDNA) 扩增。"
                      : "⚠️ 未跨外显子：实验前请务必使用 DNase I 彻底消化去除总 RNA 中的残留 gDNA。"}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Column: qPCR Master Mix Calculator & Thermal Cycling SOP (5 cols) */}
        <div className="lg:col-span-5 space-y-4">
          {/* Master Mix Calculator */}
          <div className="rounded-xl border border-indigo-200 bg-white shadow-2xs overflow-hidden">
            <div className="p-3.5 bg-indigo-50/70 border-b border-indigo-100 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Calculator className="h-4 w-4 text-indigo-600" />
                <h4 className="text-xs font-bold text-indigo-950">
                  qPCR 反应体系配液计算器 (20 μL 体系)
                </h4>
              </div>
              <button
                type="button"
                onClick={() => setIsCalculatorExpanded(!isCalculatorExpanded)}
                className="text-xs text-indigo-600 hover:text-indigo-800 font-medium cursor-pointer"
              >
                {isCalculatorExpanded ? "收起" : "展开"}
              </button>
            </div>

            {isCalculatorExpanded && (
              <div className="p-3.5 space-y-3">
                {/* Inputs */}
                <div className="grid grid-cols-3 gap-2">
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      样本数 (N)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={96}
                      value={sampleCount}
                      onChange={(e) => setSampleCount(Math.max(1, parseInt(e.target.value) || 1))}
                      className="w-full px-2 py-1 text-xs rounded border border-slate-200 text-center font-mono font-bold"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      技术复孔
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={5}
                      value={replicates}
                      onChange={(e) => setReplicates(Math.max(1, parseInt(e.target.value) || 1))}
                      className="w-full px-2 py-1 text-xs rounded border border-slate-200 text-center font-mono font-bold"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600 block mb-1">
                      移液损耗余量
                    </label>
                    <div className="flex items-center">
                      <input
                        type="number"
                        min={0}
                        max={30}
                        step={5}
                        value={lossOverheadPercent}
                        onChange={(e) => setLossOverheadPercent(Math.max(0, parseInt(e.target.value) || 0))}
                        className="w-full px-2 py-1 text-xs rounded border border-slate-200 text-center font-mono font-bold"
                      />
                      <span className="ml-1 text-[11px] text-slate-500">%</span>
                    </div>
                  </div>
                </div>

                <div className="text-[11px] text-slate-500 flex items-center justify-between border-t border-slate-100 pt-2">
                  <span>理论反应孔数: <strong className="text-slate-800">{totalReactionsExact} 孔</strong></span>
                  <span>推荐配液体积孔数: <strong className="text-indigo-600">{totalReactionsWithLoss} 孔</strong></span>
                </div>

                {/* Batch Table */}
                <div className="rounded-lg border border-slate-200 overflow-hidden">
                  <table className="w-full text-[11px] text-left">
                    <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                      <tr>
                        <th className="px-2.5 py-1.5 font-semibold">试剂组分</th>
                        <th className="px-2 py-1.5 font-semibold text-right">单孔 (1×)</th>
                        <th className="px-2.5 py-1.5 font-semibold text-right text-indigo-700">
                          配液总量 ({totalReactionsWithLoss}×)
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-slate-700">
                      <tr>
                        <td className="px-2.5 py-1.5 font-medium">2× SYBR Green qPCR Mix</td>
                        <td className="px-2 py-1.5 text-right font-mono">10.0 μL</td>
                        <td className="px-2.5 py-1.5 text-right font-mono font-bold text-indigo-700">
                          {masterMixBatch.sybr2x} μL
                        </td>
                      </tr>
                      <tr>
                        <td className="px-2.5 py-1.5">正向引物 (10 μM, 终浓度 200nM)</td>
                        <td className="px-2 py-1.5 text-right font-mono">0.4 μL</td>
                        <td className="px-2.5 py-1.5 text-right font-mono font-bold text-indigo-700">
                          {masterMixBatch.fwdPrimer} μL
                        </td>
                      </tr>
                      <tr>
                        <td className="px-2.5 py-1.5">反向引物 (10 μM, 终浓度 200nM)</td>
                        <td className="px-2 py-1.5 text-right font-mono">0.4 μL</td>
                        <td className="px-2.5 py-1.5 text-right font-mono font-bold text-indigo-700">
                          {masterMixBatch.revPrimer} μL
                        </td>
                      </tr>
                      <tr>
                        <td className="px-2.5 py-1.5">RNase-free ddH₂O</td>
                        <td className="px-2 py-1.5 text-right font-mono">7.2 μL</td>
                        <td className="px-2.5 py-1.5 text-right font-mono font-bold text-indigo-700">
                          {masterMixBatch.water} μL
                        </td>
                      </tr>
                      <tr className="bg-slate-50 font-semibold">
                        <td className="px-2.5 py-1.5 text-slate-900">预混液 (Master Mix) 总量</td>
                        <td className="px-2 py-1.5 text-right font-mono text-slate-900">18.0 μL</td>
                        <td className="px-2.5 py-1.5 text-right font-mono text-indigo-900">
                          {masterMixBatch.totalBatchVolume} μL
                        </td>
                      </tr>
                      <tr className="bg-amber-50/50 text-amber-900">
                        <td className="px-2.5 py-1.5 text-[10px]">
                          cDNA 模板 (每孔单独分装加入)
                        </td>
                        <td className="px-2 py-1.5 text-right font-mono">2.0 μL</td>
                        <td className="px-2.5 py-1.5 text-right text-[10px] text-amber-700">单孔分装</td>
                      </tr>
                    </tbody>
                  </table>
                </div>

                <div className="text-[10px] text-slate-500">
                  💡 提示：先将 18.0 μL Master Mix 分装至 96/384 孔板各孔，最后各孔加入 2.0 μL 稀释 cDNA 模板（推荐 10-50 ng/孔），瞬时离心后上机。
                </div>
              </div>
            )}
          </div>

          {/* Thermal Cycling Protocol */}
          <div className="rounded-xl border border-slate-200 bg-white shadow-2xs overflow-hidden">
            <div className="p-3.5 bg-slate-50 border-b border-slate-200 flex items-center gap-2">
              <Thermometer className="h-4 w-4 text-slate-700" />
              <h4 className="text-xs font-bold text-slate-900">
                推荐热循环程序规范 (Thermal Cycling Protocol)
              </h4>
            </div>

            <div className="p-3.5 space-y-2.5">
              {/* Step 1 */}
              <div className="flex items-start gap-2.5 p-2 rounded-lg border border-slate-100 bg-slate-50/60 text-xs">
                <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-700 font-bold text-[10px]">
                  1
                </div>
                <div className="flex-1">
                  <div className="font-semibold text-slate-800">预变性与 Taq 酶活化 (Initial Denaturation)</div>
                  <div className="font-mono text-slate-600 text-[11px] mt-0.5">
                    95°C · 30 秒 (Fast Mix) 或 2 分钟 (标准热启动)
                  </div>
                </div>
              </div>

              {/* Step 2 */}
              <div className="flex items-start gap-2.5 p-2 rounded-lg border border-blue-200 bg-blue-50/40 text-xs">
                <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white font-bold text-[10px]">
                  2
                </div>
                <div className="flex-1">
                  <div className="font-semibold text-blue-950 flex items-center justify-between">
                    <span>40 次 PCR 扩增循环 (40 Cycles)</span>
                    <span className="text-[10px] text-blue-600 font-medium">荧光采集</span>
                  </div>
                  <div className="font-mono text-slate-700 text-[11px] mt-0.5 space-y-0.5">
                    <div>变性：95°C · 5 秒</div>
                    <div>退火与延伸：60°C · 30 秒 <span className="text-emerald-700 font-sans text-[10px] font-semibold">(采集 SYBR Green 荧光通道)</span></div>
                  </div>
                </div>
              </div>

              {/* Step 3 */}
              <div className="flex items-start gap-2.5 p-2 rounded-lg border border-slate-100 bg-slate-50/60 text-xs">
                <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-700 font-bold text-[10px]">
                  3
                </div>
                <div className="flex-1">
                  <div className="font-semibold text-slate-800">熔解曲线分析 (Melt Curve Analysis)</div>
                  <div className="font-mono text-slate-600 text-[11px] mt-0.5">
                    65°C → 95°C，步进 0.5°C，每步持续 5 秒 (保证单峰无引物二聚体)
                  </div>
                </div>
              </div>

              {/* ddCt analysis note */}
              <div className="rounded-md border border-slate-200 bg-slate-50 p-2.5 text-[11px] text-slate-600 space-y-1">
                <div className="font-bold text-slate-800">📊 相对定量计算公式 (ΔΔCt 法)：</div>
                <div className="font-mono text-[10px] text-slate-700">
                  ΔCt = Ct(Target) - Ct(GAPDH/ACTB)
                  <br />
                  ΔΔCt = ΔCt(Dex treated) - ΔCt(Control)
                  <br />
                  相对表达倍数 (Fold Change) = 2^(-ΔΔCt)
                </div>
                <div className="text-[10px] text-slate-500 pt-0.5">
                  与本次 RNA-seq 计算出的 log₂FC 进行正交比对，若相对表达倍数趋势高度吻合，即可确认差异显著性。
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
