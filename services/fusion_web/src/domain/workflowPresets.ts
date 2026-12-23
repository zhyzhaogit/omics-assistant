import { Activity, Beaker, Dna, FileText, FlaskConical, ShieldCheck } from 'lucide-react';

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
