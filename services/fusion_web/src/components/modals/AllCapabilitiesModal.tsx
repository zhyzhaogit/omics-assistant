import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowUpRight,
  Beaker,
  Dna,
  FileText,
  FlaskConical,
  Loader2,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import { useOmicsStore, type PromptTemplate } from '../../store/useOmicsStore';
import { useUiStore } from '../../store/uiStore';
import { useI18n } from '../../i18n';
import { useEscapeKey } from '../../lib/useEscapeKey';
import { cn } from '../../lib/utils';

export interface WorkflowPreset {
  id: string;
  icon: typeof FileText;
  category: string;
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

export const WORKFLOW_PRESETS: WorkflowPreset[] = [
  {
    id: 'deseq2',
    icon: FileText,
    category: 'Transcriptomics',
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
    category: 'Single-Cell',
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
    category: 'Clinical',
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
    category: 'Molecular Design',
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
    category: 'Cheminformatics',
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
    category: 'Quality Audit',
    titleKey: 'templateDesignAudit',
    descKey: 'templateDesignAuditDesc',
    promptZh:
      '在运行任何统计检验或差异分析之前，请先读取我实际上传的表达矩阵与样本元数据文件：1. 核对真实列名、样本编号、缺失值与分组分布；2. 检查是否存在缺失分组、单生物学重复、完全混杂或潜在批次效应；3. 如果统计前提不成立，请明确指出限制并停止推断显著性 p 值/FDR，禁止编造结果。',
    promptEn:
      'Before running any statistical test or differential analysis, inspect my actual uploaded matrix and metadata files: 1. Verify exact column names, sample IDs, missing values, and group counts; 2. Check for missing group labels, n=1 replicates, complete confounding, or batch imbalance; 3. If statistical assumptions fail, clearly report blockers instead of fabricating p-values or FDR.',
  },
];

export function AllCapabilitiesModal() {
  const { t, locale } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();

  const open = useUiStore((state) => state.allCapabilitiesOpen);
  const setOpen = useUiStore((state) => state.setAllCapabilitiesOpen);
  const setComposerPrefill = useUiStore((state) => state.setComposerPrefill);
  const pushToast = useUiStore((state) => state.pushToast);

  const activeProjectId = useOmicsStore((state) => state.activeProjectId);
  const templates = useOmicsStore((state) => state.templates);
  const isLoadingTemplates = useOmicsStore((state) => state.isLoadingTemplates);
  const loadTemplates = useOmicsStore((state) => state.loadTemplates);
  const prefillComposer = useOmicsStore((state) => state.prefillComposer);

  const [query, setQuery] = useState('');

  useEscapeKey(open, () => setOpen(false));

  useEffect(() => {
    if (open) {
      setQuery('');
      if (templates.length === 0) {
        void loadTemplates();
      }
    }
  }, [open, templates.length, loadTemplates]);

  const normalizedQuery = query.trim().toLowerCase();

  const filteredPresets = useMemo(() => {
    if (!normalizedQuery) return WORKFLOW_PRESETS;
    return WORKFLOW_PRESETS.filter((preset) => {
      const title = t(preset.titleKey).toLowerCase();
      const desc = t(preset.descKey).toLowerCase();
      const prompt = (locale === 'en' ? preset.promptEn : preset.promptZh).toLowerCase();
      return (
        title.includes(normalizedQuery) ||
        desc.includes(normalizedQuery) ||
        preset.category.toLowerCase().includes(normalizedQuery) ||
        prompt.includes(normalizedQuery)
      );
    });
  }, [normalizedQuery, t, locale]);

  const filteredTemplates = useMemo<PromptTemplate[]>(() => {
    if (!normalizedQuery) return templates;
    return templates.filter(
      (item) =>
        item.title.toLowerCase().includes(normalizedQuery) ||
        item.description.toLowerCase().includes(normalizedQuery) ||
        item.category.toLowerCase().includes(normalizedQuery) ||
        item.prompt.toLowerCase().includes(normalizedQuery),
    );
  }, [normalizedQuery, templates]);

  if (!open) return null;

  const insertPrompt = (title: string, prompt: string) => {
    setComposerPrefill(prompt);
    prefillComposer(prompt);
    setOpen(false);
    pushToast(t('skillsPrefillToast', { title }), 'success');
    if (!location.pathname.startsWith('/app/projects/')) {
      navigate(`/app/projects/${activeProjectId}`);
    }
  };

  const totalCount = filteredPresets.length + filteredTemplates.length;

  return (
    <div
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/35 p-4 backdrop-blur-[1px]"
      onClick={() => setOpen(false)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="all-capabilities-modal-title"
        onClick={(event) => event.stopPropagation()}
        className="flex max-h-[82vh] w-full max-w-[820px] flex-col overflow-hidden rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3 border-b border-border/15 px-6 py-4">
          <div className="min-w-0">
            <h2
              id="all-capabilities-modal-title"
              className="font-serif text-[22px] leading-tight text-foreground"
            >
              {t('allCapsModalTitle')}
            </h2>
            <p className="mt-1 text-[12.5px] text-muted-foreground">
              {t('allCapsModalSubtitle')}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              disabled={isLoadingTemplates}
              onClick={() => void loadTemplates()}
              aria-label={t('capabilitiesModalRefreshBtn')}
              title={t('capabilitiesModalRefreshBtn')}
              className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground disabled:opacity-50"
            >
              <RefreshCw className={cn('h-4 w-4', isLoadingTemplates && 'animate-spin')} />
            </button>
            <button
              type="button"
              aria-label={t('close')}
              onClick={() => setOpen(false)}
              className="rounded-md p-1.5 text-muted-foreground transition hover:bg-sidebar-accent hover:text-foreground"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 border-b border-border/10 px-6 py-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              autoFocus
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('allCapsModalSearchPlaceholder')}
              className="h-9 w-full rounded-full border border-border/25 bg-card pl-9 pr-3 text-[13px] text-foreground placeholder:text-muted-foreground outline-none focus:border-border"
            />
          </div>
          <span className="shrink-0 font-mono text-[11.5px] text-muted-foreground">
            {t('allCapsModalCount', { count: totalCount })}
          </span>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          {filteredPresets.length > 0 ? (
            <section>
              <div className="mb-3 font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
                {t('allCapsModalBuiltinGroup')}
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {filteredPresets.map((preset) => {
                  const Icon = preset.icon;
                  const title = t(preset.titleKey);
                  const prompt = locale === 'en' ? preset.promptEn : preset.promptZh;
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => insertPrompt(title, prompt)}
                      className="group flex flex-col justify-between rounded-xl border border-border/25 bg-card p-4 text-left transition hover:border-border hover:bg-accent/20"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-sidebar text-foreground/80 transition group-hover:bg-primary group-hover:text-primary-foreground">
                            <Icon className="h-3.5 w-3.5" />
                          </span>
                          <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                            {preset.category}
                          </span>
                        </div>
                        <div className="mt-2.5 text-[14px] font-semibold text-foreground">{title}</div>
                        <p className="mt-1 text-[12px] leading-relaxed text-muted-foreground">
                          {t(preset.descKey)}
                        </p>
                      </div>
                      <div className="mt-3 flex items-center justify-between text-[12px]">
                        <span className="inline-flex items-center gap-0.5 font-medium text-foreground">
                          {t('allCapsModalInsert')}
                          <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                        </span>
                        <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10.5px] text-muted-foreground">
                          {t('skillsBuiltinBadge')}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : null}

          <section>
            <div className="mb-3 flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-[0.08em] text-muted-foreground">
              <span>{t('allCapsModalTemplatesGroup')}</span>
              {isLoadingTemplates ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
            </div>
            {filteredTemplates.length > 0 ? (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {filteredTemplates.map((tpl) => (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => insertPrompt(tpl.title, tpl.prompt)}
                    className="group flex flex-col justify-between rounded-xl border border-border/25 bg-card p-4 text-left transition hover:border-border hover:bg-accent/20"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-sidebar text-foreground/80 transition group-hover:bg-primary group-hover:text-primary-foreground">
                          <Sparkles className="h-3.5 w-3.5" />
                        </span>
                        <span className="font-mono text-[10px] uppercase tracking-wider text-muted-foreground">
                          {tpl.category || t('skillsCategoryGeneral')}
                        </span>
                      </div>
                      <div className="mt-2.5 text-[14px] font-semibold text-foreground">{tpl.title}</div>
                      <p className="mt-1 line-clamp-2 text-[12px] leading-relaxed text-muted-foreground">
                        {tpl.description || tpl.prompt}
                      </p>
                    </div>
                    <div className="mt-3 flex items-center justify-between text-[12px]">
                      <span className="inline-flex items-center gap-0.5 font-medium text-foreground">
                        {t('allCapsModalInsert')}
                        <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
                      </span>
                      <span className="rounded-full border border-border/20 bg-sidebar px-2 py-0.5 text-[10.5px] text-muted-foreground">
                        {tpl.isBuiltin ? t('skillsBuiltinBadge') : t('skillsCustomBadge')}
                      </span>
                    </div>
                  </button>
                ))}
              </div>
            ) : !isLoadingTemplates && filteredPresets.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border/30 py-10 text-center text-[13px] text-muted-foreground">
                {t('searchModalNoResults')}
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </div>
  );
}
