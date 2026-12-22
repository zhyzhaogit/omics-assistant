# Library Catalog — 执行技能库索引

本目录是 bioinformatics-engineer 的**执行层**：90 个开箱即用的领域技能（含可运行脚本、示例数据、决策点、排障表）。决策系统（P1–P8、Gate、R1/R2）是大脑，本库是双手。

## 调用规则

1. **先过 Gate 再调库**：问题定义（P1）、事实确认（P2）、可行性（P3）、Analysis Plan（P5 / Gate 2）完成后，进入 Phase 3 执行时才从本库选技能。**禁止**跳过决策层直接套脚本。
2. **脚本优先（low-freedom）**：库内技能多为"强制 `source()` 现成脚本、禁止 inline 重写"设计。优先按其 SKILL.md 的 Standard Workflow 执行；脚本失败按其内置分级（Fix → Modify → Reference → Rewrite）处理。
3. **示例数据即 POC**：多数技能内置 example data（如 pasilla、airway），用于 P6 Fail Fast 的小规模验证，再上用户数据。
4. **验证消息即 checkpoint**：技能脚本输出的 `✓` 验证消息与 QC 图，作为 P7 Trust-but-Verify 的检查点；没看到预期消息视为未通过。
5. **交付标准仍以总控为准**：库内技能自带的图（ggprism 等）通常已达发表级；若与 `references/figure-style.md` 冲突，最终交付图以 figure-style 统一。决策仍记入 decision log。
6. **环境**：R 技能需 R + Bioconductor（见各技能 Installation）；Python 技能见其 `requirements.txt` / `pyproject.toml`。环境缺失时记录并向用户说明，不静默降级。
7. **平台类（platform/）非常规分析技能**：tusoai 等是重型自主优化组件，需专用环境，调用前单独评估。

## genomics — 组学数据分析（44）

### Bulk RNA-seq
| 技能 | 用途 |
|---|---|
| `rnaseq-fastq-to-counts` | FASTQ → 可用于差异分析的 count 矩阵（上游定量） |
| `bulk-rnaseq-counts-to-de-deseq2` | count 矩阵 → DESeq2 差异表达 + QC 图（核心） |
| `bulk-rnaseq-differential-expression-multi-method` | 多方法差异表达（DESeq2/edgeR/limma 对比） |
| `deconvolution-bulk-rnaseq` | 以单细胞为参考的 bulk 细胞类型去卷积 |
| `bulk-omics-clustering` | Bulk 组学聚类分析 |
| `functional-enrichment-from-degs` | DEG → GO/KEGG/GSEA 功能富集 |
| `upstream-regulator-analysis` | 上游调控因子分析 |

### 单细胞 / 空间
| 技能 | 用途 |
|---|---|
| `scrnaseq-seurat-core-analysis` | scRNA-seq 核心流程（Seurat/R） |
| `scrnaseq-scanpy-core-analysis` | scRNA-seq 核心流程（Scanpy/Python） |
| `scrna-trajectory-inference` | 单细胞轨迹/拟时序推断 |
| `scatac-multiome-analysis` | scATAC / multiome 端到端分析 |
| `spatial-transcriptomics` | Visium 空间转录组分析 |
| `cell-cell-communication` | 细胞通讯（CellChat v2） |
| `grn-pyscenic` | 基因调控网络（pySCENIC） |
| `single-cell-census-query` | CELLxGENE Census 表达图谱查询 + pseudobulk DE |
| `cell-therapy-qc-scorecard` | 细胞治疗 scRNA-seq QC 放行记分卡 |
| `virtual-cell-perturbation` | 虚拟细胞扰动基准 |

### 网络 / 多组学 / 签名
| 技能 | 用途 |
|---|---|
| `coexpression-network` | 加权共表达网络（WGCNA） |
| `multi-omics-integration` | 多组学整合（MOFA+） |
| `rgcca-multiblock` | RGCCA 多区块整合（R/Python） |
| `consensus-disease-signature` | 共识疾病表达元签名 |
| `signature-response-enrichment` | 签名响应富集 |
| `signature-reversal-lincs` | LINCS L1000 签名逆转（药物重定位） |
| `direction-of-effect-concordance` | 效应方向一致性分析 |
| `elastic-net-biomarker-panel` | Elastic-net 标志物面板发现与验证 |

### 基因组 / 变异 / 其他组学
| 技能 | 用途 |
|---|---|
| `variant-calling-from-sequencing` | 测序数据变异检测 |
| `genetic-variant-annotation` | 遗传变异注释 |
| `cancer-cohort-genomics` | 癌症队列变异频率 |
| `clinical-variant-allelic-series` | 临床变异等位基因系列（见 genetics 亦可） |
| `proteomics-diff-exp` | 蛋白质组差异表达（limma + DEqMS） |
| `lipidomics-summary-stats` | 脂质组汇总统计 |
| `serum-proteomics-treatment-response` | 血清蛋白质组治疗响应 |
| `microbiome-analysis` | 16S 微生物组：差异丰度 + 功能预测 + 代谢物推断 |
| `immune-repertoire-airr` | TCR/BCR 免疫组库（AIRR） |
| `flow-cytometry-analysis` | 流式细胞术聚类与注释 |
| `phylogenetics-toolkit` | 系统发育分析工具集 |

