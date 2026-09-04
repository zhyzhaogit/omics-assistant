import { useState, useEffect } from 'react';
import { Beaker, FileText, Lightbulb, X } from 'lucide-react';
import { useBiomniStore } from '../../store/useBiomniStore';

const ONBOARDING_DISMISSED_KEY = 'biomni_onboarding_dismissed';

const TASK_TEMPLATES = [
  {
    id: 'scrna-seq',
    icon: Beaker,
    title: '单细胞 RNA-seq 聚类分析',
    description: '加载数据 → QC → 标准化 → 聚类 → UMAP → marker gene',
    prompt: '请完成一个小型 PBMC 单细胞 RNA-seq 分析。要求：1. 创建待办计划 2. 数据加载/QC/标准化/聚类/UMAP 3. 生成 results/qc_summary.csv, results/cluster_markers.csv, results/umap_clusters.png, results/analysis_report.md',
  },
  {
    id: 'deseq2',
    icon: FileText,
    title: 'Bulk RNA-seq DESeq2 差异表达',
    description: '计数矩阵 → DESeq2 → 差异基因 → 火山图 → 富集分析',
    prompt: '请完成一次 DESeq2 差异表达分析。使用模拟数据，包含对照组和处理组各3个样本。生成 results/deseq2_results.csv, results/volcano_plot.png, results/analysis_report.md',
  },
  {
    id: 'custom',
    icon: Lightbulb,
    title: '自定义分析任务',
    description: '描述你的生物医学问题，Biomni 会自动规划和执行',
    prompt: '',
  },
];

export function OnboardingGuide() {
  const [dismissed, setDismissed] = useState(() => {
    try { return localStorage.getItem(ONBOARDING_DISMISSED_KEY) === 'true'; } catch { return false; }
  });
  const messages = useBiomniStore((s) => s.messages);
  const submitMessage = useBiomniStore((s) => s.submitMessage);

  useEffect(() => {
    if (messages.length > 0) setDismissed(true);
  }, [messages.length]);

  if (dismissed || messages.length > 0) return null;

  const handleDismiss = () => {
    setDismissed(true);
    try { localStorage.setItem(ONBOARDING_DISMISSED_KEY, 'true'); } catch {}
  };

  const handleTemplate = (prompt: string) => {
    if (prompt) void submitMessage(prompt);
    handleDismiss();
  };

  return (
    <div className="mx-auto max-w-2xl px-6 py-8">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">快速开始</h2>
          <p className="mt-1 text-sm text-slate-500">选择一个分析模板，或直接输入你的问题</p>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {TASK_TEMPLATES.map((template) => (
          <button
            key={template.id}
            type="button"
            onClick={() => handleTemplate(template.prompt)}
            className="group flex flex-col items-start gap-2 rounded-lg border border-slate-200 bg-white p-4 text-left transition hover:border-slate-300 hover:bg-slate-50"
          >
            <template.icon className="h-5 w-5 text-slate-500 group-hover:text-slate-700" />
            <div>
              <p className="text-[13px] font-medium text-slate-900">{template.title}</p>
              <p className="mt-0.5 text-[12px] text-slate-500">{template.description}</p>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}
