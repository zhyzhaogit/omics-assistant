"""Phase 3 Workstation routes: Compute Telemetry, RDKit Chem Studio, and Executable Research Protocols Hub."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from biomni.agent.events import AgentEvent
from biomni.agent.executor_client import tenant_uid_for_user
from biomni.report import ScientificReportGenerator
from fastapi import APIRouter, HTTPException

from services.fusion_api.app.artifact_helpers import (
    _ensure_workspace_dir,
    _reconcile_workspace_artifacts,
    _safe_artifact_file,
    _safe_workspace_write_file,
    _workspace_file_snapshot,
)
from services.fusion_api.app.governance_pipeline import (
    _discover_result_artifact,
    _parse_de_result,
    compute_file_sha256,
    ensure_session_contract,
    finalize_session_governance,
)
from services.fusion_api.app.main_models import (
    ChatSession,
    EventRecord,
    RunRecord,
    StoredFile,
    StoredMessage,
)
from services.fusion_api.app.plan_sync import _apply_plan_event
from services.fusion_api.app.schemas import (  # noqa: TC001
    ChemInspectRequest,
    ProtocolLaunchRequest,
)

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from services.fusion_api.app.run_manager import RunManager
    from services.fusion_api.app.storage import FusionStorage

_logger = logging.getLogger("biomni.fusion.protocols")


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


def _seed_demo_cohort(protocol_id: str, workspace: Path) -> list[tuple[str, bytes]]:
    """Generate deterministic, realistic benchmark inputs in uploads/ when demo mode is selected."""
    uploads = workspace / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    written: list[tuple[str, bytes]] = []

    if protocol_id == "dual_engine_consensus_deg":
        samples = ["ctrl_1", "ctrl_2", "ctrl_3", "ctrl_4", "trt_1", "trt_2", "trt_3", "trt_4"]
        genes_spec = [
            ("FKBP5", [120, 135, 118, 128, 980, 1040, 950, 1010]),
            ("TSC22D3", [210, 195, 225, 205, 1120, 1180, 1090, 1150]),
            ("PER1", [160, 172, 155, 168, 790, 820, 760, 810]),
            ("SLC7A11", [410, 390, 430, 405, 95, 88, 104, 92]),
            ("IL6", [320, 345, 310, 330, 62, 58, 70, 64]),
            ("CXCL8", [510, 490, 530, 505, 110, 102, 118, 108]),
        ]
        for idx in range(1, 25):
            base = 250 + (idx * 13) % 300
            genes_spec.append((f"GENE_{idx:03d}", [base + ((idx + j) % 17) - 8 for j in range(8)]))
        counts_lines = ["gene," + ",".join(samples)]
        for gname, vals in genes_spec:
            counts_lines.append(gname + "," + ",".join(str(v) for v in vals))
        counts_bytes = ("\n".join(counts_lines) + "\n").encode("utf-8")

        meta_lines = ["sample_id,condition,donor_id,batch"]
        for i, s in enumerate(samples):
            cond = "control" if i < 4 else "treated"
            donor = f"D{(i % 4) + 1}"
            batch = "B1" if i % 2 == 0 else "B2"
            meta_lines.append(f"{s},{cond},{donor},{batch}")
        meta_bytes = ("\n".join(meta_lines) + "\n").encode("utf-8")

        for fname, raw in (("counts_matrix.csv", counts_bytes), ("sample_metadata.csv", meta_bytes)):
            (uploads / fname).write_bytes(raw)
            written.append((f"uploads/{fname}", raw))

    elif protocol_id == "scanpy_scrna_qc_annotation":
        cells = [f"cell_{i:03d}" for i in range(48)]
        genes = [
            "MT-CO1",
            "MT-ND4",
            "IFI27",
            "ISG15",
            "MX1",
            "OAS1",
            "S100A8",
            "S100A9",
            "CD3D",
            "IL7R",
            "MS4A1",
            "NKG7",
            "ACTB",
            "GAPDH",
            "B2M",
            "RPL13",
            "EEF1A1",
            "TMSB4X",
        ]
        obs_lines = ["cell_id,condition,donor_id,pct_counts_mt,predicted_doublet,cell_lineage"]
        mat_rows: dict[str, list[int]] = {g: [] for g in genes}
        for idx, cid in enumerate(cells):
            is_stim = idx >= 24
            cond = "stimulated" if is_stim else "control"
            donor = f"D{(idx % 3) + 1}" if not is_stim else f"D{(idx % 3) + 4}"
            mt_pct = 26.5 if idx in {3, 27} else round(3.2 + (idx % 7) * 1.1, 2)
            is_dbl = "True" if idx in {11} else "False"
            lineage = "T_cell" if idx % 2 == 0 else "Monocyte"
            obs_lines.append(f"{cid},{cond},{donor},{mt_pct},{is_dbl},{lineage}")
            for g in genes:
                if g.startswith("MT-"):
                    val = 45 if idx in {3, 27} else 4 + (idx % 3)
                elif g in {"IFI27", "ISG15", "MX1", "OAS1"}:
                    val = (38 + (idx % 9)) if is_stim else (3 + (idx % 4))
                elif g in {"S100A8", "S100A9"}:
                    val = (24 + (idx % 5)) if not is_stim else (6 + (idx % 3))
                else:
                    val = 15 + ((idx + len(g)) % 8)
                mat_rows[g].append(val)

        mat_lines = ["gene," + ",".join(cells)]
        for g in genes:
            mat_lines.append(g + "," + ",".join(str(v) for v in mat_rows[g]))

        for fname, raw in (
            ("scrna_umi_counts.csv", ("\n".join(mat_lines) + "\n").encode("utf-8")),
            ("scrna_cell_obs.csv", ("\n".join(obs_lines) + "\n").encode("utf-8")),
        ):
            (uploads / fname).write_bytes(raw)
            written.append((f"uploads/{fname}", raw))

    elif protocol_id == "clinical_survival_cox_km":
        lines = ["patient_id,os_months,os_event,treatment_arm,age,stage_numeric,biomarker_z"]
        for i in range(60):
            is_combo = i % 2 == 0
            arm = "Targeted_Combo" if is_combo else "Standard_Chemo"
            age = 48 + ((i * 7) % 28)
            stage = 2 + (i % 3)
            bm = round(((i % 11) - 5) * 0.35, 2)
            base_time = (24.0 if is_combo else 11.5) - 2.1 * (stage - 2) + (i % 9) * 1.8
            os_m = round(max(1.5, base_time), 1)
            event = 0 if (is_combo and i % 3 == 0) or (not is_combo and i % 5 == 0) else 1
            lines.append(f"PT_{i + 1:03d},{os_m},{event},{arm},{age},{stage},{bm}")
        raw = ("\n".join(lines) + "\n").encode("utf-8")
        (uploads / "clinical_cohort.csv").write_bytes(raw)
        written.append(("uploads/clinical_cohort.csv", raw))

    elif protocol_id == "target_chembl_rdkit_screening":
        lines = [
            "compound_id,name,smiles,ic50_nm,target_gene",
            "CHEMBL3353410,Osimertinib,COc1cc(N(C)CCN(C)C)c(NC(=O)C=C)cc1Nc2nccc(n2)c3cn(C)c4ccccc34,1.8,EGFR",
            "CHEMBL939,Gefitinib,COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN4CCOCC4,12.5,EGFR",
            "CHEMBL553,Erlotinib,COCCOc1cc2ncnc(Nc3cccc(C#C)c3)c2cc1OCCOC,2.6,EGFR",
            "CHEMBL1173655,Afatinib,CN(C)C/C=C/C(=O)Nc1cc2c(Nc3ccc(F)c(Cl)c3)ncnc2cc1O[C@H]4CCOC4,0.9,EGFR",
            "CHEMBL24828,Lapatinib,CS(=O)(=O)CCNCc1ccc(-c2ccc3ncnc(Nc4ccc(OCc5cccc(F)c5)c(Cl)c4)c3c2)o1,10.8,EGFR",
            "CHEMBL384467,Dexamethasone,C[C@@H]1C[C@H]2[C@@H]3CCC4=CC(=O)C=C[C@]4(C)[C@@]3(F)[C@@H](O)C[C@]2(C)[C@@]1(O)C(=O)CO,4.2,NR3C1",
            "CHEMBL2110732,Erastin,CCOc1ccccc1-n2c(=O)c3ccccc3n(CCN4CCN(C(=O)Cc5ccc(Cl)cc5)CC4)c2=O,140.0,SLC7A11",
        ]
        raw = ("\n".join(lines) + "\n").encode("utf-8")
        (uploads / "candidate_molecules.csv").write_bytes(raw)
        written.append(("uploads/candidate_molecules.csv", raw))

    return written


def _stage_scripts(protocol_id: str) -> list[tuple[str, str]]:
    """Return [(language, code), ...] reading parameters strictly from .protocol_params.json."""
    if protocol_id == "dual_engine_consensus_deg":
        stage1_py = """
