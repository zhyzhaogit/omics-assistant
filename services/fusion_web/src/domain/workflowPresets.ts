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
      '请用 Scanpy 分析单细胞 RNA-seq 数据。检查每个细胞的基因数、总计数和线粒体转录本占比，说明过滤依据。标准化后筛选高变基因，完成 PCA、构建邻近图并绘制 UMAP。先交付质控摘要和 UMAP 图。仅当执行环境能导入 igraph 和 leidenalg 时，才运行 Leiden 聚类并鉴定各簇的 Marker 基因。若依赖缺失或导入失败，请列出具体包名和原因，明确说明已跳过聚类和 Marker 鉴定。安装依赖或改用其他聚类算法前，必须先征得我明确同意。',
    promptEn:
      'Use Scanpy to analyze single-cell RNA-seq data. Check genes, total counts and mitochondrial fraction per cell and explain filtering decisions. Normalize, select highly variable genes, run PCA, build the neighbor graph and plot UMAP. Deliver the QC summary and UMAP plot first. Run Leiden clustering and identify cluster markers only if both igraph and leidenalg import successfully in the executor. If an import fails, name the affected package, explain why and report that clustering and marker detection were skipped. Get my explicit approval before installing packages or switching clustering algorithms.',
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
    id: 'validation-review',
    icon: Dna,
    category: 'Research Review',
    titleKey: 'templateTarget',
    descKey: 'templateTargetDesc',
    promptZh:
      '仅复核本会话已有的验证候选记录，列出来源、支持证据、未确认事项和局限。若没有可复核的记录，请明确说明并停止。',
    promptEn:
      'Review only existing validation candidate records in this session. Summarize sources, supporting evidence, uncertainties and limitations. If no records are available, report that and stop.',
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
