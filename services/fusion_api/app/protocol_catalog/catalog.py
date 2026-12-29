"""Static metadata catalog for executable research protocols."""

from __future__ import annotations

import math
from typing import Any

from services.fusion_api.app.protocol_catalog.scripts.scrna_qc_stage1 import validate_scrna_columns

PROTOCOL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "dual_engine_consensus_deg",
        "modality": "bulk_rna_seq",
        "title_zh": "双引擎 logCPM 差异分析 (Python + R)",
        "title_en": "Dual-Engine logCPM Differential Expression (Python + R)",
        "summary_zh": "对两组独立样本的 log2(CPM+1) 分别做 Python 双侧 Welch t 检验和 R 双侧等方差 t 检验，各自对全部基因做 BH 校正，报告显著基因重叠和火山图。",
        "summary_en": "Compare independent groups on log2(CPM+1) with two-sided tests (Python Welch t-test and R pooled t-test). Apply BH to all genes per engine and report overlap and a volcano plot.",
        "runtimes": ["python", "r"],
        "qc_gates": [
            "sample_metadata_match",
            "count_matrix_integrity",
            "biological_replication",
            "dual_engine_result_integrity",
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
                "id": "stage_py_logcpm",
                "language": "python",
                "title_zh": "样本质控与 Python logCPM 双侧 Welch t 检验",
                "title_en": "Sample QC & Python Two-Sided Welch t-Test on logCPM",
            },
            {
                "id": "stage_r_engine",
                "language": "r",
                "title_zh": "R 等方差双样本 t 检验",
                "title_en": "R Pooled Two-Sample t-Test on logCPM",
            },
            {
                "id": "stage_consensus",
                "language": "python",
                "title_zh": "显著基因重叠、方向检查与火山图",
                "title_en": "Significant Gene Overlap, Direction Check & Volcano Plot",
            },
        ],
    },
    {
        "id": "scanpy_scrna_qc_annotation",
        "modality": "single_cell",
        "title_zh": "单细胞质控、PCA 与供体级伪批量比较",
        "title_en": "Single-Cell QC, PCA & Donor Pseudobulk Comparison",
        "summary_zh": "按检出基因数、线粒体比例及已有双细胞标记过滤，对两组独立供体的伪批量 log2(CPM+1) 做双侧 Welch t 检验和 BH 校正。",
        "summary_en": "Filter by detected genes, mitochondrial fraction and supplied doublet flags. Compare two independent donor groups on pseudobulk log2(CPM+1) using a two-sided Welch t-test with BH correction.",
        "runtimes": ["python"],
        "qc_gates": [
            "scrna_mitochondrial_qc",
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
                "title_zh": "细胞过滤与供体重复核查",
                "title_en": "Cell Filtering & Donor Replication Check",
            },
            {
                "id": "stage_scrna_markers",
                "language": "python",
                "title_zh": "PCA 与供体级 logCPM Welch t 检验",
                "title_en": "PCA & Donor Pseudobulk logCPM Welch t-test",
            },
        ],
    },
    {
        "id": "clinical_survival_cox_km",
        "modality": "clinical_survival",
        "title_zh": "临床队列 Kaplan-Meier 曲线与惩罚 Cox 回归",
        "title_en": "Kaplan-Meier Curves & Penalized Cox Regression",
        "summary_zh": "按组汇总随访与删失情况，绘制 Kaplan-Meier 曲线和惩罚 Cox 模型风险比森林图。",
        "summary_en": "Summarize follow-up and censoring by arm, plot Kaplan-Meier curves and estimate hazard ratios with lifelines penalized Cox regression (penalizer 0.05).",
        "runtimes": ["python"],
        "qc_gates": [
            "survival_time_event_integrity",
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
                "title_zh": "临床终点检查与分组删失率",
                "title_en": "Endpoint Checks & Censoring by Arm",
            },
            {
                "id": "stage_surv_cox",
                "language": "python",
                "title_zh": "Kaplan-Meier 曲线与惩罚 Cox 回归",
                "title_en": "Kaplan-Meier Curves & Penalized Cox Regression",
            },
        ],
    },
    {
        "id": "target_chembl_rdkit_screening",
        "modality": "unspecified",
        "title_zh": "本地化合物表 RDKit 筛选",
        "title_en": "Local Compound Table Screening with RDKit",
        "summary_zh": "按表内靶标标签筛选，计算 Lipinski、分子量、TPSA 与 QED，按需生成相似度排名及二维结构图。",
        "summary_en": "Filter local rows by target label, Lipinski violations, MW, TPSA and QED. Rank passing compounds by similarity to the first hit when possible.",
        "runtimes": ["python"],
        "qc_gates": [
            "valid_smiles",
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
                "title_zh": "按靶标标签与 RDKit 描述符过滤",
                "title_en": "Local Target Label & RDKit Descriptor Filtering",
            },
            {
                "id": "stage_chem_depict",
                "language": "python",
                "title_zh": "候选分子 Morgan 相似度排名与首个命中结构图",
                "title_en": "Morgan Tanimoto Ranking & First Hit Depiction",
            },
        ],
    },
]


def validate_parameters(spec: dict[str, Any], supplied: dict[str, Any]) -> dict[str, Any]:
    fields = {field["key"]: field for field in spec["parameters"]}
    if unknown := supplied.keys() - fields.keys():
        raise ValueError(f"Unknown protocol parameters: {', '.join(sorted(unknown))}")
    params = {}
    for key, field in fields.items():
        value = supplied.get(key, field["default"])
        if field["type"] == "string":
            if not isinstance(value, str) or (key != "covariates" and not value.strip()):
                raise ValueError(f"Invalid string parameter: {key}")
            params[key] = value.strip()
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError(f"Invalid numeric parameter: {key}")
        try:
            number = float(value)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid numeric parameter: {key}") from exc
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"{key} must be finite and nonnegative")
        if key in {"fdr_threshold", "max_mw", "min_genes"} and number == 0:
            raise ValueError(f"{key} must be positive")
        limit = {"fdr_threshold": 1, "max_mt_pct": 100, "min_qed": 1, "max_lipinski_violations": 4}.get(key)
        if limit is not None and number > limit:
            raise ValueError(f"{key} must be at most {limit}")
        if key in {"min_genes", "max_lipinski_violations"}:
            if not number.is_integer():
                raise ValueError(f"{key} must be an integer")
            params[key] = int(number)
        else:
            params[key] = number

    if "test_level" in params and params["test_level"] == params["ref_level"]:
        raise ValueError("Test and reference levels must differ")
    if "donor_col" in params:
        validate_scrna_columns(params)
    if "covariates" in params:
        columns = [params["time_col"], params["event_col"], params["arm_col"]]
        if params["covariates"]:
            columns.extend(c.strip() for c in params["covariates"].split(","))
        if "" in columns or len(set(columns)) != len(columns):
            raise ValueError("Clinical columns must be distinct and nonempty")
    return params