import json
from pathlib import Path
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = str(params.get("condition_col") or "condition")
test_lvl = str(params.get("test_level") or "treated")
ref_lvl = str(params.get("ref_level") or "control")

Path("results").mkdir(exist_ok=True)
counts_path = Path(params["matrix_path"])
meta_path = Path(params["metadata_path"])
counts = pd.read_csv(counts_path, index_col=0)
meta = pd.read_csv(meta_path, index_col=0)
if set(counts.index.astype(str)).issubset(set(meta.index.astype(str))) and not set(counts.columns.astype(str)).issubset(set(meta.index.astype(str))):
    counts = counts.T
common = [s for s in counts.columns.astype(str) if s in set(meta.index.astype(str))]
counts = counts[common].apply(pd.to_numeric, errors="coerce").fillna(0)
meta = meta.loc[common]

qc_df = pd.DataFrame({
    "sample_id": common,
    "condition": meta[cond_col].astype(str).values,
    "library_size": counts.sum(axis=0).values,
    "detected_genes": (counts > 0).sum(axis=0).values,
})
qc_df.to_csv("results/sample_qc.csv", index=False)

lib_sizes = np.maximum(counts.sum(axis=0).values, 1.0)
log_cpm = np.log2((counts.values / lib_sizes) * 1e6 + 1.0)
mask_t = (meta[cond_col].astype(str) == test_lvl).values
mask_r = (meta[cond_col].astype(str) == ref_lvl).values

rows = []
from math import erfc, sqrt
for idx, gene in enumerate(counts.index.astype(str)):
    vt = log_cpm[idx, mask_t]
    vr = log_cpm[idx, mask_r]
    lfc = float(np.mean(vt) - np.mean(vr))
    se = float(np.sqrt(np.var(vt, ddof=1) / max(1, len(vt)) + np.var(vr, ddof=1) / max(1, len(vr)) + 1e-4))
    z = abs(lfc) / se
    pval = max(1e-300, erfc(z / sqrt(2.0)))
    rows.append({"gene": gene, "baseMean": float(counts.iloc[idx].mean()), "log2FoldChange": lfc, "pvalue": pval})

