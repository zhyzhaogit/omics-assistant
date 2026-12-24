"""Static metadata catalog for executable research protocols."""

from __future__ import annotations

from typing import Any

PROTOCOL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "dual_engine_consensus_deg",
        "modality": "bulk_rna_seq",
        "title_zh": "双引擎一致性转录组差异分析 (PyDESeq2 + R)",
        "title_en": "Dual-Engine Consensus DEG (PyDESeq2 + R)",
        "summary_zh": "跨 Python 与 R 双独立统计引擎并行检验，自动计算 Jaccard 重叠度、log2FC 相关性、方向冲突仲裁、火山图与 qPCR 验证引物。",
        "summary_en": "Cross-validates Bulk RNA-seq differential expression across independent Python and R statistical engines with Jaccard/Pearson arbitration, volcano plot, and qPCR primer specs.",
        "runtimes": ["python", "r"],
        "qc_gates": [
            "sample_metadata_match",
            "count_matrix_integrity",
            "biological_replication",
            "dual_engine_consensus_concordance",
        ],
        "parameters": [
            {
                "key": "condition_col",
                "label_zh": "分组条件列",
                "label_en": "Condition Column",
                "type": "string",
                "default": "condition",
            },
            {
                "key": "test_level",
                "label_zh": "实验组 (Test)",
                "label_en": "Test Group",
                "type": "string",
                "default": "treated",
            },
            {
                "key": "ref_level",
                "label_zh": "对照组 (Ref)",
                "label_en": "Reference Group",
                "type": "string",
                "default": "control",
            },
            {
                "key": "fdr_threshold",
                "label_zh": "FDR 显著性阈值",
                "label_en": "FDR Cutoff",
                "type": "number",
                "default": 0.05,
            },
            {
                "key": "log2fc_threshold",
                "label_zh": "|log2FC| 阈值",
                "label_en": "|log2FC| Cutoff",
                "type": "number",
                "default": 1.0,
            },
        ],
        "stages": [
            {
                "id": "stage_py_deseq",
                "language": "python",
                "title_zh": "样本深度质控与 Python 负二项/GLM 差异检验",
                "title_en": "Sample QC & Python NB/GLM Differential Modeling",
            },
            {
                "id": "stage_r_engine",
                "language": "r",
                "title_zh": "R 独立统计引擎差异表达交叉建模",
                "title_en": "Independent R Statistical Engine Cross-Modeling",
            },
            {
                "id": "stage_consensus",
                "language": "python",
                "title_zh": "双引擎一致性仲裁、火山图与 qPCR 引物生成",
                "title_en": "Consensus Arbitration, Volcano Plot & qPCR Primers",
            },
        ],
    },
    {
        "id": "scanpy_scrna_qc_annotation",
        "modality": "single_cell",
        "title_zh": "单细胞转录组质控、降维分群与供体伪重复核查 (Scanpy)",
        "title_en": "scRNA-seq QC, Embedding & Donor Pseudobulk Guard (Scanpy)",
        "summary_zh": "自动筛查高线粒体污染与多胞体 (Doublet)，核验生物学供体独立性，执行 HVG 降维聚类与差异标志物鉴定。",
        "summary_en": "Screens mitochondrial contamination and doublets, enforces multi-donor replication guard, and executes Scanpy HVG embedding and marker DE discovery.",
        "runtimes": ["python"],
        "qc_gates": [
            "scrna_mitochondrial_qc",
            "scrna_doublet_qc",
            "scrna_donor_pseudoreplication",
        ],
        "parameters": [
            {
                "key": "condition_col",
                "label_zh": "疾病/处理条件列",
                "label_en": "Condition Column",
                "type": "string",
                "default": "condition",
            },
            {
                "key": "donor_col",
                "label_zh": "生物学供体列",
                "label_en": "Donor Column",
                "type": "string",
                "default": "donor_id",
            },
            {
                "key": "max_mt_pct",
                "label_zh": "线粒体上限 (%)",
                "label_en": "Max Mito (%)",
                "type": "number",
                "default": 20.0,
            },
            {
                "key": "min_genes",
                "label_zh": "单细胞最少检出基因",
                "label_en": "Min Genes / Cell",
                "type": "number",
                "default": 5,
            },
        ],
        "stages": [
            {
                "id": "stage_scrna_qc",
                "language": "python",
                "title_zh": "单细胞线粒体/Doublet 过滤与供体伪重复门禁核查",
                "title_en": "Mitochondrial/Doublet Filtering & Donor Replication Check",
            },
            {
                "id": "stage_scrna_markers",
                "language": "python",
                "title_zh": "高变基因降维嵌入与供体级伪批量差异标志物发现",
                "title_en": "HVG Embedding & Donor-Pseudobulk Marker Discovery",
            },
        ],
    },
    {
        "id": "clinical_survival_cox_km",
        "modality": "clinical_survival",
        "title_zh": "临床队列 Kaplan-Meier 与多变量 Cox 等比例风险回归",
        "title_en": "Clinical Cohort Kaplan-Meier & Multivariable Cox PH Modeling",
        "summary_zh": "执行随访终点与删失平衡核查、每变量事件数 (EPV) 功效检验、KM 对数秩曲线及多变量调整风险比森林图。",
        "summary_en": "Executes survival endpoint & censoring checks, Peduzzi EPV power validation, Kaplan-Meier log-rank curves, and multivariable Cox HR forest plots.",
        "runtimes": ["python"],
        "qc_gates": [
            "survival_time_event_integrity",
            "survival_events_per_variable",
            "survival_ph_assumption",
            "survival_covariate_adjustment",
        ],
        "parameters": [
            {
                "key": "time_col",
                "label_zh": "随访时间列",
                "label_en": "Time Column",
                "type": "string",
                "default": "os_months",
            },
            {
                "key": "event_col",
                "label_zh": "终点事件列 (0/1)",
                "label_en": "Event Column (0/1)",
                "type": "string",
                "default": "os_event",
            },
            {
                "key": "arm_col",
                "label_zh": "主暴露/治疗组列",
                "label_en": "Exposure / Arm Column",
                "type": "string",
                "default": "treatment_arm",
            },
            {
                "key": "covariates",
                "label_zh": "混杂协变量 (逗号分隔)",
                "label_en": "Covariates (comma-separated)",
                "type": "string",
                "default": "age,stage_numeric",
            },
        ],
        "stages": [
            {
                "id": "stage_surv_qc",
                "language": "python",
                "title_zh": "临床随访队列完整性、删失率与 EPV 统计预检",
                "title_en": "Cohort Endpoint Integrity, Censoring & EPV Validation",
            },
            {
                "id": "stage_surv_cox",
                "language": "python",
                "title_zh": "Kaplan-Meier 生存曲线与多变量 Cox 风险比建模",
                "title_en": "Kaplan-Meier Survival & Multivariable Cox HR Modeling",
            },
        ],
    },
    {
        "id": "target_chembl_rdkit_screening",
        "modality": "unspecified",
        "title_zh": "靶点活性化合物检索与 RDKit 成药性/骨架多样性筛选",
        "title_en": "Target-to-Compound ChEMBL & RDKit Druglikeness Screening",
        "summary_zh": "结合 ChEMBL 生物活性数据与 RDKit 分子描述符，执行 Lipinski 五规则、TPSA、QED 成药性评分、Morgan 指纹相似度与二维分子结构图谱绘制。",
        "summary_en": "Combines target bioactivity retrieval with RDKit Lipinski Rule-of-5, TPSA, QED scoring, Morgan Tanimoto diversity, and 2D chemical structure rendering.",
        "runtimes": ["python"],
        "qc_gates": [
            "multiple_testing_control",
        ],
        "parameters": [
            {
                "key": "target_gene",
                "label_zh": "靶标基因符号",
                "label_en": "Target Gene Symbol",
                "type": "string",
                "default": "EGFR",
            },
            {
                "key": "max_lipinski_violations",
                "label_zh": "最大 Lipinski 违例数",
                "label_en": "Max Lipinski Violations",
                "type": "number",
                "default": 1,
            },
            {
                "key": "max_mw",
                "label_zh": "最大分子量 (Da)",
                "label_en": "Max MW (Da)",
                "type": "number",
                "default": 550.0,
            },
            {
                "key": "min_qed",
                "label_zh": "最低 QED 成药分",
                "label_en": "Min QED Score",
                "type": "number",
                "default": 0.35,
            },
        ],
        "stages": [
            {
                "id": "stage_chem_screen",
                "language": "python",
                "title_zh": "靶点活性小分子提取与 RDKit Lipinski/QED 理化成药筛选",
                "title_en": "Target Compound Retrieval & RDKit Lipinski/QED Filtering",
            },
            {
                "id": "stage_chem_depict",
                "language": "python",
                "title_zh": "Morgan 指纹 Tanimoto 多样性聚类与二维化学结构网格图谱",
                "title_en": "Morgan Tanimoto Similarity & 2D Chemical Structure Grid",
            },
        ],
    },
]