### ChIP / 扰动 / 湿实验设计 / 数据获取
| 技能 | 用途 |
|---|---|
| `chip-atlas-diff-analysis` | ChIP-Atlas 差异分析 |
| `chip-atlas-peak-enrichment` | ChIP-Atlas peak 富集 |
| `chip-atlas-target-genes` | ChIP-Atlas 靶基因 |
| `pooled-crispr-screens` | 混合 CRISPR 筛选分析 |
| `sgrna-design` | sgRNA 三层设计 |
| `celegans-rnai` | 线虫 RNAi 设计与评估 |
| `pcr-primer-design` | PCR 引物设计 |
| `microplate-layout-design` | 微孔板布局设计 |
| `tissue-expression-specificity` | 组织表达特异性与在靶安全性 |
| `omics-dataset-retrieval` | 组学数据集检索（GEO 等） |

## genetics — 统计遗传（6）

| 技能 | 用途 |
|---|---|
| `gwas-to-function-twas` | GWAS → TWAS 功能定位 |
| `fine-mapping-susie` | 祖源感知 GWAS 精细定位（SuSiE）+ 注释 |
| `mendelian-randomization-twosamplemr` | 两样本孟德尔随机化（TwoSampleMR） |
| `polygenic-risk-score-prs-catalog` | 多基因风险评分（PGS Catalog） |
| `genetic-constraint-gating` | 遗传约束度门控 |
| `clinical-variant-allelic-series` | 临床变异等位基因系列 |

## drug-discovery — 药物发现 / 结构 / 细胞治疗（23）

### 小分子 / ADMET / 筛选
| 技能 | 用途 |
|---|---|
| `molecular-property-admet` | 小分子 ADMET 预测 |
| `adme-ml-modeling` | ADME 机器学习建模 |
| `binding-affinity-ml-model` | ChEMBL QSAR / 亲和力模型 / 新骨架发现 |
| `drug-bioactivity-chembl` | ChEMBL 药物活性与选择性分析 |
| `generative-molecule-design` | 生成式小分子设计 |
| `large-scale-virtual-screening` | 大规模结构虚拟筛选 |
| `ligand-binding-mode-analysis` | 配体结合模式分析 |
| `molecular-property` 相关 PK/PD | 见 `pkpd-pharmacometrics` |
| `pkpd-pharmacometrics` | 群体 PK/PD 建模与暴露-响应剂量分析 |
| `off-target-safety-pharmacology` | 脱靶与次级药理学安全 |
| `targeted-degrader-design` | PROTAC 等靶向降解剂设计 |
| `drug-repurposing-indication-expansion` | 连接签名逆转的药物重定位/适应症拓展 |

### 蛋白 / 抗体 / 靶点
| 技能 | 用途 |
|---|---|
| `protein-structure-prediction` | 蛋白结构预测（多方法，HPC） |
| `protein-human-mouse-struct-collector` | 人/鼠蛋白结构收集 |
| `binder-antibody-design` | RFdiffusion/RFantibody → ProteinMPNN 结合剂/抗体设计 |
| `antibody-developability-humanization` | 抗体人源化与可开发性/成药性风险 |
| `target-tractability-druggability` | 靶点可成药性/可追踪性评估 |
| `open-targets` | Open Targets 靶点-疾病证据 |
| `knowledge-graph-target-reasoning` | 知识图谱靶点推理 |

### 肿瘤免疫 / 细胞治疗
| 技能 | 用途 |
|---|---|
| `neoantigen-prioritization` | TESLA 指导的新抗原优先级 |
| `cell-surface-antigen-discovery` | 细胞表面抗原发现（ADC/CAR-T/双抗） |
| `cell-therapy-car-design` | CAR-T 靶点发现 + 受体设计 |
| `scrna-disease-drug-discovery` | scRNA-seq 疾病药物发现流程 |

## clinical — 临床 / 流行病 / 真实世界（7）

| 技能 | 用途 |
|---|---|
| `survival-analysis-clinical` | 临床生存与结局分析 |
| `clinical-trial-design-simulation` | 临床试验设计与模拟 |
| `clinicaltrials-landscape` | ClinicalTrials.gov 疾病景观扫描 |
| `evidence-synthesis-meta-analysis` | 证据综合与 meta 分析 |
| `real-world-evidence` | 真实世界证据（RWE）队列研究 |
| `pharmacovigilance-ae-signal-detection` | 药物警戒不良事件信号检测 |
| `disease-progression-longitudinal` | 疾病进展纵向轨迹分析 |

## literature — 文献 / 情报 / 实验设计（7）

| 技能 | 用途 |
|---|---|
| `literature-review` | 文献综述 |
| `literature-deep-review` | 文献深度综述 |
| `literature-preclinical` | 临床前文献综述 |
| `methods-landscape-review` | 方法对比与 benchmark 景观（配合 P4 调研） |
| `first-in-class-oncology-digest` | First-in-class 肿瘤靶点情报摘要 |
| `experimental-design-statistics` | 实验设计与统计规划（配合 P3/P5） |
| `heart-conference-monitor` | 心脏会议摘要监控 dashboard（边缘工具） |

## platform — 平台 / 元技能（3，需专用环境）

| 技能 | 用途 |
|---|---|
| `tusoai` / `tusoskill` | TusoAI 自主、持久、多机方法优化系统（重型平台组件，非常规分析） |
| `phylo-create-skill` | 创建新技能的元技能 |

## 使用单个技能

进入 `library/<category>/<skill>/`，读其 `SKILL.md` 的 When to Use / Inputs / Standard Workflow，按脚本执行；细节查其 `references/`，排障查其 troubleshooting。技能间通过 "Suggested Next Steps" 串联（如 DESeq2 → gene-lists → plots → enrichment）。