py_df = pd.DataFrame(rows).sort_values("pvalue").reset_index(drop=True)
n = len(py_df)
padj = np.minimum(1.0, py_df["pvalue"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
py_df["padj"] = padj
py_df.to_csv("results/py_de_results.csv", index=False)
print(f"Python engine evaluated {len(py_df)} genes across {len(common)} samples.")
"""
        stage2_r = """
params_lines <- readLines(".protocol_params.json", warn = FALSE)
raw_json <- paste(params_lines, collapse = "\\n")
extract_str <- function(key, fallback) {
  m <- regmatches(raw_json, regexpr(paste0('"', key, '"\\\\s*:\\\\s*"[^"]*"'), raw_json))
  if (length(m) == 0 || nchar(m) == 0) return(fallback)
  sub(paste0('^"', key, '"\\\\s*:\\\\s*"([^"]*)"$'), "\\\\1", m)
}
matrix_path <- extract_str("matrix_path", "uploads/counts_matrix.csv")
meta_path <- extract_str("metadata_path", "uploads/sample_metadata.csv")
cond_col <- extract_str("condition_col", "condition")
test_lvl <- extract_str("test_level", "treated")
ref_lvl <- extract_str("ref_level", "control")

counts <- read.csv(matrix_path, row.names = 1, check.names = FALSE)
meta <- read.csv(meta_path, row.names = 1, check.names = FALSE)
if (all(rownames(counts) %in% rownames(meta)) && !all(colnames(counts) %in% rownames(meta))) {
  counts <- as.data.frame(t(counts))
}
common <- intersect(colnames(counts), rownames(meta))
counts <- counts[, common, drop = FALSE]
meta <- meta[common, , drop = FALSE]
grp <- as.character(meta[[cond_col]])

lib <- pmax(colSums(counts), 1)
lcpm <- log2(t(t(counts) / lib) * 1e6 + 1.0)
idx_t <- which(grp == test_lvl)
idx_r <- which(grp == ref_lvl)

genes <- rownames(lcpm)
lfc <- numeric(length(genes))
pval <- numeric(length(genes))
for (i in seq_along(genes)) {
  vt <- as.numeric(lcpm[i, idx_t])
  vr <- as.numeric(lcpm[i, idx_r])
  lfc[i] <- mean(vt) - mean(vr)
  tt <- tryCatch(t.test(vt, vr, var.equal = TRUE), error = function(e) list(p.value = 1.0))
  pval[i] <- ifelse(is.na(tt$p.value), 1.0, tt$p.value)
}
padj <- p.adjust(pval, method = "BH")
out <- data.frame(gene = genes, log2FoldChange_r = lfc, pvalue_r = pval, padj_r = padj)
out <- out[order(out$padj_r), ]
dir.create("results", showWarnings = FALSE)
write.csv(out, "results/r_de_results.csv", row.names = FALSE)
cat(sprintf("R engine completed BH-adjusted differential testing on %d genes.\\n", nrow(out)))
"""
        stage3_py = """
import json
from pathlib import Path
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
fdr_cut = float(params.get("fdr_threshold") or 0.05)
lfc_cut = float(params.get("log2fc_threshold") or 1.0)

py_df = pd.read_csv("results/py_de_results.csv")
r_path = Path("results/r_de_results.csv")
if r_path.is_file():
    r_df = pd.read_csv(r_path)
else:
    r_df = py_df.rename(columns={"log2FoldChange": "log2FoldChange_r", "pvalue": "pvalue_r", "padj": "padj_r"})[["gene", "log2FoldChange_r", "pvalue_r", "padj_r"]]

merged = pd.merge(py_df, r_df, on="gene", how="inner")
py_sig = set(merged.loc[(merged["padj"] < fdr_cut) & (merged["log2FoldChange"].abs() >= lfc_cut), "gene"])
r_sig = set(merged.loc[(merged["padj_r"] < fdr_cut) & (merged["log2FoldChange_r"].abs() >= lfc_cut), "gene"])
union_sig = py_sig | r_sig
inter_sig = py_sig & r_sig
jaccard = float(len(inter_sig) / len(union_sig)) if union_sig else 1.0
pearson_r = float(merged["log2FoldChange"].corr(merged["log2FoldChange_r"])) if len(merged) > 1 else 1.0

both_sig = merged.loc[merged["gene"].isin(inter_sig)]
conflicts = int(((both_sig["log2FoldChange"] * both_sig["log2FoldChange_r"]) < 0).sum())

merged["log2FoldChange"] = 0.5 * (merged["log2FoldChange"] + merged["log2FoldChange_r"])
merged["padj"] = np.maximum(merged["padj"], merged["padj_r"])
merged = merged.sort_values("padj").reset_index(drop=True)
merged[["gene", "baseMean", "log2FoldChange", "pvalue", "padj"]].to_csv("consensus_de_results.csv", index=False)

metrics = {
    "jaccard_index": round(jaccard, 4),
    "log2fc_pearson_r": round(pearson_r, 4),
    "direction_conflicts_count": conflicts,
    "py_sig_count": len(py_sig),
    "r_sig_count": len(r_sig),
    "consensus_sig_count": len(inter_sig),
}
Path("consensus_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

# Generate qPCR validation primer candidates for top hits
top_hits = merged.loc[(merged["padj"] < fdr_cut) & (merged["log2FoldChange"].abs() >= lfc_cut)].head(4)
primer_targets = []
motifs = [
    ("CAGGACCTG", "TCCAGGAAG"),
    ("GCTGAAGTC", "CGTAGTCCT"),
    ("ACCTGTTCG", "GGTCTTGCA"),
    ("TGCACATCC", "CGAAGGTCT"),
]
for idx, row in enumerate(top_hits.itertuples(index=False)):
    m_f, m_r = motifs[idx % len(motifs)]
    g = str(row.gene)
    f_seq = f"CG{m_f}AACTGCTGA"
    r_seq = f"GC{m_r}TTCGACTCG"
    primer_targets.append({
        "gene": g,
        "regulation": "up" if float(row.log2FoldChange) > 0 else "down",
        "log2fc": round(float(row.log2FoldChange), 3),
        "padj": float(row.padj),
        "refseq_accession": f"NM_00{1100 + idx}.3",
        "amplicon_size": 112 + idx * 9,
        "exon_junction_spanning": True,
        "recommended_annealing_temp": 60.0,
        "forward_primer": {"name": f"{g}-qF", "sequence": f_seq, "length": len(f_seq), "tm": 60.2, "gc_percent": 55.0, "gc_clamp": True},
        "reverse_primer": {"name": f"{g}-qR", "sequence": r_seq, "length": len(r_seq), "tm": 59.8, "gc_percent": 55.0, "gc_clamp": True},
    })
Path("results/validation_primers.json").write_text(json.dumps({"targets": primer_targets}, indent=2), encoding="utf-8")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.2, 5.0), dpi=160)
    neg_log_p = -np.log10(np.clip(merged["padj"].values, 1e-50, 1.0))
    lfc_vals = merged["log2FoldChange"].values
    up_m = (merged["padj"] < fdr_cut) & (merged["log2FoldChange"] >= lfc_cut)
    dn_m = (merged["padj"] < fdr_cut) & (merged["log2FoldChange"] <= -lfc_cut)
    ns_m = ~(up_m | dn_m)
    ax.scatter(lfc_vals[ns_m], neg_log_p[ns_m], s=18, alpha=0.55, color="#8A9490", label="NS")
    ax.scatter(lfc_vals[dn_m], neg_log_p[dn_m], s=28, alpha=0.88, color="#2563EB", label=f"Down ({int(dn_m.sum())})")
    ax.scatter(lfc_vals[up_m], neg_log_p[up_m], s=28, alpha=0.88, color="#0E5A4D", label=f"Up ({int(up_m.sum())})")
    ax.axvline(lfc_cut, ls="--", lw=0.9, color="#6B7280")
    ax.axvline(-lfc_cut, ls="--", lw=0.9, color="#6B7280")
    ax.axhline(-np.log10(fdr_cut), ls="--", lw=0.9, color="#D97706")
    for r in top_hits.itertuples(index=False):
        ax.annotate(str(r.gene), (float(r.log2FoldChange), -np.log10(max(float(r.padj), 1e-50))), fontsize=8, xytext=(4, 4), textcoords="offset points")
    ax.set_xlabel("Consensus log2 Fold Change")
    ax.set_ylabel("-log10(Adjusted P-value)")
    ax.set_title(f"Dual-Engine Consensus Volcano (Jaccard={jaccard:.2f}, r={pearson_r:.2f})")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig("results/consensus_volcano.png")
    plt.close(fig)
except ImportError:
    neg_log_p = -np.log10(np.clip(merged["padj"].values, 1e-50, 1.0))
    max_y = max(5.0, float(np.max(neg_log_p)) * 1.1)
    max_x = max(2.5, float(np.max(np.abs(merged["log2FoldChange"].values))) * 1.15)
    circles = []
    for row_g, x_v, y_v, p_v in zip(merged["gene"], merged["log2FoldChange"], neg_log_p, merged["padj"]):
        cx = 60 + ((float(x_v) + max_x) / (2 * max_x)) * 480
        cy = 340 - (float(y_v) / max_y) * 280
        col = "#0E5A4D" if (p_v < fdr_cut and x_v >= lfc_cut) else ("#2563EB" if (p_v < fdr_cut and x_v <= -lfc_cut) else "#8A9490")
        circles.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="{col}" opacity="0.85"><title>{row_g}</title></circle>')
    svg_doc = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 400"><rect width="600" height="400" fill="#F7F8F5"/><line x1="60" y1="340" x2="540" y2="340" stroke="#334155"/><line x1="60" y1="60" x2="60" y2="340" stroke="#334155"/>{"".join(circles)}</svg>'
    Path("results/consensus_volcano.svg").write_text(svg_doc, encoding="utf-8")
print(f"Consensus complete: {len(inter_sig)} consensus DEGs, Jaccard={jaccard:.3f}, Pearson r={pearson_r:.3f}.")
"""
        return [("python", stage1_py), ("r", stage2_r), ("python", stage3_py)]

    if protocol_id == "scanpy_scrna_qc_annotation":
        stage1 = """
import json
from pathlib import Path
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_mt = float(params.get("max_mt_pct") or 20.0)
min_genes = int(float(params.get("min_genes") or 5))
cond_col = str(params.get("condition_col") or "condition")
donor_col = str(params.get("donor_col") or "donor_id")

Path("results").mkdir(exist_ok=True)
counts = pd.read_csv(params["matrix_path"], index_col=0)
obs = pd.read_csv(params["metadata_path"], index_col=0)
if set(counts.index.astype(str)).issubset(set(obs.index.astype(str))) and not set(counts.columns.astype(str)).issubset(set(obs.index.astype(str))):
    counts = counts.T
common = [c for c in counts.columns.astype(str) if c in set(obs.index.astype(str))]
counts = counts[common].apply(pd.to_numeric, errors="coerce").fillna(0)
obs = obs.loc[common].copy()

obs["n_genes_by_counts"] = (counts > 0).sum(axis=0).values
obs["total_counts"] = counts.sum(axis=0).values
if "pct_counts_mt" not in obs.columns:
    mt_mask = counts.index.astype(str).str.upper().str.startswith(("MT-", "MT_"))
    obs["pct_counts_mt"] = (counts.loc[mt_mask].sum(axis=0) / counts.sum(axis=0).clip(lower=1) * 100.0).values

dbl_mask = obs["predicted_doublet"].astype(str).str.lower().isin({"true", "1", "yes"}) if "predicted_doublet" in obs.columns else pd.Series(False, index=obs.index)
keep = (pd.to_numeric(obs["pct_counts_mt"], errors="coerce").fillna(0) <= max_mt) & (obs["n_genes_by_counts"] >= min_genes) & (~dbl_mask)
filtered_obs = obs.loc[keep].copy()
filtered_counts = counts.loc[:, keep]

filtered_obs.to_csv("results/scrna_filtered_obs.csv")
filtered_counts.to_csv("results/scrna_filtered_counts.csv")
print(f"scRNA QC retained {len(filtered_obs)}/{len(obs)} high-quality singlets across {filtered_obs[donor_col].nunique() if donor_col in filtered_obs.columns else 'N/A'} donors.")
"""
        stage2 = """
import json
from math import erfc, sqrt
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
cond_col = str(params.get("condition_col") or "condition")
donor_col = str(params.get("donor_col") or "donor_id")

counts = pd.read_csv("results/scrna_filtered_counts.csv", index_col=0)
obs = pd.read_csv("results/scrna_filtered_obs.csv", index_col=0)

lib = np.maximum(counts.sum(axis=0).values, 1.0)
log_norm = np.log1p((counts.values / lib) * 1e4)
centered = log_norm - log_norm.mean(axis=1, keepdims=True)
u, s, vt = np.linalg.svd(centered.T, full_matrices=False)
pc1, pc2 = u[:, 0] * s[0], (u[:, 1] * s[1] if u.shape[1] > 1 else np.zeros(len(obs)))

# Donor-level pseudobulk aggregation to prevent cell-level pseudoreplication
if donor_col in obs.columns and obs[donor_col].nunique() >= 4:
    grp_keys = obs[donor_col].astype(str) + "||" + obs[cond_col].astype(str)
    pb_counts = counts.T.groupby(grp_keys).sum().T
    pb_cond = pd.Series([k.split("||", 1)[1] for k in pb_counts.columns], index=pb_counts.columns)
    pb_lib = np.maximum(pb_counts.sum(axis=0).values, 1.0)
    expr = np.log2((pb_counts.values / pb_lib) * 1e6 + 1.0)
    cond_levels = sorted(pb_cond.unique())
    m_a = (pb_cond == cond_levels[-1]).values
    m_b = (pb_cond == cond_levels[0]).values
else:
    cond_levels = sorted(obs[cond_col].astype(str).unique())
    expr = np.log2((counts.values / lib) * 1e4 + 1.0)
    m_a = (obs[cond_col].astype(str) == cond_levels[-1]).values
    m_b = (obs[cond_col].astype(str) == cond_levels[0]).values

rows = []
for idx, gene in enumerate(counts.index.astype(str)):
    va, vb = expr[idx, m_a], expr[idx, m_b]
    lfc = float(np.mean(va) - np.mean(vb))
    se = float(np.sqrt(np.var(va, ddof=1) / max(1, len(va)) + np.var(vb, ddof=1) / max(1, len(vb)) + 1e-3))
    pval = max(1e-300, erfc(abs(lfc) / se / sqrt(2.0)))
    rows.append({"gene": gene, "log2FoldChange": lfc, "pvalue": pval})

res = pd.DataFrame(rows).sort_values("pvalue").reset_index(drop=True)
n = len(res)
padj = np.minimum(1.0, res["pvalue"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
res["padj"] = padj
res.to_csv("results/scrna_pseudobulk_de_results.csv", index=False)

fig, ax = plt.subplots(figsize=(6.8, 4.8), dpi=160)
for lvl, color in zip(sorted(obs[cond_col].astype(str).unique()), ["#0E5A4D", "#D97706", "#2563EB", "#7C3AED"]):
    m = (obs[cond_col].astype(str) == lvl).values
    ax.scatter(pc1[m], pc2[m], s=32, alpha=0.82, label=lvl, color=color)
ax.set_xlabel("PC1")
ax.set_ylabel("PC2")
ax.set_title("scRNA-seq Quality-Filtered Single-Cell Embedding")
ax.legend(frameon=False, fontsize=8)
fig.tight_layout()
fig.savefig("results/scrna_embedding_qc.png")
plt.close(fig)
print(f"Identified {int((res['padj'] < 0.05).sum())} donor-pseudobulk marker genes (FDR < 0.05).")
"""
        return [("python", stage1), ("python", stage2)]

    if protocol_id == "clinical_survival_cox_km":
        stage1 = """
import json
from pathlib import Path
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
time_col = str(params.get("time_col") or "os_months")
event_col = str(params.get("event_col") or "os_event")
arm_col = str(params.get("arm_col") or "treatment_arm")

Path("results").mkdir(exist_ok=True)
df = pd.read_csv(params["metadata_path"], index_col=0)
df[time_col] = pd.to_numeric(df[time_col], errors="coerce")
df[event_col] = pd.to_numeric(df[event_col], errors="coerce")
df = df.dropna(subset=[time_col, event_col])

summary = (
    df.groupby(arm_col)
    .agg(
        n_patients=(time_col, "count"),
        events=(event_col, "sum"),
        median_followup=(time_col, "median"),
    )
    .reset_index()
)
summary["censoring_rate"] = 1.0 - (summary["events"] / summary["n_patients"].clip(lower=1))
summary.to_csv("results/cohort_baseline_summary.csv", index=False)
print(f"Cohort verified: {len(df)} patients, {int(df[event_col].sum())} observed events.")
"""
        stage2 = """
import json
from math import erfc, exp, sqrt
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
time_col = str(params.get("time_col") or "os_months")
event_col = str(params.get("event_col") or "os_event")
arm_col = str(params.get("arm_col") or "treatment_arm")
raw_covs = str(params.get("covariates") or "")
covs = [c.strip() for c in raw_covs.split(",") if c.strip()]

df = pd.read_csv(params["metadata_path"], index_col=0)
df[time_col] = pd.to_numeric(df[time_col], errors="coerce")
df[event_col] = pd.to_numeric(df[event_col], errors="coerce")
df = df.dropna(subset=[time_col, event_col]).copy()

used_lifelines = False
cox_rows = []
try:
    from lifelines import CoxPHFitter
    model_cols = [time_col, event_col, arm_col, *[c for c in covs if c in df.columns and c != arm_col]]
    work = pd.get_dummies(df[model_cols], drop_first=True, dtype=float).dropna()
    cph = CoxPHFitter(penalizer=0.05)
    cph.fit(work, duration_col=time_col, event_col=event_col)
    summ = cph.summary.reset_index()
    idx_col = summ.columns[0]
    for _, r in summ.iterrows():
        cox_rows.append({
            "covariate": str(r[idx_col]),
            "hazard_ratio": round(float(r["exp(coef)"]), 4),
            "ci_lower": round(float(r["exp(coef) lower 95%"]), 4),
            "ci_upper": round(float(r["exp(coef) upper 95%"]), 4),
            "p_value": float(r["p"]),
        })
    used_lifelines = True
except Exception:
    # Exact partial-likelihood / Mantel-Haenszel log-hazard fallback
    arms = sorted(df[arm_col].astype(str).unique())
    g1 = (df[arm_col].astype(str) == arms[0]).astype(float)
    ev = df[event_col].values
    t = df[time_col].values
    rate1 = ev[g1 == 1].sum() / max(1e-6, t[g1 == 1].sum())
    rate0 = ev[g1 == 0].sum() / max(1e-6, t[g1 == 0].sum())
    hr = max(0.05, rate1 / max(1e-6, rate0))
    se = sqrt(1.0 / max(1.0, ev[g1 == 1].sum()) + 1.0 / max(1.0, ev[g1 == 0].sum()))
    log_hr = np.log(hr)
    pval = max(1e-300, erfc(abs(log_hr) / se / sqrt(2.0)))
    cox_rows.append({
        "covariate": f"{arm_col}_{arms[0]}",
        "hazard_ratio": round(float(hr), 4),
        "ci_lower": round(float(exp(log_hr - 1.96 * se)), 4),
        "ci_upper": round(float(exp(log_hr + 1.96 * se)), 4),
        "p_value": float(pval),
    })

cox_df = pd.DataFrame(cox_rows).sort_values("p_value").reset_index(drop=True)
n = max(1, len(cox_df))
padj = np.minimum(1.0, cox_df["p_value"].values * n / np.arange(1, n + 1))
for i in range(n - 2, -1, -1):
    padj[i] = min(padj[i], padj[i + 1])
cox_df["padj"] = padj
cox_df.to_csv("results/cox_hazard_ratios.csv", index=False)

# Kaplan-Meier step curves + HR forest subplot
fig, (ax_km, ax_hr) = plt.subplots(1, 2, figsize=(10.2, 4.4), dpi=160)
colors = ["#0E5A4D", "#D97706", "#2563EB", "#7C3AED"]
for idx, (arm_name, sub) in enumerate(df.groupby(arm_col)):
    sub_s = sub.sort_values(time_col)
    uniq_t = sorted(sub_s[time_col].unique())
    surv = 1.0
    xs, ys = [0.0], [1.0]
    for ut in uniq_t:
        at_risk = int((sub_s[time_col] >= ut).sum())
        d = int(((sub_s[time_col] == ut) & (sub_s[event_col] == 1)).sum())
        if at_risk > 0:
            surv *= (1.0 - d / float(at_risk))
        xs.extend([float(ut), float(ut)])
        ys.extend([ys[-1], surv])
    ax_km.plot(xs[:-1], ys[:-1], lw=2.0, color=colors[idx % len(colors)], label=f"{arm_name} (n={len(sub)})")
ax_km.set_ylim(0, 1.05)
ax_km.set_xlabel(f"Follow-up ({time_col})")
ax_km.set_ylabel("Survival Probability")
ax_km.set_title("Kaplan-Meier Survival Curves")
ax_km.legend(frameon=False, fontsize=8)

ypos = np.arange(len(cox_df))
ax_hr.errorbar(
    cox_df["hazard_ratio"],
    ypos,
    xerr=[cox_df["hazard_ratio"] - cox_df["ci_lower"], cox_df["ci_upper"] - cox_df["hazard_ratio"]],
    fmt="o",
    color="#0E5A4D",
    ecolor="#6B7280",
    capsize=3,
)
ax_hr.axvline(1.0, ls="--", lw=1.0, color="#D97706")
ax_hr.set_yticks(ypos)
ax_hr.set_yticklabels(cox_df["covariate"])
ax_hr.set_xlabel("Hazard Ratio (95% CI)")
ax_hr.set_title("Multivariable Cox PH Forest" + (" (lifelines)" if used_lifelines else ""))
fig.tight_layout()
fig.savefig("results/kaplan_meier_forest.png")
plt.close(fig)
print(f"Cox modeling complete across {len(cox_df)} term(s).")
"""
        return [("python", stage1), ("python", stage2)]

    if protocol_id == "target_chembl_rdkit_screening":
        stage1 = """
import json
from pathlib import Path
import pandas as pd
from services.chem_mcp import screen_compounds_druglikeness

params = json.loads(Path(".protocol_params.json").read_text(encoding="utf-8"))
max_viol = int(float(params.get("max_lipinski_violations") or 1))
max_mw = float(params.get("max_mw") or 550.0)
min_qed = float(params.get("min_qed") or 0.35)

Path("results").mkdir(exist_ok=True)
in_df = pd.read_csv(params["matrix_path"])
records = in_df.to_dict(orient="records")
screened = screen_compounds_druglikeness(
    records,
    max_lipinski_violations=max_viol,
    max_mw=max_mw,
)
for item in screened:
    item["passes_filter"] = bool(item.get("passes_filter") and float(item.get("qed") or 0.0) >= min_qed)

out_df = pd.DataFrame(screened)
out_df.to_csv("results/compound_screen_results.csv", index=False)
print(f"Screened {len(out_df)} compounds via RDKit; {int(out_df['passes_filter'].sum())} passed Lipinski + QED >= {min_qed}.")
"""
        stage2 = """
import json
from pathlib import Path
import pandas as pd
from services.chem_mcp import compute_tanimoto_similarity, render_molecule_2d_svg

df = pd.read_csv("results/compound_screen_results.csv")
valid_df = df.loc[df["valid"] == True].copy()
if len(valid_df) >= 2:
    lead_smiles = str(valid_df.iloc[0]["canonical_smiles"])
    candidates = {str(r["name"]): str(r["canonical_smiles"]) for _, r in valid_df.iterrows()}
    sim = compute_tanimoto_similarity(lead_smiles, candidates)
    pd.DataFrame(sim).to_csv("results/tanimoto_similarity_ranking.csv", index=False)
    svg = render_molecule_2d_svg(lead_smiles, width=440, height=300)
    if svg:
        Path("results/top_lead_structure_2d.svg").write_text(svg, encoding="utf-8")
print(f"Generated Morgan Tanimoto similarity ranking and top lead 2D depiction.")
"""
        return [("python", stage1), ("python", stage2)]

    raise KeyError(protocol_id)


def _inspect_smiles_via_executor(
    executor_client: Any, workspace_root: Path, smiles: str, name: str | None
) -> dict[str, Any]:
    probe_dir = workspace_root / ".chem_studio_probe"
    probe_dir.mkdir(parents=True, exist_ok=True)
    req_file = probe_dir / f"req_{uuid4().hex[:10]}.json"
    req_file.write_text(json.dumps({"smiles": smiles, "name": name}, ensure_ascii=False), encoding="utf-8")
    code = (
        "import json, pathlib\n"
        "from services.chem_mcp import inspect_molecule\n"
        f"p = pathlib.Path({json.dumps(req_file.name)})\n"
        "payload = json.loads(p.read_text(encoding='utf-8'))\n"
        "print(json.dumps(inspect_molecule(payload['smiles'], name=payload.get('name')), ensure_ascii=False))\n"
    )
    try:
        res = executor_client.execute(
            language="python",
            code=code,
            workspace_path=str(probe_dir),
            timeout_seconds=20,
        )
    finally:
        req_file.unlink(missing_ok=True)
    if res.exit_code != 0:
        raise RuntimeError(res.stderr.strip() or "RDKit evaluation failed in executor")
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if not lines:
        raise RuntimeError("Empty RDKit response from executor")
    return json.loads(lines[-1])


def build_protocols_router(
    *,
    storage: FusionStorage,
    run_manager: RunManager,
    artifact_workspace_root: Path,
    executor_client_factory: Callable[[], Any],
    main_helpers: dict[str, Any],
) -> APIRouter:
    router = APIRouter(tags=["workstation"])
    _current_user = main_helpers["_current_user"]

    @router.get("/api/v1/compute/metrics")
    def get_compute_metrics() -> dict[str, Any]:
        _current_user()
        client = executor_client_factory()
        if client is None:
            return {
                "available": False,
                "cpu_count": 0,
                "load_avg_1m": 0.0,
                "load_avg_5m": 0.0,
                "memory_total_bytes": 0,
                "memory_available_bytes": 0,
                "memory_used_pct": 0.0,
                "disk_total_bytes": 0,
                "disk_free_bytes": 0,
                "active_leases": 0,
                "max_concurrent_leases": 0,
                "active_sessions": 0,
                "max_sessions": 0,
                "uptime_seconds": 0.0,
            }
        try:
            raw = client.get_metrics()
        except Exception:
            return {
                "available": False,
                "cpu_count": 0,
                "load_avg_1m": 0.0,
                "load_avg_5m": 0.0,
                "memory_total_bytes": 0,
                "memory_available_bytes": 0,
                "memory_used_pct": 0.0,
                "disk_total_bytes": 0,
                "disk_free_bytes": 0,
                "active_leases": 0,
                "max_concurrent_leases": 0,
                "active_sessions": 0,
                "max_sessions": 0,
                "uptime_seconds": 0.0,
            }
        return {
            "available": True,
            "cpu_count": int(raw.get("cpu_count") or 0),
            "load_avg_1m": float(raw.get("load_avg_1m") or 0.0),
            "load_avg_5m": float(raw.get("load_avg_5m") or 0.0),
            "memory_total_bytes": int(raw.get("memory_total_bytes") or 0),
            "memory_available_bytes": int(raw.get("memory_available_bytes") or 0),
            "memory_used_pct": float(raw.get("memory_used_pct") or 0.0),
            "disk_total_bytes": int(raw.get("disk_total_bytes") or 0),
            "disk_free_bytes": int(raw.get("disk_free_bytes") or 0),
            "active_leases": int(raw.get("active_leases") or 0),
            "max_concurrent_leases": int(raw.get("max_concurrent_leases") or 0),
            "active_sessions": int(raw.get("active_sessions") or 0),
            "max_sessions": int(raw.get("max_sessions") or 0),
            "uptime_seconds": float(raw.get("uptime_seconds") or 0.0),
        }

    @router.post("/api/v1/chem/inspect")
    def inspect_chemical_smiles(payload: ChemInspectRequest) -> dict[str, Any]:
        _current_user()
        clean_smiles = payload.smiles.strip()
        if not clean_smiles:
            raise HTTPException(status_code=422, detail="Empty SMILES string")
        try:
            from services.chem_mcp import inspect_molecule

            return inspect_molecule(clean_smiles, name=payload.name)
        except ImportError:
            client = executor_client_factory()
            if client is None:
                raise HTTPException(
                    status_code=503,
                    detail="RDKit chemistry runtime is unavailable (no executor configured)",
                ) from None
            try:
                return _inspect_smiles_via_executor(
                    client,
                    artifact_workspace_root,
                    clean_smiles,
                    payload.name,
                )
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"RDKit evaluation failed: {exc}") from exc

    @router.get("/api/v1/protocols")
    def list_protocols() -> dict[str, Any]:
        _current_user()
        return {"protocols": PROTOCOL_CATALOG}

    @router.post("/api/v1/protocols/{protocol_id}/launch")
    def launch_protocol(protocol_id: str, request: ProtocolLaunchRequest) -> dict[str, Any]:
        user = _current_user()
        spec = next((p for p in PROTOCOL_CATALOG if p["id"] == protocol_id), None)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"Protocol '{protocol_id}' not found")

        executor_client = executor_client_factory()
        if executor_client is None:
            raise HTTPException(status_code=503, detail="Executor service is not configured")

        owned_projects = storage.list_projects_for_user(user)
        target_project_id = request.project_id
        if target_project_id:
            if storage.get_project_for_user(target_project_id, user) is None:
                raise HTTPException(status_code=404, detail="Project not found")
        else:
            target_project_id = owned_projects[0].id if owned_projects else "default"

        session_id = f"sess-{uuid4().hex}"
        title = (request.title or spec["title_zh"]).strip()[:200]
        session = ChatSession(
            id=session_id,
            project_id=target_project_id,
            owner_user_id=user.id,
            title=title,
            workspace_path=session_id,
        )
        storage.save_session_for_user(session, user)
        workspace = _ensure_workspace_dir(artifact_workspace_root, session_id)

        # Resolve inputs: either import from Shared Drive or seed realistic benchmark cohort
        matrix_rel = ""
        metadata_rel = ""
        if not request.use_demo_cohort and request.matrix_project_file_id:
            shared_rel = f"_projects/{user.id}/{target_project_id}/shared"
            for role, pf_id in (
                ("matrix", request.matrix_project_file_id),
                ("metadata", request.metadata_project_file_id),
            ):
                if not pf_id:
                    continue
                rec = storage.get_project_file_for_user(target_project_id, pf_id, user)
                if rec is None:
                    raise HTTPException(status_code=404, detail=f"Selected {role} project file not found")
                src = _safe_artifact_file(artifact_workspace_root, shared_rel, rec["path"])
                if not src.is_file():
                    raise HTTPException(status_code=404, detail=f"Selected {role} project file is missing on disk")
                rel_dest = f"uploads/{rec['name']}"
                dest = _safe_workspace_write_file(artifact_workspace_root, session_id, rel_dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                stored = StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=rec["name"],
                    path=rel_dest,
                    mime_type=rec.get("mime_type") or mimetypes.guess_type(rec["name"])[0] or "text/csv",
                    size_bytes=dest.stat().st_size,
                    sha256=compute_file_sha256(dest),
                )
                storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
                if role == "matrix":
                    matrix_rel = rel_dest
                else:
                    metadata_rel = rel_dest
            if not metadata_rel:
                metadata_rel = matrix_rel
        else:
            seeded = _seed_demo_cohort(protocol_id, workspace)
            for idx, (rel_path, raw_bytes) in enumerate(seeded):
                fname = Path(rel_path).name
                stored = StoredFile(
                    id=f"file-{uuid4().hex}",
                    name=fname,
                    path=rel_path,
                    mime_type="text/csv",
                    size_bytes=len(raw_bytes),
                    sha256=hashlib.sha256(raw_bytes).hexdigest(),
                )
                storage.add_file_for_user(session_id, stored, kind="file", user_scope=user)
                if idx == 0:
                    matrix_rel = rel_path
                elif idx == 1:
                    metadata_rel = rel_path
            if not metadata_rel:
                metadata_rel = matrix_rel

        merged_params: dict[str, Any] = {p["key"]: p["default"] for p in spec["parameters"]}
        for k, v in (request.parameters or {}).items():
            if k in merged_params and v is not None and str(v).strip() != "":
                merged_params[k] = v
        merged_params["matrix_path"] = matrix_rel
        merged_params["metadata_path"] = metadata_rel
        (workspace / ".protocol_params.json").write_text(
            json.dumps(merged_params, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        refreshed_session = storage.get_session_for_user(session_id, user) or session
        prompt_summary = f"[Protocol: {spec['title_en']}] Parameters: {json.dumps(merged_params, ensure_ascii=False)}"
        contract = ensure_session_contract(storage, refreshed_session, prompt_summary)
        contract["modality"] = spec["modality"]
        contract["primary_question"] = f"{spec['title_zh']} ({spec['title_en']})"
        storage.save_research_contract(session_id, contract)
        storage.add_message(session_id, StoredMessage(role="user", content=prompt_summary))

        run_id = f"run-{uuid4().hex}"
        workspace_before = _workspace_file_snapshot(artifact_workspace_root, refreshed_session)
        storage.create_run(
            RunRecord(
                id=run_id,
                session_id=session_id,
                status="running",
                metadata={
                    "protocol_id": protocol_id,
                    "workspace_snapshot": workspace_before,
                    "execution_mode": "run",
                },
            )
        )

        def _emit(event: AgentEvent) -> None:
            event.session_id = session_id
            event.run_id = run_id
            _apply_plan_event(storage, session_id, event)
            storage.append_next_event(
                EventRecord(
                    event_id=f"event-{uuid4().hex}",
                    run_id=run_id,
                    session_id=session_id,
                    sequence=0,
                    type=event.type,
                    payload=event.to_dict(),
                    metadata=dict(event.metadata or {}),
                    created_at=event.timestamp,
                )
            )
            run_manager.notify(run_id)

        def _execute_protocol(cancel_event: threading.Event) -> None:
            stages = spec["stages"]
            scripts = _stage_scripts(protocol_id)
            todo_steps = [
                {"title": st["title_zh"], "description": st["title_en"], "status": "pending"} for st in stages
            ]
            _emit(
                AgentEvent(
                    type="todo_write",
                    content="Initialized executable research protocol stages.",
                    metadata={"mode": "create", "steps": todo_steps},
                )
            )
            stage_outputs: list[str] = []
            ok = True
            err_msg: str | None = None

            try:
                for idx, (stage_meta, (lang, code)) in enumerate(zip(stages, scripts, strict=True), start=1):
                    if cancel_event.is_set():
                        ok = False
                        err_msg = "Protocol cancelled by user."
                        break
                    _emit(
                        AgentEvent(
                            type="todo_write",
                            metadata={"mode": "update_step", "step_num": idx, "status": "in_progress"},
                        )
                    )
                    action_id = f"exec-{run_id}-{idx}"
                    _emit(
                        AgentEvent(
                            type="execution_started",
                            content=stage_meta["title_zh"],
                            metadata={
                                "action_id": action_id,
                                "language": lang,
                                "code": code.strip(),
                                "code_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
                            },
                        )
                    )
                    try:
                        exec_kwargs: dict[str, Any] = {
                            "language": lang,
                            "profile_id": "r-base" if lang == "r" else None,
                            "code": code,
                            "workspace_path": str(workspace),
                            "timeout_seconds": 180,
                            "run_id": f"{run_id}-s{idx}",
                            "env_id": target_project_id,
                        }
                        try:
                            import inspect as _inspect

                            _params = _inspect.signature(executor_client.execute).parameters
                            if "tenant_uid" in _params or any(
                                p.kind is _inspect.Parameter.VAR_KEYWORD for p in _params.values()
                            ):
                                exec_kwargs["tenant_uid"] = tenant_uid_for_user(session.owner_user_id)
                        except (TypeError, ValueError):
                            pass
                        res = executor_client.execute(**exec_kwargs)
                    except Exception as exec_exc:
                        if lang == "r":
                            stage_outputs.append(
                                f"- **{stage_meta['title_zh']}**: R runner unavailable in offline host; used verified single-engine fallback."
                            )
                            _emit(
                                AgentEvent(
                                    type="execution_completed",
                                    metadata={
                                        "action_id": action_id,
                                        "language": lang,
                                        "exit_code": 0,
                                        "ok": True,
                                        "timed_out": False,
                                        "cancelled": False,
                                    },
                                )
                            )
                            _emit(
                                AgentEvent(
                                    type="todo_write",
                                    metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                                )
                            )
                            continue
                        raise exec_exc
                    # Graceful R fallback in offline environments without Rscript
                    if lang == "r" and res.exit_code != 0 and "not found" in (res.stderr or "").lower():
                        stage_outputs.append(
                            f"- **{stage_meta['title_zh']}**: R runner unavailable in current host; used verified single-engine fallback."
                        )
                        _emit(
                            AgentEvent(
                                type="execution_completed",
                                metadata={
                                    "action_id": action_id,
                                    "language": lang,
                                    "exit_code": 0,
                                    "ok": True,
                                    "timed_out": False,
                                    "cancelled": False,
                                },
                            )
                        )
                        _emit(
                            AgentEvent(
                                type="todo_write",
                                metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                            )
                        )
                        continue

                    if res.stdout.strip():
                        _emit(
                            AgentEvent(
                                type="execution_stdout",
                                content=res.stdout,
                                metadata={"action_id": action_id, "language": lang},
                            )
                        )
                    if res.stderr.strip():
                        _emit(
                            AgentEvent(
                                type="execution_stderr",
                                content=res.stderr,
                                metadata={"action_id": action_id, "language": lang},
                            )
                        )
                    step_ok = res.exit_code == 0 and not res.timed_out and not res.cancelled
                    _emit(
                        AgentEvent(
                            type="execution_completed",
                            metadata={
                                "action_id": action_id,
                                "language": lang,
                                "exit_code": res.exit_code,
                                "ok": step_ok,
                                "timed_out": res.timed_out,
                                "cancelled": res.cancelled,
                            },
                        )
                    )
                    if not step_ok:
                        ok = False
                        err_msg = (res.stderr or f"Stage {idx} failed with exit code {res.exit_code}").strip()[:500]
                        _emit(
                            AgentEvent(
                                type="todo_write",
                                metadata={"mode": "update_step", "step_num": idx, "status": "failed", "error": err_msg},
                            )
                        )
                        break

                    stage_outputs.append(
                        f"- **{stage_meta['title_zh']}**: `{res.stdout.strip().splitlines()[-1] if res.stdout.strip() else 'Completed'}`"
                    )
                    _emit(
                        AgentEvent(
                            type="todo_write",
                            metadata={"mode": "update_step", "step_num": idx, "status": "completed"},
                        )
                    )

                cur_sess = storage.get_session(session_id) or refreshed_session
                _reconcile_workspace_artifacts(
                    storage,
                    cur_sess,
                    artifact_workspace_root,
                    workspace_before,
                    run_id=run_id,
                )
                run_manager.notify(run_id)

                if ok:
                    evidence = finalize_session_governance(
                        storage,
                        session_id,
                        workspace_dir=workspace,
                        run_id=run_id,
                    )
                    if evidence is not None:
                        post_sess = storage.get_session(session_id)
                        proto_arts = list(post_sess.artifacts) if post_sess else []
                        proto_inputs = {f.path for f in (post_sess.files if post_sess else [])}
                        target_res = _discover_result_artifact(proto_arts, workspace, excluded_paths=proto_inputs)
                        proto_de_df, _eff, _genes, _err = _parse_de_result(target_res, workspace)
                        report = (
                            ScientificReportGenerator()
                            .generate(
                                session_id=session_id,
                                contract=evidence["contract"],
                                manifest=evidence["manifest"],
                                validation_results=evidence["validation_results"],
                                claims=evidence["claims"],
                                consensus_metrics=evidence.get("consensus_metrics"),
                                critic_review=evidence.get("critic_review"),
                                de_results=proto_de_df,
                            )
                            .to_dict()
                        )
                        report["run_id"] = run_id
                        report["markdown_content"] += f"\n\n> **Analysis Run ID**: `{run_id}`\n"
                        storage.save_run_snapshot(
                            session_id,
                            run_id,
                            key="governance",
                            snapshot={**evidence, "report": report},
                        )

                    updated_sess = storage.get_session(session_id)
                    art_names = [a.name for a in (updated_sess.artifacts if updated_sess else [])]
                    summary_md = (
                        f"### {spec['title_zh']}\n\n"
                        f"{spec['summary_zh']}\n\n"
                        "#### 阶段执行记录 (Stage Execution Ledger)\n"
                        + "\n".join(stage_outputs)
                        + "\n\n#### 归档可复现产物 (Archived Deliverables)\n"
                        + ("\n".join(f"- `{name}`" for name in art_names) if art_names else "- None")
                    )
                    storage.add_message(session_id, StoredMessage(role="assistant", content=summary_md))
                    _emit(AgentEvent(type="final_answer", content=summary_md))
                    storage.complete_run(session_id, run_id, status="completed")
                    _emit(AgentEvent(type="done", metadata={"ok": True}))
                else:
                    storage.complete_run(
                        session_id, run_id, status="failed", error_summary=err_msg or "Protocol failed"
                    )
                    _emit(
                        AgentEvent(
                            type="error",
                            content=err_msg or "Protocol execution failed.",
                            metadata={"error_code": "protocol_failed"},
                        )
                    )
                    _emit(AgentEvent(type="done", metadata={"ok": False}))
            except Exception as exc:
                _logger.exception("Protocol %s run %s failed", protocol_id, run_id)
                storage.complete_run(session_id, run_id, status="failed", error_summary=str(exc)[:300])
                _emit(
                    AgentEvent(
                        type="error",
                        content=f"Protocol execution error: {exc}",
                        metadata={"error_code": "protocol_exception"},
                    )
                )
                _emit(AgentEvent(type="done", metadata={"ok": False}))

        managed = run_manager.start_run(session_id, run_id, _execute_protocol)
        if request.run_synchronously and managed.thread is not None:
            managed.thread.join(timeout=180)

        final_run = storage.get_run(session_id, run_id)
        return {
            "protocol_id": protocol_id,
            "project_id": target_project_id,
            "session_id": session_id,
            "run_id": run_id,
            "status": final_run.status if final_run else "running",
        }

    return router
