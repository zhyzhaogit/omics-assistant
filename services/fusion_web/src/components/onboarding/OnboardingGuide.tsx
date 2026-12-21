import { useState } from 'react';
import {
  Activity,
  ArrowUpRight,
  Beaker,
  Database,
  Dna,
  FileText,
  FlaskConical,
  Loader2,
  Play,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { useOmicsStore } from '../../store/useOmicsStore';
import { useI18n } from '../../i18n';

interface TemplateItem {
  id: string;
  icon: typeof FileText;
  titleKey:
    | 'templateDeseq2'
    | 'templateScRna'
    | 'templateSurvival'
    | 'templateTarget'
    | 'templateChemScreen'
    | 'templateDesignAudit';
  descKey:
    | 'templateDeseq2Desc'
    | 'templateScRnaDesc'
    | 'templateSurvivalDesc'
    | 'templateTargetDesc'
    | 'templateChemScreenDesc'
    | 'templateDesignAuditDesc';
  promptZh: string;
  promptEn: string;
}

const TEMPLATES: TemplateItem[] = [
  {
    id: 'deseq2',
    icon: FileText,
    titleKey: 'templateDeseq2',
    descKey: 'templateDeseq2Desc',
    promptZh:
      '请使用 Python 的 PyDESeq2 完成一次 Bulk RNA-seq 的 DESeq2 差异表达分析。使用包含 50 个基因、对照组与处理组各 3 个样本的模拟表达矩阵。要求：1. 数据质控与标准化；2. 运行负二项模型检测显著差异表达基因 (DEGs)；3. 导出 de_results.csv 并绘制火山图 volcano_plot.png；4. 在科研报告中嵌入核心显著差异基因的 Markdown 统计表格，并明确引用生成的文件以便预览。',
    promptEn:
      'Please run a Bulk RNA-seq differential expression analysis using Python PyDESeq2 with 50 mock genes across 3 control and 3 treated samples. Steps: 1. QC & normalization; 2. Run negative binomial model to detect DEGs; 3. Export de_results.csv and volcano_plot.png; 4. Embed a summary table of significant DEGs in the scientific report and cite output files.',
  },
  {
    id: 'scrna-seq',
    icon: Beaker,
    titleKey: 'templateScRna',
    descKey: 'templateScRnaDesc',
    promptZh:
      '请对单细胞 RNA-seq 样本进行端到端分析。步骤要求：1. 过滤低质量细胞与高线粒体基因；2. 标准化与高变基因筛选；3. PCA 降维、邻近图构建与 Leiden 聚类；4. 绘制 UMAP 分布图并鉴定高特异性 Marker 基因。',
    promptEn:
      'Please run an end-to-end single-cell RNA-seq workflow: 1. Filter low-quality cells and high-mitochondrial genes; 2. Normalize and select highly variable genes; 3. PCA, neighborhood graph, and Leiden clustering; 4. Plot UMAP and identify top marker genes.',
  },
  {
    id: 'survival',
    icon: Activity,
    titleKey: 'templateSurvival',
    descKey: 'templateSurvivalDesc',
    promptZh:
      '请对临床队列数据进行生存分析。要求：1. 提取总生存期 (OS) 与生存结局事件；2. 拟合不同风险分层的 Kaplan-Meier 生存曲线并进行双组 Log-rank 检验；3. 计算 Cox 比例风险比 (Hazard Ratio, HR) 并输出统计图表。',
    promptEn:
      'Please perform a clinical survival analysis on cohort data: 1. Extract overall survival (OS) and event endpoints; 2. Fit Kaplan-Meier curves across risk groups with Log-rank test; 3. Compute Cox proportional hazard ratio (HR) and output survival plots.',
  },
  {
    id: 'target-design',
    icon: Dna,
    titleKey: 'templateTarget',
    descKey: 'templateTargetDesc',
    promptZh:
      '请针对目标基因序列进行 CRISPR-Cas9 敲除靶点与 PCR 验证引物设计。评估不同候选 sgRNA 的 GC 含量、解链温度 (Tm)、同聚物风险以及脱靶位点评分，并给出推荐的靶点及配对引物组合。',
    promptEn:
      'Please design CRISPR-Cas9 knockout sgRNAs and PCR validation primers for the target gene sequence. Evaluate GC content, melting temperature (Tm), homopolymers, and off-target risk scores, recommending optimal sgRNA and primer pairs.',
  },
  {
    id: 'rdkit-chem-screen',
    icon: FlaskConical,
    titleKey: 'templateChemScreen',
    descKey: 'templateChemScreenDesc',
    promptZh:
      '请围绕给定靶点（如 EGFR）结合 ChEMBL 活性化合物检索与 RDKit 化学信息学工具完成候选小分子成药性筛选：1. 读取或检索靶点已知活性小分子 SMILES 与 IC50/Ki 数据；2. 使用 RDKit 计算 MW、LogP、HBD、HBA、TPSA、QED 与 Lipinski 五原则违规数；3. 导出 screened_candidates.csv 并绘制 2D 分子结构网格图 top_candidates.png；4. 汇总候选排序与构效建议。',
    promptEn:
      'Use ChEMBL target bioactivity lookup and RDKit cheminformatics tools to screen druglike candidates for a target (e.g., EGFR): 1. Retrieve active SMILES and IC50/Ki values; 2. Compute MW, LogP, HBD, HBA, TPSA, QED, and Lipinski Rule-of-5 violations via RDKit; 3. Export screened_candidates.csv and render 2D molecule grid top_candidates.png; 4. Summarize top hits and SAR insights.',
  },
  {
    id: 'design-audit',
    icon: ShieldCheck,
    titleKey: 'templateDesignAudit',
    descKey: 'templateDesignAuditDesc',
    promptZh:
      '在运行任何统计检验或差异分析之前，请先读取我实际上传的表达矩阵与样本元数据文件：1. 核对真实列名、样本编号、缺失值与分组分布；2. 检查是否存在缺失分组、单生物学重复、完全混杂或潜在批次效应；3. 如果统计前提不成立，请明确指出限制并停止推断显著性 p 值/FDR，禁止编造结果。',
    promptEn:
      'Before running any statistical test or differential analysis, inspect my actual uploaded matrix and metadata files: 1. Verify exact column names, sample IDs, missing values, and group counts; 2. Check for missing group labels, n=1 replicates, complete confounding, or batch imbalance; 3. If statistical assumptions fail, clearly report blockers instead of fabricating p-values or FDR.',
  },
];

export function OnboardingGuide() {
  const [dismissed, setDismissed] = useState(false);
  const { t, locale } = useI18n();
  const hasMessages = useOmicsStore((s) => s.messages.length > 0);
  const setComposerDraft = useOmicsStore((s) => s.setComposerDraft);
  const prefillComposer = useOmicsStore((s) => s.prefillComposer);
  const dismissOnboarding = useOmicsStore((s) => s.dismissOnboarding);
  const loadExampleAndRun = useOmicsStore((s) => s.loadExampleAndRun);
  const isLoadingExample = useOmicsStore((s) => s.isLoadingExample);
  const isStreaming = useOmicsStore((s) => s.isStreaming);

  if (dismissed || hasMessages) return null;

  const handleSelectTemplate = (template: TemplateItem) => {
    dismissOnboarding();
    const prompt = locale === 'en' ? template.promptEn : template.promptZh;
    setComposerDraft(prompt);
    prefillComposer(prompt);
    const textarea = document.querySelector<HTMLTextAreaElement>(
      'textarea[aria-label="' + t('inputAria') + '"]',
    );
    if (textarea) {
      textarea.focus();
    }
  };

  const handleLoadExample = () => {
    if (isLoadingExample || isStreaming) return;
    void loadExampleAndRun('rna_seq_mini');
  };

  const handleDismiss = () => {
    setDismissed(true);
    dismissOnboarding();
  };

  return (
    <div
      data-testid="onboarding-guide"
      className="mx-auto my-auto max-w-2xl px-4 py-8"
    >
      <div className="mb-5 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white shadow-xs">
            <Sparkles className="h-4 w-4 text-emerald-400" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              {t('quickStart')}
            </h2>
            <p className="text-xs text-slate-500">{t('quickStartDesc')}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          aria-label={t('closePreviewAria')}
          className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition cursor-pointer"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Primary Featured One-Click Example Dataset Card */}
      <button
        type="button"
        data-testid="onboarding-rna-seq-mini-card"
        disabled={isLoadingExample || isStreaming}
        onClick={handleLoadExample}
        className="group mb-4 flex w-full flex-col gap-3 rounded-xl border border-emerald-600/35 bg-gradient-to-br from-emerald-50/70 via-white to-[#FAF9F6] p-4 text-left shadow-xs transition hover:border-emerald-700/60 hover:shadow-md disabled:cursor-wait disabled:opacity-75 cursor-pointer sm:flex-row sm:items-center sm:justify-between"
      >
        <div className="min-w-0 flex-1">
          <div className="mb-1.5 inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-white/90 px-2.5 py-0.5 text-[11px] font-medium text-emerald-800">
            <Database className="h-3 w-3 text-emerald-700" aria-hidden="true" />
            <span className="font-mono">{t('exampleCardBadge')}</span>
          </div>
          <h3 className="text-[14px] font-semibold text-slate-900">
            {t('exampleCardTitle')}
          </h3>
          <p className="mt-1 text-[12px] leading-relaxed text-slate-600">
            {t('exampleCardDesc')}
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-emerald-700 px-3.5 py-2 text-[12px] font-medium text-white shadow-2xs transition group-hover:bg-emerald-800">
          {isLoadingExample ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
          )}
          <span>{isLoadingExample ? t('exampleCardLoading') : t('exampleCardCta')}</span>
        </span>
      </button>

      <div className="grid gap-3 sm:grid-cols-2">
        {TEMPLATES.map((template) => {
          const Icon = template.icon;
          return (
            <button
              key={template.id}
              type="button"
              onClick={() => handleSelectTemplate(template)}
              className="group relative flex flex-col justify-between rounded-xl border border-[#E6E4DD] bg-white p-4 text-left shadow-2xs transition hover:border-emerald-600/45 hover:bg-white hover:shadow-md"
            >
              <div>
                <div className="mb-2.5 flex items-center justify-between">
                  <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#F4F3EE] text-slate-700 transition group-hover:bg-emerald-700 group-hover:text-white">
                    <Icon className="h-3.5 w-3.5" />
                  </div>
                  <span className="flex items-center gap-0.5 text-[11px] font-medium text-slate-400 group-hover:text-emerald-700 transition">
                    <span>{t('useTemplate')}</span>
                    <ArrowUpRight className="h-3 w-3" />
                  </span>
                </div>
                <h3 className="text-[13.5px] font-semibold text-slate-900">
                  {t(template.titleKey)}
                </h3>
                <p className="mt-1 text-[12px] leading-relaxed text-slate-500">
                  {t(template.descKey)}
                </p>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
